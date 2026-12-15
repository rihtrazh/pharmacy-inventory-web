import type { CashDetail } from "@/shared/api/stage3";
import { integer } from "@/shared/lib/format";
export type Distribution = Record<string, string>;
export const allocationKey = (line: number, sale: number, lot: number) =>
  `${line}:${sale}:${lot}`;
export function returnChoices(
  event: CashDetail,
  values: Distribution,
  reasons: Record<number, string>,
) {
  const used = new Map<string, number>();
  return event.return_options.map((option) => {
    const allocations = option.candidates.flatMap((c) => {
      const quantity = integer(
        values[allocationKey(option.line, c.sale_line_id, c.lot_id)] || "0",
      )!;
      const pair = `${c.sale_line_id}:${c.lot_id}`;
      used.set(pair, (used.get(pair) ?? 0) + quantity);
      if (used.get(pair)! > c.remaining)
        throw Error(
          `Строка ${option.line}: превышен общий остаток партии ${c.lot_id}.`,
        );
      return quantity
        ? [{ sale_line_id: c.sale_line_id, lot_id: c.lot_id, quantity }]
        : [];
    });
    if (
      allocations.reduce((n, a) => n + a.quantity, 0) !==
      event.payload.lines[option.line - 1]?.quantity
    )
      throw Error(
        `Строка ${option.line}: распределите всё количество возврата.`,
      );
    if (!reasons[option.line]?.trim())
      throw Error(`Строка ${option.line}: укажите основание выбора партий.`);
    return { line: option.line, reason: reasons[option.line], allocations };
  });
}

export function remainingFor(
  candidate: { sale_line_id: number; lot_id: number; remaining: number },
  line: number,
  values: Distribution,
) {
  const others = Object.entries(values).reduce((sum, [key, value]) => {
    const [row, sale, lot] = key.split(":").map(Number);
    const quantity = Number(value);
    return row !== line &&
      sale === candidate.sale_line_id &&
      lot === candidate.lot_id &&
      Number.isInteger(quantity) &&
      quantity > 0
      ? sum + quantity
      : sum;
  }, 0);
  return Math.max(0, candidate.remaining - others);
}
