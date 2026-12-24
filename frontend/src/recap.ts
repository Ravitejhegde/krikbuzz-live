import { dismissal } from "./format";
import type { Ball } from "./types";

/** Fewer missed balls than this (one over) and the fan just carries on: no card. */
export const RECAP_MIN = 6;

export interface RecapScore {
  team: string;
  runs: number;
  wickets: number;
  overs: string;
}

/**
 * "While you were away": what happened in the balls a fan missed. Every line comes from
 * the stored balls themselves (no AI), so the card cannot show a number that did not happen.
 */
export interface Recap {
  balls: number;
  from: string;
  to: string;
  /** The score the fan last saw, if it was in the same innings as the first ball missed. */
  before: RecapScore | null;
  /** Where each innings stood at the end of the gap: one, or two if an innings ended in it. */
  innings: (RecapScore & { innings: number; ended: boolean })[];
  wickets: { name: string; how: string; runs: number | null; balls: number | null; score: string; label: string }[];
  fours: number;
  sixes: number;
  /** The best whole over missed, shown only when two or more whole overs were missed. */
  bestOver: { number: number; runs: number; bowler: string } | null;
  milestones: { name: string; runs: 50 | 100; label: string }[];
  result: string | null;
}

const scoreOf = (b: Ball): RecapScore => ({
  team: b.score.battingTeam, runs: b.score.runs, wickets: b.score.wickets, overs: b.score.overs,
});

/** Away too long to replay every ball: only the number is known. */
export function gapRecap(balls: number): Recap {
  return { balls, from: "", to: "", before: null, innings: [], wickets: [], fours: 0, sixes: 0, bestOver: null, milestones: [], result: null };
}

/**
 * @param missed   the balls the fan did not see, oldest first, all from one run of the match
 * @param lastSeen the last ball the fan did see, if known
 */
export function buildRecap(missed: Ball[], lastSeen?: Ball): Recap {
  const recap = gapRecap(missed.length);
  if (!missed.length) return recap;
  const first = missed[0];
  recap.from = first.label;
  recap.to = missed[missed.length - 1].label;
  const sameInnings = lastSeen && lastSeen.run === first.run && lastSeen.innings === first.innings;
  recap.before = sameInnings ? scoreOf(lastSeen) : null;

  const overs: { number: number; runs: number; bowler: string }[] = [];
  // An over counts as missed whole only if its first ball was missed too.
  let prev: Ball | undefined = sameInnings ? lastSeen : undefined;
  let overStartedInGap = false;
  for (const b of missed) {
    const startsOver = prev ? prev.overEnded || prev.innings !== b.innings : b.ballInOver === 1;
    if (startsOver) overStartedInGap = true;
    prev = b;

    const last = recap.innings[recap.innings.length - 1];
    if (!last || last.innings !== b.innings) recap.innings.push({ ...scoreOf(b), innings: b.innings, ended: false });
    else Object.assign(last, scoreOf(b));
    if (b.inningsComplete) recap.innings[recap.innings.length - 1].ended = true;

    if (b.isFour) recap.fours += 1;
    if (b.isSix) recap.sixes += 1;
    if (b.wicket) {
      recap.wickets.push({
        name: b.wicket.playerOut, how: dismissal(b), runs: b.wicket.runs ?? null, balls: b.wicket.balls ?? null,
        score: `${b.score.runs}/${b.score.wickets}`, label: b.label,
      });
    }
    // The crease is the state after the ball, so the batter's runs before it are
    // what they have now minus what this ball gave them.
    const me = b.crease?.batters.find((x) => x.name === b.batter);
    if (me) {
      for (const mark of [50, 100] as const) {
        if (me.runs >= mark && me.runs - b.runs.bat < mark) recap.milestones.push({ name: b.batter, runs: mark, label: b.label });
      }
    }
    if (b.overEnded) {
      if (overStartedInGap) overs.push({ number: b.over + 1, runs: b.overRuns ?? 0, bowler: b.bowler });
      overStartedInGap = false;
    }
  }
  if (overs.length >= 2) recap.bestOver = overs.reduce((best, o) => (o.runs > best.runs ? o : best));
  recap.result = missed[missed.length - 1].result ?? null;
  return recap;
}
