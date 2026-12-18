import { describe, expect, it } from "vitest";
import { apiBase, formArguments, schemaFields, usageSchema } from "@/features/mcp/contracts";
import { tenantKey } from "@/lib/permissions";

describe("MCP workspace contracts", () => {
  it("turns a schema-driven numbers input into structured arguments", () => {
    const schema = { properties: { numbers: { type: "array", items: { type: "number" } } } };
    const form = new FormData();
    form.set("numbers", "12, 18, 24");
    expect(schemaFields(schema)).toHaveLength(1);
    expect(formArguments(form, schema)).toEqual({ numbers: [12, 18, 24] });
    form.set("numbers", "12, Infinity");
    expect(() => formArguments(form, schema)).toThrow();
  });

  it("validates object input in the fallback JSON editor", () => {
    const schema = {
      properties: { previous: { anyOf: [{ type: "number" }, { type: "string" }] } },
    };
    expect(schemaFields(schema)).toBeNull();
    const form = new FormData();
    form.set("_json", '{"previous":"12.50"}');
    expect(formArguments(form, schema)).toEqual({ previous: "12.50" });
    form.set("_json", "[12]");
    expect(() => formArguments(form, schema)).toThrow();
  });

  it("keeps workspace state out of other organizations and rejects invented usage", () => {
    expect(apiBase({ org: "one", workspace: "w" })).toBe(
      "/api/v1/organizations/one/workspaces/w/mcp",
    );
    expect(tenantKey("one", "mcp", "w")).not.toEqual(tenantKey("two", "mcp", "w"));
    expect(usageSchema.safeParse({ status: "successful", duration_ms: -1 }).success).toBe(false);
  });
});
