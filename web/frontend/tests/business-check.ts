import { expect, type Page } from "@playwright/test";

export async function verifyBusiness(page: Page, url: string) {
  await page.goto(url, { waitUntil: "domcontentloaded" });
  const panel = page.getByTestId("business");
  const tab = page.getByRole("button", { name: "业务核算", exact: true });
  const real = page.waitForResponse(
    (r) =>
      r.url().includes("/operations/business?") &&
      r.request().method() === "GET",
  );
  await tab.click();
  const response = await real;
  expect(response.ok()).toBeTruthy();
  const snapshot = await response.json();
  await expect(panel).toBeVisible();
  expect(Number(snapshot.business.before)).toBeCloseTo(
    Number(snapshot.business.after),
    8,
  );
  const item = snapshot.business.assets.find(
    (r: { instance: string }) => r.instance,
  );
  expect(item).toBeTruthy();
  const search = panel.getByPlaceholder(/搜索资源/);
  await search.fill(item.instance);
  await expect(
    panel.getByRole("row").filter({ hasText: item.instance }).first(),
  ).toBeVisible();
  await search.fill("");
  // Use a local fixture for writes. Never submit a binding or close to the real ledger.
  let rev = 0,
    locked = false;
  const asset = {
    ...item,
    instance: "fixture-1",
    product: "ecs",
    cost: 100,
    binding: null,
    previous: null,
  };
  const system = {
    name: "测试系统",
    count: 1,
    cost: 100,
    metrics: {},
    units: {},
    multiple: null as number | null,
  };
  const org = {
    name: "研发",
    cost: 100,
    saving: 20,
    budget: null as number | null,
    execution: null as number | null,
  };
  await page.route("**/operations/business?*", async (route) => {
    const req = route.request();
    if (req.method() === "POST") {
      const body = req.postDataJSON();
      expect(body.rev).toBe(rev);
      if (body.kind === "bindings") asset.binding = body.binding;
      if (body.kind === "metrics") {
        system.metrics = body.metrics;
        system.units = { api: 10, orders: null };
        system.multiple = 4;
      }
      if (body.kind === "budgets") {
        org.budget = Number(body.budget);
        org.execution = 125;
      }
      rev++;
      return route.fulfill({ json: { success: true } });
    }
    await route.fulfill({
      json: {
        ...snapshot,
        locked,
        business: {
          rev,
          assets: [asset],
          before: 100,
          after: 100,
          unassigned: rev ? 0 : 100,
          systems: rev ? [system] : [],
          departments: rev ? [org] : [],
          unknown_saving: 0,
          changes: rev
            ? [
                {
                  name: system.name,
                  status: "成本增长偏快",
                  added: 1,
                  removed: 0,
                  growth: 25,
                  volumes: { api: 3 },
                },
              ]
            : [],
        },
      },
    });
  });
  async function refresh() {
    await page.getByRole("button", { name: "预算与预测", exact: true }).click();
    await tab.click();
    await expect(panel.getByText(/fixture-1/).first()).toBeVisible();
  }
  await refresh();
  await panel.getByLabel("只看未归属").check();
  await panel.getByText("编辑归属", { exact: true }).click();
  async function fill(k: string, v: string) {
    await panel.locator('input[name="' + k + '"]').fill(v);
  }
  await fill("system", "测试系统");
  await fill("org", "研发/平台");
  await fill("owner", "测试负责人");
  await panel.locator('select[name="env"]').selectOption("生产");
  await panel.getByText("保存归属", { exact: true }).click();
  await expect(panel.getByText(/测试负责人/)).toBeVisible();
  await panel.getByText("编辑业务量").click();
  await fill("api", "100000");
  await fill("orders", "0");
  await fill("output", "400");
  await fill("source", "测试报表");
  await panel.getByText("保存业务量").click();
  await expect(panel.getByText("分母为零")).toBeVisible();
  await expect(panel.getByText("缺少业务量").first()).toBeVisible();
  await expect(panel.getByText("4 倍", { exact: true })).toBeVisible();
  await fill("budget", "80");
  await panel.getByText("保存预算").click();
  await expect(panel.getByText("125%")).toBeVisible();
  await expect(panel.getByText("成本增长偏快")).toBeVisible();
  locked = true;
  await refresh();
  await expect(panel.getByText("已结账", { exact: false })).toBeVisible();
  await expect(panel.getByRole("button", { name: /编辑|保存/ })).toHaveCount(0);
  expect(rev).toBe(3);
  await panel.screenshot({ path: "../../output/playwright/s9/business.png" });
}
