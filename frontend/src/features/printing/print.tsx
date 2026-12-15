"use client";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Guard } from "@/features/auth/provider";
import { api } from "@/shared/api/client";
import { ErrorNotice, Rows } from "@/shared/ui/common";
import { day, moment, kinds } from "@/shared/lib/format";
import { printSchema, money } from "./schemas";
import type { z } from "zod";
export function PrintDocument({ id }: { id: string }) {
  return (
    <Guard>
      <Content id={id} />
    </Guard>
  );
}
function Content({ id }: { id: string }) {
  const query = useQuery({
    queryKey: ["print", id],
    queryFn: ({ signal }) =>
      api(`/documents/${id}/print`, printSchema, { signal }),
  });
  return (
    <>
      <div className="no-print">
        <Link href={`/documents/${id}`}>К документу</Link>

        <button disabled={!query.data} onClick={() => window.print()}>
          Печать / Сохранить PDF
        </button>
      </div>
      {query.isPending && <p role="status">Загрузка…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data && <PrintBody data={query.data} />}
    </>
  );
}
export function PrintBody({
  data: d,
  embedded = false,
}: {
  data: z.infer<typeof printSchema>;
  embedded?: boolean;
}) {
  const Heading = embedded ? "h2" : "h1";
  const title =
    "invoice_number" in d
      ? "total" in d
        ? "Поступление"
        : "Акт расхождений"
      : kinds[d.kind];
  return (
    <article className="print-document">
      <Heading>
        {title} № {d.document_id}
      </Heading>
      <p>
        Проведён: {moment(d.posted_at)}. Автор: {d.author}
      </p>
      {"invoice_number" in d && (
        <p>
          Накладная {d.invoice_number} от {day(d.invoice_date)}. Поставщик:{" "}
          {d.supplier}
        </p>
      )}
      {"base_document_id" in d && d.base_document_id && (
        <p>Основание: № {d.base_document_id}</p>
      )}
      {"invoice_number" in d ? (
        "total" in d ? (
          <>
            <Rows
              headers={[
                "Товар / фасовка",
                "Серия / срок",
                "Принято",
                "Цена, руб.",
                "Сумма, руб.",
              ]}
              rows={d.lines.map((l, i) => ({
                key: i,
                cells: [
                  `${l.name} · ${l.packaging}`,
                  `${l.series?.number ?? "—"} / ${day(l.series?.expiry ?? null)}`,
                  l.accepted,
                  money(l.unit_price, 4),
                  money(l.amount),
                ],
              }))}
            />
            <p>
              <strong>Итого: {money(d.total)} руб.</strong>
            </p>
          </>
        ) : (
          <>
            <Rows
              headers={[
                "Товар / код",
                "Заявлено",
                "Предъявлено",
                "Принято",
                "Причина",
              ]}
              rows={d.lines.map((l) => ({
                key: l.base_line_id,
                cells: [
                  `${l.source_name} · ${l.external_code ?? "—"}`,
                  l.declared,
                  l.presented,
                  l.accepted,
                  l.reason,
                ],
              }))}
            />
            {d.lines.map((l) => (
              <section key={l.base_line_id}>
                <h2>{l.source_name}: наблюдения</h2>
                <p>
                  Отсутствуют по XML: {l.missing_sgtins.join(", ") || "Нет"}
                </p>
                <Rows
                  headers={["Исходное чтение", "SGTIN", "Решение", "Причина"]}
                  rows={l.scans.map((s, i) => ({
                    key: i,
                    cells: [
                      <code key="raw">
                        {s.raw.replaceAll("\u001d", "␝") || "Не читается"}
                      </code>,
                      s.sgtin ?? "—",
                      s.result === "accepted"
                        ? "Принято"
                        : s.result === "repeat"
                          ? "Повтор чтения"
                          : "Отклонено",
                      s.reason ?? "—",
                    ],
                  }))}
                />
              </section>
            ))}
            {d.notification && (
              <p>
                601 {d.notification.external_id}. Не предъявлены:{" "}
                {d.notification.missing_sgtins.join(", ") || "Нет"}.
                Посторонние:{" "}
                {d.notification.unexpected_sgtins.join(", ") || "Нет"}.
              </p>
            )}
          </>
        )
      ) : d.kind === "inventory" ? (
        <>
          <p>
            Зона: {d.zone === "main" ? "Основная" : "Карантин"}. Исправление:{" "}
            {d.correction_id ? `№ ${d.correction_id}` : "Не требуется"}
          </p>
          <Rows
            headers={[
              "Товар / партия",
              "Ожидалось",
              "Факт",
              "Начало подсчёта",
              "Коды / причина",
            ]}
            rows={d.lines.map((l) => ({
              key: l.line_id,
              cells: [
                `${l.name} · № ${l.lot_id}`,
                l.expected,
                l.actual,
                moment(l.started_at),
                `${l.codes.map((c) => `${c.sgtin ?? c.raw}: ${c.result === "expected" ? "Ожидалось" : c.result === "observed" ? "Обнаружено" : c.result}`).join("; ")} ${l.reason ?? ""}`,
              ],
            }))}
          />
        </>
      ) : (
        <>
          <p>{d.reason}</p>
          <Rows
            headers={[
              "Товар / партия",
              "Серия / срок",
              "Зона",
              "Движение",
              "Цена, руб.",
              "Сумма, руб.",
            ]}
            rows={d.amounts.map((a, i) => {
              const l = d.lines.find(
                (l) =>
                  l.line_id === a.line_id &&
                  l.lot_id === a.lot_id &&
                  l.zone === a.zone,
              );
              return {
                key: i,
                cells: [
                  `${l?.name ?? "Строка " + a.line_id} · ${l?.packaging ?? ""} · партия № ${a.lot_id}`,
                  `${l?.series ?? "—"} / ${day(l?.expiry ?? null)}`,
                  a.zone === "main" ? "Основная" : "Карантин",
                  a.quantity > 0 ? `+${a.quantity}` : a.quantity,
                  money(a.unit_price, 4),
                  money(a.amount),
                ],
              };
            })}
          />
          <p>
            <strong>Итого со знаком движения: {money(d.total)} руб.</strong>
          </p>
          {d.kind === "sale" && (
            <p>Сумма расхода: {money(d.total.replace(/^-/, ""))} руб.</p>
          )}
          <h2>Основания движений</h2>
          <Rows
            headers={[
              "Партия",
              "Поставщик",
              "Поступление",
              "Пачка",
              "Движение / причина",
            ]}
            rows={d.lines.map((l, i) => ({
              key: i,
              cells: [
                l.lot_id,
                l.supplier,
                `№ ${l.receipt_id}`,
                l.pack_id ?? "—",
                `${l.quantity > 0 ? "+" : ""}${l.quantity} ${l.reason ?? ""}`,
              ],
            }))}
          />
        </>
      )}
    </article>
  );
}
