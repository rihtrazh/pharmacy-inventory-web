"use client";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";
import Link from "next/link";
import { Guard, useProfile } from "@/features/auth/provider";
import { api } from "@/shared/api/client";
import { documentSchema } from "@/shared/api/schemas";
import {
  expirySchema,
  expiryCheckSchema,
  fullDocumentSchema,
  disposalSchema,
} from "@/shared/api/stage4";
import { Archive as ArchiveIcon } from "lucide-react";
import styles from "@/shared/ui/workspace.module.css";
import {
  PageHeader,
  Field,
  Rows,
  Pager,
  ErrorNotice,
} from "@/shared/ui/common";
import { Editor } from "@/shared/ui/editor";
import { day, moment, kinds } from "@/shared/lib/format";
import { lotOrigins } from "@/features/operations/origins";
import { zoneName, HistoricalLotPicker } from "@/features/operations/pickers";
export function Expiry() {
  return (
    <Guard>
      <Content />
    </Guard>
  );
}
function Content() {
  const allowed = useProfile().permissions.includes("operate_stock");
  const [mode, setMode] = useState("warning");
  const [horizon, setHorizon] = useState("");
  const [offset, setOffset] = useState(0);
  const [target, setTarget] = useState<z.infer<typeof expirySchema> | null>(
    null,
  );
  const params = new URLSearchParams({
    mode,
    offset: String(offset),
    limit: "50",
  });
  if (mode === "warning" && horizon) params.set("horizon_days", horizon);
  const query = useQuery({
    queryKey: ["expiring", params.toString()],
    queryFn: ({ signal }) =>
      api(`/stock/expiring?${params}`, z.array(expirySchema), { signal }),
  });
  return (
    <>
      <PageHeader title="Сроки годности">
        <Link href="/stock/expiry-checks">
          <ArchiveIcon aria-hidden="true" />
          Архив проверок
        </Link>
      </PageHeader>
      <nav className={styles.actions} aria-label="Режим сроков">
        {Object.entries({
          expired: "Просрочено",
          warning: "Приближается срок",
          medicine_six_months: "Лекарства: менее 6 месяцев",
        }).map(([value, label]) => (
          <button
            type="button"
            key={value}
            aria-pressed={mode === value}
            onClick={() => {
              setMode(value);
              setOffset(0);
            }}
          >
            {label}
          </button>
        ))}
      </nav>
      {mode === "warning" && (
        <Field label="Дней до истечения срока">
          <input
            type="number"
            min="0"
            step="1"
            placeholder="По настройке пункта"
            value={horizon}
            onChange={(e) => {
              setHorizon(e.target.value);
              setOffset(0);
            }}
          />
        </Field>
      )}
      {query.isFetching && <p role="status">Загрузка сроков…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data?.length === 0 && (
        <p>Подходящих партий на этой странице нет.</p>
      )}
      {query.data && (
        <Rows
          headers={[
            "Товар / партия",
            "Поступление",
            "Серия / срок",
            "Дата расчёта",
            "Зона / количество",
            "Действия",
          ]}
          rows={query.data.map((p) => ({
            key: `${p.lot_id}-${p.zone}`,
            cells: [
              `${p.name} · ${p.packaging} · партия ${p.lot_id}`,
              <Link key="receipt" href={`/documents/${p.receipt_id}`}>
                {p.invoice_number}
              </Link>,
              `${p.series_number ?? "—"} / ${day(p.expiry)}`,
              day(p.as_of),
              `${zoneName(p.zone)} · ${p.on_hand}`,
              <div key="actions" className={styles.expiryActions}>
                {p.needs_transfer && (
                  <strong className={styles.restricted}>
                    Требуется карантин
                  </strong>
                )}
                {allowed && (
                  <>
                    <button
                      aria-label={`Зафиксировать проверку партии ${p.lot_id}`}
                      onClick={() => setTarget(p)}
                    >
                      Осмотр
                    </button>
                    <Link
                      href={`/documents/new/transfer?product_id=${p.product_id}&lot_id=${p.lot_id}&zone=${p.zone}`}
                    >
                      Переместить
                    </Link>
                    <Link
                      href={`/documents/new/write_off?product_id=${p.product_id}&lot_id=${p.lot_id}&zone=${p.zone}`}
                    >
                      Списать
                    </Link>
                  </>
                )}
                <Link
                  href={`/stock/expiry-checks?lot_id=${p.lot_id}&zone=${p.zone}`}
                >
                  Архив
                </Link>
              </div>,
            ],
          }))}
        />
      )}
      <Pager
        offset={offset}
        count={query.data?.length ?? 0}
        onChange={setOffset}
      />
      {target && (
        <CheckEditor
          lot={target.lot_id}
          zone={target.zone}
          title={target.name}
          onClose={() => setTarget(null)}
        />
      )}
    </>
  );
}
async function eligibleActions(lot: number, zone: string, signal: AbortSignal) {
  const choices: z.infer<typeof documentSchema>[] = [];
  for (const kind of ["transfer", "write_off"])
    for (let offset = 0; ; offset += 100) {
      const docs = await api(
        `/documents?status=posted&kind=${kind}&offset=${offset}&limit=100`,
        z.array(documentSchema),
        { signal },
      );
      for (const doc of docs) {
        const full = await api(`/documents/${doc.id}`, fullDocumentSchema, {
          signal,
        });
        const parsed = disposalSchema.safeParse(full.operation);
        if (
          parsed.success &&
          parsed.data.from_zone === zone &&
          parsed.data.lines.some((l) => l.lot_id === lot)
        )
          choices.push(doc);
      }
      if (docs.length < 100) break;
    }
  return choices;
}
function CheckEditor({
  lot,
  zone,
  title,
  onClose,
  checkId,
}: {
  lot: number;
  zone: string;
  title: string;
  onClose: () => void;
  checkId?: number;
}) {
  const query = useQuery({
    queryKey: ["expiry-actions", lot, zone],
    queryFn: ({ signal }) => eligibleActions(lot, zone, signal),
  });
  if (query.isPending)
    return (
      <p role="status">
        Загрузка документов действия… <button onClick={onClose}>Закрыть</button>
      </p>
    );
  if (query.error)
    return (
      <>
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
        <button onClick={onClose}>Закрыть</button>
      </>
    );
  if (checkId && query.data.length === 0)
    return (
      <p role="status">
        Нет проведённых перемещений или списаний из этой партии и зоны.{" "}
        <button onClick={onClose}>Закрыть</button>
      </p>
    );
  return (
    <Editor
      title={checkId ? "Привязать действие к проверке" : "Осмотр: " + title}
      path={checkId ? `/expiry-checks/${checkId}/action` : "/expiry-checks"}
      method={checkId ? "PUT" : "POST"}
      schema={expiryCheckSchema}
      onClose={onClose}
      initial={
        checkId ? undefined : { lot_id: lot, zone, action_document_id: "" }
      }
      fields={[
        ...(!checkId
          ? [
              {
                name: "lot_id",
                label: "Партия",
                type: "number" as const,
                options: { [lot]: `Партия ${lot}` },
              },
              {
                name: "zone",
                label: "Зона",
                options: { [zone]: zoneName(zone) },
              },
              {
                name: "result",
                label: "Результат фактической проверки",
                required: true,
                maxLength: 100,
              },
            ]
          : []),
        {
          name: "action_document_id",
          label: "Проведённое действие",
          type: "number",
          nullable: !checkId,
          required: !!checkId,
          options: {
            ...(!checkId ? { "": "Без действия, привязать позже" } : {}),
            ...Object.fromEntries(
              query.data.map((d) => [
                d.id,
                `${kinds[d.kind]} № ${d.id} · ${moment(d.posted_at)}`,
              ]),
            ),
          },
        },
      ]}
    />
  );
}
export function ExpiryArchive() {
  return (
    <Guard>
      <Suspense fallback={<p>Загрузка…</p>}>
        <Archive />
      </Suspense>
    </Guard>
  );
}
function Archive() {
  const search = useSearchParams();
  const allowed = useProfile().permissions.includes("operate_stock");
  const [lot, setLot] = useState(search.get("lot_id") ?? "");
  const [zone, setZone] = useState(search.get("zone") ?? "");
  const [offset, setOffset] = useState(0);
  const [target, setTarget] = useState<z.infer<
    typeof expiryCheckSchema
  > | null>(null);
  const params = new URLSearchParams({ offset: String(offset), limit: "50" });
  if (lot) params.set("lot_id", lot);
  if (zone) params.set("zone", zone);
  const query = useQuery({
    queryKey: ["expiry-checks", params.toString()],
    queryFn: ({ signal }) =>
      api(`/expiry-checks?${params}`, z.array(expiryCheckSchema), { signal }),
  });
  const lotIds = [...new Set(query.data?.map((check) => check.lot_id) ?? [])];
  const origins = useQuery({
    queryKey: ["expiry-check-origins", lotIds],
    queryFn: ({ signal }) => lotOrigins(lotIds, signal),
    enabled: lotIds.length > 0,
  });
  return (
    <>
      <Link href="/stock/expiring">К срокам годности</Link>
      <h1>Архив проверок сроков</h1>
      {lot && <p>Партия № {lot}</p>}
      <details>
        <summary>Выбрать партию из поступления</summary>
        <HistoricalLotPicker
          onPick={(id) => {
            setLot(String(id));
            setOffset(0);
          }}
        />
      </details>
      {lot && (
        <button
          onClick={() => {
            setLot("");
            setOffset(0);
          }}
        >
          Все партии
        </button>
      )}
      <Field label="Зона проверки">
        <select
          value={zone}
          onChange={(e) => {
            setZone(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">Все зоны</option>
          <option value="main">Основная</option>
          <option value="quarantine">Карантин</option>
        </select>
      </Field>
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.isFetching && <p role="status">Загрузка проверок…</p>}
      {origins.error && (
        <ErrorNotice
          error={origins.error}
          retry={() => void origins.refetch()}
        />
      )}
      {query.data?.length === 0 && <p>Проверок на этой странице нет.</p>}
      {query.data && (
        <Rows
          headers={[
            "Дата / сотрудник",
            "Партия / зона",
            "Результат",
            "Действие",
          ]}
          rows={query.data.map((c) => ({
            key: c.id,
            cells: [
              `${moment(c.checked_at)} · сотрудник ${c.checked_by}`,
              <span key="lot">
                {(() => {
                  const origin = origins.data?.find(
                    (p) => p.lot_id === c.lot_id,
                  );
                  return origin
                    ? `${origin.name} · ${origin.series ?? "Без серии"} · ${day(origin.expiry)} · ${origin.invoice} · `
                    : "";
                })()}
                Партия {c.lot_id} · {zoneName(c.zone)}
              </span>,
              c.result,
              c.action_document_id ? (
                <Link key="doc" href={`/documents/${c.action_document_id}`}>
                  Документ № {c.action_document_id}
                </Link>
              ) : allowed ? (
                <button key="attach" onClick={() => setTarget(c)}>
                  Привязать действие к проверке {c.id}
                </button>
              ) : (
                "Не привязано"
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
      {target && (
        <CheckEditor
          lot={target.lot_id}
          zone={target.zone}
          title=""
          checkId={target.id}
          onClose={() => setTarget(null)}
        />
      )}
    </>
  );
}
