import { expect, it } from "vitest";
import {
  canSubmit,
  duration,
  modeLabel,
  parseNumbers,
  runtimeSchema,
} from "@/features/agents/contracts";

it("validates finite bounded comma-separated data", () => {
  expect(parseNumbers("2, -1.5, 1e3")).toEqual([2, -1.5, 1000]);
  expect(parseNumbers(" ")).toEqual([]);
  expect(() => parseNumbers("1,,2")).toThrow();
  expect(() => parseNumbers("Infinity")).toThrow();
  expect(() => parseNumbers("1000000001")).toThrow();
});

it("labels deterministic and unavailable modes without treating them as inference", () => {
  expect(modeLabel("deterministic")).toBe("Deterministic test mode");
  expect(modeLabel("unavailable")).toBe("No provider configured");
  expect(modeLabel("ollama")).toBe("Local Ollama inference");
  expect(
    runtimeSchema.safeParse({
      schema_version: 1,
      availability: "unavailable",
      provider: "ollama",
      model_name: "local-model",
      model_available: false,
      checked_at: null,
    }).success,
  ).toBe(true);
});

it("protects viewer submissions and displays duration only with measured timestamps", () => {
  expect(canSubmit("viewer")).toBe(false);
  expect(canSubmit("member")).toBe(true);
  expect(canSubmit("unexpected")).toBe(false);
  expect(duration(null, null)).toBe("—");
  expect(duration("2026-12-09T12:00:00Z", "2026-12-09T12:00:03Z")).toBe("3.00 s");
});
