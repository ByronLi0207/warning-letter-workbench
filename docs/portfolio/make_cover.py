"""Plot review tasks by field using the checked-in demo exports."""

import csv
from collections import Counter
from pathlib import Path

from figure_style import COLORS, finish, label_bars, new_figure, style_axes

FIELD_NAMES = {
    "topics": "Violation themes",
    "cfr": "21 CFR citations",
    "category": "Product category",
    "company": "Company",
    "letter_date": "Issue date",
    "office": "Issuing office",
}


def main():
    portfolio = Path(__file__).resolve().parent
    docs = portfolio.parent
    with (docs / "letters.jsonl").open(encoding="utf-8") as letters:
        letter_count = sum(1 for line in letters if line.strip())
    with (docs / "review-queue.csv").open(encoding="utf-8", newline="") as queue:
        counts = Counter(row["field"] for row in csv.DictReader(queue))

    fields = sorted(counts, key=lambda field: (-counts[field], FIELD_NAMES[field]))
    values = [counts[field] for field in fields]
    colors = [COLORS["main"] if field == "topics" else COLORS["neutral"] for field in fields]
    fig, ax = new_figure(
        title=f"Violation themes account for {counts['topics']} of {sum(values)} review tasks.",
        subtitle=f"Field review tasks in the frozen sample of {letter_count} FDA warning letters",
        title_chars=64,
    )
    # The bundled font supplies a bold face on every platform.
    for text in fig.texts:
        if text.get_fontweight() == "bold":
            text.set_fontfamily("DejaVu Sans")
    bars = ax.barh([FIELD_NAMES[field] for field in fields], values, color=colors, height=0.42)
    ax.set_xlim(0, max(values) * 1.17)
    ax.set_xticks([])
    ax.margins(y=0.21)
    ax.invert_yaxis()
    style_axes(ax, grid_axis=None)
    ax.tick_params(axis="y", labelsize=11, colors=COLORS["ink"])
    label_bars(ax, bars, fmt="{:.0f}", pad=2)
    finish(
        fig,
        note="The default policy queues the violation-theme field for every letter.",
        source="docs/review-queue.csv and docs/letters.jsonl",
        credit="ByronLi0207/warning-letter-workbench",
        path=portfolio / "cover.png",
    )


if __name__ == "__main__":
    main()
