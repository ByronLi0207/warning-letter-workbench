const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(
  process.env.DOCAI_PLAYWRIGHT_MODULE || path.resolve("build/browser-tool/node_modules/playwright"),
);

const [bundleDir, screenshotDir] = process.argv.slice(2);
const source = path.resolve(bundleDir || "build/ci");
const screenshots = screenshotDir && path.resolve(screenshotDir);
const records = fs.readFileSync(path.join(source, "letters.jsonl"), "utf8")
  .trim().split("\n").map(line => JSON.parse(line));
const manifest = JSON.parse(fs.readFileSync(path.join(source, "source-manifest.json"), "utf8"));
const byRecordId = new Map(records.map(record => [record.id, record]));
const compare = (left, right) => left < right ? -1 : left > right ? 1 : 0;
const officialSource = /^https:\/\/(?:www\.)?fda\.gov\//;
const fields = records.flatMap(record => Object.entries(record.fields)
  .filter(([, field]) => field.review_required)
  .map(([key, field]) => ({ id: record.id, key, field })))
  .sort((a, b) => a.field.confidence - b.field.confidence || compare(a.id, b.id) || compare(a.key, b.key));
const formatPercent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 2 });
const indexUrl = pathToFileURL(path.join(source, "index.html")).href;
const managed = fs.lstatSync(path.join(source, "index.html")).isSymbolicLink();

async function rows(page) {
  return page.locator("#results tr").evaluateAll(items => items.map(item => ({
    id: item.dataset.recordId,
    key: item.dataset.reviewField,
    reason: item.dataset.reviewReason,
    cells: Array.from(item.cells, cell => cell.textContent.trim()),
  })));
}

function readCsv(filename) {
  return JSON.parse(execFileSync("python3", ["-c", `
import csv, json, sys
with open(sys.argv[1], encoding="utf-8", newline="") as handle:
    print(json.dumps(list(csv.reader(handle))))
`, filename], { encoding: "utf8" }));
}

async function downloadCsv(page, role, name, filename) {
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole(role, { name, exact: true }).click(),
  ]);
  assert.equal(download.suggestedFilename(), filename);
  return download.path();
}

function downloadFilteredQueue(page) {
  return downloadCsv(page, "button", "Download filtered queue CSV", "review-queue-filtered.csv");
}

