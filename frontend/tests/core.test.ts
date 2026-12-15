import { describe, it, expect, vi, afterEach } from "vitest";
import { z } from "zod";
import { safeReturn, integer, moment, day } from "@/shared/lib/format";
import { serialize } from "@/shared/ui/editor";
import { api } from "@/shared/api/client";
afterEach(() => vi.restoreAllMocks());
describe("ввод", () => {
  it("различает пустую норму и ноль", () => {
    expect(integer("", true)).toBeNull();
    expect(integer("0", true)).toBe(0);
    expect(() => integer("1.5")).toThrow();
  });
  it("не отправляет пустой новый пароль", () => {
    const form = new FormData();
    form.set("password", "");
    form.set("target_stock", "0");
    expect(
      serialize(form, [
        { name: "password", label: "", type: "password" },
        { name: "target_stock", label: "", type: "number", nullable: true },
      ]),
    ).toEqual({ target_stock: 0 });
  });
  it("запрещает внешние перенаправления", () => {
    for (const path of [
      "//evil.test",
      "/\\evil.test",
      "https://evil.test",
      "/login",
    ])
      expect(safeReturn(path)).toBe("/stock");
    expect(safeReturn("/documents/1")).toBe("/documents/1");
  });
  it("сохраняет календарный день и часовой пояс пункта", () => {
    expect(day("2028-04-30")).toBe("30.04.2028");
    expect(moment("2026-12-07T23:00:00Z")).toContain("08.12.2026");
  });
});
describe("транспорт", () => {
  it("сохраняет cookie и добавляет CSRF к записи", async () => {
    const mock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        new Response(JSON.stringify({ ok: true }), { status: 200 }),
      );
    await api("/example", z.object({ ok: z.boolean() }), {
      method: "POST",
      body: "{}",
    });
    expect(mock.mock.calls[0][1]?.credentials).toBe("same-origin");
    expect(
      new Headers(mock.mock.calls[0][1]?.headers).get("X-CSRF-Protection"),
    ).toBe("1");
  });
  it("обрабатывает 204", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(null, { status: 204 }),
    );
    await expect(
      api("/auth/logout", z.undefined(), { method: "POST" }),
    ).resolves.toBeUndefined();
  });
  it("отклоняет неизвестную структуру", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}"));
    await expect(api("/x", z.array(z.string()))).rejects.toMatchObject({
      code: "format",
    });
  });
  it("сохраняет код и поле ошибки", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          code: "duplicate_gtin",
          message: "GTIN занят",
          field: "gtin",
        }),
        { status: 409 },
      ),
    );
    await expect(api("/products", z.unknown())).rejects.toMatchObject({
      status: 409,
      code: "duplicate_gtin",
      field: "gtin",
    });
  });
});
