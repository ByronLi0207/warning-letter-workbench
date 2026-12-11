import hashlib
import hmac
import json

import pytest

from docai import source


@pytest.fixture
def reviewed_names_file(tmp_path):
    def write(*normalized_spellings):
        key = bytes(range(32))
        path = tmp_path / "reviewed-names.json"
        path.write_text(json.dumps({
            "key": key.hex(),
            "fingerprints": [
                hmac.digest(key, hashlib.sha256(name.encode()).digest(), "sha256").hex()
                for name in normalized_spellings
            ],
        }), encoding="utf-8")
        return path

    return write


@pytest.fixture(autouse=True)
def isolated_fda_pacing(tmp_path, monkeypatch):
    """Keep crawl pacing state out of the checkout so runs cannot affect each other."""
    monkeypatch.setattr(source, "_default_pacing_dir", lambda: tmp_path / "fda-hosts")
