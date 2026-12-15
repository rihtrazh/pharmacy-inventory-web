import {
  test,
  expect,
  type Page,
  type APIRequestContext,
  type APIResponse,
} from "@playwright/test";
import { readFile, mkdir } from "node:fs/promises";
const headers = { Origin: "http://localhost:3100", "X-CSRF-Protection": "1" };
async function data(r: APIResponse) {
  expect(r.ok(), await r.text()).toBe(true);
  return r.json();
}
async function apiLogin(r: APIRequestContext, role = "pharm") {
  await data(
    await r.post("/api/v1/auth/login", {
      headers,
      data: { login: role, password: role + "-test" },
    }),
  );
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
async function fixture(
  r: APIRequestContext,
  name: string,
  quantity = 5,
  expiry?: string,
) {
  await apiLogin(r, "manager");
  const product = await data(
    await r.post("/api/v1/products", {
      headers,
      data: {
        name,
        packaging: "Учебная фасовка",
        manufacturer: "Учебный производитель",
        tracking: expiry ? "series_expiry" : "plain",
        marked: false,
      },
    }),
  );
  const suppliers = await data(await r.get("/api/v1/suppliers"));
  await apiLogin(r);
  await data(
    await r.post("/api/v1/product-codes", {
      headers,
      data: {
        source: "supplier",
        supplier_id: suppliers.find(
          (s: { inn: string }) => s.inn === "0000000017",
        ).id,
        code: name,
        product_id: product.id,
      },
    }),
  );
  let xml = (await readFile("../demo/invoices/plain.xml", "utf8"))
    .replace("00017", name)
    .replace("00042", name)
    .replace(/(<Количество[^>]*>).*?(<\/Количество>)/s, `$1${quantity}$2`);
  if (expiry)
    xml = xml.replace(
      "<Серии/>",
      `<Серии><Серия><СерияТовара>А</СерияТовара><СрокГодностиТовара>${expiry.split("-").reverse().join(".")}</СрокГодностиТовара></Серия></Серии>`,
    );
  const imported = await data(
    await r.post("/api/v1/receipts/import", {
      headers: { ...headers, "Content-Type": "application/xml" },
      data: xml,
    }),
  );
  let doc = await data(await r.get(`/api/v1/documents/${imported.id}`));
  doc = await data(
    await r.put(`/api/v1/receipts/${doc.id}/checks`, {
      headers,
      data: {
        revision: doc.revision,
        lines: [
          {
            line_id: doc.lines[0].id,
            presented: quantity,
            accepted: quantity,
            ...(expiry
              ? { lots: [{ number: "А", expiry, accepted: quantity }] }
              : {}),
          },
        ],
      },
    }),
  );
  await data(
    await r.post(`/api/v1/receipts/${doc.id}/post`, {
      headers,
      data: { revision: doc.revision },
    }),
  );
  doc = await data(await r.get(`/api/v1/documents/${doc.id}`));
  return { product, doc, lot: doc.lines[0].lots[0].id };
}
async function manual(
  r: APIRequestContext,
  kind: string,
  lot: number,
  quantity: number,
  from = "main",
  to = "quarantine",
) {
  const d = await data(
    await r.post(`/api/v1/stock/${kind}`, {
      headers,
      data: {
        from_zone: from,
        ...(kind === "transfers" ? { to_zone: to } : {}),
        reason: "Проверка движения",
        lines: [{ lot_id: lot, quantity, sgtins: [] }],
      },
    }),
  );
  return data(
    await r.post(`/api/v1/stock/documents/${d.id}/post`, {
      headers,
      data: { revision: d.revision },
    }),
  );
}
async function postUI(page: Page, heading: string) {
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Провести документ", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: heading + " · Проведён", exact: true }),
  ).toBeVisible();
}
async function saveDraft(page: Page) {
  await page
    .getByRole("button", { name: "Создать черновик", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: /Документ №/ })).toBeVisible();
  return Number(page.url().match(/documents\/(\d+)/)![1]);
}
async function capture(page: Page, name: string) {
  await page.setViewportSize(
    test.info().project.name === "webkit"
      ? { width: 390, height: 844 }
      : { width: 1366, height: 768 },
  );
  await mkdir("artifacts/stage4", { recursive: true });
  await page.screenshot({
    path: `artifacts/stage4/${name}-${test.info().project.name}.png`,
    fullPage: true,
    scale: "css",
  });
}
async function widths(page: Page) {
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
    await page.evaluate(() => document.fonts.ready);
    const overlaps = await page.locator("main").evaluate((root) => {
      const scope = root.querySelector("dialog[open]") ?? root;
      const controls = [
        ...scope.querySelectorAll("button, input, select, summary, label"),
      ].filter((el) => {
        if (
          !el.getClientRects().length ||
          getComputedStyle(el).visibility === "hidden"
        )
          return false;
        for (
          let parent = el.parentElement;
          parent && parent !== scope;
          parent = parent.parentElement
        )
          if (
            parent.matches("details:not([open])") &&
            !parent.querySelector(":scope > summary")?.contains(el)
          )
            return false;
        return true;
      });
      const problems: string[] = [];
      for (let i = 0; i < controls.length; i++)
        for (let j = i + 1; j < controls.length; j++) {
          const a = controls[i],
            b = controls[j];
          if (a.contains(b) || b.contains(a)) continue;
          const x = a.getBoundingClientRect(),
            y = b.getBoundingClientRect();
          if (
            Math.min(x.right, y.right) - Math.max(x.left, y.left) > 1 &&
            Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 1
          )
            problems.push(`${a.textContent} / ${b.textContent}`);
        }
      return problems;
    });
    expect(overlaps, `Перекрытия при ${width}×${height}`).toEqual([]);
    const last = page.locator("main button:visible:not(:disabled)").last();
    if (await last.count()) {
      await last.scrollIntoViewIfNeeded();
      expect(
        await last.evaluate((el) => {
          const r = el.getBoundingClientRect();
          const hit = document.elementFromPoint(
            r.x + r.width / 2,
            r.y + r.height / 2,
          );
          return hit === el || el.contains(hit);
        }),
      ).toBe(true);
    }

    expect(
      await page.evaluate(
        () =>
          document.documentElement.scrollWidth <=
          document.documentElement.clientWidth + 1,
      ),
    ).toBe(true);
  }
}

