import { integer } from "@/shared/lib/format";
import type { Position } from "@/shared/api/stage4";
export type Selection = {
  lot_id: number;
  product_id?: number;
  name: string;
  series: string | null;
  expiry: string | null;
  receipt_id?: number;
  invoice: string;
  quantity: string;
  sgtins: string[];
};
export function addPosition(
  rows: Selection[],
  p: Position,
  product: number,
  name: string,
): Selection[] {
  const existing = rows.find((r) => r.lot_id === p.lot_id);
  if (existing) {
    if (!p.sgtin || existing.sgtins.includes(p.sgtin)) return rows;
    return rows.map((r) =>
      r === existing
        ? {
            ...r,
            sgtins: [...r.sgtins, p.sgtin!],
            quantity: String(r.sgtins.length + 1),
          }
        : r,
    );
  }
  return [
    ...rows,
    {
      lot_id: p.lot_id,
      product_id: product,
      name,
      series: p.series_number,
      expiry: p.expiry,
      receipt_id: p.receipt_id,
      invoice: p.invoice_number,
      quantity: "1",
      sgtins: p.sgtin ? [p.sgtin] : [],
    },
  ];
}
export function disposal(
  kind: string,
  from_zone: string,
  to_zone: string,
  reason: string,
  receipt: string,
  rows: Selection[],
) {
  if (!reason.trim()) throw Error("Укажите основание операции.");
  if (!rows.length) throw Error("Выберите хотя бы одну партию.");
  if (kind === "transfer" && from_zone === to_zone)
    throw Error("Зоны должны различаться.");
  if (kind === "supplier_return" && !receipt)
    throw Error("Выберите исходное поступление.");
  const codes = new Set<string>();
  return {
    from_zone,
    ...(kind === "transfer" ? { to_zone } : {}),
    ...(kind === "supplier_return" ? { receipt_id: Number(receipt) } : {}),
    reason,
    lines: rows.map((r) => {
      const quantity = integer(r.quantity)!;
      if (quantity <= 0) throw Error("Количество должно быть больше нуля.");
      if (r.sgtins.length && r.sgtins.length !== quantity)
        throw Error("Количество должно совпадать с числом выбранных пачек.");
      for (const code of r.sgtins) {
        if (codes.has(code)) throw Error("Код пачки выбран повторно.");
        codes.add(code);
      }
      if (
        kind === "supplier_return" &&
        r.receipt_id &&
        String(r.receipt_id) !== receipt
      )
        throw Error("Все партии должны принадлежать исходному поступлению.");
      return { lot_id: r.lot_id, quantity, sgtins: r.sgtins };
    }),
  };
}
export function signed(value: string) {
  if (
    !/^-?\d+$/.test(value) ||
    !Number(value) ||
    Math.abs(Number(value)) > 2147483647
  )
    throw Error("Введите ненулевую целую разницу со знаком.");
  return Number(value);
}
