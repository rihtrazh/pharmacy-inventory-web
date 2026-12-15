import { integer } from "@/shared/lib/format";
import type { FullDocument } from "@/shared/api/stage4";
export type CountInput = {
  quantity: string;
  codes: string[];
  reason: string;
  raw: string;
};
export const countInput = (
  line: FullDocument["lines"][number],
): CountInput => ({
  quantity: line.actual_quantity === null ? "" : String(line.actual_quantity),
  codes: line.scans.filter((s) => s.result === "observed").map((s) => s.raw),
  reason: line.reason ?? "",
  raw: "",
});
export function codeIdentity(raw: string) {
  return /^\d{14}[a-zA-Z0-9]{13}$/.test(raw)
    ? raw
    : (raw
        .match(/^(?:\]d2)?01([0-9]{14})21([a-zA-Z0-9]{13})(?:\u001d.*)?$/)
        ?.slice(1)
        .join("") ?? raw);
}
export function countBody(
  revision: number,
  line: FullDocument["lines"][number],
  input: CountInput,
  marked: boolean,
) {
  const quantity = integer(input.quantity, true);
  if (input.raw)
    throw Error(
      "Добавьте введённый код клавишей Enter или очистите поле сканера.",
    );
  if (quantity === null && input.codes.length)
    throw Error("При пустом факте список кодов должен быть пуст.");
  if (marked && input.codes.length !== (quantity ?? 0))
    throw Error("Количество должно совпадать с числом наблюдаемых пачек.");
  if (!marked && input.codes.length)
    throw Error("У немаркированного товара список кодов пуст.");
  const codes = input.codes.map(codeIdentity);
  if (new Set(codes).size !== codes.length)
    throw Error("Одна пачка отсканирована повторно. Удалите повторное чтение.");
  const expected = line.scans
    .filter((s) => s.result === "expected")
    .map((s) => s.sgtin);
  const changed =
    quantity !== line.expected_quantity ||
    (marked &&
      (codes.length !== expected.length ||
        codes.some((c) => !expected.includes(c))));
  if (quantity !== null && changed && !input.reason.trim())
    throw Error("Укажите причину расхождения количества или состава пачек.");
  return {
    revision,
    quantity,
    codes: input.codes,
    reason: quantity !== null && changed ? input.reason : null,
  };
}
