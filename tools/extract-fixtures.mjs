#!/usr/bin/env node
// Extracts the legacy AgentLens content prototype's in-memory data model into JSON fixtures.
// Legacy: the UI reference is now "Maruti Suzuki Agentic AI Platform v1.2 1.html". Phase 6 of
// docs/plan.md is done — the checked-in batch under tests/fixtures/generated is engine-generated;
// re-run this script only to refresh the legacy content samples.
// Usage: node tools/extract-fixtures.mjs ["C:\path\to\AgentLens_UI_v2.html"]
// Defaults to ../AgentLens_UI_v2.html relative to this script.
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..");
const htmlPath = process.argv[2] || join(root, "AgentLens_UI_v2.html");
const outDir = join(root, "tests", "fixtures");

const src = readFileSync(htmlPath, "utf8");

/** Slice one `const|let|var NAME = ...;` declaration, tracking strings/comments/brackets. */
function sliceDecl(text, name) {
  const re = new RegExp(`\\b(?:const|let|var)\\s+${name}\\s*=`);
  const m = re.exec(text);
  if (!m) throw new Error(`declaration not found: ${name}`);
  let i = m.index + m[0].length;
  let depth = 0;
  let quote = null;
  let escaped = false;
  let lineComment = false;
  let blockComment = false;
  for (; i < text.length; i++) {
    const c = text[i];
    const n = text[i + 1];
    if (lineComment) { if (c === "\n") lineComment = false; continue; }
    if (blockComment) { if (c === "*" && n === "/") { blockComment = false; i++; } continue; }
    if (quote) {
      if (escaped) { escaped = false; continue; }
      if (c === "\\") { escaped = true; continue; }
      if (c === quote) quote = null;
      continue;
    }
    if (c === "/" && n === "/") { lineComment = true; i++; continue; }
    if (c === "/" && n === "*") { blockComment = true; i++; continue; }
    if (c === "'" || c === '"' || c === "`") { quote = c; continue; }
    if (c === "(" || c === "[" || c === "{") { depth++; continue; }
    if (c === ")" || c === "]" || c === "}") { depth--; continue; }
    if (c === ";" && depth === 0) return text.slice(m.index, i + 1);
  }
  throw new Error(`unterminated declaration: ${name}`);
}

/** Slice `function NAME(...) { ... }`. */
function sliceFn(text, name) {
  const re = new RegExp(`\\bfunction\\s+${name}\\s*\\(`);
  const m = re.exec(text);
  if (!m) throw new Error(`function not found: ${name}`);
  let i = text.indexOf("{", m.index);
  let depth = 0;
  let quote = null;
  let escaped = false;
  for (; i < text.length; i++) {
    const c = text[i];
    if (quote) {
      if (escaped) { escaped = false; continue; }
      if (c === "\\") { escaped = true; continue; }
      if (c === quote) quote = null;
      continue;
    }
    if (c === "'" || c === '"' || c === "`") { quote = c; continue; }
    if (c === "{") depth++;
    else if (c === "}" && --depth === 0) return text.slice(m.index, i + 1);
  }
  throw new Error(`unterminated function: ${name}`);
}

/** Slice from a marker to the end of another marker (inclusive) — keeps the statements that apply the rule. */
function sliceBetween(text, startMarker, endMarker) {
  const s = text.indexOf(startMarker);
  if (s < 0) throw new Error(`marker not found: ${startMarker}`);
  const e = text.indexOf(endMarker, s);
  if (e < 0) throw new Error(`end marker not found: ${endMarker}`);
  return text.slice(s, e + endMarker.length);
}

const names = [
  "DIMS", "DW", "PASS_AT", "MET", "MBY", "RS", "NA", "O15",
  "AG", "RUNS", "verdictOf", "CV", "T", "TR", "CL", "RV", "US",
  "AU0", "prev", "AU", "PACKS", "ROUTER", "PROFS", "KPIS",
  "NAV", "TITLES", "STEPS", "MODES",
];
// O14 is declared on the same statement as O15 (const O15=overall(0),O14=overall(1)),
// so it is resolved from scope rather than sliced separately.
const returned = [...names, "O14"];

const parts = [
  sliceDecl(src, "fnv"),
  ...names.map((n) =>
    n === "verdictOf"
      ? sliceBetween(
          src,
          "function verdictOf",
          "AG.forEach(a=>{const r=RUNS.find(x=>x.id===a.run);if(r){a.vd=r.vd;a.why=r.why}});"
        )
      : sliceDecl(src, n)
  ),
  sliceFn(src, "overall"),
];

const evaluate = new Function(`${parts.join("\n")}\nreturn {${returned.join(",")},overall};`);
const api = evaluate();

const meta = {
  source: htmlPath,
  source_bytes: Buffer.byteLength(src, "utf8"),
  source_sha256: createHash("sha256").update(src).digest("hex"),
  generated_by: "tools/extract-fixtures.mjs",
  note: "Fixtures are extracted from the prototype's own constants, after the verdict/coverage rules were made deterministic. Re-run after editing the HTML.",
};

const files = {
  "metrics.json": api.MET,
  "metric_scores.json": { scores: api.RS, not_assessable: api.NA },
  "scores.json": { v15: api.O15, v14: api.O14 },
  "agents.json": api.AG,
  "runs.json": api.RUNS,
  "conversations.json": api.CV,
  "transcripts.json": api.TR,
  "clusters.json": api.CL,
  "review_queue.json": api.RV,
  "users.json": api.US,
  "audit.json": api.AU,
  "suites.json": api.PACKS,
  "router.json": api.ROUTER,
  "profiles.json": api.PROFS,
  "kpis.json": api.KPIS,
  "navigation.json": { nav: api.NAV, titles: api.TITLES, steps: api.STEPS, modes: api.MODES },
};

mkdirSync(outDir, { recursive: true });
for (const [file, value] of Object.entries(files)) {
  writeFileSync(join(outDir, file), JSON.stringify(value, null, 2) + "\n", "utf8");
}
writeFileSync(join(outDir, "_manifest.json"), JSON.stringify(meta, null, 2) + "\n", "utf8");

const counts = Object.fromEntries(
  Object.entries(files).map(([f, v]) => [f, Array.isArray(v) ? v.length : Object.keys(v).length])
);
console.log(`wrote ${Object.keys(files).length + 1} files to ${outDir}`);
console.log(JSON.stringify(counts, null, 2));
console.log(JSON.stringify({ overall_v15: api.O15, overall_v14: api.O14 }, null, 2));
