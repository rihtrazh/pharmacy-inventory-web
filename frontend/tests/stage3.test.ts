import { it, expect, vi, afterEach } from "vitest";
import { productSchema } from "@/shared/api/schemas";
import { receiptSchema, cashDetailSchema } from "@/shared/api/stage3";
import { moment } from "@/shared/lib/format";
import { initialLines, checks, pointDay } from "@/features/receipts/model";
import { returnChoices, remainingFor } from "@/features/cash/model";
import { safeFilename, download } from "@/shared/api/client";
import { money } from "@/features/printing/schemas";
const doc = receiptSchema.parse({
  id: 1,
  kind: "receipt",
  status: "draft",
  invoice_number: "001",
  invoice_date: "2026-12-01",
  base_document_id: null,
  revision: 2,
  supplier_id: 1,
  created_by: 1,
  created_at: "2026-12-01T10:00:00Z",
  posted_by: null,
  posted_at: null,
  cancelled_by: null,
  cancelled_at: null,
  cancel_reason: null,
  exchange: null,
  notification: null,
  lines: [
    {
      id: 2,
      number: 1,
      product_id: 1,
      source_name: "Товар",
      manufacturer: "Мастерская",
      declared: 2,
      presented: 2,
      accepted: 2,
      reason: null,
      external_code: "0001",
      unit_price: "100.0000",
      invoice_series: null,
      invoice_marking: null,
      missing_sgtins: [],
      lots: [
        { id: 70, accepted: 1, series: null },
        { id: 71, accepted: 1, series: null },
      ],
      scans: [
        {
          raw: "]d2010460123456789321a000000000001\u001d91abcd",
          sgtin: "04601234567893a000000000001",
          result: "accepted",
          reason: null,
          lot_id: 71,
        },
      ],
    },
  ],
});
afterEach(() => vi.restoreAllMocks());
it("использует московскую полночь для времени и дня приёмки", () => {
  vi.useFakeTimers();
  try {
    vi.setSystemTime(new Date("2026-10-31T20:59:59Z"));
    expect(pointDay()).toBe("2026-10-31");
    expect(moment("2026-10-31T20:59:59Z")).toContain("23:59");
    vi.advanceTimersByTime(1000);
    expect(pointDay()).toBe("2026-11-01");
  } finally {
    vi.useRealTimers();
  }
});
it("привязывает lot_id к стабильному ключу и пересчитывает индекс без изменения raw", () => {
  const lines = initialLines(doc);
  lines[0].lots.reverse();
  const body = checks(doc, lines);
  expect(body.lines[0].scans[0].lot_index).toBe(0);
  expect(body.lines[0].scans[0].raw).toBe(doc.lines[0].scans[0].raw);
  expect(body.revision).toBe(2);
});
it("удалённая партия требует перераспределения", () => {
  const lines = initialLines(doc);
  lines[0].lots.shift();
  lines[0].lots[0].key = "replacement";
  lines[0].lots[0].accepted = "2";
  expect(() => checks(doc, lines)).toThrow("распределите скан");
});
it("пустой факт не превращается в ноль и ноль отправляет пустые партии", () => {
  const lines = initialLines(doc);
  lines[0].presented = "";
  expect(() => checks(doc, lines)).toThrow();
  lines[0].presented = "0";
  lines[0].accepted = "0";
  lines[0].reason = "Не доставлено";
  lines[0].scans = [];
  expect(checks(doc, lines).lines[0].lots).toEqual([]);
});
it("полное совпадение не отправляет старую причину", () => {
  const lines = initialLines(doc);
  lines[0].reason = "старое";
  expect(checks(doc, lines).lines[0].reason).toBeNull();
});
function event(two = false) {
  return cashDetailSchema.parse({
    id: 1,
    external_id: "return",
    type: "PAYBACK",
    sale_id: "sale",
    received_at: "2026-12-01T10:00:00Z",
    status: "review",
    reason: null,
    problem_line: null,
    document_id: null,
    source: "evotor_simulator",
    retried_by: null,
    retried_at: null,
    payload: {
      id: "return",
      type: "PAYBACK",
      occurred_at: "2026-12-01T10:00:00Z",
      sale_id: "sale",
      lines: Array.from({ length: two ? 2 : 1 }, () => ({
        product_code: "0001",
        quantity: 2,
      })),
    },
    return_options: Array.from({ length: two ? 2 : 1 }, (_, i) => ({
      line: i + 1,
      product_id: 1,
      sale_document_id: 1,
      candidates: [
        {
          sale_line_id: 20,
          lot_id: 30,
          series: null,
          expiry: null,
          receipt_id: 1,
          sold: 3,
          returned: 0,
          remaining: 3,
        },
        {
          sale_line_id: 20,
          lot_id: 31,
          series: null,
          expiry: null,
          receipt_id: 2,
          sold: 2,
          returned: 0,
          remaining: 2,
        },
      ],
    })),
  });
}
it("возврат требует полного распределения и основания, нули не отправляет", () => {
  expect(() =>
    returnChoices(event(), { "1:20:30": "1" }, { 1: "Основание" }),
  ).toThrow("всё количество");
  expect(() => returnChoices(event(), { "1:20:30": "2" }, {})).toThrow(
    "основание",
  );
  expect(
    returnChoices(
      event(),
      { "1:20:30": "2", "1:20:31": "0" },
      { 1: "Основание" },
    )[0].allocations,
  ).toEqual([{ sale_line_id: 20, lot_id: 30, quantity: 2 }]);
});
it("две строки возврата делят общий остаток пары продажи и партии", () => {
  expect(() =>
    returnChoices(
      event(true),
      { "1:20:30": "2", "2:20:30": "2" },
      { 1: "A", 2: "B" },
    ),
  ).toThrow("общий остаток");
});
it("денежные строки сохраняют точность, имя CSV не содержит пути", () => {
  expect(money("9007199254740993.01")).toBe("9 007 199 254 740 993,01");
  expect(money("100.1234", 4)).toBe("100,1234");
  expect(
    safeFilename(
      "attachment; filename*=UTF-8''%D1%80%D0%B5%D0%B5%D1%81%D1%82%D1%80.csv",
      "x.csv",
    ),
  ).toBe("реестр.csv");
  expect(
    safeFilename('attachment; filename="../../evil.csv"', "x.csv"),
  ).not.toMatch(/[\\/]/);
});
it("JSON ошибка выгрузки не становится CSV", async () => {
  vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(JSON.stringify({ code: "forbidden", message: "Нет прав" }), {
      status: 403,
    }),
  );
  await expect(
    download("/reports/accounting.csv", "x.csv"),
  ).rejects.toMatchObject({ status: 403, code: "forbidden" });
});

