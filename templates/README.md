# Stall Extension Template

Starter template for building Stall Flex extensions.

## Prerequisites

- [Bun](https://bun.sh/) installed

## Setup

```bash
bun install
```

## Commands

```bash
bun run dev      # sandbox at http://localhost:5170, rebuilds on change
bun run check    # what CI runs before publishing
bun run build    # dist/index.js
bun run types    # regenerate src/endpoints.gen.d.ts
```

These run `stall-extensions` from `@use-stall/extensions`. See its README for the rules `check` enforces.

## Architecture

- `src/extension.json`: metadata, `host` version, entrypoint, scopes, widgets and endpoints.
- `src/app.ts`: `pages`, `lookup` and `handlers`.
- `src/look-up.ts`: lookup groups and inline actions.
- `src/ui.tsx`: page components by `ui` key.
- `src/assets/icon.png`: the extension icon.
- `sandbox.seed.json` (optional): seed rows for the sandbox, per table.

## Shared Modules

Flex provides these at runtime, so they aren't bundled. Other packages can't be imported, except `uuid`.

- react, react-dom, react-router-dom
- sonner
- framer-motion
- zustand
- @use-stall/ui, @use-stall/icons, @use-stall/types
- @use-stall/extensions/host

## Widgets

Widgets are home-screen cards in Flex. Declare them in `src/extension.json` under `widgets` (use `[]` for none):

```json
"widgets": [
  {
    "id": "mine",
    "title": "My Orders",
    "icon": "",
    "type": "value",
    "configs": {
      "value_handler": "mine",
      "badge_handler": "",
      "required_permission": "",
      "on_click": { "type": "none", "value": "" }
    }
  },
  {
    "id": "new",
    "title": "New order",
    "icon": "StBasketAdd",
    "type": "action",
    "configs": {
      "value_handler": "",
      "badge_handler": "",
      "required_permission": "orders:create",
      "on_click": { "type": "navigate", "value": "/sell" }
    }
  }
]
```

- `id`: lowercase slug (`[a-z0-9-]`), unique within the extension. Flex namespaces it as `<extension>:<widget>`.
- `type`:
  - `value`: shows the number returned by `value_handler` above the title. `value_handler` is required.
  - `action`: shows the icon and the title. `on_click.type` can't be `none`.
- `icon`: an export name from `@use-stall/icons`, e.g. `StBasketAdd`. `""` uses the extension's own icon.
- `on_click`:
  - `none`: nothing happens on tap; `value` is `""`.
  - `navigate`: `value` is `/<page id>` of a page in `src/app.ts`, resolved under `/extensions/<extension id>`. Widgets can't navigate outside their extension.
  - `function`: `value` names a handler that runs on tap.
- `badge_handler`: names a handler that returns a count; it shows as a badge on the extension. `""` means none.
- `required_permission`: `""` or `<module>:<action>` (e.g. `orders:create`, typed as `Permission` in `@use-stall/types`). If the unlocked staff member lacks it, Flex prompts for manager approval automatically; you don't write the check.

### Handlers

`value_handler`, `badge_handler` and `function` clicks name keys of `handlers` in `src/app.ts`:

```ts
import { host } from "@use-stall/extensions/host";

const { db, session } = host;

const app: StallExtension = {
  pages,
  lookup: LOOK_UP,
  handlers: {
    mine: () => db.orders.where("staff_id").equals(session.user()?.id ?? "").count(),
    fresh: ({ seen }) => db.orders.where("created_at").above(seen).count(),
  },
};
```

- Each handler receives `{ seen }`: an ISO timestamp of when the extension was last opened, or `""` if never.
- Value and badge handlers return a number; click handlers return nothing. They may be async.
- Handlers run with the extension's host and scopes. Flex re-runs handlers that read `db` when those tables change, and on unlock or staff change.
- Slow or failing handlers show `--` and never break the home screen.

The compliance check fails when a referenced handler, page or icon doesn't exist.

## Host API

`import { host } from "@use-stall/extensions/host"`. Types come from `@use-stall/extensions`. Calls are checked against the `scopes` in `src/extension.json`.

- `db.<table>`: read-only Dexie tables, plus `useLiveQuery`.
- `customers`, `orders`, `fulfillments`: `get/create/update/delete` through the offline outbox (needs `<scope>:write`). `payments` is `get` only.
- `pay({ order_id, amount, currency, note, done })`: opens Flex's payment screen (needs `payments:write`). Extensions never charge or record payments themselves.
- `fulfillments.quote(input)`: delivery quotes (online).
- `taxes.calculate({ lines, fulfillment_cost })`: line and order totals with the device location's tax rates.
- `store.collection(name)`: private, device-local storage (`get/put/bulkPut/delete/clear/toArray/where/count`), live under `useLiveQuery`. 5 MB and 10,000 rows per extension.
- `scan()`: opens the camera scanner and resolves the code. `scan.on(fn)`: codes from hardware scanners; call the returned function to stop.
- `endpoints.<key>.get/post/put/patch/delete(path, { query, body })`: call your own backend. See Endpoints.
- `refunds.quote/create`, `reports.orders/payments`, `offline_id()`.
- `session`:
  - `user()`: the unlocked staff member (`id`, `fullname`, `email`, `role`, `locations`) or `null`.
  - `location()`, `device()`, `currency()`, `rates()`.
- `can(module, action)`: resolves `true` if the unlocked staff member's role allows it, e.g. `await can("refunds", "create")`. Use it to hide or disable UI; never read raw permission maps.

## Endpoints

Extensions can't use `fetch`. Declare your backend in `src/extension.json` and Flex calls it through the Stall proxy:

```json
"endpoints": {
  "rates": {
    "url": "https://api.myextension.com",
    "paths": [
      { "method": "GET", "path": "/rates/:id", "schema": { "response": { "$ref": "./schemas/rate.json" } } },
      { "method": "POST", "path": "/rates", "schema": { "body": { "$ref": "./schemas/rate-input.json" } } }
    ]
  }
}
```

- `url` is a public `https` url. `path` uses `:name` for parameters.
- `schema` takes JSON Schemas (inline or `$ref` to `src/schemas/*.json`) for `params`, `query`, `body` and `response`. `POST`/`PUT`/`PATCH` need a `body`. Schemas must be closed: objects set `additionalProperties: false`, strings `maxLength`, arrays `maxItems`.
- The proxy rejects anything undeclared or off-schema, never follows redirects, and only returns JSON or plain text.
- Your backend receives `X-Stall-Context`, a JWT (60s, `aud` = your extension id) with `org`, `location`, `device`, `staff`, `approved_by`, `method` and `path`. Verify it against `https://proxy.usestall.com/.well-known/jwks.json`.
- Calls are online only and reject with `code: "offline"`. Cache what you need in `store`.
- The sandbox doesn't call endpoints yet.

### Types

`src/endpoints.gen.d.ts` is generated from the schemas, and you commit it. Never edit it by hand.

- **Schema files:** each `$ref` file becomes a named type (`schemas/rate.json` → `Rate`), and each `$defs` entry gets its own type.
- **Inline schemas:** these are named after the call, e.g. `RatesGetRatesIdQuery`.
- **Calls:** `endpoints` is typed from the manifest:
  - Undeclared keys, methods and paths are type errors.
  - `:name` params become `${string}`, or a union when the params schema gives an `enum`.
  - `body` is required on writes. `query` is required when its schema has `required` keys.
  - The promise resolves to the `response` type, or `unknown` when there isn't one.
- **CI:** compliance fails when the committed file doesn't match the manifest.

```ts
import { host } from "@use-stall/extensions/host";
import type { Rate } from "@/endpoints.gen";

const rate: Rate = await host.endpoints.rates.get(`/rates/${id}`);
```

## Before Publishing

1. Update `src/extension.json` (`id`, `name`, `description`, `entrypoint`, `scopes`, `widgets`, `endpoints`). `system` is a reserved id.
2. Update `package.json` (`name`, `version`). The version must match `src/extension.json` and be new; deploy rejects existing versions.
3. Adjust lookup routes in `src/look-up.ts` to match your extension `id`.
4. Run `bun run check`.
