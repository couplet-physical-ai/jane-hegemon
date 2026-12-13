/**
 * The night time budget (overseer, Nov 18; D62 note): measured night phase times of this lineage against the night's
 * wall cap, for the drafter's dossier, and the lint that every night-layer candidate states a time plan Jane follows.
 *
 * Source: rounds/<id>/night/night.json and rounds/<id>.n<k>/night/night.json (the night driver's own record: `events`
 * with `t` = seconds since the night started, `rehearsals`, `wall_s`, `shipped`, `ship_reason`), plus round.json's
 * generation. Train-side facts only (nights rehearse on the day's train orders); no dev, guard or held-out detail.
 * Voided nights (`_void-*` dirs) are apparatus failures and are skipped.
 */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

export interface NightTimes {
  round: string;          // the round dir name (candidate id, ".n1" = its second night)
  gen: number | null;
  capS: number | null;
  wallS: number | null;
  firstRehearsalS: number | null;   // night start -> first rehearsal started (mining, coding, training)
  fullFirstPassS: number[];         // a full-set rehearsal's first pass (start -> repeats or finish)
  fullRepeatsS: number[];           // its re-runs (repeats start -> finish)
  fullCut: { done: number; orders: number }[];   // full-set rehearsals cut at the cap
  shipped: boolean | null;
  shipReason: string;
}

type Ev = { t?: number; what?: string; id?: string; orders?: number; cells_done?: number; wall_s?: number };

function jload(p: string): Record<string, unknown> | null {
  try {
    return JSON.parse(readFileSync(p, "utf8")) as Record<string, unknown>;
  } catch {
    return null;
  }
}

/** Every recorded night of a lineage run dir, oldest first. */
export function nightTimes(runDir: string): NightTimes[] {
  const rounds = join(runDir, "rounds");
  if (!existsSync(rounds)) return [];
  const out: NightTimes[] = [];
  for (const name of readdirSync(rounds).sort()) {
    const nj = jload(join(rounds, name, "night", "night.json"));
    if (!nj) continue;
    const base = name.replace(/\.n\d+$/, "");
    const rj = jload(join(rounds, base, "round.json")) ?? {};
    const genRaw = (rj.generation ?? rj.gen) as number | undefined;
    const gen = typeof genRaw === "number" ? genRaw : /^g(\d+)-/.exec(base) ? Number(/^g(\d+)-/.exec(base)![1]) : null;
    const evs = (Array.isArray(nj.events) ? nj.events : []) as Ev[];
    const full = Math.max(0, ...evs.filter((e) => e.what === "rehearsal-started").map((e) => e.orders ?? 0));
    const started = new Map<string, number>();
    const repeats = new Map<string, number>();
    const t: NightTimes = {
      round: name, gen, capS: typeof (nj.hard_cap as Record<string, unknown>)?.cap_s === "number"
        ? (nj.hard_cap as Record<string, number>).cap_s : null,
      wallS: typeof nj.wall_s === "number" ? nj.wall_s : null, firstRehearsalS: null, fullFirstPassS: [],
      fullRepeatsS: [], fullCut: [], shipped: typeof nj.shipped === "boolean" ? nj.shipped : null,
      shipReason: String(nj.ship_reason ?? ""),
    };
    for (const e of evs) {
      if (typeof e.t !== "number" || !e.id) continue;
      if (e.what === "rehearsal-started") {
        if (t.firstRehearsalS === null) t.firstRehearsalS = e.t;
        if ((e.orders ?? 0) >= full && full > 0) started.set(e.id, e.t);
      } else if (e.what === "rehearsal-repeats-started" && started.has(e.id)) {
        t.fullFirstPassS.push(e.t - started.get(e.id)!);
        repeats.set(e.id, e.t);
      } else if (e.what === "rehearsal-finished" && started.has(e.id)) {
        if (repeats.has(e.id)) t.fullRepeatsS.push(e.t - repeats.get(e.id)!);
        else t.fullFirstPassS.push(e.t - started.get(e.id)!);
      } else if (e.what === "rehearsal-cutoff" && started.has(e.id) && !repeats.has(e.id)) {
        t.fullCut.push({ done: e.cells_done ?? 0, orders: e.orders ?? full });
      }
    }
    out.push(t);
  }
  return out;
}

const med = (xs: number[]): number | null => {
  if (!xs.length) return null;
  const v = [...xs].sort((a, b) => a - b);
  return v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2;
};
const mins = (s: number | null): string => (s === null ? "-" : `${Math.round(s / 60)}`);
const range = (xs: number[]): string => {
  if (!xs.length) return "-";
  const lo = Math.round(Math.min(...xs) / 60), hi = Math.round(Math.max(...xs) / 60);
  return lo === hi ? `${lo}` : `${lo}-${hi}`;
};

/** The dossier section; [] when the lineage has no recorded night yet. `lookRefreshMin` (D67, exam
 * night.vlm_refresh.max_min): the look model's refresh is a phase a plan may budget. */
