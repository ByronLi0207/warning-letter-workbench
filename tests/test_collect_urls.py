import csv
import json
from io import BytesIO
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from docai import source
from docai.cli import main


def install_fda_fixture(monkeypatch, responses, *, robots=b"User-agent: *\nDisallow: /admin/\n"):
    clock = [source.time.time()]
    requests = []

    def sleep(seconds):
        clock[0] += seconds

    class Opener:
        def open(self, request, timeout):
            url = request.full_url
            requests.append((url, clock[0]))
            response = robots if url == source.ROBOTS_URL else responses[url]
            if isinstance(response, int):
                raise HTTPError(url, response, "Fixture response", None, None)
            if isinstance(response, tuple):
                status, location = response
                raise HTTPError(url, status, "Fixture redirect", {"Location": location}, None)
            return BytesIO(response)

    monkeypatch.setattr(source, "time", SimpleNamespace(time=lambda: clock[0], sleep=sleep))
    monkeypatch.setattr(source, "build_opener", lambda *handlers: Opener())
    return requests


def letter_page(company, date, cfr):
    return f"""
    <p class="content-type-label">Warning Letter</p>
    <h1 class="content-title">{company}<span><time datetime="{date}T12:00:00Z">{date}</time></span></h1>
    <dl><dt>Issuing Office:</dt><dd>Human Foods Program</dd>
      <dt>Product:</dt><dd>Dietary Supplements</dd></dl>
    <div class="field--name-body">
      <p>Following its inspection of your facility, FDA determined that your dietary supplement
        batch records lacked test results. You did not establish specifications under 21 CFR {cfr}.</p>
      <p>Provide your corrective actions and explain how you will verify the revised procedures.</p>
    </div>
    """.encode()


def read_details(output):
    summary, *lines = output.splitlines()
    reader = csv.DictReader(lines)
    assert reader.fieldnames == ["file", "line", "column", "source_url", "status", "reason"]
    return summary, list(reader)


def test_url_collection_is_paced_and_feeds_build_and_search(tmp_path, monkeypatch, capsys):
    prefix = source.ORIGIN + source.LETTER_PATH
    first, second = prefix + "cedar-inlet-nutrition", prefix + "alder-bay-products"
    requests = install_fda_fixture(monkeypatch, {
        first: letter_page("Cedar Inlet Nutrition LLC", "2025-03-20", "111.70"),
        second: letter_page("Alder Bay Products LLC", "2025-03-22", "111.75"),
    }, robots=b"User-agent: *\nCrawl-delay: 45\nRequest-rate: 2/180\n")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "urls.txt").write_text(f"{first}\n{second}\n", encoding="utf-8")

    assert main(["collect", "--urls", "urls.txt"]) == 0
    output = capsys.readouterr()
    assert output.out.splitlines()[0] == "Collected 2 of 2 URL-list entries."
    assert "source_url,status,reason" not in output.out
    assert not output.err
    assert [url for url, _ in requests] == [source.ROBOTS_URL, first, second]
    # Two requests per 180 seconds gives 90 seconds between starts, above the 45-second crawl delay.
    intervals = [later[1] - earlier[1] for earlier, later in zip(requests, requests[1:])]
    assert intervals == [90, 90]

    snapshot = "build/source/fda_letters.jsonl"
    manifest = "build/source/source_manifest.json"
    assert main(["build", "--input", snapshot, "--manifest", manifest, "--output", "build/targets"]) == 0
    output = capsys.readouterr()
    assert output.out.startswith("Extracted 2 letters,")
    rows = {row["source_url"]: row for row in map(json.loads, (tmp_path / "build/targets/letters.jsonl").read_text().splitlines())}
    fields = rows[first]["fields"]
    assert fields["office"]["value"] == "Human Foods Program"
    assert fields["company"]["method"] == "letter_page_metadata"
    assert fields["letter_date"]["evidence"] == ["FDA letter page Letter issue date: 2025-03-20"]
    assert fields["cfr"]["value"] == ["111.70"]
    assert "21 CFR 111.70" in fields["cfr"]["evidence"][0]
    assert main(["search", "--input", "build/targets", "--company", "cedar inlet", "--cfr", "111.70"]) == 0
    output = capsys.readouterr()
    assert "2025-03-20  Cedar Inlet Nutrition LLC" in output.out
    assert "Matched 1 of 2 letters." in output.out


