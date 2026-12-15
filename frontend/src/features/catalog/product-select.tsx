"use client";
import { useInfiniteQuery } from "@tanstack/react-query";
import { z } from "zod";
import { api } from "@/shared/api/client";
import { productSchema } from "@/shared/api/schemas";
import { Field, ErrorNotice } from "@/shared/ui/common";
export function ProductSelect({
  value,
  onChange,
  selected,
}: {
  value: string;
  onChange: (value: string) => void;
  selected?: z.infer<typeof productSchema>;
}) {
  const query = useInfiniteQuery({
    queryKey: ["select-products"],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      api(`/products?offset=${pageParam}&limit=50`, z.array(productSchema), {
        signal,
      }),
    getNextPageParam: (last, pages) =>
      last.length === 50 ? pages.length * 50 : undefined,
  });
  const items = query.data?.pages.flat().filter((p) => !p.archived) ?? [];
  return (
    <>
      <Field label="Фасовка">
        <select value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Выберите товар</option>
          {value && !items.some((p) => String(p.id) === value) && (
            <option value={value}>
              {selected
                ? `${selected.name} · ${selected.packaging} · ${selected.manufacturer}`
                : `Сохранённая фасовка № ${value}`}
            </option>
          )}
          {items.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name} · {p.packaging} · {p.manufacturer} ·{" "}
              {
                {
                  plain: "Без серии и срока",
                  expiry: "По сроку",
                  series_expiry: "Серия и срок",
                  medicine: "Лекарство",
                }[p.tracking]
              }{" "}
              {p.marked ? "· Маркирован" : ""}
            </option>
          ))}
        </select>
      </Field>
      {query.isFetching && <p role="status">Загрузка фасовок…</p>}
      {query.error && (
        <ErrorNotice error={query.error} retry={() => void query.refetch()} />
      )}
      {query.hasNextPage && (
        <button
          type="button"
          disabled={query.isFetching}
          onClick={() => void query.fetchNextPage()}
        >
          Загрузить ещё фасовки (список неполный)
        </button>
      )}
    </>
  );
}
