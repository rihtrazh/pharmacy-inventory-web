import {
  test,
  expect,
  type Page,
  type APIRequestContext,
  type APIResponse,
} from "@playwright/test";
import { readFile, mkdir } from "node:fs/promises";
import { execFileSync } from "node:child_process";
const headers = { Origin: "http://localhost:3100", "X-CSRF-Protection": "1" };
const mdlp = { "X-MDLP-Key": "browser-tests-mdlp-key-000000000000" };
const evotor = { "X-Evotor-Key": "browser-tests-evotor-key-0000000000" };
async function data(response: APIResponse) {
  expect(response.ok(), await response.text()).toBe(true);
  return response.json();
}
async function login(page: Page, role = "pharm") {
  await page.goto("/login");
  await page.getByLabel("Логин", { exact: true }).fill(role);
  await page.getByLabel("Пароль", { exact: true }).fill(role + "-test");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Остатки", exact: true }),
  ).toBeVisible();
}
async function apiLogin(request: APIRequestContext, role: string) {
  await data(
    await request.post("/api/v1/auth/login", {
      headers,
      data: { login: role, password: role + "-test" },
    }),
  );
}
async function invoice(
  number: string,
  code: string,
  count: number,
  price = 100,
) {
  return (await readFile("../demo/invoices/plain.xml", "utf8"))
    .replace("00017", number)
    .replace("00042", code)
    .replace(/(<Количество[^>]*>).*?(<\/Количество>)/s, `$1${count}$2`)
    .replace(
      /<ЦенаОптНДС>.*?<\/ЦенаОптНДС>/s,
      `<ЦенаОптНДС>${price}</ЦенаОптНДС>`,
    );
}
async function posted(request: APIRequestContext, xml: string) {
  const imported = await data(
    await request.post("/api/v1/receipts/import", {
      headers: { ...headers, "Content-Type": "application/xml" },
      data: xml,
    }),
  );
  let doc = await data(await request.get(`/api/v1/documents/${imported.id}`));
  doc = await data(
    await request.put(`/api/v1/receipts/${doc.id}/checks`, {
      headers,
      data: {
        revision: doc.revision,
        lines: doc.lines.map((l: { id: number; declared: number }) => ({
          line_id: l.id,
          presented: l.declared,
          accepted: l.declared,
        })),
      },
    }),
  );
  await data(
    await request.post(`/api/v1/receipts/${doc.id}/post`, {
      headers,
      data: { revision: doc.revision },
    }),
  );
  return data(await request.get(`/api/v1/documents/${doc.id}`));
}
async function cash(
  request: APIRequestContext,
  id: string,
  code: string,
  quantity: number,
  sale?: string,
) {
  return data(
    await request.post("/api/v1/integrations/evotor/checks", {
      headers: evotor,
      data: {
        id,
        type: sale ? "PAYBACK" : "SELL",
        occurred_at: "2026-12-11T12:00:00+03:00",
        ...(sale ? { sale_id: sale } : {}),
        lines: [{ product_code: code, quantity }],
      },
    }),
  );
}
async function plainProduct(request: APIRequestContext, name: string) {
  await apiLogin(request, "manager");
  const product = await data(
    await request.post("/api/v1/products", {
      headers,
      data: {
        name,
        packaging: "1 шт.",
        manufacturer: "Учебная мастерская",
        tracking: "plain",
        marked: false,
        target_stock: 40,
      },
    }),
  );
  const suppliers = await data(await request.get("/api/v1/suppliers"));
  await apiLogin(request, "pharm");
  for (const source of ["supplier", "cash"])
    await data(
      await request.post("/api/v1/product-codes", {
        headers,
        data: {
          source,
          code: name,
          product_id: product.id,
          ...(source === "supplier"
            ? {
                supplier_id: suppliers.find(
                  (s: { inn: string }) => s.inn === "0000000017",
                ).id,
              }
            : {}),
        },
      }),
    );
  return product;
}
async function screenshot(page: Page, name: string) {
  await mkdir("artifacts/stage3", { recursive: true });
  await page.screenshot({
    path: `artifacts/stage3/${name}-${test.info().project.name}.png`,
    fullPage: true,
    scale: "css",
  });
}
async function fits(page: Page) {
  await page.evaluate(() => document.fonts.ready);
  expect(
    await page.evaluate(
      () =>
        document.documentElement.scrollWidth <=
        document.documentElement.clientWidth + 1,
    ),
  ).toBe(true);
}

