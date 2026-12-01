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
bun run test
bun run dev
bun run build
bun run types
```

`dev` and `build` run `bun test` first to validate extension contract compliance. `types` regenerates `src/endpoints.gen.d.ts`; `dev` and `build` also run it.

## Architecture

- `src/extension.json`: Extension metadata, entrypoint, scopes and widgets.
- `src/app.ts`: Main extension contract (`pages`, `lookup` and `handlers`).
- `src/look-up.ts`: Lookup group definitions and inline actions.
- `src/ui.tsx`: Exposed page component registry for runtime loading.
- `src/utils.ts`: Shared utility helpers.
- `stall.build.ts`: Build pipeline (single bundled output).
- `stall.config.ts`: Dev watcher + local serve/build entry.
- `stall.types.ts`: Generates `src/endpoints.gen.d.ts` from the endpoint schemas.
- `store.test.ts`: Standard architecture tests (Bun test runner).

## Shared Modules

For optimization, we have shared modules that allow us to minimize the bundle size of your extension. We recommend using these libraries/packages, including React. Packages are already added as peer dependencies and in the build file. A large bundle size might result in your extension being rejected.

- sonner
- framer-motion
- @use-stall/host
- @use-stall/icons
- @use-stall/ui
- @use-stall/types
- react-router-dom
- zustand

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
import { db, session } from "@use-stall/host";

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

Import from `@use-stall/host` (typed in `src/globals.d.ts`). Calls are checked against the `scopes` in `src/extension.json`.

- `db.<table>`: read-only Dexie tables, plus `useLiveQuery`.
- `customers`, `orders`, `payments`, `fulfillments`: `get/create/update/delete` through the offline outbox (needs `<scope>:write`).
- `payments.charge/verify/otp`: take payments with the device's methods (`db.payment_methods`). Cash and manual payments work offline; others charge online.
- `fulfillments.quote(input)`: delivery quotes (online).
- `taxes.calculate({ lines, fulfillment_cost })`: line and order totals with the device location's tax rates.
- `store.collection(name)`: private, device-local storage (`get/put/bulkPut/delete/clear/toArray/where/count`), live under `useLiveQuery`. 5 MB and 10,000 rows per extension.
- `scan()`: opens the camera scanner and resolves the code. `scan.on(fn)`: codes from hardware scanners; call the returned function to stop.
- `endpoints.<key>.get/post/put/patch/delete(path, { query, body })`: call your own backend. See Endpoints.
- `refunds.quote/create`, `register.active/record`, `reports.orders/payments`, `offline_id()`.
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
- In `bun run dev`, `http://localhost` urls are called directly with an unsigned context.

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
import { endpoints } from "@use-stall/host";
import type { Rate } from "@/endpoints.gen";

const rate: Rate = await endpoints.rates.get(`/rates/${id}`);
```

## Before Publishing

1. Update `src/extension.json` (`id`, `name`, `description`, `entrypoint`, `scopes`, `widgets`, `endpoints`). `system` is a reserved id.
2. Update `package.json` (`name`, `version`). The version must match `src/extension.json` and be new; deploy rejects existing versions.
3. Adjust lookup routes in `src/look-up.ts` to match your extension `id`.
4. Run `bun run build` and verify `dist/index.js` is generated.
