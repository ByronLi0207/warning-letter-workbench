# Screen CPSC recalls for a retail team

A retail product safety analyst needs a list of October 2025 recalls whose
sales details mention Walmart. The list gives the inventory team a set of
notices to check against product and model numbers.

The U.S. Consumer Product Safety Commission (CPSC) publishes recall notices
through a public API. Its October 2025 response was 158,932 bytes on
December 11, 2026. CPSC permits reuse of recall notices with credit.
[CPSC recall API](https://www.cpsc.gov/Recalls/CPSC-Recalls-Application-Program-Interface-API-Information)
and the [Copyright section of the CPSC Privacy and Security Notice](https://www.cpsc.gov/About-CPSC/Policies-Statements-and-Directives/Privacy-Policy#block-cpsc-content).

Run the [README installation commands](../README.md#rebuild-the-sample).
Stay at the root of the clone. Save the JSON and make one CSV row per notice.

```sh
mkdir -p build
curl -fsSL --max-filesize 20000000 -o build/cpsc-recalls.json \
  'https://www.saferproducts.gov/RestWebServices/Recall?format=json&RecallDateStart=2025-10-01&RecallDateEnd=2025-10-31'
uv run python - <<'PY'
import csv, json
with open("build/cpsc-recalls.json", encoding="utf-8") as source:
    recalls = json.load(source)
with open("build/cpsc-recalls.csv", "w", encoding="utf-8", newline="") as out:
    writer = csv.writer(out)
    writer.writerow(["company", "letter_date", "category", "cfr", "recall_number", "product", "source_url"])
    for r in recalls:
        writer.writerow([" | ".join(x["Name"] for x in r["Retailers"]), r["RecallDate"][:10],
                         " | ".join(x["Option"] for x in r["RemedyOptions"]), "", r["RecallNumber"],
                         " | ".join(x["Name"] for x in r["Products"]), r["URL"]])
PY
uv run docai search --input build/cpsc-recalls.csv --company Walmart \
  --start 2025-10-01 --end 2025-10-31 --output build/cpsc-walmart-october.xlsx
```

```text
Matched 6 of 51 letters.
Wrote build/cpsc-walmart-october.xlsx.
```

The command counts each recall notice as a letter and puts the six matches
in the `Letters` worksheet. There, `company` holds the sales details,
`letter_date` is the recall date, and `category` holds the remedy labels.
The search requires a `cfr` column. Leave it blank for these recalls.

In the workbook, use `recall_number` to track each notice and click
`source_url` to read its product and model details. The six recall numbers
are `26061`, `26036`, `26024`, `26006`, `26014`, and `26004`.

The filter looks for a name in the sales text. A notice that omits the
name will be missed. The workbook cannot tell which stock is affected
or whether a store has completed a recall.
