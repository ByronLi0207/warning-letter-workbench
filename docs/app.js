"use strict";

const labels = {
  company: "Company",
  letter_date: "Issue date",
  office: "Issuing office",
  category: "Product category",
  cfr: "21 CFR citations",
  topics: "Violation themes",
};
const byId = id => document.getElementById(id);
const number = new Intl.NumberFormat("en-US");
const percent = new Intl.NumberFormat("en-US", {style: "percent", maximumFractionDigits: 2});
const monthName = new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" });
const pageSize = 14;
const archive = globalThis.DOCAI;
const letterHeadings = ["Company / subject", "Product category", "21 CFR", "Issue date", "Review"];
const fieldHeadings = ["Company", "Field", "Extracted value", "Confidence", "Issue date"];
const analystStates = { accept: "Accepted", correct: "Corrected", escalate: "Unresolved" };
const reasonLabels = {
  "analyst-escalation": "Escalated by analyst",
  "topic-policy": "Required by policy",
  "category-ambiguity": "Ambiguous product evidence",
  "citation-shorthand": "Unresolved citation shorthand",
  "missing-value": "Missing value",
  "below-cutoff": "Below score cutoff",
};
const unresolvedCitationLabel = "Unresolved CFR shorthand";

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function formattedMonth(isoMonth) {
  return monthName.format(new Date(isoMonth + "-01T00:00:00Z"));
}

function letterCount(count) {
  return number.format(count) + (count === 1 ? " letter" : " letters");
}

function summarizeArchive(summary) {
  if (summary.start_date && summary.end_date) {
    byId("snapshot-dates").textContent = summary.start_date + " to " + summary.end_date + " by issue date";
    if (summary.population_size !== null && summary.population_size > summary.letters) {
      byId("snapshot-dates").textContent += " / " + number.format(summary.population_size) + " eligible FDA entries";
    }
  } else {
    byId("snapshot-dates").textContent = "No dated observation window";
  }
  byId("metric-letters").textContent = number.format(summary.letters);
  byId("metric-cited").textContent = number.format(summary.cited_letters);
  byId("metric-review").textContent = number.format(summary.flagged_letters);
  byId("chart-denominator").textContent = number.format(summary.dated_letters)
    + " of " + number.format(summary.letters) + " sampled letters charted · "
    + number.format(summary.undated_letters) + " undated";

  const focus = summary.report_month;
  const months = summary.months;
  const firstJanuary = months.findIndex(([month]) => month.endsWith("-01"));
  byId("chart-focus").textContent = focus
    ? formattedMonth(focus) + " / " + letterCount(summary.report_count)
    : "No counts available";
  if (summary.latest_empty_complete_month) {
    const note = byId("chart-note");
    const boundaryMonth = summary.end_date?.slice(0, 7) === summary.latest_empty_complete_month;
    note.textContent = formattedMonth(summary.latest_empty_complete_month)
      + (boundaryMonth ? " ends the window with zero sampled letters." : " had zero sampled letters.");
    note.hidden = false;
  }
  const maximum = Math.max(1, ...months.map(([, count]) => count));
  const bars = byId("chart-bars");
  const years = byId("chart-years");
  const data = byId("chart-data");
  months.forEach(([month, count], index) => {
    const description = formattedMonth(month) + " / " + letterCount(count);
    const bar = node("div", undefined, month === focus ? "chart-bar active" : "chart-bar");
    bar.title = description;
    const fill = node("i");
    fill.style.height = (100 * count / maximum) + "%";
    bar.append(fill);
    bars.append(bar);
    data.append(node("li", description));
    if (month.endsWith("-01") || (index === 0 && (firstJanuary < 0 || firstJanuary / months.length > .09))) {
      const label = node("span", month.slice(0, 4));
      label.style.left = (100 * index / months.length) + "%";
      years.append(label);
    }
  });
}

function normalized(value) {
  return value.normalize("NFKC").trim().toLowerCase();
}

function normalizedCitation(value) {
  return normalized(value).replace(/^(?:21\s*)?c\.?\s*f\.?\s*r\.?\s*/, "")
    .replace(/^[\s,:]*(?:parts?|sections?|§{1,2})\s*/, "")
    .replace(/\s+/g, "").replace(/(?:\([a-z0-9]+\))+$/, "");
}