async function checkLetterDownloads(page, candidateRow) {
  const fullCsv = path.join(source, "letters.csv");
  const filteredDownload = () => downloadCsv(page, "button", "Download filtered letters CSV", "letters-filtered.csv");
  const header = ["company", "letter_date", "category", "cfr", "source_url", "office", "subject", "topics"];
  const [allHeaders, ...allRows] = readCsv(fullCsv);
  const exportColumns = header.map(name => allHeaders.indexOf(name));
  const projected = row => exportColumns.map((index, column) =>
    header[column] === "source_url" && !officialSource.test(row[index]) ? "" : row[index]);
  const [filteredHeaders, ...unfilteredRows] = readCsv(await filteredDownload());
  assert.deepEqual(filteredHeaders, header, "The handoff CSV must omit internal hashes and retain FDA links and citations.");
  assert.deepEqual(unfilteredRows.sort(), allRows.map(projected).sort(),
    "An unfiltered download must include letters on every results page.");
  const fullDownload = await downloadCsv(page, "link", "Download full sample CSV", "letters.csv");
  assert.deepEqual(fs.readFileSync(fullDownload), fs.readFileSync(fullCsv));
  const idColumn = allHeaders.indexOf("id");
  const sourceColumn = allHeaders.indexOf("source_url");
  for (const row of allRows) {
    const source = byRecordId.get(row[idColumn]).source_url;
    assert.equal(row[sourceColumn], officialSource.test(source) ? source : "",
      "The full letter CSV must retain FDA links and leave protected source links blank.");
  }

  const { fields } = byRecordId.get(candidateRow.id);
  const company = fields.company.value;
  const cfr = fields.cfr.value[0];
  const category = fields.category.value;
  const date = fields.letter_date.value;
  const hasCfr = values => values.cfr.value.some(value => value === cfr || value.startsWith(cfr + "."));
  async function checkDownloadFor(ids) {
    const expected = allRows.filter(row => ids.has(row[idColumn])).map(projected);
    const [matchingHeader, ...downloadRows] = readCsv(await filteredDownload());
    assert.deepEqual(matchingHeader, header);
    assert.deepEqual(downloadRows.sort(), expected.sort(),
      "Filtered download must include just the letters matching the active filters.");
  }

  await page.getByRole("searchbox", { name: "21 CFR citation" }).fill("21 C.F.R. " + cfr);
  const citedIds = new Set(records.filter(record => hasCfr(record.fields)).map(record => record.id));
  await checkDownloadFor(citedIds);

  const companies = page.getByRole("searchbox", { name: "Company" });
  await companies.fill(company);
  await page.getByRole("combobox", { name: "Product category" }).selectOption(category);
  await page.getByRole("textbox", { name: "Issued from" }).fill(date);
  await page.getByRole("textbox", { name: "Issued through" }).fill(date);
  const matchedIds = records.filter(record => {
    const values = record.fields;
    return values.company.value?.toLowerCase().includes(company.toLowerCase())
      && values.category.value === category && values.letter_date.value === date
      && hasCfr(values);
  }).map(record => record.id);
  assert(matchedIds.includes(candidateRow.id) && matchedIds.length < records.length);
  assert.deepEqual((await rows(page)).map(row => row.id).sort(), matchedIds.sort(),
    "The table must show the letters matching the active filters.");
  await checkDownloadFor(new Set(matchedIds));
  await companies.fill("No matching company for this browser smoke test");
  assert.deepEqual(readCsv(await filteredDownload()), [header], "A CSV with no matches should keep its headers.");
  await page.getByRole("button", { name: "Clear", exact: true }).click();
}

async function checkCfrQueries(page) {
  const section = "1271.10";
  const expected = records.filter(record => record.fields.cfr.value.includes(section)).map(record => record.id);
  assert(expected.length, "The browser fixture must include 21 CFR 1271.10.");
  const input = page.getByRole("searchbox", { name: "21 CFR citation" });
  await input.fill("21 CFR 1,271.10");
  const groupedIds = (await rows(page)).map(row => row.id);
  await input.fill("21 C.F.R. § 1,271.10(a)");
  const subsectionIds = (await rows(page)).map(row => row.id);
  const subsectionStatus = await page.locator("#result-status").textContent();
  assert.deepEqual({ groupedIds, subsectionIds, warned: subsectionStatus.includes("Searched by section 1271.10.") },
    { groupedIds: expected, subsectionIds: expected, warned: true },
    "CFR queries must normalize grouping and identify section-only matches.");
  await input.fill("21 CFR 12,71.10");
  assert.equal(await input.getAttribute("aria-invalid"), "true");
  assert.match(await page.locator("#empty-state").textContent(), /Enter a 21 CFR part or section/);
  await page.getByRole("button", { name: "Clear", exact: true }).click();
}

