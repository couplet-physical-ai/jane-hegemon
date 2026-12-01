/** Task ids on the TypeScript side (the twin of tasks/tid.py): `T` + 3 or 4 digits. Lineages 1-12 use T + 3 digits;
 * the L13 suite takes T1000-T1999. Every result for a 3-digit id is what the old `T\d{3}` patterns gave. Callers keep
 * plain string sorting: 3-digit ids keep their order, a 4-digit id sorts lexically among them (T1301 between T130 and
 * T131 as strings). */
export const TID_RE = /^T\d{3,4}$/;
/** "T1301/v:x/reg" -> "T1301"; a scenario that does not start with an id and a slash -> undefined. */
export const tidOf = (scenario: string): string | undefined => /^(T\d{3,4})\//.exec(scenario)?.[1];
export const isTid = (s: string): boolean => TID_RE.test(s);
