"use client";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useState } from "react";
import { z } from "zod";
import { api } from "@/shared/api/client";
import {
  productSchema,
  supplierSchema,
  codeSchema,
} from "@/shared/api/schemas";
import { Editor } from "@/shared/ui/editor";
import { ErrorNotice } from "@/shared/ui/common";
export function Mapping({
  onClose,
  onMapped,
  initialSource = "cash",
  initialCode = "",
  initialSupplier = null,
}: {
  onClose: () => void;
  onMapped?: (code: z.infer<typeof codeSchema>) => void;
  initialSource?: "cash" | "supplier";
  initialCode?: string;
  initialSupplier?: number | null;
}) {
  const [source, setSource] = useState<"cash" | "supplier">(initialSource);
  const products = useInfiniteQuery({
    queryKey: ["mapping-products"],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      api(`/products?offset=${pageParam}&limit=50`, z.array(productSchema), {
        signal,
      }),
    getNextPageParam: (last, pages) =>
      last.length === 50 ? pages.length * 50 : undefined,
  });
  const suppliers = useInfiniteQuery({
    queryKey: ["mapping-suppliers"],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      api(`/suppliers?offset=${pageParam}&limit=50`, z.array(supplierSchema), {
        signal,
      }),
    getNextPageParam: (last, pages) =>
      last.length === 50 ? pages.length * 50 : undefined,
  });
  const items = products.data?.pages.flat().filter((p) => !p.archived) ?? [];
  const senders = suppliers.data?.pages.flat().filter((p) => !p.archived) ?? [];
  // Server IDs are numeric; the editor's numeric selectors serialize explicitly.
  return (
    <Editor
      title="Сопоставление внешнего кода"
      initial={{
        source: initialSource,
        code: initialCode,
        supplier_id: initialSupplier,
      }}
      path="/product-codes"
      method="POST"
      schema={codeSchema}
      onClose={onClose}
      onSaved={(value) => onMapped?.(codeSchema.parse(value))}
      fields={[
        {
          name: "source",
          label: "Тип кода",
          options: { cash: "Касса", supplier: "Поставщик" },
          onSelect: (value) =>
            setSource(value === "cash" ? "cash" : "supplier"),
        },
        { name: "code", label: "Внешний код", required: true, maxLength: 500 },
        {
          name: "product_id",
          label: "Фасовка и производитель",
          type: "number",
          required: true,
          options: Object.fromEntries(
            items.map((p) => [
              p.id,
              `${p.name} · ${p.packaging} · ${p.manufacturer}`,
            ]),
          ),
        },
        ...(source === "supplier"
          ? [
              {
                name: "supplier_id",
                label: "Поставщик",
                type: "number" as const,
                required: true,
                options: Object.fromEntries(
                  senders.map((s) => [s.id, `${s.name} · ${s.inn}`]),
                ),
              },
            ]
          : []),
      ]}
    >
      <p>
        Проверьте фасовку и производителя. Заменить существующую связь нельзя.
      </p>
      {products.isPending && <p role="status">Загружаем товары…</p>}
      {!products.isPending && !products.error && items.length === 0 && (
        <p>
          Нет доступных товаров в загруженной части справочника. Загрузите
          следующую страницу или обратитесь к руководителю.
        </p>
      )}
      {source === "supplier" &&
        !suppliers.isPending &&
        !suppliers.error &&
        senders.length === 0 && (
          <p>Нет доступных поставщиков в загруженной части справочника.</p>
        )}
      {products.error && <ErrorNotice error={products.error} />}
      {suppliers.error && <ErrorNotice error={suppliers.error} />}
      {products.hasNextPage && (
        <button type="button" onClick={() => void products.fetchNextPage()}>
          Загрузить ещё товары (список неполный)
        </button>
      )}
      {source === "supplier" && suppliers.hasNextPage && (
        <button type="button" onClick={() => void suppliers.fetchNextPage()}>
          Загрузить ещё поставщиков (список неполный)
        </button>
      )}
    </Editor>
  );
}
