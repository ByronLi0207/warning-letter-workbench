"""Extract field values with traceable rule evidence and review routing."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import date

from .taxonomy import CATEGORY_CFR, OFFICE_RULES, PRODUCT_RULES, TOPIC_RULES

FIELDS = ("company", "letter_date", "office", "category", "cfr", "topics")
DEFAULT_THRESHOLD = 0.78

_CFR = r"C\s*\.?\s*F\s*\.?\s*R\b\.?"
_TITLE = re.compile(
    rf"\b(\d{{1,2}})(?:\s*{_CFR}|"
    r"[\s,]+(?:of\s+(?:the\s+)?)?Code of Federal Regulations\b)", re.I,
)
_UNIT = r"\d{1,4}(?:\.\d{1,4}[a-z]?(?:-\d{1,4}(?!\d|\.\d))?)?"
_SUBSECTION = r"\([a-z0-9]{1,6}\)"
_STANDALONE_SUBSECTION = r"\((?:[a-z]|\d{1,6}|[ivxlcdm]{2,6})\)"
_CITATION = (
    rf"(?:(?P<marker>parts?|sections?|secs?\.|§+)\s*)?"
    rf"(?:(?P<unit>{_UNIT})(?P<subsections>(?:{_SUBSECTION})*)|"
    rf"(?P<standalone>(?:{_STANDALONE_SUBSECTION})+))(?![\w(]|\.\d)"
)
_FIRST_CITATION = re.compile(
    rf"[\s,:]*(?:\(\s*CFR\s*\)[\s,:]*)?{_CITATION}",
    re.I,
)
_CITATION_JOIN = r"(?:\s*(?:,|;|and\b|or\b|through\b|to\b|[-–—])\s*)+"
_NEXT_CITATION = re.compile(rf"{_CITATION_JOIN}{_CITATION}", re.I)
_JOIN_ONLY = re.compile(_CITATION_JOIN, re.I)
_UNTITLED_CFR = re.compile(rf"\b{_CFR}", re.I)
_CFR_PREFIX = re.compile(rf"\b{_CFR}[\s,:]*$", re.I)
_SECTION_SIGN = re.compile(rf"(?=§){_CITATION}", re.I)
_SECTION_CUE = re.compile(
    rf"\b(?:found|defined|specified|set forth)\s+(?:in|at)\s+{_CITATION}", re.I,
)
_US_CODE = r"(?:U\s*\.?\s*S\s*\.?\s*C(?:\s*\.?\s*[AS])?\b\.?|United States Code\b)"
_OTHER_AUTHORITY = (
    rf"{_US_CODE}|C\s*\.?\s*C\s*\.?\s*R\b\.?|"
    r"(?:Code(?: of Regulations)?(?! of Federal Regulations\b)|Act|Statutes?|Ordinances?)\b"
)
_INTERNAL_DOCUMENT = (
    r"(?:SOPs?(?:\s+(?:no\.?\s*|#\s*)?[a-z0-9-]*\d[a-z0-9-]*)?|"
    r"standard operating procedures?|operating procedures?|polic(?:y|ies)|manuals?|handbooks?|"
    r"protocols?|agreements?|contracts?|letters?|reports?|guidance|internal (?:sections?|chapters?))\b"
)
_OTHER_SECTION_PREFIX = re.compile(rf"\b(?:{_OTHER_AUTHORITY}|{_INTERNAL_DOCUMENT})[\s,:]*$", re.I)
_OTHER_CFR = rf"(?!21(?=\s*{_CFR}))\d{{1,2}}\s*{_CFR}"
_OTHER_SECTION_SUFFIX = re.compile(
    rf"\s+(?:(?:of|in|under)\s+(?:[\w.'&’\-]+\s+){{0,5}}"
    rf"(?:{_OTHER_AUTHORITY}|{_INTERNAL_DOCUMENT}|{_OTHER_CFR})|"
    rf"\(\s*(?:(?:\d{{1,2}}\s*)?(?:{_OTHER_AUTHORITY})|{_OTHER_CFR}))",
    re.I,
)
_SUBSTANTIVE = re.compile(
    r"\b(?:violations?|failed|failure|deficienc\w+|adulterat\w+|misbrand\w+|unapproved|"
    r"not (?:approved|authorized|in compliance)|in violation|without|did not|has not|"
    r"have not|inadequate|incomplete|lack(?:ing|s)?|must|required|determin\w+|"
    r"observ\w+|contaminat\w+|concern\w+|do not|does not|are not|were not)\b",
    re.I,
)
_RESPONSE = re.compile(
    r"^(?:(?:if |after )?you (?:should )?respond|please (?:respond|notify|send|direct)|"
    r"within fifteen|within 15|\(?(?:enclosures?|cc):|sincerely\b|"
    r"you should take prompt action|this letter is not intended)", re.I,
)
_FOOD_TOPIC_CONTEXT = re.compile("|".join((*PRODUCT_RULES["Food"], r"\bhaccp\b")), re.I)
_CJK = re.compile(
    r"[\u2e80-\u2fdf\u3000-\u30ff\u3100-\u312f\u31a0-\u31bf\u31f0-\u31ff"
    r"\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff"
    r"\U00020000-\U000323af]+"
)
_EMAIL = re.compile(r"[\w.+-]+(?:@|%40)[a-z0-9.-]+\.[a-z]{2,63}", re.I)
_PRODUCT_HEADERS = {
    "food": "Food",
    "food & beverages": "Food",
    "food and beverages": "Food",
    "dietary supplements": "Dietary supplements",
    "drugs": "Drugs",
    "medical devices": "Medical devices",
    "devices": "Medical devices",
    "cosmetics": "Cosmetics",
    "tobacco": "Tobacco",
    "tobacco products": "Tobacco",
    "animal & veterinary": "Veterinary products",
    "biologics": "Biologics",
}
_PRODUCT_HEADER_TERMS = re.compile(
    r"\b(?:" + "|".join(map(re.escape, sorted(_PRODUCT_HEADERS, key=len, reverse=True))) + r")\b",
    re.I,
)
_RECIPIENT_PRODUCT_PREFIX = re.compile(
    r"\b(?:your|these|the firm['’]s)(?:\s+\w+(?:[-‐‑]\w+)*){0,5}\s*$", re.I,
)
_BROAD_PRODUCT_TERMS = {
    "Drugs": {"Dietary supplements", "Veterinary products", "Biologics"},
    "Food": {"Dietary supplements", "Veterinary products"},
}
_DRUG_PROMOTION_OFFICE = re.compile(r"\b(?:office of prescription drug promotion|OPDP)\b", re.I)
_DRUG_APPLICATION = re.compile(
    r"\b(?:new drug application|(?:A?NDA)\s*(?:no\.?\s*|#\s*)?\d{3,})\b", re.I,
)
_NON_CITATION_SUFFIX = re.compile(
    r"(?:\s*[%°]|\s+(?:U\s*\.?\s*S\s*\.?\s*C\b|C\s*\.?\s*F\s*\.?\s*R\b|"
    r"of the (?:FD&C )?Act\b|(?:(?:business|calendar|working)\s+)?days?\b|percent\b|years?\b|"
    r"(?:m?cg|mg|kg|ml|mm|cm|g|l|ppm|ppb|cfu|grams?|milligrams?|micrograms?|"
    r"kilograms?|milliliters?|liters?|ounces?|pounds?)\b|[a-z]+\s+\d{4}\b))",
    re.I,
)


def _text(value: str) -> str:
    text = unicodedata.normalize("NFKC", value)
    text = _EMAIL.sub("[email redacted]", text)
    text = _CJK.sub("[text omitted]", text)
    return " ".join(text.split())


def _excerpt(text: str, position: int = 0, width: int = 210) -> str:
    start = max(0, position - 52)
    return ("..." if start else "") + text[start:start + width] + (
        "..." if len(text) > start + width else ""
    )


def _positioned(paragraph: int, text: str, position: int = 0) -> str:
    return f"Paragraph {paragraph}: {_excerpt(text, position)}"


def _field(value, confidence: float, evidence: list[str], method: str, threshold: float) -> dict:
    return {
        "value": value,
        "confidence": confidence,
        "evidence": list(dict.fromkeys(evidence)),
        "method": method,
        "review_required": confidence < threshold or value is None or value == [],
    }


def _number_key(citation: str) -> tuple:
    return tuple(
        int(chunk) if chunk.isdigit() else chunk for chunk in re.split(r"(\d+)", citation)
    )


def _looks_like_citation(text: str, match: re.Match) -> bool:
    return not (
        _NON_CITATION_SUFFIX.match(text, match.end())
        or _OTHER_SECTION_SUFFIX.match(text, match.end())
    )


def _chain(
    text: str, first: re.Match, *, subsections: set[str] | None = None,
) -> tuple[list[str], int, list[int]]:
    values = []
    unresolved = []
    section_part = None
    subsection_anchor = False
    end = first.start()
    match = first
    while match:
        following = _NEXT_CITATION.match(text, match.end())
        if following and not _looks_like_citation(text, following):
            following = None
        value = match["unit"]
        marker = (match["marker"] or "").lower()
        if match["standalone"]:
            if not subsection_anchor or marker:
                unresolved.append(match.start("standalone"))
                subsection_anchor = False
        elif section_part and "." not in value and not marker.startswith("part"):
            # An attached subsection identifies local section shorthand such as 67(b).
            if match["subsections"]:
                value = f"{section_part}.{value}"
            elif marker or following or re.match(r"\s*(?:$|[.,;)\]])", text[match.end():]):
                unresolved.append(match.start("unit"))
                value = None
                subsection_anchor = False
            else:
                break
        elif "." not in value and match["subsections"]:
            unresolved.append(match.start("unit"))
            value = None
            subsection_anchor = False
        if value is not None:
            values.append(value)
            if subsections is not None and match["subsections"] and "." in match["unit"]:
                subsections.add((value + match["subsections"]).lower())
            section_part = value.split(".", 1)[0] if "." in value else None
            subsection_anchor = section_part is not None
        end = match.end()
        match = following
    return values, end, unresolved


def _context_title(value: str, titles_by_part: dict[str, set[str]], joined_title: str | None) -> str | None:
    titles = titles_by_part.get(value.split(".")[0], set())
    if joined_title:
        return joined_title if titles <= {joined_title} else None
    return next(iter(titles)) if len(titles) == 1 else None


def _prior_title(anchors: list[re.Match], position: int) -> str | None:
    return next((anchor[1] for anchor in reversed(anchors) if anchor.start() < position), None)


def _extract_cfr(
    paragraphs: list[str], *, subsections: set[str] | None = None,
) -> tuple[list[str], list[str], bool, bool]:
    direct = {}
    contextual = {}
    unresolved = []
    titles_by_part: dict[str, set[str]] = {}
    sections = []
    for index, text in enumerate(map(_text, paragraphs), 1):
        anchors = list(_TITLE.finditer(text))
        chain_ends = []
        citation_spans = []
        local_titles: dict[str, set[str]] = {}
        for offset, anchor in enumerate(anchors):
            end = anchors[offset + 1].start() if offset + 1 < len(anchors) else len(text)
            chunk = text[:end]
            if match := _FIRST_CITATION.match(chunk, anchor.end()):
                title = anchor[1]
                values, chain_end, ambiguities = _chain(
                    chunk, match, subsections=subsections if title == "21" else None,
                )
                chain_ends.append((chain_end, title))
                citation_spans.append((anchor.end(), chain_end))
                for value in values:
                    part = value.split(".")[0]
                    titles_by_part.setdefault(part, set()).add(title)
                    local_titles.setdefault(part, set()).add(title)
                    if title == "21":
                        direct.setdefault(value.lower(), _positioned(index, text, anchor.start()))
                if title == "21":
                    unresolved.extend(_positioned(index, text, ambiguity) for ambiguity in ambiguities)
        sections.append((index, text, anchors, chain_ends, citation_spans, local_titles))

    prior_titles = {}
    for index, text, anchors, chain_ends, citation_spans, local_titles in sections:
        # Prefer an anchor in this paragraph or the preceding paragraph over distant mentions.
        candidate_titles = titles_by_part | prior_titles | local_titles
        prior_titles = local_titles
        for acronym in _UNTITLED_CFR.finditer(text):
            if any(anchor.start() <= acronym.start() < anchor.end() for anchor in anchors):
                continue
            next_anchor = next((anchor.start() for anchor in anchors if anchor.start() > acronym.start()), len(text))
            chunk = text[:next_anchor]
            first = _FIRST_CITATION.match(chunk, acronym.end())
            if not first or not _looks_like_citation(chunk, first):
                continue
            joined_title = next((
                title for end, title in reversed(chain_ends)
                if end <= acronym.start() and _JOIN_ONLY.fullmatch(text, end, acronym.start())
            ), None)
            values, end, ambiguities = _chain(chunk, first)
            citation_spans.append((acronym.end(), end))
            prior_title = _prior_title(anchors, acronym.start())
            for value in values:
                title = _context_title(value, candidate_titles, joined_title)
                if not joined_title and prior_title and title != prior_title:
                    title = None
                if title == "21" and value.lower() not in direct:
                    contextual.setdefault(value.lower(), _positioned(index, text, acronym.start()))
                elif title is None:
                    unresolved.append(_positioned(index, text, acronym.start()))
            chain_title = _context_title(values[0], candidate_titles, joined_title) if values else joined_title
            if chain_title in {None, "21"}:
                unresolved.extend(_positioned(index, text, ambiguity) for ambiguity in ambiguities)
            if joined_title:
                chain_ends.append((end, joined_title))

        for sign in _SECTION_SIGN.finditer(text):
            start = sign.start()
            if not sign["unit"] or "." not in sign["unit"] or not _looks_like_citation(text, sign):
                continue
            if any(begin <= start < end for begin, end in citation_spans):
                continue
            values, end, ambiguities = _chain(text, sign)
            citation_spans.append((start, end))
            if _OTHER_SECTION_PREFIX.search(text, 0, start) or _CFR_PREFIX.search(text, 0, start):
                continue
            # A trailing authority can qualify an entire plural section list.
            following = _NEXT_CITATION.match(text, end) if sign["marker"] == "§§" else None
            if following and ";" not in following[0] and _OTHER_SECTION_SUFFIX.match(text, following.end()):
                continue
            # A standalone section sign makes a dotted section plausible. Associate it
            # with Title 21 only when the same part has an unambiguous CFR title.
            prior = _prior_title(anchors, start)
            passage = _positioned(index, text, start)
            for value in values:
                if "." not in value:
                    continue
                title = _context_title(value, candidate_titles, None)
                if title == "21" and prior in {None, "21"}:
                    if value.lower() not in direct:
                        contextual.setdefault(value.lower(), passage)
                elif title in {None, "21"}:
                    unresolved.append(passage)
            if values and _context_title(values[0], candidate_titles, None) == "21":
                unresolved.extend(_positioned(index, text, ambiguity) for ambiguity in ambiguities)

        for match in _SECTION_CUE.finditer(text):
            value = (match["unit"] or "").lower()
            if match["marker"] or not match["subsections"] or "." not in value or value in direct:
                continue
            if (_prior_title(anchors, match.start()) in {None, "21"}
                    and _context_title(value, candidate_titles, None) == "21"):
                contextual.setdefault(value, _positioned(index, text, match.start("unit")))

    evidence = {**direct, **contextual}
    values = sorted(evidence, key=_number_key)
    citations = [f"21 CFR {value} | {evidence[value]}" for value in values]
    citations.extend(f"Unresolved CFR shorthand | {item}" for item in dict.fromkeys(unresolved))
    return values, citations, bool(contextual), bool(unresolved)


def extract_cfr(paragraphs: list[str]) -> tuple[list[str], list[str], bool]:
    """Normalize Title 21 references with source evidence and contextual anchors."""
    values, evidence, contextual, _ = _extract_cfr(paragraphs)
    return values, evidence, contextual


def product_header_categories(header: str) -> tuple[str, ...]:
    """Map FDA product headers to unique categories in source text order."""
    return tuple(dict.fromkeys(
        _PRODUCT_HEADERS[match[0].casefold()] for match in _PRODUCT_HEADER_TERMS.finditer(_text(header))
    ))


def _extract_category(
    paragraphs: list[str], subject: str, office: str, citations: list[str], fda_product: str = ""
) -> tuple[str, float, list[str], bool]:
    subject = _text(subject)
    body = [_text(paragraph) for paragraph in paragraphs]
    parts = {value.split(".")[0] for value in citations}
    signals = {}
    opening_evidence = {}
    for label, rules in PRODUCT_RULES.items():
        score = 0
        evidence = []
        subject_hit = False
        subject_evidence = None
        recipient_evidence = None
        for rule in rules:
            pattern = re.compile(rule, re.I)
            if match := pattern.search(subject):
                subject_hit = True
                score += 9
                subject_evidence = "FDA subject: " + _excerpt(subject, match.start())
                evidence.append(subject_evidence)
            body_hits = []
            for index, paragraph in enumerate(body, 1):
                if match := pattern.search(paragraph):
                    excerpt = _positioned(index, paragraph, match.start())
                    body_hits.append(excerpt)
                    if (recipient_evidence is None and index <= 2 and not _RESPONSE.search(paragraph)
                            and _RECIPIENT_PRODUCT_PREFIX.search(paragraph, max(0, match.start() - 100), match.start())):
                        recipient_evidence = excerpt
            if body_hits:
                score += 3 + min(3, len(body_hits) - 1)
                evidence.extend(body_hits[:2])
        cfr_hits = CATEGORY_CFR.get(label, set()) & parts
        if cfr_hits:
            score += 4
            evidence.append("Associated Title 21 part: " + ", ".join(sorted(cfr_hits)))
        if re.search(OFFICE_RULES.get(label, r"(?!)"), office, re.I):
            score += 2
            evidence.append("FDA issuing office: " + _excerpt(office))
        signals[label] = (score, evidence, subject_hit)
        if primary_evidence := recipient_evidence or subject_evidence:
            opening_evidence[label] = primary_evidence

    header = _text(fda_product)
    header_labels = product_header_categories(header)
    ranked = sorted(signals, key=lambda name: -signals[name][0])
    winner, runner_up = ranked[:2]
    score, evidence, named_in_subject = signals[winner]
    margin = score - signals[runner_up][0]
    if header_labels:
        metadata = ["FDA letter Product field: " + _excerpt(header)]
        header_label = next(label for label in ranked if label in header_labels)
        if len(header_labels) > 1:
            possibilities = "Multiple FDA product categories: " + ", ".join(sorted(header_labels))
            return header_label, 0.65, metadata + [possibilities] + signals[header_label][1][:2], True

        competing = {label: opening_evidence[label] for label in ranked
                     if label != header_label and label in opening_evidence
                     and header_label not in _BROAD_PRODUCT_TERMS.get(label, ())}
        if winner != header_label and score >= 3:
            competing.setdefault(winner, evidence[0])
        if competing:
            proposed = (winner if header_label == "Food" and winner == "Dietary supplements"
                        and score >= 8 else header_label)
            conflict = [f"Competing category signal: {label} | {excerpt}"
                        for label, excerpt in competing.items()]
            return proposed, 0.65, metadata + conflict + signals[proposed][1][:2], True

        if (header_label == "Drugs" and _DRUG_PROMOTION_OFFICE.search(office)
                and not any(map(_DRUG_APPLICATION.search, [subject, *body]))):
            return header_label, 0.65, metadata + [
                "FDA promotion office: " + _excerpt(office) + " | Confirm the underlying product class."
            ] + signals[header_label][1][:2], True

        confidence = 0.98 if header_label == winner and score >= 3 else 0.93
        return header_label, confidence, metadata + signals[header_label][1][:3], False
    if score < 3:
        return "Other / unclear", 0.25, [], False
    if margin < 3:
        return winner, 0.54, evidence[:3] + [
            f"Competing category signal: {runner_up} | {signals[runner_up][1][0]}"
        ], True
    if named_in_subject:
        confidence = 0.94
    elif score >= 8:
        confidence = 0.88
    elif score >= 5:
        confidence = 0.81
    else:
        confidence = 0.64
    return winner, confidence, evidence[:4], False


def extract_topics(
    paragraphs: list[str], subject: str, *, category: str = "",
) -> tuple[list[str], list[str]]:
    """Match allegation phrases in context and attach one evidence item per label."""
    entries = [(0, _text(subject))] + [
        (index, _text(paragraph)) for index, paragraph in enumerate(paragraphs, 1)
    ]
    matches = {}
    for label, rule in TOPIC_RULES.items():
        pattern = re.compile(rule, re.I)
        requires_food_context = category == "Drugs" and label == "Food safety controls"
        for index, text in entries:
            if index and (_RESPONSE.search(text) or not _SUBSTANTIVE.search(text)):
                continue
            if match := pattern.search(text):
                # Sanitation and environmental monitoring also occur in drug manufacturing.
                if requires_food_context and not _FOOD_TOPIC_CONTEXT.search(text):
                    continue
                excerpt = _positioned(index, text, match.start()) if index else (
                    "FDA subject: " + _excerpt(text, match.start())
                )
                matches[label] = f"{label} | {excerpt}"
                break
    return sorted(matches), [matches[label] for label in sorted(matches)]


def extract(source: dict, threshold: float = DEFAULT_THRESHOLD, *, review_all_topics: bool = True) -> dict:
    if not 0 <= threshold <= 1:
        raise ValueError("Review threshold must be between 0 and 1.")
    url = source["source_url"]
    from_letter_page = source.get("metadata_source") == "letter_page"
    metadata = source.get("letter_page", {}) if from_letter_page else source
    metadata_origin = "FDA letter page" if from_letter_page else "FDA archive"
    metadata_method = "letter_page_metadata" if from_letter_page else "archive_metadata"
    fields = {}
    for name, label in (
        ("company", "Company name"),
        ("letter_date", "Letter issue date"),
        ("office", "Issuing office"),
    ):
        raw = metadata.get(name)
        value = _text(raw) if raw else None
        if name == "letter_date" and value:
            try:
                value = date.fromisoformat(value).isoformat()
            except ValueError:
                value = None
        protected_company = name == "company" and url.startswith("urn:docai:source:")
        evidence_prefix = "Published recipient alias" if protected_company else f"{metadata_origin} {label}"
        fields[name] = _field(
            value,
            0.99 if value else 0.0,
            [f"{evidence_prefix}: {value}"] if value else [],
            "privacy_alias" if protected_company else metadata_method,
            threshold,
        )

    paragraphs = source.get("paragraphs", [])
    subject = _text(source.get("subject") or "")
    subsections: set[str] = set()
    citations, cfr_evidence, contextual, unresolved = _extract_cfr(paragraphs, subsections=subsections)
    fields["cfr"] = _field(
        citations, (0.74 if contextual else 0.97) if citations else 0.55,
        cfr_evidence, "title_21_context" if contextual else "title_21_pattern", threshold,
    )
    if subsections:
        fields["cfr"]["subsections"] = sorted(subsections, key=lambda value: (_number_key(value), value))
    if unresolved:
        fields["cfr"].update(
            confidence=0.55, method="title_21_unresolved_shorthand", review_required=True,
        )
    category, confidence, category_evidence, category_ambiguous = _extract_category(
        paragraphs, subject, fields["office"]["value"] or "", citations,
        source.get("fda_product") or "",
    )
    fields["category"] = _field(
        category, confidence, category_evidence, "weighted_product_terms", threshold,
    )
    if category_ambiguous:
        fields["category"].update(method="product_category_ambiguity", review_required=True)
    topics, topic_evidence = extract_topics(paragraphs, subject, category=category)
    fields["topics"] = _field(
        topics, 0.82 if topics else 0.38, topic_evidence, "allegation_phrase_rules", threshold,
    )
    if review_all_topics:
        fields["topics"]["review_required"] = True
    return {
        "id": hashlib.sha256(url.encode("utf-8")).hexdigest()[:16],
        "source_url": url,
        "source_sha256": source["source_sha256"],
        "subject": subject,
        "fields": {name: fields[name] for name in FIELDS},
    }
