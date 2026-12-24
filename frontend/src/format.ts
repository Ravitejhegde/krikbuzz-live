import type { Ball, MatchState } from "./types";

export const surname = (name: string) => name.split(". ").pop() ?? name;

/** "0-5" -> "0–5": buckets are sent with a hyphen but shown with an en dash. */
export const bucketLabel = (b: string) => b.replace("-", "\u2013");

export type Event = "wicket" | "four" | "six" | "wide" | "noball" | "bye" | "dot" | "run";

export function eventOf(b: Ball): Event {
  if (b.wicket) return "wicket";
  if (b.isSix) return "six";
  if (b.isFour) return "four";
  if (b.extraType === "wide") return "wide";
  if (b.extraType === "noball") return "noball";
  if (b.extraType === "legbye" || b.extraType === "bye") return "bye";
  return b.runs.total === 0 ? "dot" : "run";
}

/** What goes in a ball circle in the Recent strip: "•" for a dot ball, as scorers write it. */
export function ballSymbol(b: Ball): string {
  const e = eventOf(b);
  if (e === "wicket") return "W";
  if (e === "wide") return `${b.runs.extras > 1 ? b.runs.extras : ""}wd`;
  if (e === "noball") return `${b.runs.bat ? b.runs.bat : ""}nb`;
  if (e === "bye") return `${b.runs.extras}${b.extraType === "legbye" ? "lb" : "b"}`;
  if (e === "dot") return "•";
  return String(b.runs.total);
}

/** The result word of a commentary line, in the style of printed commentary. */
export function resultWord(b: Ball): string {
  const e = eventOf(b);
  if (e === "wicket") return "OUT";
  if (e === "six") return "SIX";
  if (e === "four") return "FOUR";
  if (e === "wide") return b.runs.extras > 1 ? `${b.runs.extras} wides` : "wide";
  if (e === "noball") return b.runs.bat ? `no-ball, ${b.runs.bat} run${b.runs.bat === 1 ? "" : "s"}` : "no-ball";
  if (e === "bye") return `${b.runs.extras} ${b.extraType === "legbye" ? "leg bye" : "bye"}${b.runs.extras > 1 ? "s" : ""}`;
  if (e === "dot") return "no run";
  return `${b.runs.total} run${b.runs.total === 1 ? "" : "s"}`;
}

export function dismissal(b: Ball): string {
  const w = b.wicket!;
  const bowler = b.bowler;
  switch (w.kind) {
    case "bowled": return `b ${bowler}`;
    case "lbw": return `lbw b ${bowler}`;
    case "caught": return w.fielder === bowler ? `c & b ${bowler}` : `c ${w.fielder} b ${bowler}`;
    case "stumped": return `st ${w.fielder} b ${bowler}`;
    case "run out": return w.fielder ? `run out (${w.fielder})` : "run out";
    default: return w.kind;
  }
}

/** Bowling figures as cricket writes them: overs-maidens-runs-wickets. */
export const figures = (b: { overs: string; maidens: number; runs: number; wickets: number }) =>
  `${b.overs}-${b.maidens}-${b.runs}-${b.wickets}`;

export const strikeRate = (runs: number, balls: number) => (balls ? ((runs * 100) / balls).toFixed(2) : "0.00");

/** The event line already says "Shah to Rao"; drop it if the commentary repeats it. */
export function tidyCommentary(text: string, b: Ball): string {
  const lead = `${surname(b.bowler)} to ${surname(b.batter)}`.toLowerCase();
  if (!text.toLowerCase().startsWith(lead)) return text;
  const rest = text.slice(lead.length).replace(/^[\s,:;\u2013\u2014-]+/, "");
  return rest ? rest.charAt(0).toUpperCase() + rest.slice(1) : text;
}

/** Spoken version for screen readers. */
export function spoken(b: Ball): string {
  const s = b.score;
  return `${b.label}: ${surname(b.bowler)} to ${surname(b.batter)}, ${resultWord(b)}. ${s.battingTeam} ${s.runs} for ${s.wickets}.`;
}

export function timeAgo(ms: number): string {
  const s = Math.max(0, Math.round((Date.now() - ms) / 1000));
  if (s < 60) return `${s}s ago`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min ago` : `${Math.round(m / 60)} h ago`;
}

/** Score as runs/wickets with overs: "142/3 (14.3)". */
export const scoreLine = (s: { runs: number; wickets: number; overs: string }) => `${s.runs}/${s.wickets}`;

export function isFirstInnings(st: MatchState | null) {
  return !st || st.innings === 1;
}

/**
 * The two batters in a fixed order: whoever came in first stays on top and a new batter takes
 * the place of the one who got out, so the rows do not swap every time the strike changes.
 */
export function stableOrder(prev: string[], names: string[]): string[] {
  const incoming = names.filter((n) => !prev.includes(n));
  const out: string[] = [];
  for (const n of prev) {
    if (names.includes(n)) out.push(n);
    else if (incoming.length) out.push(incoming.shift()!);
  }
  return [...out, ...incoming];
}

/** 1st, 2nd, 3rd, 4th ... 11th, 12th, 13th, 21st. */
export const ordinal = (n: number) => {
  const s = ["th", "st", "nd", "rd"];
  const v = n % 100;
  return `${n}${s[(v - 20) % 10] || s[v] || s[0]}`;
};