test("XML: повтор, ревизия двух окон, замена и отмена", async ({
  page,
  context,
  request,
}, info) => {
  test.setTimeout(90000);
  const name = "revision-" + info.project.name;
  await plainProduct(request, name);
  const xml = await invoice(name, name, 3);
  await login(page);
  await page.goto("/documents/new/receipt");
  await page.getByLabel("XML накладной").setInputFiles({
    name: "invoice.xml",
    mimeType: "application/xml",
    buffer: Buffer.from(xml),
  });
  await page.getByRole("button", { name: "Загрузить накладную" }).click();
  await expect(
    page.getByText("Версия файла: 1", { exact: true }),
  ).toBeVisible();
  const url = page.url();
  const id = url.match(/documents\/(\d+)/)![1];
  const repeated = await data(
    await request.post("/api/v1/receipts/import", {
      headers: { ...headers, "Content-Type": "application/xml" },
      data: xml,
    }),
  );
  expect(repeated.id).toBe(Number(id));
  expect(repeated.file_version).toBe(1);
  await page.getByLabel("Предъявлено, строка 1").fill("3");
  page.once("dialog", (d) => d.dismiss());
  await page.evaluate(() => history.back());
  await expect(page.getByLabel("Предъявлено, строка 1")).toHaveValue("3");
  await expect
    .poll(() => page.evaluate(() => Boolean(history.state?.unsavedGuard)))
    .toBe(true);
  page.once("dialog", (d) => d.dismiss());
  await page.getByRole("link", { name: "К журналу", exact: true }).click();
  await expect(page.getByLabel("Предъявлено, строка 1")).toHaveValue("3");
  const second = await context.newPage();
  await second.goto(url);
  await expect(second.getByLabel("Предъявлено, строка 1")).toHaveValue("");
  for (const p of [page, second]) {
    await p.getByLabel("Предъявлено, строка 1").fill("3");
    await p.getByLabel("Принято, строка 1", { exact: true }).fill("3");
  }
  await page
    .getByRole("button", { name: "Сохранить сверку", exact: true })
    .click();
  await expect(
    page.getByText("Сверка сохранена.", { exact: true }),
  ).toBeVisible();
  await second
    .getByRole("button", { name: "Сохранить сверку", exact: true })
    .click();
  await expect(second.getByRole("alert").first()).toBeVisible();
  await expect(second.getByLabel("Предъявлено, строка 1")).toHaveValue("3");
  second.once("dialog", (d) => d.accept());
  await second.getByRole("button", { name: "Загрузить свежую сверку" }).click();
  await expect(
    second.getByText("Сверка без несохранённых изменений", { exact: false }),
  ).toBeVisible();
  await second.close();
  const third = await context.newPage();
  await third.goto("/documents");
  await third.goto(url);
  await third.getByLabel("Предъявлено, строка 1").fill("2");
  third.once("dialog", (d) => d.accept());
  await third.evaluate(() => history.back());
  await expect(
    third.getByRole("heading", { name: "Документы", exact: true }),
  ).toBeVisible();
  await third.close();
  await page
    .getByText("Замена XML и отмена черновика", { exact: true })
    .click();
  await page.getByLabel("Новый XML").setInputFiles({
    name: "changed.xml",
    mimeType: "application/xml",
    buffer: Buffer.from(xml.replace(/(<Количество[^>]*>)3/, "$14")),
  });
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Заменить файл", exact: true })
    .click();
  await expect(
    page.getByText("Версия файла: 2", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Версия файла: 1", { exact: true })).toHaveCount(
    0,
  );
  await page.reload();
  await expect(
    page.getByText("Версия файла: 2", { exact: true }),
  ).toBeVisible();
  await page
    .getByText("Замена XML и отмена черновика", { exact: true })
    .click();
  await expect(page.getByLabel("Предъявлено, строка 1")).toHaveValue("");
  await page
    .getByLabel("Причина отмены", { exact: true })
    .fill("Учебная отмена");
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Отменить документ", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Поступление · Отменён" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Провести поступление" }),
  ).toHaveCount(0);
});

