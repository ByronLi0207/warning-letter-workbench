"""Check release files, screenshot text, and optionally all reachable Git history."""

import argparse
from collections import Counter
import csv
from functools import lru_cache
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess

from PIL import Image
from pypdf import PdfReader

from docai import privacy

CJK = re.compile(
    r"[\u1100-\u11ff\u2e80-\u2fdf\u3000-\u30ff\u3100-\u312f"
    r"\u3130-\u318f\u31a0-\u31bf\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff"
    r"\ua960-\ua97f\uac00-\ud7ff\uf900-\ufaff\uff66-\uff9f\U00020000-\U000323af]"
)
LOCAL_PATH = re.compile(r"(?:/" r"Users/|/" r"home/[^/\s]+/|[A-Za-z]:\\Users\\)")
EMAIL = re.compile(r"[\w.+-]+(?:@|%40)[a-z0-9.-]+\.[a-z]{2,63}", re.I)
PNG = b"\x89PNG\r\n\x1a\n"
PLACEHOLDER_COMMIT_EMAIL = "noreply" + "@" + "example.com"
PUBLISHED_COMMIT_EMAIL = "236154802+ByronLi0207" + "@" + "users.noreply.github.com"


class AuditError(ValueError):
    """An audit setup or integrity error whose message contains no source data."""


def _record_text(value, protected_only=False, protected=False):
    if isinstance(value, dict):
        source = value.get("source_url")
        if isinstance(source, str):
            protected = protected or bool(privacy.PROTECTED_SOURCE_ID.fullmatch(source))
        for key, item in value.items():
            if key not in privacy.SOURCE_PROVENANCE_FIELDS:
                yield from _record_text(item, protected_only, protected)
    elif isinstance(value, list):
        for item in value:
            yield from _record_text(item, protected_only, protected)
    elif isinstance(value, str) and (protected or not protected_only):
        yield value


def _audit_records(text):
    """Read released JSON, JSONL, CSV, and the static workbench JSON wrapper."""
    text = text.strip()
    if text.startswith("globalThis.DOCAI = "):
        yield json.loads(text.removeprefix("globalThis.DOCAI = ").removesuffix(";"))
    elif text.startswith(("{", "[")):
        try:
            records = json.loads(text)
        except json.JSONDecodeError:
            for line in text.splitlines():
                if line.lstrip().startswith("{"):
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue
        else:
            yield records
    elif "source_url" in text.split("\n", 1)[0].split(","):
        yield from csv.DictReader(text.splitlines(keepends=True))


def scan_protected_excerpts(text):
    findings = {"protected_locations": 0, "protected_dates": 0, "protected_websites": 0}
    if "urn:docai:source:" in text:
        for record in _audit_records(text):
            for value in _record_text(record, protected_only=True):
                for _, _, kind in privacy.protected_excerpt_spans(value):
                    findings[f"protected_{kind}s"] += 1
    return findings


def scan_response_contacts(text):
    records = list(_audit_records(text))
    values = (value for record in records for value in _record_text(record)) if records else (text,)
    return sum(
        privacy.starts_contact_block(line.strip())
        for value in values for line in value.splitlines()
    )


def scan_text(text, private_terms, *, reviewed_names=None):
    prose = privacy.URL.sub(" ", text)
    folded = text.casefold()
    return {
        "cjk": len(CJK.findall(text)),
        "local_paths": len(LOCAL_PATH.findall(text)),
        "emails": len(EMAIL.findall(text)),
        "private_terms": sum(folded.count(term.casefold()) for term in private_terms if term),
        "phones": privacy.phone_count(text),
        "credentials": len(privacy.CREDENTIAL.findall(text)),
        "person_names": sum(1 for _ in privacy.person_name_spans(prose, reviewed_names=reviewed_names)),
        "person_source_links": privacy.reviewed_person_link_count(text, reviewed_names=reviewed_names),
        "response_contacts": scan_response_contacts(text),
        **scan_protected_excerpts(text),
    }


def ocr_text_from_tsv(result):
    columns = ("page_num", "block_num", "par_num", "line_num")
    rows = csv.DictReader(result.splitlines(), delimiter="\t")
    if not {*columns, "height", "conf", "text"}.issubset(rows.fieldnames or ()):
        raise AuditError("Tesseract did not return word positions and confidence scores.")
    lines = {}
    for row in rows:
        text = row["text"]
        if not text:
            continue
        cjk_count = len(CJK.findall(text))
        if cjk_count:
            # Interface icons can resemble isolated characters even at moderate confidence.
            min_confidence = 80 if cjk_count == 1 else 72
            if float(row["conf"]) < min_confidence or (cjk_count == 1 and int(row["height"]) <= 12):
                text = CJK.sub("", text)
        lines.setdefault(tuple(row[column] for column in columns), []).append(text)
    return "\n".join(" ".join(words) for words in lines.values())


