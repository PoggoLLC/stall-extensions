declare module "*.svg" {
  const src: string;
  export default src;
}

declare module "@use-stall/host" {
  type Row = Record<string, any>;
  type Writer<T = Row> = {
    get: (id: string) => Promise<T | undefined>;
    create: (row: T) => Promise<T>;
    update: (id: string, patch: Partial<T>) => Promise<T>;
    delete: (id: string) => Promise<void>;
  };

  interface Collection<T = Row> {
    toArray: () => Promise<T[]>;
    first: () => Promise<T | undefined>;
    last: () => Promise<T | undefined>;
    count: () => Promise<number>;
    filter: (fn: (row: T) => boolean) => Collection<T>;
    and: (fn: (row: T) => boolean) => Collection<T>;
    limit: (count: number) => Collection<T>;
    offset: (count: number) => Collection<T>;
    reverse: () => Collection<T>;
    sortBy: (key: string) => Promise<T[]>;
    primaryKeys: () => Promise<string[]>;
  }
  interface Where<T = Row> {
    equals: (value: unknown) => Collection<T>;
    anyOf: (values: unknown[]) => Collection<T>;
    noneOf: (values: unknown[]) => Collection<T>;
    above: (value: unknown) => Collection<T>;
    below: (value: unknown) => Collection<T>;
    between: (lower: unknown, upper: unknown) => Collection<T>;
    startsWith: (prefix: string) => Collection<T>;
    startsWithIgnoreCase: (prefix: string) => Collection<T>;
  }
  interface ReadTable<T = Row> extends Collection<T> {
    get: (id: string) => Promise<T | undefined>;
    bulkGet: (ids: string[]) => Promise<(T | undefined)[]>;
    where: (index: string | Row) => Where<T> & Collection<T>;
    orderBy: (index: string) => Collection<T>;
    toCollection: () => Collection<T>;
  }

  type Table =
    | "catalog"
    | "products"
    | "variants"
    | "categories"
    | "collections"
    | "inventory_levels"
    | "customers"
    | "orders"
    | "parked_orders"
    | "refunds"
    | "payments"
    | "payment_methods"
    | "fulfillments"
    | "fulfillment_methods"
    | "tax_classes"
    | "tax_rates"
    | "register_sessions"
    | "register_transactions"
    | "locations";

  export const db: Record<Table, ReadTable>;
  export function useLiveQuery<T>(query: () => Promise<T> | T, deps?: unknown[]): T | undefined;
  export function useLiveQuery<T, D>(query: () => Promise<T> | T, deps: unknown[], initial: D): T | D;
  export const offline_id: () => string;
  export const extension: () => { id: string; scopes: string[] };
  export const customers: Writer;
  export const orders: Writer;
  export const payments: Writer;
  export const fulfillments: Writer;
  type RefundInput = {
    order_id: string;
    refund_type: "amount" | "line_items";
    reason: string;
    amount?: number;
    line_items?: { id: string; quantity: number; restock: boolean }[];
    allocations?: { payment_id: string; amount: number; tender_id: string }[];
  };
  type RefundQuote = {
    currency: string;
    paid: number;
    refunded: number;
    refundable: number;
    amount: number;
    lines: {
      id: string;
      name: string;
      ordered: number;
      refunded: number;
      available: number;
      unit: number;
      quantity: number;
      total: number;
      restock: boolean;
    }[];
    allocations: {
      payment_id: string;
      name: string;
      logo: string;
      currency: string;
      route: "provider" | "manual";
      tender_id: string;
      amount: number;
      value: number;
      refundable: number;
    }[];
    tenders: { id: string; title: string; logo: string }[];
    issues: string[];
  };
  export const refunds: {
    quote: (input: RefundInput) => Promise<RefundQuote>;
    create: (input: RefundInput) => Promise<Row>;
  };
  export const register: {
    active: () => Promise<Row | null>;
    record: (input: {
      type: "sale" | "refund" | "pay_in" | "pay_out";
      amount: number;
      cash: boolean;
      payment_method_id: string;
      payment_method_name: string;
      payment_id: string;
      order_id: string;
      note: string;
    }) => Promise<Row>;
  };
  export const reports: {
    orders: (query?: Record<string, string>) => Promise<unknown>;
    payments: (query?: Record<string, string>) => Promise<unknown>;
  };
  export const session: {
    user: () => { id: string; fullname: string; email: string; role: string; locations: string[] } | null;
    location: () => Row | null;
    device: () => { id: string; name: string; locations: string[] } | null;
    currency: () => string;
    rates: () => Record<string, number>;
  };
  export const can: (module: string, action: "create" | "read" | "update" | "delete") => Promise<boolean>;
}
