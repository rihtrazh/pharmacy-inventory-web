import { z } from "zod";
import {
  id,
  date,
  timestamp,
  decimal,
  scanSchema,
  notificationSchema,
} from "@/shared/api/stage3";
const common = { document_id: id, posted_at: timestamp, author: z.string() };
const invoice = {
  ...common,
  invoice_number: z.string(),
  invoice_date: date,
  supplier: z.string(),
};
export const receiptPrint = z.object({
  ...invoice,
  lines: z.array(
    z.object({
      name: z.string(),
      packaging: z.string(),
      series: z
        .object({ number: z.string().nullable(), expiry: date })
        .nullable(),
      accepted: z.number().int(),
      unit_price: decimal,
      amount: decimal,
    }),
  ),
  total: decimal,
});
export const discrepancyPrint = z.object({
  ...invoice,
  base_document_id: id,
  notification: notificationSchema.nullable(),
  lines: z.array(
    z.object({
      base_line_id: id,
      source_name: z.string(),
      external_code: z.string().nullable(),
      declared: z.number().int(),
      presented: z.number().int(),
      accepted: z.number().int(),
      reason: z.string(),
      scans: z.array(scanSchema),
      missing_sgtins: z.array(z.string()),
    }),
  ),
});
export const operationPrint = z.object({
  ...common,
  kind: z.enum([
    "sale",
    "customer_return",
    "transfer",
    "write_off",
    "supplier_return",
    "correction",
  ]),
  base_document_id: id.nullable(),
  reason: z.string().nullable(),
  total: decimal,
  amounts: z.array(
    z.object({
      line_id: id,
      lot_id: id,
      zone: z.enum(["main", "quarantine"]),
      unit_price: decimal,
      quantity: z.number().int(),
      amount: decimal,
    }),
  ),
  lines: z.array(
    z.object({
      line_id: id,
      lot_id: id,
      name: z.string(),
      packaging: z.string(),
      series: z.string().nullable(),
      expiry: date.nullable(),
      supplier: z.string(),
      quantity: z.number().int(),
      zone: z.enum(["main", "quarantine"]),
      pack_id: id.nullable(),
      receipt_id: id,
      unit_price: decimal,
      reason: z.string().nullable(),
    }),
  ),
});
export const inventoryPrint = z.object({
  ...common,
  kind: z.literal("inventory"),
  zone: z.enum(["main", "quarantine"]),
  correction_id: id.nullable(),
  lines: z.array(
    z.object({
      line_id: id,
      lot_id: id,
      name: z.string(),
      expected: z.number().int(),
      actual: z.number().int(),
      started_at: timestamp,
      reason: z.string().nullable(),
      codes: z.array(
        z.object({
          result: z.string(),
          sgtin: z.string().nullable(),
          raw: z.string(),
        }),
      ),
    }),
  ),
});
export const printSchema = z.union([
  receiptPrint,
  discrepancyPrint,
  operationPrint,
  inventoryPrint,
]);
// Decimal strings are never converted to binary floating point.
export function money(value: string, scale = 2) {
  const [whole, fraction = ""] = value.split(".");
  return (
    whole.replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0") +
    "," +
    fraction.padEnd(scale, "0")
  );
}