const marked = new Map([
  [
    1,
    productSchema.parse({
      id: 1,
      name: "Товар",
      form: null,
      dosage: null,
      packaging: "1",
      manufacturer: "Мастерская",
      gtin: "04601234567893",
      tracking: "medicine",
      marked: true,
      target_stock: 40,
      archived: false,
    }),
  ],
]);
it("две физические пачки с одинаковым кодом отклоняются обе", () => {
  const lines = initialLines(doc);
  const l = lines[0];
  l.lots = l.lots.map((p) => ({ ...p, number: "A", expiry: "2099-12-31" }));
  l.scans.push({ ...l.scans[0], key: "second" });
  expect(() => checks(doc, lines, marked)).toThrow("обе физические");
  l.accepted = "0";
  l.reason = "Дубликаты";
  l.scans = l.scans.map((s) => ({
    ...s,
    result: "rejected",
    reason: "Дубликат",
  }));
  expect(checks(doc, lines, marked).lines[0].lots).toEqual([]);
});
it("просроченная партия не сохраняется и повтор не может быть первым чтением", () => {
  const lines = initialLines(doc);
  const l = lines[0];
  l.accepted = "1";
  l.presented = "1";
  l.reason = "Недостача";
  l.lots = [{ ...l.lots[1], number: "A", expiry: "2000-01-01" }];
  expect(() => checks(doc, lines, marked)).toThrow("неистёкший");
  l.lots[0].expiry = "2099-12-31";
  l.scans.unshift({ ...l.scans[0], key: "repeat", result: "repeat" });
  expect(() => checks(doc, lines, marked)).toThrow("после чтения");
  l.scans.reverse();
  expect(checks(doc, lines, marked).lines[0].scans).toHaveLength(2);
});
it("доступный остаток формы учитывает другие строки той же партии", () => {
  expect(
    remainingFor({ sale_line_id: 20, lot_id: 30, remaining: 3 }, 2, {
      "1:20:30": "2",
      "2:20:30": "1",
    }),
  ).toBe(1);
});
