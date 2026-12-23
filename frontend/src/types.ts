export type Bucket = "0-5" | "6-10" | "11+";
export const BUCKETS: Bucket[] = ["0-5", "6-10", "11+"];

export interface Score {
  innings: number;
  battingTeam: string;
  bowlingTeam: string;
  runs: number;
  wickets: number;
  overs: string;
  legalBalls: number;
  runRate: number;
  maxOvers: number;
  target: number | null;
  need?: number;
  ballsLeft?: number;
  requiredRate?: number | null;
}

export interface Wicket {
  kind: string;
  playerOut: string;
  fielder: string | null;
  bowlerCredited: boolean;
  runs?: number; // the dismissed batter's innings
  balls?: number;
  fours?: number;
  sixes?: number;
}

/** Who is in, with figures after this ball: what a mini scorecard shows. */
export interface Crease {
  batters: { name: string; runs: number; balls: number; fours: number; sixes: number; onStrike: boolean }[];
  bowler: { name: string; overs: string; maidens: number; runs: number; wickets: number } | null;
  partnership: { runs: number; balls: number };
  lastWicket: { name: string; runs: number; balls: number; score: string; overs: string } | null;
}

export interface Ball {
  type: "ball";
  matchId: string;
  seq: number;
  run: number;
  ts: number;
  innings: number;
  over: number;
  ballInOver: number;
  label: string;
  legal: boolean;
  bowler: string;
  batter: string;
  nonStriker: string;
  runs: { bat: number; extras: number; total: number };
  extraType: "wide" | "noball" | "legbye" | "bye" | null;
  isFour: boolean;
  isSix: boolean;
  wicket: Wicket | null;
  shot: string | null;
  overEnded: boolean;
  overRuns: number | null;
  inningsComplete: boolean;
  score: Score;
  crease?: Crease;
  result?: string;
  commentary: string | null;
  commentarySource: "ai" | "template" | null;
}

export type MatchStatus = "live" | "innings_break" | "finished" | "scheduled";

export interface MatchState {
  run: number;
  mode: string;
  status: MatchStatus;
  teams: [string, string];
  battingFirst: string;
  innings: number;
  lastOver: number;
  maxOvers: number;
  score: Score;
  firstInnings: Score | null;
  striker: string;
  nonStriker: string;
  crease?: Crease;
  result: string | null;
  breakUntil: number | null;
  ballInterval: number;
}

export interface ChatMessage {
  id: number;
  matchId: string;
  userId: number;
  name: string;
  text: string;
  atSeq: number;
  createdAt: string;
}

export interface Prediction {
  id: number;
  run: number;
  innings: number;
  over: number;
  bucket: Bucket;
  status: "open" | "scored" | "void";
  runsInOver: number | null;
  points: number;
}

export interface LeaderEntry {
  rank: number | null;
  userId: number;
  name: string;
  points: number;
  exact: number;
  predictions: number;
}

export interface User {
  id: number;
  email: string;
  name: string;
  role: "fan" | "admin";
}

export interface BattingRow {
  name: string;
  captain?: boolean;
  keeper?: boolean;
  runs: number;
  balls: number;
  fours: number;
  sixes: number;
  howOut: string;
  notOut: boolean;
  strikeRate: number;
}

export interface BowlingRow {
  name: string;
  overs: string;
  maidens: number;
  balls: number;
  runs: number;
  wickets: number;
  economy: number;
  wides: number;
  noballs: number;
}

export interface InningsCard {
  innings: number;
  battingTeam: string;
  bowlingTeam: string;
  runs: number;
  wickets: number;
  overs: string;
  runRate: number;
  target: number | null;
  complete: boolean;
  extras: { wides: number; noballs: number; legbyes: number; byes: number; total: number };
  batting: BattingRow[];
  bowling: BowlingRow[];
  fallOfWickets: { wicket: number; runs: number; overs: string; player: string }[];
  yetToBat: string[];
  overList: { over: number; runs: number; wickets: number; bowler: string; balls: string[] }[];
  partnerships: Partnership[];
  atCrease: string[];
  currentBowler: string;
}

/** Runs a pair added before a wicket; extras count for the pair, not the batters. */
export interface Partnership {
  wicket: number;
  runs: number;
  balls: number;
  unbroken: boolean;
  batters: { name: string; runs: number; balls: number }[];
}

export interface InningsSummary {
  innings: number;
  title: string;
  highlights: string[];
  source: "ai" | "facts";
}

export interface Scorecard {
  matchId: string;
  run: number;
  innings: InningsCard[];
  result: string | null;
  lastSeq: number;
  summaries: InningsSummary[];
}

export type ConnState = "connecting" | "live" | "reconnecting" | "catching_up" | "offline" | "polling";
