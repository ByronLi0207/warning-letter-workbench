import hashlib
import hmac
import json

import pytest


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
