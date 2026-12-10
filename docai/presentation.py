"""Render the offline dashboard and descriptive warning-letter trend report."""

from calendar import monthrange
from collections import Counter
from datetime import date
from html import escape
from importlib.resources import files
import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (
    Flowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .export import review_queue_csv_lines, review_queue_rows

FDA_ARCHIVE = (
    "https://www.fda.gov/inspections-compliance-enforcement-and-criminal-"
    "investigations/compliance-actions-and-activities/warning-letters"
)
FIELD_LABELS = {
    "company": "Company",
    "letter_date": "Issue date",
    "office": "Issuing office",
    "category": "Product category",
    "cfr": "21 CFR citations",
    "topics": "Violation themes",
}
MONTH_LABELS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"
)

INK = colors.HexColor("#162c3d")
MUTED = colors.HexColor("#4a5e6d")
FRAME = colors.HexColor("#d8e2e5")
PAPER = colors.HexColor("#f3f7f7")
TEAL = colors.HexColor("#0d6670")
LIGHT_TEAL = colors.HexColor("#80b8ba")
REPORT_WIDTH = 512


def _field(record, name):
    return record.get("fields", {}).get(name, {}).get("value")


def _ordered_counts(counter):
    return sorted(counter.items(), key=lambda item: (-item[1], item[0]))


def _count(count, noun):
    return f"{count:,} {noun}" + ("" if count == 1 else "s")


def _month_title(iso_month):
    year, month = map(int, iso_month.split("-"))
    return f"{MONTH_LABELS[month - 1]} {year:04d}"


def _month_range(start, end):
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield f"{year:04d}-{month:02d}"
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1


def summarize_period(records, manifest, *, report_month=None):
    """Return counts over the manifest window, including zero-count months."""
    dates = sorted(date.fromisoformat(value) for row in records if (value := _field(row, "letter_date")))
    start = date.fromisoformat(manifest["start_date"]) if manifest.get("start_date") else min(dates, default=None)
    end = date.fromisoformat(manifest["end_date"]) if manifest.get("end_date") else max(dates, default=None)
    if start and end and start > end:
        raise ValueError("The snapshot start date must not follow its end date.")

    monthly = Counter(value.isoformat()[:7] for value in dates)
    months = [(month, monthly[month]) for month in _month_range(start, end)] if start and end else []
    yearly = Counter()
    for month, count in months:
        yearly[month[:4]] += count
    years = [
        (
            f"{year:04d}",
            yearly[f"{year:04d}"],
            start <= date(year, 1, 1) and end >= date(year, 12, 31),
        )
        for year in range(start.year, end.year + 1)
    ] if start and end else []

    complete_months = []
    for month, _ in months:
        first = date.fromisoformat(f"{month}-01")
        last = first.replace(day=monthrange(first.year, first.month)[1])
        if start <= first and last <= end:
            complete_months.append(month)
    last_complete = complete_months[-1] if complete_months else None
    if report_month is None and months:
        observed_complete = next((month for month in reversed(complete_months) if monthly[month]), None)
        observed = next((month for month, count in reversed(months) if count), None)
        report_month = observed_complete or last_complete or observed or months[-1][0]
    if report_month is not None and report_month not in dict(months):
        raise ValueError("The report month must be a YYYY-MM within the snapshot window.")

    categories = Counter()
    citations = Counter()
    supplement_cfr = Counter()
    supplement_year_counts = Counter()
    supplement_year_cited_counts = Counter()
    topics = Counter()
    flagged_fields = Counter()
    supplements = cited_letters = flagged_letters = 0
    report_month_categories = Counter()
    for row in records:
        category = _field(row, "category") or "Unclassified"
        cfr = set(_field(row, "cfr") or [])
        issue_date = _field(row, "letter_date") or ""
        requiring_review = [
            name for name, field in row["fields"].items() if field.get("review_required")
        ]
        categories[category] += 1
        citations.update(cfr)
        topics.update(set(_field(row, "topics") or []))
        cited_letters += bool(cfr)
        flagged_letters += bool(requiring_review)
        flagged_fields.update(requiring_review)
        if category.casefold() == "dietary supplements":
            supplements += 1
            supplement_cfr.update(cfr)
            if issue_date:
                year = issue_date[:4]
                supplement_year_counts[year] += 1
                supplement_year_cited_counts[year] += bool(cfr)
        if report_month is not None and issue_date.startswith(report_month):
            report_month_categories[category] += 1

    return {
        "letters": len(records),
        "population_size": manifest.get("population_size"),
        "failed_sources": len(manifest.get("failed", [])),
        "pending_sources": max(0, len(manifest.get("selected_urls", [])) - manifest.get("attempted", 0)),
        "review_threshold": manifest.get("review_threshold"),
        "topic_review": manifest.get("topic_review"),
        "analyst_review": manifest.get("analyst_review"),
        "dated_letters": len(dates),
        "undated_letters": len(records) - len(dates),
        "cited_letters": cited_letters,
        "flagged_letters": flagged_letters,
        "flagged_fields": dict(flagged_fields),
        "categories": _ordered_counts(categories),
        "cfr": _ordered_counts(citations),
        "topics": _ordered_counts(topics),
        "supplements": supplements,
        "supplement_cfr": _ordered_counts(supplement_cfr),
        "supplement_years": {
            year: (count, supplement_year_cited_counts[year])
            for year, count in supplement_year_counts.items()
        },
        "months": months,
        "years": years,
        "start_date": start.isoformat() if start else None,
        "end_date": end.isoformat() if end else None,
        "report_month": report_month,
        "report_count": monthly[report_month],
        "report_month_complete": report_month in complete_months,
        "latest_empty_complete_month": (
            last_complete if last_complete and report_month and last_complete > report_month
            and not monthly[last_complete] else None
        ),
        "previous_month_count": (
            monthly[complete_months[complete_months.index(report_month) - 1]]
            if report_month in complete_months[1:]
            else None
        ),
        "report_month_categories": _ordered_counts(report_month_categories),
    }


