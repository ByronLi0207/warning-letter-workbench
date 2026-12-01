from scripts.audit_release import scan_text


def test_contact_and_credential_audit_ignores_unrelated_numbers():
    international = " ".join(("+44", "20", "7946", "0176"))
    text = (
        "FEI 3009143510, 21 CFR 211.22, ZIP 20993-0002. "
        "Call +1" "(202)" "555-" f" 0176 or phone: {international}. "
        "Key g" + "hp_" + "f" * 36
    )
    found = scan_text(text, private_terms=())
    assert found["phones"] == 2
    assert found["credentials"] == 1


def test_reviewed_person_name_detection_uses_word_boundaries(reviewed_names_file):
    from docai import privacy

    names = privacy.load_reviewed_names(reviewed_names_file("avery record"))
    text = (
        "Contact Avery Record. The summary belongs to Avery Records. "
        "https://www.example.org/avery-record-09302025"
    )
    assert scan_text(text, private_terms=())["person_names"] == 0
    found = scan_text(
        text, private_terms=(), reviewed_names=names,
    )
    assert found["person_names"] == 1
    assert found["person_source_links"] == 1


def test_fda_company_url_slug_is_not_an_api_key():
    found = scan_text("https://www.fda.gov/sk-industries-and-example-692226-10162025", private_terms=())
    assert found["credentials"] == 0


def test_protected_operational_prose_audit_respects_record_identity():
    import json

    from scripts.audit_release import scan_protected_excerpts

    address = "928 Example Street, Testville, Oregon"
    date = "April 8 through April 12, 2024"
    link = "https://example.org/path"
    fda = "https://www.fda.gov/industry/928-example-street-april-8-2024"
    public_id = "https://www.fda.gov/warning-letters/example-laboratory-001"
    alias = "urn:docai:source:" + "a" * 32
    prose = f"We visited your facility at {address}, from {date}. See {link} and {fda}."
    public = {"source_url": public_id, "paragraphs": [prose]}
    protected = {"source_url": alias, "paragraphs": [prose, fda], "letter_date": "2024-04-15"}
    text = "\n".join(json.dumps(row) for row in (public, protected))
    assert scan_protected_excerpts(text) == {
        "protected_locations": 1,
        "protected_dates": 1,
        "protected_websites": 1,
    }
    assert not any(scan_protected_excerpts(json.dumps(public)).values())


def test_audit_checks_passive_response_routing_and_named_contact_in_json():
    import json

    from docai import privacy

    source = {
        "source_url": "https://www.fda.gov/example",
        "paragraphs": [
            "Your written response, with your corrective plan, should be addressed to:",
            "Avery J. Sample-Record, MPH",
            "Branch Chief",
        ],
    }
    assert scan_text(json.dumps(source), ())['response_contacts'] == 2
    public = {**source, "paragraphs": privacy.redact_letter_body(source["paragraphs"], None)}
    assert not any(scan_text(json.dumps(public), ()).values())
