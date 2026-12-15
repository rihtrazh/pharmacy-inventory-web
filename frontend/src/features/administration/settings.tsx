"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Guard } from "@/features/auth/provider";
import { api } from "@/shared/api/client";
import { settingsSchema } from "@/shared/api/schemas";
import styles from "@/shared/ui/workspace.module.css";
import { Editor } from "@/shared/ui/editor";
import { ErrorNotice } from "@/shared/ui/common";
export function Settings() {
  return (
    <Guard permission="manage_settings">
      <Content />
    </Guard>
  );
}
function Content() {
  const [edit, setEdit] = useState(false);
  const query = useQuery({
    queryKey: ["settings"],
    queryFn: ({ signal }) => api("/settings", settingsSchema, { signal }),
  });
  return (
    <>
      <h1>Настройки пункта</h1>
      {query.isPending && <p role="status">Загрузка…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data && (
        <section className={styles.panel}>
          <p>
            Место деятельности МДЛП:{" "}
            {query.data.mdlp_recipient_id ?? "Не задано"}
          </p>
          <p>
            Предупреждать об истечении срока за {query.data.expiry_warning_days}{" "}
            дней
          </p>

          <button className={styles.primary} onClick={() => setEdit(true)}>
            Изменить настройки
          </button>
          {edit && (
            <Editor
              title="Настройки пункта"
              path="/settings"
              method="PUT"
              schema={settingsSchema}
              initial={query.data}
              fields={[
                {
                  name: "mdlp_recipient_id",
                  label: "Место деятельности МДЛП",
                  nullable: true,
                },
                {
                  name: "expiry_warning_days",
                  label: "Горизонт предупреждения, дней",
                  type: "number",
                  required: true,
                },
              ]}
              onClose={() => setEdit(false)}
            />
          )}
        </section>
      )}
    </>
  );
}
