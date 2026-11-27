// D105 items 1, 3, 4 (overseer, Hegemon, Nov 24): reporting only. Per generation: each candidate's score per night with
// the library that night ran on (a night that kept its input library measures that library, not the candidate's
// learning), the champion's repeat noise (its two nights when they ran the same library), each candidate's paired
// difference from a base-only candidate of the same generation (a shared start library or carried component), and,
// with the operator's switch, the champion scored again in the same generation (drift against its stored cells, each
// candidate against it beside the official delta, "unsafe: rig drift"). Nothing here is read by the core's compare, a
// gate or promotion: the gate keeps the cells the registered rule names (state.championRuns).
import { existsSync, readdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { basename, join, resolve } from "node:path";
import type { PromotionRule, RunScore } from "../../hegemon/core/pack.ts";
import { compare, ruleObjective } from "../../hegemon/core/stats.ts";

/** The champion repeat's tag in generation `gen` (evals/<tag>.json, rounds/<champion>/arms/<tag>-off[-nK].json). */
export const repeatTag = (gen: number): string => `g${gen}-champ-repeat`;

export interface Delta { cand: number; champ: number; delta: number; ci90: [number, number]; lower: number;
  parts?: Record<string, { delta: number; lower: number }> }

const r4 = (x: number) => Math.round(x * 10000) / 10000;
const readJ = <T>(p: string): T | undefined => {
  try {
    return JSON.parse(readFileSync(p, "utf8")) as T;
  } catch {
    return undefined;
  }
};

/** Resamples of the report's own comparisons (per night, base, repeat): fewer than the gate's 4000, so the report
 * never holds the generation up (a lineage's pack process computes it between two dev arms). The official delta is
 * the record's, or compare() with the gate's rule exactly. */
export const REPORT_RESAMPLES = 1000;

/** compare() (paired, scenario-stratified bootstrap) with the rule, or null when the arms share no scenario.
 * `full`: the gate's own resamples (the official delta); else at most REPORT_RESAMPLES. */
export function pairDelta(a: RunScore[], b: RunScore[], rule: PromotionRule, full = false): Delta | null {
  try {
    const c = compare(a, b, full ? rule : { ...rule, resamples: Math.min(rule.resamples ?? REPORT_RESAMPLES, REPORT_RESAMPLES) });
    return { cand: c.objective.cand, champ: c.objective.champ, delta: c.objective.delta, ci90: c.objective.ci90, lower: c.objective.lower,
      ...(c.parts ? { parts: Object.fromEntries(Object.entries(c.parts).map(([k, v]) => [k, { delta: v.delta, lower: v.lower }])) } : {}) };
  } catch {
    return null;
  }
}

/** Night k of an arm (D27: a cell's score is the mean over the nights; `metrics.night_scores` keeps each night's). */
export function nightView(runs: RunScore[], k: number): RunScore[] {
  return runs.map((r) => {
    const ns = r.metrics?.night_scores as (number | null)[] | undefined;
    const s = Array.isArray(ns) ? ns[k] : (k === 0 ? r.score : null);
    return { ...r, score: typeof s === "number" ? s : 0, valid: Boolean(r.valid) && typeof s === "number" };
  });
}

export function nightCount(runs: RunScore[]): number {
  let n = 1;
  for (const r of runs) {
    const ns = r.metrics?.night_scores;
    if (Array.isArray(ns)) n = Math.max(n, ns.length);
  }
  return n;
}

export interface NightLibrary { night: number; library: string | null; shipped: boolean | null; voided?: boolean }

/** A library dir's sha: its manifest's (`<dir>.json` library_sha: a seed library, a jl-seed / jl-touch package), else
 * null. */
function manifestSha(dir: string | undefined): string | null {
  if (!dir) return null;
  const m = readJ<{ library_sha?: unknown }>(`${dir.replace(/\/+$/, "")}.json`);
  return typeof m?.library_sha === "string" ? m.library_sha.slice(0, 8) : null;
}

/** Per night of a round: the library its dev arms ran on. A shipped night: the library it shipped (its rehearsal's
 * sha); a night that kept its input: library_in (the seed library or the chosen start library). */
export function nightLibraries(runDir: string, id: string): NightLibrary[] {
  const rj = readJ<{ library_in?: string; start_library?: { library_sha?: string }; nights?: { shipped?: boolean; rehearsal?: { sha?: string | null } }[] }>(
    join(runDir, "rounds", id, "round.json"));
  if (!rj?.nights?.length) return [];
  const voided = new Set(Object.keys(readJ<{ nights?: Record<string, unknown> }>(join(runDir, "rounds", id, "night-void.json"))?.nights ?? {}).map(Number));
  const input = rj.start_library?.library_sha?.slice(0, 8) ?? manifestSha(rj.library_in) ?? (rj.library_in ? basename(rj.library_in) : null);
  return rj.nights.map((n, k) => ({ night: k, shipped: typeof n.shipped === "boolean" ? n.shipped : null,
    library: n.shipped ? (n.rehearsal?.sha ? String(n.rehearsal.sha).slice(0, 8) : null) : input, ...(voided.has(k) ? { voided: true } : {}) }));
}

export interface CandidatePairing {
  id: string; label: string;
  /** the gate's comparison (against the champion's stored cells, both nights' mean), recomputed exactly */
  official: Delta | null;
  nights: (NightLibrary & { O: number | null; vsChampion: Delta | null })[];
  /** a base-only candidate of this generation whose every change this one carries too (a shared start library or
   * carried component): this candidate's paired difference from it */
  base?: { id: string; label: string; shared: string[]; d: Delta | null };
  /** the champion scored in the same generation (D105 item 1, switch on): this candidate against it */
  vsRepeat?: Delta | null;
  passed?: boolean; promoted?: boolean;
  /** R2 (D133): its round was voided (rounds/<id>/instrument-void.json) or its generation is void (record.json `void`,
   * gens/gen-K/void.json): no numbers at all, "void (apparatus): not measured" (a void result is never evidence) */
  void?: true;
}

export interface PairingReport {
  decision: "D105"; gen: number; at: string; complete: boolean;
  champion: { id: string; stored: string; nights: (NightLibrary & { O: number | null })[];
    /** its two nights when they ran the same library: night 1 against night 0 (the repeat noise of one config) */
    noise: Delta | null };
  candidates: CandidatePairing[];
  repeat?: { tag: string; status: "pending" | "done"; n?: number; drift?: Delta | null; noise?: number | null; unsafe?: boolean };
  unsafe?: "rig drift";
  /** the core's verdict (record.json), once written */
  verdict?: { at: string; winner: string | null };
}

/** The champion's stored dev cells generation `gen` was compared with (the core's state.championRuns): the seed's
 * g0-dev, else the latest g<K>-champ (K <= gen); and their tag. */
export function storedChampion(runDir: string, gen: number, champId: string): { tag: string; runs: RunScore[] } | null {
  const read = (t: string) => readJ<RunScore[]>(join(runDir, "evals", `${t}.json`));
  if (champId.startsWith("g0-")) {
    const r = read("g0-dev");
    return r ? { tag: "g0-dev", runs: r } : null;
  }
  for (let k = gen; k >= 1; k -= 1) {
    const r = read(`g${k}-champ`);
    if (r) return { tag: `g${k}-champ`, runs: r };
  }
  return null;
}

/** The champion generation `gen` faced: record.json championBefore, else the dossier heading, else state.json. */
export function championOf(runDir: string, gen: number): string | null {
  const rec = readJ<{ championBefore?: string }>(join(runDir, "gens", `gen-${gen}`, "record.json"));
  if (rec?.championBefore) return rec.championBefore;
  try {
    const m = /^## Champion (\S+) /m.exec(readFileSync(join(runDir, "gens", `gen-${gen}`, "dossier.md"), "utf8"));
    if (m) return m[1];
  } catch {
    // no dossier
  }
  return readJ<{ champion?: { id?: string } }>(join(runDir, "state.json"))?.champion?.id ?? null;
}

/** Same content: JSON by value (key order and whitespace aside), other text up to trailing whitespace. */
function sameText(a: string, b: string): boolean {
  if (a === b) return true;
  try {
    const canon = (v: unknown): unknown => (Array.isArray(v) ? v.map(canon) : v && typeof v === "object"
      ? Object.fromEntries(Object.keys(v as object).sort().map((k) => [k, canon((v as Record<string, unknown>)[k])])) : v);
    return JSON.stringify(canon(JSON.parse(a))) === JSON.stringify(canon(JSON.parse(b)));
  } catch {
    return a.trimEnd() === b.trimEnd();
  }
}

function candFiles(dir: string, root = dir): Record<string, string> {
  const out: Record<string, string> = {};
  if (!existsSync(dir)) return out;
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name);
    if (e.isDirectory()) Object.assign(out, candFiles(p, root));
    else if (e.name !== "candidate.json") out[p.slice(root.length + 1)] = readFileSync(p, "utf8");
  }
  return out;
}