test("операции: перемещение, редактирование, исправление, возврат поставщику", async ({
  page,
  request,
}, info) => {
  test.setTimeout(120000);
  const f = await fixture(request, "ops-" + info.project.name);
  await login(page);
  await page.goto(`/stock/${f.product.id}`);
  await page.locator("summary").filter({ hasText: "Действия" }).click();
  await widths(page);
  const actions = page.locator("td details[open] > :is(summary, a)");
  await expect(actions).toHaveCount(4);
  for (const action of await actions.all()) {
    expect(
      await action.evaluate((el) => {
        const range = document.createRange();
        range.selectNodeContents(el.firstChild!);
        return range.getClientRects().length;
      }),
    ).toBe(1);
  }
  await page.getByRole("link", { name: "Переместить", exact: true }).click();
  await expect(page.getByLabel(`Количество, партия ${f.lot}`)).toHaveValue("1");
  await page
    .getByLabel("Основание операции", { exact: true })
    .fill("Карантин после осмотра");
  await page.getByLabel(`Количество, партия ${f.lot}`).fill("2");
  const transfer = await saveDraft(page);
  await page.reload();
  await expect(page.getByLabel(`Количество, партия ${f.lot}`)).toHaveValue("2");
  await page
    .getByLabel("Основание операции", { exact: true })
    .fill("Карантин: уточнено основание");
  await page
    .getByRole("button", { name: "Сохранить операцию", exact: true })
    .click();
  await expect(
    page.getByText("Изменения сохранены", { exact: false }),
  ).toBeVisible();
  await widths(page);
  await capture(page, "transfer");
  await postUI(page, "Перемещение");
  let stock = await data(
    await request.get(`/api/v1/stock/balances/${f.product.id}`),
  );
  expect([stock.on_hand, stock.available]).toEqual([5, 3]);
  const original = await data(
    await request.get(`/api/v1/documents/${transfer}/print`),
  );
  await page
    .getByRole("link", { name: "Исправить документ", exact: true })
    .click();
  await page
    .getByLabel("Причина исправления")
    .fill("Переместили лишнюю упаковку");
  await page.getByText("Выбрать исходные движения", { exact: true }).click();
  await page.getByRole("button", { name: "Добавить пару зон" }).first().click();
  await expect(page.getByLabel("Разница со знаком, поправка 1")).toHaveValue(
    "1",
  );
  await expect(page.getByLabel("Разница со знаком, поправка 2")).toHaveValue(
    "-1",
  );
  await saveDraft(page);
  await postUI(page, "Исправление");
  expect(
    await data(await request.get(`/api/v1/documents/${transfer}/print`)),
  ).toEqual(original);
  stock = await data(
    await request.get(`/api/v1/stock/balances/${f.product.id}`),
  );
  expect([stock.on_hand, stock.available]).toEqual([5, 4]);
  await page.goto(
    `/documents/new/supplier_return?product_id=${f.product.id}&lot_id=${f.lot}&zone=quarantine&receipt_id=${f.doc.id}`,
  );
  await page
    .getByLabel("Основание операции", { exact: true })
    .fill("Возврат поставщику после осмотра");
  await expect(page.getByLabel(`Количество, партия ${f.lot}`)).toHaveValue("1");
  await saveDraft(page);
  await expect(
    page.getByLabel("Исходное поступление", { exact: true }),
  ).toBeDisabled();
  await postUI(page, "Возврат поставщику");
  stock = await data(
    await request.get(`/api/v1/stock/balances/${f.product.id}`),
  );
  expect([stock.on_hand, stock.available]).toEqual([4, 4]);
});