test("многопартийный возврат и печать продажи 540", async ({
  page,
  request,
}, info) => {
  test.setTimeout(90000);
  const name = "return-" + info.project.name;
  await plainProduct(request, name);
  await posted(request, await invoice(name + "-a", name, 3, 100));
  await posted(request, await invoice(name + "-b", name, 2, 120));
  const sale = await cash(request, name + "-sale", name, 5);
  expect(sale.status).toBe("posted");
  const partial = await cash(
    request,
    name + "-partial",
    name,
    2,
    name + "-sale",
  );
  expect(partial.status).toBe("review");
  await login(page);
  await page.goto(`/documents/${sale.document_id}/print`);
  await expect(
    page.getByText("Сумма расхода: 540,00 руб.", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText("100,0000", { exact: true })).toBeVisible();
  await expect(page.getByText("120,0000", { exact: true })).toBeVisible();
  await screenshot(page, "sale-print");
  if (info.project.name === "chromium")
    await page.pdf({ path: "artifacts/stage3/sale.pdf", format: "A4" });
  await page.goto(`/cash-events/${partial.id}`);
  await expect(
    page.getByRole("heading", { name: "Распределение строки 1" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Заполнить остатками, строка 1" }),
  ).toBeDisabled();
  await page
    .getByLabel(/Вернуть из партии/)
    .first()
    .fill("2");
  await page
    .getByLabel("Основание распределения, строка 1")
    .fill("Осмотр возврата");
  await page
    .getByRole("button", { name: "Обновить событие и варианты" })
    .click();
  await expect(page.getByLabel(/Вернуть из партии/).first()).toHaveValue("2");
  await screenshot(page, "return");
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Повторить обработку", exact: true })
    .click();
  await expect(page.getByRole("link", { name: /Документ №/ })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Повторить обработку", exact: true }),
  ).toHaveCount(0);
  const remaining = await cash(
    request,
    name + "-rest",
    name,
    3,
    name + "-sale",
  );
  await page.goto(`/cash-events/${remaining.id}`);
  await page
    .getByRole("button", { name: "Заполнить остатками, строка 1" })
    .click();
  await page
    .getByLabel("Основание распределения, строка 1")
    .fill("Оставшиеся упаковки");
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Повторить обработку", exact: true })
    .click();
  await expect(page.getByRole("link", { name: /Документ №/ })).toBeVisible();
});

async function decision(
  request: APIRequestContext,
  id: number,
  result = "confirmed",
) {
  const doc = await data(await request.get(`/api/v1/documents/${id}`));
  const runtime = JSON.parse(await readFile(".e2e-runtime.json", "utf8"));
  execFileSync(
    "uv",
    [
      "run",
      "python",
      "-m",
      "simulators.mdlp",
      result,
      doc.exchange.attempt_key,
      "--api",
      "http://127.0.0.1:8100",
      ...(result === "rejected" ? ["--reason", "Учебный отказ"] : []),
    ],
    {
      cwd: "..",
      env: {
        ...process.env,
        MDLP_API_KEY: mdlp["X-MDLP-Key"],
        MDLP_SIMULATOR_DB: runtime.mdlp_db,
      },
      stdio: "pipe",
    },
  );
}
test("Д-08: сканер, 601, отказ и повтор 701, акт, история и CSV", async ({
  page,
  request,
}, info) => {
  test.setTimeout(180000);
  const suffix = info.project.name;
  await apiLogin(request, "manager");
  const gtin = suffix === "chromium" ? "04601234567893" : "04601234567909";
  const product = await data(
    await request.post("/api/v1/products", {
      headers,
      data: {
        name: "Д-08 " + suffix,
        packaging: "10 таблеток",
        manufacturer: "Учебная мастерская",
        tracking: "medicine",
        marked: true,
        gtin,
        target_stock: 40,
      },
    }),
  );
  const suppliers = await data(await request.get("/api/v1/suppliers"));
  await apiLogin(request, "pharm");
  await data(
    await request.post("/api/v1/product-codes", {
      headers,
      data: {
        source: "supplier",
        supplier_id: suppliers.find(
          (s: { inn: string }) => s.inn === "0000000017",
        ).id,
        code: "d08-" + suffix,
        product_id: product.id,
      },
    }),
  );
  const number = "Д-08-" + suffix;
  const xml = (await readFile("../demo/invoices/d08.xml", "utf8"))
    .replaceAll("04601234567893", gtin)
    .replace("<НомерДок>Д-08</НомерДок>", `<НомерДок>${number}</НомерДок>`)
    .replace("00008", "d08-" + suffix);
  const codes = Array.from(
    { length: 10 },
    (_, i) => gtin + "a" + String(i + 1).padStart(12, "0"),
  );
  await login(page);
  await page.goto("/documents/new/receipt");
  await page.getByLabel("XML накладной").setInputFiles({
    name: "d08.xml",
    mimeType: "application/xml",
    buffer: Buffer.from(xml),
  });
  await page.getByRole("button", { name: "Загрузить накладную" }).click();
  await expect(page.getByLabel("Предъявлено, строка 1")).toBeVisible();
  const id = Number(page.url().match(/documents\/(\d+)/)![1]);
  await page.getByLabel("Предъявлено, строка 1").fill("10");
  await page.getByLabel("Принято, строка 1", { exact: true }).fill("9");
  await page.getByLabel("Причина расхождения, строка 1").fill("Подмена пачки");
  await page.getByLabel("Количество партии 1, строка 1").fill("9");
  await page.getByText(/Сканирование, строка 1/).click();
  const raw = "]d201" + gtin + "21a000000000001\u001d91abcd";
  await page.getByLabel("Сканер, строка 1", { exact: true }).fill(raw);
  await page.getByLabel("Сканер, строка 1", { exact: true }).press("Enter");
  await expect(
    page.getByLabel("Сканер, строка 1", { exact: true }),
  ).toBeFocused();
  for (const code of codes.slice(1, 9)) {
    await page.getByLabel("Сканер, строка 1", { exact: true }).fill(code);
    await page.getByLabel("Сканер, строка 1", { exact: true }).press("Enter");
  }
  await page.getByLabel("Решение следующего скана").selectOption("rejected");
  await page
    .getByLabel("Причина отклонения следующего скана")
    .fill("Посторонняя пачка");
  await page
    .getByLabel("Сканер, строка 1", { exact: true })
    .fill(gtin + "a000000000011");
  await page.getByLabel("Сканер, строка 1", { exact: true }).press("Enter");
  await page
    .getByRole("button", { name: "Обновить статус", exact: true })
    .click();
  await expect(
    page.getByLabel("Код наблюдения 1", { exact: true }),
  ).toHaveValue(raw);
  await page
    .getByRole("button", { name: "Сохранить сверку", exact: true })
    .click();
  await expect(
    page.getByText("Сверка сохранена.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Провести поступление", exact: true }),
  ).toBeDisabled();
  await data(
    await request.post("/api/v1/integrations/mdlp/notifications", {
      headers: mdlp,
      data: {
        external_id: number,
        sender_place: "demo-sender",
        recipient_place: "demo-point",
        invoice_number: number,
        invoice_date: "2026-12-06",
        sgtins: codes,
      },
    }),
  );
  await page
    .getByRole("button", { name: "Обновить статус", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Провести поступление", exact: true }),
  ).toBeEnabled();
  for (const [width, height] of [
    [320, 568],
    [375, 812],
    [390, 844],
    [768, 1024],
    [1024, 768],
    [1366, 768],
    [1920, 1080],
    [844, 390],
  ]) {
    await page.setViewportSize({ width, height });
    await fits(page);
  }
  await page.setViewportSize(
    info.project.name === "chromium"
      ? { width: 1366, height: 768 }
      : { width: 390, height: 844 },
  );
  await screenshot(page, "receipt");
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Провести поступление", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Поступление · Проведён" }),
  ).toBeVisible();
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Отправить 701", exact: true })
    .click();
  await expect(
    page.getByText("Ожидается квитанция", { exact: true }),
  ).toBeVisible();
  await decision(request, id, "rejected");
  await page
    .getByRole("button", { name: "Обновить статус", exact: true })
    .click();
  await expect(page.getByText("Отклонено", { exact: true })).toBeVisible();
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Отправить 701", exact: true })
    .click();
  await expect(
    page.getByText("Ожидается квитанция", { exact: true }),
  ).toBeVisible();
  await decision(request, id);
  await page
    .getByRole("button", { name: "Обновить статус", exact: true })
    .click();
  await expect(page.getByText("Подтверждено", { exact: true })).toBeVisible();
  const acts = await data(
    await request.get(
      `/api/v1/documents?kind=discrepancy&base_document_id=${id}`,
    ),
  );
  expect(acts).toHaveLength(1);
  await page.goto(`/documents/${acts[0].id}/print`);
  await expect(
    page.getByText("Отсутствуют по XML: " + codes[9], { exact: true }),
  ).toBeVisible();
  await screenshot(page, "discrepancy-print");
  if (info.project.name === "chromium")
    await page.pdf({ path: "artifacts/stage3/discrepancy.pdf", format: "A4" });
  await page.goto(`/stock/history?sgtin=${codes[0]}`);
  await expect(
    page.getByRole("link", { name: `Поступление № ${id}`, exact: true }),
  ).toBeVisible();
  await page.goto("/stock/replenishment");
  await expect(
    page.getByRole("link", { name: "Д-08 " + suffix, exact: true }),
  ).toBeVisible();
  const downloaded = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "Скачать заявку CSV", exact: true })
    .click();
  const file = await downloaded;
  const csv = await readFile((await file.path())!);
  expect(csv.subarray(0, 3)).toEqual(Buffer.from([239, 187, 191]));
  expect(csv.toString("utf8")).toContain("Д-08 " + suffix);
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Аптечный склад", exact: true }),
  ).toBeVisible();
  await login(page, "manager");
  await page.goto("/documents/accounting");
  await page.getByLabel("Дата от").fill("2026-01-01");
  await page.getByLabel("Дата до").fill("2027-12-31");
  const accounting = page.waitForEvent("download");
  await page.getByRole("button", { name: "Скачать реестр CSV" }).click();
  const bytes = await readFile((await (await accounting).path())!);
  expect(bytes.toString("utf8")).toContain("900,00");
});

