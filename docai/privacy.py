"""Suppress identified personal and direct contact details in public prose."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import tempfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

PHONE = re.compile(
    r"(?<![\w-])(?:\+?1[ .-]*)?(?:\([2-9]\d{2}\)[ .-]*|[2-9]\d{2}[ .-]+)"
    r"[2-9]\d{2}[ .-]+\d{4}(?:\s*(?:ext\.?|x)\s*\d{1,6})?(?![\w-])",
    re.I,
)
LABELED_PHONE = re.compile(
    r"\b(?:telephone|tel\.?|phone|fax|facsimile)(?:\s+number)?\s*[:=]\s*"
    r"(?P<number>\+?\d(?:[\d ()-]*\d))\b",
    re.I,
)
CREDENTIAL = re.compile(
    r"(?<![\w-])(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|"
    r"xox[baprs]-[A-Za-z0-9-]{15,}|sk-(?:(?:proj|svcacct)-[A-Za-z0-9_-]{20,}|[A-Za-z0-9]{48})|"
    r"(?:AKIA|ASIA)[A-Z0-9]{16}|"
    r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----)(?![\w-])"
)
URL = re.compile(r"""https?://[^\s<>"'\])]+""", re.I)
OMITTED_RECIPIENT = "[individual recipient omitted]"
PRIVACY_POLICY = "contact-redaction-v5"
PRIVATE_SOURCE_MAP = "private-source-ids-v2.json"
PREVIOUS_SOURCE_MAP = "private-source-ids.json"
PROTECTED_DIGEST_METHOD = "sha256-public-source-record-v1"
PROTECTED_SOURCE_ID = re.compile(r"urn:docai:source:[0-9a-f]{32}\Z")
SOURCE_PROVENANCE_FIELDS = frozenset({"source_url", "source_sha256", "letter_date", "posted_date"})

_PROSE_LINK = re.compile(r"""https?://[^\s<>"'\])]+|(?<![\w/@])www\.[^\s<>"'\])]+""", re.I)
_NUMBER = r"\d{1,6}[a-z]?(?:-\d{1,6}[a-z]?)?"
_OPERATION_ADDRESS = re.compile(
    rf"\b(?:located\s+at|(?:site|facility|operation|premises|business|warehouse|plant)\s+at|"
    rf"(?:street|site|facility|business|physical)\s+address\s*(?:is|:)?)\s+"
    rf"(?P<address>{_NUMBER}[ \t]+[a-z][^\r\n;!?]{{1,180}}?)"
    r"(?=[.,]?\s+(?:from|between|on|during|where|which)\b|,\s+(?-i:[a-z])|"
    r"(?<!\b[NSEW])(?<!\b[NS][EW])\.(?=\s|$)"
    r"(?!\s*(?:suite|unit|apt|ne|nw|se|sw)\b)|[;!?]|$)",
    re.I,
)
_STREET_ADDRESS = re.compile(
    rf"(?<![\w./-]){_NUMBER}[ \t]+(?:[A-Za-z0-9][\w'’.-]*[ \t]+){{1,6}}?"
    r"(?:avenue|ave|boulevard|blvd|circle|court|ct|drive|dr|highway|hwy|lane|ln|"
    r"parkway|pkwy|road|rd|street|st|terrace|trail|way)\b"
    r"(?:\.?(?:[ \t]+(?:suite|unit|apt\.?|#)[ \t]*[a-z0-9-]+|[ \t]+(?:NE|NW|SE|SW)\b))?"
    r"(?:\.?,[ \t]+(?-i:[A-Z][\w.'’-]*(?:[ \t]+[A-Z][\w.'’-]*){0,4}),"
    r"[ \t]+(?-i:[A-Z][\w'’-]*(?:[ \t]+[A-Z][\w'’-]*){0,2})"
    r"(?:[ \t]+\d{5}(?:-\d{4})?)?)?",
    re.I,
)
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
)
_DAY = r"(?:3[01]|[12]\d|0?[1-9])(?:st|nd|rd|th)?"
_DAY_JOIN = r"(?:[ \t]*[–—-][ \t]*|[ \t]+(?:through|to|and)[ \t]+|,[ \t]*(?:and[ \t]+)?)"
_INSPECTION_DATE = re.compile(
    rf"\b(?:{_MONTH}[ \t]+{_DAY}(?:{_DAY_JOIN}(?:{_MONTH}[ \t]+)?{_DAY})*"
    rf"(?:,?[ \t]+[12]\d{{3}})?|{_DAY}[ \t]+{_MONTH}[ \t]+[12]\d{{3}}|"
    rf"{_MONTH}[ \t]+[12]\d{{3}})\b"
    r"|(?<![\w./-])(?:[12]\d{3}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{2,4})(?![\w/-])",
    re.I,
)

