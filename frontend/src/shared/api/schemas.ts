import { z } from "zod";
const id = z.number().int().positive();
const text = z.string();
const nullable = text.nullable();
const timestamp = z.iso.datetime({ offset: true });
export const employeeSchema = z.object({
  id,
  login: text,
  name: text,
  role: z.enum(["manager", "pharmacist"]),
  is_active: z.boolean(),
});
export const profileSchema = employeeSchema.extend({
  permissions: z.array(
    z.enum([
      "view_warehouse",
      "replenishment",
      "manage_users",
      "manage_settings",
      "manage_catalog",
      "map_product_code",
      "operate_stock",
      "retry_check",
      "accounting_export",
    ]),
  ),
});
export type Profile = z.infer<typeof profileSchema>;
export const productSchema = z.object({
  id,
  name: text,
  form: nullable,
  dosage: nullable,
  packaging: text,
  manufacturer: text,
  gtin: nullable,
  tracking: z.enum(["plain", "expiry", "series_expiry", "medicine"]),
  marked: z.boolean(),
  target_stock: z.number().int().nonnegative().nullable(),
  archived: z.boolean(),
});
export const supplierSchema = z.object({
  id,
  name: text,
  inn: text,
  mdlp_sender_id: nullable,
  archived: z.boolean(),
});
export const settingsSchema = z.object({
  mdlp_recipient_id: nullable,
  expiry_warning_days: z.number().int().nonnegative(),
});
export const balanceSchema = z.object({
  product_id: id,
  name: text,
  on_hand: z.number().int(),
  available: z.number().int().nullable(),
  scope_zone: z.enum(["main", "quarantine"]).nullable(),
  as_of: timestamp.nullable(),
});
export const documentSchema = z.object({
  id,
  kind: z.enum([
    "receipt",
    "discrepancy",
    "sale",
    "customer_return",
    "transfer",
    "write_off",
    "supplier_return",
    "inventory",
    "correction",
  ]),
  status: z.enum(["draft", "posted", "cancelled"]),
  invoice_number: text,
  invoice_date: z.iso.date(),
  base_document_id: id.nullable(),
  revision: id,
  supplier_id: id.nullable(),
  created_by: id.nullable(),
  created_at: timestamp,
  posted_by: id.nullable(),
  posted_at: timestamp.nullable(),
  cancelled_by: id.nullable(),
  cancelled_at: timestamp.nullable(),
  cancel_reason: nullable,
});
export const lineSchema = z.object({
  id,
  number: id,
  source_name: text,
  manufacturer: text,
  declared: z.number().int(),
  presented: z.number().int().nullable(),
  accepted: z.number().int().nullable(),
  reason: nullable,
  product_id: id.nullable(),
  lots: z.array(
    z.object({
      id,
      accepted: z.number().int(),
      series: z.object({ number: nullable, expiry: z.iso.date() }).nullable(),
    }),
  ),
});
export const detailSchema = documentSchema.extend({
  lines: z.array(lineSchema),
});
export const eventSchema = z.object({
  id,
  external_id: text,
  type: z.enum(["SELL", "PAYBACK"]),
  status: z.enum(["received", "review", "posted"]),
  reason: nullable,
  problem_line: id.nullable(),
  document_id: id.nullable(),
  received_at: timestamp,
  sale_id: nullable,
});
export const codeSchema = z.object({
  id,
  source: z.enum(["cash", "supplier"]),
  code: text,
  product_id: id,
  supplier_id: id.nullable(),
});
export type Product = z.infer<typeof productSchema>;
export type Supplier = z.infer<typeof supplierSchema>;
export type Employee = z.infer<typeof employeeSchema>;
