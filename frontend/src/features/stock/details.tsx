"use client";
import { useState } from "react";
import Link from "next/link";
import { z } from "zod";
import { useQuery } from "@tanstack/react-query";
import { Guard, useProfile } from "@/features/auth/provider";
import { api } from "@/shared/api/client";
import { Rows, Pager, ErrorNotice } from "@/shared/ui/common";
import { Copy, Check, ChevronDown } from "lucide-react";
import styles from "@/shared/ui/workspace.module.css";
import { day } from "@/shared/lib/format";
const reasons: Record<string, string> = {
  expired: "Истёк срок",
  missing_expiry: "Не указан срок",
  unconfirmed: "Нет подтверждения",
  customer_return: "Возврат покупателя",
  quarantine: "Карантин",
};
const schema = z.object({
  product_id: z.number().int(),
  name: z.string(),
  on_hand: z.number().int(),
  available: z.number().int(),
  positions: z.array(
    z.object({
      lot_id: z.number().int(),
      receipt_id: z.number().int(),
      invoice_number: z.string(),
      series_number: z.string().nullable(),
      expiry: z.string().nullable(),
      zone: z.enum(["main", "quarantine"]),
      quantity: z.number().int(),
      sgtin: z.string().nullable(),
      unavailable_reasons: z.array(z.string()),
    }),
  ),
});
export function StockDetails({ id }: { id: string }) {
  return (
    <Guard>
      <Content id={id} />
    </Guard>
  );
}
function Content({ id }: { id: string }) {
  const allowed = useProfile().permissions.includes("operate_stock");
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: ["stock-detail", id, offset],
    queryFn: ({ signal }) =>
      api(`/stock/balances/${id}?offset=${offset}&limit=50`, schema, {
        signal,
      }),
  });
  return (
    <>
      <Link href="/stock">К остаткам</Link>
      <h1>{query.data?.name ?? "Партии товара"}</h1>

      {query.isPending && <p role="status">Загрузка…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data && (
        <>
          <p className={styles.totals}>
            На складе: {query.data.on_hand} · Доступно: {query.data.available}
          </p>
          {query.data.positions.length === 0 && (
            <p>Партий на этой странице нет.</p>
          )}
          <Rows
            headers={[
              "Партия",
              "Зона",
              "Количество",
              "Код и статус",
              ...(allowed ? ["Операции"] : []),
            ]}
            rows={query.data.positions.map((p, i) => ({
              key: p.sgtin ?? `${p.lot_id}-${p.zone}-${offset + i}`,
              cells: [
                <div key="lot">
                  <Link href={`/stock/history?lot_id=${p.lot_id}`}>
                    Партия № {p.lot_id}
                  </Link>
                  <small className={styles.meta}>
                    {[p.series_number, p.expiry && day(p.expiry)]
                      .filter(Boolean)
                      .join(" · ")}
                  </small>
                  <small>
                    От{" "}
                    <Link href={"/documents/" + p.receipt_id}>
                      {p.invoice_number || "№ " + p.receipt_id}
                    </Link>
                  </small>
                </div>,
                p.zone === "main" ? "Основная" : "Карантин",
                p.quantity,
                <div key="state">
                  {p.sgtin && <CopyCode value={p.sgtin} />}
                  <small
                    className={
                      p.unavailable_reasons.length
                        ? styles.restricted
                        : styles.available
                    }
                  >
                    {p.unavailable_reasons
                      .map((r) => reasons[r] ?? r)
                      .join(", ") || "Доступно"}
                  </small>
                </div>,
                ...(allowed
                  ? [
                      <details className={styles.rowActions} key="actions">
                        <summary>
                          Действия <ChevronDown aria-hidden="true" />
                        </summary>
                        {["transfer", "write_off", "supplier_return"].map(
                          (kind, j) => (
                            <Link
                              key={kind}
                              href={`/documents/new/${kind}?product_id=${id}&lot_id=${p.lot_id}&zone=${p.zone}&receipt_id=${p.receipt_id}&offset=${offset}&sgtin=${encodeURIComponent(p.sgtin ?? "")}`}
                            >
                              {
                                [
                                  "Переместить",
                                  "Списать",
                                  "Вернуть поставщику",
                                ][j]
                              }
                            </Link>
                          ),
                        )}
                      </details>,
                    ]
                  : []),
              ],
            }))}
          />
          <Pager
            offset={offset}
            count={query.data.positions.length}
            onChange={setOffset}
          />
        </>
      )}
    </>
  );
}
function CopyCode({ value }: { value: string }) {
  const [message, setMessage] = useState("");
  return (
    <>
      <div className={styles.copyCode}>
        <Link href={`/stock/history?sgtin=${encodeURIComponent(value)}`}>
          <code>{value}</code>
        </Link>
        <button
          aria-label="Копировать код"
          title="Копировать код"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(value);
              setMessage("Скопировано");
            } catch {
              setMessage("Не удалось скопировать. Выделите код вручную.");
            }
          }}
        >
          {message === "Скопировано" ? <Check /> : <Copy />}
        </button>
      </div>
      <small role="status">{message}</small>
    </>
  );
}
