import json
from datetime import date
from email.message import Message
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

from docai import source


@pytest.fixture(autouse=True)
def isolated_pacing_state(tmp_path, monkeypatch):
    monkeypatch.setattr(source, '_default_pacing_dir', lambda: tmp_path / 'host-state')


LETTER_URL = source.ORIGIN + source.LETTER_PATH + 'example-123-10162025'
ARCHIVE_SETTINGS = {
    'datatables': {
        'letters': {
            'ajax': {
                'url': '/datatables/views/ajax',
                'data': {'view_name': 'warning_letter_solr_index', 'view_dom_id': 'letters'},
            },
        },
    },
}


def sample_row(letter_url=LETTER_URL):
    return [
        '<time datetime="2025-10-31T04:00:00Z">10/31/2025</time>',
        '<time datetime="2025-10-16T04:00:00Z">10/16/2025</time>',
        f'<a href="{letter_url}">Example &amp; Company</a>',
        'Human Foods Program',
        'Food<br>Adulterated',
    ]


def test_archive_endpoint_preserves_fda_datatables_parameters():
    html = '<script data-drupal-selector="drupal-settings-json">' + json.dumps(ARCHIVE_SETTINGS) + '</script>'
    url = source.archive_page_url(html.encode(), 100)
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    assert parsed.hostname == 'www.fda.gov'
    assert parsed.path == '/datatables/views/ajax'
    assert query['start'] == ['100']
    assert query['length'] == ['100']
    assert query['order[0][column]'] == ['1']
    assert query['order[0][dir]'] == ['desc']
    assert query['view_dom_id'] == ['letters']


def test_parse_index_preserves_dates_fields_and_canonical_source():
    response = json.dumps({'recordsFiltered': 2, 'data': [sample_row(), sample_row('https://elsewhere.example/letter')]})
    rows, count, raw_count = source.parse_archive_page(response.encode())
    assert count == 2
    assert raw_count == 2
    assert rows == [{
        'source_url': LETTER_URL,
        'letter_date': '2025-10-16',
        'posted_date': '2025-10-31',
        'company': 'Example & Company',
        'office': 'Human Foods Program',
        'subject': 'Food Adulterated',
    }]


def test_inventory_follows_issue_date_and_deduplicates_a_live_index():
    first = sample_row()
    older = sample_row(LETTER_URL + '-older')
    older[1] = '<time datetime="2025-01-03T05:00:00Z">01/03/2025</time>'
    archive = ('<script data-drupal-selector="drupal-settings-json">' + json.dumps(ARCHIVE_SETTINGS) + '</script>').encode()

    class FixtureClient:
        def get(self, url):
            if url == source.ARCHIVE_URL:
                return archive
            offset = int(parse_qs(urlsplit(url).query)['start'][0])
            return json.dumps({
                'recordsFiltered': 3,
                'data': {0: [first], 1: [first, older]}[offset],
            }).encode()

    population, pages, missing, overlaps = source._inventory(FixtureClient(), date(2025, 7, 1), date(2025, 12, 1))
    assert [row['source_url'] for row in population] == [LETTER_URL]
    assert [page['oldest_issue_date'] for page in pages] == ['2025-10-16', '2025-01-03']
    assert missing == 0
    assert overlaps == 1


def test_letter_parser_keeps_regulatory_text_and_strips_embeds():
    contact = b'someone' + b'@' + b'example.org'
    html = b'''<main><p>Page navigation</p>
    <div class="field--name-body">
      <p>Dear Acme:</p>
      <p>FDA found violations of <a href="https://example.org">21 CFR 111.70</a>.</p>
      <blockquote><p>Third-party web copy.</p></blockquote>
      <p>Product label: "Third-party ad text". Translated to: Text of the claim.</p>
      <p>Another label: &ldquo;Third-party wording with a stray delimiter.&ldquo; [from the carton]</p>
      <p>&ldquo;Outer quote. &ldquo;Nested quote.&rdquo; Final quote.&rdquo; [from your website]</p>
      <p>&ldquo;Unclosed product claim. [from product label]</p>
      <p>&ldquo;Description<br>Promotional sentence.<br>Last line&rdquo;</p>
      <p>Contact <a href="mailto:CONTACT">CONTACT</a>.</p>
      <p><strong>Follow-up</strong><br>Keep records.</p>
      <script>document.write('not FDA letter text');</script>
      <p>Sincerely,</p><p>FDA signatory</p><hr>
      <p><sup>1</sup>See also 21 C.F.R. 111.15.</p>
    </div><p>Page footer</p></main>'''.replace(b'CONTACT', contact)
    assert source.extract_paragraphs(html) == [
        'FDA found violations of 21 CFR 111.70.',
        'Product label: [quoted text omitted]. [translated text omitted]',
        'Another label: [quoted text omitted] [from the carton]',
        '[attributed excerpt omitted] [from your website]',
        '[attributed excerpt omitted] [from product label]',
        '[quoted text omitted]',
        '[quoted text omitted]',
        '[quoted text omitted]',
        'Contact [email omitted].',
        'Follow-up',
        'Keep records.',
        'See also 21 C.F.R. 111.15.',
    ]
    assert 'Third-party ad text' in source.extract_paragraphs(html, redact_quotes=False)[1]


