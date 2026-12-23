/**
 * Decides what to do with each incoming ball, given the last seq on screen.
 * Pure logic, so it is unit tested without a browser (ballChecker.test.ts).
 */
export type Verdict =
  | { action: "show" } // the next ball: draw it
  | { action: "repeat" } // already on screen: ignore
  | { action: "fetch"; after: number; before: number }; // balls missing in between: fetch them first

export function checkBall(lastSeq: number, seq: number): Verdict {
  if (seq <= lastSeq) return { action: "repeat" };
  if (lastSeq > 0 && seq > lastSeq + 1) return { action: "fetch", after: lastSeq, before: seq };
  return { action: "show" };
}

/** Wait before reconnect attempt n (0-based): about 1, 2, 4, 8, then 15 s, each with jitter. */
export function backoffMs(attempt: number, random: () => number = Math.random): number {
  const base = Math.min(1000 * 2 ** attempt, 15000);
  // Up to 50% extra, so phones that lost the network together do not all
  // come back in the same second.
  return Math.round(base * (1 + random() * 0.5));
}
