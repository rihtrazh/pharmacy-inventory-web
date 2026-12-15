import { z } from "zod";
import { api } from "@/shared/api/client";
import { documentSchema } from "@/shared/api/schemas";
import { fullDocumentSchema } from "@/shared/api/stage4";
export type Origin = {
  lot_id: number;
  product_id: number;
  name: string;
  series: string | null;
  expiry: string | null;
  receipt_id: number;
  invoice: string;
};
// The current contract has no standalone lot endpoint. Posted receipts retain depleted lots.
export async function lotOrigins(ids: number[], signal?: AbortSignal) {
  const wanted = new Set(ids);
  const result: Origin[] = [];
  if (!wanted.size) return result;
  for (let offset = 0; ; offset += 100) {
    const docs = await api(
      `/documents?kind=receipt&status=posted&limit=100&offset=${offset}`,
      z.array(documentSchema),
      { signal },
    );
    for (const item of docs) {
      const doc = await api(`/documents/${item.id}`, fullDocumentSchema, {
        signal,
      });
      for (const line of doc.lines)
        for (const lot of line.lots)
          if (wanted.has(lot.id)) {
            result.push({
              lot_id: lot.id,
              product_id: line.product_id!,
              name: line.source_name,
              series: lot.series?.number ?? null,
              expiry: lot.series?.expiry ?? null,
              receipt_id: doc.id,
              invoice: doc.invoice_number,
            });
            wanted.delete(lot.id);
          }
      if (!wanted.size) return result;
    }
    if (docs.length < 100) return result;
  }
}