def test_detail_metadata_keeps_fda_product_and_source_hash():
    html = b'''<h1 class="content-title">Example Company<span>
    <time datetime="2025-10-16T00:00:00Z">October 16, 2025</time></span></h1>
    <div role="main"><dl><dt>Product:</dt><dd>Food</dd>
    <dt>Issuing Office:</dt><dd>Human Foods Program</dd></dl>
    <p>This warning letter contains a statement from FDA concerning corrective
    actions identified during the inspection and asks the company to explain how
    it will address violations under the regulations in Title 21 CFR.</p></div>'''
    parsed = source.normalize_letter({'source_url': LETTER_URL}, html)
    assert parsed['letter_page'] == {
        'company': 'Example Company',
        'letter_date': '2025-10-16',
        'office': 'Human Foods Program',
    }
    assert parsed['fda_product'] == 'Food'
    assert parsed['source_sha256'] == source.digest(html)


def test_normalize_rejects_successful_generic_error_page_with_letter_container():
    html = (b'<h1 class="content-title">Page unavailable</h1><div role="main">'
            b'<p>The requested resource is temporarily unavailable. '
            b'Public information and guidance are available elsewhere in the agency archive. '
            b'Please use the search box or check your request and try again later.</p></div>')
    assert len(' '.join(source.extract_paragraphs(html))) > 150
    assert source.normalize_letter({'source_url': LETTER_URL}, html) is None


def test_person_names_and_direct_contact_details_are_omitted_in_place():
    phone = b'+1' + b'(202)' + b'555-' + b' 0176'
    investigator = b'Investigator' + b' Avery Record'
    reviewer = b'Ms.' + b' Emery Review'
    html = b'''<p class="content-type-label">Warning Letter</p><div class="field--name-body">
      <p>Dear Package Recipient:</p>
      <p>INVESTIGATOR found a violation of 21 CFR 211.22 during the
      inspection and reviewed a response from REVIEWER, Quality Lead.</p>
      <p>Please send your response to CONTACT, Compliance Officer, at PHONE,
      Office of Prescription Drug Promotion.</p>
      <p>Office of Compliance</p><p>123 Example Avenue, Suite 4</p>
      <p>See 21 CFR 211.22 for quality control unit responsibilities. Fax: PHONE.</p>
      </div>'''.replace(b'PHONE', phone).replace(b'INVESTIGATOR', investigator).replace(b'REVIEWER', reviewer)
    html = html.replace(b'CONTACT', b'Avery' + b' Record')
    original = source.extract_paragraphs(html, redact_quotes=False)
    parsed = source.normalize_letter({'source_url': LETTER_URL, 'company': 'Example Company'}, html)
    text = '\n'.join(parsed['paragraphs'])
    assert len(parsed['paragraphs']) == len(original)
    assert parsed['source_sha256'] == source.digest(html)
    assert parsed['company'] == 'Example Company'
    assert 'Avery Record' not in text and 'Emery Review' not in text
    assert phone.decode() not in text and '123 Example Avenue' not in text
    assert parsed['paragraphs'][0].startswith('Investigator [personal name omitted]')
    assert 'Office of Prescription Drug Promotion' in parsed['paragraphs'][1]
    assert parsed['paragraphs'][-1].startswith('See 21 CFR 211.22')


def test_individual_recipient_display_is_omitted_but_source_url_preserved():
    recipient = 'Avery M. Record, M.D.'
    html = b'''<p class='content-type-label'>Warning Letter</p><h1 class="content-title">Avery M. Record, M.D.<span>
    <time datetime="2025-10-16T00:00:00Z">October 16, 2025</time></span></h1>
    <div role="main">
      <p>An FDA investigator reviewed the clinical site procedures and found violations
      of 21 CFR 312.60. Avery M. Record supervised the investigational
      activities covered by the inspection and submitted a response.</p>
    </div>'''
    parsed = source.normalize_letter({'source_url': LETTER_URL, 'company': recipient}, html)
    assert parsed['source_url'] == LETTER_URL
    assert parsed['company'] == parsed['letter_page']['company'] == '[individual recipient omitted]'
    assert 'Avery M. Record' not in ' '.join(parsed['paragraphs'])


