import subprocess

from PIL import Image
import pytest

from scripts import audit_release


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], encoding="utf-8",
    )


def commit(repo, message, *, name="{{AUTHOR}}", email=None, author=None):
    git(repo, "add", "-A")
    if email is None:
        email = "noreply" + "@" + "example.com"
    author_option = ("--author", author) if author else ()
    git(repo, "-c", f"user.name={name}", "-c", f"user.email={email}", "-c",
        "commit.gpgSign=false", "commit", "-q", "-m", message, *author_option)


def test_current_tree_audit_rejects_reviewed_name_in_url(tmp_path, monkeypatch, capsys, reviewed_names_file):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    link = "https://www.example.org/" + "-".join(("avery", "record")) + "-09302025"
    (repo / "source.txt").write_text(link, encoding="utf-8")
    commit(repo, "Add source")
    monkeypatch.chdir(repo)
    config = reviewed_names_file("avery record")

    assert audit_release.main(["--tracked"]) == 0
    assert audit_release.main(["--tracked", "--reviewed-names", str(config)]) == 1
    output = capsys.readouterr().out
    assert "person_source_links=1" in output
    assert link not in output


def test_release_audit_uses_context_names_from_the_redactor(tmp_path, capsys):
    surname = "Avery"
    owner = "Briar" + " Owner"
    (tmp_path / "source.txt").write_text(
        "The inspector met Mr." + f" {surname} during the visit.\n"
        "The sole proprietor, " + owner + ", provided the records.\n",
        encoding="utf-8",
    )

    assert audit_release.main(["--tree", str(tmp_path)]) == 1
    output = capsys.readouterr().out
    assert "person_names=2" in output
    assert surname not in output and owner not in output


def test_history_finds_deleted_phone_once_across_two_refs(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    contact = "-".join(("202", "555", "0176"))
    (repo / "note.txt").write_text("Contact " + contact, encoding="utf-8")
    commit(repo, "Add historic note")
    git(repo, "branch", "earlier")
    (repo / "note.txt").write_text("Clean note", encoding="utf-8")
    commit(repo, "Clean current note")
    monkeypatch.chdir(repo)

    assert audit_release.main(["--tracked"]) == 0
    assert audit_release.main(["--tracked", "--history"]) == 1
    output = capsys.readouterr().out
    assert "2 unique Git blobs" in output
    assert "phones=1" in output
    assert contact not in output


def test_history_finds_raw_git_identities_on_a_non_head_branch(tmp_path, monkeypatch, capsys, reviewed_names_file):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "initial.txt").write_text("Clean content", encoding="utf-8")
    commit(repo, "Approved identity")
    git(repo, "switch", "-q", "-c", "historical")
    author = "Avery" + " Record"
    committer = "Briar" + " Owner"
    author_email = "noreply" + "@" + "example.org"
    committer_email = "Noreply" + "@" + "example.com"
    (repo / "historic.txt").write_text("Clean branch content", encoding="utf-8")
    commit(repo, "Branch commit", name=committer, email=committer_email,
           author=f"{author} <{author_email}>")
    git(repo, "switch", "-q", "main")
    (repo / ".mailmap").write_text(
        f"{{{{AUTHOR}}}} <{'noreply' + '@' + 'example.com'}> <{author_email}>\n",
        encoding="utf-8",
    )
    # Keep the mailmap untracked to isolate the raw Git identity check.
    monkeypatch.chdir(repo)
    config = reviewed_names_file(author.casefold(), committer.casefold())

    assert audit_release.main(["--tracked"]) == 0
    assert audit_release.main(["--tracked", "--history", "--reviewed-names", str(config)]) == 1
    output = capsys.readouterr().out
    assert "2 commits" in output
    assert "emails=2" in output
    assert "person_names=2" in output
    assert all(value not in output for value in (author, committer, author_email, committer_email))


def test_history_finds_deleted_filename_with_an_already_seen_blob(tmp_path, monkeypatch, capsys, reviewed_names_file):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    content = "The same clean file content"
    (repo / "clean.txt").write_text(content, encoding="utf-8")
    commit(repo, "Clean filename")
    name = "-".join(("avery", "record")) + "\nattachment.txt"
    historical_path = repo / name
    historical_path.write_text(content, encoding="utf-8")
    commit(repo, "Add historical attachment")
    historical_path.unlink()
    commit(repo, "Remove historical attachment")
    monkeypatch.chdir(repo)
    config = reviewed_names_file("avery record")

    assert audit_release.main(["--tracked"]) == 0
    assert audit_release.main(["--tracked", "--history", "--reviewed-names", str(config)]) == 1
    output = capsys.readouterr().out
    assert "1 unique Git blobs" in output
    assert "2 historical paths" in output
    assert "person_names=1" in output
    assert "avery" not in output and "attachment.txt" not in output


