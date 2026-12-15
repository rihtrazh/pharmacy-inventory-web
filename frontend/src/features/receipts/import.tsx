"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { Guard } from "@/features/auth/provider";
import { api } from "@/shared/api/client";
import { importedSchema } from "@/shared/api/stage3";
import { useCommand } from "@/shared/lib/command";
import styles from "@/shared/ui/workspace.module.css";
import { ErrorNotice, Field } from "@/shared/ui/common";
export function ImportReceipt() {
  return (
    <Guard permission="operate_stock">
      <Content />
    </Guard>
  );
}
function Content() {
  const [file, setFile] = useState<File | null>(null);
  const cmd = useCommand();
  const router = useRouter();
  return (
    <>
      <Link href="/documents">К журналу</Link>
      <h1>Импорт поступления</h1>
      <section className={styles.panel}>
        <Field label="XML накладной">
          <input
            type="file"
            accept=".xml,application/xml,text/xml"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </Field>
        <button
          className={styles.primary}
          disabled={!file || cmd.busy}
          onClick={() =>
            void cmd.run(async () => {
              if (!file) return;
              const doc = await api("/receipts/import", importedSchema, {
                method: "POST",
                body: file,
                headers: { "Content-Type": "application/xml" },
              });
              router.push(
                `/documents/${doc.id}?file_version=${doc.file_version}`,
              );
            })
          }
        >
          {cmd.busy ? "Загружаем…" : "Загрузить накладную"}
        </button>
        {cmd.error !== null && (
          <>
            <ErrorNotice error={cmd.error} />
            <p>
              Если документ уже существует или связь прервалась, проверьте
              журнал перед повтором. Замена файла доступна в карточке черновика.
            </p>
          </>
        )}
      </section>
    </>
  );
}
