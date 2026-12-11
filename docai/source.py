"""Acquire public FDA Warning Letters with a persistent, origin-paced cache."""

from __future__ import annotations

import hashlib
import json
import math
import re
import tempfile
import time
import unicodedata
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

from .frame import ACQUISITION_SEED, HISTORICAL_ACQUISITION_ORDER, PUBLIC_ACQUISITION_ORDER, select_sample
from .privacy import (
    OMITTED_RECIPIENT, PREVIOUS_SOURCE_MAP, PRIVACY_POLICY, PRIVATE_SOURCE_MAP, PROTECTED_DIGEST_METHOD,
    ReviewedNames, individual_name, load_reviewed_names, private_source_ids, publish_source_record,
    redact_letter_body, redact_public_text,
    redact_recipient_references,
)
from .search import _csv_rows
from .snapshot import FRAME, publish_snapshot, validate_output_paths

ORIGIN = 'https://www.fda.gov'
LETTER_PATH = '/inspections-compliance-enforcement-and-criminal-investigations/warning-letters/'
ARCHIVE_PATH = (
    '/inspections-compliance-enforcement-and-criminal-investigations/'
    'compliance-actions-and-activities/warning-letters'
)
ARCHIVE_URL = ORIGIN + ARCHIVE_PATH
ROBOTS_URL = ORIGIN + '/robots.txt'
POLICY_URL = ORIGIN + '/about-fda/about-website/website-policies'
AGENT_NAME = 'WarningLetterWorkbench'
USER_AGENT = f'{AGENT_NAME}/0.1 (offline regulatory document research)'
PAGE_SIZE = 100
MIN_DELAY = 30.0
ROBOTS_MAX_AGE = 24 * 60 * 60
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_CACHE_BYTES = 4 * 1024**3

