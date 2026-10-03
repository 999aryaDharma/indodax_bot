// Spacing and radius stay on one scale: odd pixel values drift the layout one pixel at a time.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const SPACING = new Set([0, 1, 2, 4, 6, 8, 10, 12, 14, 16, 20, 24, 28, 32, 40]);
const RADIUS = new Set([0, 1, 2, 4, 6, 8, 12]);
const PROP = /(padding|margin|gap|row-gap|column-gap)(?:-(?:top|right|bottom|left|inline|block)(?:-(?:start|end))?)?\s*:\s*([^;}{]+)[;}]|(border-radius)\s*:\s*([^;}{]+)[;}]/g;
const root = join(__dirname, "..");

function cssFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? cssFiles(path) : path.endsWith(".css") ? [path] : [];
  });
}

describe("css scale", () => {
  it("keeps padding, margin, gap and radius on the declared scale", () => {
    const offenders: string[] = [];
    for (const file of cssFiles(root)) {
      const text = readFileSync(file, "utf8");
      for (const match of text.matchAll(PROP)) {
        const radius = match[3] === "border-radius";
        const value = (radius ? match[4] : match[2]) ?? "";
        if (value.includes("calc(") || value.includes("var(") || (radius && value.includes("%"))) continue;
        for (const token of value.matchAll(/(?<![\w.#-])(\d*\.?\d+)(px|rem)\b/g)) {
          const px = token[2] === "rem" ? Number(token[1]) * 16 : Number(token[1]);
          if (radius && px >= 999) continue;
          if (px >= 48) continue;
          if (!(radius ? RADIUS : SPACING).has(px)) offenders.push(`${relative(root, file)}: ${match[0].trim()}`);
        }
      }
    }
    expect(offenders).toEqual([]);
  });
});