test("сроки: фактическая проверка, списание и архив выбывшей партии", async ({
  page,
  request,
}, info) => {
  test.setTimeout(120000);
  const f = await fixture(
    request,
    "expiry-" + info.project.name,
    2,
    "2026-12-20",
  );
  await login(page);
  await page.goto("/stock/expiring");
  await expect(
    page.getByRole("link", {
      name: "expiry-" + info.project.name,
      exact: true,
    }),
  ).toBeVisible();
  const row = page
    .getByRole("row")
    .filter({ hasText: "expiry-" + info.project.name });
  await row
    .getByRole("button", { name: `Зафиксировать проверку партии ${f.lot}` })
    .click();
  const dialog = page.getByRole("dialog");
  await dialog
    .getByLabel("Результат фактической проверки")
    .fill("Упаковка повреждена, требуется списание");
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await row.getByRole("link", { name: "Списать", exact: true }).click();
  await page
    .getByLabel("Основание операции", { exact: true })
    .fill("Повреждение упаковки");
  await page.getByLabel(`Количество, партия ${f.lot}`).fill("2");
  const writeOff = await saveDraft(page);
  await postUI(page, "Списание");
  await page.goto(`/stock/expiry-checks?lot_id=${f.lot}&zone=main`);
  await expect(
    page.getByText("Упаковка повреждена, требуется списание", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: /Привязать действие к проверке/ })
    .click();
  await page
    .getByRole("dialog")
    .getByLabel("Проведённое действие")
    .selectOption(String(writeOff));
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Сохранить", exact: true })
    .click();
  await expect(
    page.getByRole("link", { name: `Документ № ${writeOff}`, exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await widths(page);
  await capture(page, "expiry-archive");
  await page.goto("/stock/expiring");
  await expect(
    page.getByRole("link", {
      name: "expiry-" + info.project.name,
      exact: true,
    }),
  ).toHaveCount(0);
});

test("инвентаризация: пустой факт, ноль, соседний ввод и движение туда-обратно", async ({
  page,
  request,
}, info) => {
  test.setTimeout(180000);
  const a = await fixture(request, "inventory-a-" + info.project.name, 3);
  const b = await fixture(request, "inventory-b-" + info.project.name, 2);
  await manual(request, "transfers", a.lot, 3);
  await manual(request, "transfers", b.lot, 2);
  await login(page);
  await page.goto("/documents/new/inventory");
  await page.getByLabel("Зона инвентаризации").selectOption("quarantine");
  await page
    .getByRole("button", { name: "Создать ведомость", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: /Документ №/ })).toBeVisible();
  const id = Number(page.url().match(/documents\/(\d+)/)![1]);
  let doc = await data(await request.get(`/api/v1/documents/${id}`));
  const la = doc.lines.find((l: { lot_id: number }) => l.lot_id === a.lot);
  const lb = doc.lines.find((l: { lot_id: number }) => l.lot_id === b.lot);
  await page
    .getByRole("button", {
      name: `Начать пересчёт, строка ${la.number}`,
      exact: true,
    })
    .click();
  await expect(
    page.getByLabel(`Факт, строка ${la.number}`, { exact: true }),
  ).toHaveValue("");
  await page
    .getByRole("button", {
      name: `Сохранить факт, строка ${la.number}`,
      exact: true,
    })
    .click();
  doc = await data(await request.get(`/api/v1/documents/${id}`));
  expect(
    doc.lines.find((l: { id: number }) => l.id === la.id).actual_quantity,
  ).toBeNull();
  await page.getByLabel(`Факт, строка ${la.number}`, { exact: true }).fill("0");
  await page
    .getByLabel(`Причина расхождения, строка ${la.number}`, { exact: true })
    .fill("Не обнаружено при осмотре");
  await page
    .getByRole("button", {
      name: `Начать пересчёт, строка ${lb.number}`,
      exact: true,
    })
    .click();
  await expect(
    page.getByLabel(`Факт, строка ${la.number}`, { exact: true }),
  ).toHaveValue("0");
  await page.getByLabel(`Факт, строка ${lb.number}`, { exact: true }).fill("2");
  await page
    .getByRole("button", {
      name: `Сохранить факт, строка ${lb.number}`,
      exact: true,
    })
    .click();
  await page
    .getByRole("button", {
      name: `Сохранить факт, строка ${la.number}`,
      exact: true,
    })
    .click();
  // Any other quarantined lots in this shared fixture are counted independently via API.
  doc = await data(await request.get(`/api/v1/documents/${id}`));
  for (const l of doc.lines.filter(
    (l: { id: number }) => ![la.id, lb.id].includes(l.id),
  )) {
    doc = await data(
      await request.post(`/api/v1/inventories/${id}/lines/${l.id}/start`, {
        headers,
        data: { revision: doc.revision },
      }),
    );
    const current = doc.lines.find((row: { id: number }) => row.id === l.id);
    doc = await data(
      await request.put(`/api/v1/inventories/${id}/lines/${l.id}/count`, {
        headers,
        data: {
          revision: doc.revision,
          quantity: current.expected_quantity,
          codes: current.scans
            .filter((s: { result: string }) => s.result === "expected")
            .map((s: { raw: string }) => s.raw),
        },
      }),
    );
  }
  await page
    .getByRole("button", { name: "Загрузить свежую ведомость", exact: true })
    .click();
  await manual(request, "transfers", b.lot, 1, "quarantine", "main");
  await manual(request, "transfers", b.lot, 1, "main", "quarantine");
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Закрыть ведомость", exact: true })
    .click();
  await expect(page.locator("main").getByRole("alert").first()).toBeVisible();
  await page
    .getByRole("button", { name: "Перейти к строке с ошибкой" })
    .click();
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", {
      name: `Начать заново, строка ${lb.number}`,
      exact: true,
    })
    .click();
  await page.getByLabel(`Факт, строка ${lb.number}`, { exact: true }).fill("2");
  await page
    .getByRole("button", {
      name: `Сохранить факт, строка ${lb.number}`,
      exact: true,
    })
    .click();
  await widths(page);
  await capture(page, "inventory");
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Закрыть ведомость", exact: true })
    .click();
  await expect(
    page.getByText("Ведомость закрыта.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: /Созданное исправление №/ }),
  ).toBeVisible();
  await page.getByRole("link", { name: /Созданное исправление №/ }).click();
  await expect(
    page.getByRole("region", { name: "Сохранённое исправление" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: /^Исправление №/ }),
  ).toBeVisible();
  await expect(page.locator("main").getByRole("alert")).toHaveCount(0);
  await page.goto(`/documents/${id}`);
  await page.getByRole("link", { name: "Печатная форма", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: `Инвентаризация № ${id}`, exact: true }),
  ).toBeVisible();
  await capture(page, "inventory-print");
  if (info.project.name === "chromium")
    await page.pdf({ path: "artifacts/stage4/inventory.pdf", format: "A4" });
});