_WORD = re.compile(r"[^\W\d_]+")
_NAME_JOIN = re.compile(r"[\s.'’&\-]*\Z")
_NAME_TOKEN = r"[A-Z][a-zÀ-ÖØ-öø-ÿ]+(?:[-’'][A-Z]?[a-zÀ-ÖØ-öø-ÿ]+)*"
_PERSON_NAME = rf"{_NAME_TOKEN}(?:\s+(?:{_NAME_TOKEN}|[A-Z]\.)){{0,4}}"
_FULL_NAME = rf"{_NAME_TOKEN}(?:\s+(?:{_NAME_TOKEN}|[A-Z]\.)){{1,4}}"
_NAME_BOUNDARY = r"(?=\s*(?:[,;:.!?)]|$)|\s+[a-z])"
_DBA = r"(?i:doing\s+business\s+as|d\s*[/.]?\s*b\s*[/.]?\s*a\.?)"
_DBA_SEPARATOR = re.compile(rf"\s+{_DBA}\s+")
_ORG_SUFFIX = re.compile(
    r"[\s,]+(?:inc(?:orporated)?|l\.?l\.?c\.?|corp(?:oration)?|ltd|limited)\.?\s*$",
    re.I,
)
_ORGANIZATION_WORDS = {
    "associates", "center", "clinic", "co", "company", "corp", "corporation", "dairy",
    "distributors", "enterprise", "enterprises", "farm", "foods", "group", "holdings",
    "imports", "inc", "industries", "lab", "laboratories", "labs", "limited", "llc",
    "llp", "lp", "ltd", "manufacturing", "market", "medical", "pharma", "pharmacy",
    "products", "research", "sales", "shop", "smoke", "solutions", "store", "supplies",
    "systems", "technology", "technologies", "tobacco", "trading", "vape", "vapor",
    "vapors", "wholesale",
}
_TITLED_PERSON = re.compile(
    rf"\b(?:Mr|Mrs|Ms|Miss|Dr|Prof)\.\s+(?P<name>{_PERSON_NAME}){_NAME_BOUNDARY}"
)
_INVESTIGATOR = re.compile(
    rf"\bInvestigator\s+(?P<name>{_PERSON_NAME})"
    r"(?=\s*(?:,|:|$)|\s+(?:found|representing|presented|reviewed|conducted|observed)\b)"
)
_DBA_PERSON = re.compile(rf"(?<!\w)(?P<name>{_FULL_NAME})\s+{_DBA}(?=\s)")
_SOLE_PROPRIETOR = re.compile(
    rf"\b(?i:sole\s+proprietor)\s*[:,]?\s+(?P<name>{_FULL_NAME}){_NAME_BOUNDARY}"
)
_DBA_SLUG = re.compile(r"-(?:dba|d-b-a|doing-business-as)-")
_PROFESSIONAL_RECIPIENT = re.compile(
    r",?\s+(?:M\.?\s*D\.?|D\.?\s*O\.?|D\.?\s*D\.?\s*S\.?|Ph\.?\s*D\.?|"
    r"Pharm\.?\s*D\.?|J\.?\s*D\.?)(?:\s*,\s*[A-Za-z. ]+)?(?:\s*/\s*.+)?$"
)
_CONTACT_START = re.compile(
    r"^(?:attention\s*(?:to)?\s*:|attn\s*:|"
    r"(?:please\s+)?(?:send|direct|submit|address)\s+(?:us\s+)?"
    r"(?:your\s+)?(?:(?:written|electronic)\s+)?(?:response|reply|correspondence)\b|"
    r"you\s+should\s+(?:direct|send)\s+your\s+(?:(?:written|electronic)\s+)?(?:response|reply)\b|"
    r"(?:your|the)\s+(?:firm[’']s\s+)?(?:(?:written|electronic)\s+)?"
    r"(?:response|reply|correspondence)\b[^.!?;\n]{0,180}?\b(?:should|must|may|can|is to)\s+"
    r"(?:be\s+)?(?:sent|addressed|directed|submitted|emailed|mailed)\s+to\b|"
    r"(?:if\s+you\s+have|should\s+you\s+have)\s+(?:any\s+)?(?:further\s+)?questions\b)",
    re.I,
)
_CONTACT_ROLE = (
    r"(?i:(?:acting\s+)?(?:branch|division|section)\s+chief|"
    r"(?:acting\s+)?(?:office|division|branch|district)\s+director|"
    r"(?:consumer\s+safety|regulatory|compliance)\s+(?:officer|specialist|investigator))"
)
_CONTACT_CREDENTIAL = (
    r"(?:M\.?[ \t]*[BDS]\.?(?:[ \t]*A\.?)?|D\.?[ \t]*[OV]\.?(?:[ \t]*M\.?)?|"
    r"Ph\.?[ \t]*D\.?|Pharm\.?[ \t]*D\.?|R\.?[ \t]*Ph\.?|R\.?[ \t]*N\.?|"
    r"J\.?[ \t]*D\.?|MPH|MSc|MA|DDS|PA(?:-C)?|RAC|DPM|DNP|BS|BA|BSc|AS|PMP|"
    r"RD|CPH|CHES|FACOG|DABT|FACP|MSW|LCSW)"
)
_NAMED_CONTACT = re.compile(
    rf"^\s*(?P<name>{_FULL_NAME})\s*,\s*(?:{_CONTACT_CREDENTIAL}|{_CONTACT_ROLE})"
    rf"(?:\s*,\s*(?:{_CONTACT_CREDENTIAL}|{_CONTACT_ROLE}))*\s*[.]?\s*$",
    re.M,
)
_CONTACT_BY_ROLE = re.compile(
    rf"\b{_CONTACT_ROLE}\s*,?\s+(?P<name>{_FULL_NAME}){_NAME_BOUNDARY}"
    rf"|\b(?P<person>{_FULL_NAME})\s*,\s*{_CONTACT_ROLE}\b"
)
_CONTACT_LINE = re.compile(
    rf"^(?:{_CONTACT_ROLE}\s*[,.]?$|"
    r"(?:office|division|center|department)\s+(?:of|for)\s+|"
    r"(?:compliance|regulatory)\s+[a-z][a-z0-9 -]{0,80}\s+branch\s*[,.]?$|"
    r"(?:u\.?\s*s\.?\s+)?food\s+(?:and|&)\s+drug\s+administration\b|"
    r"\d{1,6}\s+[a-z].{2,110}\b(?:avenue|street|drive|road|lane|parkway|suite|"
    r"st\.?|ave\.?|dr\.?)\b|"
    r"(?:building|room|suite|mail stop)\s+[a-z0-9-]+(?:\s*,\s*(?:building|room|suite|mail stop)\s+[a-z0-9-]+)?[.]?$|"
    r"[a-z][a-z. ]+,\s+[a-z][a-z. ]+\s+\d{5}(?:-\d{4})?$|"
    r"(?:sincerely(?:\s+yours)?|(?:best|kind)\s+regards)[,.]?$|"
    r"\{?see appended electronic signature page\}?$|\[(?:email|phone|quoted text) omitted\][.]?$)",
    re.I,
)
_LEGAL_CITATION = re.compile(
    r"\b(?:\d{1,2}\s+C\.?\s*F\.?\s*R\.?|"
    r"\d{1,2}\s+U\.?\s*S\.?\s*C\.?|code of federal regulations)\b",
    re.I,
)
_PUBLIC_RESPONSE_OFFICE = re.compile(r"\bOffice of Prescription Drug Promotion\b", re.I)
_DIGEST_HEX = re.compile(r"[0-9a-fA-F]{64}\Z")