@lru_cache(maxsize=16)
def ocr_png(payload):
    """Recognize screenshot text with the locally provisioned OCR models."""
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng+chi_sim+jpn+kor", "--psm", "11", "tsv"],
            input=payload, capture_output=True, check=True, timeout=30,
        )
    except FileNotFoundError as error:
        raise AuditError("Screenshot auditing requires Tesseract and the English, Chinese, Japanese, and Korean language packs.") from error
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise AuditError("Screenshot OCR failed. Verify the Tesseract language packs.") from error
    if b"Failed loading language" in result.stderr or b"Error opening data file" in result.stderr:
        raise AuditError("A required Tesseract language pack is missing.")
    return ocr_text_from_tsv(result.stdout.decode("utf-8"))


def read_payload(payload, *, ocr=False):
    if payload.startswith(b"%PDF-"):
        pdf = PdfReader(BytesIO(payload))
        text = [str(value) for value in (pdf.metadata or {}).values()]
        for page in pdf.pages:
            text.append(page.extract_text() or "")
            for reference in page.get("/Annots", []):
                annotation = reference.get_object()
                text.extend(str(annotation[key]) for key in ("/Contents", "/T") if key in annotation)
                action = annotation.get("/A")
                if action is not None and "/URI" in action.get_object():
                    text.append(str(action.get_object()["/URI"]))
        return "\n".join(text)
    if payload.startswith(PNG):
        with Image.open(BytesIO(payload)) as image:
            metadata = str(image.info)
        return metadata + ("\n" + ocr_png(payload) if ocr else "")
    return payload.decode("utf-8")


def read_text(path, *, ocr=False):
    return read_payload(path.read_bytes(), ocr=ocr)


def require_full_history():
    repository_type = subprocess.check_output(
        ["git", "rev-parse", "--is-shallow-repository"], text=True, stderr=subprocess.DEVNULL,
    ).strip()
    if repository_type == "true":
        raise AuditError("History audit requires a full Git checkout.")


def reachable_commit_metadata():
    """Read raw identities and root trees without applying mailmap or replace refs."""
    data = subprocess.check_output(
        ["git", "--no-replace-objects", "log", "--all", "--no-mailmap", "-z",
         "--format=%T%x00%an%x00%ae%x00%cn%x00%ce", "HEAD"],
        stderr=subprocess.DEVNULL,
    ).decode("utf-8")
    fields = data.split("\0")
    if fields[-1] or (len(fields) - 1) % 5:
        raise AuditError("Git returned incomplete commit metadata.")
    return [fields[index:index + 5] for index in range(0, len(fields) - 1, 5)]


def historical_paths(trees):
    """Collect distinct paths even if their content was already seen at another name."""
    paths = set()
    for tree in sorted(set(trees)):
        data = subprocess.check_output(
            ["git", "--no-replace-objects", "ls-tree", "--full-tree", "-rz",
             "--name-only", tree],
            stderr=subprocess.DEVNULL,
        ).decode("utf-8")
        paths.update(path for path in data.split("\0") if path)
    return paths


def identity_findings(commits, private_terms, *, reviewed_names=None):
    findings = Counter()
    for _, author_name, author_email, committer_name, committer_email in commits:
        for name, email in ((author_name, author_email), (committer_name, committer_email)):
            findings.update(scan_text(name, private_terms, reviewed_names=reviewed_names))
            if email not in (PLACEHOLDER_COMMIT_EMAIL, PUBLISHED_COMMIT_EMAIL):
                address_findings = scan_text(email, private_terms, reviewed_names=reviewed_names)
                address_findings["emails"] = max(1, address_findings["emails"])
                findings.update(address_findings)
    return findings


