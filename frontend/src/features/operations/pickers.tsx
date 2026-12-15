"use client";
import { useState, useRef, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";
import Link from "next/link";
import { api } from "@/shared/api/client";
import { documentSchema } from "@/shared/api/schemas";
import {
  fullDocumentSchema,
  stockDetailSchema,
  type Position,
} from "@/shared/api/stage4";
import { ProductSelect } from "@/features/catalog/product-select";
import styles from "@/shared/ui/workspace.module.css";
import { Rows, Pager, Field, ErrorNotice } from "@/shared/ui/common";
import { day, kinds, moment } from "@/shared/lib/format";
export const zoneName = (zone: string) =>
  zone === "main" ? "Основная" : "Карантин";
export function DocumentPicker({
  value,
  onChange,
  kinds: allowed,
  label = "Документ-основание",
  disabled = false,
}: {
  value: string;
  onChange: (id: string) => void;
  kinds: string[];
  label?: string;
  disabled?: boolean;
}) {
  const [offset, setOffset] = useState(0);
  const [kind, setKind] = useState(allowed[0]);
  const [number, setNumber] = useState("");
  const query = useQuery({
    queryKey: ["pick-document", kind, number, offset],
    queryFn: ({ signal }) =>
      api(
        `/documents?status=posted&kind=${kind}&number=${encodeURIComponent(number)}&offset=${offset}&limit=50`,
        z.array(documentSchema),
        { signal },
      ),
  });
  return (
    <fieldset disabled={disabled}>
      {allowed.length > 1 && <legend>{label}</legend>}
      <div className={styles.grid}>
        {allowed.length > 1 && (
          <Field label="Вид основания">
            <select
              value={kind}
              onChange={(e) => {
                setKind(e.target.value);
                setOffset(0);
              }}
            >
              {allowed.map((k) => (
                <option key={k} value={k}>
                  {kinds[k]}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label="Номер накладной основания">
          <input
            value={number}
            onChange={(e) => {
              setNumber(e.target.value);
              setOffset(0);
            }}
          />
        </Field>
        <Field label={label}>
          <select value={value} onChange={(e) => onChange(e.target.value)}>
            <option value="">Выберите документ</option>
            {value && !query.data?.some((d) => String(d.id) === value) && (
              <option value={value}>Сохранённое основание № {value}</option>
            )}
            {query.data?.map((d) => (
              <option key={d.id} value={d.id}>
                {kinds[d.kind]} № {d.id} · {d.invoice_number} ·{" "}
                {moment(d.posted_at)}
              </option>
            ))}
          </select>
        </Field>
      </div>
      {query.isFetching && <p role="status">Загрузка оснований…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      <Pager
        offset={offset}
        count={query.data?.length ?? 0}
        onChange={setOffset}
      />
      {value && <Link href={`/documents/${value}`}>Открыть основание</Link>}
    </fieldset>
  );
}
export function LotPicker({
  productInitial = "",
  fromZone,
  receipt,
  onPick,
  selected = [],
  focusLot = "",
  focusCode = "",
  pageInitial = 0,
}: {
  productInitial?: string;
  fromZone?: string;
  receipt?: string;
  onPick: (p: Position, product: number, name: string) => void;
  selected?: string[];
  focusLot?: string;
  focusCode?: string;
  pageInitial?: number;
}) {
  const [product, setProduct] = useState(productInitial);
  const [offset, setOffset] = useState(pageInitial);
  const picked = useRef(false);
  const query = useQuery({
    queryKey: ["pick-lots", product, offset],
    enabled: !!product,
    queryFn: ({ signal }) =>
      api(
        `/stock/balances/${product}?offset=${offset}&limit=50`,
        stockDetailSchema,
        { signal },
      ),
  });
  useEffect(() => {
    if (!picked.current && focusLot && query.data) {
      const p = query.data.positions.find(
        (p) =>
          String(p.lot_id) === focusLot &&
          (!fromZone || p.zone === fromZone) &&
          (!receipt || String(p.receipt_id) === receipt) &&
          (!focusCode || p.sgtin === focusCode),
      );
      if (p) {
        picked.current = true;
        onPick(p, Number(product), query.data.name);
      }
    }
  }, [focusLot, focusCode, query.data, fromZone, receipt, onPick, product]);
  const positions =
    query.data?.positions.filter(
      (p) =>
        (!fromZone || p.zone === fromZone) &&
        (!receipt || String(p.receipt_id) === receipt),
    ) ?? [];
  return (
    <section aria-label="Выбор текущих позиций">
      <ProductSelect
        value={product}
        onChange={(id) => {
          setProduct(id);
          setOffset(0);
        }}
      />
      {query.data && (
        <p>
          {query.data.name} · На складе {query.data.on_hand} · Доступно к
          продаже {query.data.available}
        </p>
      )}
      {query.isFetching && <p role="status">Загрузка партий…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {product && positions.length === 0 && !query.isFetching && (
        <p>Подходящих позиций на этой странице нет.</p>
      )}
      <Rows
        headers={[
          "Партия / поставка",
          "Серия / срок",
          "Зона",
          "В наличии",
          "Код",
          "Выбор",
        ]}
        rows={positions.map((p) => {
          const key = `${p.lot_id}:${p.zone}:${p.sgtin ?? ""}`;
          return {
            key,
            cells: [
              `№ ${p.lot_id} · ${p.invoice_number}`,
              `${p.series_number ?? "—"} / ${day(p.expiry)}`,
              zoneName(p.zone),
              p.quantity,
              p.sgtin ?? "Без маркировки",
              <button
                type="button"
                key="pick"
                disabled={selected.includes(key)}
                aria-label={
                  selected.includes(key)
                    ? "Выбрано"
                    : `Выбрать партию ${p.lot_id}${p.sgtin ? " · " + p.sgtin : ""}`
                }
                onClick={() => onPick(p, Number(product), query.data!.name)}
              >
                {selected.includes(key) ? "Выбрано" : "Выбрать"}
              </button>,
            ],
          };
        })}
      />
      <Pager
        offset={offset}
        count={query.data?.positions.length ?? 0}
        onChange={setOffset}
      />
    </section>
  );
}
export function HistoricalLotPicker({
  onPick,
  productId,
}: {
  onPick: (lot: number, product: number, name: string) => void;
  productId?: number;
}) {
  const [receipt, setReceipt] = useState("");
  const query = useQuery({
    queryKey: ["historical-receipt", receipt],
    enabled: !!receipt,
    queryFn: ({ signal }) =>
      api(`/documents/${receipt}`, fullDocumentSchema, { signal }),
  });
  return (
    <section>
      <DocumentPicker
        value={receipt}
        onChange={setReceipt}
        kinds={["receipt"]}
        label="Поступление найденного товара"
      />
      {query.error && <ErrorNotice error={query.error} />}
      {query.data?.lines
        .filter((l) => !productId || l.product_id === productId)
        .map((l) => (
          <div key={l.id}>
            <h4>{l.source_name}</h4>
            {l.lots.map((p) => (
              <p key={p.id}>
                <button
                  type="button"
                  onClick={() => onPick(p.id, l.product_id!, l.source_name)}
                >
                  Выбрать партию {p.id} · {p.series?.number ?? "Без серии"} ·{" "}
                  {day(p.series?.expiry ?? null)}
                </button>
              </p>
            ))}
          </div>
        ))}
    </section>
  );
}
