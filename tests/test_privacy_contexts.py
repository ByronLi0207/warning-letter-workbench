from docai import privacy


def test_removes_titled_surname_in_the_middle_of_a_sentence():
    title = "Mr." + " Avery"
    text = f"{title} along with management further stated the container had been qualified."
    assert privacy.redact_public_text(text) == (
        "Mr. [personal name omitted] along with management further stated the container had been qualified."
    )


def test_does_not_redact_a_titled_company_trade_name():
    company = "Dr." + " Example Laboratories"
    assert privacy.redact_public_text(f"{company} manufactures tablets.") == f"{company} manufactures tablets."


def test_detects_personal_dba_label_and_source_slug(tmp_path):
    name = "Avery" + " Record"
    company = name + " d/b/a Field Goods"
    canonical = "https://www.fda.gov/warning-letters/" + "avery-" + "record-dba-field-goods-001"
    row = {"source_url": canonical, "company": company, "paragraphs": [company + " imports food."]}
    assert privacy.individual_name(company) == name
    assert privacy.reviewed_person_link_count(canonical) == 1
    aliases = privacy.private_source_ids([row], tmp_path / "private.json")
    published = privacy.publish_source_record(row, aliases)
    assert published["source_url"] == aliases[canonical]
    assert published["company"].startswith("Protected recipient ")
    assert name not in published["paragraphs"][0]


def test_corporate_dba_keeps_company_link(tmp_path):
    label = "Field Goods LLC " + "dba Farm Choice"
    url = "https://www.fda.gov/warning-letters/" + "field-goods-llc-dba-farm-choice-001"
    assert privacy.individual_name(label) is None
    assert privacy.reviewed_person_link_count(url) == 0
    assert privacy.private_source_ids(
        [{"source_url": url, "company": label}], tmp_path / "private.json",
    ) == {}


def test_detects_explicit_sole_proprietor_in_prose():
    name = "Avery" + " Record"
    text = "The sole proprietor, " + name + ", provided the records."
    assert privacy.redact_public_text(text) == "The sole proprietor, [personal name omitted], provided the records."


def test_reviewed_owner_incorporated_dba_withholds_the_trade_name(reviewed_names_file):
    name = "Avery" + " Record"
    trade = "Harbor Explorer"
    label = f"{name} Inc " + f"dba {trade} Inc"
    reviewed_names = privacy.load_reviewed_names(reviewed_names_file(name.casefold()))
    assert privacy.individual_name(label, reviewed_names=reviewed_names) == name
    assert privacy.redact_recipient_references(
        f"The agency visited {trade} on the date shown.", [label], reviewed_names=reviewed_names,
    ) == "The agency visited [trade name omitted] on the date shown."


def test_contact_block_masks_intervening_clause_name_credentials_and_role():
    paragraphs = [
        "See 21 CFR 211.22 for the quality control unit requirements.",
        "Your written response and any supporting materials should be addressed to:",
        "Avery J. Sample-Record, MPH",
        "Branch Chief",
        "Division of Regulatory Operations",
        "Additional documentation may be required under 21 CFR 211.100.",
    ]
    omitted = "[response contact details omitted]"
    assert privacy.redact_letter_body(paragraphs, None) == [paragraphs[0], *([omitted] * 4), paragraphs[5]]
    assert privacy.redact_public_text("Please call Avery" + " Sample, Branch Chief.") == (
        "Please call [personal name omitted], Branch Chief."
    )
    assert privacy.redact_public_text("Example Research, LLC") == "Example Research, LLC"