_LETTER_PAGE_PATH = re.compile(re.escape(LETTER_PATH) + r'[A-Za-z0-9-]+/?')
_DATE = re.compile(r'\bdatetime=["\'](\d{4}-\d{2}-\d{2})', re.IGNORECASE)
_LINK = re.compile(r'<a\s+[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
_SETTINGS = re.compile(r'<script\b[^>]*data-drupal-selector="drupal-settings-json"[^>]*>(.*?)</script>', re.DOTALL)
_TAG = re.compile(r'<[^>]+>')
_EMAIL = re.compile(r'[\w.+%\-]+@[a-z0-9\-]+(?:\.[a-z0-9\-]+)+', re.IGNORECASE)
_CJK = re.compile(r'[\u1100-\u11ff\u2e80-\u30ff\u31c0-\u31ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff\U00020000-\U000323af]+')
_HEADER = re.compile(r'^(?:warning letter\b|marcs[- ]cms\b|reference\s*(?:number|no\.?|#)[:\s]|'
                     r'(?:January|February|March|April|May|June|July|August|September|October|November|December) '
                     r'\d{1,2},? \d{4}$)', re.IGNORECASE)
_SALUTATION = re.compile(r'^(?:dear|to)\s+.{1,140}[:;,]$', re.IGNORECASE)
_SIGNOFF = re.compile(r'^(?:sincerely|respectfully|very truly yours|regards|/s/|/s/\s+\w.+)[,. ]*$', re.IGNORECASE)
_DIVIDER = re.compile(r'^(?:_{3,}|footnotes?:?|references?:?)$', re.IGNORECASE)
_CFR = re.compile(r'\b(?:title\s+)?21\s+(?:c\.?\s*f\.?\s*r\.?\b|code of federal regulations)', re.IGNORECASE)
_HTML_DIVIDER = '\x00'
_QUOTATION = re.compile(r'["“”][^"“”]+["“”]|‘[^‘’]+[‘’]')
_MULTILINE_QUOTATION = re.compile(
    r'^[•o \t-]*“[^“”\n]*\n(?:[^“”\n]*\n){0,15}[^“”\n]*”(?=[.?! \t]*(?:\[from [^\]\n]+\])?$)',
    re.MULTILINE,
)
_ATTRIBUTED_EXCERPT = re.compile(
    r'^[•o\s-]*["“”‘].*(\[from (?:your|(?:(?:the|a) )?(?:product label|product packaging|carton|label|box|website))\b[^\]]*\])',
    re.IGNORECASE,
)
_TRANSLATION = re.compile(r'\b(?:translated (?:to|as|from [^:]{1,30})|(?:english )?translation)\s*:\s*.+$',
                          re.IGNORECASE)
# The Amgen letter at this specific source revision copies two passages of the
# sponsor's prescribing information without quote markup. Indices are one-based.
_COPIED_LABEL_PARAGRAPHS = {
    '0ec6605e4d17ee2accfbc26be94feceb5a73e33ac0818119bce6274826f0b56b': (4, 5, 6, 7, 8, 20, 21, 22, 23),
}


def _redact_excerpt(text: str) -> str:
    attributed = _ATTRIBUTED_EXCERPT.search(text)
    if attributed:
        return f'[attributed excerpt omitted] {attributed[1]}{text[attributed.end():]}'
    return _TRANSLATION.sub('[translated text omitted]', _QUOTATION.sub('[quoted text omitted]', text))


def _redact_paragraph_quotes(paragraphs: list[str]) -> list[str]:
    multiline = _MULTILINE_QUOTATION.sub(
        lambda span: '\n'.join(['[quoted text omitted]'] * (span[0].count('\n') + 1)),
        '\n'.join(paragraphs),
    )
    return [_redact_excerpt(text) for text in multiline.split('\n')] if paragraphs else []


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def clean_text(text: str) -> str:
    text = unicodedata.normalize('NFKC', text.replace('\xa0', ' '))
    text = _CJK.sub(' ', text)
    text = _EMAIL.sub('[email omitted]', text)
    return ' '.join(text.split())


def _html_cell(text: str) -> str:
    return clean_text(unescape(_TAG.sub(' ', text)))


def _date_cell(text: str) -> str | None:
    match = _DATE.search(text)
    if match:
        return date.fromisoformat(match[1]).isoformat()
    return None


def _is_origin(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.scheme == 'https' and parsed.netloc == 'www.fda.gov'


def _canonical_letter_url(href: str) -> str | None:
    parsed = urlsplit(urljoin(ORIGIN, unescape(href)))
    canonical = ORIGIN + parsed.path.rstrip('/')
    if not _is_origin(parsed.geturl()) or not parsed.path.startswith(LETTER_PATH) or parsed.path == LETTER_PATH:
        return None
    return canonical


def archive_page_url(archive_html: bytes, start: int) -> str:
    """Build the same read-only query as the archive table, ordered by issue date."""
    match = _SETTINGS.search(archive_html.decode('utf-8'))
    if not match:
        raise ValueError('FDA archive no longer exposes Drupal table settings')
    settings = json.loads(match[1])
    for table in settings.get('datatables', {}).values():
        ajax = table.get('ajax', {})
        base = ajax.get('data', {})
        if base.get('view_name') == 'warning_letter_solr_index':
            endpoint = urljoin(ORIGIN, ajax['url'])
            break
    else:
        raise ValueError('FDA Warning Letters table settings not found')
    if not _is_origin(endpoint) or urlsplit(endpoint).path != '/datatables/views/ajax':
        raise ValueError('FDA table endpoint changed unexpectedly')
    query = {
        **base,
        'draw': 1,
        'start': start,
        'length': PAGE_SIZE,
        'order[0][column]': 1,
        'order[0][dir]': 'desc',
    }
    for column in range(8):
        prefix = f'columns[{column}]'
        query.update({
            f'{prefix}[data]': column,
            f'{prefix}[name]': '',
            f'{prefix}[searchable]': 'true',
            f'{prefix}[orderable]': 'true',
            f'{prefix}[search][value]': '',
            f'{prefix}[search][regex]': 'false',
        })
    return f'{endpoint}?{urlencode(query)}'


def parse_archive_page(payload: bytes) -> tuple[list[dict], int, int]:
    response = json.loads(payload)
    items = response['data']
    rows = []
    for cells in items:
        if not isinstance(cells, list) or len(cells) < 5:
            raise ValueError('FDA archive row layout changed unexpectedly')
        link = _LINK.search(cells[2])
        issue = _date_cell(cells[1])
        url = _canonical_letter_url(link[1]) if link else None
        if not issue or not url:
            continue
        rows.append({
            'source_url': url,
            'letter_date': issue,
            'posted_date': _date_cell(cells[0]),
            'company': _html_cell(link[2]),
            'office': _html_cell(cells[3]),
            'subject': _html_cell(cells[4]),
        })
    return rows, int(response['recordsFiltered']), len(items)


def read_saved_archive_response(path: Path) -> dict:
    """Read the raw rows and pagination fields from a saved FDA response."""
    repair = 'Save the FDA table response again as UTF-8 JSON.'
    try:
        response = json.loads(path.read_text(encoding='utf-8-sig'))
    except json.JSONDecodeError as error:
        raise ValueError(f'{path.name}: line {error.lineno}, column {error.colno}: invalid JSON. {repair}') from error
    except UnicodeDecodeError as error:
        prefix = error.object[:error.start]
        line = prefix.count(b'\n') + 1
        column = len(prefix.rsplit(b'\n', 1)[-1].decode('utf-8')) + 1
        raise ValueError(f'{path.name}: line {line}, column {column}: invalid UTF-8. {repair}') from error
    if not isinstance(response, dict) or not isinstance(response.get('data'), list):
        raise ValueError(f"{path.name}: line 1, column 'data': expected the FDA list of rows. {repair}")
    return response


def saved_archive_rows(path: Path, data: list, *, require_records: bool = False) -> Iterable[tuple[int, dict[str, str]]]:
    """Read FDA list cells and keep the addresses of their links."""
    repair = 'Save the FDA table response again as UTF-8 JSON.'
    columns = ('Posted Date', 'Letter Issue Date', 'Company Name', 'Issuing Office', 'Subject',
               'Response Letter URL', 'Closeout Letter URL')
    for line, cells in enumerate(data, 1):
        where = f'{path.name}: data row {line}, column'
        if not isinstance(cells, list):
            raise ValueError(f"{where} 'Posted Date': expected a list of cells. {repair}")
        if all(cell is None or isinstance(cell, str) and not cell.strip() for cell in cells):
            if require_records:
                raise ValueError(f"{where} 'Posted Date': the saved row is blank. {repair}")
            continue
        if len(cells) < len(columns):
            raise ValueError(f'{where} {columns[len(cells)]!r}: missing field. {repair}')
        row = {}
        for label, cell in zip(columns, cells):
            if cell is None:
                cell = ''
            if not isinstance(cell, str):
                raise ValueError(f'{where} {label!r}: expected text or an empty cell. {repair}')
            text = ' '.join(unescape(_TAG.sub(' ', cell)).split())
            if label == 'Posted Date' and text:
                # The displayed posting date can differ from the UTC calendar date.
                row[label] = text
            elif label in ('Posted Date', 'Letter Issue Date'):
                stamp = _DATE.search(cell)
                row[label] = stamp[1] if stamp else text
            elif label == 'Company Name':
                link = _LINK.search(cell)
                row[label] = text
                row['Warning Letter URL'] = unescape(link[1]).strip() if link else ''
            else:
                link = _LINK.search(cell) if label.endswith(' URL') else None
                row[label] = unescape(link[1]).strip() if link else text
        yield line, row


def read_saved_archive_page(path: Path, response: dict | None = None) -> Iterable[tuple[int, dict[str, str]]]:
    """Read a saved FDA listing response and keep its evidence link addresses."""
    if response is None:
        response = read_saved_archive_response(path)
    yield from saved_archive_rows(path, response['data'])


class _LetterHTML(HTMLParser):
    """Decode text from the detail page's letter container, ignoring page chrome."""

    _VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}
    _BLOCKS = {'br', 'div', 'h2', 'h3', 'h4', 'h5', 'hr', 'li', 'p', 'section', 'td', 'th'}
    _EXCLUDED = {'aside', 'blockquote', 'button', 'dl', 'figure', 'figcaption', 'footer', 'header', 'iframe', 'nav',
                 'noscript', 'script', 'style', 'sup', 'svg'}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool, bool]] = []
        self.scope = 0
        self.skip = 0
        self.fragments: list[str] = []
        self.paragraphs: list[str] = []
        self.found_scope = False

    def _flush(self) -> None:
        text = clean_text(''.join(self.fragments))
        if text:
            self.paragraphs.append(text)
        self.fragments.clear()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get('class') or '').split()
        enters_scope = tag == 'div' and (attributes.get('role') == 'main' or 'field--name-body' in classes)
        excludes = tag in self._EXCLUDED or bool({'address', 'inset-column'} & set(classes))
        if self.scope and not self.skip and (tag in self._BLOCKS or (excludes and tag != 'sup')):
            self._flush()
            if tag == 'hr':
                self.paragraphs.append(_HTML_DIVIDER)
        if tag not in self._VOID:
            self.stack.append((tag, enters_scope, excludes))
            self.scope += enters_scope
            self.skip += excludes
            self.found_scope |= enters_scope

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in self._VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in self._VOID:
            return
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                break
        else:
            return
        if self.scope and not self.skip and (tag in self._BLOCKS or self.stack[index][1]):
            self._flush()
        while len(self.stack) > index:
            _, enters_scope, excludes = self.stack.pop()
            self.scope -= enters_scope
            self.skip -= excludes

    def handle_data(self, data: str) -> None:
        if self.scope and not self.skip:
            self.fragments.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def extract_paragraphs(payload: bytes, *, redact_quotes: bool = True) -> list[str]:
    parser = _LetterHTML()
    parser.feed(payload.decode('utf-8', errors='replace'))
    parser.close()
    if not parser.found_scope:
        return []
    paragraphs = parser.paragraphs
    for index, text in enumerate(paragraphs[:24]):
        if _SALUTATION.fullmatch(text):
            paragraphs = paragraphs[index + 1:]
            break
    else:
        while paragraphs and (_HEADER.match(paragraphs[0]) or paragraphs[0] == _HTML_DIVIDER):
            paragraphs = paragraphs[1:]
    for index, text in enumerate(paragraphs):
        if _SIGNOFF.fullmatch(text):
            paragraphs = paragraphs[:index] + _cfr_footnotes(paragraphs[index + 1:])
            break
    letters = [text for text in paragraphs if text != _HTML_DIVIDER and not _DIVIDER.fullmatch(text)]
    if redact_quotes:
        # Quoted product copy and other company statements can retain third-party
        # rights. Preserve paragraph locations while omitting visible quotations.
        redacted = _redact_paragraph_quotes(letters)
        for index in _COPIED_LABEL_PARAGRAPHS.get(digest(payload), ()):
            redacted[index - 1] = '[reproduced labeling omitted]'
        return redacted
    return letters


