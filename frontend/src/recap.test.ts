import { describe, expect, it } from "vitest";
import slices from "./fixtures/match-slices.json";
import { buildRecap, gapRecap, RECAP_MIN } from "./recap";
import type { Ball } from "./types";

// Real balls from the engine (scripts/make_recap_fixture.py), not typed by hand.
const fifty = slices.fifty as unknown as Ball[];
const change = slices.inningsChange as unknown as Ball[];
const finish = slices.finish as unknown as Ball[];

describe("While you were away", () => {
  it("lists what happened in the missed balls, from the balls alone", () => {
    const [seen, ...missed] = fifty; // saw 6.2, missed 6.3 to 9.2
    const r = buildRecap(missed, seen);
    expect(r.balls).toBe(18);
    expect([r.from, r.to]).toEqual(["6.3", "9.2"]);
    expect(r.before).toEqual({ team: "Tigers", runs: 60, wickets: 0, overs: "6.2" });
    expect(r.innings).toEqual([{ team: "Tigers", runs: 76, wickets: 2, overs: "9.2", innings: 1, ended: false }]);
    expect(r.wickets.map((w) => [w.name, w.runs, w.balls, w.score, w.label])).toEqual([
      ["K. Iyer", 14, 17, "62/1", "6.5"],
      ["D. Kulkarni", 4, 7, "74/2", "8.4"],
    ]);
    expect(r.wickets[1].how).toMatch(/^b /);
    expect(r.milestones).toEqual([{ name: "A. Menon", runs: 50, label: "8.2" }]);
    expect([r.fours, r.sixes]).toEqual([1, 0]);
    expect(r.result).toBeNull();
  });

  it("counts an over as missed whole only when its first ball was missed too", () => {
    const [seen, ...missed] = fifty; // over 7 was joined at 6.3, so only overs 8 and 9 are whole
    expect(buildRecap(missed, seen).bestOver).toEqual({ number: 8, runs: 7, bowler: missed[6].bowler });
    // Seen up to 7.1: over 8 was joined late and over 10 is unfinished, so only over 9
    // is whole, and one over is not worth a "best over" line.
    expect(buildRecap(fifty.slice(6), fifty[5]).bestOver).toBeNull();
  });

  it("shows how the first innings finished and where the chase stands", () => {
    const [seen, ...missed] = change;
    const r = buildRecap(missed, seen);
    expect(r.before).toEqual({ team: "Tigers", runs: 166, wickets: 5, overs: "18.5" });
    expect(r.innings.map((i) => [i.team, i.runs, i.wickets, i.overs, i.ended])).toEqual([
      ["Tigers", 172, 5, "20.0", true],
      ["Kites", 12, 0, "1.2", false],
    ]);
    expect(r.sixes).toBe(1);
  });

  it("ends with the result when the match finished in the gap", () => {
    const r = buildRecap(finish.slice(1), finish[0]);
    expect(r.result).toBe("Tigers won by 1 run");
    expect(r.wickets[0]).toMatchObject({ name: "C. Pinto", how: "run out (N. Gowda)" });
  });

  it("works without knowing the last ball seen", () => {
    const r = buildRecap(fifty.slice(6));
    expect(r.before).toBeNull();
    expect(r.innings[0].runs).toBe(76);
  });

  it("knows only the count after a gap too long to replay", () => {
    expect(gapRecap(2400)).toMatchObject({ balls: 2400, innings: [], wickets: [] });
    expect(RECAP_MIN).toBe(6);
  });
});
