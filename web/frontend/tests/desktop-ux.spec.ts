import { test, expect } from "@playwright/test";
const root = "/a/" + encodeURIComponent(process.env.E2E_AUTH_ACCOUNT || "cf");
test.beforeEach(async ({ page }) => {
  const username = process.env.E2E_AUTH_USERNAME,
    password = process.env.E2E_AUTH_PASSWORD;
  test.skip(!username || !password, "需要本地测试登录");
  const res = await page.request.post(
    (process.env.E2E_API_BASE || "http://localhost:8000") + "/api/auth/login",
    { data: { username, password } },
  );
  expect(res.ok()).toBeTruthy();
});
test("桌面导航、视角、图表月份与主题记忆", async ({ page }) => {
  await page.goto(root);
  await expect(page.locator(".cl-months button")).toHaveCount(6);
  await page.locator(".cl-months button").first().click();
  await expect(page.getByLabel("查看月份")).toHaveValue("0");
  await page.getByRole("button", { name: "账单与付款安排" }).click();
  await expect(page.getByTestId("management-cost")).toContainText(
    "本月账单净额",
  );
  await page.getByRole("button", { name: "收藏当前页面" }).click();
  await page.getByRole("button", { name: "切换深色" }).click();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("link", { name: /收藏 · 仪表盘/ })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "账单与付款安排" }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "收起导航" }).click();
  await page.getByRole("button", { name: "展开导航" }).click();
  await page.keyboard.press("Control+k");
  await page.locator("dialog input").fill("成本透视");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(root + "/cost/explorer");
});
test("成本日期、异常摘要和助手草稿", async ({ page }) => {
  let sent = 0;
  await page.route("**/v1/chatbot/chat**", (route) => {
    sent++;
    return route.abort();
  });
  await page.goto(root + "/cost");
  await page.locator(".cl-message>summary").click();
  await expect(page.locator(".cl-message")).toHaveAttribute("open", "");
  await page.getByRole("button", { name: "7天", exact: true }).click();
  await page.goto(root + "/cost-trend");
  await expect(
    page.getByRole("button", { name: "7天", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "打开AI助手" }).click();
  await page.locator(".cl-chat button").filter({ hasText: "扣款高峰" }).click();
  await expect(page.locator(".cl-chat textarea")).toHaveValue(/批量续订/);
  await page.keyboard.press("Escape");
  await expect(page.locator(".cl-chat")).toHaveCount(0);
  expect(sent).toBe(0);
});
test("资源抽屉、缓存搜索与筛选结果恢复", async ({ page }) => {
  await page.goto(root + "/resources");
  const cost = page.locator("main th").last();
  await cost.click();
  await expect(cost).toHaveAttribute("aria-sort", "ascending");
  await cost.click();
  await expect(cost).toHaveAttribute("aria-sort", "descending");
  const row = page.locator("tbody tr").first();
  await row.click();
  const drawer = page.locator("dialog.cl-drawer");
  await expect(drawer).toBeVisible();
  const id = await drawer.locator("code").innerText();
  await page.keyboard.press("Escape");
  await page.locator("main input[type=text]").first().fill(id);
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await page.reload();
  await expect(page.locator("main input[type=text]").first()).toHaveValue(id);
  await page.keyboard.press("Meta+k");
  await page.locator("dialog input").fill(id);
  await expect(page.locator("dialog a").first()).toContainText(id);
  await page.keyboard.press("Escape");
  await page.locator("tbody tr").first().press("Enter");
  await drawer.getByRole("link").click();
  await expect(page).toHaveURL(
    root + "/resources/" + encodeURIComponent(id) + "?type=ecs",
  );
});
for (const theme of ["light", "dark"]) {
  test("五个重点页面与企业工作台 · " + theme, async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.addInitScript(
      (value) => localStorage.setItem("cl-theme", value),
      theme,
    );
    for (const [path, visible] of [
      ["", ".cl-trend"],
      ["/cost", ".cl-message"],
      ["/resources", "main tbody tr"],
      ["/optimization", ".cl-outcome"],
      ["/operations", ".cl-guidance"],
      ["/enterprise", ".cl-enterprise nav"],
    ]) {
      await page.goto(path === "/enterprise" ? path : root + path);
      await expect(page.locator(visible).first()).toBeVisible({
        timeout: 30000,
      });
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      for (const width of [1024, 1440, 1920]) {
        await page.setViewportSize({
          width,
          height: width === 1024 ? 768 : 1000,
        });
        await expect
          .poll(
            () =>
              page.evaluate(
                () => document.documentElement.scrollWidth <= innerWidth,
              ),
            { message: path + " " + width },
          )
          .toBeTruthy();
        if (path === "/resources") {
          const info = await page
            .locator(".cl-table")
            .evaluate((e) => [e.clientWidth, e.scrollWidth]);
          expect(info[1]).toBeLessThanOrEqual(info[0] + 1);
        }
      }
    }
    expect(errors).toEqual([]);
  });
}