@pytest.mark.parametrize("legacy_cache", [False, True], ids=["fresh-cache", "legacy-cache"])
def test_url_collection_merges_redirects_into_one_searchable_letter(tmp_path, monkeypatch, capsys, legacy_cache):
    prefix = source.ORIGIN + source.LETTER_PATH
    old = prefix + "cedar-inlet-598183-03202025"
    final = prefix + "cedar-inlet-nutrition-598183-03202025"
    page = letter_page("Cedar Inlet Nutrition LLC", "2025-03-20", "111.70")
    requests = install_fda_fixture(monkeypatch, {old: (301, final), final: page})
    monkeypatch.chdir(tmp_path)
    (tmp_path / "urls.txt").write_text(f"{old}\n{final}\n", encoding="utf-8")
    if legacy_cache:
        cached_body = source.FDAClient(tmp_path / ".cache/fda").path_for(old)
        cached_body.parent.mkdir()
        cached_body.write_bytes(page)

    assert main(["collect", "--urls", "urls.txt", "--details"]) == 0
    output = capsys.readouterr()
    summary, details = read_details(output.out)
    assert summary == "Collected 1 of 2 URL-list entries (1 merged)."
    assert [(row["line"], row["source_url"], row["status"]) for row in details] == [
        ("1", old, "collected"), ("2", final, "merged"),
    ]
    assert final in details[0]["reason"]
    assert "line 1" in details[1]["reason"] and final in details[1]["reason"]

    first_run = list(requests)
    assert main(["collect", "--urls", "urls.txt", "--details"]) == 0
    assert capsys.readouterr().out == output.out
    assert requests == first_run

    snapshot = "build/source/fda_letters.jsonl"
    manifest = "build/source/source_manifest.json"
    rows = [json.loads(line) for line in (tmp_path / snapshot).read_text().splitlines()]
    assert [row["source_url"] for row in rows] == [final]
    assert main(["build", "--input", snapshot, "--manifest", manifest, "--output", "build/targets"]) == 0
    assert main(["search", "--input", "build/targets", "--cfr", "111.70"]) == 0
    assert "Matched 1 of 1 letters." in capsys.readouterr().out
    published = json.loads((tmp_path / "build/targets/source-manifest.json").read_text())
    assert published["documents"] == 1
    assert published["url_list_counts"] == {"requested": 2, "succeeded": 1, "failed": 0, "skipped": 0, "merged": 1}


def test_url_collection_protects_a_redirect_to_a_private_source(tmp_path, monkeypatch, capsys, reviewed_names_file):
    prefix = source.ORIGIN + source.LETTER_PATH
    old, final = prefix + "cedar-inlet", prefix + "avery-record"
    install_fda_fixture(monkeypatch, {
        old: (301, final),
        final: letter_page("Cedar Inlet Nutrition LLC", "2025-03-20", "111.70"),
    })
    monkeypatch.chdir(tmp_path)
    (tmp_path / "urls.txt").write_text(f"{old}\n{final}\n", encoding="utf-8")
    reviewed_names = reviewed_names_file("avery record")

    assert main(["collect", "--urls", "urls.txt", "--details", "--reviewed-names", str(reviewed_names)]) == 0
    output = capsys.readouterr().out
    assert old not in output and final not in output
    _, details = read_details(output)
    assert all(row["source_url"].startswith("urn:docai:source:") for row in details)
    row = json.loads((tmp_path / "build/source/fda_letters.jsonl").read_text())
    assert row["source_url"] == details[1]["source_url"]


def test_url_collection_protects_a_failed_redirect_to_private_source(tmp_path, monkeypatch, capsys, reviewed_names_file):
    prefix = source.ORIGIN + source.LETTER_PATH
    old, final = prefix + "cedar-inlet", prefix + "avery-record"
    install_fda_fixture(monkeypatch, {old: (301, final), final: b"<div role='main'>Download the PDF.</div>"})
    monkeypatch.chdir(tmp_path)
    (tmp_path / "urls.txt").write_text(f"{old}\n", encoding="utf-8")
    reviewed_names = reviewed_names_file("avery record")

    assert main(["collect", "--urls", "urls.txt", "--details", "--reviewed-names", str(reviewed_names)]) == 1
    output = capsys.readouterr().out
    assert old not in output and final not in output
    _, details = read_details(output)
    assert details[0]["source_url"].startswith("urn:docai:source:")
    assert details[0]["status"] == "failed"
    assert "missing warning letter text" in details[0]["reason"]


