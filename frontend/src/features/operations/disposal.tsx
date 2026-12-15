"use client";
import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Guard, useProfile } from "@/features/auth/provider";
import { api } from "@/shared/api/client";
import {
  fullDocumentSchema,
  disposalSchema,
  type FullDocument,
} from "@/shared/api/stage4";
import { useCommand, useUnsaved } from "@/shared/lib/command";
import { Rows, Field, ErrorNotice } from "@/shared/ui/common";
import { kinds, day } from "@/shared/lib/format";
import { DocumentPicker, LotPicker, zoneName } from "./pickers";
import { disposal, addPosition, type Selection } from "./model";
import { lotOrigins } from "./origins";
import { useDocumentCommand, DraftActions, CancelDraft } from "./common";
import styles from "@/shared/ui/workspace.module.css";
export type DisposalKind = "transfer" | "write_off" | "supplier_return";
const paths = {
  transfer: "transfers",
  write_off: "write-offs",
  supplier_return: "supplier-returns",
};
export function NewDisposal({ kind }: { kind: DisposalKind }) {
  return (
    <Guard permission="operate_stock">
      <Suspense fallback={<p>Загрузка…</p>}>
        <Create kind={kind} />
      </Suspense>
    </Guard>
  );
}
function Create({ kind }: { kind: DisposalKind }) {
  const search = useSearchParams();
  const router = useRouter();
  const cmd = useCommand();
  return (
    <>
      <Link href="/documents">К журналу</Link>
      <h1>{kinds[kind]}</h1>
      <DisposalForm
        key={kind}
        kind={kind}
        productInitial={search.get("product_id") ?? ""}
        zoneInitial={search.get("zone") ?? "main"}
        receiptInitial={search.get("receipt_id") ?? ""}
        focusLot={search.get("lot_id") ?? ""}
        focusCode={search.get("sgtin") ?? ""}
        pageInitial={Number(search.get("offset")) || 0}
        busy={cmd.busy}
        error={cmd.error}
        onSave={(body) =>
          cmd.run(async () => {
            const doc = await api(`/stock/${paths[kind]}`, fullDocumentSchema, {
              method: "POST",
              body: JSON.stringify(body),
            });
            router.push(`/documents/${doc.id}`);
          })
        }
      />
    </>
  );
}
export function DisposalDocument({ doc }: { doc: FullDocument }) {
  const allowed = useProfile().permissions.includes("operate_stock");
  const parsed = disposalSchema.safeParse(doc.operation);
  if (!parsed.success)
    return (
      <ErrorNotice error={Error("Неизвестный формат складской операции.")} />
    );
  return (
    <DisposalForm
      kind={doc.kind as DisposalKind}
      doc={doc}
      readOnly={!allowed || doc.status !== "draft"}
      initial={parsed.data}
    />
  );
}
function DisposalForm({
  kind,
  doc,
  initial,
  productInitial = "",
  zoneInitial = "main",
  receiptInitial = "",
  focusLot = "",
  focusCode = "",
  pageInitial = 0,
  busy: externalBusy = false,
  error: externalError = null,
  onSave,
  readOnly = false,
}: {
  kind: DisposalKind;
  doc?: FullDocument;
  initial?: ReturnType<typeof disposalSchema.parse>;
  productInitial?: string;
  zoneInitial?: string;
  receiptInitial?: string;
  focusLot?: string;
  focusCode?: string;
  pageInitial?: number;
  busy?: boolean;
  error?: unknown;
  onSave?: (body: ReturnType<typeof disposal>) => Promise<void>;
  readOnly?: boolean;
}) {
  const cmd = useDocumentCommand(doc?.id ?? 0);
  const [revision, setRevision] = useState(doc?.revision ?? 0);
  const [from, setFrom] = useState(initial?.from_zone ?? zoneInitial);
  const [to, setTo] = useState<string>(
    initial?.to_zone ?? (zoneInitial === "quarantine" ? "main" : "quarantine"),
  );
  const [receipt, setReceipt] = useState(
    initial?.receipt_id ? String(initial.receipt_id) : receiptInitial,
  );
  const [reason, setReason] = useState(initial?.reason ?? "");
  const [rows, setRows] = useState<Selection[]>(
    () =>
      initial?.lines.map((l) => ({
        lot_id: l.lot_id,
        name: `Партия № ${l.lot_id}`,
        series: null,
        expiry: null,
        invoice: "",
        quantity: String(l.quantity),
        sgtins: l.sgtins,
      })) ?? [],
  );
  const [dirty, setDirty] = useState(false);
  const busy = externalBusy || cmd.busy;
  useUnsaved(dirty && !readOnly);
  const ids = rows.map((r) => r.lot_id);
  const origins = useQuery({
    queryKey: ["operation-origins", ids],
    queryFn: ({ signal }) => lotOrigins(ids, signal),
    enabled: ids.length > 0,
  });
  const enriched = rows.map((row) => ({
    ...row,
    ...origins.data?.find((p) => p.lot_id === row.lot_id),
  }));
  function adopt(next: FullDocument) {
    const data = disposalSchema.parse(next.operation);
    setRevision(next.revision);
    setFrom(data.from_zone);
    setTo(data.to_zone ?? "quarantine");
    setReceipt(data.receipt_id ? String(data.receipt_id) : "");
    setReason(data.reason);
    setRows(
      data.lines.map((l) => ({
        lot_id: l.lot_id,
        name: `Партия № ${l.lot_id}`,
        series: null,
        expiry: null,
        invoice: "",
        quantity: String(l.quantity),
        sgtins: l.sgtins,
      })),
    );
    setDirty(false);
  }
  if (readOnly)
    return (
      <section aria-label="Складская операция">
        <h2>
          {zoneName(from)}
          {kind === "transfer" && " → " + zoneName(to)}
        </h2>
        <p>{reason}</p>
        {receipt && Number(receipt) !== doc?.base_document_id && (
          <p>
            <Link href={"/documents/" + receipt}>
              Исходное поступление № {receipt}
            </Link>
          </p>
        )}
        {origins.error && (
          <ErrorNotice
            error={origins.error}
            retry={() => void origins.refetch()}
          />
        )}
        <Rows
          headers={["Товар", "Партия", "Серия / срок", "Количество"]}
          rows={enriched.map((row) => ({
            key: row.lot_id,
            cells: [
              <div key="product">
                {row.name}
                {row.sgtins.length > 0 && (
                  <details>
                    <summary>Коды пачек · {row.sgtins.length}</summary>
                    {row.sgtins.map((code) => (
                      <p key={code}>
                        <code>{code}</code>
                      </p>
                    ))}
                  </details>
                )}
              </div>,
              <div key="lot">
                <Link href={`/stock/history?lot_id=${row.lot_id}`}>
                  № {row.lot_id}
                </Link>
                <small className={styles.meta}>{row.invoice}</small>
              </div>,
              [row.series, row.expiry && day(row.expiry)]
                .filter(Boolean)
                .join(" / ") || "—",
              row.quantity,
            ],
          }))}
        />
      </section>
    );
  let invalid = "";
  try {
    disposal(kind, from, to, reason, receipt, enriched);
  } catch (e) {
    invalid = e instanceof Error ? e.message : "Проверьте ввод";
  }
  return (
    <section aria-label="Складская операция">
      {(externalError ?? cmd.error) !== null && (
        <ErrorNotice error={externalError ?? cmd.error} />
      )}
      {origins.error && (
        <ErrorNotice
          error={origins.error}
          retry={() => void origins.refetch()}
        />
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const body = disposal(kind, from, to, reason, receipt, enriched);
          if (onSave) void onSave(body);
          else
            void cmd.run(async () =>
              adopt(
                cmd.publish(
                  await api(`/stock/documents/${doc!.id}`, fullDocumentSchema, {
                    method: "PUT",
                    body: JSON.stringify({ revision, operation: body }),
                  }),
                ),
              ),
            );
        }}
      >
        <fieldset disabled={busy} className={styles.receiptFieldset}>
          <div className={styles.grid}>
            <Field label="Из зоны">
              <select
                value={from}
                onChange={(e) => {
                  if (
                    !rows.length ||
                    confirm("Изменить зону и очистить выбранные партии?")
                  ) {
                    setFrom(e.target.value);
                    setRows([]);
                    setDirty(true);
                  }
                }}
              >
                <option value="main">Основная</option>
                <option value="quarantine">Карантин</option>
              </select>
            </Field>
            {kind === "transfer" && (
              <Field label="В зону">
                <select
                  value={to}
                  onChange={(e) => {
                    setTo(e.target.value);
                    setDirty(true);
                  }}
                >
                  <option value="main">Основная</option>
                  <option value="quarantine">Карантин</option>
                </select>
              </Field>
            )}
          </div>
          {kind === "supplier_return" && (
            <DocumentPicker
              disabled={!!doc}
              value={receipt}
              onChange={(value) => {
                if (
                  !rows.length ||
                  confirm("Изменить поступление и очистить выбор?")
                ) {
                  setReceipt(value);
                  setRows([]);
                  setDirty(true);
                }
              }}
              kinds={["receipt"]}
              label="Исходное поступление"
            />
          )}
          <Field label="Основание операции">
            <input
              required
              maxLength={100}
              value={reason}
              onChange={(e) => {
                setReason(e.target.value);
                setDirty(true);
              }}
            />
          </Field>
          <details open>
            <summary>Добавить партии и пачки</summary>
            <LotPicker
              productInitial={productInitial}
              fromZone={from}
              receipt={kind === "supplier_return" ? receipt : undefined}
              focusLot={focusLot}
              focusCode={focusCode}
              pageInitial={pageInitial}
              selected={rows.flatMap((r) =>
                r.sgtins.length
                  ? r.sgtins.map((s) => `${r.lot_id}:${from}:${s}`)
                  : [`${r.lot_id}:${from}:`],
              )}
              onPick={(p, id, name) => {
                setRows((current) => addPosition(current, p, id, name));
                setDirty(true);
              }}
            />
          </details>

          {enriched.map((row, i) => (
            <section key={row.lot_id} className={styles.receiptLine}>
              <h3>
                {row.name} · партия {row.lot_id}
              </h3>
              <p>
                {row.series ?? "Без серии"} · {day(row.expiry)} · поставка{" "}
                {row.invoice || "Загрузка…"} · {zoneName(from)}
              </p>
              <Field label={`Количество, партия ${row.lot_id}`}>
                <input
                  type="number"
                  min="1"
                  step="1"
                  required
                  readOnly={row.sgtins.length > 0}
                  value={row.quantity}
                  onChange={(e) => {
                    setRows((current) =>
                      current.map((r, j) =>
                        i === j ? { ...r, quantity: e.target.value } : r,
                      ),
                    );
                    setDirty(true);
                  }}
                />
              </Field>
              {row.sgtins.map((code) => (
                <p key={code}>
                  <code>{code}</code>
                  <button
                    aria-label={`Убрать пачку ${code}`}
                    type="button"
                    onClick={() => {
                      setRows((current) =>
                        current
                          .map((r, j) =>
                            i === j
                              ? {
                                  ...r,
                                  sgtins: r.sgtins.filter((s) => s !== code),
                                  quantity: String(r.sgtins.length - 1),
                                }
                              : r,
                          )
                          .filter(
                            (r) =>
                              r.lot_id !== row.lot_id || r.sgtins.length > 0,
                          ),
                      );
                      setDirty(true);
                    }}
                  >
                    Убрать пачку
                  </button>
                </p>
              ))}
              <button
                type="button"
                onClick={() => {
                  setRows((current) =>
                    current.filter((r) => r.lot_id !== row.lot_id),
                  );
                  setDirty(true);
                }}
              >
                Убрать партию {row.lot_id}
              </button>
            </section>
          ))}
          <>
            <p role="status">
              {invalid ||
                `Выбрано партий: ${rows.length}; количество: ${rows.reduce((n, r) => n + Number(r.quantity || 0), 0)}`}
            </p>
            <button disabled={!!invalid} type="submit">
              {doc ? "Сохранить операцию" : "Создать черновик"}
            </button>
          </>
        </fieldset>
      </form>
      {doc && (
        <>
          <DraftActions
            doc={doc}
            revision={revision}
            dirty={dirty}
            busy={busy}
            error={null}
            refresh={() => {
              if (!dirty || confirm("Загрузить свежую версию и потерять ввод?"))
                void cmd.run(async () => adopt(await cmd.refresh()));
            }}
            post={() => {
              if (
                confirm(
                  `${kinds[kind]}: ${rows.reduce((n, r) => n + Number(r.quantity), 0)} единиц из зоны «${zoneName(from)}». Провести?`,
                )
              )
                void cmd.run(async () =>
                  adopt(
                    cmd.publish(
                      await api(
                        `/stock/documents/${doc.id}/post`,
                        fullDocumentSchema,
                        { method: "POST", body: JSON.stringify({ revision }) },
                      ),
                    ),
                  ),
                );
            }}
          />
          <CancelDraft
            doc={doc}
            revision={revision}
            disabled={busy}
            run={cmd.run}
            onCancel={async () => adopt(await cmd.refresh())}
          />
        </>
      )}
    </section>
  );
}
