/**
 * D62 (the operator via the overseer, Nov 18): combinations, not one-offs. The component ledger keeps every mechanism an
 * earlier candidate introduced, with the effect its candidate measured, so partial wins are stacked instead of thrown
 * away; the lint asks for one combination candidate a generation when two or more promising components exist, and
 * counts a combination of earlier components (or an ablation of a combination) as novel (D51).
 *
 * Drafting rules and observability only, like D51: nothing here is in the exam digest (that hashes the exam, the
 * instrument domains and the frozen files). Read-only on runs/ except `<runDir>/components.json` (the pack's own
 * snapshot at every dossier).
 *
 *   node pack/components.ts [--runs DIR] [--json FILE] [--md FILE]      (the ledger of every lineage under runs/)
 *
 * What the drafter sees: per component, aggregate paired deltas only (ΔK, ΔF, per condition category on known
 * scenarios, LLM calls per shift), the candidate's verdict and night flags, and the changed lines of promising
 * components. Never a first-time task, scenario or per-task number; never guard or held-out detail.
 */

import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { Files, RunScore } from "../../hegemon/core/pack.ts";
import { championEvalsAt, changeSet, layerOf, type PriorCandidate, priorCandidates, veilHits } from "./pack.ts";
import { isTid } from "./tid.ts";

// ---------------------------------------------------------------- the rule (D62; the text in docs/decisions)

/** Promising: measured; no regression- or guard-gate failure; and one of: a CI-positive part (one-sided 90 % lower
 * bound of ΔK, ΔF or ΔO above 0), a point-positive ΔK or ΔF, or a condition category up by at least
 * CATEGORY_MIN on at least CATEGORY_CELLS paired cells. */
export const CATEGORY_MIN = 0.1;
export const CATEGORY_CELLS = 6;
/** A component is in a candidate when this share of its added lines (those the champion does not already have) is. */
export const INCLUDE_MIN = 0.6;
/** A combination / ablation is mostly made of earlier components: this share of its added lines comes from them. */
export const COVERAGE_MIN = 0.3;   // L3 gen 2 (Nov 19): a real 2-candidate stack with glue covered 0.36; 0.5 failed it
/** Dossier budget for the promising components' changed lines (characters): per component, and in total. */
export const EXCERPT_PER = 3500;
export const EXCERPT_TOTAL = 24000;

// ---------------------------------------------------------------- condition categories (the drafters' own words)

const CATEGORY: Record<string, string> = {
  nominal: "nominal",
  hand_block_path: "person", hand_steal_relocate: "person",
  nudge_ball: "nudge", nudge_boat: "nudge",
  cart_offset: "moved/reach", cart_parked_badly: "moved/reach", obstacle_mid_reach: "moved/reach", pose_far: "moved/reach",
  camera_noise: "camera/light", camera_dropout: "camera/light", camera_dropouts: "camera/light",
  light_change: "camera/light", light_flicker: "camera/light",
  different_ball: "object", distractors_near: "object", friction_low: "object", missing_object: "object",
  stall_short: "stall", stall_long: "stall",
};

/** The condition category of a known dev scenario ("P4a/v2:hand_steal_relocate/reg" -> "person"). */
export function categoryOf(scenarioId: string): string {
  const parts = scenarioId.split("/");
  if (isTid(parts[0] ?? "")) return "other tasks";
  const cond = (parts[1] ?? "").replace(/^v\d+:/, "");
  return CATEGORY[cond] ?? "other";
}

// ---------------------------------------------------------------- file diffs and signatures

const AREA: Record<string, string> = {
  "skills/realtime/SKILL.md": "realtime-skill",
  "skills/crystallizer/SKILL.md": "crystallizer-skill",
  "settings.json": "settings",
  "skills/crystallizer/recipe.json": "recipe",
  "vla/config.json": "vla-config",
  "start-library.json": "start-library",   // D78: the start library a candidate chooses (its own layer and area)
};
export const areaOf = (file: string): string =>
  AREA[file] ?? file.replace(/\.(md|json)$/i, "").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "").toLowerCase();

const norm = (l: string): string => l.trim().replace(/\s+/g, " ").toLowerCase();
/** Lines too short or without words (fences, bullets, braces) match everywhere and say nothing about a mechanism. */
const meaningful = (l: string): boolean => l.length >= 8 && /[a-z]{3}/.test(l);

function flatJson(text: string): Map<string, string> | null {
  let v: unknown;
  try {
    v = JSON.parse(text);
  } catch {
    return null;
  }
  const out = new Map<string, string>();
  const walk = (x: unknown, path: string): void => {
    if (x && typeof x === "object" && !Array.isArray(x)) for (const [k, y] of Object.entries(x)) walk(y, path ? `${path}.${k}` : k);
    else out.set(path, JSON.stringify(x));
  };
  walk(v, "");
  return out;
}

export interface FileDiff {
  file: string;
  /** normalised signature entries: a markdown line, or `path=value` for a JSON leaf */
  adds: string[];
  removes: string[];
  /** the same, as written (for the dossier excerpt) */
  rawAdds: string[];
  rawRemoves: string[];
  /** markdown headings the changed lines fall under */
  sections: string[];
}