export function timeBudgetDossier(runDir: string, capMin = 120, lookRefreshMin?: number): string[] {
  const nights = nightTimes(runDir);
  if (!nights.length) return [];
  const gens = [...new Set(nights.map((n) => n.gen))].sort((a, b) => (a ?? -1) - (b ?? -1));
  const lines = ["", `## Night time budget (measured in this lineage; the night's hard cap is ${capMin} min)`, ""];
  for (const g of gens) {
    const ns = nights.filter((n) => n.gen === g);
    const shipped = ns.filter((n) => n.shipped).length;
    const first = ns.map((n) => n.firstRehearsalS).filter((x): x is number => x !== null);
    const fp = ns.flatMap((n) => n.fullFirstPassS);
    const rep = ns.flatMap((n) => n.fullRepeatsS);
    const cut = ns.flatMap((n) => n.fullCut);
    const capped = ns.filter((n) => /no completed rehearsal|covered/.test(n.shipReason)).length;
    lines.push(`- Gen ${g ?? "?"}: ${ns.length} night(s) sharing the rehearsal lanes; first rehearsal started at ` +
      `${range(first)} min (mining, coding, any training); a full-set rehearsal's first pass took ${range(fp)} min ` +
      `(median ${mins(med(fp))}), its re-runs ${range(rep)} min; ${cut.length} full-set rehearsal(s) were cut at the cap ` +
      (cut.length ? `(${cut.map((c) => `${c.done}/${c.orders}`).join(", ")} orders done)` : "") +
      `; ${shipped} of ${ns.length} night(s) shipped` + (capped ? `, ${capped} ran out of time before a qualifying rehearsal` : "") + ".");
  }
  lines.push("", "**Every night-layer candidate must show its plan fits the cap.** Rehearsal pace depends on how many nights " +
    "share the lanes (all of a generation's nights run at once), so plan against the slowest measured pace, not the " +
    "fastest. A plan that fits: mining and coding, and any model training, done by about 20 min (a head-only fine-tune of " +
    "the small checker in about 10 min, not the backbone); one full-set rehearsal started by about 30 min; its re-runs; " +
    "a revision only if time is left. The recipe's `ship.full_set_frac` (0.25-1.0) lets a night ship on a smaller last " +
    "rehearsal and `max_cells` caps it; the ship rule (wins - losses with re-runs) applies to whatever was rehearsed. " +
    "State the plan in the crystallizer skill Jane follows, under a heading `## Night time plan` (minutes per phase, " +
    "the rehearsal size and when it starts), and cite the numbers above in the rationale.");
  if (lookRefreshMin) {
    lines.push("", `A look-model refresh (D67: \`refresh-look\`, a VLM candidate with \`night.on\` in vlm/config.json) ` +
      `takes at most ${lookRefreshMin} min of training plus about 10 min of set-up and checks on the GPU machine, while ` +
      "Jane goes on mining and coding. A plan that uses it starts it in the first 10 min, in the background, so the " +
      "full-set rehearsal (started by about 30 min) already runs with the refreshed model; the plan names it with its " +
      "minutes.");
  }
  const notes = join(runDir, "dossier-notes", "time-budget.md");   // operator facts about the apparatus (e.g. lane count)
  if (existsSync(notes)) lines.push("", readFileSync(notes, "utf8").trim());
  return lines;
}

/** D67: does this vlm/config.json turn the look model's night refresh on (`night.on`)? */
export function lookRefreshOn(text: string | undefined): boolean {
  if (!text) return false;
  try {
    const o = JSON.parse(text) as { night?: { on?: unknown } };
    return o?.night?.on === true;
  } catch {
    return false;
  }
}

/** Lint (lineage 3+ with novelty): a candidate that changes the night layer states the time plan Jane follows. D67: so
 * does one whose vlm/config.json newly turns the look model's night refresh on, and that plan budgets the refresh. */
export function timePlanProblems(candidate: Files, champion: Files | undefined, nightFiles: readonly string[]): string[] {
  if (!champion) return [];
  const changed = nightFiles.some((f) => f in candidate && candidate[f] !== champion[f]);
  const look = lookRefreshOn(candidate["vlm/config.json"] ?? champion["vlm/config.json"]);
  const lookChanged = look && "vlm/config.json" in candidate && candidate["vlm/config.json"] !== champion["vlm/config.json"];
  if (!changed && !lookChanged) return [];
  const skill = candidate["skills/crystallizer/SKILL.md"] ?? champion["skills/crystallizer/SKILL.md"] ?? "";
  const m = /^##+\s*Night time plan\b[\s\S]*?(?=^##\s|(?![\s\S]))/im.exec(skill);
  if (!m) return ["night-layer candidate: skills/crystallizer/SKILL.md needs a `## Night time plan` section (minutes per " +
    "phase, the rehearsal size and when it starts) that fits the night's cap; see the dossier's Night time budget"];
  if (!/\d+\s*(min|minutes)\b/i.test(m[0])) return ["`## Night time plan` must give minutes per phase (e.g. \"training ≤ 10 min\")"];
  if (look && !/refresh-look|look model/i.test(m[0])) {
    return ["vlm/config.json turns the look model's night refresh on: `## Night time plan` must budget it (refresh-look, " +
      "its minutes and when it starts)"];
  }
  return [];
}

type Files = Record<string, string>;