/** The generation's candidates: drafted.json's ids (else the cands dir), with label and changed files. */
function generationCandidates(runDir: string, gen: number): { id: string; label: string; changed: Record<string, string> }[] {
  const g = join(runDir, "gens", `gen-${gen}`);
  const ids = readJ<{ ids?: string[] }>(join(g, "drafted.json"))?.ids ??
    (existsSync(join(g, "cands")) ? readdirSync(join(g, "cands")).sort() : []);
  return ids.map((id) => {
    const meta = readJ<{ label?: string; changed?: string[] }>(join(g, "cands", id, "candidate.json")) ?? {};
    const files = candFiles(join(g, "cands", id));
    const changed = Object.fromEntries((meta.changed ?? []).filter((p) => p in files).map((p) => [p, files[p]]));
    return { id, label: meta.label ?? id, changed };
  });
}

/** The generation's pairing report from what is on disk (fail-open: what is missing is left out). */
export function pairingReport(runDir: string, gen: number, rule: PromotionRule,
  opts: { champion?: string; repeatOn?: boolean; dev?: Record<string, RunScore[]> } = {}): PairingReport | null {
  const champId = opts.champion ?? championOf(runDir, gen);
  if (!champId) return null;
  const stored = storedChampion(runDir, gen, champId);
  if (!stored) return null;
  const champ = stored.runs;
  const nn = nightCount(champ);
  const champLibs = nightLibraries(runDir, champId);
  const objective = (runs: RunScore[]): number | null => {
    try {
      const v = ruleObjective(runs.filter((x) => x.valid), rule);
      return Number.isFinite(v) ? r4(v) : null;
    } catch {
      return null;
    }
  };
  const champNights = Array.from({ length: nn }, (_, k) => ({ ...(champLibs[k] ?? { night: k, library: null, shipped: null }),
    O: objective(nightView(champ, k)) }));
  // the repeat noise: night 1 against night 0, when both ran the same library (one config measured twice)
  const sameLib = nn >= 2 && champLibs.length >= 2 && champLibs[0].library !== null && champLibs[0].library === champLibs[1].library;
  const noise = sameLib ? pairDelta(nightView(champ, 1), nightView(champ, 0), rule) : null;
  const rec = readJ<{ candidates?: { id: string; passed?: boolean; screenedOut?: boolean; compare?: { objective?: Delta; parts?: Record<string, { delta: number; lower: number }> } }[];
    winner?: string | null; at?: string; void?: unknown }>(join(runDir, "gens", `gen-${gen}`, "record.json"));
  // R2 (D133): a void generation (the core's record.json `void`, the pack's gens/gen-K/void.json) gives no candidate numbers
  const genVoid = Boolean(rec?.void) || readJ<{ void?: unknown }>(join(runDir, "gens", `gen-${gen}`, "void.json"))?.void === true;
  const cands = generationCandidates(runDir, gen);
  const repeatRuns = readJ<RunScore[]>(join(runDir, "evals", `${repeatTag(gen)}.json`));
  const out: CandidatePairing[] = [];
  const dev = new Map<string, RunScore[]>();
  for (const c of cands) {
    const runs = opts.dev?.[c.id] ?? readJ<RunScore[]>(join(runDir, "evals", `g${gen}-${c.id}-dev.json`));
    if (!runs) continue;
    if (genVoid || existsSync(join(runDir, "rounds", c.id, "instrument-void.json"))) {
      out.push({ id: c.id, label: c.label, official: null, nights: [], void: true });
      continue;
    }
    dev.set(c.id, runs);
    const libs = nightLibraries(runDir, c.id);
    const n = nightCount(runs);
    const rc = rec?.candidates?.find((x) => x.id === c.id);
    const ro = rc?.compare?.objective;   // the gate's own numbers when the verdict is written
    const official: Delta | null = ro && typeof ro.delta === "number" ? { cand: ro.cand, champ: ro.champ, delta: ro.delta, ci90: ro.ci90, lower: ro.lower,
      ...(rc?.compare?.parts ? { parts: Object.fromEntries(Object.entries(rc.compare.parts).map(([k, v]) => [k, { delta: v.delta, lower: v.lower }])) } : {}) }
      : pairDelta(runs, champ, rule, true);
    out.push({
      id: c.id, label: c.label, official,
      nights: Array.from({ length: n }, (_, k) => {
        const d = pairDelta(nightView(runs, k), champ, rule);
        return { ...(libs[k] ?? { night: k, library: null, shipped: null }), O: d ? r4(d.cand) : null, vsChampion: d };
      }),
      ...(repeatRuns ? { vsRepeat: pairDelta(runs, repeatRuns, rule) } : {}),
      ...(rc ? { passed: Boolean(rc.passed) } : {}), ...(rec?.at ? { promoted: rec.winner === c.id } : {}),
    });
  }
  // a base-only candidate: B's changes are all in C, byte for byte, and C changes more (lineage 8 gen 1: the start
  // library alone, and two candidates that carried it plus their own change)
  for (const c of out) {
    if (c.void) continue;
    const cc = cands.find((x) => x.id === c.id)?.changed ?? {};
    const bases = cands.filter((b) => b.id !== c.id && dev.has(b.id) && Object.keys(b.changed).length > 0 &&
      Object.keys(b.changed).length < Object.keys(cc).length && Object.entries(b.changed).every(([p, t]) => p in cc && sameText(cc[p], t)));
    bases.sort((a, b) => Object.keys(b.changed).length - Object.keys(a.changed).length);
    const b = bases[0];
    if (b) c.base = { id: b.id, label: b.label, shared: Object.keys(b.changed).sort(), d: pairDelta(dev.get(c.id) ?? [], dev.get(b.id) ?? [], rule) };
  }
  const report: PairingReport = {
    decision: "D105", gen, at: new Date().toISOString(), complete: false,
    champion: { id: champId, stored: stored.tag, nights: champNights, noise },
    candidates: out,
  };
  if (repeatRuns || opts.repeatOn) {
    const drift = repeatRuns ? pairDelta(repeatRuns, champ, rule) : null;
    const nz = noise ? Math.abs(noise.delta) : null;
    const unsafe = drift ? drift.ci90[0] > (nz ?? 0) || drift.ci90[1] < -(nz ?? 0) : undefined;
    report.repeat = { tag: repeatTag(gen), status: repeatRuns ? "done" : "pending", ...(repeatRuns ? { n: repeatRuns.length, drift, noise: nz } : {}),
      ...(unsafe !== undefined ? { unsafe } : {}) };
    if (unsafe) report.unsafe = "rig drift";
  }
  // complete: the core's verdict is written (the official numbers are its own) and the repeat, when it is on, is in
  report.complete = Boolean(rec?.at) && (!report.repeat || report.repeat.status === "done");
  if (rec?.at) report.verdict = { at: rec.at, winner: rec.winner ?? null };
  return report;
}

