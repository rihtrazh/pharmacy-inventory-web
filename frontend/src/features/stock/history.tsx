"use client";
import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";
import { Guard } from "@/features/auth/provider";
import { api } from "@/shared/api/client";
import { movementSchema, periodSchema } from "@/shared/api/stage3";
import { Rows, Pager, Field, ErrorNotice } from "@/shared/ui/common";
import styles from "@/shared/ui/workspace.module.css";
import { moment, kinds } from "@/shared/lib/format";
export function History() {
  return (
    <Guard>
      <Suspense fallback={<p>Загрузка…</p>}>
        <Content />
      </Suspense>
    </Guard>
  );
}
function Content() {
  const search = useSearchParams();
  const lot = search.get("lot_id");
  const [sgtin, setSgtin] = useState(search.get("sgtin") ?? "");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState({ sgtin, from: "", to: "" });
  const params = new URLSearchParams({ offset: String(offset), limit: "50" });
  if (filter.sgtin) params.set("sgtin", filter.sgtin);
  if (lot) params.set("lot_id", lot);
  const period = !!lot && !!filter.from && !!filter.to;
  if (period) {
    params.set("date_from", filter.from);
    params.set("date_to", filter.to);
  }
  const query = useQuery({
    queryKey: ["movements", lot, params.toString()],
    enabled: !!lot || !!filter.sgtin,
    queryFn: async ({ signal }) =>
      period
        ? api(`/stock/lots/${lot}/movements?${params}`, periodSchema, {
            signal,
          })
        : {
            movements: await api(
              `/stock/movements?${params}`,
              z.array(movementSchema),
              { signal },
            ),
            opening: null,
            change: null,
            closing: null,
          },
  });
  return (
    <>
      <Link href="/stock">К остаткам</Link>
      <h1>История движений{lot ? ` партии № ${lot}` : ""}</h1>

      <form
        className={styles.inlineForm}
        onSubmit={(e) => {
          e.preventDefault();
          setOffset(0);
          setFilter({ sgtin, from, to });
        }}
      >
        <Field label="SGTIN">
          <input
            required={!lot}
            placeholder="Код маркированной пачки"
            value={sgtin}
            onChange={(e) => setSgtin(e.target.value)}
          />
        </Field>
        {lot && (
          <>
            <Field label="Период от">
              <input
                type="date"
                value={from}
                required={!!to}
                onChange={(e) => setFrom(e.target.value)}
              />
            </Field>
            <Field label="Период до">
              <input
                type="date"
                value={to}
                min={from}
                required={!!from}
                onChange={(e) => setTo(e.target.value)}
              />
            </Field>
          </>
        )}
        <button type="submit">Показать историю</button>
      </form>
      {query.isFetching && <p role="status">Загрузка…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data && (
        <>
          {sgtin !== filter.sgtin && filter.sgtin && (
            <p>
              Результаты для <code>{filter.sgtin}</code>
            </p>
          )}
          {query.data.opening !== null && (
            <p>
              За весь период: входящий {query.data.opening} · изменение{" "}
              {query.data.change} · конечный {query.data.closing}
            </p>
          )}
          {query.data.movements.length === 0 && (
            <p>Движений на этой странице нет.</p>
          )}
          <Rows
            headers={[
              "Документ",
              "Время",
              ...(lot ? [] : ["Партия"]),
              "Зона",
              "Изменение",
              ...(filter.sgtin ? [] : ["Код"]),
              "Причина",
            ]}
            rows={query.data.movements.map((m) => ({
              key: m.id,
              cells: [
                <Link key="doc" href={`/documents/${m.document_id}`}>
                  {kinds[m.kind]} № {m.document_id}
                </Link>,
                moment(m.posted_at),
                ...(lot ? [] : [m.lot_id]),
                m.zone === "main" ? "Основная" : "Карантин",
                <strong
                  key="delta"
                  className={m.delta > 0 ? styles.available : styles.restricted}
                >
                  {m.delta > 0 ? `+${m.delta}` : m.delta}
                </strong>,
                ...(filter.sgtin
                  ? []
                  : [<code key="sgtin">{m.sgtin ?? "—"}</code>]),
                m.reason ?? "—",
              ],
            }))}
          />
          <Pager
            offset={offset}
            count={query.data.movements.length}
            onChange={setOffset}
          />
        </>
      )}
    </>
  );
}
