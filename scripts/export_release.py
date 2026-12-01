"""Create and audit a one-commit local release from the committed tree."""

import argparse
from pathlib import Path
import os
import subprocess
import sys
import tarfile
import tempfile


def _git_environment():
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return environment | {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def _git(repo, *arguments, environment=None):
    return subprocess.check_output(
        ["git", "-C", str(repo), *arguments],
        text=True, env=environment or _git_environment(),
    )


def _archive_tree(source, revision, destination):
    with subprocess.Popen(
        ["git", "-C", str(source), "archive", "--format=tar", revision],
        stdout=subprocess.PIPE, env=_git_environment(),
    ) as process:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for entry in archive:
                if not (entry.isfile() or entry.isdir()):
                    raise ValueError("The release tree must contain only regular files and directories.")
                archive.extract(entry, path=destination, filter="data")
    if process.returncode:
        raise ValueError("Git could not export the requested revision.")


def _audit_repository(repo, reviewed_names=None):
    command = [sys.executable, "-m", "scripts.audit_release", "--tracked", "--history", "--ocr"]
    if reviewed_names is not None:
        command.extend(("--reviewed-names", str(reviewed_names)))
    subprocess.run(
        command,
        cwd=repo, check=True, env=_git_environment() | {"PYTHONDONTWRITEBYTECODE": "1"},
    )


def export_repository(source, destination, *, audit=None, reviewed_names=None):
    source = source.resolve()
    destination = destination.absolute()
    if destination.resolve().is_relative_to(source):
        raise ValueError("Choose a release directory outside the development repository.")
    if destination.exists() or destination.is_symlink():
        raise ValueError("Choose a new release directory.")
    if _git(source, "status", "--porcelain", "--untracked-files=no").strip():
        raise ValueError("Commit the reviewed changes before exporting the release.")
    if reviewed_names is not None:
        reviewed_names = reviewed_names.resolve(strict=True)
        if reviewed_names.is_relative_to(source) and _git(
            source, "--literal-pathspecs", "ls-files", "--", str(reviewed_names.relative_to(source)),
        ).strip():
            raise ValueError("Keep the private reviewed-name configuration outside tracked release files.")
    revision = _git(source, "rev-parse", "--verify", "HEAD").strip()
    tree = _git(source, "rev-parse", revision + "^{tree}").strip()
    timestamp = _git(source, "show", "-s", "--format=%cI", revision).strip()
    with tempfile.TemporaryDirectory(prefix=".docai-release-", dir=destination.parent) as tmp:
        stage = Path(tmp) / "repo"
        stage.mkdir()
        _archive_tree(source, revision, stage)
        _git(stage, "init", "-q", "--initial-branch=main", "--template=")
        _git(stage, "add", "-f", "-A")
        release_email = "noreply" + "@" + "example.com"
        _git(
            stage, "-c", "user.name=ByronLi0207", "-c", f"user.email={release_email}",
            "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null",
            "commit", "-q", "-m", "Initialize reviewed public release",
            environment=_git_environment() | {
                "GIT_AUTHOR_DATE": timestamp, "GIT_COMMITTER_DATE": timestamp,
            },
        )
        if _git(stage, "rev-parse", "HEAD^{tree}").strip() != tree:
            raise ValueError("The export tree differs from the reviewed commit.")
        exported_commit = _git(stage, "rev-parse", "HEAD").strip()
        if audit is None:
            _audit_repository(stage, reviewed_names)
        else:
            audit(stage)
        refs = _git(stage, "for-each-ref", "--format=%(refname) %(objectname)").splitlines()
        if refs != [f"refs/heads/main {exported_commit}"] or _git(stage, "rev-list", "--all", "--count").strip() != "1":
            raise ValueError("The audited release must contain one root commit on refs/heads/main.")
        destination.mkdir()
        try:
            os.replace(stage, destination)
        except OSError:
            # Remove only the empty reservation, leaving other writers' files alone.
            try:
                destination.rmdir()
            except OSError:
                pass
            raise
    return exported_commit


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New directory beside the development repository")
    parser.add_argument("--reviewed-names", type=Path, help="Private name configuration for the release audit")
    args = parser.parse_args(argv)
    try:
        source = Path(_git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
        commit = export_repository(source, args.destination, reviewed_names=args.reviewed_names)
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as error:
        parser.exit(1, f"Release export failed: {error}\n")
    print(f"Created one-root release {commit[:12]} in {args.destination.name}.")
    print(f"Audited release ref: refs/heads/main {commit}")


if __name__ == "__main__":
    main()