async function checkQueueFilters(page, reasons) {
  const fullCsv = path.join(source, "review-queue.csv");
  assert.deepEqual(fs.readFileSync(await downloadFilteredQueue(page)), fs.readFileSync(fullCsv));
  const [header, ...fullRows] = readCsv(fullCsv);
  const fieldSelect = page.getByRole("combobox", { name: "Review field" });
  const reasonSelect = page.getByRole("combobox", { name: "Routing reason" });
  const companyInput = page.getByRole("searchbox", { name: "Company" });
  const clear = page.getByRole("button", { name: "Clear", exact: true });
  const field = fields.some(entry => entry.key === "topics") ? "topics" : fields[0].key;
  const optionValues = select => select.locator("option").evaluateAll(options => options.map(option => option.value).sort());
  assert.deepEqual(await optionValues(fieldSelect), ["", ...new Set(fields.map(entry => entry.key))].sort());
  assert.deepEqual(await optionValues(reasonSelect), ["", ...new Set(reasons.values())].sort());

  await fieldSelect.selectOption(field);
  const fieldRows = await rows(page);
  assert(fieldRows.length && fieldRows.every(row => row.key === field), "Field filter failed.");
  assert.deepEqual(readCsv(await downloadFilteredQueue(page)), [header, ...fullRows.filter(row => row[3] === field)],
    "Filtered download must include matching fields on every page.");

  const target = fields[0];
  const reason = reasons.get(target.id + ":" + target.key);
  await fieldSelect.selectOption("");
  await reasonSelect.selectOption(reason);
  const reasonRows = await rows(page);
  assert(reasonRows.length && reasonRows.every(row => row.reason === reason), "Routing reason filter failed.");
  const company = byRecordId.get(target.id).fields.company.value || "Unknown company";
  await fieldSelect.selectOption(target.key);
  await companyInput.fill(company);
  const filteredRows = await rows(page);
  assert(filteredRows.some(row => row.id === target.id && row.key === target.key), "Combined filters lost the target row.");
  const filteredCsvRows = fullRows.filter(row => row[3] === target.key && reasons.get(row[0] + ":" + row[3]) === reason
    && (byRecordId.get(row[0]).fields.company.value || "Unknown company").toLowerCase().includes(company.toLowerCase()));
  assert.deepEqual(readCsv(await downloadFilteredQueue(page)), [header, ...filteredCsvRows],
    "Filtered download must contain exactly the rows matching all active filters.");
  await companyInput.fill("No matching company for this browser smoke test");
  assert.deepEqual(await rows(page), []);
  assert.deepEqual(readCsv(await downloadFilteredQueue(page)), [header], "An empty queue still needs its importer headers.");
  await clear.click();
  await page.waitForFunction(() => !document.querySelector("#review-field").value
    && !document.querySelector("#review-reason").value && document.querySelector("#results tr"));
}