/** Per file the candidate carries, what it adds and removes against `base` (JSON: changed leaves; text: lines). */
export function fileDiffs(files: Files, base: Files): FileDiff[] {
  const out: FileDiff[] = [];
  for (const file of Object.keys(files).sort()) {
    const a = files[file] ?? "";
    const b = base[file] ?? "";
    if (a === b) continue;
    const d: FileDiff = { file, adds: [], removes: [], rawAdds: [], rawRemoves: [], sections: [] };
    const fa = file.endsWith(".json") ? flatJson(a) : null;
    const fb = file.endsWith(".json") ? (b ? flatJson(b) : new Map<string, string>()) : null;
    if (fa && fb) {
      for (const [k, v] of fa) if (fb.get(k) !== v) { d.adds.push(`${k}=${v}`); d.rawAdds.push(`${k}: ${v}`); }
      for (const [k, v] of fb) if (fa.get(k) !== v) { d.removes.push(`${k}=${v}`); d.rawRemoves.push(`${k}: ${v}`); }
    } else {
      const side = (text: string, other: Set<string>, keep: string[], raw: string[]) => {
        const seen = new Set<string>();
        let heading = "";
        for (const line of text.split("\n")) {
          if (/^#{1,4} /.test(line)) heading = line.replace(/^#+ /, "").trim();
          const n = norm(line);
          if (!meaningful(n) || other.has(n) || seen.has(n)) continue;
          seen.add(n);
          keep.push(n);
          raw.push(line.replace(/\s+$/, ""));
          if (heading && !d.sections.includes(heading)) d.sections.push(heading);
        }
      };
      side(a, new Set(b.split("\n").map(norm)), d.adds, d.rawAdds);
      side(b, new Set(a.split("\n").map(norm)), d.removes, d.rawRemoves);
    }
    if (d.adds.length + d.removes.length > 0) out.push(d);
  }
  return out;
}

/** The champion's own entries per file (normalised lines, or `path=value` JSON leaves). */
function entriesOf(files: Files): Map<string, Set<string>> {
  const out = new Map<string, Set<string>>();
  for (const [file, text] of Object.entries(files)) {
    const fj = file.endsWith(".json") ? flatJson(text) : null;
    out.set(file, fj ? new Set([...fj].map(([k, v]) => `${k}=${v}`)) : new Set(text.split("\n").map(norm)));
  }
  return out;
}

// ---------------------------------------------------------------- effects

export interface Effect {
  /** measured | pending (no verdict yet) | screened (D28: its nights changed nothing) | not-measured (night cutoff:
   * every night hit its wall cap before any rehearsal finished, so nothing could ship and dev never ran: untested, not
   * weak) | voided (instrument defect) | invalid (D59/D61: a learned skill's training job failed) | confounded (D120:
   * measured, but the comparison cannot separate the idea from night luck: like-for-like effect not shown; set only by
   * an operator annotation; never promising, never a win, never an untested retry) | null candidate (D120 addendum,
   * D122: the champion's files unchanged, re-run as the generation's control; no component, never credited) */
  status: "measured" | "pending" | "screened" | "not-measured" | "voided" | "invalid" | "confounded" | "null candidate";
  /** not-measured: why ("night cutoff", or "lane-starved nights" when an apparatus lane-capacity record covers its
   * generation) */
  cause?: string;
  /** per night: did it run out of time (no completed rehearsal, or its last rehearsal covered too few orders) */
  outOfTime?: boolean[];
  /** its generation's nights ran on reduced lane capacity (change-ledger.jsonl `lane-capacity`, overseer ruling Nov 18):
   * night outcomes that ran out of time say nothing about the idea; dev deltas vs the same-generation champion stay valid */
  laneStarved?: boolean;
  /** D95: nights an operator voided for a rig fault (rounds/<id>/night-void.json): left out of `nights` and of the score */
  nightsVoided?: number[];
  note?: string;
  verdict?: string;
  promoted?: boolean;
  /** the champion it was compared with (its own generation's) */
  champion?: string;
  dK?: number; ciK?: [number, number]; lowerK?: number;
  dF?: number; ciF?: [number, number]; lowerF?: number;
  /** the objective (= K in a lineage without first-time tasks) */
  dO?: number; ciO?: [number, number]; lowerO?: number;
  /** known scenarios only: scenario-mean paired Δ of L2-off success per condition category, and its paired cells */
  categories?: Record<string, { d: number; n: number }>;
  /** L2-on LLM calls per shift, paired dev-on cells (known scenarios) */
  dCalls?: number; nCalls?: number;
  /** D104: what an operator annotation (lineages/component-annotations.json) replaced: the numbers the generation's
   * record gave, kept for the record; never read as this candidate's effect */
  recorded?: { dO?: number; ciO?: [number, number]; dK?: number; dF?: number; verdict?: string };
  /** D104: a later generation carries it (an operator carry), e.g. "lineage 9 gen 1" */
  carried?: string;
  /** D104: false = not offered as a retry (e.g. the start-library reset itself); absent = retriable when untested */
  retry?: boolean;
  /** D104: its round started from a start library the champion's cells did not run on (a shared offset when every
   * candidate of the generation did): "start library <sha> vs the champion's <sha>" */
  startOffset?: string;
  /** per night: did it ship a library */
  nights?: boolean[];
  /** secondary gates it failed, by kind ("LLM calls", "regression", ...) */
  gates?: string[];
  regressionFailed?: boolean;
  guardFailed?: boolean;
}

const readJson = <T>(p: string): T | undefined => {
  try {
    return JSON.parse(readFileSync(p, "utf8")) as T;
  } catch {
    return undefined;
  }
};
const r3 = (x: number) => Math.round(x * 1000) / 1000;
const avg = (xs: number[]) => (xs.length ? xs.reduce((s, x) => s + x, 0) / xs.length : Number.NaN);

/** Hegemon (Nov 18, L3 gen 1 "hand-checker-from-own-audit"): a D28 no-change round whose every night hit its wall
 * cap before a rehearsal finished (round.json: no night has a completed rehearsal; a night's night.json hard_cap shows
 * rehearsals cut, or the night ran to its cap) was never measured: the mechanism is untested, not weak. The note, or
 * null when the nights did finish a rehearsal (a real D28 no-change). */
export function nightCutoff(runDir: string, id: string, nights: { wall_s?: number; rehearsal?: { sha?: string | null; orders?: number | null } }[],
  laneStarved = false): string | null {
  if (!nights.length || nights.some((n) => n.rehearsal?.sha || (n.rehearsal?.orders ?? 0) > 0)) return null;
  const caps: number[] = [];
  let cutAny = false;
  nights.forEach((n, k) => {
    const nj = readJson<{ hard_cap?: { cap_min?: number; rehearsals_cut?: number } }>(
      join(runDir, "rounds", k === 0 ? id : `${id}.n${k}`, "night", "night.json"));
    if (nj?.hard_cap?.cap_min) caps.push(nj.hard_cap.cap_min);
    if ((nj?.hard_cap?.rehearsals_cut ?? 0) > 0) cutAny = true;
    else if (nj?.hard_cap?.cap_min && (n.wall_s ?? 0) >= nj.hard_cap.cap_min * 60 * 0.98) cutAny = true;
  });
  if (!cutAny) return null;
  const cap = caps.length ? `the ${Math.max(...caps)}-min cap` : "the wall cap";
  return `${laneStarved ? "lane-starved nights (its generation's nights ran on reduced lane capacity, an apparatus " +
    "incident)" : "night cutoff"}: ${nights.length === 1 ? "its night" : `all ${nights.length} nights`} hit ${cap} before any ` +
    "rehearsal finished, so nothing could ship and dev never ran (D28). Untested, not weak" +
    `${laneStarved ? "; it deserves a fair retry" : ""}: a later candidate or a ` +
    "combination may carry it with a night plan that fits the cap (the dossier's Night time budget: head-only training " +
    "in about 10 min, a rehearsal sized to the cap with the recipe's ship.full_set_frac)";
}

/** Generations of a lineage whose nights ran on reduced lane capacity: change-ledger.jsonl rows with subject
 * `lane-capacity` and a generation (an apparatus incident the operator recorded; overseer ruling, Nov 18). */
export function laneStarvedGens(runDir: string): Set<number> {
  const out = new Set<number>();
  let text = "";
  try {
    text = readFileSync(join(runDir, "change-ledger.jsonl"), "utf8");
  } catch {
    return out;
  }
  for (const line of text.split("\n")) {
    if (!line.includes("lane-capacity")) continue;
    try {
      const r = JSON.parse(line) as { subject?: string; generation?: number };
      if (r.subject === "lane-capacity" && typeof r.generation === "number") out.add(r.generation);
    } catch {
      // a torn line
    }
  }
  return out;
}

/** Per night of a round: did it run out of time (the night driver's ship_reason: no completed rehearsal, or its last
 * rehearsal covered fewer orders than needed). */
export function nightsOutOfTime(runDir: string, id: string, n: number): boolean[] {
  return Array.from({ length: n }, (_, k) => {
    const nj = readJson<{ ship_reason?: string }>(join(runDir, "rounds", k === 0 ? id : `${id}.n${k}`, "night", "night.json"));
    return /no completed rehearsal|covered \d+ orders?, \d+ needed/i.test(String(nj?.ship_reason ?? ""));
  });
}

/** A core gate reason as its kind (never the raw text: it may name regression scenarios and counts). */
export function gateKind(reason: string): string | null {
  const ft = reason.startsWith("first-time: ") ? "first-time " : "";
  const r = ft ? reason.slice("first-time: ".length) : reason;
  if (/^objective lower bound/.test(r)) return null;   // the selection criterion itself, not a secondary gate
  if (/^regression/.test(r)) return "regression";
  if (/LLM calls/.test(r)) return `${ft}LLM calls`;
  if (/L2-on success/.test(r)) return `${ft}L2-on success`;
  if (/^strict/.test(r)) return "strict";
  if (/fast layer p95/.test(r)) return "fast-layer latency";
  const p = /^part (\w+) lower bound/.exec(r);
  if (p) return `${({ first_time: "F", known: "K", static_known: "K_S", static_first_time: "F_S", dyn_known: "K_D" } as Record<string, string>)[p[1]] ?? p[1]} non-inferiority`;
  const tl = /^top-line (STATIC|DYNAMICS)( lower bound|: no paired runs)/.exec(r);
  if (tl) return `${tl[1]} non-inferiority`;
  if (/^DYNAMICS: regression/.test(r)) return "DYNAMICS regression";
  if (/^P-14 per-part void/.test(r)) return "per-part void";
  if (/^guard (STATIC|DYNAMICS) /.test(r) || /^top-line guard/.test(r)) return "top-line guard";
  return "other";
}

interface GenRecord {
  gen: number;
  championBefore: string;
  candidates: { id: string; screenedOut?: boolean; passed?: boolean; gate?: string[];
    compare?: { objective: { delta: number; ci90: [number, number]; lower: number };
      parts?: Record<string, { delta: number; ci90: [number, number]; lower: number }> } }[];
  guard?: { candidate: string; passed: boolean } | null;
  winner?: string | null;
}

/** One candidate's measured effect from its lineage run dir: the generation record (Δ and CI against that generation's
 * champion), its dev runs against the champion's (categories, LLM calls), and its round (nights shipped). */
export function candidateEffect(runDir: string, gen: number, id: string, verdict?: string): Effect {
  const rounds = join(runDir, "rounds", id);
  const round = readJson<{ nights?: { shipped?: boolean; wall_s?: number; rehearsal?: { sha?: string | null; orders?: number | null } }[] }>(join(rounds, "round.json"));
  const e: Effect = { status: "pending", ...(verdict ? { verdict } : {}) };
  if (round?.nights?.length) {
    const nv = readJson<{ nights?: Record<string, unknown> }>(join(rounds, "night-void.json"));   // D95
    const voided = new Set(Object.keys(nv?.nights ?? {}).map(Number).filter((k) => Number.isInteger(k)));
    if (voided.size) e.nightsVoided = [...voided].sort((a, b) => a - b);
    e.nights = round.nights.filter((_, k) => !voided.has(k)).map((n) => Boolean(n.shipped));
    const oot = nightsOutOfTime(runDir, id, round.nights.length).filter((_, k) => !voided.has(k));
    if (oot.some(Boolean)) e.outOfTime = oot;
  }
  if (laneStarvedGens(runDir).has(gen)) e.laneStarved = true;
  if (existsSync(join(rounds, "null-candidate.json")))   // D122: the pack's marker (rounds/<id>/null-candidate.json)
    return { ...e, status: "null candidate", note: "the champion's files unchanged, re-run as the generation's control: credits no idea" };
  // D133: an instrument-void ruling wins over a deferral (a deferred candidate withdrawn when its generation was voided is
  // not "carried into the next generation")
  if (existsSync(join(rounds, "instrument-void.json")))
    return { ...e, status: "voided", note: "round voided for an instrument defect: never measured" };
  if (existsSync(join(rounds, "deferred.json"))) {   // D122: one candidate per generation; this one was carried untested
    // Hegemon's ruling 2 (Nov 24): still in the queue when its lineage ended -> never tested, not carried; the next
    // lineage's first dossier lists it as an untested idea (pack.ts priorLineageIdeas)
    if (existsSync(join(runDir, "ended.json")) && (readJson<{ queue?: { round?: string }[] }>(join(runDir, "candidate-queue.json"))
      ?.queue ?? []).some((q) => q.round === id))
      return { ...e, status: "screened", note: "never tested (D122: deferred untested, still in the queue when its lineage ended): " +
        "not carried; listed as an untested idea in the next lineage's first dossier" };
    return { ...e, status: "screened", note: "deferred untested (D122: one candidate per generation): carried into the next generation" };
  }
  const invalid = existsSync(rounds) ? readdirSync(rounds).find((f) => /^[a-z0-9_]+-invalid\.json$/.test(f)) : undefined;
  if (invalid)   // D59/D61: a learned skill's training job failed or overran (rounds/<id>/<skill>-invalid.json)
    return { ...e, status: "invalid", note: `the ${invalid.replace("-invalid.json", "")} training job failed or overran: never scored` };
  if (existsSync(join(rounds, "no-change.json"))) {
    const cut = nightCutoff(runDir, id, round?.nights ?? [], e.laneStarved);
    if (cut) return { ...e, status: "not-measured", cause: e.laneStarved ? "lane-starved nights" : "night cutoff", note: cut };
    return { ...e, status: "screened", note: "every night kept the champion's library (D28): never measured" };
  }
  const rec = readJson<GenRecord>(join(runDir, "gens", `gen-${gen}`, "record.json"));
  const rc = rec?.candidates.find((c) => c.id === id);
  if (rc?.screenedOut) return { ...e, status: "screened", note: "screened out before evaluation" };
  if (!rec || !rc?.compare) return { ...e, note: "no verdict yet" };
  const o = rc.compare.objective;
  const known = rc.compare.parts?.known;
  const ft = rc.compare.parts?.first_time;
  Object.assign(e, { status: "measured", champion: rec.championBefore, promoted: rec.winner === id });
  Object.assign(e, { dO: o.delta, ciO: o.ci90, lowerO: o.lower });
  if (known) Object.assign(e, { dK: known.delta, ciK: known.ci90, lowerK: known.lower });
  else Object.assign(e, { dK: o.delta, ciK: o.ci90, lowerK: o.lower });   // no parts: the objective is K
  if (ft) Object.assign(e, { dF: ft.delta, ciF: ft.ci90, lowerF: ft.lower });
  const kinds = [...new Set((rc.gate ?? []).map(gateKind).filter((k): k is string => k !== null))];
  if (kinds.length) e.gates = kinds;
  e.regressionFailed = kinds.includes("regression");
  e.guardFailed = Boolean(rec.guard && rec.guard.candidate === id && !rec.guard.passed);
  const cand = readJson<RunScore[]>(join(runDir, "evals", `g${gen}-${id}-dev.json`));
  const champ = championEvalsAt(runDir, gen, rec.championBefore);
  if (cand && champ) Object.assign(e, pairedAggregates(cand, champ));
  return e;
}

/** Known scenarios only (a first-time run never contributes): category Δ and LLM calls Δ over cells valid in both. */
export function pairedAggregates(cand: RunScore[], champ: RunScore[]): Pick<Effect, "categories" | "dCalls" | "nCalls"> {
  // L13 (exam dynamics): static_first_time is first-time too; dyn_known is known
  const known = (rs: RunScore[]) => rs.filter((r) => r.valid && r.part !== "first_time" && r.part !== "static_first_time");
  const other = new Map(known(champ).map((r) => [`${r.scenarioId}#${r.rep}`, r] as const));
  const byScen = new Map<string, { a: number[]; b: number[] }>();
  const ca: number[] = [], cb: number[] = [];
  for (const r of known(cand)) {
    const o = other.get(`${r.scenarioId}#${r.rep}`);
    if (!o) continue;
    const s = byScen.get(r.scenarioId) ?? { a: [], b: [] };
    s.a.push(r.score);
    s.b.push(o.score);
    byScen.set(r.scenarioId, s);
    const x = r.metrics?.llm_calls_on, y = o.metrics?.llm_calls_on;
    if (typeof x === "number" && typeof y === "number" && Number.isFinite(x) && Number.isFinite(y)) {
      ca.push(x);
      cb.push(y);
    }
  }
  const cats = new Map<string, { ds: number[]; n: number }>();
  for (const [s, v] of byScen) {
    const c = categoryOf(s);
    const g = cats.get(c) ?? { ds: [], n: 0 };
    g.ds.push(avg(v.a) - avg(v.b));
    g.n += v.a.length;
    cats.set(c, g);
  }
  const out: Pick<Effect, "categories" | "dCalls" | "nCalls"> = {
    categories: Object.fromEntries([...cats].sort().map(([c, g]) => [c, { d: r3(avg(g.ds)), n: g.n }])),
  };
  if (ca.length) Object.assign(out, { dCalls: r3(avg(ca) - avg(cb)), nCalls: ca.length });
  return out;
}

/** Why a measured effect is promising (D62), or null. */
export function promisingWhy(e: Effect): string | null {
  if (e.status !== "measured" || e.regressionFailed || e.guardFailed) return null;
  const why: string[] = [];
  const part = (name: string, d?: number, lower?: number) => {
    if (typeof lower === "number" && lower > 0) why.push(`${name} CI-positive`);
    else if (typeof d === "number" && d > 0) why.push(`${name} +${d.toFixed(3)}`);
  };
  part("ΔK", e.dK, e.lowerK);
  part("ΔF", e.dF, e.lowerF);
  if (!why.length && typeof e.lowerO === "number" && e.lowerO > 0) why.push("ΔO CI-positive");
  for (const [c, v] of Object.entries(e.categories ?? {}))
    if (v.d >= CATEGORY_MIN && v.n >= CATEGORY_CELLS) why.push(`${c} +${v.d.toFixed(2)}`);
  return why.length ? why.join(", ") : null;
}

// ---------------------------------------------------------------- the ledger

export interface Component {
  /** stable: l<lineage>/g<gen>/<candidate label>/<area> */
  id: string;
  candidate: string;
  label: string;
  lineage: number;
  gen: number;
  area: string;
  file: string;
  layer: string;
  sections: string[];
  tags: string[];
  /** the other components of the same candidate (one measured effect for all of them) */
  bundle: string[];
  effect: Effect;
  promising: string | null;
  /** normalised signature (in memory only; not in components.json) */
  adds: string[];
  removes: string[];
  rawAdds: string[];
  rawRemoves: string[];
}

export interface Classification {
  kind: "combination" | "ablation" | "new";
  /** the earlier components this candidate contains */
  components: string[];
  /** ablation of a promoted combination: the champion's component it takes out */
  removed?: string[];
  /** ablation: the combination it ablates (a candidate id, or "#k" for this generation's candidate k) */
  of?: string;
  /** share of its added lines that come from earlier components */
  coverage: number;
  /** D62 addendum (Nov 20): recognised from the candidate's declared `combines`, not from verbatim lines */
  declared?: string[];
}

export interface LedgerCandidate {
  id: string; label: string; lineage: number; gen: number; components: string[]; effect: Effect;
  kind: Classification["kind"]; of?: string; includes?: string[];
  /** D92 addendum 2: the carried (rig-voided) candidate this one merged onto its champion: a new measurement of that
   * mechanism, against this candidate's own generation's champion */
  merges?: string;
}

export interface Ledger {
  version: 1;
  rule: { category_min: number; category_cells: number; include_min: number; coverage_min: number };
  candidates: LedgerCandidate[];
  components: Component[];
}

const LEARNED = /fine-?tun|\btrain(s|ed|ing)?\b|backbone|checkpoint|gpu_train|decision head|small (vision|cnn|model)/i;
const lineageNum = (s: string) => Number(/(\d+)$/.exec(s)?.[1] ?? 0);
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "candidate";

/** Every earlier candidate's components, with its effect, oldest first (lineage, then generation, then id). */
/** D104: the operator's annotations of the ledger (lineages/component-annotations.json, in the repo, outside the
 * digest): `candidates["lineage-K/<id>"] = {status, cause, note, carried?, retry?}` replaces a candidate's effect status
 * (its record's numbers move to `recorded`). The generator reads it on every build; a missing file changes nothing. */
export interface Annotation { status?: Effect["status"]; cause?: string; note?: string; carried?: string; retry?: boolean }
export const ANNOTATIONS = join(dirname(fileURLToPath(import.meta.url)), "..", "lineages", "component-annotations.json");
export function readAnnotations(path = process.env.JH_COMPONENT_ANNOTATIONS ?? ANNOTATIONS): Record<string, Annotation> {
  const v = readJson<{ candidates?: Record<string, Annotation> }>(path);
  return v?.candidates && typeof v.candidates === "object" ? v.candidates : {};
}

export function annotate(e: Effect, a: Annotation | undefined): Effect {
  if (!a) return e;
  const out: Effect = { ...e };
  if (a.status && a.status !== e.status) {
    if (e.status === "measured") {
      out.recorded = { ...(e.dO !== undefined ? { dO: e.dO, ciO: e.ciO } : {}), ...(e.dK !== undefined ? { dK: e.dK } : {}),
        ...(e.dF !== undefined ? { dF: e.dF } : {}), ...(e.verdict ? { verdict: e.verdict } : {}) };
      for (const k of ["dO", "ciO", "lowerO", "dK", "ciK", "lowerK", "dF", "ciF", "lowerF", "categories", "dCalls", "nCalls", "gates",
        "regressionFailed", "guardFailed"] as const) delete out[k];
    }
    out.status = a.status;
  }
  if (a.cause) out.cause = a.cause;
  if (a.note) out.note = a.note;
  if (a.carried) out.carried = a.carried;
  if (a.retry === false) out.retry = false;
  return out;
}

/** D104: the start library a round started from that the champion's round did not (the reset offset), or null. */
export function startOffset(runDir: string, id: string, champion: string | undefined): string | null {
  if (!champion || champion === id) return null;
  type R = { library_in?: string; start_library?: { library_sha?: string } };
  const r = readJson<R>(join(runDir, "rounds", id, "round.json"));
  const sha = r?.start_library?.library_sha?.slice(0, 8);
  if (!sha) return null;
  const c = readJson<R>(join(runDir, "rounds", champion, "round.json"));
  const csha = c?.start_library?.library_sha?.slice(0, 8) ??
    readJson<{ library_sha?: string }>(`${(c?.library_in ?? "").replace(/\/+$/, "")}.json`)?.library_sha?.slice(0, 8);
  if (csha && csha === sha) return null;
  return `started from the start library ${sha}; the champion's cells ran on ${csha ? `its library ${csha}` : "its own library"}`;
}

export function buildLedger(prior: PriorCandidate[], runsRoot: string, annotations: Record<string, Annotation> = readAnnotations()): Ledger {
  const sorted = [...prior].sort((a, b) => lineageNum(a.lineage) - lineageNum(b.lineage) || a.gen - b.gen || a.id.localeCompare(b.id));
  const led: Ledger = {
    version: 1,
    rule: { category_min: CATEGORY_MIN, category_cells: CATEGORY_CELLS, include_min: INCLUDE_MIN, coverage_min: COVERAGE_MIN },
    candidates: [],
    components: [],
  };
  const usedIds = new Set<string>();
  for (const p of sorted) {
    const lin = lineageNum(p.lineage);
    const effect = annotate(candidateEffect(join(runsRoot, p.lineage), p.gen, p.id, p.verdict), annotations[`${p.lineage}/${p.id}`]);
    try {
      const off = startOffset(join(runsRoot, p.lineage), p.id, effect.champion ??
        readJson<{ championBefore?: string }>(join(runsRoot, p.lineage, "gens", `gen-${p.gen}`, "record.json"))?.championBefore);
      if (off) effect.startOffset = off;
    } catch {
      // a note only
    }
    const base = p.base ?? {};
    // what it was: classified against the components of every earlier candidate, with its own lineage's seed as base
    const earlier = led.components.filter((c) => c.lineage < lin || (c.lineage === lin && c.gen < p.gen));
    // D92 addendum 2: a merge re-measures the carried candidate's mechanism on top of its champion; without a declaration
    // of its own it is read as the carried candidate's declared combination (as the exact carry keeps its `combines`)
    const carried = p.merges ? sorted.find((q) => q.id === p.merges) : undefined;
    const declared = p.combines?.length ? p.combines : carried?.combines;
    const dec = declared?.length ? declaredCombination(declared, p.files, base, earlier) : undefined;
    const cls = dec?.cls ?? classify(p.files, base, earlier);
    const comps: Component[] = [];
    for (const d of fileDiffs(p.files, base)) {
      let id = `l${lin}/g${p.gen}/${slug(p.label)}/${areaOf(d.file)}`;
      if (usedIds.has(id)) id = `l${lin}/g${p.gen}/${slug(p.label)}-${p.id.slice(-6)}/${areaOf(d.file)}`;
      usedIds.add(id);
      const layer = layerOf(changeSet({ [d.file]: "x" }, { [d.file]: "y" }));
      comps.push({
        id, candidate: p.id, label: p.label, lineage: lin, gen: p.gen, area: areaOf(d.file), file: d.file,
        layer: layer === "none" ? "other" : layer, sections: d.sections.slice(0, 8),
        tags: LEARNED.test(d.rawAdds.join("\n")) ? ["learned-model"] : [], bundle: [], effect, promising: null,
        adds: d.adds.map((x) => `${d.file}:+${x}`), removes: d.removes.map((x) => `${d.file}:-${x}`),
        rawAdds: d.rawAdds, rawRemoves: d.rawRemoves,
      });
    }
    const why = promisingWhy(effect);
    for (const c of comps) {
      c.bundle = comps.filter((o) => o !== c).map((o) => o.id);
      // a combination's own lines restate its constituents: the constituents are what is matched and stacked
      c.promising = cls.kind === "new" ? why : null;
    }
    led.components.push(...comps.filter(() => cls.kind === "new"));
    led.candidates.push({
      id: p.id, label: p.label, lineage: lin, gen: p.gen, components: comps.map((c) => c.id), effect, kind: cls.kind,
      ...(cls.of ? { of: cls.of } : {}), ...(cls.kind !== "new" ? { includes: cls.components } : {}),
      ...(p.merges ? { merges: p.merges } : {}),
    });
    // a combination or ablation: its components stay out of matching (their lines are the constituents'), but its
    // effect is the evidence for the stack; record it on the ledger row above
    if (cls.kind !== "new") led.components.push(...comps.map((c) => ({ ...c, promising: null, adds: [], removes: [] })));
  }
  // D104: a generation whose every candidate started from a start library its champion's cells did not run on shares
  // that offset: its deltas against the champion all carry it (compare them with each other, not with the champion)
  const byGen = new Map<string, LedgerCandidate[]>();
  for (const c of led.candidates) byGen.set(`${c.lineage}/${c.gen}`, [...(byGen.get(`${c.lineage}/${c.gen}`) ?? []), c]);
  for (const cs of byGen.values()) {
    if (cs.length < 2 || !cs.every((c) => c.effect.startOffset)) continue;
    for (const c of cs) c.effect.startOffset = `all ${cs.length} candidates of the generation ${c.effect.startOffset} (D104: a shared ` +
      "start-library offset: compare them with each other, not with the champion)";
  }
  return led;
}

/** What a candidate is against the ledger (D62): a combination of >= 2 earlier components from >= 2 candidates, an
 * ablation (a combination minus one component, or the champion minus one of its components), or new. `sameDraft`:
 * this generation's accepted candidates' classifications (an ablation of one of them is fine in the same draft). */
export function classify(files: Files, champion: Files, comps: Component[], sameDraft: (Classification | undefined)[] = []): Classification {
  const diffs = fileDiffs(files, champion);
  const sAdds = new Set(diffs.flatMap((d) => d.adds.map((x) => `${d.file}:+${x}`)));
  const sRem = new Set(diffs.flatMap((d) => d.removes.map((x) => `${d.file}:-${x}`)));
  const champ = entriesOf(champion);
  const inChamp = (sig: string) => {
    const i = sig.indexOf(":+");
    return champ.get(sig.slice(0, i))?.has(sig.slice(i + 2)) ?? false;
  };
  const included: Component[] = [];
  const removed: Component[] = [];
  const absorbed: Component[] = [];
  const covered = new Set<string>();
  for (const c of comps) {
    if (!c.adds.length) continue;
    const eff = c.adds.filter((s) => !inChamp(s));
    if (eff.length === 0) {
      absorbed.push(c);
      const back = c.adds.filter((s) => sRem.has(s.replace(":+", ":-"))).length / c.adds.length;
      if (back >= INCLUDE_MIN) removed.push(c);
      continue;
    }
    const hit = eff.filter((s) => sAdds.has(s));
    if (hit.length / eff.length >= INCLUDE_MIN) {
      included.push(c);
      for (const s of hit) covered.add(s);
    }
  }
  const coverage = sAdds.size ? covered.size / sAdds.size : 0;
  const ids = included.map((c) => c.id);
  const origins = new Set(included.map((c) => c.candidate));
  if (removed.length === 1 && included.length === 0 && absorbed.length >= 2 && sAdds.size <= sRem.size)
    return { kind: "ablation", components: [], removed: [removed[0].id], of: "the champion", coverage };
  const minusOne = (whole: string[]) => whole.length - ids.length === 1 && ids.length > 0 && ids.every((x) => whole.includes(x));
  // a combination of this generation minus one component: a paired ablation in the same draft (even when what is
  // left still stacks components of two candidates)
  if (coverage >= COVERAGE_MIN)
    for (const [k, o] of sameDraft.entries())
      if (o?.kind === "combination" && minusOne(o.components)) return { kind: "ablation", components: ids, of: `#${k + 1}`, coverage };
  if (coverage >= COVERAGE_MIN && origins.size >= 2) return { kind: "combination", components: ids, coverage };
  if (coverage >= COVERAGE_MIN && ids.length >= 1) {
    const set = new Set(ids);
    // an earlier combination, or an earlier candidate that changed several files (a bundle), minus one component;
    // never a plain re-run of an earlier candidate (exactly its components)
    const byCand = new Map<string, string[]>();
    for (const c of comps) if (c.adds.length) byCand.set(c.candidate, [...(byCand.get(c.candidate) ?? []), c.id]);
    const rerun = [...byCand.values()].some((w) => w.length === set.size && w.every((x) => set.has(x)));
    if (!rerun) {
      for (const [cand, whole] of byCand) if (whole.length >= 2 && minusOne(whole)) return { kind: "ablation", components: ids, of: cand, coverage };
    }
  }
  return { kind: "new", components: ids, coverage };
}

// ---------------------------------------------------------------- the ledger of a runs root (cached for the lint)

let cache: { at: number; root: string; led: Ledger } | null = null;
const CACHE_MS = 120_000;

export function ledgerFor(runsRoot: string = process.env.JH_RUNS ?? "/data/jane-hegemon/runs", now = Date.now(), fresh = false): Ledger {
  if (!fresh && cache && cache.root === runsRoot && now - cache.at < CACHE_MS) return cache.led;
  const led = buildLedger(priorCandidates(runsRoot), runsRoot);
  cache = { at: now, root: runsRoot, led };
  return led;
}

export function _resetLedgerCache(): void {
  cache = null;
}

/** D62 addendum (overseer, Nov 20): a combination recognised by reference, not by verbatim lines (the line matcher of
 * `classify` waived the requirement twice, in lineage 3 gen 2 and lineage 5 gen 1, because drafters reword). The
 * candidate's manifest field `combines` names earlier candidates: a candidate id (g1-541bb9b9c2523d11), a component id
 * (l4/g1/<label>/<area>) or a candidate's component prefix (l4/g1/<label>). It is a combination when it names >= 2
 * distinct earlier candidates and, for each, the draft adds at least one meaningful line to (or changes a key of) at
 * least one file that a named component of it changed. -> the classification, or the problems to send back for repair
 * (nothing at all for an empty or absent declaration). */
export function declaredCombination(combines: unknown, files: Files, champion: Files, comps: Component[]):
  { cls?: Classification; problems: string[]; candidates: string[] } {
  if (combines === undefined || combines === null || (Array.isArray(combines) && combines.length === 0)) return { problems: [], candidates: [] };
  if (!Array.isArray(combines) || combines.some((x) => typeof x !== "string" || !x.trim()))
    return { problems: ["combines must be a list of earlier candidate ids or component ids (strings)"], candidates: [] };
  const refs = [...new Set((combines as string[]).map((x) => x.trim()))];
  const changed = new Map(fileDiffs(files, champion).filter((d) => d.adds.length > 0).map((d) => [d.file, d] as const));
  const problems: string[] = [];
  const named = new Map<string, Component[]>();   // candidate id -> its named components
  for (const ref of refs) {
    const hit = comps.filter((c) => c.candidate === ref || c.id === ref || c.id.startsWith(`${ref}/`));
    if (hit.length === 0) {
      problems.push(`combines names "${ref}", which is no earlier candidate or component (use a candidate id or a component ` +
        "id from the dossier's component ledger)");
      continue;
    }
    for (const c of hit) named.set(c.candidate, [...(named.get(c.candidate) ?? []).filter((o) => o.id !== c.id), c]);
  }
  const touched: string[] = [];
  const verified: string[] = [];
  for (const [cand, cs] of named) {
    const t = cs.filter((c) => changed.has(c.file));
    if (t.length === 0) {
      const fl = [...new Set(cs.map((c) => c.file))].join(", ");
      problems.push(`combines names ${cs[0].label} (${cand}), but this draft changes none of the files its named ` +
        `components changed (${fl}): carry its mechanism into one of them, or leave it out of combines`);
      continue;
    }
    verified.push(cand);
    touched.push(...t.map((c) => c.id));
  }
  if (problems.length === 0 && verified.length < 2)
    problems.push(`combines names ${verified.length} earlier candidate(s); a combination stacks components of at least two`);
  if (problems.length > 0) return { problems, candidates: verified };
  let coverage = 0;
  try {
    coverage = classify(files, champion, comps).coverage;
  } catch {
    coverage = 0;
  }
  return { cls: { kind: "combination", components: [...new Set(touched)], coverage, declared: refs }, problems: [], candidates: verified };
}

/** Promising components that are not in the champion already and touch a file this lineage's candidates may change. */
export function stackable(led: Ledger, champion: Files, allowed?: string[]): Component[] {
  const champ = entriesOf(champion);
  const inChamp = (sig: string) => {
    const i = sig.indexOf(":+");
    return champ.get(sig.slice(0, i))?.has(sig.slice(i + 2)) ?? false;
  };
  return led.components.filter((c) => c.promising && c.adds.length && (!allowed || allowed.includes(c.file)) &&
    c.adds.some((s) => !inChamp(s)));
}

/** The D62 requirement for this generation, or null: >= 2 stackable promising components from >= 2 candidates. */
export function combinationNeed(led: Ledger, champion: Files, allowed?: string[]): { message: string; components: Component[] } | null {
  const st = stackable(led, champion, allowed);
  if (new Set(st.map((c) => c.candidate)).size < 2) return null;
  const list = st.slice(0, 8).map((c) => `${c.id} (${c.promising})`).join("; ");
  return {
    components: st,
    message: `D62: this generation needs one combination candidate: ${st.length} promising components from ` +
      `${new Set(st.map((c) => c.candidate)).size} earlier candidates exist (${list}${st.length > 8 ? "; ..." : ""}). ` +
      "Stack two or more of them from different candidates in one candidate and DECLARE it: set the candidate's " +
      "`combines` field to the ids you stack (candidate ids or the component ids above), and for each one change at " +
      "least one of the files its components changed (rewording and merging their lines is fine). Cite each " +
      "component's measured deltas in the rationale",
  };
}

// ---------------------------------------------------------------- views

const sgn = (x: number, d = 3) => `${x >= 0 ? "+" : ""}${x.toFixed(d)}`;
const ci = (c?: [number, number]) => (c ? ` [${c[0].toFixed(3)}, ${c[1].toFixed(3)}]` : "");

export function effectCells(e: Effect): { k: string; f: string; cats: string; calls: string; nights: string; verdict: string } {
  const nights = e.nights?.length ? `${e.nights.filter(Boolean).length}/${e.nights.length}` : "-";
  if (e.status === "not-measured")
    return { k: "untested", f: "untested", cats: "-", calls: "-", nights, verdict: e.cause === "lane-starved nights"
      ? "not measured, lane-starved: untested (lane-starved nights), deserves a fair retry"
      : `not measured (${e.cause ?? "?"}): untested, not weak` +
        `${e.carried ? `; carried into ${e.carried}` : ""}${e.retry === false ? "; not a retry" : ""}` +
        `${e.recorded?.dO !== undefined ? `; the record's ΔO ${sgn(e.recorded.dO)} measured the reset, not the idea` : ""}` +
        `${e.note && e.recorded ? ` (${e.note})` : ""}` };
  if (e.status === "confounded")   // D120: the record's numbers stay visible as recorded, never as the idea's effect
    return { k: "not shown", f: "not shown", cats: "-", calls: "-", nights, verdict: `confounded (${e.cause ?? "?"}): ` +
      "like-for-like effect not shown, not counted as a win" +
      `${e.recorded?.dO !== undefined ? `; the record's ΔO ${sgn(e.recorded.dO)}${e.recorded.verdict ? ` (${e.recorded.verdict})` : ""} is not the idea's` : ""}` +
      `${e.note ? ` (${e.note})` : ""}` };
  if (e.status !== "measured") return { k: "-", f: "-", cats: "-", calls: "-", nights, verdict: `${e.status}${e.note ? `: ${e.note}` : ""}` };
  const cats = Object.entries(e.categories ?? {})
    .filter(([, v]) => Math.abs(v.d) >= 0.05)
    .sort((a, b) => b[1].d - a[1].d)
    .slice(0, 4)
    .map(([c, v]) => `${c} ${sgn(v.d, 2)} (${v.n})`)
    .join(", ");
  return {
    k: typeof e.dK === "number" ? `${sgn(e.dK)}${ci(e.ciK)}` : "-",
    f: typeof e.dF === "number" ? `${sgn(e.dF)}${ci(e.ciF)}` : "-",
    cats: cats || "none beyond ±0.05",
    calls: typeof e.dCalls === "number" ? sgn(e.dCalls, 2) : "-",
    nights,
    verdict: `${e.promoted ? "promoted" : (e.verdict ?? "measured")}${e.gates?.length ? `; failed: ${e.gates.join(", ")}` : ""}` +
      (e.startOffset ? `; ${e.startOffset}` : "") +
      (e.outOfTime?.some(Boolean) ? `; ${e.outOfTime.filter(Boolean).length} of ${e.outOfTime.length} nights ran out of time` +
        (e.laneStarved ? " (lane-starved: the night outcome says nothing about the idea; the dev delta vs the same-generation champion stands)" : "") : ""),
  };
}

/** Lines that never reach the drafter from an earlier candidate's text: a Veil word, a first-time task id, a sealed
 * token, a number in the reserved range. */
function safeLine(file: string, line: string): boolean {
  if (/\bT\d{3,4}\b|\bF[A-Za-z0-9]*-[0-9a-f]{8}\b|(?<![\w.])9\d{5}(?!\w)/.test(line)) return false;
  return veilHits(`jane/${file}`, line).length === 0;
}

function excerpt(c: Component, budget: number): { text: string; withheld: number } {
  let withheld = 0;
  const lines: string[] = [];
  for (const [mark, xs] of [["+", c.rawAdds], ["-", c.rawRemoves]] as const) {
    for (const x of xs) {
      if (!safeLine(c.file, x)) {
        withheld += 1;
        continue;
      }
      lines.push(`${mark} ${x}`);
    }
  }
  let text = "";
  let shown = 0;
  for (const l of lines) {
    if (text.length + l.length + 1 > budget) break;
    text += `${l}\n`;
    shown += 1;
  }
  if (shown < lines.length) text += `... (${lines.length - shown} more changed lines not shown)\n`;
  return { text, withheld };
}

// ---------------------------------------------------------------- the base to stack on (overseer, Nov 19)

/** The strongest partial win so far (overseer, Nov 19: "the combo's components and its shipped night are the strongest
 * partial win in the ledger; present it as the base to stack on"): among measured candidates of any kind (a combination
 * too) that were not promoted, failed no secondary gate (regression, guard, LLM calls, ...), shipped at least one night,
 * and moved the objective up without moving K or F down (point estimates: ΔO > 0, ΔK >= 0, ΔF >= 0 where measured), the
 * newest lineage's, then the highest ΔO lower bound, then the highest ΔO. null when none qualifies: no section, no lint
 * change. Within a lineage the numbers compare; across lineages the newest lineage's own candidates come first. */
/** Gates whose failure alone does not disqualify a significant win as the base (Nov 19, lineage 4 gen 1): the
 * first-time Jev-on gate is decided on 16 paired cells, where one cell (0.0625) exceeds its 0.05 tolerance. */
export const BASE_SOFT_GATES = ["first-time L2-on success"];

/** A candidate whose measured library is new without a shipped night: it carries a start library (D78). */
function carriesStartLibrary(led: Ledger, c: LedgerCandidate): boolean {
  return led.components.some((x) => x.candidate === c.id && x.file === "start-library.json");
}

/** D104: bases the lineage's current library already contains (pack.ts containedBases: a candidate whose only change is
 * a start library whose design the seed library descends from): `skip` are never the base; `notes` say why for each
 * one that would otherwise have been it. */
export interface ContainedBases { skip: ReadonlySet<string>; notes: string[];
  /** D104 addendum: candidates this generation's operator carries already (not offered again as untested retries) */
  carriedNow?: ReadonlySet<string> }
const NO_CONTAINED: ContainedBases = { skip: new Set(), notes: [] };

export function stackBase(led: Ledger, skip: ReadonlySet<string> = new Set()): LedgerCandidate | null {
  const ok = led.candidates.filter((c) => {
    if (skip.has(c.id)) return false;
    const e = c.effect;
    if (!(e.status === "measured" && !e.promoted && !e.regressionFailed && !e.guardFailed &&
      typeof e.dO === "number" && e.dO > 0 && (e.dK ?? 0) >= 0 && (e.dF ?? 0) >= 0)) return false;
    const gates = e.gates ?? [];
    // D75: a partial win (positive, gate-clean, a night shipped) that only the promotion bar stopped
    if (!gates.length && (e.nights ?? []).some(Boolean)) return true;
    // Nov 19: a SIGNIFICANT win (objective lower bound above 0) stopped only by a soft gate, whose library is new
    // through a shipped night or a start library (lineage 4 gen 1: the hybrid, ΔO +0.123, lower +0.112)
    return (e.lowerO ?? 0) > 0 && gates.every((g) => BASE_SOFT_GATES.includes(g)) &&
      ((e.nights ?? []).some(Boolean) || carriesStartLibrary(led, c));
  });
  ok.sort((a, b) => b.lineage - a.lineage || (b.effect.lowerO ?? -1) - (a.effect.lowerO ?? -1) ||
    (b.effect.dO ?? 0) - (a.effect.dO ?? 0) || b.gen - a.gen || a.id.localeCompare(b.id));
  return ok[0] ?? null;
}

/** The base's changed lines as change signatures (`file:+line` / `file:-line`, changeSet's form), for the D51 lint: two
 * candidates that both stack the base share those lines by design (pack.ts noveltyProblems compares what each adds on
 * top). Empty when there is no base or its files are not among the prior candidates. */
export function stackBaseLines(led: Ledger | undefined, prior: PriorCandidate[], champion: Files, skip: ReadonlySet<string> = new Set()): Set<string> {
  const b = led ? stackBase(led, skip) : null;
  const p = b ? prior.find((x) => x.id === b.id) : undefined;
  return p ? changeSet(p.files, p.base ?? champion) : new Set();
}

/** The dossier section for the base (overseer, Nov 19), or [] without one: what it is, its measured effect, how this
 * generation builds on it, and its changed lines. */
export function stackBaseDossier(led: Ledger, champion: Files, allowed?: string[], baseFiles?: Files,
  contained: ContainedBases = NO_CONTAINED): string[] {
  const b = stackBase(led, contained.skip);
  const was = contained.notes.length ? ["", "## Earlier bases this lineage already contains (D104)", "",
    ...contained.notes.map((n) => `- ${n}`)] : [];
  if (!b) return was;
  const e = b.effect;
  const comps = led.components.filter((c) => c.candidate === b.id && (!allowed || allowed.includes(c.file)));
  if (!comps.length) return [];
  const f3 = (x?: number) => (typeof x === "number" ? `${x >= 0 ? "+" : ""}${x.toFixed(3)}` : "-");
  const ci = (x?: [number, number]) => (x ? ` (CI90 ${f3(x[0])}, ${f3(x[1])})` : "");
  const what = b.kind === "combination" && b.includes?.length ? `a combination of ${b.includes.join(" + ")}` :
    b.kind === "ablation" ? "an ablation" : "a new mechanism";
  const unt = [...new Set(untested(led, champion, allowed, contained.carriedNow).map((c) => c.id.split("/").slice(0, 3).join("/")))];
  const lines = [
    ...was,
    "", "## The base to stack on: the strongest partial win so far (overseer, Nov 19)", "",
    `**${b.id} "${b.label}"** (lineage ${b.lineage}, gen ${b.gen}; ${what}). Its paired dev effect against the champion ` +
      `of its generation: ΔO ${f3(e.dO)}${ci(e.ciO)}, ΔK ${f3(e.dK)}${ci(e.ciK)}, ΔF ${f3(e.dF)}${ci(e.ciF)}; nights ` +
      `shipped ${(e.nights ?? []).filter(Boolean).length}/${(e.nights ?? []).length}; ` +
      ((e.gates ?? []).length
        ? `its objective gain is significant (lower bound ${f3(e.lowerO)}), and only the ${(e.gates ?? []).join(", ")} ` +
          "gate stopped it (Jev-on success on the paired first-time cells fell by at least one cell; that gate is decided " +
          "on few cells). It is the strongest measured win in the ledger. It is not in the champion. Keep its gain and " +
          "do not lose first-time cells with Jev on: a change on top should leave the escalation path (when and how Jane " +
          "asks for help) as the base has it unless it is the change itself."
        : "no gate failed. It is the strongest measured partial win in the ledger: it moved both scores up, and only the " +
          "promotion bar (a lower bound above 0) stopped it. It is not in the champion."),
    "",
    "**This generation builds on it.** Every candidate that is not an ablation starts from the base: copy all of its " +
      "changed lines below into the same files (glue may adapt them to the new change), then stack one more mechanism " +
      "on top, so a win accumulates instead of starting over. Spread the stacks:",
    "- one candidate stacks a generic, procedure-agnostic change aimed at the first-time score (the \"First-time score\" " +
      "section), where this lineage scores first-time tasks;",
    unt.length
      ? `- one candidate stacks the fair retry of the untested ${unt.join(", ")} (\"Untested components\" below), with a ` +
        "night plan that fits the cap;"
      : "- one candidate stacks another promising component from the ledger below;",
    "- the third stacks a further promising component, or both of the above together, or ablates one of the base's " +
      "components to measure what it is worth.",
    `Each rationale names the base (${b.id}) and says what it adds on top and why that should add rather than overlap; ` +
      "its MDE argument starts from the base's measured deltas. The base's own lines are shared by design: the " +
      "near-duplicate check compares what each candidate adds on top of them. A candidate that leaves the base out says " +
      "why (an ablation, or evidence that the base hurts what it changes).",
    "If this lineage's crystallizer skill is not the one the base was written for (a Rust library, D56), carry the " +
      "base's procedure (what the night measures, groups and tries) into this skill's own sections, not its text verbatim.",
    "",
  ];
  if (baseFiles) {
    // the base's changed files in full, so a candidate can start from them (a diff without context cannot be copied
    // back in place); a line an earlier candidate's text may not carry to the drafter is shown as withheld
    lines.push("Its changed files in full (start from these instead of the champion's):", "");
    for (const c of comps) {
      const text = baseFiles[c.file];
      if (typeof text !== "string") continue;
      let withheld = 0;
      const body = text.split("\n").map((l) => {
        if (safeLine(c.file, l)) return l;
        withheld += 1;
        return "[line withheld]";
      }).join("\n");
      lines.push(`#### ${c.file} (the base's)${withheld ? ` (${withheld} line(s) withheld)` : ""}`, "",
        "````", body.trimEnd(), "````", "");
    }
    return lines;
  }
  let total = 0;
  for (const c of comps) {
    const ex = excerpt(c, EXCERPT_TOTAL - total);
    total += ex.text.length;
    const sections = c.sections.filter((h) => safeLine(c.file, h)).slice(0, 6);
    lines.push(`#### ${c.id}`, "", `File \`${c.file}\`${sections.length ? `, sections: ${sections.join("; ")}` : ""}.` +
      `${ex.withheld ? ` (${ex.withheld} line(s) withheld: words or numbers that never reach Jane's files.)` : ""}`,
      "", "```diff", ex.text.trimEnd(), "```", "");
  }
  return lines;
}

/** Lab diagnoses (overseer, Nov 19): Hegemon's read of the logs behind a measured effect, written to
 * lineages/diagnosis.md on the live checkout and read at dossier time. Aggregate mechanisms only: a line that names a
 * task id, a held-out token or a seed, or carries a Veil word, is withheld. [] without the file. */
export function diagnosisDossier(text: string | null | undefined): string[] {
  const body = (text ?? "").replace(/^<!--[\s\S]*?-->\s*/, "").trim();
  if (!body) return [];
  let withheld = 0;
  const kept = body.split("\n").map((l) => {
    if (safeLine("skills/realtime/SKILL.md", l)) return l;
    withheld += 1;
    return "[line withheld]";
  });
  return ["", "## Lab diagnoses: what the logs behind the measured effects show (Hegemon, aggregate)", "",
    "Read from shift and episode logs after a verdict, never a score. Each names a mechanism and what a candidate " +
      "can change about it; a candidate that takes one up says so in its rationale.", "", ...kept,
    ...(withheld ? ["", `(${withheld} line(s) withheld: words or numbers that never reach the drafter.)`] : []), ""];
}

/** The dossier section (D62): the ledger, the rule, the requirement when it applies, and the promising components'
 * changed lines. Aggregates only. The base to stack on (overseer, Nov 19) leads it when there is one. */
export function componentsDossier(led: Ledger, champion: Files, allowed?: string[], baseFiles?: Files,
  contained: ContainedBases = NO_CONTAINED): string[] {
  const comps = led.components;
  if (!comps.length) return [];
  const base = stackBaseDossier(led, champion, allowed, baseFiles, contained);
  const promising = comps.filter((c) => c.promising);
  const need = combinationNeed(led, champion, allowed);
  const lines = [
    ...base,
    "", "## Component ledger: combine partial wins (D62, the operator, Nov 18)", "",
    "Every mechanism an earlier candidate introduced is a component, one per harness file it changed (realtime skill, " +
      "crystallizer skill, settings, recipe, hand-skill config). Each effect is that candidate's paired dev delta against " +
      "the champion of its own generation, inside its own lineage's exam: compare components of one lineage with each " +
      "other, never numbers across lineages. A candidate that changed several files has one measured effect for all of " +
      "its components together (its bundle); only an ablation separates them. A component whose nights never shipped " +
      "has an unmeasured library effect: its delta is the day side only.",
    "",
    `**Promising** (the rule): measured, no regression- or guard-gate failure, and a one-sided 90 % CI above 0 on ΔK, ΔF ` +
      `or the objective, or a point-positive ΔK or ΔF, or a condition category up by at least ${CATEGORY_MIN.toFixed(2)} ` +
      `on at least ${CATEGORY_CELLS} paired cells. ${comps.length} components from ${led.candidates.length} candidates; ` +
      `${promising.length} promising; ${comps.filter((c) => c.effect.status === "not-measured").length} untested ` +
      "(night cutoff: never measured, which is not a zero effect).",
    "",
    "- **A combination** stacks two or more earlier components from different candidates. Declare it in the " +
      "candidate's `combines` field (the component ids here, or their candidate ids); for each one, change at least one " +
      "of the files its components changed (their lines may be reworded and merged; copying them verbatim also works). " +
      "It is novel under D51 even though it shares lines with earlier candidates. Its rationale names each component (by its id here) " +
      "and cites its measured deltas; the D51 MDE argument for it is built from those deltas, and says why they should " +
      "add (different categories or layers) rather than overlap.",
    "- **An ablation** drops one component from a combination (from an earlier one, from one in this generation, or " +
      "from a promoted champion) to measure what it was worth. It is novel too; its rationale names the combination " +
      "and the component dropped.",
    "- A combination may span layers (a day component with a night one, or the hand skill's config with a night " +
      "component); it still counts once toward the per-generation hand-skill limit.",
  ];
  if (need) lines.push("", `**This generation needs at least one combination candidate:** ${need.components.length} promising ` +
    `components from ${new Set(need.components.map((c) => c.candidate)).size} candidates are not in the champion yet. ` +
    "The lint returns a generation without one for repair.");
  lines.push("", "| component | lineage, gen | layer | candidate verdict | ΔK (CI90) | ΔF (CI90) | categories Δ (cells) | Δ LLM calls/shift | nights shipped | promising |",
    "|---|---|---|---|---|---|---|---|---|---|");
  const byCand = new Map(led.candidates.map((c) => [c.id, c] as const));
  for (const c of comps) {
    const e = effectCells(c.effect);
    const lc = byCand.get(c.candidate);
    const kind = lc && lc.kind !== "new" ? ` (${lc.kind}${lc.includes?.length ? ` of ${lc.includes.join(" + ")}` : ""})` : "";
    const nightNote = c.layer === "night" && c.effect.nights?.length && !c.effect.nights.some(Boolean) ? "; night never shipped: library effect unmeasured" : "";
    lines.push(`| ${c.id}${c.tags.length ? ` [${c.tags.join(", ")}]` : ""}${kind} | ${c.lineage}, ${c.gen} | ${c.layer} | ` +
      `${(e.verdict + nightNote).replace(/\|/g, "/").slice(0, 160)} | ${e.k} | ${e.f} | ${e.cats} | ${e.calls} | ${e.nights} | ` +
      `${c.promising ? `yes: ${c.promising}` : "no"} |`);
  }
  const shown = (need?.components ?? stackable(led, champion, allowed));
  let total = 0;
  const render = (cs: Component[], measured: boolean) => {
    // newest lineage first: it was measured against the champion closest to this one
    const order = [...cs].sort((a, b) => b.lineage - a.lineage || b.gen - a.gen || a.id.localeCompare(b.id));
    for (const c of order) {
      const left = EXCERPT_TOTAL - total;
      if (left < 400) {
        lines.push(`- ${c.id}: not shown (the section's size limit); its candidate is ${c.candidate}.`);
        continue;
      }
      const ex = excerpt(c, Math.min(EXCERPT_PER, left));
      total += ex.text.length;
      const e = effectCells(c.effect);
      const sections = c.sections.filter((h) => safeLine(c.file, h)).slice(0, 4);
      lines.push(`#### ${c.id}`, "", `File \`${c.file}\`${sections.length ? `, sections: ${sections.join("; ")}` : ""}. ` +
        (measured ? `ΔK ${e.k}, ΔF ${e.f}, Δ LLM calls/shift ${e.calls}, nights shipped ${e.nights}` : `${e.verdict}, nights shipped ${e.nights}`) +
        `${c.bundle.length ? `; ${measured ? "measured" : "drafted"} as one bundle with ${c.bundle.join(", ")}` : ""}.` +
        `${ex.withheld ? ` (${ex.withheld} line(s) withheld: words or numbers that never reach Jane's files.)` : ""}`,
        "", "```diff", ex.text.trimEnd(), "```", "");
    }
  };
  if (shown.length) {
    lines.push("", "### Promising components: their changed lines (`+` added, `-` removed, against that lineage's seed harness)", "");
    render(shown, true);
  }
  const allUnt = untested(led, champion, allowed, contained.carriedNow);
  const reset = allUnt.filter((c) => /start-library reset/.test(c.effect.cause ?? ""));
  const unt = allUnt.filter((c) => !reset.includes(c));
  if (reset.length) {
    lines.push("", "### Untested components (measured on a reset start library, D104): untested, not weak", "",
      "These candidates started from a raw start library instead of the current library, so their score measured that " +
        "reset, not their idea (every candidate of that generation lost about the same). Their effect is unknown, not " +
        "zero. A later candidate may carry one on the current library, without start-library.json (a re-run of it is " +
        "not a near-duplicate).", "");
    render(reset, false);
  }
  if (unt.length) {
    lines.push("", "### Untested components (their nights ran out of time): untested, not weak", "",
      "These candidates' nights all hit the wall cap before any rehearsal finished, so nothing could ship and dev never " +
        "ran (D28). Their effect is unknown, not zero; where the nights were lane-starved (an apparatus incident: fewer " +
        "rehearsal lanes than planned), the mechanism deserves a fair retry. A later candidate or a combination may carry one (a re-run of it " +
        "is not a near-duplicate) with a night plan that fits the cap, per the dossier's \"Night time budget\": any " +
        "training done by about 20 min (a head-only fine-tune of the small checker in about 10 min, not the backbone), " +
        "one full-set rehearsal started by about 30 min and sized to the cap with the recipe's `ship.full_set_frac`, and " +
        "a `## Night time plan` in the crystallizer skill. Its rationale says what changed in the plan, cites the measured " +
        "night times, and says why it now fits.", "");
    render(unt, false);
  }
  return lines;
}

/** Components never measured because their nights were cut off (Effect status not-measured), not already in the
 * champion, in files this lineage's candidates may change. */
export function untested(led: Ledger, champion: Files, allowed?: string[], carriedNow: ReadonlySet<string> = new Set()): Component[] {
  const champ = entriesOf(champion);
  const inChamp = (sig: string) => {
    const i = sig.indexOf(":+");
    return champ.get(sig.slice(0, i))?.has(sig.slice(i + 2)) ?? false;
  };
  return led.components.filter((c) => c.effect.status === "not-measured" && c.effect.retry !== false && !carriedNow.has(c.candidate) &&
    !(c.file === "start-library.json" && /start-library reset/.test(c.effect.cause ?? "")) &&   // D104: the reset is no idea
    c.adds.length && (!allowed || allowed.includes(c.file)) && c.adds.some((x) => !inChamp(x)));
}

/** The ledger as JSON (lineages/components.json, <runDir>/components.json): no signatures, no raw lines. */
export function ledgerJson(led: Ledger, at = new Date().toISOString()): string {
  const strip = (c: Component) => ({
    id: c.id, candidate: c.candidate, label: c.label, lineage: c.lineage, gen: c.gen, area: c.area, file: c.file,
    layer: c.layer, sections: c.sections, tags: c.tags, bundle: c.bundle, promising: c.promising,
    changed: { added: c.rawAdds.length, removed: c.rawRemoves.length },
  });
  const promising = led.components.filter((c) => c.promising).length;
  return `${JSON.stringify({
    version: led.version, decision: "D62", built_at: at, rule: led.rule,
    totals: { candidates: led.candidates.length, components: led.components.length, promising,
      untested: led.components.filter((c) => c.effect.status === "not-measured").length },
    candidates: led.candidates, components: led.components.map(strip),
  }, null, 1)}\n`;
}

/** The human view (lineages/COMPONENTS.md). */
export function ledgerMarkdown(led: Ledger, at = new Date().toISOString()): string {
  const promising = led.components.filter((c) => c.promising);
  const out = [
    "# Component ledger (D62)", "",
    `Generated by \`node pack/components.ts\` from the lineage run dirs (${at}). Every mechanism a candidate introduced, ` +
      "one component per harness file it changed, with its candidate's paired dev effect against the champion of the " +
      "same generation (inside that lineage's exam; never compare across lineages). A candidate's components share one " +
      "measured effect (its bundle): only an ablation separates them. Aggregates only: no first-time task, guard or " +
      "held-out detail.", "",
    `Rule: promising = measured, no regression- or guard-gate failure, and a CI-positive or point-positive ΔK or ΔF ` +
      `(or a CI-positive objective), or a condition category up by >= ${CATEGORY_MIN} on >= ${CATEGORY_CELLS} paired cells.`, "",
    `**${led.components.length} components from ${led.candidates.length} candidates; ${promising.length} promising; ` +
      `${led.components.filter((c) => c.effect.status === "not-measured").length} untested (night cutoff` +
      `${led.components.some((c) => /start-library reset/.test(c.effect.cause ?? "")) ? " or start-library reset" : ""}).**`, "",
    "Status `not-measured (night cutoff)`: every night hit its wall cap before any rehearsal finished, so nothing could " +
      "ship and dev never ran (D28). Status `not-measured (start-library reset (D104))`: an operator annotation " +
      "(lineages/component-annotations.json): the candidate ran on a raw start library instead of its lineage's library, so " +
      "its delta measured the reset, not the idea. Untested, not weak: never read it as a zero effect. A row noting a shared " +
      "start-library offset (D104): every candidate of that generation started from a start library the champion's cells " +
      "did not run on; compare them with each other, not with the champion.", "",
    "| component | lineage, gen | layer | verdict | ΔK (CI90) | ΔF (CI90) | categories Δ (cells) | Δ LLM calls/shift | nights shipped | promising |",
    "|---|---|---|---|---|---|---|---|---|---|",
  ];
  for (const c of led.components) {
    const e = effectCells(c.effect);
    out.push(`| ${c.id}${c.tags.length ? ` [${c.tags.join(", ")}]` : ""} | ${c.lineage}, ${c.gen} | ${c.layer} | ${e.verdict.replace(/\|/g, "/").slice(0, 140)} | ` +
      `${e.k} | ${e.f} | ${e.cats} | ${e.calls} | ${e.nights} | ${c.promising ? `yes: ${c.promising}` : "no"} |`);
  }
  const combos = led.candidates.filter((c) => c.kind !== "new" || c.merges);
  out.push("", "## Combinations and ablations", "",
    ...(combos.length ? combos.map((c) => `- ${c.label} (lineage ${c.lineage} gen ${c.gen}, ${c.id}): ${c.kind}${c.of ? ` of ${c.of}` : ""}` +
      `${c.includes?.length ? `; includes ${c.includes.join(" + ")}` : ""}` +
      `${c.merges ? `; merges ${c.merges} onto its champion (D92: a new measurement of that mechanism)` : ""}; ` +
      `${effectCells(c.effect).verdict}`) : ["None yet."]), "");
  return out.join("\n");
}

// ---------------------------------------------------------------- CLI

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const arg = (name: string) => {
    const i = process.argv.indexOf(name);
    return i > 0 ? process.argv[i + 1] : undefined;
  };
  const root = arg("--runs") ?? process.env.JH_RUNS ?? "/data/jane-hegemon/runs";
  const led = buildLedger(priorCandidates(root), root);
  const at = arg("--at") ?? new Date().toISOString();
  const json = arg("--json"), md = arg("--md");
  if (json) writeFileSync(json, ledgerJson(led, at));
  if (md) writeFileSync(md, ledgerMarkdown(led, at));
  if (!json && !md) process.stdout.write(ledgerMarkdown(led, at));
  else process.stdout.write(`${basename(root)}: ${led.components.length} components, ${led.candidates.length} candidates, ` +
    `${led.components.filter((c) => c.promising).length} promising\n`);
}
