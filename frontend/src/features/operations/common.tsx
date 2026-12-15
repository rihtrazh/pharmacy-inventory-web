"use client";
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@/shared/api/client";
import { documentSchema } from "@/shared/api/schemas";
import { fullDocumentSchema, type FullDocument } from "@/shared/api/stage4";
import { useCommand } from "@/shared/lib/command";
import styles from "@/shared/ui/workspace.module.css";
import { ErrorNotice, Field } from "@/shared/ui/common";
export function useDocumentCommand(id: number) {
  const cache = useQueryClient();
  const cmd = useCommand();
  function publish(doc: FullDocument) {
    cache.setQueryData(["document", String(id)], doc);
    return doc;
  }
  async function refresh() {
    return publish(await api(`/documents/${id}`, fullDocumentSchema));
  }
  return { ...cmd, publish, refresh };
}
export function DraftActions({
  doc,
  revision,
  dirty,
  busy,
  refresh,
  post,
  error,
}: {
  doc: FullDocument;
  revision: number;
  dirty: boolean;
  busy: boolean;
  refresh: () => void;
  post: () => void;
  error: unknown;
}) {
  return (
    <>
      <p>{dirty ? "Есть несохранённые изменения" : "Изменения сохранены"}</p>
      {doc.revision !== revision && (
        <p role="alert">
          Документ изменён другим сотрудником. Загрузите свежую версию перед
          сохранением.
        </p>
      )}
      {error !== null && <ErrorNotice error={error} />}
      <div className={styles.actions}>
        <button type="button" disabled={busy} onClick={refresh}>
          Загрузить свежую версию
        </button>
        <button
          className={styles.primary}
          type="button"
          disabled={busy || dirty}
          onClick={post}
        >
          Провести документ
        </button>
      </div>
    </>
  );
}
export function CancelDraft({
  doc,
  revision,
  disabled,
  onCancel,
  run,
}: {
  doc: FullDocument;
  revision: number;
  disabled: boolean;
  onCancel: () => Promise<void>;
  run: (action: () => Promise<void>) => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  return (
    <details>
      <summary>Отмена черновика</summary>
      <Field label="Причина отмены">
        <input
          value={reason}
          maxLength={100}
          onChange={(e) => setReason(e.target.value)}
        />
      </Field>
      <button
        className={styles.remove}
        type="button"
        disabled={disabled || !reason.trim()}
        onClick={() => {
          if (confirm("Отменить черновик?"))
            void run(async () => {
              await api(`/documents/${doc.id}/cancel`, documentSchema, {
                method: "POST",
                body: JSON.stringify({ revision, reason }),
              });
              await onCancel();
            });
        }}
      >
        Отменить документ
      </button>
    </details>
  );
}
