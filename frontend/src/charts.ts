/** The numbers behind the match charts, kept apart from drawing so they can be tested. */
import type { InningsCard } from "./types";

/** Chart hues (light and dark steps in styles.css), checked for colour blindness:
 * any two of these three pass, see ARCHITECTURE.md. */
export type Hue = "blue" | "orange" | "aqua";
const OWN: Record<string, Hue> = { Kites: "blue", Tigers: "orange", Comets: "aqua" };
const ORDER: Hue[] = ["blue", "orange", "aqua"];

/** A team keeps the hue of its crest. Rhinos (a grey crest) take the first hue the
 * opponent is not using. The colour stays with the team for the whole match. */
export function teamHues(a: string, b: string): Record<string, Hue> {
  const free = (taken?: Hue) => ORDER.find((h) => h !== taken) as Hue;
  const first = OWN[a] ?? free(OWN[b]);
  const second = OWN[b] && OWN[b] !== first ? OWN[b] : free(first);
  return { [a]: first, [b]: second };
}

/** Wides and no-balls are not legal balls. */
export const legalBalls = (symbols: string[]) => symbols.filter((s) => s !== "wd" && s !== "nb").length;

export interface WormPoint {
  x: number; // overs bowled, 11.333 for 11.2
  label: string; // "11.2" or "12"
  runs: number; // running total
  wickets: number; // running total
}

/** The running total at the end of every over, starting from 0 for 0. */
export function wormPoints(inn: InningsCard): WormPoint[] {
  const out: WormPoint[] = [{ x: 0, label: "0", runs: 0, wickets: 0 }];
  let runs = 0;
  let wickets = 0;
  for (const o of inn.overList) {
    runs += o.runs;
    wickets += o.wickets;
    const legal = Math.min(legalBalls(o.balls), 6);
    out.push({ x: o.over + legal / 6, label: legal === 6 ? String(o.over + 1) : `${o.over}.${legal}`, runs, wickets });
  }
  return out;
}

/** The point a crosshair at overs `x` reads: the last one at or before x, or none if
 * that innings had not got that far. */
export function pointAt(points: WormPoint[], x: number): WormPoint | null {
  const last = points[points.length - 1];
  if (x > last.x + 1e-9) return null;
  let hit = points[0];
  for (const p of points) if (p.x <= x + 1e-9) hit = p;
  return hit;
}

/** An axis top rounded up to a step that gives at most 5 gridlines. */
export function niceScale(max: number): { top: number; step: number } {
  for (const step of [1, 2, 5, 10, 20, 25, 50, 100]) {
    const top = Math.max(step, Math.ceil(max / step) * step);
    if (top / step <= 5) return { top, step };
  }
  const step = Math.ceil(max / 500) * 100;
  return { top: Math.ceil(max / step) * step, step };
}

/** A column with a rounded top and a square foot on the baseline. */
export function columnPath(x0: number, width: number, top: number, base: number, radius = 4): string {
  const h = base - top;
  if (h <= 0 || width <= 0) return "";
  const r = Math.min(radius, width / 2, h);
  return `M${x0},${base}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x0 + width - r}`
    + `Q${x0 + width},${top} ${x0 + width},${top + r}V${base}Z`;
}

export const ordinal = (n: number) => {
  const s = ["th", "st", "nd", "rd"];
  const v = n % 100;
  return `${n}${s[(v - 20) % 10] || s[v] || s[0]}`;
};
