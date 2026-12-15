"use client";
import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Guard, useProfile } from "@/features/auth/provider";
import { Mapping } from "@/features/catalog/mapping";
import { api } from "@/shared/api/client";
import { cashDetailSchema, type CashDetail } from "@/shared/api/stage3";
import { eventSchema } from "@/shared/api/schemas";
import styles from "@/shared/ui/workspace.module.css";
import { RefreshCw } from "lucide-react";
import { Badge, Rows, Field, ErrorNotice } from "@/shared/ui/common";
import { moment, statuses, day } from "@/shared/lib/format";
import { useCommand, useUnsaved } from "@/shared/lib/command";
import {
  allocationKey,
  remainingFor,
  returnChoices,
  type Distribution,
} from "./model";
export function CashCard({ id }: { id: string }) {
  return (
    <Guard>
      <Content id={id} />
    </Guard>
  );
}
function Content({ id }: { id: string }) {
  const query = useQuery({
    queryKey: ["cash-detail", id],
    queryFn: ({ signal }) =>
      api(`/cash-events/${id}`, cashDetailSchema, { signal }),
  });
  return (
    <>
      <Link href="/cash-events">К кассовому журналу</Link>
      <h1>Кассовое событие № {id}</h1>
      {query.isPending && <p role="status">Загрузка…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data && <Review key={query.data.id} event={query.data} />}
    </>
  );
}
function Review({ event }: { event: CashDetail }) {
  const profile = useProfile();
  const cmd = useCommand();
  const [values, setValues] = useState<Distribution>({});
  const [reasons, setReasons] = useState<Record<number, string>>({});
  const [latest, setLatest] = useState<CashDetail | null>(null);
  const [dirty, setDirty] = useState(false);
  const [mapping, setMapping] = useState<string | null>(null);
  const current = latest ?? event;
  useUnsaved(dirty);
  const allowed =
    profile.permissions.includes("retry_check") && current.status !== "posted";
  const canMap = allowed && profile.permissions.includes("map_product_code");
  async function refresh() {
    const next = await api(`/cash-events/${event.id}`, cashDetailSchema);
    setLatest(next);
    return next;
  }
  return (
    <>
      <div className={styles.docInfo}>
        <h2>
          {current.type === "SELL" ? "Продажа" : "Возврат покупателя"}{" "}
          <Badge state={current.status}>
            {statuses[current.status] ?? current.status}
          </Badge>
        </h2>
        <p>
          {current.external_id} · {moment(current.payload.occurred_at)}
        </p>
      </div>
      {current.sale_id && (
        <p>
          Исходная продажа <code>{current.sale_id}</code>
        </p>
      )}
      <details className={styles.audit}>
        <summary>История события</summary>
        <p>Имитатор Эвотор · Получено {moment(current.received_at)}</p>
        {current.retried_at && (
          <p>
            Повтор {moment(current.retried_at)} · Сотрудник №{" "}
            {current.retried_by}
          </p>
        )}
      </details>
      {current.reason && (
        <div role="status" className={styles.error}>
          {current.problem_line && `Строка ${current.problem_line} · `}
          {current.reason}
        </div>
      )}
      <Rows
        headers={[
          "Артикул",
          "Количество",
          "Коды",
          ...(canMap ? ["Действия"] : []),
        ]}
        rows={current.payload.lines.map((l, i) => ({
          key: i,
          cells: [
            <span key="product">
              {i + 1}. {l.product_code}
            </span>,
            l.quantity,
            <code key="codes">{l.sgtins.join(", ") || "—"}</code>,
            ...(canMap
              ? [
                  <button
                    key="map"
                    aria-label={`Сопоставить ${l.product_code}`}
                    onClick={() => setMapping(l.product_code)}
                  >
                    Сопоставить
                  </button>,
                ]
              : []),
          ],
        }))}
      />
      <div className={styles.actions}>
        {current.document_id && (
          <>
            <Link href={`/documents/${current.document_id}`}>
              Документ № {current.document_id}
            </Link>
            <Link href={`/documents/${current.document_id}/print`}>
              Печатная форма
            </Link>
          </>
        )}
        <Link href="/stock">Проверить остатки</Link>
        {current.status !== "posted" && (
          <button
            aria-label="Обновить событие и варианты"
            disabled={cmd.busy}
            onClick={() =>
              void cmd.run(async () => {
                await refresh();
              })
            }
          >
            <RefreshCw aria-hidden="true" />
            Обновить
          </button>
        )}
      </div>
      {cmd.error !== null && <ErrorNotice error={cmd.error} />}
      {allowed && (
        <>
          {dirty && (
            <p>
              После обновления сверьте введённые количества с доступными
              остатками.
            </p>
          )}
          {current.return_options.map((option) => (
            <section key={option.line}>
              <h2>Распределение строки {option.line}</h2>
              <p>
                <Link href={`/documents/${option.sale_document_id}`}>
                  Исходная продажа
                </Link>{" "}
                ·{" "}
                <Link href={`/stock/${option.product_id}`}>
                  Товар и остатки
                </Link>
              </p>
              <p>
                Распределено{" "}
                {option.candidates.reduce(
                  (n, c) =>
                    n +
                    (Number(
                      values[
                        allocationKey(option.line, c.sale_line_id, c.lot_id)
                      ],
                    ) || 0),
                  0,
                )}{" "}
                из {current.payload.lines[option.line - 1].quantity}
              </p>
              <button
                disabled={
                  option.candidates.reduce(
                    (n, c) => n + remainingFor(c, option.line, values),
                    0,
                  ) !== current.payload.lines[option.line - 1].quantity
                }
                onClick={() => {
                  setValues((v) => ({
                    ...v,
                    ...Object.fromEntries(
                      option.candidates.map((c) => [
                        allocationKey(option.line, c.sale_line_id, c.lot_id),
                        String(remainingFor(c, option.line, values)),
                      ]),
                    ),
                  }));
                  setDirty(true);
                }}
              >
                Заполнить остатками, строка {option.line}
              </button>
              <Rows
                headers={[
                  "Партия",
                  "Серия / срок",
                  "Поступление",
                  "Продано",
                  "Возвращено",
                  "Доступно с учётом формы",
                  "Количество",
                ]}
                rows={option.candidates.map((c) => ({
                  key: `${c.sale_line_id}-${c.lot_id}`,
                  cells: [
                    c.lot_id,
                    `${c.series ?? "—"} / ${day(c.expiry)}`,
                    <Link key="receipt" href={`/documents/${c.receipt_id}`}>
                      № {c.receipt_id}
                    </Link>,
                    c.sold,
                    c.returned,
                    remainingFor(c, option.line, values),
                    <Field
                      key="quantity"
                      label={`Вернуть из партии ${c.lot_id}, строка ${option.line}`}
                    >
                      <input
                        type="number"
                        min="0"
                        max={remainingFor(c, option.line, values)}
                        step="1"
                        value={
                          values[
                            allocationKey(option.line, c.sale_line_id, c.lot_id)
                          ] ?? ""
                        }
                        onChange={(e) => {
                          setValues((v) => ({
                            ...v,
                            [allocationKey(
                              option.line,
                              c.sale_line_id,
                              c.lot_id,
                            )]: e.target.value,
                          }));
                          setDirty(true);
                        }}
                      />
                    </Field>,
                  ],
                }))}
              />
              <Field label={`Основание распределения, строка ${option.line}`}>
                <input
                  value={reasons[option.line] ?? ""}
                  maxLength={100}
                  onChange={(e) => {
                    setReasons((r) => ({
                      ...r,
                      [option.line]: e.target.value,
                    }));
                    setDirty(true);
                  }}
                />
              </Field>
            </section>
          ))}
          <button
            className={styles.primary}
            disabled={cmd.busy}
            onClick={() =>
              void cmd.run(async () => {
                const choices = returnChoices(current, values, reasons);
                if (
                  !confirm(
                    "Повторить обработку исходного события с указанным распределением?",
                  )
                )
                  return;
                try {
                  const result = await api(
                    `/cash-events/${event.id}/retry`,
                    eventSchema,
                    { method: "POST", body: JSON.stringify({ choices }) },
                  );
                  await refresh();
                  if (result.status === "posted") setDirty(false);
                } catch (error) {
                  await refresh().catch(() => undefined);
                  throw error;
                }
              })
            }
          >
            Повторить обработку
          </button>
        </>
      )}
      {mapping !== null && (
        <Mapping initialCode={mapping} onClose={() => setMapping(null)} />
      )}
    </>
  );
}