def test_url_collection_rejects_redirect_to_a_non_letter_path(tmp_path, monkeypatch, capsys):
    request = source.ORIGIN + source.LETTER_PATH + "cedar-inlet"
    final = source.ORIGIN + "/other-page"
    install_fda_fixture(monkeypatch, {
        request: (301, final),
        final: letter_page("Cedar Inlet Nutrition LLC", "2025-03-20", "111.70"),
    })
    monkeypatch.chdir(tmp_path)
    (tmp_path / "urls.txt").write_text(f"{request}\n", encoding="utf-8")

    assert main(["collect", "--urls", "urls.txt", "--details"]) == 1
    output = capsys.readouterr()
    summary, details = read_details(output.out)
    assert summary == "Collected 0 of 1 URL-list entries."
    assert details[0]["status"] == "failed"
    assert "individual FDA warning letter" in details[0]["reason"]
    assert not (tmp_path / "build/source/fda_letters.jsonl").exists()


def test_dirty_url_list_reports_physical_lines_and_continues(tmp_path, monkeypatch, capsys):
    prefix = source.ORIGIN + source.LETTER_PATH
    first, missing, blocked, unsupported = [prefix + slug for slug in ("cedar-inlet", "missing", "blocked", "pdf")]
    requests = install_fda_fixture(monkeypatch, {
        first: letter_page("Cedar Inlet Nutrition LLC", "2025-03-20", "111.70"),
        missing: 404,
        unsupported: b"<div role='main'>Download the PDF.</div>",
    }, robots=f"User-agent: *\nDisallow: {source.LETTER_PATH}blocked\n".encode())
    monkeypatch.chdir(tmp_path)
    dirty = [
        ("  HTTPS://FDA.GOV" + source.LETTER_PATH + "cedar-inlet/?from=alerts#page  ").encode(),
        b"  ",
        ("\t" + first).encode(),
        b"  https://www.fda.gov.example.invalid/letter",
        b"\"https://www.fda.gov/letter\" extra",
        b"  \xff",
        missing.encode(),
        blocked.encode(),
        unsupported.encode(),
    ]
    (tmp_path / "dirty.txt").write_bytes(b"\xef\xbb\xbf" + b"\r\n".join(dirty) + b"\r\n")

    assert main(["collect", "--urls", "dirty.txt", "--details"]) == 1
    output = capsys.readouterr()
    summary, details = read_details(output.out)
    assert summary == "Collected 1 of 8 URL-list entries."
    assert {row["file"] for row in details} == {"dirty.txt"}
    assert [(row["line"], row["column"], row["status"]) for row in details] == [
        ("1", "3", "collected"), ("3", "2", "invalid"), ("4", "3", "invalid"), ("5", "1", "invalid"),
        ("6", "3", "invalid"), ("7", "1", "failed"), ("8", "1", "failed"), ("9", "1", "failed"),
    ]
    assert details[0]["source_url"] == first
    assert "duplicate of line 1" in details[1]["reason"]
    assert "Use the original link on fda.gov" in details[2]["reason"]
    assert "Paste one complete HTTPS" in details[3]["reason"]
    assert "Save this line as UTF-8" in details[4]["reason"]
    assert "HTTP 404" in details[5]["reason"]
    assert "FDA crawl policy" in details[6]["reason"]
    assert "missing warning letter text" in details[7]["reason"]
    assert [url for url, _ in requests] == [source.ROBOTS_URL, first, missing, unsupported]

    assert main(["collect", "--urls", "dirty.txt"]) == 1
    output = capsys.readouterr()
    assert "dirty.txt: line 3, column 2: Remove this duplicate of line 1." in output.err
    assert "dirty.txt: line 4, column 3: Use the original link on fda.gov" in output.err


