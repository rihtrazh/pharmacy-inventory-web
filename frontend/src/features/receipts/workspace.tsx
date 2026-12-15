"use client";
import { useState } from "react";
import { useQueryClient, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { z } from "zod";
import { api, ApiError } from "@/shared/api/client";
import {
  documentSchema,
  productSchema,
  supplierSchema,
} from "@/shared/api/schemas";
import {
  receiptSchema,
  importedSchema,
  exchangeSchema,
  type Receipt,
} from "@/shared/api/stage3";
import { useProfile } from "@/features/auth/provider";
import { ProductSelect } from "@/features/catalog/product-select";
import { Mapping } from "@/features/catalog/mapping";
import { Badge, ErrorNotice, Field } from "@/shared/ui/common";
import { useCommand, useUnsaved } from "@/shared/lib/command";
import { day, moment } from "@/shared/lib/format";
import {
  initialLines,
  checks,
  type LineInput,
  type ScanInput,
  pointDay,
} from "./model";
import { RefreshCw, Trash2 } from "lucide-react";
import styles from "@/shared/ui/workspace.module.css";
const exchangeNames = {
  not_required: "Не требуется",
  ready: "Готово к отправке",
  waiting: "Ожидается квитанция",
  confirmed: "Подтверждено",
  rejected: "Отклонено",
};
export function ReceiptWorkspace({
  doc,
  initialVersion,
}: {
  doc: Receipt;
  initialVersion: number | null;
}) {
  const profile = useProfile();
  const allowed = profile.permissions.includes("operate_stock");
  const [baseline, setBaseline] = useState(doc);
  const [lines, setLines] = useState(() => initialLines(doc));
  const [dirty, setDirty] = useState(false);
  const [mapping, setMapping] = useState<{
    code: string;
    supplier: number | null;
  } | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [version, setVersion] = useState<number | null>(initialVersion);
  const [cancelReason, setCancelReason] = useState("");
  const [notice, setNotice] = useState("");
  const cmd = useCommand();
  const cache = useQueryClient();
  useUnsaved(dirty);
  const catalog = useQuery({
    queryKey: ["receipt-catalog"],
    queryFn: async ({ signal }) => {
      const all: z.infer<typeof productSchema>[] = [];
      for (let offset = 0; ; offset += 100) {
        const page = await api(
          `/products?limit=100&offset=${offset}`,
          z.array(productSchema),
          { signal },
        );
        all.push(...page);
        if (page.length < 100) return all;
      }
    },
  });
  const suppliers = useQuery({
    queryKey: ["receipt-suppliers"],
    queryFn: async ({ signal }) => {
      const all: z.infer<typeof supplierSchema>[] = [];
      for (let offset = 0; ; offset += 100) {
        const page = await api(
          `/suppliers?offset=${offset}&limit=100`,
          z.array(supplierSchema),
          { signal },
        );
        all.push(...page);
        if (page.length < 100) return all;
      }
    },
  });
  const supplier = suppliers.data?.find((s) => s.id === doc.supplier_id);
  const products = new Map((catalog.data ?? []).map((p) => [p.id, p]));
  let invalid = "";
  try {
    checks(baseline, lines, products);
  } catch (error) {
    invalid = error instanceof Error ? error.message : "Проверьте сверку.";
  }
  const loadingProducts = catalog.isPending || catalog.isError;
  const missing601 =
    lines.some((l) => l.scans.some((s) => s.result === "accepted")) &&
    !doc.notification;
  const draft = doc.status === "draft" && allowed;
  async function fresh() {
    const next = await api(`/documents/${doc.id}`, receiptSchema);
    cache.setQueryData(["document", String(doc.id)], next);
    return next;
  }
  function adopt(next: Receipt) {
    setBaseline(next);
    setLines(initialLines(next));
    setDirty(false);
  }
  function change(index: number, patch: Partial<LineInput>) {
    setLines((current) =>
      current.map((l, i) => (i === index ? { ...l, ...patch } : l)),
    );
    setDirty(true);
    setNotice("");
  }
  const exchange = doc.exchange;
  return (
    <section aria-label="Приёмка поступления">
      <div className={styles.exchange}>
        <div>
          <h2>
            {supplier?.name ??
              `Поставщик № ${doc.supplier_id ?? "не определён"}`}
          </h2>
          {exchange && (
            <div className={styles.exchangeStatus}>
              МДЛП{" "}
              <Badge state={exchange.status}>
                {exchangeNames[exchange.status]}
              </Badge>
            </div>
          )}
          {doc.notification && (
            <details>
              <summary>
                Уведомление 601
                {doc.notification.missing_sgtins.length ||
                doc.notification.unexpected_sgtins.length
                  ? " · Есть расхождения"
                  : ""}
              </summary>
              <p>№ {doc.notification.external_id}</p>
              <p>
                Не предъявлены по 601:{" "}
                {doc.notification.missing_sgtins.join(", ") || "Нет"}
              </p>
              <p>
                Посторонние по 601:{" "}
                {doc.notification.unexpected_sgtins.join(", ") || "Нет"}
              </p>
            </details>
          )}
          {missing601 && draft && (
            <p role="alert">Для проведения дождитесь уведомления 601.</p>
          )}
          {doc.lines.some((l) => l.missing_sgtins.length > 0) && (
            <details>
              <summary>Недостающие коды из XML</summary>
              {doc.lines.map(
                (l) =>
                  l.missing_sgtins.length > 0 && (
                    <p key={l.id}>
                      Строка {l.number} ·{" "}
                      <code>{l.missing_sgtins.join(", ")}</code>
                    </p>
                  ),
              )}
            </details>
          )}
        </div>
        <div className={styles.actions}>
          <button
            disabled={cmd.busy}
            onClick={() =>
              void cmd.run(async () => {
                await fresh();
                setNotice("Статус обновлён.");
              })
            }
          >
            <RefreshCw aria-hidden="true" />
            Обновить статус
          </button>
          {allowed &&
            doc.status === "posted" &&
            exchange &&
            ["ready", "rejected"].includes(exchange.status) && (
              <button
                className={styles.primary}
                disabled={cmd.busy}
                onClick={() => {
                  if (confirm("Отправить принятые коды в МДЛП (701)?"))
                    void cmd.run(async () => {
                      await api(
                        `/receipts/${doc.id}/send-701`,
                        exchangeSchema,
                        {
                          method: "POST",
                        },
                      );
                      await fresh();
                    });
                }}
              >
                Отправить 701
              </button>
            )}
        </div>
      </div>
      {exchange?.diagnostic && <p role="status">{exchange.diagnostic}</p>}
      {exchange?.answer && (
        <p>
          Квитанция: {moment(exchange.answer.answered_at)} ·{" "}
          {exchange.answer.reason ?? exchangeNames[exchange.answer.result]}
        </p>
      )}
      {version !== null && <p>Версия файла: {version}</p>}
      {notice && <p role="status">{notice}</p>}
      {cmd.error !== null && <ErrorNotice error={cmd.error} />}
      {draft && (
        <>
          {dirty && <p>Есть несохранённые изменения</p>}
          {(doc.revision !== baseline.revision ||
            (cmd.error instanceof ApiError &&
              cmd.error.code === "stale_revision")) && (
            <p role="alert">
              Документ изменён. Сохраните сведения для сравнения и загрузите
              свежую версию.
            </p>
          )}
          {(doc.revision !== baseline.revision ||
            cmd.error instanceof ApiError) && (
            <button
              disabled={cmd.busy}
              onClick={() => {
                if (
                  !dirty ||
                  confirm("Загрузить свежую версию и потерять ввод?")
                )
                  void cmd.run(async () => {
                    adopt(await fresh());
                    setNotice("Сверка без несохранённых изменений");
                  });
              }}
            >
              Загрузить свежую сверку
            </button>
          )}
          <form
            id="receipt-checks"
            onSubmit={(e) => {
              e.preventDefault();
              void cmd.run(async () => {
                const body = checks(baseline, lines, products);
                const next = await api(
                  `/receipts/${doc.id}/checks`,
                  receiptSchema,
                  { method: "PUT", body: JSON.stringify(body) },
                );
                adopt(next);
                cache.setQueryData(["document", String(doc.id)], next);
                setNotice("Сверка сохранена.");
              });
            }}
          >
            <fieldset disabled={cmd.busy} className={styles.receiptFieldset}>
              {lines.map((l, i) => {
                const source = baseline.lines[i];
                return (
                  <section className={styles.receiptLine} key={l.id}>
                    <h3>
                      Строка {l.number}: {source.source_name}
                    </h3>
                    <div className={styles.grid}>
                      <p>
                        Заявлено: <strong>{source.declared}</strong>
                      </p>
                      <Field label={`Предъявлено, строка ${l.number}`}>
                        <input
                          type="number"
                          min="0"
                          step="1"
                          required
                          value={l.presented}
                          onChange={(e) =>
                            change(i, { presented: e.target.value })
                          }
                        />
                      </Field>
                      <Field label={`Принято, строка ${l.number}`}>
                        <input
                          type="number"
                          min="0"
                          step="1"
                          required
                          max={Math.min(
                            source.declared,
                            Number(l.presented) || 0,
                          )}
                          value={l.accepted}
                          onChange={(e) =>
                            change(i, { accepted: e.target.value })
                          }
                        />
                      </Field>
                    </div>
                    <div className={styles.grid}>
                      <ProductSelect
                        value={l.product}
                        selected={products.get(Number(l.product))}
                        onChange={(product) => change(i, { product })}
                      />
                      <Field label={`Причина расхождения, строка ${l.number}`}>
                        <input
                          maxLength={100}
                          value={l.reason}
                          onChange={(e) =>
                            change(i, { reason: e.target.value })
                          }
                        />
                      </Field>
                    </div>{" "}
                    {source.external_code && (
                      <div className={styles.mapping}>
                        Код поставщика: <code>{source.external_code}</code>{" "}
                        <button
                          type="button"
                          onClick={() =>
                            setMapping({
                              code: source.external_code ?? "",
                              supplier: doc.supplier_id,
                            })
                          }
                        >
                          Сопоставить код строки {l.number}
                        </button>
                      </div>
                    )}
                    <h4>Принятые партии</h4>
                    {l.lots.length === 0 && (
                      <small>
                        Для товара без серии и срока партия создаётся
                        автоматически.
                      </small>
                    )}
                    {l.lots.map((p, j) => (
                      <div className={styles.lotGrid} key={p.key}>
                        <Field label={`Серия ${j + 1}, строка ${l.number}`}>
                          <input
                            value={p.number}
                            onChange={(e) =>
                              change(i, {
                                lots: l.lots.map((x) =>
                                  x.key === p.key
                                    ? { ...x, number: e.target.value }
                                    : x,
                                ),
                              })
                            }
                          />
                        </Field>
                        <Field label={`Срок ${j + 1}, строка ${l.number}`}>
                          <input
                            type="date"
                            min={pointDay()}
                            disabled={l.accepted === "0"}
                            value={p.expiry}
                            onChange={(e) =>
                              change(i, {
                                lots: l.lots.map((x) =>
                                  x.key === p.key
                                    ? { ...x, expiry: e.target.value }
                                    : x,
                                ),
                              })
                            }
                          />
                        </Field>
                        <Field
                          label={`Количество партии ${j + 1}, строка ${l.number}`}
                        >
                          <input
                            type="number"
                            min="1"
                            required={Number(l.accepted) > 0}
                            disabled={l.accepted === "0"}
                            value={p.accepted}
                            onChange={(e) =>
                              change(i, {
                                lots: l.lots.map((x) =>
                                  x.key === p.key
                                    ? { ...x, accepted: e.target.value }
                                    : x,
                                ),
                              })
                            }
                          />
                        </Field>
                        <button
                          className={styles.remove}
                          title="Удалить партию"
                          aria-label={`Удалить партию ${j + 1}`}
                          type="button"
                          onClick={() => {
                            if (
                              confirm(
                                "Удалить партию? Связанные сканы потребуется распределить заново.",
                              )
                            )
                              change(i, {
                                lots: l.lots.filter((x) => x.key !== p.key),
                              });
                          }}
                        >
                          <Trash2 aria-hidden="true" />
                        </button>
                      </div>
                    ))}
                    <button
                      type="button"
                      onClick={() =>
                        change(i, {
                          lots: [
                            ...l.lots,
                            {
                              key: crypto.randomUUID(),
                              number: "",
                              expiry: "",
                              accepted: "",
                            },
                          ],
                        })
                      }
                    >
                      Добавить партию, строка {l.number}
                    </button>
                    <Scanner
                      line={l}
                      onChange={(scans) => change(i, { scans })}
                    />
                  </section>
                );
              })}
              <p role="status">
                {invalid ||
                  (loadingProducts
                    ? "Загружаем реквизиты фасовок…"
                    : "Все строки заполнены")}
              </p>
              {catalog.error && (
                <ErrorNotice
                  error={catalog.error}
                  retry={() => void catalog.refetch()}
                />
              )}
            </fieldset>
          </form>
          <div className={styles.toolbar}>
            <button
              type="submit"
              form="receipt-checks"
              className={!dirty ? styles.secondary : undefined}
              disabled={cmd.busy || !!invalid || loadingProducts}
            >
              {cmd.busy ? "Сохраняем…" : "Сохранить сверку"}
            </button>
            <button
              className={!dirty && !invalid ? styles.primary : undefined}
              disabled={
                cmd.busy || dirty || !!invalid || missing601 || loadingProducts
              }
              onClick={() => {
                if (
                  confirm(
                    `Провести поступление? Принято по строкам: ${lines.map((l) => `${l.number}: ${l.accepted || "не введено"}`).join("; ")}.`,
                  )
                )
                  void cmd.run(async () => {
                    await api(`/receipts/${doc.id}/post`, documentSchema, {
                      method: "POST",
                      body: JSON.stringify({ revision: baseline.revision }),
                    });
                    adopt(await fresh());
                    setNotice("Поступление проведено.");
                  });
              }}
            >
              Провести поступление
            </button>
          </div>
          <details>
            <summary>Замена XML и отмена черновика</summary>
            <Field label="Новый XML">
              <input
                type="file"
                accept=".xml"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </Field>
            {file && (
              <p>
                {file.name} · {file.size} байт
              </p>
            )}
            <button
              disabled={cmd.busy || !file}
              onClick={() => {
                if (
                  file &&
                  confirm(
                    "Заменить XML? Сверка и несохранённый ввод будут сброшены.",
                  )
                )
                  void cmd.run(async () => {
                    const result = await api(
                      `/receipts/${doc.id}/replace-file?revision=${baseline.revision}`,
                      importedSchema,
                      {
                        method: "POST",
                        body: file,
                        headers: { "Content-Type": "application/xml" },
                      },
                    );
                    setVersion(result.file_version);
                    const url = new URL(location.href);
                    url.searchParams.set(
                      "file_version",
                      String(result.file_version),
                    );
                    history.replaceState(history.state, "", url);
                    adopt(await fresh());
                  });
              }}
            >
              Заменить файл
            </button>
            <Field label="Причина отмены">
              <input
                value={cancelReason}
                onChange={(e) => setCancelReason(e.target.value)}
                maxLength={100}
              />
            </Field>
            <button
              disabled={cmd.busy || !cancelReason.trim()}
              onClick={() => {
                if (
                  confirm(
                    "Отменить черновик? Провести его после отмены нельзя.",
                  )
                )
                  void cmd.run(async () => {
                    await api(`/documents/${doc.id}/cancel`, documentSchema, {
                      method: "POST",
                      body: JSON.stringify({
                        revision: baseline.revision,
                        reason: cancelReason,
                      }),
                    });
                    adopt(await fresh());
                  });
              }}
            >
              Отменить документ
            </button>
          </details>
        </>
      )}
      {!draft &&
        doc.lines.map((l) => (
          <section className={styles.receiptLine} key={l.id}>
            <h3>
              Строка {l.number}: {l.source_name}
            </h3>
            <p>
              Заявлено {l.declared} · Предъявлено {l.presented ?? "—"} · Принято{" "}
              {l.accepted ?? "—"}
            </p>
            {l.reason && <p>{l.reason}</p>}
            {l.lots.map((p) => (
              <p key={p.id}>
                <Link href={`/stock/history?lot_id=${p.id}`}>
                  Партия № {p.id}
                </Link>{" "}
                · {p.series?.number ?? "Без серии"} ·{" "}
                {p.series?.expiry ? day(p.series.expiry) : "Без срока"} ·
                принято {p.accepted}
              </p>
            ))}
            {l.scans.length > 0 && (
              <details>
                <summary>Наблюдения: {l.scans.length}</summary>
                {l.scans.map((scan, i) => (
                  <p key={i}>
                    <code>
                      {scan.raw.replaceAll("\u001d", "␝") || "Не читается"}
                    </code>{" "}
                    ·{" "}
                    {scan.result === "accepted"
                      ? "Принято"
                      : scan.result === "repeat"
                        ? "Повтор чтения"
                        : "Отклонено"}{" "}
                    {scan.reason && " · " + scan.reason}
                  </p>
                ))}
              </details>
            )}
          </section>
        ))}
      {mapping && (
        <Mapping
          onMapped={(saved) => {
            if (
              saved.source === "supplier" &&
              saved.supplier_id === doc.supplier_id &&
              saved.code === mapping.code
            ) {
              setLines((current) =>
                current.map((line) =>
                  baseline.lines.find((source) => source.id === line.id)
                    ?.external_code === saved.code
                    ? { ...line, product: String(saved.product_id) }
                    : line,
                ),
              );
              setDirty(true);
            }
          }}
          initialSource="supplier"
          initialCode={mapping.code}
          initialSupplier={mapping.supplier}
          onClose={() => setMapping(null)}
        />
      )}
    </section>
  );
}
function Scanner({
  line,
  onChange,
}: {
  line: LineInput;
  onChange: (scans: ScanInput[]) => void;
}) {
  const [raw, setRaw] = useState("");
  const [result, setResult] = useState<ScanInput["result"]>("accepted");
  const [reason, setReason] = useState("");
  const [lotKey, setLotKey] = useState("");
  const [notice, setNotice] = useState("");
  function add() {
    onChange([
      ...line.scans,
      {
        key: crypto.randomUUID(),
        raw,
        result,
        reason,
        lotKey: lotKey || line.lots[0]?.key || "",
      },
    ]);
    setNotice(
      `Добавлено: ${result === "accepted" ? "принято" : result === "repeat" ? "повтор чтения" : "отклонено"}. Наблюдений: ${line.scans.length + 1}`,
    );
    setRaw("");
  }
  return (
    <details>
      <summary>
        Сканирование, строка {line.number} · наблюдений{" "}
        {line.scans.filter((s) => s.result !== "repeat").length}
      </summary>
      <div className={styles.grid}>
        <Field label={`Сканер, строка ${line.number}`}>
          <input
            value={raw}
            maxLength={512}
            onChange={(e) => setRaw(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                add();
              }
            }}
          />
        </Field>
        <Field label="Решение следующего скана">
          <select
            value={result}
            onChange={(e) =>
              setResult(
                e.target.value === "rejected"
                  ? "rejected"
                  : e.target.value === "repeat"
                    ? "repeat"
                    : "accepted",
              )
            }
          >
            <option value="accepted">Принято</option>
            <option value="rejected">Отклонено</option>
            <option value="repeat">Повтор чтения</option>
          </select>
        </Field>
        <Field label="Причина отклонения следующего скана">
          <input value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <Field label="Партия следующего скана">
          <select value={lotKey} onChange={(e) => setLotKey(e.target.value)}>
            <option value="">Первая партия</option>
            {line.lots.map((p, i) => (
              <option key={p.key} value={p.key}>
                {i + 1}: {p.number} · {p.expiry}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <button type="button" onClick={add}>
        Добавить наблюдение
      </button>
      <p role="status">{notice}</p>
      {line.scans.map((s, i) => (
        <details className={styles.scan} key={s.key}>
          <summary>
            <code>{s.raw.replaceAll("\u001d", "␝") || "Не читается"}</code> ·{" "}
            {s.result === "accepted"
              ? "Принято"
              : s.result === "repeat"
                ? "Повтор"
                : "Отклонено"}
          </summary>
          <div className={styles.grid}>
            <Field label={`Код наблюдения ${i + 1}`}>
              <input
                value={s.raw}
                onChange={(e) =>
                  onChange(
                    line.scans.map((x) =>
                      x.key === s.key ? { ...x, raw: e.target.value } : x,
                    ),
                  )
                }
              />
            </Field>
            <Field label={`Решение наблюдения ${i + 1}`}>
              <select
                value={s.result}
                onChange={(e) => {
                  const result =
                    e.target.value === "rejected"
                      ? "rejected"
                      : e.target.value === "repeat"
                        ? "repeat"
                        : "accepted";
                  onChange(
                    line.scans.map((x) =>
                      x.key === s.key ? { ...x, result } : x,
                    ),
                  );
                }}
              >
                <option value="accepted">Принято</option>
                <option value="rejected">Отклонено</option>
                <option value="repeat">Повтор чтения</option>
              </select>
            </Field>
            <Field label={`Причина наблюдения ${i + 1}`}>
              <input
                value={s.reason}
                onChange={(e) =>
                  onChange(
                    line.scans.map((x) =>
                      x.key === s.key ? { ...x, reason: e.target.value } : x,
                    ),
                  )
                }
              />
            </Field>
            <Field label={`Партия наблюдения ${i + 1}`}>
              <select
                value={s.lotKey}
                onChange={(e) =>
                  onChange(
                    line.scans.map((x) =>
                      x.key === s.key ? { ...x, lotKey: e.target.value } : x,
                    ),
                  )
                }
              >
                <option value="">Выберите партию</option>
                {line.lots.map((p, j) => (
                  <option key={p.key} value={p.key}>
                    {j + 1}: {p.number} · {p.expiry}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <button
            className={styles.remove}
            type="button"
            onClick={() => onChange(line.scans.filter((x) => x.key !== s.key))}
          >
            Удалить наблюдение {i + 1}
          </button>
        </details>
      ))}
    </details>
  );
}