export const VOID_TXT = "void (apparatus): not measured";
const sg = (x: number | undefined | null, d = 3) => (typeof x === "number" ? `${x >= 0 ? "+" : ""}${x.toFixed(d)}` : "-");
const dTxt = (d: Delta | null | undefined) => (d ? `ΔO ${sg(d.delta)} [${sg(d.ci90[0])}, ${sg(d.ci90[1])}]` : "ΔO -");
const nightTxt = (n: NightLibrary & { O: number | null }) =>
  `night ${n.night} ${n.library ?? "?"} ${n.shipped === null ? "" : n.shipped ? "shipped" : "kept its input"}${n.voided ? " (voided)" : ""} O ${n.O === null ? "-" : n.O.toFixed(3)}`;

/** The report as lineage.log lines (one header, one per candidate). */
export function pairingLines(r: PairingReport): string[] {
  const head = `gen ${r.gen} pairing (D105, reporting only; the gate is unchanged): champion ${r.champion.id} on ${r.champion.stored}: ` +
    `${r.champion.nights.map(nightTxt).join(" | ")}; repeat noise ${r.champion.noise ? `(night 1 - night 0, same library) ${dTxt(r.champion.noise)}` : "not measured (its nights ran different libraries)"}` +
    (r.repeat ? `; same-generation champion ${r.repeat.status === "done" ? `${r.repeat.tag} (${r.repeat.n} cells): drift ${dTxt(r.repeat.drift)}` +
      `${r.repeat.unsafe ? "; unsafe: rig drift" : ""}` : `${r.repeat.tag} pending`}` : "");
  return [head, ...r.candidates.map((c) => c.void ? `gen ${r.gen} pairing ${c.id} "${c.label}": ${VOID_TXT}` :
    `gen ${r.gen} pairing ${c.id} "${c.label}": ${dTxt(c.official)} (mean of nights, the gate's) = ` +
    c.nights.map((n) => `${nightTxt(n)} ${dTxt(n.vsChampion)}`).join(" | ") +
    (c.base ? `; vs base-only ${c.base.id} (shares ${c.base.shared.join(", ")}): ${dTxt(c.base.d)}` : "") +
    (c.vsRepeat !== undefined ? `; vs the same-generation champion: ${dTxt(c.vsRepeat)}` : "") +
    (r.unsafe ? "; unsafe: rig drift" : ""))];
}