def _cfr_footnotes(paragraphs: list[str]) -> list[str]:
    """Retain CFR notes behind a divider without copying the signatory block."""
    for index, text in enumerate(paragraphs):
        if text == _HTML_DIVIDER or _DIVIDER.fullmatch(text):
            return [note for note in paragraphs[index + 1:] if _CFR.search(note)]
    return []


def normalize_letter(row: dict, payload: bytes, *, reviewed_names: ReviewedNames | None = None) -> dict | None:
    details = payload.decode('utf-8', errors='replace')
    label = re.search(r'''<p\b[^>]*class=["'][^"']*\bcontent-type-label\b[^"']*["'][^>]*>\s*([^<]+)''',
                      details, re.I)
    if label and _html_cell(label[1]).upper() != 'WARNING LETTER':
        return None
    product = _definition(details, 'Product')
    office = _definition(details, 'Issuing Office')
    header = re.search(r'<h1\b[^>]*\bclass="[^"]*\bcontent-title\b[^"]*"[^>]*>(.*?)</h1>', details, re.DOTALL)
    issue = _date_cell(header[1]) if header else None
    if not label and not (issue and (office or product)):
        return None
    paragraphs = extract_paragraphs(payload)
    if sum(map(len, paragraphs)) < 150:
        return None
    letter_page = {}
    if header:
        company = _html_cell(re.split(r'<span\b', header[1], maxsplit=1)[0])
        if company:
            letter_page['company'] = company
        if issue:
            letter_page['letter_date'] = issue
    if office:
        letter_page['office'] = office
    archive_label = row.get('company') or ''
    detail_label = letter_page.get('company', '')
    archive_individual = individual_name(archive_label, reviewed_names=reviewed_names)
    detail_individual = individual_name(detail_label, reviewed_names=reviewed_names)
    individual = archive_individual or detail_individual
    recipient_labels = (archive_label, detail_label) if individual else ()
    public_row = {
        key: (
            redact_recipient_references(
                redact_public_text(value, individual, reviewed_names=reviewed_names),
                recipient_labels, reviewed_names=reviewed_names,
            )
            if key in {'company', 'subject', 'office'} and isinstance(value, str)
            else value
        )
        for key, value in row.items()
    }
    if archive_individual:
        public_row['company'] = OMITTED_RECIPIENT
    if detail_individual:
        letter_page['company'] = OMITTED_RECIPIENT
    public_body = [
        redact_recipient_references(paragraph, recipient_labels, reviewed_names=reviewed_names)
        for paragraph in redact_letter_body(paragraphs, individual, reviewed_names=reviewed_names)
    ]
    normalized = {**public_row, 'paragraphs': public_body, 'source_sha256': digest(payload)}
    if product:
        normalized['fda_product'] = product
    if letter_page:
        normalized['letter_page'] = letter_page
    return normalized