@pytest.mark.parametrize("payload", [None, b"\xff", b"invalid JSON", b'{"key": "secret", "fingerprints": []}'])
def test_audit_rejects_unreadable_or_malformed_reviewed_configuration(tmp_path, capsys, payload):
    config = tmp_path / "private.json"
    if payload is not None:
        config.write_bytes(payload)
    with pytest.raises(SystemExit) as failure:
        audit_release.main(["--tree", str(tmp_path), "--reviewed-names", str(config)])
    report = capsys.readouterr()
    assert failure.value.code == 1
    assert "Reviewed-name configuration" in report.err
    assert str(config) not in report.err and "secret" not in report.err


def test_history_allows_exact_placeholder_metadata(tmp_path, monkeypatch, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "clean.txt").write_text("Clean content", encoding="utf-8")
    commit(repo, "Approved identity")
    monkeypatch.chdir(repo)

    assert audit_release.main(["--history"]) == 0
    assert "emails=0" in capsys.readouterr().out


def test_ocr_includes_visible_screenshot_text(tmp_path, monkeypatch, capsys):
    image = tmp_path / "screenshot.png"
    Image.new("RGB", (8, 8), color="white").save(image)
    calls = []

    def recognize(payload):
        calls.append(payload)
        return "Phone " + "-".join(("202", "555", "0176"))

    monkeypatch.setattr(audit_release, "ocr_png", recognize, raising=False)

    assert audit_release.main(["--tree", str(tmp_path), "--ocr"]) == 1
    assert calls == [image.read_bytes()]
    assert "phones=1" in capsys.readouterr().out


def test_ocr_keeps_legible_script_without_isolated_icon_misreads():
    def row(group, height, confidence, text):
        return f"1\t1\t1\t{group}\t{height}\t{confidence}\t{text}"

    tsv = "\n".join([
        "page_num\tblock_num\tpar_num\tline_num\theight\tconf\ttext",
        row(1, 32, 67, "\u56de"),
        row(2, 10, 89, "\u3068"),
        row(3, 16, 91, "\u4e2d"),
        row(3, 16, 85, "Example"),
    ])
    text = audit_release.ocr_text_from_tsv(tsv)
    assert audit_release.scan_text(text, ())["cjk"] == 1
    assert "\u4e2d Example" in text


def test_export_copies_head_to_new_single_root_repo(tmp_path, monkeypatch):
    from scripts.export_release import export_repository

    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "first.txt").write_text("Removed from release", encoding="utf-8")
    commit(repo, "First")
    (repo / "first.txt").unlink()
    (repo / "public.txt").write_text("Publish this", encoding="utf-8")
    commit(repo, "Current")
    (repo / "private-mapping.json").write_text("Outside HEAD", encoding="utf-8")
    destination = tmp_path / "public-release"
    verified = []
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Inherited Git Name")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "inherited" + "@" + "example.org")

    def verify(root):
        verified.append(root)
        assert git(root, "rev-list", "--all", "--count").strip() == "1"
        assert git(root, "ls-tree", "HEAD", "--name-only").strip() == "public.txt"

    export_repository(repo, destination, audit=verify)

    assert len(verified) == 1
    assert (destination / "public.txt").read_text(encoding="utf-8") == "Publish this"
    assert git(destination, "rev-list", "--all", "--count").strip() == "1"
    assert git(destination, "remote").strip() == ""
    assert git(destination, "show", "-s", "--format=%an").strip() == "ByronLi0207"
    second = tmp_path / "second-release"
    export_repository(repo, second, audit=verify)
    assert git(destination, "rev-parse", "HEAD") == git(second, "rev-parse", "HEAD")
    assert git(repo, "rev-list", "--all", "--count").strip() == "2"


def test_export_refuses_extra_refs_and_tracked_private_configuration(tmp_path):
    from scripts.export_release import export_repository

    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    private = repo / "test-config.json"
    private.write_text("{}", encoding="utf-8")
    commit(repo, "Test tree")
    destination = tmp_path / "publish"
    with pytest.raises(ValueError, match="private reviewed-name configuration"):
        export_repository(repo, destination, reviewed_names=private)

    def add_extra_ref(stage):
        git(stage, "tag", "extra")

    with pytest.raises(ValueError, match="one root commit on refs/heads/main"):
        export_repository(repo, destination, audit=add_extra_ref)
    assert not destination.exists()


def test_release_audit_rejects_protected_site_details_in_static_artifact(tmp_path, capsys):
    import json

    source_id = "urn:docai:source:" + "b" * 32
    location = "781 Example Lane"
    date = "April 14, 2024"
    data = {"records": [{
        "source_url": source_id,
        "fields": {"topics": {"evidence": [
            f"At the facility located at {location}, we conducted an inspection on {date}."
        ]}},
    }]}
    (tmp_path / "data.js").write_text("globalThis.DOCAI = " + json.dumps(data) + ";\n", encoding="utf-8")

    assert audit_release.main(["--tree", str(tmp_path)]) == 1
    output = capsys.readouterr().out
    assert "protected_locations=1" in output
    assert "protected_dates=1" in output
    assert location not in output and date not in output
