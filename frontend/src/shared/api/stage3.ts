import { z } from "zod";
import { documentSchema, lineSchema, eventSchema } from "./schemas";
export const id = z.number().int().positive();
export const date = z.iso.date();
export const timestamp = z.iso.datetime({ offset: true });
export const decimal = z.string().regex(/^-?\d+(\.\d+)?$/);
export const scanSchema = z.object({
  raw: z.string(),
  sgtin: z.string().nullable(),
  result: z.enum(["accepted", "rejected", "repeat"]),
  reason: z.string().nullable(),
  lot_id: id.nullable(),
});
export const notificationSchema = z.object({
  id,
  external_id: z.string(),
  receipt_id: id.nullable(),
  sgtins: z.array(z.string()),
  missing_sgtins: z.array(z.string()),
  unexpected_sgtins: z.array(z.string()),
});
export const exchangeSchema = z.object({
  source: z.literal("mdlp_simulator"),
  status: z.enum(["not_required", "ready", "waiting", "confirmed", "rejected"]),
  attempt_key: z.string().nullable(),
  diagnostic: z.string().nullable(),
  answer: z
    .object({
      result: z.enum(["confirmed", "rejected"]),
      answered_at: timestamp,
      reason: z.string().nullable(),
    })
    .nullable(),
});
export const receiptSchema = documentSchema.extend({
  lines: z.array(
    lineSchema.extend({
      external_code: z.string().nullable(),
      unit_price: decimal,
      invoice_series: z
        .array(z.object({ number: z.string().nullable(), expiry: date }))
        .nullable(),
      invoice_marking: z
        .object({
          gtin: z.string(),
          sgtins: z.array(z.string()).nullable().optional(),
        })
        .nullable(),
      scans: z.array(scanSchema),
      missing_sgtins: z.array(z.string()),
    }),
  ),
  exchange: exchangeSchema.nullable(),
  notification: notificationSchema.nullable(),
});
export type Receipt = z.infer<typeof receiptSchema>;
export const importedSchema = documentSchema.extend({ file_version: id });
export const checkSchema = z.object({
  id: z.string(),
  type: z.enum(["SELL", "PAYBACK"]),
  occurred_at: timestamp,
  sale_id: z.string().nullable().optional(),
  lines: z.array(
    z.object({
      product_code: z.string(),
      quantity: id,
      sgtins: z.array(z.string()).default([]),
    }),
  ),
});
export const cashDetailSchema = eventSchema.extend({
  source: z.literal("evotor_simulator"),
  retried_by: id.nullable(),
  retried_at: timestamp.nullable(),
  payload: checkSchema,
  return_options: z.array(
    z.object({
      line: id,
      product_id: id,
      sale_document_id: id,
      candidates: z.array(
        z.object({
          sale_line_id: id,
          lot_id: id,
          series: z.string().nullable(),
          expiry: date.nullable(),
          receipt_id: id,
          sold: z.number().int(),
          returned: z.number().int(),
          remaining: z.number().int().nonnegative(),
        }),
      ),
    }),
  ),
});
export type CashDetail = z.infer<typeof cashDetailSchema>;
export const movementSchema = z.object({
  id,
  document_id: id,
  kind: documentSchema.shape.kind,
  posted_at: timestamp,
  reason: z.string().nullable(),
  line_id: id,
  lot_id: id,
  zone: z.enum(["main", "quarantine"]),
  delta: z.number().int(),
  sgtin: z.string().nullable(),
  base_movement_id: id.nullable(),
});
export const periodSchema = z.object({
  opening: z.number().int(),
  change: z.number().int(),
  closing: z.number().int(),
  movements: z.array(movementSchema),
});
export const replenishmentSchema = z.array(
  z.object({
    product_id: id,
    name: z.string(),
    packaging: z.string(),
    target_stock: z.number().int(),
    available: z.number().int(),
    required: z.number().int(),
  }),
);