def render_dashboard(
    records: list[dict], manifest: dict, out_dir: Path, *, report_month: str | None = None
) -> None:
    """Write a standalone site that works on a static server or with file URLs."""
    out_dir.mkdir(parents=True, exist_ok=True)
    assets = files("docai").joinpath("assets")
    for name in ("index.html", "styles.css", "app.js"):
        (out_dir / name).write_bytes(assets.joinpath(name).read_bytes())
    queue_rows = review_queue_rows(records)
    csv_lines = review_queue_csv_lines(queue_rows)
    payload = json.dumps(
        {
            "records": records,
            "summary": summarize_period(records, manifest, report_month=report_month),
            "review_queue": {
                "header": next(csv_lines),
                "rows": [(row[0], row[3], line) for row, line in zip(queue_rows, csv_lines, strict=True)],
            },
        },
        ensure_ascii=True,
        allow_nan=False,
        separators=(",", ":"),
    )
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    (out_dir / "data.js").write_text(f"globalThis.DOCAI = {payload};\n", encoding="utf-8")


class MonthChart(Flowable):
    """Draw a proportional vector bar for each month in the observation window."""

    def __init__(self, months, report_month):
        super().__init__()
        self.width = REPORT_WIDTH
        self.height = 118
        self.months = months
        self.report_month = report_month

    def draw(self):
        canvas = self.canv
        canvas.setFillColor(PAPER)
        canvas.roundRect(0, 0, self.width, self.height, 8, fill=1, stroke=0)
        if not self.months:
            canvas.setFont("Helvetica", 11)
            canvas.setFillColor(MUTED)
            canvas.drawCentredString(self.width / 2, 56, "No observation window.")
            return

        chart_left, chart_right = 42, self.width - 15
        baseline, chart_top = 25, 99
        maximum = max(1, *(value for _, value in self.months))
        step = (chart_right - chart_left) / len(self.months)
        bar_width = min(22, step * 0.78)
        first_january = next(
            (index for index, (month, _) in enumerate(self.months) if month.endswith("-01")),
            len(self.months),
        )
        canvas.setFont("Helvetica", 8)
        for value in sorted({0, maximum // 2, maximum}):
            ordinate = baseline + (chart_top - baseline) * value / maximum
            canvas.setStrokeColor(FRAME)
            canvas.line(chart_left, ordinate, chart_right, ordinate)
            canvas.setFillColor(MUTED)
            canvas.drawRightString(chart_left - 8, ordinate - 3, str(value))
        for index, (month, value) in enumerate(self.months):
            center = chart_left + step * (index + 0.5)
            height = (chart_top - baseline) * value / maximum
            canvas.setFillColor(TEAL if month == self.report_month else LIGHT_TEAL)
            if height:
                canvas.rect(center - bar_width / 2, baseline, bar_width, height, fill=1, stroke=0)
            if month == self.report_month:
                canvas.rect(center - bar_width / 2, baseline - 3, bar_width, 2, fill=1, stroke=0)
            if month.endswith("-01") or (index == 0 and first_january * step >= 26):
                canvas.setFillColor(MUTED)
                canvas.drawCentredString(center, 9, month[:4])


def _paragraph(text, name="Body"):
    settings = {
        "Kicker": ("Helvetica-Bold", 9, 12, TEAL, 5),
        "Title": ("Helvetica-Bold", 30, 33, INK, 6),
        "Lead": ("Helvetica", 11, 15, MUTED, 12),
        "Heading": ("Helvetica-Bold", 15, 19, INK, 7),
        "Subheading": ("Helvetica-Bold", 11, 14, INK, 5),
        "Body": ("Helvetica", 10, 14, INK, 7),
        "Note": ("Helvetica", 9, 13, MUTED, 5),
        "Metric": ("Helvetica-Bold", 20, 24, TEAL, 3),
        "TableLabel": ("Helvetica", 9, 12, INK, 0),
        "TableNumber": ("Helvetica-Bold", 9, 12, INK, 0),
    }
    font, size, leading, color, after = settings[name]
    return Paragraph(
        text,
        ParagraphStyle(
            name,
            fontName=font,
            fontSize=size,
            leading=leading,
            textColor=color,
            spaceAfter=after,
            alignment=TA_RIGHT if name == "TableNumber" else 0,
        ),
    )


def _metrics(summary):
    labels = (
        ("Letters in snapshot", summary["letters"]),
        ("With extracted 21 CFR citations", summary["cited_letters"]),
        ("With fields flagged", summary["flagged_letters"]),
    )
    table = Table(
        [
            [_paragraph(f"{value:,}", "Metric") for _, value in labels],
            [_paragraph(label, "Note") for label, _ in labels],
        ],
        colWidths=[REPORT_WIDTH / 3] * 3,
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PAPER),
        ("TOPPADDING", (0, 0), (-1, 0), 10),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 0),
        ("TOPPADDING", (0, 1), (-1, 1), 0),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 14),
    ]))
    return table


