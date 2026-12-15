import { z } from "zod";
const errorSchema = z.object({
  code: z.string(),
  message: z.string(),
  field: z.string().nullish(),
});
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public field?: string | null,
  ) {
    super(message);
  }
}
export async function request(
  path: string,
  options: RequestInit = {},
): Promise<Response> {
  const headers = new Headers(options.headers);
  if (options.method && options.method !== "GET")
    headers.set("X-CSRF-Protection", "1");
  if (options.body && !(options.body instanceof Blob))
    headers.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch("/api/v1" + path, {
      ...options,
      headers,
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError")
      throw error;
    throw new ApiError(
      0,
      "network",
      "Связь прервана. Перед повтором сохранения проверьте результат в журнале.",
    );
  }
  if (!response.ok) {
    const parsed = errorSchema.safeParse(
      await response.json().catch(() => null),
    );
    const failure = new ApiError(
      response.status,
      parsed.success ? parsed.data.code : "http",
      parsed.success
        ? parsed.data.code === "invalid_origin"
          ? "Адрес приложения не совпадает с настройкой сервера. Проверьте APP_ORIGIN и прокси."
          : parsed.data.message
        : "Не удалось получить ответ сервера.",
      parsed.success ? parsed.data.field : null,
    );
    if (
      (response.status === 401 && path !== "/auth/login") ||
      (response.status === 403 && path !== "/auth/me")
    )
      window.dispatchEvent(
        new CustomEvent("api-auth-error", { detail: response.status }),
      );
    throw failure;
  }
  return response;
}
export async function api<T>(
  path: string,
  schema: z.ZodType<T>,
  options: RequestInit = {},
): Promise<T> {
  const response = await request(path, options);
  const result = schema.safeParse(
    response.status === 204
      ? undefined
      : await response.json().catch(() => null),
  );
  if (!result.success)
    throw new ApiError(
      0,
      "format",
      "Ответ сервера имеет неизвестный формат. Обновите данные.",
    );
  return result.data;
}

export function safeFilename(header: string | null, fallback: string) {
  const encoded = header?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const plain = header?.match(/filename="([^"]+)"|filename=([^;]+)/i);
  let name = plain?.[1] ?? plain?.[2] ?? fallback;
  if (encoded) {
    try {
      name = decodeURIComponent(encoded);
    } catch {
      name = fallback;
    }
  }
  return (
    name
      .replace(/[\\/<>:"|?*\u0000-\u001f]/g, "_")
      .replace(/^\.+/, "")
      .slice(0, 180) || fallback
  );
}
export async function download(path: string, fallback: string) {
  const response = await request(path);
  if (!response.headers.get("content-type")?.includes("text/csv"))
    throw new ApiError(0, "format", "Сервер не вернул CSV. Обновите данные.");
  const url = URL.createObjectURL(await response.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = safeFilename(
    response.headers.get("content-disposition"),
    fallback,
  );
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
