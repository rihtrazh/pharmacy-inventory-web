"use client";
import Link from "next/link";
import { useState, useEffect } from "react";
import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { z } from "zod";
import { Package, FileInput, ChevronRight } from "lucide-react";
import { Guard, useProfile } from "@/features/auth/provider";
import { api } from "@/shared/api/client";
import { balanceSchema } from "@/shared/api/schemas";
import {
  Rows,
  Pager,
  Field,
  Filters,
  PageHeader,
  Refresh,
  ErrorNotice,
} from "@/shared/ui/common";
import { moment } from "@/shared/lib/format";
import styles from "@/shared/ui/workspace.module.css";
export function Stock() {
  return (
    <Guard>
      <List />
    </Guard>
  );
}
function List() {
  const profile = useProfile();
  const [q, setQ] = useState("");
  const [filters, setFilters] = useState({
    q: "",
    zone: "",
    in_stock: "",
    expiry_from: "",
    expiry_to: "",
    at: "",
  });
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    const timer = setTimeout(() => {
      setFilters((f) => ({ ...f, q }));
      setOffset(0);
    }, 300);
    return () => clearTimeout(timer);
  }, [q]);
  const params = new URLSearchParams({ offset: String(offset), limit: "50" });
  Object.entries(filters).forEach(([k, v]) => {
    if (v) params.set(k, v);
  });
  const query = useQuery({
    queryKey: ["stock", params.toString()],
    queryFn: ({ signal }) =>
      api("/stock/balances?" + params, z.array(balanceSchema), { signal }),
    placeholderData: keepPreviousData,
  });
  function filter(key: keyof typeof filters, value: string) {
    setOffset(0);
    setFilters((f) => ({
      ...f,
      [key]: value,
      ...(key === "at" ? { expiry_from: "", expiry_to: "" } : {}),
    }));
  }
  return (
    <>
      <PageHeader title="Остатки">
        <Refresh busy={query.isFetching} onClick={() => void query.refetch()} />
        {profile.permissions.includes("operate_stock") && (
          <Link className={styles.primary} href="/documents/new/receipt">
            <FileInput aria-hidden="true" />
            Импорт поступления
          </Link>
        )}
      </PageHeader>
      <Filters
        search={
          <input
            type="search"
            aria-label="Поиск по названию, ID или коду"
            placeholder="Название, ID или код"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        }
        active={
          [
            filters.zone,
            filters.in_stock,
            filters.expiry_from,
            filters.expiry_to,
            filters.at,
          ].filter(Boolean).length
        }
        reset={() => {
          setFilters({
            q,
            zone: "",
            in_stock: "",
            expiry_from: "",
            expiry_to: "",
            at: "",
          });
          setOffset(0);
        }}
      >
        <Field label="Зона">
          <select
            value={filters.zone}
            onChange={(e) => filter("zone", e.target.value)}
          >
            <option value="">Весь склад</option>
            <option value="main">Основная</option>
            <option value="quarantine">Карантин</option>
          </select>
        </Field>
        <Field label="Наличие">
          <select
            value={filters.in_stock}
            onChange={(e) => filter("in_stock", e.target.value)}
          >
            <option value="">Все товары</option>
            <option value="true">Есть на складе</option>
            <option value="false">Нет на складе</option>
          </select>
        </Field>
        <Field label="Срок от">
          <input
            type="date"
            disabled={!!filters.at}
            value={filters.expiry_from}
            onChange={(e) => filter("expiry_from", e.target.value)}
          />
        </Field>
        <Field label="Срок до">
          <input
            type="date"
            disabled={!!filters.at}
            value={filters.expiry_to}
            onChange={(e) => filter("expiry_to", e.target.value)}
          />
        </Field>
        <Field label="Остаток на дату (МСК)">
          <input
            type="datetime-local"
            value={filters.at.slice(0, 16)}
            onChange={(e) =>
              filter("at", e.target.value ? e.target.value + ":00+03:00" : "")
            }
          />
        </Field>
      </Filters>
      {query.isFetching && <span role="status">Обновляем остатки…</span>}
      {(filters.at ||
        filters.zone ||
        filters.in_stock ||
        filters.expiry_from ||
        filters.expiry_to) && (
        <p className={styles.muted}>
          {[
            filters.zone === "main"
              ? "Основная зона"
              : filters.zone === "quarantine"
                ? "Карантин"
                : "Весь склад",
            filters.in_stock &&
              (filters.in_stock === "true"
                ? "Есть на складе"
                : "Нет на складе"),
            filters.at && moment(filters.at) + " (МСК)",
            filters.expiry_from && "Срок от " + filters.expiry_from,
            filters.expiry_to && "Срок до " + filters.expiry_to,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data?.length === 0 && (
        <p>
          {Object.values(filters).some(Boolean)
            ? "По выбранным условиям ничего не найдено."
            : offset > 0
              ? "Записей на этой странице нет. Вернитесь на предыдущую страницу."
              : "Пока нет товаров. Добавьте товар в справочник и проведите поступление."}
        </p>
      )}
      {query.data && (
        <Rows
          headers={["Товар", "На складе", "Доступно"]}
          rows={query.data.map((r) => ({
            key: r.product_id,
            cells: [
              <Link
                className={styles.product}
                key="name"
                href={"/stock/" + r.product_id}
              >
                <Package aria-hidden="true" />
                <span>{r.name}</span>
                <ChevronRight aria-hidden="true" />
                {filters.at ? " — текущая карточка" : ""}
              </Link>,
              r.on_hand,
              <span key="available" className={styles.available}>
                {r.available ?? "Не рассчитывалось"}
              </span>,
            ],
          }))}
        />
      )}
      <Pager
        offset={offset}
        count={query.data?.length ?? 0}
        onChange={setOffset}
      />
    </>
  );
}
