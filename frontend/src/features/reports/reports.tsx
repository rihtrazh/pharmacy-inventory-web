"use client";
import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Guard } from "@/features/auth/provider";
import { api, download } from "@/shared/api/client";
import { replenishmentSchema } from "@/shared/api/stage3";
import { useCommand } from "@/shared/lib/command";
import { Download } from "lucide-react";
import styles from "@/shared/ui/workspace.module.css";
import {
  PageHeader,
  Refresh,
  Rows,
  ErrorNotice,
  Field,
} from "@/shared/ui/common";
export function Replenishment() {
  return (
    <Guard permission="replenishment">
      <ReplenishmentContent />
    </Guard>
  );
}
function ReplenishmentContent() {
  const cmd = useCommand();
  const query = useQuery({
    queryKey: ["replenishment"],
    queryFn: ({ signal }) =>
      api("/reports/replenishment", replenishmentSchema, { signal }),
  });
  return (
    <>
      <Link href="/stock">К остаткам</Link>
      <PageHeader title="Пополнение">
        <Refresh busy={query.isFetching} onClick={() => void query.refetch()} />
        <button
          className={styles.primary}
          disabled={cmd.busy}
          onClick={() =>
            void cmd.run(() =>
              download("/reports/replenishment.csv", "пополнение.csv"),
            )
          }
        >
          <Download aria-hidden="true" />
          Скачать заявку CSV
        </button>
      </PageHeader>
      {cmd.error !== null && <ErrorNotice error={cmd.error} />}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.isFetching && <p role="status">Загрузка…</p>}
      {query.data?.length === 0 && (
        <p>Пополнение не требуется по установленным нормам.</p>
      )}
      {query.data && (
        <Rows
          headers={["Товар", "Фасовка", "Норма", "Доступно", "Пополнить"]}
          rows={query.data.map((p) => ({
            key: p.product_id,
            cells: [
              <Link key="p" href={`/stock/${p.product_id}`}>
                {p.name}
              </Link>,
              p.packaging,
              p.target_stock,
              p.available,
              p.required,
            ],
          }))}
        />
      )}
    </>
  );
}
export function Accounting() {
  return (
    <Guard permission="accounting_export">
      <AccountingContent />
    </Guard>
  );
}
function AccountingContent() {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const cmd = useCommand();
  return (
    <>
      <Link href="/documents">К документам</Link>
      <h1>Реестр для бухгалтерии</h1>
      <p>Выберите даты проведения документов по московскому времени.</p>
      <form
        className={styles.inlineForm}
        onSubmit={(e) => {
          e.preventDefault();
          void cmd.run(async () => {
            if (from > to) throw Error("Дата начала позже даты окончания.");
            await download(
              `/reports/accounting.csv?date_from=${from}&date_to=${to}`,
              "реестр.csv",
            );
          });
        }}
      >
        <Field label="Дата от">
          <input
            type="date"
            required
            value={from}
            onChange={(e) => setFrom(e.target.value)}
          />
        </Field>
        <Field label="Дата до">
          <input
            type="date"
            required
            min={from}
            value={to}
            onChange={(e) => setTo(e.target.value)}
          />
        </Field>
        <button disabled={cmd.busy} type="submit">
          Скачать реестр CSV
        </button>
      </form>
      {cmd.error !== null && <ErrorNotice error={cmd.error} />}
    </>
  );
}