/** The next generation's dossier section (aggregates only; words the Veil keeps out are not used). */
export function pairingDossier(r: PairingReport | null): string[] {
  if (!r || !r.candidates.length) return [];
  const lines = ["", `## The last generation per night (D105: reporting; the selection rule is unchanged)`, "",
    "A candidate's score is the mean of its nights. A night that kept its input library measured that library, not " +
      "the candidate's learning; a night that shipped measured what the candidate learned. Read each night beside the mean.",
    "",
    `The champion: ${r.champion.nights.map(nightTxt).join("; ")}. ` +
      (r.champion.noise ? `Its two nights ran the same library: their difference, ${dTxt(r.champion.noise)}, is the noise of measuring one configuration twice.` :
        "Its nights ran different libraries, so no repeat noise is measured from them.") +
      (r.repeat?.status === "done" ? ` Measured again in the same generation: ${dTxt(r.repeat.drift)} against its stored cells` +
        `${r.repeat.unsafe ? " (beyond the repeat noise: the measuring rig drifted; Hegemon reviews before anything is adopted on it)" : ""}.` : ""),
    "",
    "| candidate | ΔO, mean of nights (the rule's) | per night: library, outcome, ΔO | vs a base-only candidate | vs the champion measured in the same generation |",
    "|---|---|---|---|---|"];
  for (const c of r.candidates) {
    if (c.void) {
      lines.push(`| ${c.label} (${c.id}) | ${VOID_TXT} | - | - | - |`);
      continue;
    }
    lines.push(`| ${c.label} (${c.id}) | ${dTxt(c.official)} | ${c.nights.map((n) => `${n.night}: ${n.library ?? "?"} ${n.shipped ? "shipped" : "kept"} ${dTxt(n.vsChampion)}`).join("; ")} | ` +
      `${c.base ? `${c.base.id}: ${dTxt(c.base.d)}` : "-"} | ${c.vsRepeat !== undefined ? dTxt(c.vsRepeat) : "-"} |`);
  }
  return lines;
}

