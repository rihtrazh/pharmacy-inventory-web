"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { X } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { api, ApiError } from "@/shared/api/client";
import { ErrorNotice, Field } from "./common";
import styles from "./workspace.module.css";
export type FieldSpec = {
  name: string;
  label: string;
  type?: "text" | "password" | "number" | "checkbox";
  required?: boolean;
  pattern?: string;
  options?: Record<string, string>;
  onSelect?: (value: string) => void;
  nullable?: boolean;
  maxLength?: number;
};
export function serialize(
  form: FormData,
  fields: FieldSpec[],
): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  for (const field of fields) {
    const value = form.get(field.name);
    if (field.type === "checkbox") result[field.name] = value === "on";
    else if (field.type === "password" && !value && !field.required) continue;
    else if (field.type === "number") {
      if (value === "" && field.nullable) result[field.name] = null;
      else {
        if (
          typeof value !== "string" ||
          !/^\d+$/.test(value) ||
          Number(value) > 2147483647
        )
          throw new Error("Проверьте целые количества.");
        result[field.name] = Number(value);
      }
    } else result[field.name] = field.nullable && value === "" ? null : value;
  }
  return result;
}
export function Editor({
  title,
  path,
  method,
  fields,
  initial,
  schema,
  onClose,
  onSaved,
  children,
}: {
  title: string;
  path: string;
  method: "POST" | "PUT";
  fields: FieldSpec[];
  initial?: Record<string, unknown>;
  schema: z.ZodType<unknown>;
  onClose: () => void;
  onSaved?: (value: unknown) => void;
  children?: ReactNode;
}) {
  const form = useRef<HTMLFormElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const lock = useRef(false);
  const dirty = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const cache = useQueryClient();
  useEffect(() => {
    const el = dialog.current;
    const trigger = document.activeElement;
    el?.showModal();
    const warning = (e: BeforeUnloadEvent) => {
      if (dirty.current) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", warning);
    return () => {
      el?.close();
      if (trigger instanceof HTMLElement && trigger.isConnected)
        trigger.focus();
      window.removeEventListener("beforeunload", warning);
    };
  }, []);
  function close() {
    if (
      !busy &&
      (!dirty.current ||
        confirm("Закрыть форму и потерять несохранённые изменения?"))
    )
      onClose();
  }
  return (
    <dialog
      ref={dialog}
      className={styles.dialog}
      aria-labelledby="editor-title"
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <div className={styles.toolbar}>
        <h2 id="editor-title">{title}</h2>
        <button onClick={close} disabled={busy} aria-label="Закрыть форму">
          <X aria-hidden="true" />
        </button>
      </div>
      <form
        ref={form}
        className={styles.form}
        onChange={() => {
          dirty.current = true;
        }}
        onSubmit={async (e) => {
          e.preventDefault();
          if (lock.current) return;
          lock.current = true;
          setBusy(true);
          setError(null);
          try {
            const body = serialize(new FormData(e.currentTarget), fields);
            const saved = await api(path, schema, {
              method,
              body: JSON.stringify(body),
            });
            onSaved?.(saved);
            dirty.current = false;
            await cache.invalidateQueries();
            onClose();
          } catch (err) {
            setError(err);
            if (err instanceof ApiError && err.field) {
              const field = form.current?.elements.namedItem(err.field);
              if (field instanceof HTMLElement) field.focus();
            }
          } finally {
            lock.current = false;
            setBusy(false);
          }
        }}
      >
        {children}
        {error !== null &&
          !(
            error instanceof ApiError &&
            fields.some((f) => f.name === error.field)
          ) && <ErrorNotice error={error} />}
        {fields.map((f) => (
          <Field key={f.name} label={f.label}>
            {f.options ? (
              <select
                name={f.name}
                onChange={(e) => f.onSelect?.(e.target.value)}
                required={f.required}
                aria-invalid={
                  error instanceof ApiError && error.field === f.name
                }
                aria-describedby={
                  error instanceof ApiError && error.field === f.name
                    ? "form-error"
                    : undefined
                }
                defaultValue={String(
                  initial?.[f.name] ?? Object.keys(f.options)[0],
                )}
              >
                {Object.entries(f.options).map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </select>
            ) : f.type === "checkbox" ? (
              <input
                type="checkbox"
                name={f.name}
                aria-invalid={
                  error instanceof ApiError && error.field === f.name
                }
                aria-describedby={
                  error instanceof ApiError && error.field === f.name
                    ? "form-error"
                    : undefined
                }
                defaultChecked={initial?.[f.name] === true}
              />
            ) : (
              <input
                name={f.name}
                aria-invalid={
                  error instanceof ApiError && error.field === f.name
                }
                aria-describedby={
                  error instanceof ApiError && error.field === f.name
                    ? "form-error"
                    : undefined
                }
                type={f.type ?? "text"}
                defaultValue={
                  typeof initial?.[f.name] === "string" ||
                  typeof initial?.[f.name] === "number"
                    ? String(initial[f.name])
                    : ""
                }
                required={f.required}
                pattern={f.pattern}
                min={f.type === "number" ? 0 : undefined}
                max={f.type === "number" ? 2147483647 : undefined}
                step={f.type === "number" ? 1 : undefined}
                maxLength={f.maxLength ?? (f.type === "password" ? 256 : 100)}
                autoComplete={
                  f.type === "password" ? "new-password" : undefined
                }
              />
            )}
          </Field>
        ))}
        {error instanceof ApiError &&
          fields.some((f) => f.name === error.field) && (
            <div id="form-error">
              <ErrorNotice error={error} />
            </div>
          )}
        <button type="submit" disabled={busy}>
          {busy ? "Сохраняем…" : "Сохранить"}
        </button>
      </form>
    </dialog>
  );
}
