// R2/R7 (D133, Hegemon Nov 27): what the dossier may say about a voided round. A round voided by an operator ruling
// (rounds/<id>/instrument-void.json) or a candidate of a void generation (gens/gen-K/record.json `void`,
// gens/gen-K/void.json `void: true`) shows no numbers and no verdict. A ruling with `"withhold_label": true` also
// withholds the candidate's label (its label was itself the remedy a leak suggested): every dossier builder prints
// WITHHELD_LABEL and the candidate's id instead.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

export const WITHHELD_LABEL = "withdrawn candidate";
export const VOID_TXT = "void (apparatus): not measured";

const readJ = (p: string): Record<string, unknown> | null => {
  try {
    return JSON.parse(readFileSync(p, "utf8")) as Record<string, unknown>;
  } catch {
    return null;
  }
};

/** The round's instrument-void ruling asks to withhold the candidate's label. */
export function labelWithheld(runDir: string, id: string): boolean {
  return readJ(join(runDir, "rounds", id, "instrument-void.json"))?.withhold_label === true;
}

/** The label a dossier may print for candidate `id` of the run: its own, or WITHHELD_LABEL (R7). */
export function shownLabel(runDir: string, id: string, label: string): string {
  return labelWithheld(runDir, id) ? WITHHELD_LABEL : label;
}

/** A round voided by an operator ruling. */
export function roundVoided(runDir: string, id: string): boolean {
  return existsSync(join(runDir, "rounds", id, "instrument-void.json"));
}

/** A void generation: the core's record.json `void` or the pack's gens/gen-K/void.json `void: true`. */
export function genVoided(runDir: string, gen: number): boolean {
  const g = join(runDir, "gens", `gen-${gen}`);
  return Boolean(readJ(join(g, "record.json"))?.void) || readJ(join(g, "void.json"))?.void === true;
}
