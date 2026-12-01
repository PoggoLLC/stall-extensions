import { existsSync, readFileSync, writeFileSync } from "fs";
import { basename, dirname, relative, resolve, sep } from "path";

type Schema = { [key: string]: any } | boolean;

type Doc = { file: string; root: Schema };

type Target = { doc: Doc; pointer: string };

export const OUTPUT = "src/endpoints.gen.d.ts";

const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"];
const PARTS = ["params", "query", "body", "response"] as const;
const IDENTIFIER = /^[A-Za-z_$][A-Za-z0-9_$]*$/;

const pascal = (value: string) =>
  value
    .split(/[^A-Za-z0-9]+/)
    .filter(Boolean)
    .map((part) => part[0]!.toUpperCase() + part.slice(1))
    .join("") || "Schema";

const key_of = (name: string) => (IDENTIFIER.test(name) ? name : JSON.stringify(name));

const pad = (depth: number) => "  ".repeat(depth);

const wrap = (type: string) => (/[|&]/.test(type) && !/^[\[{(]/.test(type) ? `(${type})` : type);

const unescape = (part: string) => decodeURIComponent(part).replace(/~1/g, "/").replace(/~0/g, "~");

const at = (root: Schema, pointer: string): Schema => {
  const parts = pointer.split("/").filter(Boolean).map(unescape);
  let node: any = root;
  for (const part of parts) {
    if (node === null || typeof node !== "object" || !(part in node))
      throw new Error(`$ref pointer '#${pointer}' doesn't exist`);
    node = node[part];
  }
  return node;
};

class Generator {
  private src: string;
  private docs = new Map<string, Doc>();
  private names = new Map<string, string>();
  private taken = new Set<string>();
  private decls: string[] = [];

  constructor(src: string) {
    this.src = src;
  }

  private load(file: string): Doc {
    const cached = this.docs.get(file);
    if (cached) return cached;
    if (!file.startsWith(this.src + sep) || !file.endsWith(".json"))
      throw new Error(`$ref '${relative(this.src, file)}' must point to a .json file inside src`);
    if (!existsSync(file)) throw new Error(`$ref '${relative(this.src, file)}' doesn't exist`);
    const doc = { file, root: JSON.parse(readFileSync(file, "utf-8")) as Schema };
    this.docs.set(file, doc);
    return doc;
  }

  private target(ref: string, doc: Doc): Target {
    const [path = "", pointer = ""] = ref.split("#");
    return { doc: path ? this.load(resolve(dirname(doc.file), path)) : doc, pointer };
  }

  private claim(base: string, fallback: string) {
    let name = base;
    if (this.taken.has(name)) name = `${fallback}${base}`;
    let index = 2;
    while (this.taken.has(name)) name = `${base}${index++}`;
    this.taken.add(name);
    return name;
  }

  named(name: string, schema: Schema, doc: Doc) {
    const claimed = this.claim(name, "");
    this.decls.push(`export type ${claimed} = ${this.render(schema, doc, 0)};`);
    return claimed;
  }

  private ref(ref: string, doc: Doc) {
    const { doc: target, pointer } = this.target(ref, doc);
    const id = `${target.file}#${pointer}`;
    const known = this.names.get(id);
    if (known) return known;
    const file = pascal(basename(target.file, ".json"));
    const last = pointer.split("/").filter(Boolean).pop();
    const name = this.claim(last ? pascal(unescape(last)) : file, file);
    this.names.set(id, name);
    const slot = this.decls.push("") - 1;
    this.decls[slot] = `export type ${name} = ${this.render(at(target.root, pointer), target, 0)};`;
    return name;
  }

  render(schema: Schema, doc: Doc, depth: number): string {
    if (schema === true) return "unknown";
    if (schema === false) return "never";
    if (!schema || typeof schema !== "object") return "unknown";
    if (typeof schema.$ref === "string") return this.ref(schema.$ref, doc);
    if ("const" in schema) return JSON.stringify(schema.const);
    if (Array.isArray(schema.enum)) return schema.enum.map((value: unknown) => JSON.stringify(value)).join(" | ");
    for (const [key, joiner] of [
      ["anyOf", " | "],
      ["oneOf", " | "],
      ["allOf", " & "],
    ] as const) {
      if (Array.isArray(schema[key]))
        return schema[key].map((item: Schema) => wrap(this.render(item, doc, depth))).join(joiner);
    }
    if (Array.isArray(schema.type))
      return schema.type.map((type: string) => wrap(this.render({ ...schema, type }, doc, depth))).join(" | ");

    switch (schema.type) {
      case "string":
        return "string";
      case "number":
      case "integer":
        return "number";
      case "boolean":
        return "boolean";
      case "null":
        return "null";
      case "array":
        return this.array(schema, doc, depth);
      case "object":
        return this.object(schema, doc, depth);
    }
    if (schema.properties) return this.object(schema, doc, depth);
    if (schema.items || schema.prefixItems) return this.array(schema, doc, depth);
    return "unknown";
  }

  private array(schema: { [key: string]: any }, doc: Doc, depth: number) {
    if (Array.isArray(schema.prefixItems)) {
      const items = schema.prefixItems.map((item: Schema) => this.render(item, doc, depth));
      if (schema.items && schema.items !== false) items.push(`...${wrap(this.render(schema.items, doc, depth))}[]`);
      return `[${items.join(", ")}]`;
    }
    if (schema.items === undefined) return "unknown[]";
    return `${wrap(this.render(schema.items, doc, depth))}[]`;
  }

  private object(schema: { [key: string]: any }, doc: Doc, depth: number) {
    const properties: Record<string, Schema> = schema.properties ?? {};
    const required = new Set<string>(Array.isArray(schema.required) ? schema.required : []);
    const extra = schema.additionalProperties;
    const lines = Object.entries(properties).map(
      ([name, value]) =>
        `${pad(depth + 1)}${key_of(name)}${required.has(name) ? "" : "?"}: ${this.render(value, doc, depth + 1)};`,
    );
    if (extra && typeof extra === "object") {
      const value = lines.length ? "unknown" : this.render(extra, doc, depth + 1);
      lines.push(`${pad(depth + 1)}[key: string]: ${value};`);
    } else if (extra !== false && !lines.length) {
      return "Record<string, unknown>";
    }
    if (!lines.length) return "Record<string, never>";
    return `{\n${lines.join("\n")}\n${pad(depth)}}`;
  }

  output(endpoints: string) {
    const head = "// Generated from src/extension.json by `bun run types`. Don't edit.";
    const types = this.decls.length ? `${this.decls.join("\n\n")}\n\n` : "";
    return `${head}\n\n${types}declare module "@use-stall/host" {\n  interface Endpoints {\n${endpoints}  }\n}\n`;
  }
}

const param = (name: string, schema: Schema) => {
  const property = typeof schema === "object" ? schema?.properties?.[name] : undefined;
  if (property && Array.isArray(property.enum) && property.enum.every((value: unknown) => typeof value === "string"))
    return `\${${property.enum.map((value: string) => JSON.stringify(value)).join(" | ")}}`;
  return "${string}";
};

const has_required = (schema: Schema) =>
  typeof schema === "object" && Array.isArray(schema.required) && schema.required.length > 0;

export const generate = (root: string) => {
  const src = resolve(root, "src");
  const manifest = JSON.parse(readFileSync(resolve(src, "extension.json"), "utf-8"));
  const endpoints: Record<string, { paths?: any[] }> = manifest.endpoints ?? {};
  const gen = new Generator(src);
  const doc: Doc = { file: resolve(src, "extension.json"), root: manifest };

  const blocks = Object.entries(endpoints).map(([key, endpoint]) => {
    const methods = (endpoint.paths ?? [])
      .filter((entry) => METHODS.includes(entry?.method))
      .map((entry, index) => {
        const schema = entry.schema ?? {};
        const base = `${pascal(key)}${pascal(entry.method.toLowerCase())}${pascal(entry.path) === "Schema" ? "" : pascal(entry.path)}`;
        const part = (name: (typeof PARTS)[number]) => {
          const value = schema[name];
          if (!value || (typeof value === "object" && !Object.keys(value).length)) return "";
          const local: Doc = { file: `${doc.file}::${key}.${index}.${name}`, root: value };
          if (typeof value === "object" && typeof value.$ref === "string") return gen.render(value, local, 2);
          return gen.named(`${base}${pascal(name)}`, value, local);
        };
        const params = schema.params ?? {};
        const path = (entry.path as string)
          .split("/")
          .map((segment) => (segment.startsWith(":") ? param(segment.slice(1), params) : segment))
          .join("/");
        const literal = path.includes("${") ? `\`${path}\`` : JSON.stringify(path);

        const body = part("body");
        const query = part("query");
        const response = part("response") || "unknown";
        const fields = [
          body ? `body: ${body}` : "",
          query ? `query${has_required(schema.query) ? "" : "?"}: ${query}` : "",
        ].filter(Boolean);
        const optional = !body && !has_required(schema.query);
        const init = fields.length ? `, init${optional ? "?" : ""}: { ${fields.join("; ")} }` : "";
        return `      ${entry.method.toLowerCase()}(path: ${literal}${init}): Promise<${response}>;`;
      });
    return `    ${key_of(key)}: {\n${methods.join("\n")}\n    };\n`;
  });

  return gen.output(blocks.join(""));
};

const declared = (root: string) => {
  const manifest = JSON.parse(readFileSync(resolve(root, "src/extension.json"), "utf-8"));
  return Object.keys(manifest.endpoints ?? {}).length > 0;
};

export const write = (root: string) => {
  const file = resolve(root, OUTPUT);
  if (!existsSync(file) && !declared(root)) return false;
  const next = generate(root);
  if (existsSync(file) && readFileSync(file, "utf-8") === next) return false;
  writeFileSync(file, next);
  return true;
};

export const fresh = (root: string) => {
  const file = resolve(root, OUTPUT);
  return existsSync(file) && readFileSync(file, "utf-8") === generate(root);
};

if (import.meta.main) {
  const args = process.argv.slice(2);
  const root = resolve(args.find((arg) => !arg.startsWith("--")) ?? ".");
  try {
    if (args.includes("--check")) {
      if (!fresh(root)) {
        console.error(`[x] ${OUTPUT} is out of date; run bun run types`);
        process.exit(1);
      }
    } else if (write(root)) {
      console.log(`[✓] Wrote ${OUTPUT}`);
    }
  } catch (err: unknown) {
    console.error(`[x] Types error: ${err instanceof Error ? err.message : err}`);
    process.exit(1);
  }
}
