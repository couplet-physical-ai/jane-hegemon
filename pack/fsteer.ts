/**
 * First-time steering (overseer, Nov 19): F is half of the objective and the lineage target, yet in lineage 3 gens 0-1
 * every measured candidate had ΔF = 0.000 exactly: nothing they changed reached what first-time cells run. The champion
 * library answers only its own procedure (decide() opens with a procedure gate), and a night ships only on known train
 * orders, so a library change reaches first-time cells only through generic, procedure-agnostic paths that ship.
 *
 * - `firstTimeDossier`: the measured ΔF of this lineage's candidates (component ledger) and the requirement.
 * - `fTarget`: does a candidate change the night layer toward generic paths (≥ 2 added crystallizer-skill lines that name
 *   any/every/unseen procedure, procedure-agnostic or generic behaviour, or the procedure gate)?
 * Used by pack.ts noveltyLint: from lineage 3 with first-time tasks, one candidate a generation must be an F candidate
 * (the last slot is sent back once none is; waived after 2 refused attempts, like D62, so it never fails a generation).
 * D78: in a generation that carries the operator's required start-library candidate (pack.ts requiredDrafts), that
 * candidate counts as the generation's F candidate (pack.ts noveltyLint `required`), so the drafter's slots are free.
 * Drafting rules only: no exam digest change.
 */
import { fileDiffs, type Ledger } from "./components.ts";

type Files = Record<string, string>;

export const GENERIC_RE = /\b(every|any|each|all|a new|an unseen|unseen|never[- ]seen|unfamiliar|other)\s+(procedure|procedures|task|tasks|work order|work orders|job|jobs)\b|task[- ]agnostic|task[- ]independent|procedure[- ]agnostic|\bgeneric\b|whatever the (procedure|task)|task\s*[!=]=|procedure name|named procedure/i;
export const F_HITS_MIN = 2;
export const F_MISSES_MAX = 2;

export function fTarget(files: Files, champion: Files): boolean {
  const d = fileDiffs(files, champion).find((x) => x.file === "skills/crystallizer/SKILL.md");
  return (d?.adds ?? []).filter((l) => GENERIC_RE.test(l)).length >= F_HITS_MIN;
}

export const F_NEED_MESSAGE =
  "First-time steering (overseer, Nov 19): one candidate a generation must change the generic, procedure-agnostic " +
  "paths the first-time cells run: a night-layer change whose crystallizer skill tells Jane to make the library answer " +
  "for any procedure (drop the procedure gate at the top of decide(), generic centring / reach / verify keyed to stages " +
  "and reasons, not to a procedure's name), in at least two lines of the skill. Its rationale cites the measured " +
  "ΔF = 0.000 of this lineage's earlier candidates (the dossier's First-time section). The night ships only if its " +
  "rehearsal on known train orders reaches the ship floor, so carry the generic change together with a generic " +
  "improvement that also wins on known orders (for example reach or centring), never alone";

/** The dossier section for a lineage with first-time tasks; [] without a ledger. */
export function firstTimeDossier(led: Ledger | undefined, lineage: number): string[] {
  if (!led) return [];
  const mine = led.candidates.filter((c) => c.lineage === lineage && c.effect.status === "measured");
  const lines = ["", "## First-time score (F): what candidates must reach (overseer, Nov 19)", ""];
  if (mine.length) {
    lines.push("Measured ΔF of this lineage's candidates against their own generation's champion:", "");
    for (const c of mine) {
      const e = c.effect;
      const shipped = (e.nights ?? []).filter(Boolean).length;
      lines.push(`- gen ${c.gen} "${c.label}": ΔF ${e.dF === undefined ? "-" : (e.dF >= 0 ? "+" : "") + e.dF.toFixed(3)}` +
        `${e.ciF ? ` [${e.ciF[0].toFixed(3)}, ${e.ciF[1].toFixed(3)}]` : ""}, ΔK ${e.dK === undefined ? "-" : (e.dK >= 0 ? "+" : "") + e.dK.toFixed(3)}; ` +
        `${shipped} of ${(e.nights ?? []).length} night(s) shipped a library`);
    }
    lines.push("");
  }
  lines.push("F is half of the objective and the lineage's target. A ΔF of exactly 0.000, even where a night shipped a new " +
    "library, means the change never reached what first-time cells run: the champion library answers only its own " +
    "procedure (the procedure gate at the top of decide(); see the champion library section), so a first-time cell runs " +
    "the robot's routine with no library help, whatever the night wrote.",
    "",
    "**Requirement:** at least one candidate a generation is an F candidate: a night-layer change whose crystallizer " +
    "skill makes the library answer for any procedure (no procedure gate; centring, reach and verify keyed to generic " +
    "stages and reasons), stated in at least two lines of the skill, with a rationale that cites the ΔF above. A night " +
    "ships only when its rehearsal on the day's known train orders reaches the ship floor (wins - losses with re-runs), " +
    "and the procedure gate is neutral on those orders, so pair the generic change with a generic improvement that also " +
    "wins there (reach, centring, verify), and keep the night time plan inside the cap.");
  if (lineage >= 4) lines.push("", ...LIBRARY_DESIGN_EVIDENCE);
  return lines;
}

/** D74's library-design comparison (C2, Nov 19): dev aggregates of lineage 3's gen-0 dev cells, four libraries paired by
 * cell, L2 off. Lineage 4+ only (it seeds on r1-rs because of it). Aggregates only: no scenario, task or seed. */
export const LIBRARY_DESIGN_EVIDENCE = [
  "### Library design, measured (D74, Nov 19; lineage 3's gen-0 dev cells, four libraries paired by cell, L2 off)",
  "",
  "| library | K | F |",
  "|---|---|---|",
  "| the champion's design (procedure gate; recoveries keyed to its own procedure), Python | 0.881 | 0.514 |",
  "| the same design in Rust (this lineage's seed) | 0.881 | 0.514 |",
  "| a procedure-agnostic design (recoveries keyed to generic stages and reasons, every procedure answered), Rust | 0.798 | 0.764 |",
  "",
  "The procedure-agnostic design lifted F by 0.250 (95% 0.042 to 0.486) and lowered K by 0.083 (-0.167 to -0.012): it " +
    "answers first-time procedures the champion's design leaves alone, and loses some of what the champion's own " +
    "procedure-specific recoveries win on the known bench. A library that keeps the seed's answers for its own procedure " +
    "and answers every other procedure the generic way should keep K and gain most of that F. That is a night-layer " +
    "candidate (its crystallizer skill tells the night to write it, and to keep the known-bench answers byte-for-byte " +
    "where they already win); its rationale cites these numbers as the MDE argument.",
  "",
  "Where the procedure-agnostic design loses on the known bench (its K minus the champion design's, by condition category):",
  "",
  "| category | cells | champion design | procedure-agnostic | difference |",
  "|---|---|---|---|---|",
  "| person | 7 | 0.857 | 0.571 | -0.286 |",
  "| object | 16 | 0.938 | 0.688 | -0.250 |",
  "| moved/reach | 20 | 0.700 | 0.600 | -0.100 |",
  "| nominal | 4 | 1.000 | 1.000 | 0.000 |",
  "| camera/light | 20 | 1.000 | 1.000 | 0.000 |",
  "| stall | 8 | 0.875 | 0.875 | 0.000 |",
  "| nudge | 8 | 0.875 | 1.000 | +0.125 (one cell) |",
  "",
  "It loses where the champion's procedure-specific recoveries act (object and reach: no contact; person: dropped on " +
    "the bench) and never wins more than one cell, so the known procedure is best left entirely to the champion's answers.",
];
