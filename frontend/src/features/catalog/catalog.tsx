"use client";
import { useState } from "react";
import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { z } from "zod";
import { api } from "@/shared/api/client";
import {
  productSchema,
  supplierSchema,
  employeeSchema,
  type Product,
  type Supplier,
  type Employee,
} from "@/shared/api/schemas";
import { Guard, useProfile } from "@/features/auth/provider";
import {
  Rows,
  Pager,
  Badge,
  PageHeader,
  Refresh,
  ErrorNotice,
} from "@/shared/ui/common";
import { Editor, type FieldSpec } from "@/shared/ui/editor";
import styles from "@/shared/ui/workspace.module.css";
import { Plus } from "lucide-react";
import { Mapping } from "./mapping";
const tracking = {
  plain: "Без серии и срока",
  expiry: "Со сроком",
  series_expiry: "Серия и срок",
  medicine: "Лекарство",
};
const productFields: FieldSpec[] = [
  { name: "name", label: "Название", required: true },
  { name: "form", label: "Форма", nullable: true },
  { name: "dosage", label: "Дозировка", nullable: true },
  { name: "packaging", label: "Фасовка", required: true },
  { name: "manufacturer", label: "Производитель", required: true },
  {
    name: "gtin",
    label: "GTIN (14 цифр)",
    pattern: "[0-9]{14}",
    nullable: true,
  },
  { name: "tracking", label: "Порядок учёта", options: tracking },
  { name: "marked", label: "Маркированный товар", type: "checkbox" },
  {
    name: "target_stock",
    label: "Норма (пусто — не задана)",
    type: "number",
    nullable: true,
  },
];
const supplierFields: FieldSpec[] = [
  { name: "name", label: "Название", required: true },
  { name: "inn", label: "ИНН", required: true, pattern: "[0-9]{10}|[0-9]{12}" },
  { name: "mdlp_sender_id", label: "Место деятельности МДЛП", nullable: true },
];
const employeeFields: FieldSpec[] = [
  { name: "login", label: "Логин", required: true },
  { name: "name", label: "Имя", required: true },
  {
    name: "role",
    label: "Роль",
    options: { pharmacist: "Фармацевт", manager: "Руководитель" },
  },
];
type Kind = "products" | "suppliers" | "users";
export function Catalog({ kind }: { kind: Kind }) {
  return (
    <Guard permission={kind === "users" ? "manage_users" : "view_warehouse"}>
      <List kind={kind} />
    </Guard>
  );
}
function List({ kind }: { kind: Kind }) {
  const profile = useProfile();
  const [offset, setOffset] = useState(0);
  const [editing, setEditing] = useState<
    Product | Supplier | Employee | "new" | null
  >(null);
  const [mapping, setMapping] = useState(false);
  const title =
    kind === "products"
      ? "Товары"
      : kind === "suppliers"
        ? "Поставщики"
        : "Сотрудники";
  const allowed = profile.permissions.includes(
    kind === "users" ? "manage_users" : "manage_catalog",
  );
  const query = useQuery({
    placeholderData: keepPreviousData,
    queryKey: [kind, offset],
    queryFn: async ({ signal }) => {
      const path = `/${kind}?offset=${offset}&limit=50`;
      if (kind === "products")
        return api(path, z.array(productSchema), { signal });
      if (kind === "suppliers")
        return api(path, z.array(supplierSchema), { signal });
      return api(path, z.array(employeeSchema), { signal });
    },
  });
  const fields =
    kind === "products"
      ? productFields
      : kind === "suppliers"
        ? supplierFields
        : employeeFields;
  const editFields = [
    ...fields,
    ...(kind === "users"
      ? [
          {
            name: "password",
            label:
              editing === "new"
                ? "Пароль"
                : "Новый пароль (пусто — без изменения)",
            type: "password" as const,
            required: editing === "new",
          },
          ...(editing !== "new"
            ? [
                {
                  name: "is_active",
                  label: "Активен",
                  type: "checkbox" as const,
                },
              ]
            : []),
        ]
      : editing !== "new"
        ? [{ name: "archived", label: "В архиве", type: "checkbox" as const }]
        : []),
  ];
  return (
    <>
      <PageHeader title={title}>
        <Refresh busy={query.isFetching} onClick={() => void query.refetch()} />
        {allowed && (
          <button className={styles.primary} onClick={() => setEditing("new")}>
            <Plus aria-hidden="true" />
            Добавить
          </button>
        )}
        {kind === "products" &&
          profile.permissions.includes("map_product_code") && (
            <button onClick={() => setMapping(true)}>Сопоставить код</button>
          )}
      </PageHeader>
      {query.isFetching && <p role="status">Загрузка…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.data?.length === 0 && (
        <p>
          {offset > 0
            ? "Записей на этой странице нет. Вернитесь на предыдущую страницу."
            : allowed
              ? "Записей пока нет. Нажмите «Добавить», чтобы создать первую запись."
              : "Записей пока нет. Руководитель может заполнить справочник."}
        </p>
      )}
      {query.data && (
        <Rows
          headers={[
            "Наименование",
            "Реквизиты",
            "Состояние",
            ...(allowed ? ["Действия"] : []),
          ]}
          rows={query.data.map((row) => ({
            key: row.id,
            cells: [
              <span key="name">
                {row.name}
                {"packaging" in row && (
                  <>
                    <br />
                    {row.packaging}
                  </>
                )}
              </span>,
              "manufacturer" in row ? (
                <span key="data">
                  {row.manufacturer}
                  <br />
                  GTIN: {row.gtin ?? "—"}
                  <br />
                  {tracking[row.tracking]} ·{" "}
                  {row.marked ? "Маркирован" : "Без маркировки"}
                  <br />
                  Норма: {row.target_stock ?? "Не задана"}
                </span>
              ) : "inn" in row ? (
                <span key="data">
                  ИНН {row.inn}
                  <br />
                  Место МДЛП: {row.mdlp_sender_id ?? "—"}
                </span>
              ) : (
                <span key="data">
                  {row.login}
                  <br />
                  {row.role === "manager" ? "Руководитель" : "Фармацевт"}
                </span>
              ),
              <Badge
                key="state"
                state={
                  ("archived" in row ? !row.archived : row.is_active)
                    ? "active"
                    : "inactive"
                }
              >
                {"archived" in row
                  ? row.archived
                    ? "В архиве"
                    : "Действует"
                  : row.is_active
                    ? "Активен"
                    : "Отключён"}
              </Badge>,
              ...(allowed
                ? [
                    <button key="edit" onClick={() => setEditing(row)}>
                      Изменить
                    </button>,
                  ]
                : []),
            ],
          }))}
        />
      )}
      <Pager
        offset={offset}
        count={query.data?.length ?? 0}
        onChange={setOffset}
      />
      {editing && (
        <Editor
          title={
            editing === "new"
              ? {
                  products: "Новый товар",
                  suppliers: "Новый поставщик",
                  users: "Новый сотрудник",
                }[kind]
              : editing.name
          }
          path={`/${kind}${editing === "new" ? "" : "/" + editing.id}`}
          method={editing === "new" ? "POST" : "PUT"}
          fields={editFields}
          initial={editing === "new" ? undefined : editing}
          schema={
            kind === "products"
              ? productSchema
              : kind === "suppliers"
                ? supplierSchema
                : employeeSchema
          }
          onClose={() => setEditing(null)}
        />
      )}
      {mapping && <Mapping onClose={() => setMapping(false)} />}
    </>
  );
}
