import { test, expect, type Page } from "@playwright/test";
import { mkdir } from "node:fs/promises";
const viewports = [
  { width: 320, height: 568 },
  { width: 375, height: 812 },
  { width: 390, height: 844 },
  { width: 768, height: 1024 },
  { width: 1024, height: 768 },
  { width: 1366, height: 768 },
  { width: 1920, height: 1080 },
  { width: 844, height: 390 },
];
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
async function openFilters(page: Page) {
  const toggle = page.getByRole("button", {
    name: "Фильтры",
    exact: true,
    includeHidden: true,
  });
  await toggle.waitFor({ state: "attached" });
  if (
    (await toggle.isVisible()) &&
    (await toggle.getAttribute("aria-expanded")) === "false"
  )
    await toggle.click();
}
async function login(page: Page, role = "manager") {
  await page.goto("/login");
  await page.getByLabel("Логин", { exact: true }).fill(role);
  await page.getByLabel("Пароль", { exact: true }).fill(role + "-test");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Остатки", exact: true }),
  ).toBeVisible();
}
test("сеанс, роли, прямые ссылки, CSRF и выход", async ({ page }) => {
  await login(page);
  await page.goto("/login");
  await expect(
    page.getByRole("heading", { name: "Остатки", exact: true }),
  ).toBeVisible();
  await page.reload();
  await expect(page.getByText("Руководитель теста")).toBeVisible();
  await page.goto("/admin/settings");
  await expect(
    page.getByRole("button", { name: "Изменить настройки" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Аптечный склад", exact: true }),
  ).toBeVisible();
  await login(page, "pharm");
  await page.goto("/admin/users");
  await expect(
    page.getByRole("heading", { name: "Доступ ограничен" }),
  ).toBeVisible();
  const denied = await page.request.get("/api/v1/users");
  expect(denied.status()).toBe(403);
  const csv = await page.request.get(
    "/api/v1/reports/accounting.csv?date_from=2026-12-01&date_to=2026-12-31",
  );
  expect(csv.status()).toBe(403);
  const origin = await page.request.post("/api/v1/auth/logout", {
    headers: { Origin: "https://foreign.invalid", "X-CSRF-Protection": "1" },
  });
  expect(origin.status()).toBe(403);
  await page.context().clearCookies();
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Аптечный склад" }),
  ).toBeVisible();
  await expect(page.getByText("Руководитель теста")).toHaveCount(0);
});
test("создание и изменение справочника без потери нулевой нормы", async ({
  page,
}, info) => {
  await login(page);
  await page.goto("/catalog/products");
  await page.getByRole("button", { name: "Добавить", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog
    .getByLabel("Название", { exact: true })
    .fill("Проверка " + info.project.name);
  await dialog.getByLabel("Фасовка", { exact: true }).fill("10 шт.");
  await dialog.getByLabel("Производитель", { exact: true }).fill("Учебный");
  await dialog.getByLabel("Норма (пусто — не задана)").fill("0");
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  const products = await page.request.get(
    "/api/v1/products?offset=100&limit=100",
  );
  expect(
    (await products.json()).find(
      (p: { name: string }) => p.name === "Проверка " + info.project.name,
    ).target_stock,
  ).toBe(0);
  await page.getByRole("button", { name: "Далее", exact: true }).click();
  await page.getByRole("button", { name: "Далее", exact: true }).click();
  const row = page
    .getByRole("row")
    .filter({ hasText: "Проверка " + info.project.name });
  await row.getByRole("button", { name: "Изменить", exact: true }).click();
  await dialog.getByLabel("Норма (пусто — не задана)").fill("");
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(row).toContainText("Норма: Не задана");
  await row.getByRole("button", { name: "Изменить", exact: true }).click();
  await dialog.getByLabel("В архиве", { exact: true }).check();
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(row).toContainText("В архиве");
});
test("пагинация, поиск и мобильная ширина", async ({ page }) => {
  await login(page);
  await page.goto("/catalog/products");
  await page.getByRole("button", { name: "Далее", exact: true }).click();
  await expect(page.getByText("Страница 2")).toBeVisible();
  await page.getByRole("button", { name: "Далее", exact: true }).click();
  await expect(page.getByText("Страница 3")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Далее", exact: true }),
  ).toBeDisabled();
  await page.goto("/stock");
  await openFilters(page);
  await page
    .getByLabel("Поиск по названию, ID или коду")
    .fill("нет-такого-товара");
  await expect(
    page.getByText("По выбранным условиям ничего не найдено."),
  ).toBeVisible();
  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    await fits(page);
  }
  await page.screenshot({
    path: `test-results/stock-${test.info().project.name}.png`,
    fullPage: true,
  });
});

test("настройки, сотрудники, поставщики и сопоставление", async ({
  page,
}, info) => {
  await login(page);
  await page.goto("/admin/settings");
  await page.getByRole("button", { name: "Изменить настройки" }).click();
  await page.getByLabel("Горизонт предупреждения, дней").fill("45");
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(
    page.getByText("Предупреждать об истечении срока за 45 дней"),
  ).toBeVisible();
  await page.goto("/admin/users");
  await page.getByRole("button", { name: "Добавить", exact: true }).click();
  await page
    .getByLabel("Логин", { exact: true })
    .fill("staff-" + info.project.name);
  await page
    .getByLabel("Имя", { exact: true })
    .fill("Новый сотрудник " + info.project.name);
  await page.getByLabel("Пароль", { exact: true }).fill("staff-test");
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(
    page.getByText("Новый сотрудник " + info.project.name, { exact: true }),
  ).toBeVisible();
  await page.goto("/catalog/suppliers");
  await page.getByRole("button", { name: "Добавить", exact: true }).click();
  await page
    .getByLabel("Название", { exact: true })
    .fill("Поставщик " + info.project.name);
  await page
    .getByLabel("ИНН", { exact: true })
    .fill(info.project.name === "chromium" ? "1234567890" : "1234567891");
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(
    page.getByText("Поставщик " + info.project.name, { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Аптечный склад", exact: true }),
  ).toBeVisible();
  await login(page, "pharm");
  await page.goto("/catalog/products");
  await expect(
    page.getByRole("button", { name: "Добавить", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Сопоставить код" }).click();
  await page
    .getByLabel("Внешний код", { exact: true })
    .fill("cash-" + info.project.name);
  await expect(
    page.getByLabel("Фасовка и производитель").locator("option"),
  ).not.toHaveCount(0);
  await page.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});
test("документ, партия, прямые ссылки и фильтры журнала", async ({ page }) => {
  await login(page, "pharm");
  await page.getByRole("link", { name: "Товар 000", exact: true }).click();
  await expect(page.getByText("На складе: 3 · Доступно: 3")).toBeVisible();
  await page.reload();
  await expect(page.getByText("На складе: 3 · Доступно: 3")).toBeVisible();
  await page.getByRole("link", { name: "00017", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Поступление · Проведён" }),
  ).toBeVisible();
  await page.goto("/documents?kind=receipt&number=00017");
  await page.getByRole("link", { name: "00017", exact: true }).click();
  await page.getByRole("link", { name: "К журналу" }).click();
  await expect(page.getByLabel("Номер", { exact: true })).toHaveValue("00017");
});
test("ошибка загрузки восстанавливается безопасным повтором", async ({
  page,
}) => {
  await login(page);
  await expect(page.getByRole("table")).toBeVisible();
  await page.route("**/api/v1/stock/balances?*", (route) =>
    route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ code: "test", message: "Временная ошибка" }),
    }),
  );
  await page.getByRole("button", { name: "Обновить", exact: true }).click();
  const alert = page.getByRole("main").getByRole("alert");
  await expect(alert).toContainText("Временная ошибка");
  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    await fits(page);
  }
  await page.unroute("**/api/v1/stock/balances?*");
  await page.getByRole("button", { name: "Повторить загрузку" }).click();
  await expect(alert).toHaveCount(0);
});

test("поздний ответ поиска не заменяет свежий; обрыв связи виден", async ({
  page,
}) => {
  await login(page);
  await openFilters(page);
  const started = Promise.withResolvers<void>();
  const release = Promise.withResolvers<void>();
  const completed = Promise.withResolvers<void>();
  await page.route("**/api/v1/stock/balances?*", async (route) => {
    const q = new URL(route.request().url()).searchParams.get("q");
    if (q === "Товар 001") {
      const response = await route.fetch();
      started.resolve();
      await release.promise;
      await route.fulfill({ response });
      completed.resolve();
    } else if (q === "connection-test") await route.abort("failed");
    else await route.continue();
  });
  const search = page.getByLabel("Поиск по названию, ID или коду");
  await search.fill("Товар 001");
  await started.promise;
  await search.fill("Товар 002");
  await expect(
    page.getByRole("link", { name: "Товар 002", exact: true }),
  ).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(1);
  release.resolve();
  await completed.promise;
  await expect(
    page.getByRole("link", { name: "Товар 002", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Товар 001", exact: true }),
  ).toHaveCount(0);
  await search.fill("connection-test");
  await expect(page.getByRole("main").getByRole("alert")).toContainText(
    "Связь прервана",
  );
});

test("заполненные экраны, меню и диалог на восьми размерах", async ({
  page,
}, info) => {
  test.setTimeout(120000);
  await mkdir("docs/screenshots", { recursive: true });
  await login(page);
  for (const path of [
    "/stock",
    "/catalog/products",
    "/documents",
    "/admin/users",
  ]) {
    await page.goto(path);
    await expect(page.getByRole("table")).toBeVisible();
    if (path === "/stock") {
      await openFilters(page);
      await page.getByLabel("Наличие", { exact: true }).selectOption("true");
      await page.getByLabel("Поиск по названию, ID или коду").fill("Товар 000");
      await expect(
        page.getByRole("link", { name: "Товар 000", exact: true }),
      ).toBeVisible();
      await expect(page.locator("tbody tr")).toHaveCount(1);
    }
    for (const viewport of viewports) {
      await page.setViewportSize(viewport);
      await fits(page);
      if (viewport.width < 1200) {
        await page.getByRole("button", { name: "Меню", exact: true }).click();
        await expect(
          page.getByRole("navigation", { name: "Основные разделы" }),
        ).toBeVisible();
        await fits(page);
        await page.getByRole("button", { name: "Меню", exact: true }).click();
      }
      if (
        viewport.width < 768 &&
        (path === "/stock" || path === "/documents")
      ) {
        await openFilters(page);
        await fits(page);
        await page
          .getByRole("button", { name: "Фильтры", exact: true })
          .click();
      }
      if (
        info.project.name === "chromium" &&
        path === "/stock" &&
        [390, 1366].includes(viewport.width)
      ) {
        await page.screenshot({
          path: `docs/screenshots/stock-${viewport.width}.png`,
          fullPage: true,
        });
      }
    }
  }
  await page.goto("/catalog/products");
  const add = page.getByRole("button", { name: "Добавить", exact: true });
  await add.click();
  const dialog = page.getByRole("dialog");
  await dialog
    .getByLabel("Название", { exact: true })
    .fill(
      "Длинное название лекарственного препарата для проверки переноса текста и сохранения доступности формы",
    );
  for (const viewport of viewports) {
    await page.setViewportSize(viewport);
    await fits(page);
    expect(
      await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    ).toBe(true);
    const save = dialog.getByRole("button", { name: "Сохранить", exact: true });
    await save.scrollIntoViewIfNeeded();
    expect(
      await save.evaluate((el) => {
        const rect = el.getBoundingClientRect();
        const hit = document.elementFromPoint(
          rect.x + rect.width / 2,
          rect.y + rect.height / 2,
        );
        return hit === el || el.contains(hit);
      }),
    ).toBe(true);
  }
  if (info.project.name === "chromium") {
    await page.setViewportSize({ width: 390, height: 844 });
    await dialog.evaluate((el) => el.scrollTo(0, 0));
    await page.screenshot({ path: "docs/screenshots/product-dialog-390.png" });
  }
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.keyboard.press("Escape");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel("Название", { exact: true })).toHaveValue(
    /Длинное название/,
  );
  page.once("dialog", (dialog) => dialog.accept());
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(add).toBeFocused();
});

test("защита последнего руководителя и обновление собственного профиля", async ({
  page,
}) => {
  await login(page);
  await page.goto("/admin/users");
  const row = page.getByRole("row").filter({ hasText: "Руководитель теста" });
  await row.getByRole("button", { name: "Изменить", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Активен", { exact: true }).uncheck();
  const refusal = page.waitForResponse(
    (r) => r.url().includes("/api/v1/users/") && r.request().method() === "PUT",
  );
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  expect((await refusal).status()).toBe(409);
  await expect(dialog.getByRole("alert")).toBeVisible();
  await dialog.getByLabel("Активен", { exact: true }).check();
  await dialog
    .getByLabel("Имя", { exact: true })
    .fill("Руководитель после изменения");
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("complementary")).toContainText(
    "Руководитель после изменения",
  );
  await page
    .getByRole("row")
    .filter({ hasText: "Руководитель после изменения" })
    .getByRole("button", { name: "Изменить", exact: true })
    .click();
  await dialog.getByLabel("Имя", { exact: true }).fill("Руководитель теста");
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  await expect(dialog).toHaveCount(0);
});

test("идентичность проведённого товара защищена, ошибка сохраняет ввод", async ({
  page,
}) => {
  await login(page);
  await page.goto("/catalog/products");
  await page
    .getByRole("row")
    .filter({ hasText: "Товар 000" })
    .getByRole("button", { name: "Изменить", exact: true })
    .click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Фасовка", { exact: true }).fill("Другая фасовка");
  const response = page.waitForResponse(
    (r) =>
      r.url().includes("/api/v1/products/") && r.request().method() === "PUT",
  );
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  expect((await response).status()).toBe(409);
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(dialog.getByLabel("Фасовка", { exact: true })).toHaveValue(
    "Другая фасовка",
  );
  page.once("dialog", (d) => d.accept());
  await dialog.getByRole("button", { name: "Закрыть форму" }).click();
});

test("сопоставление поставщика сохраняет контекст и отклоняет конфликт", async ({
  page,
}) => {
  await login(page, "pharm");
  await page.goto("/catalog/products");
  await page.getByRole("button", { name: "Сопоставить код" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Тип кода", { exact: true }).selectOption("supplier");
  await expect(dialog.getByLabel("Тип кода", { exact: true })).toHaveValue(
    "supplier",
  );
  await dialog.getByLabel("Внешний код", { exact: true }).fill("00042");
  await expect(
    dialog.getByLabel("Поставщик", { exact: true }).locator("option"),
  ).not.toHaveCount(0);
  const products = dialog.getByLabel("Фасовка и производитель", {
    exact: true,
  });
  await expect(products.locator("option")).toHaveCount(50);
  await products.selectOption({ index: 1 });
  const response = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/v1/product-codes") &&
      r.request().method() === "POST",
  );
  await dialog.getByRole("button", { name: "Сохранить", exact: true }).click();
  expect((await response).status()).toBe(409);
  await expect(dialog.getByRole("alert")).toBeVisible();
  await expect(dialog.getByLabel("Внешний код", { exact: true })).toHaveValue(
    "00042",
  );
  await dialog
    .getByRole("button", { name: "Загрузить ещё товары (список неполный)" })
    .click();
  await expect(products.locator("option")).toHaveCount(100);
  page.once("dialog", (d) => d.accept());
  await dialog.getByRole("button", { name: "Закрыть форму" }).click();
});

test("Фильтры и выбор операции с телефона", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await login(page, "pharm");
  const filters = page.getByRole("button", { name: "Фильтры" });
  const zone = page.getByLabel("Зона", { exact: true });
  await expect(zone).toBeHidden();
  await filters.click();
  await zone.selectOption("quarantine");
  await filters.click();
  await expect(filters).toContainText("1");
  await page.getByRole("button", { name: "Сбросить" }).click();
  await filters.click();
  await expect(zone).toHaveValue("");
  await page.getByRole("button", { name: "Меню" }).click();
  await page.getByRole("link", { name: "Документы", exact: true }).click();
  const toggle = page.getByText("Операция", { exact: true });
  await toggle.click();
  const menu = page.getByRole("navigation", {
    name: "Новая складская операция",
  });
  await expect(menu.getByRole("link")).toHaveCount(5);
  await fits(page);
  await toggle.press("Escape");
  await expect(menu).toBeHidden();
  await toggle.click();
  await menu.getByRole("link", { name: "Инвентаризация" }).click();
  await expect(
    page.getByRole("heading", { name: "Новая инвентаризация" }),
  ).toBeVisible();
});
