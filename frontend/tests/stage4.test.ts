import { it, expect } from "vitest";
import {
  addPosition,
  disposal,
  signed,
  type Selection,
} from "@/features/operations/model";
import {
  correctionBody,
  type CorrectionInput,
} from "@/features/operations/correction";
import { countBody, countInput } from "@/features/inventory/model";
import { fullDocumentSchema } from "@/shared/api/stage4";
const row: Selection = {
  lot_id: 1,
  name: "Товар",
  series: null,
  expiry: null,
  invoice: "1",
  quantity: "2",
  sgtins: [],
  receipt_id: 4,
};
it("списание использует физическую партию, нули и чужой приход отклоняются", () => {
  expect(
    disposal("write_off", "quarantine", "main", "Просрочено", "", [row])
      .lines[0].quantity,
  ).toBe(2);
  expect(() =>
    disposal("write_off", "main", "main", "x", "", [{ ...row, quantity: "0" }]),
  ).toThrow();
  expect(() =>
    disposal("supplier_return", "main", "quarantine", "x", "5", [row]),
  ).toThrow("исходному поступлению");
  expect(() => disposal("transfer", "main", "main", "x", "", [row])).toThrow(
    "различаться",
  );
});
it("пачки одной партии на разных страницах объединяются без потери выбора", () => {
  const p = {
    lot_id: 1,
    receipt_id: 4,
    invoice_number: "A",
    series_number: null,
    expiry: null,
    zone: "main" as const,
    quantity: 1,
    sgtin: "04601234567893a000000000001",
    unavailable_reasons: [],
  };
  let rows = addPosition([], p, 1, "Товар");
  rows = addPosition(
    rows,
    { ...p, sgtin: "04601234567893a000000000002" },
    1,
    "Товар",
  );
  expect(rows[0].quantity).toBe("2");
  expect(addPosition(rows, p, 1, "Товар")).toEqual(rows);
  expect(() =>
    disposal("write_off", "main", "quarantine", "x", "", [
      ...rows,
      { ...rows[0], lot_id: 2 },
    ]),
  ).toThrow("повторно");
});
it("исправление перемещения требует противоположных дельт", () => {
  const l: CorrectionInput = {
    key: "1",
    base_line_id: 1,
    lot_id: 1,
    zone: "main",
    delta: "1",
    base_movement_id: 1,
    sgtin: "",
  };
  expect(() => correctionBody("1", "Ошибка", [l], "transfer")).toThrow(
    "двум зонам",
  );
  expect(
    correctionBody(
      "1",
      "Ошибка",
      [
        l,
        {
          ...l,
          key: "2",
          zone: "quarantine",
          delta: "-1",
          base_movement_id: 2,
        },
      ],
      "transfer",
    ).lines,
  ).toHaveLength(2);
  expect(() => signed("0")).toThrow();
  expect(() => signed("1.2")).toThrow();
});
const line = fullDocumentSchema.shape.lines.element.parse({
  id: 1,
  number: 1,
  product_id: 1,
  source_name: "Товар",
  manufacturer: "Мастерская",
  external_code: null,
  unit_price: "0",
  declared: 1,
  presented: null,
  accepted: null,
  reason: null,
  lots: [],
  invoice_series: null,
  invoice_marking: null,
  missing_sgtins: [],
  count_started_at: "2026-12-11T12:00:00+03:00",
  expected_quantity: 1,
  counted_movements: 1,
  actual_quantity: null,
  lot_id: 1,
  base_line_id: null,
  count_missing_sgtins: [],
  count_extra_sgtins: [],
  scans: [
    {
      raw: "04601234567893a000000000001",
      sgtin: "04601234567893a000000000001",
      result: "expected",
      reason: null,
      lot_id: 1,
    },
  ],
});
it("инвентаризация: пустой факт отличается от нуля, ожидаемые сканы не становятся фактом", () => {
  const input = countInput(line);
  expect(input.codes).toEqual([]);
  expect(countBody(1, line, input, true).quantity).toBeNull();
  expect(() => countBody(1, line, { ...input, quantity: "0" }, true)).toThrow(
    "причину",
  );
  expect(
    countBody(1, line, { ...input, quantity: "0", reason: "Недостача" }, true)
      .quantity,
  ).toBe(0);
});
it("замена кода при том же количестве требует объяснения", () => {
  const input = {
    quantity: "1",
    codes: ["04601234567893a000000000002"],
    reason: "",
    raw: "",
  };
  expect(() => countBody(1, line, input, true)).toThrow("состава");
  expect(countBody(1, line, { ...input, reason: "Подмена" }, true).reason).toBe(
    "Подмена",
  );
});
it("дубли канонического кода и raw с ASCII 29 не проходят как разные пачки", () => {
  const input = {
    quantity: "2",
    codes: [
      "04601234567893a000000000001",
      "]d2010460123456789321a000000000001\u001d91abcd",
    ],
    reason: "Проверка",
    raw: "",
  };
  expect(() => countBody(1, line, input, true)).toThrow("повторно");
  expect(() =>
    countBody(1, line, { ...input, raw: "новый код" }, true),
  ).toThrow("Enter");
});