/** Write gens/gen-K/pairing.json (atomic). */
export function writePairing(runDir: string, r: PairingReport): void {
  const p = join(runDir, "gens", `gen-${r.gen}`, "pairing.json");
  if (!existsSync(join(runDir, "gens", `gen-${r.gen}`))) return;
  const tmp = `${p}.tmp-${process.pid}`;
  writeFileSync(tmp, `${JSON.stringify(r, null, 1)}\n`);
  renameSync(tmp, p);
}

/** The operator's switch: driver/champion-repeat-lineage-<n>.json {from_gen, why} (outside the digest; JH_DRIVER_DIR,
 * else /data/jane-hegemon/driver), read at every generation's start. null: off. */
export function championRepeatSwitch(runDir: string, env: NodeJS.ProcessEnv = process.env): { fromGen: number; why: string; path: string } | null {
  // scripts/rehearse.py (OUT/run, JH_REHEARSE_OUT): the lineage it rehearses (JH_REHEARSE_LINEAGE)
  const n = /lineage-(\d+)$/.exec(resolve(runDir || "."))?.[1]
    ?? (env.JH_REHEARSE_OUT && /^\d+$/.test(env.JH_REHEARSE_LINEAGE ?? "") ? env.JH_REHEARSE_LINEAGE : undefined);
  if (!n) return null;
  const path = join(env.JH_DRIVER_DIR ?? "/data/jane-hegemon/driver", `champion-repeat-lineage-${n}.json`);
  const v = readJ<{ from_gen?: unknown; why?: unknown }>(path);
  if (!v || !Number.isInteger(v.from_gen) || (v.from_gen as number) < 1) return null;
  return { fromGen: v.from_gen as number, why: typeof v.why === "string" ? v.why : "", path };
}

/** Has any of these candidates' rounds started a dev arm (rounds/<id>/shifts/dev-off or dev-off-nK, not the
 * speculative spec-dev-*), or has every round ended (round.json done, a failure or no-change marker)? */
export function devStarted(runDir: string, ids: string[]): boolean {
  let ended = 0;
  for (const id of ids) {
    const rd = join(runDir, "rounds", id);
    const sh = join(rd, "shifts");
    if (existsSync(sh) && readdirSync(sh).some((d) => /^dev-off(-n\d+)?$/.test(d))) return true;
    if (readJ<{ done?: boolean }>(join(rd, "round.json"))?.done || existsSync(join(rd, "start-library-error.json"))) ended += 1;
  }
  return ids.length > 0 && ended === ids.length;
}
