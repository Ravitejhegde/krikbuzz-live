import { describe, expect, it } from "vitest";
import { keyBytes } from "./push";

describe("keyBytes", () => {
  it("turns the server's base64url key into the bytes browsers want", () => {
    // 0xfb 0xff is "+/8" in base64 and "-_8" in base64url, so both alphabets are covered.
    expect(Array.from(keyBytes("-_8"))).toEqual([0xfb, 0xff]);
    expect(Array.from(keyBytes("BAEC"))).toEqual([4, 1, 2]);
    const p256 = "B" + "A".repeat(86); // 65 bytes: a P-256 public key starts with 4
    const bytes = keyBytes(p256);
    expect(bytes.length).toBe(65);
    expect(bytes[0]).toBe(4);
  });
});