@dataclass(frozen=True, repr=False)
class ReviewedNames:
    """Private exact-name matching data supplied by the collector."""

    _key: bytes
    _fingerprints: frozenset[bytes]

    def matches(self, phrase: str) -> bool:
        digest = hashlib.sha256(phrase.encode("utf-8")).digest()
        return hmac.digest(self._key, digest, "sha256") in self._fingerprints


def load_reviewed_names(path: Path | None) -> ReviewedNames | None:
    if path is None:
        return None
    try:
        configuration = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Reviewed-name configuration must be readable UTF-8 JSON.") from None
    if isinstance(configuration, dict) and configuration.keys() == {"key", "fingerprints"}:
        key = configuration["key"]
        fingerprints = configuration["fingerprints"]
        if (
            isinstance(key, str) and _DIGEST_HEX.fullmatch(key)
            and isinstance(fingerprints, list) and fingerprints
            and all(isinstance(digest, str) and _DIGEST_HEX.fullmatch(digest) for digest in fingerprints)
        ):
            return ReviewedNames(bytes.fromhex(key), frozenset(bytes.fromhex(digest) for digest in fingerprints))
    raise ValueError(
        "Reviewed-name configuration requires a 32-byte hexadecimal key and a nonempty list of "
        "32-byte hexadecimal fingerprints."
    )


