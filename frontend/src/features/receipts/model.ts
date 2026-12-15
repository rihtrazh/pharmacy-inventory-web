import { z } from "zod";
import { productSchema } from "@/shared/api/schemas";
import type { Receipt } from "@/shared/api/stage3";
import { integer, warehouseZone } from "@/shared/lib/format";
export type LotInput = {
  key: string;
  number: string;
  expiry: string;
  accepted: string;
};
export type ScanInput = {
  key: string;
  raw: string;
  result: "accepted" | "rejected" | "repeat";
  reason: string;
  lotKey: string;
};
export type LineInput = {
  id: number;
  number: number;
  product: string;
  presented: string;
  accepted: string;
  reason: string;
  lots: LotInput[];
  scans: ScanInput[];
};
export function initialLines(doc: Receipt): LineInput[] {
  return doc.lines.map((l) => ({
    id: l.id,
    number: l.number,
    product: l.product_id ? String(l.product_id) : "",
    presented: l.presented === null ? "" : String(l.presented),
    accepted: l.accepted === null ? "" : String(l.accepted),
    reason: l.reason ?? "",
    lots: l.lots.length
      ? l.lots.map((p) => ({
          key: `lot-${p.id}`,
          number: p.series?.number ?? "",
          expiry: p.series?.expiry ?? "",
          accepted: String(p.accepted),
        }))
      : (l.invoice_series ?? []).map((s, i) => ({
          key: `invoice-${i}`,
          number: s.number ?? "",
          expiry: s.expiry,
          accepted: "",
        })),
    scans: l.scans.map((s, i) => ({
      key: `scan-${i}`,
      raw: s.raw,
      result: s.result,
      reason: s.reason ?? "",
      lotKey: s.lot_id ? `lot-${s.lot_id}` : "",
    })),
  }));
}
export function pointDay() {
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: warehouseZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}
function canonical(raw: string) {
  return /^[0-9]{14}[a-zA-Z0-9]{13}$/.test(raw)
    ? raw
    : (raw
        .match(/^(?:\]d2)?01([0-9]{14})21([a-zA-Z0-9]{13})(?:\u001d.*)?$/)
        ?.slice(1)
        .join("") ?? null);
}
export function checks(
  doc: Receipt,
  lines: LineInput[],
  products: Map<number, z.infer<typeof productSchema>> = new Map(),
) {
  return {
    revision: doc.revision,
    lines: lines.map((l) => {
      const original = doc.lines.find((x) => x.id === l.id);
      if (!original) throw Error("Строка не найдена. Обновите документ.");
      if (!l.product)
        throw Error(
          `Строка ${l.number}: выберите фасовку или обновите сверку после сопоставления.`,
        );
      const product = products.get(Number(l.product));
      const presented = integer(l.presented)!;
      const accepted = integer(l.accepted)!;
      if (accepted > presented || accepted > original.declared)
        throw Error(
          `Строка ${l.number}: принято больше предъявленного или заявленного.`,
        );
      const difference =
        presented !== original.declared || accepted !== original.declared;
      if (difference && !l.reason.trim())
        throw Error(`Строка ${l.number}: укажите причину расхождения.`);
      const lots = (accepted === 0 ? [] : l.lots).map((p) => ({
        number: p.number || null,
        expiry: p.expiry || null,
        accepted: integer(p.accepted)!,
      }));
      if (
        lots.some((p) => p.accepted <= 0) ||
        (lots.length && lots.reduce((a, p) => a + p.accepted, 0) !== accepted)
      )
        throw Error(
          `Строка ${l.number}: количества партий должны быть положительными и равняться принятому.`,
        );
      if (accepted > 0 && product) {
        if (product.tracking !== "plain" && !lots.length)
          throw Error(`Строка ${l.number}: укажите партии со сроком годности.`);
        for (const lot of lots) {
          if (
            product.tracking !== "plain" &&
            (!lot.expiry || lot.expiry < pointDay())
          )
            throw Error(
              `Строка ${l.number}: укажите неистёкший срок годности.`,
            );
          if (
            ["medicine", "series_expiry"].includes(product.tracking) &&
            !lot.number?.trim()
          )
            throw Error(`Строка ${l.number}: укажите серию.`);
        }
      }
      if (product?.marked) {
        if (
          l.scans.filter((s) => s.result !== "repeat").length !== presented ||
          l.scans.filter((s) => s.result === "accepted").length !== accepted
        )
          throw Error(
            `Строка ${l.number}: количества должны совпадать с физическими наблюдениями и принятыми сканами.`,
          );
        const seen = new Set<string>();
        const physical = new Map<string, ScanInput[]>();
        for (const scan of l.scans) {
          const code = canonical(scan.raw);
          if (scan.result === "repeat") {
            if (!code || !seen.has(code))
              throw Error(
                `Строка ${l.number}: повтор возможен только после чтения этой пачки.`,
              );
          } else if (code) {
            seen.add(code);
            physical.set(code, [...(physical.get(code) ?? []), scan]);
          }
        }
        for (const scans of physical.values())
          if (scans.length > 1 && scans.some((s) => s.result !== "rejected"))
            throw Error(
              `Строка ${l.number}: обе физические пачки с одинаковым кодом должны быть отклонены.`,
            );
      }
      return {
        line_id: l.id,
        product_id: l.product ? Number(l.product) : null,
        presented,
        accepted,
        reason: difference ? l.reason : null,
        lots: accepted === 0 ? [] : lots.length ? lots : undefined,
        scans: l.scans.map((s) => {
          const index = l.lots.findIndex((p) => p.key === s.lotKey);
          if (s.result === "accepted" && index < 0)
            throw Error(`Строка ${l.number}: распределите скан по партии.`);
          if (s.result === "rejected" && !s.reason.trim())
            throw Error(
              `Строка ${l.number}: укажите причину отклонения скана.`,
            );
          return {
            raw: s.raw,
            result: s.result,
            reason: s.result === "accepted" ? null : s.reason || null,
            lot_index: s.result === "accepted" && index >= 0 ? index : null,
          };
        }),
      };
    }),
  };
}
