export function safeReturn(value: string | null): string {
  return value &&
    value.startsWith("/") &&
    !value.startsWith("//") &&
    !/[\\\u0000-\u0020]/.test(value) &&
    !value.startsWith("/login")
    ? value
    : "/stock";
}
export function integer(value: string, nullable = false): number | null {
  if (value === "" && nullable) return null;
  if (!/^\d+$/.test(value) || Number(value) > 2147483647)
    throw new Error("Введите целое неотрицательное количество.");
  return Number(value);
}
export const warehouseZone = "Europe/Moscow";
export function moment(value: string | null): string {
  return value
    ? new Intl.DateTimeFormat("ru-RU", {
        dateStyle: "short",
        timeStyle: "short",
        timeZone: warehouseZone,
      }).format(new Date(value))
    : "—";
}
export function day(value: string | null): string {
  return value ? value.split("-").reverse().join(".") : "—";
}
export const kinds: Record<string, string> = {
  receipt: "Поступление",
  discrepancy: "Акт расхождений",
  sale: "Продажа",
  customer_return: "Возврат покупателя",
  transfer: "Перемещение",
  write_off: "Списание",
  supplier_return: "Возврат поставщику",
  inventory: "Инвентаризация",
  correction: "Исправление",
};
export const statuses: Record<string, string> = {
  draft: "Черновик",
  posted: "Проведён",
  cancelled: "Отменён",
  review: "Требуется разбор",
  received: "Получено",
};