test("многостраничная печать сохраняет шапку и итог", async ({
  page,
  request,
}, info) => {
  test.setTimeout(90000);
  const name = "print-" + info.project.name;
  await plainProduct(request, name);
  let xml = await invoice(name, name, 1);
  const position = xml.match(/<ТоварнаяПозиция>.*?<\/ТоварнаяПозиция>/s)![0];
  xml = xml.replace(
    position,
    Array.from({ length: 80 }, () => position).join("\n"),
  );
  const doc = await posted(request, xml);
  await login(page, "manager");
  await page.goto(`/documents/${doc.id}/print`);
  await expect(
    page.getByText("Итого: 8 000,00 руб.", { exact: true }),
  ).toBeVisible();
  await page.emulateMedia({ media: "print" });
  await expect(
    page.getByRole("button", { name: "Печать / Сохранить PDF" }),
  ).toBeHidden();
  expect(
    await page.locator("thead").evaluate((el) => getComputedStyle(el).display),
  ).toBe("table-header-group");
  await screenshot(page, "long-print");
  if (info.project.name === "chromium")
    await page.pdf({ path: "artifacts/stage3/long-print.pdf", format: "A4" });
});

test("сопоставление из приёмки выбирает фасовку и сохраняет количества", async ({
  page,
  request,
}, info) => {
  test.setTimeout(90000);
  const name = "map-receipt-" + info.project.name;
  const product = await plainProduct(request, name);
  const xml = await invoice(name, name + "-new", 3);
  await login(page);
  await page.goto("/documents/new/receipt");
  await page
    .getByLabel("XML накладной")
    .setInputFiles({
      name: "new.xml",
      mimeType: "application/xml",
      buffer: Buffer.from(xml),
    });
  await page.getByRole("button", { name: "Загрузить накладную" }).click();
  await page.getByLabel("Предъявлено, строка 1").fill("3");
  await page.getByLabel("Принято, строка 1", { exact: true }).fill("3");
  await page.getByRole("button", { name: "Сопоставить код строки 1" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel("Внешний код", { exact: true })).toHaveValue(
    name + "-new",
  );
  const select = dialog.getByLabel("Фасовка и производитель", { exact: true });
  for (
    let i = 0;
    i < 4 &&
    (await select.locator(`option[value="${product.id}"]`).count()) === 0;
    i++
  ) {
    await dialog
      .getByRole("button", { name: "Загрузить ещё товары (список неполный)" })
      .click();
    await expect
      .poll(async () => await select.locator("option").count())
      .toBeGreaterThan((i + 1) * 50);
  }
  await select.selectOption(String(product.id));
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByLabel("Фасовка", { exact: true })).toHaveValue(
    String(product.id),
  );
  await expect(page.getByLabel("Предъявлено, строка 1")).toHaveValue("3");
  await page
    .getByRole("button", { name: "Сохранить сверку", exact: true })
    .click();
  await expect(
    page.getByText("Сверка сохранена.", { exact: true }),
  ).toBeVisible();
});