def test_sample_is_reproducible_and_excludes_nothing_by_input_order():
    rows = [{'source_url': str(number)} for number in range(10)]
    first = source.select_sample(rows, 5)
    assert first == source.select_sample(list(reversed(rows)), 5)
    assert len({row['source_url'] for row in first}) == 5
    assert len(source.select_sample(rows, None)) == 10
    with pytest.raises(ValueError, match='positive'):
        source.select_sample(rows, 0)


def test_delay_uses_robots_crawl_delay_and_checks_paths():
    rules = source.RobotsRuleSet('User-agent: *\nCrawl-delay: 30 # comment\nDisallow: /admin/\n')
    assert rules.delay == 30
    assert rules.permits(LETTER_URL)
    assert not rules.permits(source.ORIGIN + '/admin/foo')


def test_response_cache_resumes_across_instances(tmp_path, monkeypatch):
    downloads = []

    def download(client, url, delay):
        downloads.append((url, delay))
        if url == source.ROBOTS_URL:
            return b'User-Agent: *\nCrawl-delay: 45\n', url
        return b'<main>Archived letter</main>', url

    monkeypatch.setattr(source.FDAClient, '_download', download)
    client = source.FDAClient(tmp_path)
    assert client.get(LETTER_URL) == b'<main>Archived letter</main>'
    assert source.FDAClient(tmp_path).get(LETTER_URL) == b'<main>Archived letter</main>'
    assert downloads == [(source.ROBOTS_URL, 30), (LETTER_URL, 45)]


def test_allowed_letter_redirect_to_disallowed_path_is_never_requested(tmp_path):
    requested = []

    class RedirectOpener:
        def open(self, request, timeout):
            requested.append(request.full_url)
            headers = Message()
            headers['Location'] = '/core/install.php'
            raise HTTPError(request.full_url, 302, 'Found', headers, None)

    client = source.FDAClient(tmp_path)
    client.rules = source.RobotsRuleSet('User-Agent: *\nDisallow: /core/\n')
    client.opener = RedirectOpener()
    with pytest.raises(source.CrawlPolicyError, match='/core/install.php'):
        client._download(LETTER_URL, 30)
    assert requested == [LETTER_URL]


def test_reversed_date_range_stops_before_network(tmp_path):
    with pytest.raises(ValueError, match='start'):
        source.collect(date(2026, 1, 1), date(2025, 1, 1), tmp_path, tmp_path / 'a', tmp_path / 'b')


def test_collect_writes_available_bodies_provenance_and_missing_sources(tmp_path, monkeypatch, reviewed_names_file):
    from docai.cli import main

    missing_url = LETTER_URL + '-missing'
    blocked_url = LETTER_URL + '-redirect'
    archive = ('<script data-drupal-selector="drupal-settings-json">' + json.dumps(ARCHIVE_SETTINGS) + '</script>').encode()
    page = {'recordsFiltered': 3, 'data': [sample_row(), sample_row(missing_url), sample_row(blocked_url)]}
    document = (b'<p class="content-type-label">Warning Letter</p><div role="main">'
                b'<p>' + b'FDA requests corrective actions. ' * 6 +
                b'Avery Record prepared the corrective action plan.</p></div>')
    downloads = []

    def download(client, url, delay):
        downloads.append(url)
        if url == source.ROBOTS_URL:
            return b'User-Agent: *\nCrawl-delay: 30\n', url
        if url == source.ARCHIVE_URL:
            return archive, url
        if 'datatables/views/ajax?' in url:
            return json.dumps(page).encode(), url
        if url == LETTER_URL:
            return document, url
        if url == blocked_url:
            raise source.CrawlPolicyError('Rejected redirect')
        assert url == missing_url
        return b'<div role="main">Download PDF.</div>', url

    monkeypatch.setattr(source.FDAClient, '_download', download)
    cache = tmp_path / 'cache'
    output = tmp_path / 'release' / 'letters.jsonl'
    manifest = tmp_path / 'release' / 'manifest.json'
    reviewed_names = reviewed_names_file('avery record')
    for _ in range(2):
        assert main([
            'collect', '--start', '2025-01-01', '--end', '2025-12-01',
            '--cache', str(cache), '--output', str(output), '--manifest', str(manifest),
            '--reviewed-names', str(reviewed_names),
        ]) == 0
    receipt = json.loads(manifest.read_text())
    row = json.loads(output.read_text())
    assert receipt['documents'] == 1
    assert receipt['attempted'] == receipt['population_size'] == 3
    assert receipt['failed'][0]['source_url'] == missing_url
    assert 'crawl policy' in receipt['failed'][1]['reason']
    assert receipt['snapshot_sha256'] == source.digest(output.read_bytes())
    assert receipt['archive_landing_sha256'] == source.digest(archive)
    assert receipt['crawl_delay_seconds'] == 30
    assert row['source_sha256'] == source.digest(document)
    assert row['paragraphs'][0].endswith('[personal name omitted] prepared the corrective action plan.')
    assert len(downloads) == 7