async function checkQueue(page, context) {
  await page.getByRole("button", { name: /Review queue/ }).click();
  assert.equal(await page.getByRole("columnheader", { name: "Confidence", exact: true }).count(), 1,
    "Review mode must expose a confidence column for individual fields.");
  const download = await downloadCsv(page, "link", "Download full queue CSV", "review-queue.csv");
  assert.deepEqual(fs.readFileSync(download), fs.readFileSync(path.join(source, "review-queue.csv")));
  const next = page.getByRole("button", { name: "Next page" });
  const expectedRows = fields.map(({ id, key, field }) => ({
    id, key, score: formatPercent.format(field.confidence),
    value: (Array.isArray(field.value) ? field.value.join(", ") : field.value) || "No value extracted",
  }));
  const actualRows = [];
  const reasons = new Map();
  let firstPageSize;
  for (;;) {
    const current = await rows(page);
    if (manifest.topic_review === "all") {
      assert(current.filter(row => row.key === "topics").every(row => row.cells[1].includes("Required by policy")),
        "Theme policy rows should show the reason for review.");
    }
    firstPageSize ??= current.length;
    for (const row of current) reasons.set(row.id + ":" + row.key, row.reason);
    actualRows.push(...current.map(({ id, key, cells }) => ({ id, key, score: cells[3], value: cells[2] })));
    if (!await next.isVisible() || await next.isDisabled()) break;
    await next.click();
    assert(actualRows.length < expectedRows.length, "Unexpected extra queue page.");
  }
  assert.deepEqual(actualRows, expectedRows, "Queue must display every required field in confidence order.");
  await checkQueueFilters(page, reasons);

  const company = fields.map(({ id }) => byRecordId.get(id).fields.company.value).find(Boolean);
  await page.getByRole("searchbox", { name: "Company" }).fill(company);
  const filtered = await rows(page);
  assert(filtered.length && filtered.every(row => byRecordId.get(row.id).fields.company.value
    .toLowerCase().includes(company.toLowerCase())), "Company filter failed in the review queue.");
  await page.getByRole("button", { name: "Clear", exact: true }).click();
  await page.waitForFunction(expected => document.querySelector("#results tr")?.dataset.recordId === expected,
    fields[0].id);

  const withEvidence = fields.findIndex(entry =>
    entry.field.evidence.length > 0 && officialSource.test(byRecordId.get(entry.id).source_url));
  assert(withEvidence >= 0, "The fixture must contain a flagged field with supporting evidence.");
  for (let i = 0; i < Math.floor(withEvidence / firstPageSize); i += 1) await next.click();
  const record = fields[withEvidence];
  const entry = page.locator("#results tr").nth(withEvidence % firstPageSize);
  const trigger = entry.getByRole("button", { name: /Inspect/ });
  await trigger.press("Enter");
  const dialog = page.getByRole("dialog");
  assert(await dialog.isVisible(), "Keyboard activation did not open the evidence drawer.");
  const details = dialog.locator('details[data-field="' + record.key + '"]');
  assert(await details.evaluate(el => el.open), "The requested field did not open directly.");
  await checkEvidence(details, record.key, record.field);
  await checkEvidencePriority(details, (await entry.locator(".subject").textContent()).trim(), record.field);
  const sourceLink = dialog.getByRole("link", { name: "Open FDA letter" });
  assert.match(await sourceLink.getAttribute("href"), officialSource);
  await page.keyboard.press("Escape");
  assert(!await dialog.isVisible(), "Escape did not close the evidence drawer.");
  assert(await trigger.evaluate(el => document.activeElement === el), "Focus did not return to the queue control.");

  await page.setViewportSize({ width: 390, height: 844 });
  assert(await page.evaluate(() => document.documentElement.scrollWidth === innerWidth),
    "The mobile review queue overflows its viewport.");
  assert.equal(context.pages().length, 1, "Browser checks opened an unexpected tab.");
}

async function checkPrivateReview(page) {
  assert(await page.getByText(/^Private review view/).isVisible());
  const states = { accept: "Accepted", correct: "Corrected", escalate: "Unresolved" };
  for (const [decision, state] of Object.entries(states)) {
    const record = records.find(item => Object.values(item.fields)
      .some(field => field.analyst_review?.decision === decision));
    if (!record) continue;
    const [key, field] = Object.entries(record.fields)
      .find(([, value]) => value.analyst_review?.decision === decision);
    await page.getByRole("combobox", { name: "Review state" }).selectOption(state);
    await page.getByRole("searchbox", { name: "Company" }).fill(record.fields.company.value);
    const row = page.locator('#results tr[data-record-id="' + record.id + '"]');
    await row.locator(".company-link").click();
    const details = page.getByRole("dialog").locator('details[data-field="' + key + '"]');
    assert.equal((await details.locator(".field-score").textContent()).trim(), state);
    const expectedValue = Array.isArray(field.value) ? field.value.join(", ") : field.value;
    assert.equal(await details.locator(".field-value").textContent(), expectedValue || "No value extracted");
    if (decision === "correct") {
      if (!await details.evaluate(element => element.open)) await details.locator(":scope > summary").click();
      assert(await details.getByText(/^Original extracted value/).isVisible());
    }
    for (const [key, label] of [["review_rationale", "Analyst rationale"], ["review_reference", "Analyst reference"]]) {
      if (field.analyst_review[key]) {
        if (!await details.evaluate(element => element.open)) await details.locator(":scope > summary").click();
        assert(await details.getByText(label + " / " + field.analyst_review[key], { exact: true }).isVisible());
      }
    }
    await page.keyboard.press("Escape");
  }
}

