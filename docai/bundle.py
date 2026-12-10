"""Activate a complete dashboard and export generation in one switch."""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
from pathlib import Path

from .snapshot import FRAME, _replace_link, _stage, _target

_STATE = ".docai-bundles"
_LAUNCHER = ".docai-open.html"
_REQUIRED = {"index.html", "source-manifest.json", "letters.jsonl"}
_LEGACY_FILES = _REQUIRED | {
    ".nojekyll", "app.js", "data.js", "letter.schema.json", "letters.csv", "metrics.json",
    "review-queue.csv", "review-audit.jsonl", "styles.css", "sample-overview.pdf", "trend-report.pdf", FRAME,
}


def pin_bundle(output: Path) -> Path:
    """Resolve the active generation once before reading multiple files."""
    state = output / _STATE
    current = state / "current"
    if not current.is_symlink():
        return output
    version = current.resolve(strict=True)
    if version.parent != state.resolve() or not version.name.startswith("version-"):
        raise ValueError("The active bundle pointer does not select a managed version.")
    return version


def _launcher_markup(link: str) -> str:
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">\n"
        "<title>Warning Letter Workbench</title>\n"
        f"<script>location.replace('{link}' + location.hash);</script>\n"
        f"<noscript><meta http-equiv=\"refresh\" content=\"0; url={link}\"></noscript>\n"
        f"</head><body><p><a href=\"{link}\">Open snapshot</a></p></body></html>\n"
    )


def _launcher(output: Path, version: Path) -> None:
    html = _launcher_markup(f"{_STATE}/{version.name}/index.html")
    path = version / _LAUNCHER
    if not path.exists():
        # The generation remains inactive until its launcher is present.
        with tempfile.TemporaryDirectory(prefix=".docai-launcher-", dir=version.parent) as temporary:
            staged = Path(temporary) / "open.html"
            staged.write_text(html, encoding="utf-8")
            staged.replace(path)
    elif path.read_text(encoding="utf-8") != html:
        raise ValueError(f"The bundle launcher does not match {output.name}'s version.")


def _read_staging(staging: Path) -> dict[str, bytes]:
    items = sorted(staging.iterdir())
    if any(path.is_symlink() or not path.is_file() or path.name == _LAUNCHER for path in items):
        raise ValueError("A staged bundle must contain ordinary generated files only.")
    files = {path.name: path.read_bytes() for path in items}
    if _REQUIRED - files.keys():
        raise ValueError("The staged bundle is missing core artifacts.")
    return files


def _managed_publication(output: Path, files: dict[str, bytes]) -> Path:
    state = output / _STATE
    if state.is_symlink():
        raise ValueError("The bundle generation store must be a regular directory.")
    state.mkdir(parents=True, exist_ok=True)
    current = state / "current"
    active = pin_bundle(output)
    previous = (
        {entry.name for entry in active.iterdir() if entry.name != _LAUNCHER}
        if active != output else set()
    )
    legacy = {}
    for name in files.keys() | _LEGACY_FILES | previous:
        path = output / name
        target = current / (_LAUNCHER if name == "index.html" else name)
        if path.is_symlink():
            if _target(path) != target:
                raise ValueError(f"Bundle path is already an unrelated link: {name}.")
            previous.add(name)
        elif path.exists():
            if not path.is_file():
                raise ValueError(f"Bundle path is already an unrelated directory: {name}.")
            legacy[name] = path.read_bytes()
    launcher_identity = _launcher_markup("index.html").encode("utf-8")
    if legacy and active == output:
        # Keep an identical prior snapshot active while replacing its aliases.
        prior = _stage(state, legacy, namespace=launcher_identity)
        if "index.html" in legacy:
            _launcher(output, prior)
        _replace_link(current, prior)
    version = _stage(state, files, namespace=launcher_identity)
    _launcher(output, version)
    aliases = previous | legacy.keys()
    for name in sorted(files.keys() | aliases):
        target = current / (_LAUNCHER if name == "index.html" else name)
        _replace_link(output / name, target)
    _replace_link(current, version)
    # Older pinned pages read their own files. Remove retired top-level links.
    for name in aliases - files.keys():
        (output / name).unlink(missing_ok=True)
    return version


def _exchange_directories(first: Path, second: Path) -> None:
    # POSIX rename alone cannot replace a nonempty directory. Both supported
    # native exchanges leave the previous directory in the staging location.
    libc = ctypes.CDLL(None, use_errno=True)
    first_bytes, second_bytes = os.fsencode(first), os.fsencode(second)
    if sys.platform == "darwin":
        exchange = libc.renamex_np
        exchange.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        result = exchange(first_bytes, second_bytes, 2)  # RENAME_SWAP
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        exchange = libc.renameat2
        exchange.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        result = exchange(-100, first_bytes, -100, second_bytes, 2)  # AT_FDCWD, RENAME_EXCHANGE
    else:
        raise ValueError("Replacing an existing static bundle requires a native Linux or macOS directory exchange.")
    if result:
        code = ctypes.get_errno()
        raise OSError(code, f"Atomic static bundle exchange failed: {os.strerror(code)}", str(second))


def _static_publication(staging: Path, output: Path, files: dict[str, bytes]) -> Path:
    if staging.resolve().is_relative_to(output):
        raise ValueError("Stage a static generation outside its existing output directory.")
    if output.is_dir():
        if any(path.name not in files.keys() | _LEGACY_FILES or path.is_symlink() or not path.is_file()
               for path in output.iterdir()):
            raise ValueError("The static destination contains unrelated files or a managed bundle.")
        _exchange_directories(staging, output)
    else:
        staging.replace(output)
    return output


def publish_bundle(staging: Path, output: Path, *, static: bool = False) -> Path:
    """Publish a staged bundle, returning its immutable path in managed mode."""
    import fcntl

    output = output.parent.resolve() / output.name
    files = _read_staging(staging)
    lock_directory = output.parent / ".cache" / "docai-bundle-locks"
    lock_directory.mkdir(parents=True, exist_ok=True)
    with (lock_directory / f"{output.name}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if output.is_symlink() or (output.exists() and not output.is_dir()):
            raise ValueError("Choose a regular directory for the bundle.")
        if static:
            return _static_publication(staging, output, files)
        return _managed_publication(output, files)
