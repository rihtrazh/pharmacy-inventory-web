import { it, expect, vi, beforeAll, afterEach } from "vitest";
import {
  render,
  screen,
  fireEvent,
  waitFor,
  cleanup,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { z } from "zod";
import { Editor } from "@/shared/ui/editor";
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
it("сохраняет ввод при 422 и не отправляет вторую команду", async () => {
  let resolve: (value: Response) => void = () => {};
  const fetcher = vi.spyOn(globalThis, "fetch").mockImplementation(
    () =>
      new Promise<Response>((r) => {
        resolve = r;
      }),
  );
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Editor
        title="Товар"
        path="/products"
        method="POST"
        fields={[{ name: "name", label: "Название", required: true }]}
        schema={z.object({ id: z.number() })}
        onClose={vi.fn()}
      />
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText("Название"), {
    target: { value: "Сохранить этот ввод" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
  fireEvent.submit(screen.getByLabelText("Название").closest("form")!);
  expect(fetcher).toHaveBeenCalledTimes(1);
  resolve(
    new Response(
      JSON.stringify({
        code: "invalid_input",
        message: "Проверьте название",
        field: "name",
      }),
      { status: 422 },
    ),
  );
  await waitFor(() =>
    expect(screen.getByRole("alert")).toHaveTextContent("Проверьте название"),
  );
  expect(screen.getByLabelText("Название")).toHaveValue("Сохранить этот ввод");
  expect(screen.getByLabelText("Название")).toHaveFocus();
});
