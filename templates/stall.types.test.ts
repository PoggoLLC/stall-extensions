import { afterEach, describe, expect, test } from "bun:test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import { join } from "path";
import { OUTPUT, fresh, generate, write } from "./stall.types";

const roots: string[] = [];

const fixture = (endpoints: unknown, files: Record<string, unknown> = {}) => {
  const root = mkdtempSync(join(tmpdir(), "stall-types-"));
  roots.push(root);
  mkdirSync(join(root, "src/schemas"), { recursive: true });
  writeFileSync(join(root, "src/extension.json"), JSON.stringify({ id: "demo", endpoints }));
  for (const [name, value] of Object.entries(files))
    writeFileSync(join(root, "src", name), JSON.stringify(value));
  return root;
};

afterEach(() => {
  while (roots.length) rmSync(roots.pop()!, { recursive: true, force: true });
});

describe("stall.types", () => {
  test("names $ref files and types each declared call", () => {
    const root = fixture(
      {
        rates: {
          url: "https://api.example.com",
          paths: [
            {
              method: "GET",
              path: "/rates/:id",
              schema: {
                params: {
                  type: "object",
                  additionalProperties: false,
                  properties: { id: { type: "string", enum: ["usd", "eur"] } },
                },
                query: {
                  type: "object",
                  additionalProperties: false,
                  required: ["at"],
                  properties: { at: { type: "string", maxLength: 10 } },
                },
                response: { $ref: "./schemas/rate.json" },
              },
            },
            { method: "POST", path: "/rates", schema: { body: { $ref: "./schemas/rate.json" } } },
            { method: "GET", path: "/items/:id" },
          ],
        },
      },
      {
        "schemas/rate.json": {
          type: "object",
          additionalProperties: false,
          required: ["value", "history"],
          properties: {
            value: { type: ["number", "null"] },
            history: { type: "array", maxItems: 5, items: { $ref: "#/$defs/point" } },
            pair: { type: "array", maxItems: 2, prefixItems: [{ type: "string", maxLength: 3 }, { type: "integer" }] },
            "x-meta": { type: "object", additionalProperties: { type: "string", maxLength: 5 } },
          },
          $defs: {
            point: {
              type: "object",
              additionalProperties: false,
              required: ["at"],
              properties: { at: { type: "string", maxLength: 30 }, kind: { const: "spot" } },
            },
          },
        },
      },
    );
    const out = generate(root);
    expect(out).toContain(`export type Rate = {
  value: number | null;
  history: Point[];
  pair?: [string, number];
  "x-meta"?: {
    [key: string]: string;
  };
};`);
    expect(out).toContain(`export type Point = {
  at: string;
  kind?: "spot";
};`);
    expect(out).toContain(`export type RatesGetRatesIdQuery = {
  at: string;
};`);
    expect(out).toContain(
      'get(path: `/rates/${"usd" | "eur"}`, init: { query: RatesGetRatesIdQuery }): Promise<Rate>;',
    );
    expect(out).toContain('post(path: "/rates", init: { body: Rate }): Promise<unknown>;');
    expect(out).toContain("get(path: `/items/${string}`): Promise<unknown>;");
    expect(out.match(/export type Rate =/g)?.length).toBe(1);
  });

  test("refuses refs outside src", () => {
    const root = fixture({
      x: {
        url: "https://api.example.com",
        paths: [{ method: "GET", path: "/", schema: { response: { $ref: "../../secret.json" } } }],
      },
    });
    expect(() => generate(root)).toThrow("inside src");
  });

  test("writes only when needed and detects stale output", () => {
    const empty = fixture({});
    expect(write(empty)).toBe(false);
    expect(existsSync(join(empty, OUTPUT))).toBe(false);

    const root = fixture({
      x: { url: "https://api.example.com", paths: [{ method: "DELETE", path: "/a" }] },
    });
    expect(fresh(root)).toBe(false);
    expect(write(root)).toBe(true);
    expect(write(root)).toBe(false);
    expect(fresh(root)).toBe(true);
    writeFileSync(join(root, OUTPUT), readFileSync(join(root, OUTPUT), "utf-8") + " ");
    expect(fresh(root)).toBe(false);
  });
});