test("ведомость: найденная выбывшая партия, идентификация и запрет руководителю", async ({
  page,
  request,
}, info) => {
  test.setTimeout(120000);
  const f = await fixture(request, "found-" + info.project.name, 1);
  await manual(request, "write-offs", f.lot, 1);
  await login(page);
  await page.goto("/documents/new/inventory");
  await page
    .getByRole("button", { name: "Создать ведомость", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: /Документ №/ })).toBeVisible();
  const id = Number(page.url().match(/documents\/(\d+)/)![1]);
  await page.getByText("Добавить найденный товар", { exact: true }).click();
  await page.getByLabel("Идентификация находки").selectOption("unknown");
  const product = page.getByLabel("Фасовка", { exact: true });
  for (
    let i = 0;
    i < 5 &&
    (await product.locator(`option[value="${f.product.id}"]`).count()) === 0;
    i++
  ) {
    const before = await product.locator("option").count();
    await page
      .getByRole("button", { name: "Загрузить ещё фасовки (список неполный)" })
      .click();
    await expect
      .poll(() => product.locator("option").count())
      .toBeGreaterThan(before);
  }
  await product.selectOption(String(f.product.id));
  await page
    .getByLabel("Пояснение найденного товара")
    .fill("Найдена упаковка без номера партии");
  await page
    .getByRole("button", { name: "Добавить в ведомость", exact: true })
    .click();
  await expect(
    page.getByText(
      "Строка добавлена. Установите партию и начните её пересчёт.",
      { exact: true },
    ),
  ).toBeVisible();
  const doc = await data(await request.get(`/api/v1/documents/${id}`));
  const line = doc.lines.find(
    (l: { product_id: number }) => l.product_id === f.product.id,
  );
  await expect(
    page.getByRole("button", {
      name: `Начать пересчёт, строка ${line.number}`,
      exact: true,
    }),
  ).toBeDisabled();
  await page
    .getByText(`Установить партию строки ${line.number}`, { exact: true })
    .click();
  const section = page.locator(`#inventory-line-${line.id}`);
  await section
    .getByLabel("Номер накладной основания")
    .fill("found-" + info.project.name);
  await section
    .getByLabel("Поступление найденного товара", { exact: true })
    .selectOption(String(f.doc.id));
  page.once("dialog", (d) => d.accept());
  await section
    .getByRole("button", { name: new RegExp(`^Выбрать партию ${f.lot} ·`) })
    .click();
  await section
    .getByRole("button", {
      name: `Начать пересчёт, строка ${line.number}`,
      exact: true,
    })
    .click();
  await section
    .getByLabel(`Факт, строка ${line.number}`, { exact: true })
    .fill("1");
  await section
    .getByLabel(`Причина расхождения, строка ${line.number}`, { exact: true })
    .fill("Ошибочно списанная упаковка найдена");
  await section
    .getByRole("button", {
      name: `Сохранить факт, строка ${line.number}`,
      exact: true,
    })
    .click();
  await expect(
    page.getByText(`Факт строки ${line.number} сохранён.`, { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Аптечный склад", exact: true }),
  ).toBeVisible();
  await login(page, "manager");
  await page.goto(`/documents/${id}`);
  await expect(
    page.getByRole("heading", { name: "Ведомость · Основная", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Закрыть ведомость", exact: true }),
  ).toHaveCount(0);
  const forbidden = await page.request.post(`/api/v1/inventories/${id}/close`, {
    headers,
    data: { revision: 1 },
  });
  expect(forbidden.status()).toBe(403);
  await page.goto("/documents/new/transfer");
  await expect(
    page.getByRole("heading", { name: "Доступ ограничен", exact: true }),
  ).toBeVisible();
});

async function markedFixture(
  request: APIRequestContext,
  name: string,
  gtin: string,
  quantity = 102,
) {
  await apiLogin(request, "manager");
  const product = await data(
    await request.post("/api/v1/products", {
      headers,
      data: {
        name,
        packaging: "1 пачка",
        manufacturer: "Учебная мастерская",
        tracking: "medicine",
        marked: true,
        gtin,
      },
    }),
  );
  await apiLogin(request);
  const suppliers = await data(await request.get("/api/v1/suppliers"));
  await data(
    await request.post("/api/v1/product-codes", {
      headers,
      data: {
        source: "supplier",
        supplier_id: suppliers.find(
          (s: { inn: string }) => s.inn === "0000000017",
        ).id,
        code: name,
        product_id: product.id,
      },
    }),
  );
  const codes = Array.from(
    { length: quantity },
    (_, i) => gtin + "m" + String(i + 1).padStart(12, "0"),
  );
  const xml = (await readFile("../demo/invoices/d08.xml", "utf8"))
    .replace("<НомерДок>Д-08</НомерДок>", `<НомерДок>${name}</НомерДок>`)
    .replace("00008", name)
    .replace(
      /(<Количество[^>]*>).*?(<\/Количество>)/s,
      (_, start, end) => start + quantity + end,
    )
    .replace(
      /<СписокКиз.*?<\/СписокКиз>/s,
      `<СписокКиз ТипКиз="SGTIN">${codes.map((c) => `<ЗначениеКиз>${c}</ЗначениеКиз>`).join("")}</СписокКиз>`,
    );
  const d = await data(
    await request.post("/api/v1/receipts/import", {
      headers: { ...headers, "Content-Type": "application/xml" },
      data: xml,
    }),
  );
  let doc = await data(await request.get(`/api/v1/documents/${d.id}`));
  await data(
    await request.post("/api/v1/integrations/mdlp/notifications", {
      headers: { "X-MDLP-Key": "browser-tests-mdlp-key-000000000000" },
      data: {
        external_id: name,
        sender_place: "demo-sender",
        recipient_place: "demo-point",
        invoice_number: name,
        invoice_date: "2026-12-06",
        sgtins: codes,
      },
    }),
  );
  doc = await data(
    await request.put(`/api/v1/receipts/${d.id}/checks`, {
      headers,
      data: {
        revision: doc.revision,
        lines: [
          {
            line_id: doc.lines[0].id,
            presented: quantity,
            accepted: quantity,
            lots: [
              { number: "Д08-А", expiry: "2030-12-31", accepted: quantity },
            ],
            scans: codes.map((raw) => ({
              raw,
              result: "accepted",
              lot_index: 0,
            })),
          },
        ],
      },
    }),
  );
  await data(
    await request.post(`/api/v1/receipts/${d.id}/post`, {
      headers,
      data: { revision: doc.revision },
    }),
  );
  return { product, lot: doc.lines[0].lots[0].id, receipt: doc.id, codes };
}
test("пропущенная пачка: добавление и обратная поправка к поступлению", async ({
  page,
  request,
}, info) => {
  const gtin =
    info.project.name === "chromium" ? "04601234567003" : "04601234567004";
  const f = await markedFixture(request, "extra-" + info.project.name, gtin, 1);
  const code = gtin + "m000000000099";
  await login(page);
  for (const delta of [1, -1]) {
    await page.goto(`/documents/new/correction?base_document_id=${f.receipt}`);
    await page.getByLabel("Причина исправления").fill("Повторная сверка");
    await page.getByText("Единица пропущена при поступлении").click();
    await page
      .getByLabel("Партия и строка пропущенной единицы")
      .selectOption({ index: 1 });
    await page
      .getByRole("button", { name: "Добавить пропущенную единицу" })
      .click();
    await page.getByLabel("SGTIN, поправка 1").fill(code);
    await page.getByLabel("Разница со знаком, поправка 1").fill(String(delta));
    await saveDraft(page);
    await postUI(page, "Исправление");
    const balance = await data(
      await request.get(`/api/v1/stock/balances/${f.product.id}`),
    );
    expect([balance.on_hand, balance.available]).toEqual([
      delta === 1 ? 2 : 1,
      0,
    ]);
  }
});
test("маркировка: выбор на 3 страницах, запрет отпуска и замена набора при пересчёте", async ({
  page,
  request,
}, info) => {
  test.setTimeout(150000);
  const f = await markedFixture(
    request,
    "marked-ops-" + info.project.name,
    info.project.name === "chromium" ? "04601234567001" : "04601234567002",
  );
  await login(page);
  await page.goto(
    `/documents/new/transfer?product_id=${f.product.id}&zone=main`,
  );
  await page
    .getByLabel("Основание операции", { exact: true })
    .fill("Осмотр маркированных пачек");
  await page
    .getByRole("button", {
      name: `Выбрать партию ${f.lot} · ${f.codes[0]}`,
      exact: true,
    })
    .click();
  await page.getByRole("button", { name: "Далее", exact: true }).click();
  await page
    .getByRole("button", {
      name: `Выбрать партию ${f.lot} · ${f.codes[50]}`,
      exact: true,
    })
    .click();
  await page.getByRole("button", { name: "Далее", exact: true }).click();
  await page
    .getByRole("button", {
      name: `Выбрать партию ${f.lot} · ${f.codes[101]}`,
      exact: true,
    })
    .click();
  await expect(page.getByLabel(`Количество, партия ${f.lot}`)).toHaveValue("3");
  await saveDraft(page);
  await postUI(page, "Перемещение");
  await page.goto(`/stock/${f.product.id}`);
  await expect(
    page.getByRole("heading", { name: f.product.name, exact: true }),
  ).toBeVisible();
  const returnedPack = page
    .getByRole("row")
    .filter({ hasText: f.codes[0] })
    .filter({ hasText: "Карантин" });
  for (let i = 0; i < 3 && (await returnedPack.count()) === 0; i++) {
    await page.getByRole("button", { name: "Далее", exact: true }).click();
    await expect(
      page.getByText(`Страница ${i + 2}`, { exact: true }),
    ).toBeVisible();
    await expect(page.getByText("Загрузка…", { exact: true })).toHaveCount(0);
  }
  await returnedPack.locator("summary").filter({ hasText: "Действия" }).click();
  await returnedPack
    .getByRole("link", { name: "Переместить", exact: true })
    .click();
  await page
    .getByLabel("Основание операции", { exact: true })
    .fill("Проверка неподтверждённой пачки");
  await saveDraft(page);
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Провести документ", exact: true })
    .click();
  await expect(page.locator("main").getByRole("alert").first()).toBeVisible();
  await expect(
    page.getByLabel("Основание операции", { exact: true }),
  ).toHaveValue("Проверка неподтверждённой пачки");
  await page.getByText("Отмена черновика", { exact: true }).click();
  await page
    .getByLabel("Причина отмены", { exact: true })
    .fill("Отпуск запрещён");
  page.once("dialog", (d) => d.accept());
  await page
    .getByRole("button", { name: "Отменить документ", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Перемещение · Отменён", exact: true }),
  ).toBeVisible();
  await page.goto("/documents/new/inventory");
  await page.getByLabel("Зона инвентаризации").selectOption("quarantine");
  await page
    .getByRole("button", { name: "Создать ведомость", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: /Документ №/ })).toBeVisible();
  const id = Number(page.url().match(/documents\/(\d+)/)![1]);
  const doc = await data(await request.get(`/api/v1/documents/${id}`));
  const l = doc.lines.find((l: { lot_id: number }) => l.lot_id === f.lot);
  await page
    .getByRole("button", {
      name: `Начать пересчёт, строка ${l.number}`,
      exact: true,
    })
    .click();
  await page.getByLabel(`Факт, строка ${l.number}`, { exact: true }).fill("3");
  for (const code of [f.codes[0], f.codes[50], f.codes[100]]) {
    const scanner = page.getByLabel(`Сканер пересчёта, строка ${l.number}`, {
      exact: true,
    });
    await scanner.fill(code);
    await scanner.press("Enter");
    await expect(scanner).toBeFocused();
  }
  await expect(
    page.getByRole("button", {
      name: `Сохранить факт, строка ${l.number}`,
      exact: true,
    }),
  ).toBeDisabled();
  await page
    .getByLabel(`Причина расхождения, строка ${l.number}`, { exact: true })
    .fill("Обнаружена подмена пачки при том же количестве");
  await page
    .getByRole("button", {
      name: `Сохранить факт, строка ${l.number}`,
      exact: true,
    })
    .click();
  await expect(
    page.getByText("Отсутствуют при пересчёте: " + f.codes[101], {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByText("Найдены при пересчёте: " + f.codes[100], { exact: true }),
  ).toBeVisible();
  await capture(page, "marked-inventory");
});

test("просроченная партия списывается при нулевой доступности", async ({
  page,
}, info) => {
  test.setTimeout(60000);
  await login(page);
  await page.goto("/stock/expiring");
  await page.getByRole("button", { name: "Просрочено", exact: true }).click();
  const row = page
    .getByRole("row")
    .filter({ hasText: "expired-" + info.project.name });
  await expect(row).toBeVisible();
  await widths(page);
  await capture(page, "expired");
  await row.getByRole("link", { name: "Списать", exact: true }).click();
  await page
    .getByLabel("Основание операции", { exact: true })
    .fill("Истёк срок годности");
  await page.getByLabel(/^Количество, партия /).fill("3");
  await saveDraft(page);
  await postUI(page, "Списание");
  await page.goto("/stock/expiring");
  await page.getByRole("button", { name: "Просрочено", exact: true }).click();
  await expect(
    page.getByRole("row").filter({ hasText: "expired-" + info.project.name }),
  ).toHaveCount(0);
});

test("сроки: пустой экран, длинная ошибка и управление осмотром с клавиатуры", async ({
  page,
  request,
}, info) => {
  test.setTimeout(120000);
  const f = await fixture(
    request,
    "Осмотр с клавиатуры " + info.project.name,
    1,
    "2026-12-20",
  );
  await login(page);
  await page.goto("/documents/new/write_off");
  await expect(
    page.getByRole("button", { name: "Создать черновик", exact: true }),
  ).toBeDisabled();
  await widths(page);
  await page.route("**/api/v1/stock/expiring?*", (route) =>
    route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({
        code: "test",
        message:
          "Не удалось получить сроки. " +
          "Длинное пояснение ошибки для проверки переноса текста. ".repeat(12),
      }),
    }),
  );
  await page.goto("/stock/expiring");
  await expect(page.locator("main").getByRole("alert")).toContainText(
    "Не удалось получить сроки",
  );
  await widths(page);
  await page.unroute("**/api/v1/stock/expiring?*");
  await page
    .getByRole("button", { name: "Повторить загрузку", exact: true })
    .focus();
  await page.keyboard.press("Enter");
  const open = page.getByRole("button", {
    name: `Зафиксировать проверку партии ${f.lot}`,
    exact: true,
  });
  await expect(open).toBeVisible();
  await open.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog
    .getByLabel("Результат фактической проверки", { exact: true })
    .focus();
  await page.keyboard.type("Осмотр выполнен");
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(dialog).toHaveCount(0);
  await expect(open).toBeFocused();
  await page
    .getByRole("button", { name: "Лекарства: менее 6 месяцев", exact: true })
    .click();
  await expect(
    page.getByText("Подходящих партий на этой странице нет.", { exact: true }),
  ).toBeVisible();
  await widths(page);
});
