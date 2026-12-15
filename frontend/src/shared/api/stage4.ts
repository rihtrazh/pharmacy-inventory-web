import { z } from "zod";
import { receiptSchema, scanSchema, id, date, timestamp } from "./stage3";
export const zone = z.enum(["main", "quarantine"]);
export const positionSchema = z.object({
  lot_id: id,
  receipt_id: id,
  invoice_number: z.string(),
  series_number: z.string().nullable(),
  expiry: date.nullable(),
  zone,
  quantity: z.number().int(),
  sgtin: z.string().nullable(),
  unavailable_reasons: z.array(z.string()),
});
export const stockDetailSchema = z.object({
  product_id: id,
  name: z.string(),
  on_hand: z.number().int(),
  available: z.number().int(),
  positions: z.array(positionSchema),
});
export type Position = z.infer<typeof positionSchema>;
const countedLine = receiptSchema.shape.lines.element.extend({
  count_started_at: timestamp.nullable(),
  expected_quantity: z.number().int().nullable(),
  counted_movements: z.number().int().nullable(),
  actual_quantity: z.number().int().nullable(),
  lot_id: id.nullable(),
  base_line_id: id.nullable(),
  count_missing_sgtins: z.array(z.string()),
  count_extra_sgtins: z.array(z.string()),
  scans: z.array(
    scanSchema.extend({
      result: z.enum([
        "accepted",
        "rejected",
        "repeat",
        "expected",
        "observed",
      ]),
    }),
  ),
});
export const fullDocumentSchema = receiptSchema.extend({
  operation: z.unknown().nullable(),
  lines: z.array(countedLine),
});
export type FullDocument = z.infer<typeof fullDocumentSchema>;
export const disposalSchema = z.object({
  from_zone: zone,
  to_zone: zone.optional(),
  receipt_id: id.optional(),
  reason: z.string(),
  lines: z.array(
    z.object({ lot_id: id, quantity: id, sgtins: z.array(z.string()) }),
  ),
});
export const correctionSchema = z.object({
  base_document_id: id,
  reason: z.string(),
  lines: z.array(
    z.object({
      base_line_id: id,
      lot_id: id,
      zone,
      delta: z.number().int(),
      base_movement_id: id.nullable().optional(),
      sgtin: z.string().nullable().optional(),
    }),
  ),
});
export const inventoryOperation = z.object({
  zone,
  correction_id: id.nullable(),
});
export const expirySchema = z.object({
  as_of: date,
  lot_id: id,
  receipt_id: id,
  invoice_number: z.string(),
  invoice_date: date,
  product_id: id,
  name: z.string(),
  packaging: z.string(),
  tracking: z.string(),
  series_number: z.string().nullable(),
  expiry: date,
  zone,
  on_hand: z.number().int(),
  needs_transfer: z.boolean(),
});
export const expiryCheckSchema = z.object({
  id,
  lot_id: id,
  zone,
  checked_at: timestamp,
  checked_by: id,
  result: z.string(),
  action_document_id: id.nullable(),
});