def reachable_blobs():
    """Stream unique blobs from the current commit and every reachable ref."""
    object_ids = subprocess.check_output(
        ["git", "--no-replace-objects", "rev-list", "--objects", "--no-object-names", "--all", "HEAD"],
        stderr=subprocess.DEVNULL,
    ).splitlines()
    with subprocess.Popen(
        ["git", "--no-replace-objects", "cat-file", "--batch"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as process:
        try:
            for object_id in object_ids:
                process.stdin.write(object_id + b"\n")
                process.stdin.flush()
                header = process.stdout.readline().split()
                if len(header) != 3 or header[0] != object_id:
                    raise AuditError("Git could not read a reachable object.")
                payload = process.stdout.read(int(header[2]))
                if process.stdout.read(1) != b"\n":
                    raise AuditError("Incomplete Git object in history.")
                if header[1] == b"blob":
                    yield object_id.decode("ascii"), payload
        finally:
            process.stdin.close()
    if process.returncode:
        raise AuditError("Git history scan did not complete.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tracked", action="store_true", help="Scan tracked working-tree files and commit messages")
    parser.add_argument("--tree", type=Path, action="append", default=[], help="Scan an artifact tree")
    parser.add_argument("--history", action="store_true",
                        help="Audit reachable blobs, paths and commit identities in a full checkout")
    parser.add_argument("--ocr", action="store_true", help="Scan visible PNG text with Tesseract")
    parser.add_argument("--reviewed-names", type=Path, help="Private reviewed-name configuration JSON")
    parser.add_argument("--private-term", action="append", default=[],
                        help="Additional private name or identifier to check without printing it")
    args = parser.parse_args(argv)
    if not (args.tracked or args.tree or args.history):
        parser.error("Select --tracked, --history, or an artifact tree.")

    try:
        reviewed_names = privacy.load_reviewed_names(args.reviewed_names)
    except ValueError as error:
        parser.exit(1, f"Audit could not complete: {error}\n")

    def scan(text):
        return scan_text(text, args.private_term, reviewed_names=reviewed_names)

    counts = Counter(scan(""))

    def report(label, findings):
        counts.update(findings)
        if any(findings.values()):
            print(label, json.dumps(findings, sort_keys=True))

    def inspect(label, text):
        path_findings = scan(label)
        findings = Counter(scan(text))
        findings.update(path_findings)
        display = "[file with a flagged name]" if any(path_findings.values()) else label
        report(display, findings)

    try:
        paths = {}
        if args.tracked:
            names = subprocess.check_output(
                ["git", "ls-files", "-z"], stderr=subprocess.DEVNULL,
            ).decode("utf-8").split("\0")
            for name in filter(None, names):
                path = Path(name)
                try:
                    path.lstat()
                except FileNotFoundError:
                    continue
                paths[path] = name
        for root in args.tree:
            if not root.is_dir():
                raise AuditError("Artifact tree does not exist.")
            paths.update((path, path.relative_to(root).as_posix())
                         for path in root.rglob("*") if path.is_file())

        commits = ""
        metadata = []
        historical = set()
        if args.history:
            require_full_history()
            commits = subprocess.check_output(
                ["git", "--no-replace-objects", "log", "--all", "--format=%B", "HEAD"],
                encoding="utf-8", stderr=subprocess.DEVNULL,
            )
            metadata = reachable_commit_metadata()
            historical = historical_paths(commit[0] for commit in metadata)
            report("Git author and committer metadata", identity_findings(
                metadata, args.private_term, reviewed_names=reviewed_names,
            ))
            name_findings = Counter()
            for path in historical:
                name_findings.update(scan(path))
            report("Git historical filenames", name_findings)
        elif args.tracked:
            commits = subprocess.run(
                ["git", "--no-replace-objects", "log", "--format=%B", "HEAD"],
                check=False, capture_output=True, encoding="utf-8",
            ).stdout
        if commits:
            inspect("git commit messages", commits)
        for path, label in sorted(paths.items()):
            inspect(label, read_text(path, ocr=args.ocr))
        blobs = 0
        if args.history:
            for object_id, payload in reachable_blobs():
                inspect(f"Git blob {object_id[:12]}", read_payload(payload, ocr=args.ocr))
                blobs += 1
    except UnicodeDecodeError:
        parser.exit(1, "Audit stopped on data outside UTF-8, PNG, and PDF formats.\n")
    except AuditError as error:
        parser.exit(1, f"Audit could not complete: {error}\n")
    except (OSError, ValueError, subprocess.CalledProcessError):
        parser.exit(1, "Audit could not complete. Check the Git checkout and artifact file formats.\n")

    print(f"Scanned {len(paths)} files, {blobs} unique Git blobs, "
          f"and {int(bool(commits))} commit-message stream.")
    if args.history:
        print(f"Audited raw identities from {len(metadata)} commits and {len(historical)} historical paths.")
    if reviewed_names is not None:
        print("Applied private reviewed-name checks.")
    print("Release audit: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    return int(any(counts.values()))


if __name__ == "__main__":
    raise SystemExit(main())