function matchesCitation(rawCitation, submitted) {
  const citation = normalizedCitation(rawCitation);
  return citation === submitted || citation.startsWith(submitted + ".");
}

function validDate(value) {
  if (!value) return true;
  if (!/^(?!0000)\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(value + "T00:00:00Z");
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

function officialSource(raw) {
  try {
    const url = new URL(raw);
    return url.protocol === "https:" && ["fda.gov", "www.fda.gov"].includes(url.host) && !url.username && !url.password
      ? url.href : null;
  } catch {
    return null;
  }
}

function fieldValue(field) {
  const value = Array.isArray(field.value) ? field.value.join(", ") : field.value;
  return value || "No value extracted";
}

function fieldState(field) {
  if (field.analyst_review) return analystStates[field.analyst_review.decision];
  return field.review_required ? "Unresolved" : "";
}

function fieldReviewReason(key, field) {
  if (field.analyst_review?.decision === "escalate") return "analyst-escalation";
  if (key === "topics" && archive.summary.topic_review === "all") return "topic-policy";
  if (field.method === "product_category_ambiguity") return "category-ambiguity";
  if (field.method === "title_21_unresolved_shorthand") return "citation-shorthand";
  if (field.value === null || Array.isArray(field.value) && field.value.length === 0) return "missing-value";
  return "below-cutoff";
}

function modelSuggestions(suggestions) {
  const section = node("section", undefined, "topic-proposals");
  section.append(node("h3", "Local model suggestions"), node("p", "Proposed for analyst review.", "field-meta"));
  for (const proposal of suggestions) {
    section.append(
      node("p", proposal.label + " / Paragraph " + proposal.paragraph, "proposal-label"),
      node("p", [proposal.provider, proposal.model].filter(Boolean).join(" / "), "field-meta"),
    );
    for (const item of [proposal.evidence].flat()) {
      if (item) section.append(node("blockquote", item, "evidence"));
    }
  }
  return section;
}

function evidenceBlocks(key, evidence) {
  if (key !== "cfr") return evidence.map(item => node("blockquote", item, "evidence"));

  const groups = new Map();
  const passages = [];
  for (const item of evidence) {
    const match = /^(21 CFR [^|]+|Unresolved CFR shorthand) \| (Paragraph \d+: .+)$/.exec(item);
    if (!match) {
      passages.push({ passage: item, labels: [], triggersReview: false });
      continue;
    }
    const [, label, passage] = match;
    let group = groups.get(passage);
    if (!group) {
      group = { passage, labels: [], triggersReview: false };
      groups.set(passage, group);
      passages.push(group);
    }
    group.labels.push(label);
    if (label === unresolvedCitationLabel) group.triggersReview = true;
  }

  return passages.sort((a, b) => Number(b.triggersReview) - Number(a.triggersReview))
    .map(({ passage, labels, triggersReview }) => {
      if (!labels.length) return node("blockquote", passage, "evidence");
      const block = node("figure", undefined, triggersReview ? "evidence evidence-review" : "evidence");
      block.append(node("figcaption", labels.join(", ")), node("blockquote", passage));
      return block;
    });
}

function showRecord(row, selectedField = null) {
  const dialog = byId("record-dialog");
  byId("record-title").textContent = row.company;
  byId("record-summary").textContent = [row.date, row.record.fields.office?.value].filter(Boolean).join(" / ");
  const original = byId("original-link");
  const source = officialSource(row.record.source_url);
  original.hidden = !source;
  if (source) original.href = source;
  else original.removeAttribute("href");
  byId("protected-source").hidden = !row.record.source_url.startsWith("urn:docai:source:");

  const keys = Object.keys(labels);
  const orderedKeys = selectedField ? [selectedField, ...keys.filter(key => key !== selectedField)] : keys;
  const details = orderedKeys.map(key => {
    const field = row.record.fields[key];
    const selected = key === selectedField;
    const element = node("details", undefined, selected ? "field is-target" : "field");
    element.dataset.field = key;
    element.open = selectedField ? selected : Boolean(field.review_required);
    const heading = node("summary");
    const score = percent.format(field.confidence);
    const state = fieldState(field);
    const badge = field.analyst_review ? state
      : field.review_required ? score + " / " + reasonLabels[fieldReviewReason(key, field)] : score;
    const badgeClass = field.review_required ? "field-score status-chip flagged" : "field-score status-chip";
    heading.append(
      node("span", labels[key], "field-name"),
      node("span", badge, field.analyst_review || field.review_required ? badgeClass : "field-score"),
      node("span", fieldValue(field), "field-value"),
    );
    element.append(heading);
    if (field.analyst_review) {
      element.append(node("p", "Original extraction confidence / " + score, "field-meta"));
      if (state === "Corrected") {
        const original = fieldValue({ value: field.analyst_review.original_value });
        element.append(node("p", "Original extracted value / " + original, "field-meta"));
      }
      for (const [key, label] of [["review_rationale", "Analyst rationale"], ["review_reference", "Analyst reference"]]) {
        if (field.analyst_review[key]) {
          element.append(node("p", label + " / " + field.analyst_review[key], "field-meta review-metadata"));
        }
      }
    }
    element.append(node("p", "Method / " + (field.method || "Unavailable").replaceAll("_", " "), "field-meta"));
    const evidence = field.evidence || [];
    if (evidence.length) element.append(...evidenceBlocks(key, evidence));
    else element.append(node("p", "No supporting passage captured.", "field-meta"));
    if (key === "topics" && row.record.topic_suggestions?.length) {
      element.append(modelSuggestions(row.record.topic_suggestions));
    }
    if (key === "topics" && row.record.topic_backend_error) {
      element.append(node("p", "Local model request failed. Showing the rules output.", "field-meta"));
    }
    return element;
  });
  byId("record-fields").replaceChildren(...details);
  dialog.scrollTop = 0;
  dialog.showModal();
}

function tableRow(row, cells, headings) {
  const tr = node("tr");
  tr.dataset.recordId = row.record.id;
  tr.setAttribute("role", "row");
  cells.forEach((cell, index) => {
    cell.setAttribute("role", "cell");
    cell.dataset.label = headings[index];
  });
  tr.append(...cells);
  return tr;
}

function resultRow(row) {
  const identity = node("td");
  const link = node("button", row.company, "company-link");
  link.type = "button";
  link.addEventListener("click", () => showRecord(row));
  identity.append(link);
  if (row.record.subject) identity.append(node("span", row.record.subject, "subject"));

  const category = node("td");
  category.append(node("span", row.category, "category-chip"));
  const citations = node("td");
  for (const value of row.cfr.slice(0, 3)) citations.append(node("span", value, "citation-chip"));
  if (row.cfr.length > 3) citations.append(node("span", "+" + (row.cfr.length - 3), "citation-chip"));
  if (!row.cfr.length) {
    const missing = node("span", "—");
    missing.setAttribute("aria-label", "No citation extracted");
    citations.append(missing);
  }
  const date = node("td", row.date || "Not extracted", "issue-date");
  const status = node("td");
  const flagged = row.flags > 0;
  const reviewLabel = archive.summary.analyst_review && row.states.size
    ? [...row.states].join(" / ") : flagged ? row.flags + (row.flags === 1 ? " field" : " fields") : "No flags";
  status.append(node("span", reviewLabel, flagged ? "status-chip flagged" : "status-chip"));
  return tableRow(row, [identity, category, citations, date, status], letterHeadings);
}

function reviewFieldRow({ row, key, field, reason }) {
  const identity = node("td");
  identity.append(node("span", row.company, "review-company"));
  const fieldCell = node("td");
  const trigger = node("button", labels[key], "company-link review-trigger");
  trigger.type = "button";
  trigger.setAttribute("aria-label", "Inspect " + labels[key] + " for " + row.company);
  trigger.addEventListener("click", () => showRecord(row, key));
  fieldCell.append(trigger, node("span", reasonLabels[reason], "subject"));
  const value = node("td", fieldValue(field), "review-value");
  const score = node("td");
  score.append(node("span", percent.format(field.confidence), "status-chip flagged"));
  const date = node("td", row.date || "Not extracted", "issue-date");
  const tr = tableRow(row, [identity, fieldCell, value, score, date], fieldHeadings);
  tr.dataset.reviewField = key;
  tr.dataset.reviewReason = reason;
  return tr;
}

function initialize({records, summary, review_queue: reviewCsv}) {
  summarizeArchive(summary);
  if (summary.analyst_review) {
    const { accepted, corrected, escalated } = summary.analyst_review;
    const note = byId("private-review-note");
    note.textContent = `Private review view · ${accepted} accepted, ${corrected} corrected, ${escalated} escalated.`;
    note.hidden = false;
    byId("review-state-label").hidden = false;
  }
  if (typeof summary.review_threshold === "number") {
    byId("confidence-note").textContent = "Confidence reflects rule strength. The score cutoff is "
      + percent.format(summary.review_threshold) + ". Fields without an extracted value also require review. "
      + (summary.topic_review === "all" ? "The review policy includes every theme field. " : "")
      + (summary.analyst_review ? "Scores and passages describe the original rules extraction. " : "")
      + "Expand a field for evidence.";
  }
  const rows = records.map(record => ({
    record,
    company: record.fields.company.value || "Unknown company",
    category: record.fields.category.value || "Unclassified",
    cfr: record.fields.cfr.value || [],
    date: record.fields.letter_date.value || "",
    flags: Object.values(record.fields).filter(field => field.review_required).length,
    states: new Set(Object.values(record.fields).map(fieldState).filter(Boolean)),
  }));
  const rowsById = new Map(rows.map(row => [row.record.id, row]));
  const reviewQueue = reviewCsv.rows.map(([id, key, csv]) => {
    const row = rowsById.get(id);
    const field = row.record.fields[key];
    return { row, key, field, reason: fieldReviewReason(key, field), csv };
  });
  byId("queue-count").textContent = number.format(reviewQueue.length);

  const categoryInput = byId("category");
  const categories = [...new Set(rows.map(row => row.category))].sort();
  for (const category of categories) {
    const option = node("option", category);
    option.value = category;
    categoryInput.append(option);
  }
  const reviewFieldInput = byId("review-field");
  const reviewReasonInput = byId("review-reason");
  for (const [select, values] of [[reviewFieldInput, labels], [reviewReasonInput, reasonLabels]]) {
    for (const [value, label] of Object.entries(values)) {
      const option = node("option", label);
      option.value = value;
      select.append(option);
    }
  }

  let page = 0;
  let reviewOnly = false;
  let matchingReview = [];
  const latestFirst = (a, b) => b.date.localeCompare(a.date) || a.company.localeCompare(b.company);

  function update() {
    const company = normalized(byId("company").value);
    const citation = normalizedCitation(byId("citation").value);
    const category = categoryInput.value;
    const state = byId("review-state").value;
    const fromInput = byId("date-from");
    const throughInput = byId("date-to");
    const from = fromInput.value.trim();
    const through = throughInput.value.trim();
    const invalidFrom = !validDate(from);
    const invalidThrough = !validDate(through);
    const invalidDates = invalidFrom || invalidThrough;
    const invalidRange = Boolean(!invalidDates && from && through && from > through);
    fromInput.setAttribute("aria-invalid", String(invalidFrom));
    throughInput.setAttribute("aria-invalid", String(invalidThrough || invalidRange));
    const matches = row => !invalidDates && !invalidRange &&
      (!company || normalized(row.company).includes(company)) &&
      (!citation || row.cfr.some(value => matchesCitation(value, citation))) &&
      (!category || row.category === category) &&
      (reviewOnly || !state || row.states.has(state)) &&
      (!from || Boolean(row.date) && row.date >= from) &&
      (!through || Boolean(row.date) && row.date <= through);
    let filtered;
    if (reviewOnly) {
      const reviewField = reviewFieldInput.value;
      const reviewReason = reviewReasonInput.value;
      matchingReview = reviewQueue.filter(({ row, key, reason }) => matches(row)
        && (!reviewField || key === reviewField) && (!reviewReason || reason === reviewReason));
      filtered = matchingReview;
    } else {
      filtered = rows.filter(matches);
      const sort = byId("sort").value;
      if (sort === "company") {
        filtered.sort((a, b) => a.company.localeCompare(b.company) || latestFirst(a, b));
      } else if (sort === "review") {
        filtered.sort((a, b) => b.flags - a.flags || latestFirst(a, b));
      } else if (sort === "date-asc") {
        filtered.sort((a, b) => (a.date || "9999").localeCompare(b.date || "9999") || a.company.localeCompare(b.company));
      } else {
        filtered.sort(latestFirst);
      }
    }

    const size = filtered.length;
    const pageCount = Math.max(1, Math.ceil(size / pageSize));
    page = Math.min(page, pageCount - 1);
    const offset = page * pageSize;
    byId("results").replaceChildren(...filtered.slice(offset, offset + pageSize).map(reviewOnly ? reviewFieldRow : resultRow));
    const scope = reviewOnly ? reviewQueue.length : summary.letters;
    const noun = reviewOnly ? "field" : "letter";
    const matching = number.format(size) + " matching " + noun + (size === 1 ? "" : "s");
    byId("result-status").textContent = size
      ? "Showing " + number.format(offset + 1) + "–" + number.format(Math.min(offset + pageSize, size))
        + " of " + matching
        + (size === scope ? "" : " (" + number.format(scope) + " in view)")
      : matching;
    const empty = byId("empty-state");
    empty.hidden = size > 0;
    empty.textContent = invalidDates ? "Enter a valid date in YYYY-MM-DD format."
      : invalidRange ? "Choose an end date on or after the start date."
      : !rows.length ? "This snapshot contains no letters."
      : reviewOnly && !reviewQueue.length ? "This snapshot contains no flagged fields."
      : "No " + noun + "s match these filters.";

    byId("pager").hidden = pageCount < 2;
    byId("page-indicator").textContent = "Page " + number.format(page + 1) + " of " + number.format(pageCount);
    byId("prev").disabled = page === 0;
    byId("next").disabled = page + 1 >= pageCount;
  }

  function firstPage() {
    page = 0;
    update();
  }

  function changeMode(onlyReview) {
    reviewOnly = onlyReview;
    byId("mode-all").setAttribute("aria-pressed", String(!reviewOnly));
    byId("mode-review").setAttribute("aria-pressed", String(reviewOnly));
    byId("queue-filters").hidden = !reviewOnly;
    byId("queue-exports").hidden = !reviewOnly;
    byId("sort-label").hidden = reviewOnly;
    byId("review-state-label").hidden = reviewOnly || !summary.analyst_review;
    byId("queue-order").hidden = !reviewOnly;
    byId("letter-headings").hidden = reviewOnly;
    byId("field-headings").hidden = !reviewOnly;
    byId("result-table").classList.toggle("review-table", reviewOnly);
    byId("result-caption").textContent = reviewOnly
      ? "Flagged fields. Select a field to inspect source evidence."
      : "Warning letters. Select a company to inspect source evidence.";
    firstPage();
  }

  const form = byId("filters");
  form.addEventListener("input", firstPage);
  form.addEventListener("submit", event => event.preventDefault());
  form.addEventListener("reset", () => {
    byId("review-state").value = "";
    window.setTimeout(firstPage, 0);
  });
  byId("sort").addEventListener("change", firstPage);
  byId("review-state").addEventListener("change", firstPage);
  byId("mode-all").addEventListener("click", () => changeMode(false));
  byId("mode-review").addEventListener("click", () => changeMode(true));
  byId("review-export-filtered").addEventListener("click", () => {
    const contents = [reviewCsv.header, ...matchingReview.map(({ csv }) => csv)];
    const url = URL.createObjectURL(new Blob(contents, { type: "text/csv;charset=utf-8" }));
    const link = node("a");
    link.href = url;
    link.download = "review-queue-filtered.csv";
    link.hidden = true;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  byId("prev").addEventListener("click", () => { page -= 1; update(); });
  byId("next").addEventListener("click", () => { page += 1; update(); });
  update();

  const request = new URLSearchParams(window.location.hash.slice(1));
  const field = request.get("field");
  if (Object.hasOwn(labels, field)) {
    const row = rows.find(candidate => candidate.record.id === request.get("record"));
    if (row) {
      byId("mode-all").focus({ preventScroll: true });
      showRecord(row, field);
    }
  }
}

if (archive) {
  initialize(archive);
} else {
  byId("snapshot-dates").textContent = "Snapshot unavailable";
  byId("result-status").textContent = "The data file could not be loaded.";
  byId("empty-state").hidden = false;
  byId("empty-state").textContent = "Open the generated index.html alongside its data.js file.";
}
