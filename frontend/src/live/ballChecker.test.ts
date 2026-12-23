import { describe, expect, it } from "vitest";
import { backoffMs, checkBall } from "./ballChecker";

describe("checkBall", () => {
  it("shows the next ball", () => {
    expect(checkBall(10, 11)).toEqual({ action: "show" });
  });
  it("ignores a ball already shown", () => {
    expect(checkBall(10, 10)).toEqual({ action: "repeat" });
    expect(checkBall(10, 4)).toEqual({ action: "repeat" });
  });
  it("asks for missing balls before showing a later one", () => {
    expect(checkBall(103, 105)).toEqual({ action: "fetch", after: 103, before: 105 });
  });
  it("accepts any first ball when nothing is shown yet", () => {
    expect(checkBall(0, 5000)).toEqual({ action: "show" });
  });
});

describe("backoffMs", () => {
  it("doubles and caps", () => {
    const none = () => 0;
    expect([0, 1, 2, 3, 4, 5].map((n) => backoffMs(n, none))).toEqual([1000, 2000, 4000, 8000, 15000, 15000]);
  });
  it("adds jitter of at most half", () => {
    expect(backoffMs(0, () => 0.999)).toBeLessThanOrEqual(1500);
  });
});