def _looks_like_person(name: str) -> bool:
    return not any(word.group().casefold() in _ORGANIZATION_WORDS for word in _WORD.finditer(name))


def individual_name(label: str, *, reviewed_names: ReviewedNames | None = None) -> str | None:
    """Identify a personal recipient from a credential or explicit ownership cue."""
    match = _PROFESSIONAL_RECIPIENT.search(label)
    if match:
        name = label[:match.start()].rstrip(", ")
        if re.fullmatch(_PERSON_NAME, name):
            return name
    for pattern in (_DBA_PERSON, _SOLE_PROPRIETOR):
        if match := pattern.match(label):
            name = match["name"]
            if _looks_like_person(name):
                return name
    owner, *trade = _DBA_SEPARATOR.split(label, maxsplit=1)
    if trade:
        owner = _ORG_SUFFIX.sub("", owner).strip()
        if re.fullmatch(_FULL_NAME, owner) and any(reviewed_person_spans(owner, reviewed_names)):
            return owner
    return None


def _word_phrase(words: list[re.Match[str]]) -> str:
    return " ".join(word.group().casefold() for word in words)


def reviewed_person_spans(text: str, reviewed_names: ReviewedNames | None) -> Iterator[tuple[int, int]]:
    """Find normalized spellings covered by the supplied private review data."""
    if reviewed_names is None:
        return
    words = list(_WORD.finditer(text))
    for index, first in enumerate(words):
        for end in range(index + 1, min(index + 6, len(words))):
            tail = words[end]
            if not _NAME_JOIN.fullmatch(text[words[end - 1].end():tail.start()]):
                break
            phrase = _word_phrase(words[index:end + 1])
            if reviewed_names.matches(phrase):
                yield first.start(), tail.end()


def _identifying_source_link(url: str, reviewed_names: ReviewedNames | None) -> bool:
    decoded = unquote(url)
    if any(reviewed_person_spans(decoded, reviewed_names)):
        return True
    try:
        parsed = urlsplit(decoded)
    except ValueError:
        return False
    if parsed.hostname not in {"www.fda.gov", "fda.gov"} or "/warning-letters/" not in parsed.path:
        return False
    slug = parsed.path.rstrip("/").rsplit("/", 1)[-1].casefold()
    owner, *trade = _DBA_SLUG.split(slug, maxsplit=1)
    words = owner.split("-")
    return bool(trade) and 2 <= len(words) <= 4 and all(word.isalpha() for word in words) and _looks_like_person(owner)


def reviewed_person_link_count(text: str, *, reviewed_names: ReviewedNames | None = None) -> int:
    return sum(_identifying_source_link(match.group(), reviewed_names) for match in URL.finditer(text))


def person_name_spans(text: str, *, reviewed_names: ReviewedNames | None = None) -> Iterator[tuple[int, int]]:
    """Find reviewed names and name forms identified by their surrounding words."""
    spans = set(reviewed_person_spans(text, reviewed_names))
    for pattern in (_TITLED_PERSON, _INVESTIGATOR, _DBA_PERSON, _SOLE_PROPRIETOR, _NAMED_CONTACT, _CONTACT_BY_ROLE):
        for match in pattern.finditer(text):
            name = match.lastgroup
            if _looks_like_person(match[name]):
                spans.add(match.span(name))
    yield from sorted(spans)


