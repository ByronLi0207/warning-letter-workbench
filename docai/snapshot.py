"""Publish complete source generations through one POSIX symlink."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

CORPUS = "fda_letters.jsonl"
MANIFEST = "source_manifest.json"
FRAME = "source_population.jsonl"


def _target(path: Path) -> Path | None:
    if not path.is_symlink():
        return None
    return Path(os.path.abspath(path.parent.resolve() / path.readlink()))


def pin_inputs(input_path: Path, manifest_path: Path) -> tuple[Path, Path]:
    """Resolve a managed input and manifest against the same immutable version."""
    corpus_link = _target(input_path)
    manifest_link = _target(manifest_path)
    if (
        corpus_link is not None
        and manifest_link is not None
        and corpus_link.name == CORPUS
        and manifest_link.name == MANIFEST
        and corpus_link.parent == manifest_link.parent
        and manifest_link.parent.name == "current"
    ):
        version = manifest_link.parent.resolve(strict=True)
        return version / CORPUS, version / MANIFEST
    return input_path, manifest_path


def _replace_link(path: Path, target: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if _target(path) == target:
        return
    with tempfile.TemporaryDirectory(prefix=".docai-link-", dir=path.parent) as temporary:
        link = Path(temporary) / "link"
        link.symlink_to(os.path.relpath(target, path.parent.resolve()))
        link.replace(path)


def _stage(root: Path, files: dict[str, bytes], *, namespace: bytes = b"") -> Path:
    checksum = hashlib.sha256(namespace)
    for name, payload in files.items():
        checksum.update(name.encode())
        checksum.update(hashlib.sha256(payload).digest())
    version = root / f"version-{checksum.hexdigest()}"
    if version.exists():
        if any((version / name).read_bytes() != payload for name, payload in files.items()):
            raise ValueError("An existing source version does not match its content hash.")
        return version
    with tempfile.TemporaryDirectory(prefix=".docai-pending-", dir=root) as temporary:
        staged = Path(temporary) / "snapshot"
        staged.mkdir()
        for name, payload in files.items():
            (staged / name).write_bytes(payload)
        staged.replace(version)
    return version


def _aliases(output: Path, manifest: Path) -> dict[str, Path]:
    candidates = {CORPUS: output, MANIFEST: manifest, FRAME: manifest.with_name(FRAME)}
    aliases = {name: path.parent.resolve() / path.name for name, path in candidates.items()}
    if len(set(aliases.values())) != len(aliases):
        raise ValueError("Source corpus, manifest and archive frame paths must be distinct.")
    return aliases


def validate_output_paths(output: Path, manifest: Path) -> None:
    _aliases(output, manifest)


def publish_snapshot(output: Path, manifest: Path, corpus: bytes, metadata: bytes, frame: bytes) -> None:
    """Activate a complete generation after staging all assets and stable aliases."""
    import fcntl

    aliases = _aliases(output, manifest)
    root = aliases[MANIFEST].parent / f".{manifest.name}.snapshots"
    root.mkdir(parents=True, exist_ok=True)
    current = root / "current"
    with (root / "publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for path in aliases.values():
            target = _target(path)
            if target and target.parent.name == "current" and target.parent != current:
                raise ValueError(f"Source path already belongs to another snapshot: {path.name}")
        version = _stage(root, {CORPUS: corpus, MANIFEST: metadata, FRAME: frame})
        if not current.exists() and all(path.is_file() for path in aliases.values()):
            # Promote an identical copy first so converting legacy paths to links
            # leaves their previous bytes in place until the new version is ready.
            previous = _stage(root, {name: path.read_bytes() for name, path in aliases.items()})
            _replace_link(current, previous)
        for name, path in aliases.items():
            _replace_link(path, current / name)
        _replace_link(current, version)
