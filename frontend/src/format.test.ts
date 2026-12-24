import { describe, expect, it } from "vitest";
import { ballSymbol, bucketLabel, dismissal, figures, resultWord, stableOrder, tidyCommentary } from "./format";
import type { Ball } from "./types";

function ball(over: Partial<Ball>): Ball {
  return {
    type: "ball", matchId: "demo", run: 1, seq: 1, innings: 1, over: 14, ballInOver: 3, label: "14.3", legal: true,
    bowler: "P. Shah", batter: "S. Rao", nonStriker: "K. Iyer", runs: { bat: 0, extras: 0, total: 0 },
    extraType: null, isFour: false, isSix: false, wicket: null, shot: "defended", overEnded: false, overRuns: 0,
    inningsComplete: false,
    score: { innings: 1, battingTeam: "Tigers", bowlingTeam: "Kites", runs: 100, wickets: 2, overs: "14.3",
             legalBalls: 87, runRate: 6.9, maxOvers: 20, target: null },
    commentary: null, commentarySource: null, at: "", ...over,
  } as Ball;
}

describe("scorer's notation", () => {
  it("writes each kind of ball the way scorers do", () => {
    expect(ballSymbol(ball({}))).toBe("•");
    expect(ballSymbol(ball({ runs: { bat: 4, extras: 0, total: 4 }, isFour: true }))).toBe("4");
    expect(ballSymbol(ball({ legal: false, extraType: "wide", runs: { bat: 0, extras: 1, total: 1 } }))).toBe("wd");
    expect(ballSymbol(ball({ legal: false, extraType: "wide", runs: { bat: 0, extras: 3, total: 3 } }))).toBe("3wd");
    expect(ballSymbol(ball({ legal: false, extraType: "noball", runs: { bat: 2, extras: 1, total: 3 } }))).toBe("2nb");
    expect(ballSymbol(ball({ extraType: "legbye", runs: { bat: 0, extras: 1, total: 1 } }))).toBe("1lb");
    expect(ballSymbol(ball({ wicket: { kind: "bowled", playerOut: "S. Rao", fielder: null, bowlerCredited: true } }))).toBe("W");
  });

  it("names the result in commentary style", () => {
    expect(resultWord(ball({}))).toBe("no run");
    expect(resultWord(ball({ runs: { bat: 1, extras: 0, total: 1 } }))).toBe("1 run");
    expect(resultWord(ball({ runs: { bat: 6, extras: 0, total: 6 }, isSix: true }))).toBe("SIX");
    expect(resultWord(ball({ extraType: "bye", runs: { bat: 0, extras: 2, total: 2 } }))).toBe("2 byes");
  });

  it("writes dismissals as a scorecard does", () => {
    const w = (kind: string, fielder: string | null) => ball({ wicket: { kind, playerOut: "S. Rao", fielder, bowlerCredited: kind !== "run out" } });
    expect(dismissal(w("caught", "Z. Khan"))).toBe("c Z. Khan b P. Shah");
    expect(dismissal(w("caught", "P. Shah"))).toBe("c & b P. Shah");
    expect(dismissal(w("lbw", null))).toBe("lbw b P. Shah");
    expect(dismissal(w("stumped", "R. Bhat"))).toBe("st R. Bhat b P. Shah");
    expect(dismissal(w("run out", "C. Pinto"))).toBe("run out (C. Pinto)");
  });

  it("formats figures and buckets", () => {
    expect(figures({ overs: "4.0", maidens: 1, runs: 22, wickets: 3 })).toBe("4.0-1-22-3");
    expect(bucketLabel("6-10")).toBe("6\u201310");
  });
});

describe("tidyCommentary", () => {
  it("drops a repeated 'Bowler to Batter' opening", () => {
    expect(tidyCommentary("Shah to Rao, straight to cover, no run.", ball({}))).toBe("Straight to cover, no run.");
  });
  it("leaves other lines alone", () => {
    expect(tidyCommentary("Rao drives, but straight to cover.", ball({}))).toBe("Rao drives, but straight to cover.");
    expect(tidyCommentary("Shah to Rao", ball({}))).toBe("Shah to Rao");
  });
});

describe("stableOrder", () => {
  it("keeps the batters in place when the strike changes", () => {
    expect(stableOrder(["Rao", "Bhat"], ["Bhat", "Rao"])).toEqual(["Rao", "Bhat"]);
  });
  it("puts a new batter where the one who got out was", () => {
    expect(stableOrder(["Rao", "Bhat"], ["Shetty", "Bhat"])).toEqual(["Shetty", "Bhat"]);
    expect(stableOrder(["Rao", "Bhat"], ["Rao", "Shetty"])).toEqual(["Rao", "Shetty"]);
  });
  it("starts from the server's order and follows a new innings", () => {
    expect(stableOrder([], ["Rao", "Bhat"])).toEqual(["Rao", "Bhat"]);
    expect(stableOrder(["Rao", "Bhat"], ["Pai", "Iyer"])).toEqual(["Pai", "Iyer"]);
    expect(stableOrder(["Rao", "Bhat"], ["Bhat"])).toEqual(["Bhat"]);
  });
});
