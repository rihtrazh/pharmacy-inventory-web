"use client";
import {
  cloneElement,
  useId,
  useState,
  type ReactElement,
  type ReactNode,
} from "react";
import {
  ChevronLeft,
  ChevronRight,
  Search,
  SlidersHorizontal,
  RefreshCw,
  X,
  CircleCheck,
  CircleDashed,
  CircleAlert,
} from "lucide-react";
import styles from "./workspace.module.css";
export function Brand() {
  return (
    <svg
      className={styles.mark}
      aria-hidden="true"
      viewBox="0 0 36 36"
      fill="none"
    >
      <rect width="36" height="36" rx="11" fill="currentColor" />
      <path
        d="M14 8a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v6h6a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-6v6a1 1 0 0 1-1 1h-6a1 1 0 0 1-1-1v-6H8a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1h6z"
        fill="#fff"
      />
      <path
        d="m14 18 2.8 2.8 5-5.6"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
export function PageHeader({
  title,
  children,
}: {
  title: string;
  children?: ReactNode;
}) {
  return (
    <header className={styles.pageHeader}>
      <h1>{title}</h1>
      {children && <div className={styles.actions}>{children}</div>}
    </header>
  );
}
export function Refresh({
  onClick,
  busy,
}: {
  onClick: () => void;
  busy: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy}
      aria-label="Обновить"
      title="Обновить"
    >
      <RefreshCw aria-hidden="true" />
    </button>
  );
}
export function Badge({
  state,
  children,
}: {
  state: string;
  children: ReactNode;
}) {
  const positive = ["posted", "confirmed", "active"].includes(state);
  const warning = [
    "draft",
    "review",
    "waiting",
    "ready",
    "quarantine",
  ].includes(state);
  const negative = ["rejected", "expired", "cancelled"].includes(state);
  const Icon = positive
    ? CircleCheck
    : negative || state === "review"
      ? CircleAlert
      : CircleDashed;
  return (
    <span
      className={styles.badge}
      data-tone={
        positive
          ? "positive"
          : negative
            ? "negative"
            : warning
              ? "warning"
              : "neutral"
      }
    >
      <Icon aria-hidden="true" />
      {children}
    </span>
  );
}
export function ErrorNotice({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  return (
    <div role="alert" className={styles.error}>
      {error instanceof Error
        ? error.message
        : "Не удалось выполнить действие."}
      {retry && (
        <button type="button" onClick={retry}>
          Повторить загрузку
        </button>
      )}
    </div>
  );
}
export function Field({
  label,
  children,
}: {
  label: string;
  children: ReactElement<{ id?: string }>;
}) {
  const id = useId();
  return (
    <div className={styles.field}>
      <label htmlFor={id}>{label}</label>
      {cloneElement(children, { id })}
    </div>
  );
}
export function Pager({
  offset,
  count,
  onChange,
}: {
  offset: number;
  count: number;
  onChange: (n: number) => void;
}) {
  if (!offset && count < 50) return null;
  return (
    <nav aria-label="Страницы списка" className={styles.pager}>
      <button
        type="button"
        disabled={offset === 0}
        onClick={() => onChange(Math.max(0, offset - 50))}
      >
        <ChevronLeft aria-hidden="true" />
        Назад
      </button>
      <span>Страница {Math.floor(offset / 50) + 1}</span>
      <button
        type="button"
        disabled={count < 50}
        onClick={() => onChange(offset + 50)}
      >
        Далее
        <ChevronRight aria-hidden="true" />
      </button>
    </nav>
  );
}
export function Filters({
  children,
  search,
  active,
  reset,
}: {
  children: ReactNode;
  search: ReactNode;
  active: number;
  reset: () => void;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <section className={styles.filters} aria-label="Фильтры списка">
      <div className={styles.searchBar}>
        <div className={styles.search}>
          <Search aria-hidden="true" />
          {search}
        </div>
        <button
          aria-label="Фильтры"
          aria-controls={id}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <SlidersHorizontal aria-hidden="true" />
          Фильтры{active > 0 && <span>{active}</span>}
        </button>
        {active > 0 && (
          <button onClick={reset}>
            <X aria-hidden="true" />
            Сбросить
          </button>
        )}
      </div>
      <div id={id} hidden={!open}>
        <div className={styles.grid}>{children}</div>
      </div>
    </section>
  );
}
export function Rows({
  headers,
  rows,
}: {
  headers: string[];
  rows: { key: number | string; cells: ReactNode[] }[];
}) {
  if (!rows.length) return null;
  return (
    <table className={styles.table} data-wide={headers.length > 5}>
      <thead>
        <tr>
          {headers.map((h) => (
            <th key={h} scope="col" data-label={h}>
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.key}>
            {row.cells.map((cell, i) => (
              <td key={headers[i]} data-label={headers[i]}>
                {cell}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
