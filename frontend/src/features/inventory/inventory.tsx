"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";
import Link from "next/link";
import { Guard, useProfile } from "@/features/auth/provider";
import { api, ApiError } from "@/shared/api/client";
import { productSchema } from "@/shared/api/schemas";
import {
  fullDocumentSchema,
  inventoryOperation,
  type FullDocument,
} from "@/shared/api/stage4";
import { useCommand, useUnsaved } from "@/shared/lib/command";
import { Field, ErrorNotice } from "@/shared/ui/common";
import { day, moment } from "@/shared/lib/format";
import { HistoricalLotPicker, zoneName } from "@/features/operations/pickers";
import { ProductSelect } from "@/features/catalog/product-select";
import { useDocumentCommand, CancelDraft } from "@/features/operations/common";
import { lotOrigins } from "@/features/operations/origins";
import { countInput, countBody, type CountInput } from "./model";
import styles from "@/shared/ui/workspace.module.css";
export function NewInventory() {
  return (
    <Guard permission="operate_stock">
      <Create />
    </Guard>
  );
}
function Create() {
  const [zone, setZone] = useState("main");
  const router = useRouter();
  const cmd = useCommand();
  return (
    <>
      <Link href="/documents">К журналу</Link>
      <h1>Новая инвентаризация</h1>
      <section className={styles.panel}>
        <Field label="Зона инвентаризации">
          <select value={zone} onChange={(e) => setZone(e.target.value)}>
            <option value="main">Основная</option>
            <option value="quarantine">Карантин</option>
          </select>
        </Field>
        <button
          className={styles.primary}
          disabled={cmd.busy}
          onClick={() =>
            void cmd.run(async () => {
              const doc = await api("/inventories", fullDocumentSchema, {
                method: "POST",
                body: JSON.stringify({ zone }),
              });
              router.push(`/documents/${doc.id}`);
            })
          }
        >
          Создать ведомость
        </button>
        {cmd.error !== null && <ErrorNotice error={cmd.error} />}
      </section>
    </>
  );
}
export function InventoryDocument({ doc }: { doc: FullDocument }) {
  const operation = inventoryOperation.safeParse(doc.operation);
  if (!operation.success)
    return <ErrorNotice error={Error("Неизвестный формат ведомости.")} />;
  return (
    <Workspace
      doc={doc}
      zone={operation.data.zone}
      correction={operation.data.correction_id}
    />
  );
}
function Workspace({
  doc,
  zone,
  correction,
}: {
  doc: FullDocument;
  zone: string;
  correction: number | null;
}) {
  const writable =
    useProfile().permissions.includes("operate_stock") &&
    doc.status === "draft";
  const cmd = useDocumentCommand(doc.id);
  const [revision, setRevision] = useState(doc.revision);
  const [inputs, setInputs] = useState<Record<number, CountInput>>(() =>
    Object.fromEntries(doc.lines.map((l) => [l.id, countInput(l)])),
  );
  const [dirty, setDirty] = useState<Set<number>>(() => new Set());
  const [foundLot, setFoundLot] = useState<number | null>(null);
  const [foundName, setFoundName] = useState("");
  const [foundProduct, setFoundProduct] = useState("");
  const [foundReason, setFoundReason] = useState("");
  const [foundMode, setFoundMode] = useState("known");
  const [notice, setNotice] = useState("");
  useUnsaved(
    writable &&
      (dirty.size > 0 || !!foundLot || !!foundProduct || !!foundReason),
  );
  const catalog = useQuery({
    queryKey: ["inventory-products"],
    queryFn: async ({ signal }) => {
      const all: z.infer<typeof productSchema>[] = [];
      for (let offset = 0; ; offset += 100) {
        const page = await api(
          `/products?offset=${offset}&limit=100`,
          z.array(productSchema),
          { signal },
        );
        all.push(...page);
        if (page.length < 100) return all;
      }
    },
  });
  const lotIds = doc.lines.flatMap((l) => (l.lot_id ? [l.lot_id] : []));
  const origins = useQuery({
    queryKey: ["inventory-origins", lotIds],
    queryFn: ({ signal }) => lotOrigins(lotIds, signal),
  });
  function change(id: number, patch: Partial<CountInput>) {
    setInputs((current) => ({
      ...current,
      [id]: { ...current[id], ...patch },
    }));
    setDirty((current) => new Set([...current, id]));
  }
  function adopt(next: FullDocument, affected?: number, all = false) {
    cmd.publish(next);
    setRevision(next.revision);
    setInputs((current) => {
      const updated = { ...current };
      for (const l of next.lines)
        if (all || l.id === affected || !updated[l.id])
          updated[l.id] = countInput(l);
      return updated;
    });
    setDirty((current) =>
      all ? new Set() : new Set([...current].filter((id) => id !== affected)),
    );
  }
  async function command(
    path: string,
    method: string,
    body: object,
    affected?: number,
  ) {
    const next = await api(path, fullDocumentSchema, {
      method,
      body: JSON.stringify({ revision, ...body }),
    });
    adopt(next, affected);
    return next;
  }
  const complete = doc.lines.filter((l) => l.actual_quantity !== null).length;
  return (
    <section>
      <h2>Ведомость · {zoneName(zone)}</h2>
      <p>
        Пересчитано {complete} из {doc.lines.length}
      </p>
      {doc.lines.length > 0 && (
        <progress
          className={styles.progress}
          aria-label="Ход пересчёта"
          value={complete}
          max={doc.lines.length}
        />
      )}
      {correction && (
        <p>
          <Link href={`/documents/${correction}`}>
            Созданное исправление № {correction}
          </Link>
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      {doc.revision !== revision && (
        <p role="alert">
          Ведомость изменена. Ввод сохранён в форме; загрузите свежую версию для
          сравнения.
        </p>
      )}
      {cmd.error !== null && <ErrorNotice error={cmd.error} />}
      {cmd.error instanceof ApiError &&
        doc.lines.some(
          (l) => String(l.id) === (cmd.error as ApiError).field,
        ) && (
          <button
            onClick={() => {
              const el = document.getElementById(
                `inventory-line-${(cmd.error as ApiError).field}`,
              );
              el?.scrollIntoView({ block: "center" });
              el?.focus();
            }}
          >
            Перейти к строке с ошибкой
          </button>
        )}
      <button
        disabled={cmd.busy}
        onClick={() => {
          if (
            !dirty.size ||
            confirm(
              "Загрузить свежую ведомость и потерять несохранённый ввод строк?",
            )
          )
            void cmd.run(async () =>
              adopt(await cmd.refresh(), undefined, true),
            );
        }}
      >
        Загрузить свежую ведомость
      </button>
      {catalog.error && (
        <ErrorNotice
          error={catalog.error}
          retry={() => void catalog.refetch()}
        />
      )}
      {origins.error && (
        <ErrorNotice
          error={origins.error}
          retry={() => void origins.refetch()}
        />
      )}
      {doc.lines.length === 0 && (
        <p>В выбранной зоне нет партий. Найденный товар можно добавить ниже.</p>
      )}
      {doc.lines.map((line) => {
        const input = inputs[line.id] ?? countInput(line);
        const product = catalog.data?.find((p) => p.id === line.product_id);
        const marked = product?.marked ?? line.scans.length > 0;
        const origin = origins.data?.find((p) => p.lot_id === line.lot_id);
        let invalid = "";
        try {
          countBody(revision, line, input, marked);
        } catch (e) {
          invalid = e instanceof Error ? e.message : "Проверьте факт";
        }
        return (
          <section
            key={line.id}
            id={`inventory-line-${line.id}`}
            tabIndex={-1}
            className={styles.receiptLine}
          >
            <h3>
              Строка {line.number}: {line.source_name}
            </h3>
            <p>
              {line.lot_id
                ? `Партия ${line.lot_id} · ${origin?.series ?? "Без серии"} · ${day(origin?.expiry ?? null)} · поставка ${origin?.invoice ?? "Загрузка…"}`
                : "Партия не установлена"}
            </p>
            {line.lot_id && (
              <p>
                <Link href={`/stock/history?lot_id=${line.lot_id}`}>
                  История партии
                </Link>
              </p>
            )}
            {line.count_started_at && (
              <p>
                Начало пересчёта: {moment(line.count_started_at)}. Ожидалось:{" "}
                {line.expected_quantity ?? "Не зафиксировано"}. Факт:{" "}
                {line.actual_quantity ?? "Не пересчитано"}. Разница:{" "}
                {line.actual_quantity === null ||
                line.expected_quantity === null
                  ? "Не рассчитана"
                  : line.actual_quantity - line.expected_quantity}
                .
              </p>
            )}
            {line.count_missing_sgtins.length > 0 && (
              <p>
                Отсутствуют при пересчёте:{" "}
                {line.count_missing_sgtins.join(", ")}
              </p>
            )}
            {line.count_extra_sgtins.length > 0 && (
              <p>Найдены при пересчёте: {line.count_extra_sgtins.join(", ")}</p>
            )}
            {!writable && line.reason && (
              <p>Причина расхождения — {line.reason}</p>
            )}
            {!writable && line.scans.length > 0 && (
              <details>
                <summary>Коды строки {line.number}</summary>
                {line.scans.map((scan, i) => (
                  <p key={i}>
                    <code>{scan.sgtin ?? scan.raw}</code> ·{" "}
                    {scan.result === "expected" ? "Ожидалось" : "Обнаружено"}
                  </p>
                ))}
              </details>
            )}
            {writable && (
              <fieldset disabled={cmd.busy} className={styles.receiptFieldset}>
                {!line.lot_id && (
                  <details>
                    <summary>Установить партию строки {line.number}</summary>
                    <HistoricalLotPicker
                      productId={line.product_id ?? undefined}
                      onPick={(lot) => {
                        if (
                          confirm(
                            `Установить партию ${lot} для строки ${line.number}?`,
                          )
                        )
                          void cmd.run(async () => {
                            await command(
                              `/inventories/${doc.id}/lines/${line.id}`,
                              "PUT",
                              { lot_id: lot },
                              line.id,
                            );
                          });
                      }}
                    />
                  </details>
                )}
                <button
                  type="button"
                  disabled={!line.lot_id}
                  onClick={() => {
                    if (
                      (!line.count_started_at && !dirty.has(line.id)) ||
                      confirm(
                        `Начать строку ${line.number} заново? Прежний факт этой строки будет сброшен.`,
                      )
                    )
                      void cmd.run(async () => {
                        await command(
                          `/inventories/${doc.id}/lines/${line.id}/start`,
                          "POST",
                          {},
                          line.id,
                        );
                        setNotice(
                          `Пересчёт строки ${line.number} начат. Соседний ввод сохранён.`,
                        );
                      });
                  }}
                >
                  {line.count_started_at
                    ? `Начать заново, строка ${line.number}`
                    : `Начать пересчёт, строка ${line.number}`}
                </button>
                {line.count_started_at && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void cmd.run(async () => {
                        const body = countBody(revision, line, input, marked);
                        await command(
                          `/inventories/${doc.id}/lines/${line.id}/count`,
                          "PUT",
                          body,
                          line.id,
                        );
                        setNotice(`Факт строки ${line.number} сохранён.`);
                      });
                    }}
                  >
                    <Field label={`Факт, строка ${line.number}`}>
                      <input
                        type="number"
                        min="0"
                        step="1"
                        value={input.quantity}
                        onChange={(e) =>
                          change(line.id, { quantity: e.target.value })
                        }
                      />
                    </Field>
                    <p>
                      Пустое поле — не пересчитано. Ноль — подтверждённое
                      отсутствие.
                    </p>
                    {marked && (
                      <>
                        <Field
                          label={`Сканер пересчёта, строка ${line.number}`}
                        >
                          <input
                            value={input.raw}
                            maxLength={512}
                            onChange={(e) =>
                              change(line.id, { raw: e.target.value })
                            }
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                e.preventDefault();
                                if (input.raw)
                                  change(line.id, {
                                    codes: [...input.codes, input.raw],
                                    raw: "",
                                  });
                              }
                            }}
                          />
                        </Field>
                        <button
                          type="button"
                          disabled={!input.raw}
                          onClick={() =>
                            change(line.id, {
                              codes: [...input.codes, input.raw],
                              raw: "",
                            })
                          }
                        >
                          Добавить код, строка {line.number}
                        </button>
                        <p role="status">
                          Наблюдаемых пачек: {input.codes.length}
                        </p>
                        {input.codes.map((code, i) => (
                          <p key={i}>
                            <code>{code}</code>{" "}
                            <button
                              type="button"
                              onClick={() =>
                                change(line.id, {
                                  codes: input.codes.filter(
                                    (_, index) => index !== i,
                                  ),
                                })
                              }
                            >
                              Убрать код {i + 1}, строка {line.number}
                            </button>
                          </p>
                        ))}
                      </>
                    )}
                    <Field label={`Причина расхождения, строка ${line.number}`}>
                      <input
                        maxLength={100}
                        value={input.reason}
                        onChange={(e) =>
                          change(line.id, { reason: e.target.value })
                        }
                      />
                    </Field>
                    {invalid && <p role="status">{invalid}</p>}
                    <button
                      disabled={
                        !!invalid || catalog.isPending || catalog.isError
                      }
                      type="submit"
                    >
                      Сохранить факт, строка {line.number}
                    </button>
                  </form>
                )}
              </fieldset>
            )}
          </section>
        );
      })}
      {writable && (
        <>
          <details>
            <summary>Добавить найденный товар</summary>
            <fieldset disabled={cmd.busy}>
              <Field label="Идентификация находки">
                <select
                  value={foundMode}
                  onChange={(e) => {
                    setFoundMode(e.target.value);
                    setFoundLot(null);
                    setFoundProduct("");
                    setFoundName("");
                  }}
                >
                  <option value="known">
                    Известная партия, в том числе выбывшая
                  </option>
                  <option value="unknown">
                    Товар известен, партия не установлена
                  </option>
                </select>
              </Field>
              {foundMode === "known" ? (
                <HistoricalLotPicker
                  onPick={(lot, _, name) => {
                    setFoundLot(lot);
                    setFoundName(name);
                  }}
                />
              ) : (
                <ProductSelect
                  value={foundProduct}
                  onChange={setFoundProduct}
                />
              )}
              <p>{foundLot ? `${foundName} · партия ${foundLot}` : ""}</p>
              <Field label="Пояснение найденного товара">
                <input
                  value={foundReason}
                  maxLength={100}
                  onChange={(e) => setFoundReason(e.target.value)}
                />
              </Field>
              <button
                disabled={
                  foundMode === "known"
                    ? !foundLot
                    : !foundProduct || !foundReason.trim()
                }
                onClick={() =>
                  void cmd.run(async () => {
                    await command(
                      `/inventories/${doc.id}/lines`,
                      "POST",
                      foundMode === "known"
                        ? { lot_id: foundLot, reason: foundReason || null }
                        : {
                            product_id: Number(foundProduct),
                            reason: foundReason,
                          },
                    );
                    setFoundLot(null);
                    setFoundProduct("");
                    setFoundReason("");
                    setNotice(
                      "Строка добавлена. Установите партию и начните её пересчёт.",
                    );
                  })
                }
              >
                Добавить в ведомость
              </button>
            </fieldset>
          </details>
          <button
            disabled={
              cmd.busy ||
              dirty.size > 0 ||
              complete !== doc.lines.length ||
              !!foundLot ||
              !!foundProduct ||
              !!foundReason
            }
            onClick={() => {
              if (
                confirm(
                  "Закрыть ведомость? Сервер проверит движения с начала пересчёта и создаст связанное исправление при расхождениях.",
                )
              )
                void cmd.run(async () => {
                  const next = await command(
                    `/inventories/${doc.id}/close`,
                    "POST",
                    {},
                  );
                  adopt(next, undefined, true);
                  setNotice("Ведомость закрыта.");
                });
            }}
          >
            Закрыть ведомость
          </button>
          <CancelDraft
            doc={doc}
            revision={revision}
            disabled={cmd.busy}
            run={cmd.run}
            onCancel={async () => adopt(await cmd.refresh(), undefined, true)}
          />
        </>
      )}
    </section>
  );
}
