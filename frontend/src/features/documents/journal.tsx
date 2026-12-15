"use client";
import Link from "next/link";
import { useState, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { z } from "zod";
import { ReceiptWorkspace } from "@/features/receipts/workspace";
import { DisposalDocument } from "@/features/operations/disposal";
import { CorrectionDocument } from "@/features/operations/correction";
import { InventoryDocument } from "@/features/inventory/inventory";
import { fullDocumentSchema } from "@/shared/api/stage4";
import { receiptSchema } from "@/shared/api/stage3";
import { Guard, useProfile } from "@/features/auth/provider";
import { api } from "@/shared/api/client";
import { documentSchema, eventSchema } from "@/shared/api/schemas";
import {
  Rows,
  Pager,
  Field,
  Filters,
  Badge,
  Refresh,
  PageHeader,
  ErrorNotice,
} from "@/shared/ui/common";
import { day, moment, kinds, statuses } from "@/shared/lib/format";
import styles from "@/shared/ui/workspace.module.css";
import { FileInput, FileDown, Plus, Printer, Files } from "lucide-react";
const operationKinds = [
  "transfer",
  "write_off",
  "supplier_return",
  "correction",
  "inventory",
];

export function Journal() {
  return (
    <Guard>
      <Suspense fallback={<p>Загрузка журнала…</p>}>
        <List />
      </Suspense>
    </Guard>
  );
}
function List() {
  const profile = useProfile();
  const params = useSearchParams();
  const offset = Number(params?.get("offset") ?? 0);
  const query = useQuery({
    queryKey: ["documents", params?.toString()],
    enabled: params !== null,
    queryFn: ({ signal }) =>
      api("/documents?" + params + "&limit=50", z.array(documentSchema), {
        signal,
      }),
    placeholderData: keepPreviousData,
  });
  function update(key: string, value: string) {
    const next = new URLSearchParams(params.toString());
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "offset") next.delete("offset");
    history.replaceState(null, "", "?" + next);
  }
  return (
    <>
      <PageHeader title="Документы">
        {profile.permissions.includes("operate_stock") && (
          <>
            <details
              className={styles.newDoc}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.currentTarget.open = false;
                  e.currentTarget.querySelector("summary")?.focus();
                }
              }}
              onBlur={(e) => {
                if (!e.currentTarget.contains(e.relatedTarget))
                  e.currentTarget.open = false;
              }}
            >
              <summary>
                <Plus aria-hidden="true" />
                Операция
              </summary>
              <nav aria-label="Новая складская операция">
                {operationKinds.map((kind) => (
                  <Link key={kind} href={`/documents/new/${kind}`}>
                    {kinds[kind]}
                  </Link>
                ))}
              </nav>
            </details>
            <Link className={styles.primary} href="/documents/new/receipt">
              <FileInput aria-hidden="true" />
              Импорт поступления
            </Link>
          </>
        )}
        {profile.permissions.includes("accounting_export") && (
          <Link className={styles.primary} href="/documents/accounting">
            <FileDown aria-hidden="true" />
            Реестр для бухгалтерии
          </Link>
        )}
      </PageHeader>
      {params.get("base_document_id") && (
        <p>
          Связанные с документом{" "}
          <Link href={"/documents/" + params.get("base_document_id")}>
            № {params.get("base_document_id")}
          </Link>{" "}
          · <Link href="/documents">Все документы</Link>
        </p>
      )}
      <Filters
        search={
          <input
            type="search"
            aria-label="Номер"
            placeholder="Номер документа"
            value={params.get("number") ?? ""}
            onChange={(e) => update("number", e.target.value)}
          />
        }
        active={
          ["kind", "status", "date_from", "date_to"].filter((k) =>
            params.has(k),
          ).length
        }
        reset={() => {
          const next = new URLSearchParams(params.toString());
          for (const k of ["kind", "status", "date_from", "date_to", "offset"])
            next.delete(k);
          history.replaceState(null, "", "?" + next);
        }}
      >
        <Field label="Вид">
          <select
            value={params?.get("kind") ?? ""}
            onChange={(e) => update("kind", e.target.value)}
          >
            <option value="">Все виды</option>
            {Object.entries(kinds).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Статус">
          <select
            value={params?.get("status") ?? ""}
            onChange={(e) => update("status", e.target.value)}
          >
            <option value="">Все статусы</option>
            {["draft", "posted", "cancelled"].map((v) => (
              <option key={v} value={v}>
                {statuses[v]}
              </option>
            ))}
          </select>
        </Field>
        {["date_from", "date_to"].map((key, i) => (
          <Field key={key} label={i ? "Дата до" : "Дата от"}>
            <input
              type="date"
              value={params?.get(key) ?? ""}
              onChange={(e) => update(key, e.target.value)}
            />
          </Field>
        ))}
      </Filters>
      {(params.has("date_from") || params.has("date_to")) && (
        <small>
          Период по дате проведения или создания черновика, московское время.
        </small>
      )}
      {query.isFetching && <p role="status">Загрузка…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data?.length === 0 && (
        <p>Документы по выбранным условиям не найдены.</p>
      )}
      {query.data && (
        <Rows
          headers={["Номер", "Вид", "Дата", "Контрагент", "Статус"]}
          rows={query.data.map((r) => ({
            key: r.id,
            cells: [
              <Link
                key="link"
                href={`/documents/${r.id}?back=${encodeURIComponent("/documents?" + params)}`}
              >
                {operationKinds.includes(r.kind)
                  ? "№ " + r.id
                  : r.invoice_number || "№ " + r.id}
              </Link>,
              kinds[r.kind] ?? r.kind,
              moment(r.posted_at ?? r.created_at),
              r.supplier_id ? "Поставщик № " + r.supplier_id : "—",
              <Badge key="status" state={r.status}>
                {statuses[r.status] ?? r.status}
              </Badge>,
            ],
          }))}
        />
      )}
      <Pager
        offset={offset}
        count={query.data?.length ?? 0}
        onChange={(n) => update("offset", String(n))}
      />
    </>
  );
}
export function DocumentCard({ id }: { id: string }) {
  return (
    <Guard>
      <Suspense fallback={<p>Загрузка документа…</p>}>
        <Card id={id} />
      </Suspense>
    </Guard>
  );
}
function Card({ id }: { id: string }) {
  const profile = useProfile();
  const search = useSearchParams();
  const back = search.get("back");
  const backPath = back?.startsWith("/documents?") ? back : "/documents";
  const query = useQuery({
    queryKey: ["document", id],
    queryFn: ({ signal }) =>
      api("/documents/" + id, fullDocumentSchema, { signal }),
  });
  return (
    <>
      <Link href={backPath}>К журналу</Link>
      <PageHeader title={"Документ № " + id}>
        <Link href={`/documents?base_document_id=${id}`}>
          <Files aria-hidden="true" />
          Связанные документы
        </Link>
        {query.data?.status === "posted" && (
          <Link href={`/documents/${id}/print`}>
            <Printer aria-hidden="true" />
            Печатная форма
          </Link>
        )}
      </PageHeader>
      {query.isPending && <p role="status">Загрузка…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data && (
        <>
          <div className={styles.docInfo}>
            <h2>
              {kinds[query.data.kind] ?? query.data.kind} ·{" "}
              <Badge state={query.data.status}>
                {statuses[query.data.status] ?? query.data.status}
              </Badge>
            </h2>
            <p>
              {query.data.kind === "receipt"
                ? `Накладная ${query.data.invoice_number} от `
                : "Дата документа "}
              {day(query.data.invoice_date)}
            </p>
          </div>
          <details className={styles.audit}>
            <summary>История документа</summary>
            <p>Версия {query.data.revision}</p>
            <p>
              Создан: {moment(query.data.created_at)} ·{" "}
              {query.data.created_by
                ? "Сотрудник № " + query.data.created_by
                : "Внешний источник"}
            </p>
            {query.data.posted_at && (
              <p>
                Проведён: {moment(query.data.posted_at)} ·{" "}
                {query.data.posted_by
                  ? "Сотрудник № " + query.data.posted_by
                  : "Внешний источник"}
              </p>
            )}
            {query.data.cancelled_at && (
              <p>Отменён: {moment(query.data.cancelled_at)}</p>
            )}
          </details>
          {query.data.base_document_id && (
            <p>
              Основание:{" "}
              <Link href={"/documents/" + query.data.base_document_id}>
                № {query.data.base_document_id}
              </Link>
            </p>
          )}
          {query.data.cancel_reason && (
            <p>Причина отмены: {query.data.cancel_reason}</p>
          )}
          {query.data.kind === "receipt" && (
            <ReceiptWorkspace
              key={query.data.id}
              doc={receiptSchema.parse(query.data)}
              initialVersion={Number(search.get("file_version")) || null}
            />
          )}
          {["transfer", "write_off", "supplier_return"].includes(
            query.data.kind,
          ) && <DisposalDocument key={query.data.id} doc={query.data} />}
          {query.data.kind === "correction" && (
            <CorrectionDocument key={query.data.id} doc={query.data} />
          )}
          {query.data.kind === "inventory" && (
            <InventoryDocument key={query.data.id} doc={query.data} />
          )}
          {profile.permissions.includes("operate_stock") &&
            query.data.status === "posted" &&
            ["receipt", "transfer", "write_off", "supplier_return"].includes(
              query.data.kind,
            ) && (
              <p>
                <Link
                  href={`/documents/new/correction?base_document_id=${query.data.id}`}
                >
                  Исправить документ
                </Link>
              </p>
            )}
          {["sale", "customer_return"].includes(query.data.kind) && (
            <Rows
              headers={["Товар", "Количество", "Основание"]}
              rows={query.data.lines.map((l) => ({
                key: l.id,
                cells: [l.source_name, l.declared, l.reason ?? "—"],
              }))}
            />
          )}
          {query.data.kind === "discrepancy" && (
            <Rows
              headers={[
                "Строка",
                "Товар",
                "Заявлено",
                "Предъявлено",
                "Принято",
                "Основание",
              ]}
              rows={query.data.lines.map((l) => ({
                key: l.id,
                cells: [
                  l.number,
                  l.source_name,
                  l.declared,
                  l.presented ?? "Не введено",
                  l.accepted ?? "Не рассчитывалось",
                  l.reason ?? "—",
                ],
              }))}
            />
          )}
        </>
      )}
    </>
  );
}
export function CashJournal() {
  return (
    <Guard>
      <CashList />
    </Guard>
  );
}
function CashList() {
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: ["cash", offset],
    queryFn: ({ signal }) =>
      api(`/cash-events?offset=${offset}&limit=50`, z.array(eventSchema), {
        signal,
      }),
  });
  return (
    <>
      <PageHeader title="Кассовые события">
        <Refresh busy={query.isFetching} onClick={() => void query.refetch()} />
      </PageHeader>
      {query.isPending && <p role="status">Загрузка…</p>}
      {query.error && <ErrorNotice error={query.error} />}
      {query.data?.length === 0 && <p>Событий на этой странице нет.</p>}
      {query.data && (
        <Rows
          headers={[
            "Внешний ID",
            "Тип",
            "Получено",
            "Статус",
            "Причина",
            "Документ",
          ]}
          rows={query.data.map((r) => ({
            key: r.id,
            cells: [
              <Link key="event" href={`/cash-events/${r.id}`}>
                {r.external_id}
              </Link>,
              r.type === "SELL" ? "Продажа" : "Возврат",
              moment(r.received_at),
              <Badge key="status" state={r.status}>
                {statuses[r.status] ?? r.status}
              </Badge>,
              r.reason ?? "—",
              r.document_id ? (
                <Link key="doc" href={"/documents/" + r.document_id}>
                  № {r.document_id}
                </Link>
              ) : (
                "—"
              ),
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