def test_url_collection_stops_after_fda_forbids_requests(tmp_path, monkeypatch, capsys):
    prefix = source.ORIGIN + source.LETTER_PATH
    good, forbidden, skipped = [prefix + slug for slug in ("cedar-inlet", "forbidden", "skipped")]
    requests = install_fda_fixture(monkeypatch, {
        good: letter_page("Cedar Inlet Nutrition LLC", "2025-03-20", "111.70"), forbidden: 403,
    })
    monkeypatch.chdir(tmp_path)
    (tmp_path / "urls.txt").write_text(f"{good}\n{forbidden}\n{skipped}\n", encoding="utf-8")

    assert main(["collect", "--urls", "urls.txt", "--details"]) == 1
    output = capsys.readouterr()
    summary, details = read_details(output.out)
    assert summary == "Collected 1 of 3 URL-list entries."
    assert [row["status"] for row in details] == ["collected", "failed", "skipped"]
    assert "HTTP 403" in details[1]["reason"] and "HTTP 403" in details[2]["reason"]
    assert [url for url, _ in requests] == [source.ROBOTS_URL, good, forbidden]
    assert not (tmp_path / "build/source/fda_letters.jsonl").exists()
    assert "Source snapshot was not updated." in output.err


def test_url_collection_host_stop_leaves_prior_snapshot_active(tmp_path, monkeypatch, capsys):
    prefix = source.ORIGIN + source.LETTER_PATH
    prior, good, forbidden = [prefix + slug for slug in ("alder-bay", "cedar-inlet", "forbidden")]
    requests = install_fda_fixture(monkeypatch, {
        prior: letter_page("Alder Bay Products LLC", "2025-03-22", "111.75"),
        good: letter_page("Cedar Inlet Nutrition LLC", "2025-03-20", "111.70"), forbidden: 403,
    })
    monkeypatch.chdir(tmp_path)
    (tmp_path / "prior.txt").write_text(f"{prior}\n", encoding="utf-8")
    (tmp_path / "urls.txt").write_text(f"{good}\n  {forbidden}\n", encoding="utf-8")
    assert main(["collect", "--urls", "prior.txt"]) == 0
    current = tmp_path / "build/source/.source_manifest.json.snapshots/current"
    previous = current.readlink()

    assert main(["collect", "--urls", "urls.txt"]) == 1
    output = capsys.readouterr()
    assert current.readlink() == previous
    assert "urls.txt: line 2, column 3: HTTP 403 from FDA." in output.err
    assert "retry with the same cache" in output.err
    assert "Source snapshot was not updated." in output.err
    assert [url for url, _ in requests] == [source.ROBOTS_URL, prior, good, forbidden]


def test_partial_url_collection_counts_follow_the_built_letters(tmp_path, monkeypatch, capsys):
    good = source.ORIGIN + source.LETTER_PATH + "cedar-inlet"
    install_fda_fixture(monkeypatch, {good: letter_page("Cedar Inlet Nutrition LLC", "2025-03-20", "111.70")})
    monkeypatch.chdir(tmp_path)
    (tmp_path / "urls.txt").write_text(f"https://fda.gov/wrong-path\n\n{good}\n", encoding="utf-8")

    assert main(["collect", "--urls", "urls.txt", "--details"]) == 1
    assert read_details(capsys.readouterr().out)[0] == "Collected 1 of 2 URL-list entries."
    snapshot = tmp_path / "build/source/fda_letters.jsonl"
    manifest = tmp_path / "build/source/source_manifest.json"
    assert main(["build", "--input", str(snapshot), "--manifest", str(manifest), "--output", "build/targets"]) == 0
    published = json.loads((tmp_path / "build/targets/source-manifest.json").read_text())
    counts = {"requested": 2, "succeeded": 1, "failed": 1, "skipped": 0}
    assert published["url_list_counts"] == json.loads(manifest.read_text())["url_list_counts"] == counts
    assert published["documents"] == counts["succeeded"]


@pytest.mark.parametrize("option", [("--start", "2025-01-01"), ("--end", "2025-12-31"), ("--limit", "1")])
def test_collect_rejects_archive_options_with_url_list(option, capsys):
    with pytest.raises(SystemExit) as error:
        main(["collect", "--urls", "unread.txt", *option])
    assert error.value.code == 2
    assert "collect --urls cannot be combined" in capsys.readouterr().err
