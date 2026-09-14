import { describe, it, expect } from "vitest";
import { splitSpeechChunks, finalChunk } from "./chunker";

describe("splitSpeechChunks", () => {
  it("returns complete sentences and keeps the trailing partial as remainder", () => {
    const { chunks, remainder } = splitSpeechChunks(
      "Attendance matters. You can miss five tutorials. However the exact"
    );
    expect(chunks).toEqual(["Attendance matters.", "You can miss five tutorials."]);
    expect(remainder.trim()).toBe("However the exact");
  });

  it("does not split inside a decimal number", () => {
    const { chunks, remainder } = splitSpeechChunks("The weight is 2.5 credits and it counts");
    expect(chunks).toEqual([]);
    expect(remainder).toContain("2.5 credits");
  });

  it("does not split after a course code period-free, and keeps % intact", () => {
    const { chunks } = splitSpeechChunks("For MATH 301 you may miss 25% of tutorials. That is the rule. ");
    expect(chunks[0]).toBe("For MATH 301 you may miss 25% of tutorials.");
    expect(chunks[1]).toBe("That is the rule.");
  });

  it("does not treat common abbreviations as sentence ends", () => {
    const { chunks, remainder } = splitSpeechChunks("This applies to labs, tutorials, etc. and also to");
    expect(chunks).toEqual([]);
    expect(remainder).toContain("etc.");
  });

  it("does not split inside a URL", () => {
    const { chunks } = splitSpeechChunks("See https://guc.edu.eg/reg.pdf for details. Thanks. ");
    expect(chunks).toEqual(["See https://guc.edu.eg/reg.pdf for details.", "Thanks."]);
  });

  it("strips fenced code before splitting", () => {
    const { chunks } = splitSpeechChunks("Run this. ```\nmanage.py list\n``` It lists documents. ");
    expect(chunks.some((c) => c.includes("manage.py"))).toBe(false);
  });

  it("finalChunk flushes a non-empty remainder", () => {
    expect(finalChunk("  the last bit  ")).toEqual(["the last bit"]);
    expect(finalChunk("   ")).toEqual([]);
  });

  it("handles question and exclamation marks", () => {
    const { chunks } = splitSpeechChunks("Really? Yes! Now what. ");
    expect(chunks).toEqual(["Really?", "Yes!", "Now what."]);
  });
});