async function checkEvidence(details, key, field) {
  const quotes = details.locator("blockquote");
  assert(await quotes.first().isVisible(), "Supporting passage is not visible.");
  if (key !== "cfr") {
    assert.equal(await quotes.first().textContent(), field.evidence[0]);
    return;
  }

  const actual = await details.locator(".evidence").evaluateAll(blocks => blocks.map(block => ({
    labels: block.querySelector("figcaption")?.textContent.split(", ") ?? [],
    passage: (block.querySelector("blockquote") || block).textContent,
  })));
  const entries = field.evidence.map(item =>
    item.match(/^(21 CFR [^|]+|Unresolved CFR shorthand) \| (Paragraph \d+: .+)$/));
  const unlabelledCount = entries.filter(entry => !entry).length;
  const expectedPassages = new Set(entries.filter(Boolean).map(entry => entry[2]));
  const expectedCount = expectedPassages.size + unlabelledCount;
  assert.equal(actual.length, expectedCount, "Repeated evidence should use one shared passage.");
  assert.equal(await quotes.count(), expectedCount, "Each passage should be quoted once.");
  assert.deepEqual(actual.flatMap(({ labels, passage }) =>
    labels.length ? labels.map(label => label + " | " + passage) : [passage]).sort(), [...field.evidence].sort(),
  "All citation labels and paragraph anchors must remain visible.");
  if (entries.some(entry => entry?.[1] === "Unresolved CFR shorthand")) {
    assert(actual[0].labels.includes("Unresolved CFR shorthand"), "The review-triggering passage must appear first.");
  }
}

async function checkEvidencePriority(details, reason, field) {
  assert.equal(await details.locator(".field-score").textContent(), reason,
    "The field summary must show the routing reason without the extraction score.");
  const score = details.getByText("Extraction confidence / " + formatPercent.format(field.confidence), { exact: true });
  assert(await score.isHidden(), "The score must start out hidden behind Extraction details.");
  await details.getByText("Extraction details", { exact: true }).click();
  assert(await score.isVisible(), "Expanding Extraction details must show the score.");
}

async function checkEvidenceLink(page, { id, key }) {
  const link = new URL(indexUrl);
  link.hash = new URLSearchParams({ record: id, field: key }).toString();
  await page.goto("about:blank");
  await page.goto(link.href);
  const dialog = page.getByRole("dialog");
  const details = dialog.locator('details[data-field="' + key + '"]');
  assert.equal(new URL(page.url()).hash, link.hash, "The launcher did not preserve the requested fragment.");
  await checkEvidence(details, key, byRecordId.get(id).fields[key]);
  assert(await details.evaluate(element => element.open), "Evidence link did not expand the requested field.");
  await page.keyboard.press("Escape");
  assert(!await dialog.isVisible(), "Escape did not close the linked evidence drawer.");
  const localPage = new URL(page.url());
  localPage.hash = "";
  await page.goto(localPage.href);
  localPage.hash = link.hash;
  await page.goto(localPage.href);
  await page.reload();
  assert(await dialog.isVisible() && await details.evaluate(element => element.open),
    "Reloading the local page after adding the evidence fragment must open the requested field.");
}

