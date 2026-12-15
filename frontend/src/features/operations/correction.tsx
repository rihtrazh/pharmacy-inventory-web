"use client";
import { useState, Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";
import Link from "next/link";
import { Guard, useProfile } from "@/features/auth/provider";
import { api } from "@/shared/api/client";
import {
  fullDocumentSchema,
  correctionSchema,
  type FullDocument,
} from "@/shared/api/stage4";
import { movementSchema } from "@/shared/api/stage3";
import { PrintBody } from "@/features/printing/print";
import { operationPrint } from "@/features/printing/schemas";
import { useCommand, useUnsaved } from "@/shared/lib/command";
import { Field, Rows, ErrorNotice } from "@/shared/ui/common";
import { kinds, day } from "@/shared/lib/format";
import { DocumentPicker, zoneName } from "./pickers";
import { useDocumentCommand, DraftActions, CancelDraft } from "./common";
import { signed } from "./model";
import styles from "@/shared/ui/workspace.module.css";
export type CorrectionInput = {
  key: string;
  base_line_id: number;
  lot_id: number;
  zone: "main" | "quarantine";
  delta: string;
  base_movement_id: number | null;
  sgtin: string;
};
export function correctionBody(
  base: string,
  reason: string,
  lines: CorrectionInput[],
  kind?: string,
) {
  if (!base || !reason.trim() || !lines.length)
    throw Error("Выберите основание, строки и укажите причину.");
  const body = {
    base_document_id: Number(base),
    reason,
    lines: lines.map((l) => {
      const delta = signed(l.delta);
      if (
        l.sgtin &&
        (!/^\d{14}[a-zA-Z0-9]{13}$/.test(l.sgtin) || Math.abs(delta) !== 1)
      )
        throw Error(
          "Для маркированной пачки нужны канонический SGTIN и разница ±1.",
        );
      if (!l.base_movement_id && delta < 0 && (kind !== "receipt" || !l.sgtin))
        throw Error(
          "Для уменьшения выберите исходное движение или ранее добавленную пачку.",
        );
      return {
        base_line_id: l.base_line_id,
        lot_id: l.lot_id,
        zone: l.zone,
        delta,
        base_movement_id: l.base_movement_id,
        sgtin: l.sgtin || null,
      };
    }),
  };
  if (kind === "transfer") {
    const sums = new Map<string, number>();
    body.lines.forEach((l) => {
      const key = `${l.lot_id}:${l.sgtin ?? ""}`;
      sums.set(key, (sums.get(key) ?? 0) + l.delta);
    });
    if ([...sums.values()].some((n) => n !== 0))
      throw Error(
        "Исправление перемещения требует противоположных разниц по двум зонам.",
      );
  }
  return body;
}
async function basis(id: string, signal: AbortSignal) {
  const doc = await api(`/documents/${id}`, fullDocumentSchema, { signal });
  if (
    doc.status !== "posted" ||
    !["receipt", "transfer", "write_off", "supplier_return"].includes(doc.kind)
  )
    throw Error(
      "Выберите проведённое поступление, перемещение, списание или возврат поставщику.",
    );
  const printed =
    doc.kind === "receipt"
      ? null
      : await api(`/documents/${id}/print`, operationPrint, { signal });
  const lots = [
    ...new Set(
      printed
        ? printed.lines.map((l) => l.lot_id)
        : doc.lines.flatMap((l) => l.lots.map((p) => p.id)),
    ),
  ];
  const movements: z.infer<typeof movementSchema>[] = [];
  for (const lot of lots)
    for (let offset = 0; ; offset += 100) {
      const page = await api(
        `/stock/movements?lot_id=${lot}&offset=${offset}&limit=100`,
        z.array(movementSchema),
        { signal },
      );
      movements.push(...page.filter((m) => m.document_id === doc.id));
      if (page.length < 100) break;
    }
  const origins =
    doc.kind === "receipt"
      ? doc.lines.flatMap((line) =>
          line.lots.map((lot) => ({
            lot_id: lot.id,
            series: lot.series?.number ?? null,
            expiry: lot.series?.expiry ?? null,
            receipt_id: doc.id,
          })),
        )
      : printed!.lines;
  return { doc, printed, movements, origins };
}
export function NewCorrection() {
  return (
    <Guard permission="operate_stock">
      <Suspense fallback={<p>Загрузка…</p>}>
        <Create />
      </Suspense>
    </Guard>
  );
}
function Create() {
  const search = useSearchParams();
  const router = useRouter();
  const cmd = useCommand();
  return (
    <>
      <Link href="/documents">К журналу</Link>
      <h1>Исправление документа</h1>
      <Form
        baseInitial={search.get("base_document_id") ?? ""}
        busyExternal={cmd.busy}
        errorExternal={cmd.error}
        onCreate={(body) =>
          cmd.run(async () => {
            const doc = await api("/stock/corrections", fullDocumentSchema, {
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
export function CorrectionDocument({ doc }: { doc: FullDocument }) {
  const allowed = useProfile().permissions.includes("operate_stock");
  if (doc.status === "posted") return <SavedCorrection id={doc.id} />;
  const parsed = correctionSchema.safeParse(doc.operation);
  if (!parsed.success)
    return <ErrorNotice error={Error("Неизвестный формат исправления.")} />;
  return (
    <Form
      doc={doc}
      readOnly={!allowed || doc.status !== "draft"}
      initial={parsed.data}
    />
  );
}
function SavedCorrection({ id }: { id: number }) {
  const query = useQuery({
    queryKey: ["print", String(id)],
    queryFn: ({ signal }) =>
      api(`/documents/${id}/print`, operationPrint, { signal }),
  });
  return (
    <section aria-label="Сохранённое исправление">
      {query.isPending && <p role="status">Загрузка исправления…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data && <PrintBody data={query.data} embedded />}
    </section>
  );
}

function Form({
  doc,
  initial,
  baseInitial = "",
  busyExternal = false,
  errorExternal = null,
  onCreate,
  readOnly = false,
}: {
  doc?: FullDocument;
  initial?: ReturnType<typeof correctionSchema.parse>;
  baseInitial?: string;
  busyExternal?: boolean;
  errorExternal?: unknown;
  onCreate?: (body: ReturnType<typeof correctionBody>) => Promise<void>;
  readOnly?: boolean;
}) {
  const cmd = useDocumentCommand(doc?.id ?? 0);
  const [base, setBase] = useState(
    initial ? String(initial.base_document_id) : baseInitial,
  );
  const [reason, setReason] = useState(initial?.reason ?? "");
  const [revision, setRevision] = useState(doc?.revision ?? 0);
  const fromSaved = (data: ReturnType<typeof correctionSchema.parse>) =>
    data.lines.map((l, i) => ({
      ...l,
      key: `saved-${i}`,
      delta: String(l.delta),
      sgtin: l.sgtin ?? "",
      base_movement_id: l.base_movement_id ?? null,
    }));
  const [lines, setLines] = useState<CorrectionInput[]>(() =>
    initial ? fromSaved(initial) : [],
  );
  const [dirty, setDirty] = useState(false);
  const [missing, setMissing] = useState("");
  const query = useQuery({
    queryKey: ["correction-basis", base],
    enabled: !!base,
    queryFn: ({ signal }) => basis(base, signal),
  });
  const busy = busyExternal || cmd.busy;
  useUnsaved(dirty && !readOnly);
  function adopt(next: FullDocument) {
    const data = correctionSchema.parse(next.operation);
    setRevision(next.revision);
    setLines(fromSaved(data));
    setReason(data.reason);
    setDirty(false);
  }
  let invalid = "";
  try {
    correctionBody(base, reason, lines, query.data?.doc.kind);
  } catch (e) {
    invalid = e instanceof Error ? e.message : "Проверьте исправление";
  }
  function originLabel(lot: number) {
    const origin = query.data?.origins.find((o) => o.lot_id === lot);
    return origin
      ? `${origin.series ?? "Без серии"} · ${day(origin.expiry)} · поступление № ${origin.receipt_id}`
      : "Загрузка партии…";
  }
  function add(m: z.infer<typeof movementSchema>) {
    setLines((current) =>
      current.some((l) => l.base_movement_id === m.id)
        ? current
        : [
            ...current,
            {
              key: crypto.randomUUID(),
              base_line_id: m.line_id,
              lot_id: m.lot_id,
              zone: m.zone,
              base_movement_id: m.id,
              sgtin: m.sgtin ?? "",
              delta: m.delta > 0 ? "-1" : "1",
            },
          ],
    );
    setDirty(true);
  }
  return (
    <section>
      <p>Укажите изменения количества. Исходный документ сохранится.</p>
      {(errorExternal ?? cmd.error) !== null && (
        <ErrorNotice error={errorExternal ?? cmd.error} />
      )}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const body = correctionBody(
            base,
            reason,
            lines,
            query.data?.doc.kind,
          );
          if (onCreate) void onCreate(body);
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
        <fieldset
          disabled={busy || readOnly}
          className={styles.receiptFieldset}
        >
          <DocumentPicker
            value={base}
            disabled={!!doc}
            kinds={["receipt", "transfer", "write_off", "supplier_return"]}
            onChange={(value) => {
              if (
                !lines.length ||
                confirm("Сменить основание и очистить строки?")
              ) {
                setBase(value);
                setMissing("");
                setLines([]);
                setDirty(true);
              }
            }}
          />
          <Field label="Причина исправления">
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
          {query.data && !readOnly && (
            <details>
              <summary>Выбрать исходные движения</summary>
              <p>
                {kinds[query.data.doc.kind]} · {query.data.doc.invoice_number}.
                Движения показаны только для выбранного основания.
              </p>
              <Rows
                headers={[
                  "Строка / товар",
                  "Партия / серия / срок / поступление",
                  "Зона",
                  "Движение",
                  "SGTIN",
                  "Действие",
                ]}
                rows={query.data.movements.map((m) => ({
                  key: m.id,
                  cells: [
                    query.data!.doc.lines.find((l) => l.id === m.line_id)
                      ?.source_name ?? `Строка ${m.line_id}`,
                    <span key="origin">
                      Партия {m.lot_id} · {originLabel(m.lot_id)}
                    </span>,
                    zoneName(m.zone),
                    m.delta,
                    m.sgtin ?? "—",
                    <button
                      key="add"
                      type="button"
                      disabled={lines.some((l) => l.base_movement_id === m.id)}
                      onClick={() => {
                        add(m);
                        if (query.data!.doc.kind === "transfer") {
                          const pair = query.data!.movements.find(
                            (p) =>
                              p.line_id === m.line_id &&
                              p.lot_id === m.lot_id &&
                              p.sgtin === m.sgtin &&
                              p.zone !== m.zone,
                          );
                          if (pair) add(pair);
                        }
                      }}
                    >
                      {query.data!.doc.kind === "transfer"
                        ? "Добавить пару зон"
                        : "Добавить движение"}
                    </button>,
                  ],
                }))}
              />
            </details>
          )}
          {query.data?.doc.kind === "receipt" && !readOnly && (
            <details>
              <summary>Единица пропущена при поступлении</summary>
              <Field label="Партия и строка пропущенной единицы">
                <select
                  value={missing}
                  onChange={(e) => setMissing(e.target.value)}
                >
                  <option value="">Выберите партию</option>
                  {query.data.doc.lines.flatMap((l) =>
                    l.lots.map((p) => (
                      <option key={p.id} value={`${l.id}:${p.id}`}>
                        {l.source_name} · партия {p.id} ·{" "}
                        {p.series?.number ?? "Без серии"} ·{" "}
                        {p.series?.expiry ?? "Без срока"}
                      </option>
                    )),
                  )}
                </select>
              </Field>
              <button
                type="button"
                disabled={!missing}
                onClick={() => {
                  const [line, lot] = missing.split(":").map(Number);
                  setLines((current) => [
                    ...current,
                    {
                      key: crypto.randomUUID(),
                      base_line_id: line,
                      lot_id: lot,
                      zone: "main",
                      delta: "1",
                      base_movement_id: null,
                      sgtin: "",
                    },
                  ]);
                  setDirty(true);
                }}
              >
                Добавить пропущенную единицу
              </button>
            </details>
          )}
          {lines.map((l, i) => (
            <section key={l.key} className={styles.receiptLine}>
              <h3>
                Поправка {i + 1}:{" "}
                {query.data?.doc.lines.find((row) => row.id === l.base_line_id)
                  ?.source_name ?? `Строка ${l.base_line_id}`}
              </h3>
              <p>
                Партия {l.lot_id} · {originLabel(l.lot_id)} · {zoneName(l.zone)}
                .{" "}
                {l.base_movement_id
                  ? `Исходное движение № ${l.base_movement_id}`
                  : "Пропущенная при поступлении единица"}
              </p>
              <Field label={`Разница со знаком, поправка ${i + 1}`}>
                <input
                  required
                  type="number"
                  step="1"
                  value={l.delta}
                  onChange={(e) => {
                    setLines((current) =>
                      current.map((row) =>
                        row.key === l.key
                          ? { ...row, delta: e.target.value }
                          : row,
                      ),
                    );
                    setDirty(true);
                  }}
                />
              </Field>
              <Field label={`SGTIN, поправка ${i + 1}`}>
                <input
                  readOnly={!!l.base_movement_id}
                  value={l.sgtin}
                  maxLength={27}
                  onChange={(e) => {
                    setLines((current) =>
                      current.map((row) =>
                        row.key === l.key
                          ? { ...row, sgtin: e.target.value }
                          : row,
                      ),
                    );
                    setDirty(true);
                  }}
                />
              </Field>
              {!l.base_movement_id && (
                <p>
                  Для маркированной пачки укажите SGTIN и +1. Для отмены
                  прежнего добавления укажите тот же SGTIN и −1. Для
                  немаркированного товара код оставьте пустым.
                </p>
              )}
              {!readOnly && (
                <button
                  type="button"
                  onClick={() => {
                    setLines((current) =>
                      current.filter((row) => row.key !== l.key),
                    );
                    setDirty(true);
                  }}
                >
                  Убрать поправку {i + 1}
                </button>
              )}
            </section>
          ))}
          {!readOnly && (
            <>
              <p role="status">{invalid || "Поправки заполнены"}</p>
              <button
                type="submit"
                disabled={!!invalid || query.isPending || query.isError}
              >
                {doc ? "Сохранить исправление" : "Создать черновик"}
              </button>
            </>
          )}
        </fieldset>
      </form>
      {doc && !readOnly && (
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
                  `Провести исправление? Разницы по зонам: ${lines.map((l) => `${zoneName(l.zone)}: ${l.delta}`).join("; ")}`,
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