def redact_recipient_references(
    text: str, labels: Iterable[str], *, reviewed_names: ReviewedNames | None = None,
) -> str:
    """Remove trading labels that would disclose a protected personal recipient."""
    for label in labels:
        if individual_name(label, reviewed_names=reviewed_names) is None:
            continue
        _, *trade = _DBA_SEPARATOR.split(label, maxsplit=1)
        if trade:
            full_label = trade[0].strip(" ,.")
            short_label = _ORG_SUFFIX.sub("", full_label).strip()
            for term in (full_label, short_label):
                if len(term) >= 4:
                    text = re.sub(rf"(?<!\w){re.escape(term)}(?!\w)", "[trade name omitted]", text, flags=re.I)
    return text


def _protected_identity(row: dict, reviewed_names: ReviewedNames | None) -> bool:
    labels = (
        row.get("company"),
        (row.get("letter_page") or {}).get("company"),
    )
    return _identifying_source_link(row["source_url"], reviewed_names) or any(
        isinstance(label, str) and (
            label == OMITTED_RECIPIENT or "[personal name omitted]" in label
            or individual_name(label, reviewed_names=reviewed_names)
            or any(person_name_spans(label, reviewed_names=reviewed_names))
        )
        for label in labels
    )


def _read_private_source_ids(path: Path) -> dict[str, str]:
    known = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not isinstance(known, dict) or any(
        not isinstance(alias, str) or not PROTECTED_SOURCE_ID.fullmatch(alias) for alias in known.values()
    ) or len(set(known.values())) != len(known):
        raise ValueError("The private source identifier cache is invalid.")
    return known


def private_source_ids(
    rows: Iterable[dict], mapping_path: Path, *, detail_rows: Iterable[dict] = (),
    previous_mapping_path: Path | None = None, reviewed_names: ReviewedNames | None = None,
) -> dict[str, str]:
    """Resolve opaque IDs using the collector's private, persistent cache."""
    import fcntl

    by_url: dict[str, bool] = {}
    for row in chain(rows, detail_rows):
        url = row["source_url"]
        by_url[url] = by_url.get(url, False) or _protected_identity(row, reviewed_names)

    mapping_path.parent.mkdir(parents=True, exist_ok=True)
    with mapping_path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        known = _read_private_source_ids(mapping_path)
        previous = _read_private_source_ids(previous_mapping_path) if previous_mapping_path is not None else {}
        pending = [url for url, protected in by_url.items() if (protected or url in previous) and url not in known]
        if pending:
            reserved = set(known.values()) | set(previous.values())
            for url in pending:
                alias = f"urn:docai:source:{uuid4().hex}"
                while alias in reserved:
                    alias = f"urn:docai:source:{uuid4().hex}"
                known[url] = alias
                reserved.add(alias)
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=mapping_path.parent, delete=False,
            ) as target:
                temporary = Path(target.name)
                try:
                    json.dump(known, target, indent=2, sort_keys=True)
                    target.write("\n")
                    target.close()
                    temporary.replace(mapping_path)
                finally:
                    temporary.unlink(missing_ok=True)
        return {url: known[url] for url in by_url if url in known}


def publish_source_record(
    record: dict, aliases: dict[str, str], *, reviewed_names: ReviewedNames | None = None,
) -> dict:
    """Replace protected source links and labels while preserving evidence positions."""
    url = record["source_url"]
    alias = aliases.get(url)
    recipient_labels = [
        label for label in (record.get("company"), (record.get("letter_page") or {}).get("company"))
        if isinstance(label, str)
    ] if alias else []

    def public_text(value: str, *, provenance: bool = False) -> str:
        safe = redact_public_text(URL.sub(
            lambda match: "[source link withheld]"
            if match.group().rstrip(".,;:") in aliases
            or _identifying_source_link(match.group(), reviewed_names)
            else match.group(),
            value,
        ), reviewed_names=reviewed_names)
        safe = redact_recipient_references(safe, recipient_labels, reviewed_names=reviewed_names)
        if alias and not provenance:
            for start, end, kind in sorted(protected_excerpt_spans(safe), reverse=True):
                safe = safe[:start] + f"[{kind} omitted]" + safe[end:]
        return safe

    published = {
        key: public_text(value, provenance=key in SOURCE_PROVENANCE_FIELDS)
        if isinstance(value, str) and key != "source_url" else value
        for key, value in record.items()
    }
    if "paragraphs" in record:
        published["paragraphs"] = [public_text(paragraph) for paragraph in record["paragraphs"]]
    if record.get("letter_page"):
        published["letter_page"] = {
            key: public_text(value, provenance=key in SOURCE_PROVENANCE_FIELDS)
            if isinstance(value, str) else value
            for key, value in record["letter_page"].items()
        }
    if alias:
        label = f"Protected recipient {alias.rsplit(':', 1)[1][:8].upper()}"
        published["source_url"] = alias
        if "company" in published:
            published["company"] = label
        if "company" in published.get("letter_page", {}):
            published["letter_page"]["company"] = label
        if "source_sha256" in published:
            published["source_sha256"] = protected_source_digest(published)
    return published


