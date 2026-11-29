import { plugin } from "bun";
import { join, resolve } from "path";

const stub = () => undefined;
const writer = { get: stub, create: stub, update: stub, delete: stub };

const host = {
  db: {},
  useLiveQuery: stub,
  offline_id: () => "",
  extension: () => ({ id: "", scopes: [] }),
  customers: writer,
  orders: writer,
  payments: writer,
  fulfillments: writer,
  refunds: { quote: stub, create: stub },
  register: { active: stub, record: stub },
  reports: { orders: stub, payments: stub },
  session: {
    user: () => null,
    location: () => null,
    device: () => null,
    currency: () => "",
    rates: () => ({}),
  },
  can: async () => false,
};

plugin({
  name: "stall-host",
  setup(build) {
    build.module("@use-stall/host", () => ({ exports: host, loader: "object" }));
  },
});

const root = resolve(process.argv[2] ?? ".");
const { default: app } = await import(join(root, "src/app.ts"));

console.log(
  JSON.stringify({
    pages: (app?.pages ?? []).map((page: { id: string }) => page.id),
    handlers: Object.keys(app?.handlers ?? {}),
  }),
);