def _counts_table(rows, widths):
    table = Table(rows, colWidths=widths)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), INK),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [PAPER, colors.white]),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def _month_table(summary):
    counts = dict(summary["months"])
    rows = [["Year", *MONTH_LABELS, "Total"]]
    for year, count, complete in summary["years"]:
        months = [counts.get(f"{year}-{month:02d}", "-") for month in range(1, 13)]
        rows.append([year if complete else f"{year}*", *months, count])
    return _counts_table(rows, [51, *([35] * 12), 41])


def _supplement_year_table(summary):
    rows = [["Year", "All letters", "Supplement letters", "Supplement letters citing 21 CFR"]]
    for year, total, complete in summary["years"]:
        count, cited = summary["supplement_years"].get(year, (0, 0))
        rows.append([year if complete else f"{year}*", total, count, cited])
    return _counts_table(rows, [70, 98, 152, 192])


def _ranking(rows, *, label, denominator, width, empty, limit=5):
    content = [[label, "Letters", "Share"]]
    for key, count in rows[:limit]:
        share = f"{count / denominator:.1%}" if denominator else "-"
        content.append([
            _paragraph(escape(key), "TableLabel"),
            _paragraph(f"{count:,}", "TableNumber"),
            _paragraph(share, "TableNumber"),
        ])
    if not rows:
        content.append([_paragraph(empty, "TableLabel"), "", ""])
    table = Table(content, colWidths=[width - 88, 44, 44], hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), INK),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8.5),
        ("ALIGN", (1, 0), (-1, 0), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [PAPER, colors.white]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    return table


def _citation_tables(summary):
    gap = 16
    width = (REPORT_WIDTH - gap) / 2
    columns = []
    for title, rows, denominator in (
        ("Most extracted 21 CFR provisions", summary["cfr"], summary["letters"]),
        ("Dietary supplement letters", summary["supplement_cfr"], summary["supplements"]),
    ):
        columns.append([
            _paragraph(title, "Heading"),
            _paragraph(f"{_count(denominator, 'letter')} in this group.", "Note"),
            _ranking(
                rows, label="21 CFR provision", denominator=denominator, width=width,
                empty="No provisions extracted.",
            ),
        ])
    table = Table([[columns[0], "", columns[1]]], colWidths=[width, gap, width])
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    return table


def _folio(canvas, document):
    canvas.setStrokeColor(FRAME)
    canvas.line(50, 44, letter[0] - 50, 44)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(50, 29, "WARNING LETTER WORKBENCH  /  FDA archive analysis")
    canvas.drawRightString(letter[0] - 50, 29, f"Page {document.page}")


def render_report(
    records: list[dict], manifest: dict, out_path: Path, *, report_month: str | None = None
) -> None:
    """Write the snapshot report, optionally focused on a named month."""
    summary = summarize_period(records, manifest, report_month=report_month)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    document = SimpleDocTemplate(
        str(out_path),
        pagesize=letter,
        leftMargin=44,
        rightMargin=44,
        topMargin=43,
        bottomMargin=56,
        title="Trend report | Warning Letter Workbench",
        author="ByronLi0207",
        invariant=True,
    )

    start, end = summary["start_date"], summary["end_date"]
    date_line = f"Observation window {start} to {end}, by letter issue date." if start and end else "No dated observation window."
    if summary["population_size"] is not None:
        date_line += f" Eligible FDA index entries totaled {summary['population_size']:,}."
    if summary["failed_sources"]:
        date_line += f" Collection failed for {_count(summary['failed_sources'], 'selected source')}."
    if summary["pending_sources"]:
        date_line += f" Collection is pending for {_count(summary['pending_sources'], 'selected source')}."
    if summary["analyst_review"]:
        date_line += " Private view with validated analyst decisions."
    selected = summary["report_month"]
    month_title = _month_title(selected) if selected else "No month available"
    coverage = "Partial month. " if selected and not summary["report_month_complete"] else ""
    focus_count = summary["report_count"]
    focus = f"{coverage}{_count(focus_count, 'letter')} in the snapshot with this issue month."
    if summary["previous_month_count"] is not None:
        focus += f" The preceding month had {summary['previous_month_count']:,}."
    if summary["report_month_categories"]:
        category, count = summary["report_month_categories"][0]
        focus += f" Leading extracted category was {escape(category)} ({count:,} of {focus_count:,} letters)."
    if summary["latest_empty_complete_month"]:
        empty_month = _month_title(summary["latest_empty_complete_month"])
        if end and end[:7] == summary["latest_empty_complete_month"]:
            focus += f" {empty_month} ends the observation window with zero sampled letters."
        else:
            focus += f" The latest complete month, {empty_month}, had zero sampled letters."
    if not selected:
        focus = "A dated snapshot is needed to calculate a monthly count."
    category_ranking = ", ".join(
        f"{escape(category)} ({count:,})" for category, count in summary["categories"][:3]
    )

    story = [
        _paragraph("REGULATORY INTELLIGENCE", "Kicker"),
        _paragraph("FDA warning letter trends", "Title"),
        _paragraph(date_line, "Lead"),
        _metrics(summary),
        Spacer(1, 20),
        _paragraph("Sampled letters by issue month", "Heading"),
        MonthChart(summary["months"], selected),
        _paragraph(
            f"{summary['dated_letters']:,} of {summary['letters']:,} sampled letters charted. "
            f"{summary['undated_letters']:,} undated.", "Note",
        ),
        Spacer(1, 10),
        _paragraph(f"Monthly focus &nbsp; {month_title}", "Subheading"),
        _paragraph(focus),
        Spacer(1, 10),
        _paragraph("Recorded letters by calendar month", "Heading"),
        _month_table(summary),
        Spacer(1, 6),
        _paragraph("* Partial calendar year. A dash marks a month outside the window. Zero means the snapshot contains no letters with that issue month.", "Note"),
        _paragraph(f"The most frequent extracted categories were {category_ranking}." if category_ranking else "No categories were extracted."),
        _paragraph(
            "Counts describe the collected FDA archive snapshot. Publication delays, collection scope and "
            "extraction errors may change them. They cannot estimate the prevalence of noncompliance.",
            "Note",
        ),
        PageBreak(),
        _paragraph("CITATIONS AND REVIEW", "Kicker"),
        _paragraph("What the letters cite", "Title"),
        _paragraph(
            "Each distinct section or part is counted once per letter. Shares use all letters in the "
            "relevant group, including letters with no extracted citation. The supplement group uses "
            "the extracted category.",
            "Lead",
        ),
        _citation_tables(summary),
        Spacer(1, 16),
    ]

    if summary["flagged_fields"]:
        ranked = _ordered_counts(summary["flagged_fields"])
        reasons = ", ".join(f"{FIELD_LABELS.get(field, field)} ({count:,})" for field, count in ranked)
        review_note = f"Flagged fields included {escape(reasons)}. One letter can contain several flagged fields."
    elif summary["analyst_review"]:
        review_note = "No fields are outstanding in the reviewed snapshot."
    else:
        review_note = "The configured rules flagged zero fields in the snapshot."
    if summary["analyst_review"]:
        outstanding_themes = summary["flagged_fields"].get("topics", 0)
        review_note += (
            f" Analyst review remains outstanding for {outstanding_themes:,} of "
            f"{summary['letters']:,} violation theme fields."
        )
    elif summary["topic_review"] == "all":
        review_note += " All violation theme fields require review."
    if summary["review_threshold"] is not None:
        review_note += f" The confidence cutoff for threshold-based routing was {summary['review_threshold']:.2%}."
    story.extend([
        _paragraph("Dietary supplement letters by issue year", "Heading"),
        _supplement_year_table(summary),
        Spacer(1, 6),
        _paragraph("* Partial calendar year. Counts use the collected sample.", "Note"),
        Spacer(1, 8),
        _paragraph("Fields for analyst review", "Heading"),
        _paragraph(review_note),
        _paragraph(
            "Confidence values are heuristic. Later FDA responses or closeout letters may change the regulatory "
            f"status described in an individual letter. Consult the <link href=\"{FDA_ARCHIVE}\" color=\"#0d6670\">FDA warning letters archive</link> for the source.",
            "Note",
        ),
    ])
    document.build(story, onFirstPage=_folio, onLaterPages=_folio)