def protected_source_digest(record: dict) -> str:
    """Fingerprint the redacted public record using its opaque identifier."""
    projection = {key: value for key, value in record.items() if key != "source_sha256"}
    encoded = json.dumps(projection, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{PROTECTED_DIGEST_METHOD}\n{encoded}".encode("utf-8")).hexdigest()


def _public_agency_link(link: str) -> bool:
    try:
        host = urlsplit(link if "://" in link else f"//{link}").hostname or ""
    except ValueError:
        return False
    return host.rstrip(".").endswith(".gov")


def protected_excerpt_spans(text: str) -> Iterator[tuple[int, int, str]]:
    """Locate precise places, calendar dates, and non-government links in protected prose."""
    # Mask spans in order, retaining offsets so later patterns cannot match inside a URL or address.
    for match in _PROSE_LINK.finditer(text):
        link = match.group().rstrip(".,;:!?")
        start, end = match.start(), match.start() + len(link)
        if not _public_agency_link(link):
            yield start, end, "website"
        text = text[:start] + " " * (end - start) + text[end:]
    for pattern, capture in ((_OPERATION_ADDRESS, "address"), (_STREET_ADDRESS, 0)):
        for match in pattern.finditer(text):
            start, end = match.span(capture)
            yield start, end, "location"
            text = text[:start] + " " * (end - start) + text[end:]
    for match in _INSPECTION_DATE.finditer(text):
        yield *match.span(), "date"


def phone_count(text: str) -> int:
    international = sum(
        len(re.sub(r"\D", "", match["number"])) in range(8, 16)
        for match in LABELED_PHONE.finditer(PHONE.sub("[phone omitted]", text))
    )
    return len(PHONE.findall(text)) + international


def _redact_names(text: str, individual: str | None, reviewed_names: ReviewedNames | None) -> str:
    spans = set(person_name_spans(text, reviewed_names=reviewed_names))
    if individual:
        spans.update(match.span() for match in re.finditer(
            rf"(?<!\w){re.escape(individual)}(?!\w)", text, re.I
        ))
    merged = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    for start, end in reversed(merged):
        text = text[:start] + "[personal name omitted]" + text[end:]
    return text


def redact_public_text(
    text: str, individual: str | None = None, *, reviewed_names: ReviewedNames | None = None,
) -> str:
    text = PHONE.sub("[phone omitted]", text)
    text = LABELED_PHONE.sub(
        lambda match: text[match.start():match.start("number")] + "[phone omitted]"
        if len(re.sub(r"\D", "", match["number"])) in range(8, 16)
        else match.group(),
        text,
    )
    return CREDENTIAL.sub("[credential omitted]", _redact_names(text, individual, reviewed_names))


def starts_contact_block(paragraph: str) -> bool:
    if _LEGAL_CITATION.search(paragraph):
        return False
    standalone = _NAMED_CONTACT.fullmatch(paragraph)
    return bool(_CONTACT_START.search(paragraph) or (standalone and _looks_like_person(standalone["name"])))


def redact_letter_body(
    paragraphs: list[str], individual: str | None, *, reviewed_names: ReviewedNames | None = None,
) -> list[str]:
    """Redact spans or replace contact paragraphs without shifting evidence."""
    published = []
    in_contact_block = False
    for paragraph in paragraphs:
        if starts_contact_block(paragraph) or (
            in_contact_block and _CONTACT_LINE.search(paragraph) and not _LEGAL_CITATION.search(paragraph)
        ):
            office = _PUBLIC_RESPONSE_OFFICE.search(paragraph)
            public_office = f" {office.group()}." if office else ""
            published.append("[response contact details omitted]" + public_office)
            in_contact_block = True
            continue
        in_contact_block = False
        published.append(redact_public_text(paragraph, individual, reviewed_names=reviewed_names))
    return published