async function main() {
  if (screenshots) fs.mkdirSync(screenshots, { recursive: true });
  const browser = await chromium.launch({ channel: process.env.DOCAI_BROWSER_CHANNEL });
  try {
    const context = await browser.newContext({
      offline: true,
      viewport: { width: 1440, height: 970 },
      deviceScaleFactor: screenshots ? 2 : 1,
      acceptDownloads: true,
    });
    const page = await context.newPage();
    page.setDefaultTimeout(7000);
    const pageErrors = [];
    const remoteRequests = [];
    page.on("pageerror", error => pageErrors.push(error.message));
    page.on("request", request => {
      if (/^https?:/.test(request.url())) remoteRequests.push(request.url());
    });
    await page.goto(indexUrl);
    assert((await page.locator("#result-status").textContent()).includes("matching letter"), "The local snapshot did not render.");
    if (managed) {
      assert.match(new URL(page.url()).pathname, /\/\.docai-bundles\/version-[a-f0-9]+\/index\.html$/,
        "The managed launcher did not pin an immutable bundle.");
    }
    if (manifest.population_size != null) {
      const denominator = `${records.length.toLocaleString("en-US")} of ${manifest.population_size.toLocaleString("en-US")}`;
      assert((await page.locator("#snapshot-dates").textContent()).includes(denominator), "Sample coverage is missing.");
    }
    assert.equal(await page.getByText("Sampled letters by issue month", { exact: true }).count(), 0,
      "Monthly sample counts belong in the sample overview PDF.");
    assert.equal(await page.locator('a[href$="sample-overview.pdf"]').count(), 0,
      "The sample overview link belongs in the runbook.");
    if (manifest.analyst_review) {
      await checkPrivateReview(page);
      assert.deepEqual(pageErrors, [], "Private review raised an unhandled browser error.");
      assert.deepEqual(remoteRequests, [], "The private bundle requested a remote asset.");
      await context.close();
      console.log("Private browser smoke passed: accepted, corrected, and unresolved review states.");
      return;
    }
    assert.equal(await page.locator("#review-state").count(), 0,
      "The public view must omit the private review state filter.");
    await checkQueue(page, context);
    await page.setViewportSize({ width: 1440, height: 970 });
    await page.getByRole("button", { name: "All letters" }).click();
    const firstPage = await rows(page);
    const nextPage = page.getByRole("button", { name: "Next page" });
    await nextPage.click();
    const secondPage = await rows(page);
    assert(secondPage.length > 0 && secondPage.every(row => !firstPage.some(first => first.id === row.id)),
      "Pagination skipped or repeated an archive page.");
    await page.getByRole("button", { name: "Previous page" }).click();
    assert.deepEqual(await rows(page), firstPage, "Previous did not restore the original archive page.");
    const candidate = firstPage.find(row => {
      const values = byRecordId.get(row.id).fields;
      return values.company.value && values.cfr.value.length && values.category.value && values.letter_date.value;
    });
    assert(candidate, "The fixture must include a first-page letter with values for all four filters.");
    await checkLetterDownloads(page, candidate);
    await checkCfrQueries(page);
    const protectedRecord = records.find(record => record.source_url.startsWith("urn:docai:source:"));
    if (protectedRecord) {
      const company = protectedRecord.fields.company.value;
      await page.getByRole("searchbox", { name: "Company" }).fill(company);
      await page.getByRole("button", { name: company, exact: true }).click();
      assert(await page.getByText("Source link withheld for privacy.", { exact: true }).isVisible());
      assert(await page.locator("#original-link").isHidden());
      assert.equal(await page.locator("#original-link").getAttribute("href"), null);
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: "Clear", exact: true }).click();
    }
    await page.waitForFunction(() => document.querySelector("#pager")?.hidden === false);
    if (screenshots) {
      await page.evaluate(() => scrollTo(0, 0));
      await page.screenshot({ path: path.join(screenshots, "workbench.png") });
    }
    const evidenceLink = fields.find(entry =>
      entry.field.evidence.length && officialSource.test(byRecordId.get(entry.id).source_url));
    assert(evidenceLink, "The fixture needs a public letter with evidence for direct links.");
    await checkEvidenceLink(page, evidenceLink);
    assert.deepEqual(pageErrors, [], "Dashboard raised an unhandled browser error.");
    assert.deepEqual(remoteRequests, [], "Opening the local bundle requested a remote asset.");
    await context.close();
  } finally {
    await browser.close();
  }
  console.log("Browser smoke passed: offline bundle, archive and queue filters, pagination, full and filtered CSV downloads, and keyboard and linked evidence.");
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