def _definition(html: str, label: str) -> str:
    pattern = rf'<dt\b[^>]*>\s*{re.escape(label)}:\s*</dt>\s*<dd\b[^>]*>(.*?)</dd>'
    field = re.search(pattern, html, re.IGNORECASE | re.DOTALL)
    return _html_cell(field[1]) if field else ''


class RobotsRuleSet:
    def __init__(self, contents: str) -> None:
        self.parser = RobotFileParser(ROBOTS_URL)
        self.parser.parse(contents.splitlines())
        rate = self.parser.request_rate(AGENT_NAME)
        interval = rate.seconds / rate.requests if rate and rate.requests else 0
        self.delay = max(MIN_DELAY, self.parser.crawl_delay(AGENT_NAME) or 0, interval)

    def permits(self, url: str) -> bool:
        return _is_origin(url) and self.parser.can_fetch(AGENT_NAME, url)


class CrawlPolicyError(ValueError):
    """The requested URL or redirect falls outside FDA crawl rules."""


class InvalidLetterURL(ValueError):
    """The final FDA address is outside the individual warning letter pages."""


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, status, msg, headers, newurl):
        # The client checks and paces redirects before issuing another request.
        return None


def _retry_delay(value: str | None) -> float:
    if not value:
        return 0
    if value.isdigit():
        return float(value)
    try:
        retry_at = parsedate_to_datetime(value)
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        return max(0, retry_at.timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return 0


def _write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f'.{path.name}.', delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(payload)
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _default_pacing_dir() -> Path:
    current = Path.cwd().resolve()
    root = next((path for path in (current, *current.parents) if (path / '.git').exists()), current)
    return root / '.cache' / 'fda-hosts'


def _timer(path: Path, default: float) -> float:
    try:
        seconds = float(path.read_text())
    except FileNotFoundError:
        return default
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError(f'Invalid FDA pacing state: {path.name}')
    return seconds


class FDAClient:
    """Keep cached bodies separate and coordinate requests at the host level."""

    def __init__(self, cache_dir: Path, *, pacing_dir: Path | None = None) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        pace_root = (pacing_dir or _default_pacing_dir()) / urlsplit(ORIGIN).netloc
        pace_root.mkdir(parents=True, exist_ok=True)
        self.opener = build_opener(_NoRedirects())
        self.rules: RobotsRuleSet | None = None
        self._next_request = pace_root / 'next-request'
        self._crawl_delay = pace_root / 'crawl-delay'
        self._lock = pace_root / 'requests.lock'
        self._legacy_next_request = self.cache_dir / 'next-request'

    def path_for(self, url: str) -> Path:
        return self.cache_dir / 'responses' / (digest(url.encode()) + '.body')

    def _schedule(self, delay: float) -> None:
        deadline = max(time.time() + delay, _timer(self._next_request, 0))
        _write(self._next_request, str(deadline).encode())

    def _remember_delay(self, delay: float) -> None:
        previous = _timer(self._crawl_delay, MIN_DELAY)
        if delay > previous:
            _write(self._crawl_delay, str(delay).encode())

    def _download(self, url: str, delay: float) -> tuple[bytes, str]:
        redirects = 0
        retries = 0
        while True:
            if not _is_origin(url) or (url != ROBOTS_URL and (not self.rules or not self.rules.permits(url))):
                raise CrawlPolicyError(f'FDA robots or origin policy disallows {url}')
            delay = max(delay, _timer(self._crawl_delay, MIN_DELAY))
            not_before = max(_timer(self._next_request, 0), _timer(self._legacy_next_request, 0))
            time.sleep(max(0, not_before - time.time()))
            self._schedule(delay)
            request = Request(url, headers={'User-Agent': USER_AGENT})
            try:
                with self.opener.open(request, timeout=45) as response:
                    payload = response.read(MAX_RESPONSE_BYTES + 1)
                    if len(payload) > MAX_RESPONSE_BYTES:
                        raise ValueError(f'FDA response exceeded size limit: {url}')
                    return payload, url
            except HTTPError as exc:
                headers = exc.headers or {}
                if exc.code in {301, 302, 303, 307, 308} and headers.get('Location') and redirects < 3:
                    url = urljoin(url, headers['Location'])
                    redirects += 1
                    exc.close()
                    continue
                retryable = exc.code in {429, 500, 502, 503, 504}
                if retryable:
                    self._schedule(max(delay, _retry_delay(headers.get('Retry-After'))))
                if not retryable or retries >= 2:
                    exc.close()
                    raise
                exc.close()
            except (TimeoutError, URLError):
                if retries >= 2:
                    raise
            retries += 1

    def get(self, url: str) -> bytes:
        return self._get(url)[0]

    def get_letter(self, url: str) -> tuple[bytes, str]:
        """Return the response body and canonical final FDA letter URL."""
        return self._get(url, letter_only=True)

    def _checked_letter_url(self, url: str) -> str:
        if not self.rules.permits(url):
            raise CrawlPolicyError(f'FDA robots or origin policy disallows {url}')
        path = urlsplit(url).path
        if not _LETTER_PAGE_PATH.fullmatch(path):
            raise InvalidLetterURL('FDA redirect did not end at an individual FDA warning letter page.')
        return ORIGIN + path.rstrip('/')

    def _get(self, url: str, *, letter_only: bool = False) -> tuple[bytes, str]:
        import fcntl

        if not _is_origin(url):
            raise CrawlPolicyError(f'Outside FDA origin: {url}')
        with self._lock.open('a') as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            robots_path = self.path_for(ROBOTS_URL)
            if not robots_path.exists() or time.time() - robots_path.stat().st_mtime > ROBOTS_MAX_AGE:
                existing = RobotsRuleSet(robots_path.read_text(encoding='utf-8')) if robots_path.exists() else self.rules
                if existing:
                    self._remember_delay(existing.delay)
                old_delay = _timer(self._crawl_delay, MIN_DELAY)
                raw_robots, _ = self._download(ROBOTS_URL, old_delay)
                if b'user-agent' not in raw_robots.lower():
                    raise ValueError('FDA robots response did not contain crawler directives')
                _write(robots_path, raw_robots)
                new_rules = RobotsRuleSet(raw_robots.decode('utf-8'))
                self._remember_delay(new_rules.delay)
                if new_rules.delay > old_delay:
                    self._schedule(new_rules.delay)
            self.rules = RobotsRuleSet(robots_path.read_text(encoding='utf-8'))
            self._remember_delay(self.rules.delay)
            if not self.rules.permits(url):
                raise CrawlPolicyError(f'FDA robots policy disallows {url}')
            path = self.path_for(url)
            destination = path.with_suffix('.url')
            if path.exists() and (not letter_only or destination.exists()):
                final_url = self._checked_letter_url(destination.read_text(encoding='utf-8')) if letter_only else url
                return path.read_bytes(), final_url
            size = sum(item.stat().st_size for item in path.parent.glob('*.body'))
            replaced_size = path.stat().st_size if path.exists() else 0
            if size - replaced_size + MAX_RESPONSE_BYTES > MAX_CACHE_BYTES:
                raise ValueError('FDA download cache reached the project size limit')
            payload, final_url = self._download(url, self.rules.delay)
            letter_url = self._checked_letter_url(final_url) if letter_only else final_url
            # A response cached before final URLs were recorded must be fetched again for a URL list.
            # Publish its companion URL only after the body is in place, under the same host lock.
            destination.unlink(missing_ok=True)
            _write(path, payload)
            _write(destination, final_url.encode('utf-8'))
            return payload, letter_url


def _inventory(client: FDAClient, start: date, end: date) -> tuple[list[dict], list[dict], int, int]:
    archive = client.get(ARCHIVE_URL)
    rows_by_url: dict[str, dict] = {}
    pages = []
    skipped = 0
    overlaps = 0
    offset = 0
    while True:
        url = archive_page_url(archive, offset)
        payload = client.get(url)
        rows, record_count, raw_count = parse_archive_page(payload)
        skipped += raw_count - len(rows)
        days = [row['letter_date'] for row in rows]
        if days != sorted(days, reverse=True):
            raise ValueError(f'FDA index page at offset {offset} was not sorted by issue date')
        pages.append({
            'offset': offset,
            'rows': raw_count,
            'records_filtered': record_count,
            'newest_issue_date': days[0] if days else None,
            'oldest_issue_date': days[-1] if days else None,
            'sha256': digest(payload),
        })
        for row in rows:
            if start.isoformat() <= row['letter_date'] <= end.isoformat():
                key = row['source_url']
                overlaps += key in rows_by_url
                rows_by_url[key] = row
        offset += raw_count
        if offset >= record_count or (days and days[-1] < start.isoformat()):
            break
        if not raw_count:
            raise ValueError('FDA archive ended before the reported row count')
    return sorted(rows_by_url.values(), key=lambda row: row['source_url']), pages, skipped, overlaps


def _jsonl_bytes(rows: Iterable[dict]) -> bytes:
    return ''.join(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n' for row in rows).encode()


@dataclass
class URLResult:
    line: int
    column: int
    source_url: str = ''
    status: str = 'invalid'
    reason: str = ''
    final_url: str = ''


def _listed_url(text: str, line: int, column: int, seen: dict[str, int], *, location: str) -> URLResult:
    result = URLResult(line, column)
    try:
        parsed = urlsplit(text)
    except ValueError:
        parsed = None
    if parsed is None or parsed.scheme != 'https' or not parsed.netloc or re.search(r'[\s\\\x00-\x1f\x7f]', text):
        result.reason = f'Paste one complete HTTPS FDA warning letter URL {location}.'
    elif parsed.netloc.lower() not in {'fda.gov', 'www.fda.gov'}:
        result.reason = 'Use the original link on fda.gov or www.fda.gov, without credentials or a port.'
    elif not _LETTER_PAGE_PATH.fullmatch(parsed.path):
        result.reason = 'Use the link to an individual FDA warning letter page.'
    else:
        url = ORIGIN + parsed.path.rstrip('/')
        if url in seen:
            result.reason = f'Remove this duplicate of line {seen[url]}.'
        else:
            seen[url] = line
            result.source_url = url
            result.status = 'pending'
    return result


def _read_url_csv(path: Path) -> list[URLResult]:
    results = []
    seen: dict[str, int] = {}
    with closing(_csv_rows(path)) as rows:
        header_line, headers = next(((line, cells) for line, cells in rows if any(cell.strip() for cell in cells)),
                                    (1, []))
        names = [header.strip().casefold() for header in headers]
        columns = [index for index, name in enumerate(names) if name == 'warning letter url']
        if not columns:
            columns = [index for index, name in enumerate(names) if name in {'source_url', 'source url'}]
        if not columns:
            raise ValueError(f'{path.name}: line {header_line}: Add a Warning Letter URL column.')
        if len(columns) > 1:
            raise ValueError(f'{path.name}: line {header_line}, column {columns[1] + 1}: '
                             'Keep one warning letter URL column.')
        index = columns[0]
        for line, cells in rows:
            if not any(cell.strip() for cell in cells):
                continue
            if len(cells) < len(headers):
                results.append(URLResult(line, len(cells) + 1,
                                         reason='Missing field. Keep separators for empty cells.'))
            elif len(cells) > len(headers):
                results.append(URLResult(line, len(headers) + 1,
                                         reason='Unexpected field. Quote values containing commas.'))
            else:
                results.append(_listed_url(cells[index].strip(), line, index + 1, seen, location='in this cell'))
    if not results:
        raise ValueError(f'{path.name}: line {header_line}, column {index + 1}: Add at least one FDA warning letter URL.')
    return results


def _read_url_list(path: Path) -> list[URLResult]:
    results = []
    seen: dict[str, int] = {}
    for number, raw in enumerate(path.read_bytes().splitlines(), 1):
        try:
            line = raw.decode('utf-8-sig' if number == 1 else 'utf-8')
        except UnicodeDecodeError as error:
            results.append(URLResult(number, error.start + 1, reason='Save this line as UTF-8 text.'))
            continue
        text = line.strip()
        if not text:
            continue
        column = len(line) - len(line.lstrip()) + 1
        results.append(_listed_url(text, number, column, seen, location='on this line'))
    if not results:
        raise ValueError(f'{path}: line 1, column 1: Add at least one FDA warning letter URL.')
    return results


def collect_urls(path: Path, cache_dir: Path, output: Path, manifest: Path, *,
                 csv_input: bool = False,
                 pacing_dir: Path | None = None,
                 reviewed_names_path: Path | None = None) -> tuple[list[URLResult], bool]:
    """Collect listed pages and report whether the run published a snapshot."""
    validate_output_paths(output, manifest)
    if path.resolve() in {target.resolve() for target in (output, manifest, manifest.with_name(FRAME))}:
        raise ValueError(f'{path}: Use a URL list separate from the collection outputs.')
    results = _read_url_csv(path) if csv_input else _read_url_list(path)
    pending = [result for result in results if result.status == 'pending']
    if not pending:
        return results, False

    reviewed_names = load_reviewed_names(reviewed_names_path)
    client = FDAClient(cache_dir, pacing_dir=pacing_dir)
    successes: dict[str, dict] = {}
    collected_lines: dict[str, int] = {}
    latest = 0.0
    stopped = ''
    for result in pending:
        if stopped:
            result.status = 'skipped'
            result.reason = stopped
            continue
        result.status = 'failed'
        url = result.source_url
        try:
            payload, final_url = client.get_letter(url)
        except HTTPError as error:
            result.reason = f'HTTP {error.code} from FDA.'
            if error.code in {403, 429}:
                remedy = 'Check FDA access and retry with the same cache.' if error.code == 403 else (
                    'Wait before retrying with the same cache.'
                )
                result.reason += f' {remedy}'
                stopped = f'Collection stopped after FDA returned HTTP {error.code}. {remedy}'
            elif error.code == 404:
                result.reason += ' Check the link in the FDA archive.'
            else:
                result.reason += ' Check the FDA page and retry later.'
        except CrawlPolicyError:
            result.reason = 'Source or redirect disallowed by FDA crawl policy. Check the FDA page directly.'
        except InvalidLetterURL as error:
            result.reason = f'{error} Check the link in the FDA archive.'
        except (TimeoutError, URLError, HTTPException):
            result.reason = 'Request to FDA failed. Retry later.'
        except ValueError:
            result.reason = 'FDA response or collector cache data was invalid. Check the FDA page and cache.'
        else:
            result.final_url = final_url
            if final_url in successes:
                result.status = 'merged'
            else:
                try:
                    letter = normalize_letter({'source_url': final_url}, payload, reviewed_names=reviewed_names)
                except ValueError:
                    result.reason = 'FDA warning letter metadata was invalid. Check the FDA page directly.'
                else:
                    if letter is None:
                        result.reason = 'Unsupported or missing warning letter text. Check the FDA page directly.'
                    else:
                        successes[final_url] = {**letter, 'metadata_source': 'letter_page'}
                        collected_lines[final_url] = result.line
                        latest = max(latest, client.path_for(url).stat().st_mtime)
                        result.status = 'collected'
        if client.rules is None:
            result.reason += ' FDA robots rules could not be loaded. Check FDA access and retry with the same cache.'
            stopped = stopped or 'FDA robots rules could not be loaded. Check FDA access and retry with the same cache.'

    mapping_path = cache_dir / PRIVATE_SOURCE_MAP
    previous_mapping_path = cache_dir / PREVIOUS_SOURCE_MAP
    addresses = ({'source_url': url} for result in pending for url in (result.source_url, result.final_url) if url)
    aliases = private_source_ids(
        addresses, mapping_path,
        detail_rows=successes.values(), previous_mapping_path=previous_mapping_path, reviewed_names=reviewed_names,
    )
    # The requested link itself can expose a protected recipient by redirecting there.
    protected_redirects = [
        {'source_url': result.source_url, 'company': OMITTED_RECIPIENT}
        for result in pending if result.final_url in aliases and result.source_url not in aliases
    ]
    if protected_redirects:
        aliases.update(private_source_ids(protected_redirects, mapping_path, previous_mapping_path=previous_mapping_path,
                                          reviewed_names=reviewed_names))
    for result in pending:
        final_url = aliases.get(result.final_url, result.final_url)
        if result.status == 'merged':
            result.reason = f'Merged into line {collected_lines[result.final_url]} at {final_url}.'
        elif result.status == 'collected' and result.final_url != result.source_url:
            result.reason = f'Redirected to {final_url}.'
        result.final_url = final_url
        result.source_url = aliases.get(result.source_url, result.source_url)
    if successes and not stopped:
        snapshot = _jsonl_bytes(publish_source_record(letter, aliases, reviewed_names=reviewed_names)
                                for letter in successes.values())
        metadata = {
            'collection': 'url-list',
            'crawl_delay_seconds': client.rules.delay,
            'documents': len(successes),
            'privacy_policy': PRIVACY_POLICY,
            'protected_source_sha256': PROTECTED_DIGEST_METHOD,
            'redistribution_policy_url': POLICY_URL,
            'retrieved_at': datetime.fromtimestamp(latest, tz=timezone.utc).isoformat(timespec='seconds'),
            'robots_sha256': digest(client.path_for(ROBOTS_URL).read_bytes()),
            'robots_url': ROBOTS_URL,
            'snapshot_sha256': digest(snapshot),
            'url_list_counts': {
                'requested': len(results),
                'succeeded': len(successes),
                'failed': sum(result.status in {'invalid', 'failed'} for result in results),
                'skipped': sum(result.status == 'skipped' for result in results),
            },
        }
        merged = sum(result.status == 'merged' for result in results)
        if merged:
            metadata['url_list_counts']['merged'] = merged
        manifest_bytes = (json.dumps(metadata, indent=2, sort_keys=True) + '\n').encode()
        publish_snapshot(output, manifest, snapshot, manifest_bytes, b'')
        return results, True
    return results, False


def collect(start: date, end: date, cache_dir: Path, output: Path, manifest: Path, *,
            limit: int | None = None, priority_urls: Iterable[str] = (),
            pacing_dir: Path | None = None, reviewed_names_path: Path | None = None) -> None:
    """Fetch and normalize letters in an inclusive issue-date window.

    Successful responses are reusable across runs. Use a fresh cache to take a new
    archive snapshot. Publish the corpus, manifest, and frame as one version.
    """
    if end < start:
        raise ValueError('start must be on or before end')
    if limit is not None and limit < 1:
        raise ValueError('limit must be positive')
    reviewed_names = load_reviewed_names(reviewed_names_path)
    validate_output_paths(output, manifest)
    client = FDAClient(cache_dir) if pacing_dir is None else FDAClient(cache_dir, pacing_dir=pacing_dir)
    population, index_pages, unparsed_index_rows, index_overlaps = _inventory(client, start, end)
    if not population:
        raise ValueError('No FDA Warning Letters matched the requested issue-date range')
    ranks = {url: rank for rank, url in enumerate(priority_urls)}
    mapping_path = cache_dir / PRIVATE_SOURCE_MAP
    previous_mapping_path = cache_dir / PREVIOUS_SOURCE_MAP
    aliases = private_source_ids(population, mapping_path, previous_mapping_path=previous_mapping_path,
                                 reviewed_names=reviewed_names)
    successes = {}
    failures = {}
    latest = client.path_for(ARCHIVE_URL).stat().st_mtime

    def public_url(row: dict) -> str:
        url = row['source_url']
        return aliases.get(url, url)

    def acquire(row: dict) -> None:
        nonlocal latest
        url = row['source_url']
        try:
            payload = client.get(url)
            latest = max(latest, client.path_for(url).stat().st_mtime)
            letter = normalize_letter(row, payload, reviewed_names=reviewed_names)
            if letter is None:
                failures[url] = 'unsupported or missing warning letter text'
            else:
                successes[url] = letter
        except HTTPError as exc:
            if exc.code in {403, 429}:
                raise RuntimeError(f'FDA returned HTTP {exc.code}; stopped rather than continuing requests') from exc
            failures[url] = f'HTTP {exc.code}'
        except (TimeoutError, URLError):
            failures[url] = 'request failed after paced retries'
        except CrawlPolicyError:
            failures[url] = 'source or redirect disallowed by FDA crawl policy'

    expected_size = min(limit, len(population)) if limit is not None else len(population)
    print(f'FDA archive frame: {len(population)} URLs; selected bodies: {expected_size}', flush=True)
    while True:
        by_public_id = {public_url(row): row for row in population}
        selected = select_sample([{'source_url': identifier} for identifier in by_public_id], limit)
        selected_ids = [row['source_url'] for row in selected]
        pending = [by_public_id[identifier] for identifier in selected_ids
                   if by_public_id[identifier]['source_url'] not in successes
                   and by_public_id[identifier]['source_url'] not in failures]
        if not pending:
            break
        pending.sort(key=lambda row: ranks.get(public_url(row), ranks.get(row['source_url'], len(ranks))))
        for row in pending:
            acquire(row)
            print(f'FDA bodies: {len(successes) + len(failures)} attempted; {len(successes)} available', flush=True)
        # A detail page can identify a recipient the archive did not flag. Replay the
        # draw over the updated public frame and fetch only newly selected records.
        aliases = private_source_ids(population, mapping_path, detail_rows=successes.values(),
                                     previous_mapping_path=previous_mapping_path, reviewed_names=reviewed_names)

    selected_rows = [by_public_id[identifier] for identifier in selected_ids]
    published = [publish_source_record(successes[row['source_url']], aliases, reviewed_names=reviewed_names)
                 for row in selected_rows
                 if row['source_url'] in successes]
    if not published:
        raise ValueError('FDA corpus contains no usable HTML letter bodies')
    snapshot = _jsonl_bytes(published)
    thin_population = _jsonl_bytes(
        {'source_url': identifier, 'letter_date': by_public_id[identifier]['letter_date']}
        for identifier in sorted(by_public_id)
    )
    metadata = {
        'acquisition_order': PUBLIC_ACQUISITION_ORDER,
        'archive_landing_sha256': digest(client.path_for(ARCHIVE_URL).read_bytes()),
        'archive_url': ARCHIVE_URL,
        'attempted': len(selected_ids),
        'crawl_delay_seconds': client.rules.delay,
        'documents': len(published),
        'end_date': end.isoformat(),
        'failed': [{'source_url': public_url(row), 'reason': failures[row['source_url']]}
                   for row in selected_rows if row['source_url'] in failures],
        'index_overlap_rows': index_overlaps,
        'index_pages': index_pages,
        'population_file': FRAME,
        'population_sha256': digest(thin_population),
        'population_size': len(population),
        'privacy_policy': PRIVACY_POLICY,
        'protected_source_sha256': PROTECTED_DIGEST_METHOD,
        'redistribution_policy_url': POLICY_URL,
        'retrieved_at': datetime.fromtimestamp(latest, tz=timezone.utc).isoformat(timespec='seconds'),
        'robots_sha256': digest(client.path_for(ROBOTS_URL).read_bytes()),
        'robots_url': ROBOTS_URL,
        'sample_seed': ACQUISITION_SEED if limit is not None else None,
        'selected_urls': selected_ids,
        'snapshot_sha256': digest(snapshot),
        'start_date': start.isoformat(),
        'unparsed_index_rows': unparsed_index_rows,
    }
    manifest_bytes = (json.dumps(metadata, indent=2, sort_keys=True) + '\n').encode()
    publish_snapshot(output, manifest, snapshot, manifest_bytes, thin_population)
