import { describe, expect, it } from "vitest";
import { columnPath, niceScale, ordinal, pointAt, teamHues, wormPoints } from "./charts";
import type { InningsCard } from "./types";

const over = (n: number, runs: number, wickets: number, balls: string[]) => ({ over: n, runs, wickets, bowler: "B", balls });
const inn = (overList: ReturnType<typeof over>[]) => ({ overList } as unknown as InningsCard);

describe("teamHues", () => {
  it("keeps each team's own hue, and gives Rhinos one the opponent is not using", () => {
    expect(teamHues("Tigers", "Kites")).toEqual({ Tigers: "orange", Kites: "blue" });
    expect(teamHues("Kites", "Comets")).toEqual({ Kites: "blue", Comets: "aqua" });
    expect(teamHues("Rhinos", "Kites")).toEqual({ Rhinos: "orange", Kites: "blue" });
    expect(teamHues("Tigers", "Rhinos")).toEqual({ Tigers: "orange", Rhinos: "blue" });
    for (const [a, b] of [["Rhinos", "Tigers"], ["Comets", "Rhinos"], ["Rhinos", "Comets"]]) {
      const h = teamHues(a, b);
      expect(h[a]).not.toBe(h[b]);
    }
  });
});

describe("wormPoints", () => {
  it("keeps a running total over by over, and places a part over by its legal balls", () => {
    const pts = wormPoints(inn([
      over(0, 8, 0, ["1", "4", "wd", "0", "1", "1", "0"]),
      over(1, 3, 1, ["W", "1", "nb", "1"]),
    ]));
    expect(pts.map((p) => [p.label, p.runs, p.wickets])).toEqual([["0", 0, 0], ["1", 8, 0], ["1.3", 11, 1]]);
    expect(pts[2].x).toBeCloseTo(1.5);
    expect(pointAt(pts, 1)?.runs).toBe(8);
    expect(pointAt(pts, 1.4)?.runs).toBe(8);
    expect(pointAt(pts, 2)).toBeNull(); // that innings had not got there
  });
});

describe("chart helpers", () => {
  it("rounds axes to at most five gridlines", () => {
    expect(niceScale(172)).toEqual({ top: 200, step: 50 });
    expect(niceScale(24)).toEqual({ top: 25, step: 5 });
    expect(niceScale(6)).toEqual({ top: 6, step: 2 });
    expect(niceScale(0)).toEqual({ top: 1, step: 1 });
  });
  it("draws nothing for a zero column and caps the rounding at half the width", () => {
    expect(columnPath(0, 6, 50, 50)).toBe("");
    expect(columnPath(0, 6, 10, 50)).toContain("Q0,10 3,10");
  });
  it("writes wicket numbers the way scorecards do", () => {
    expect([1, 2, 3, 4, 11, 12, 13, 21, 22].map(ordinal)).toEqual(
      ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd"]);
  });
});
