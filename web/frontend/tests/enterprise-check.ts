import { expect, type Page } from "@playwright/test";

export async function verifyEnterprise(page: Page) {
  const writes: string[] = [];
  await page.route("**/api/enterprise/**", async (route) => {
    const req = route.request();
    if (req.method() === "GET" || req.method() === "OPTIONS")
      return route.continue();
    const part = new URL(req.url()).pathname.split("/").pop()!;
    const payload = req.postDataJSON();
    if (part === "subscriptions") {
      expect(payload.topics).toContain("weekly");
    } else if (part === "cases") {
      expect(payload.risk).toBe("high");
    } else if (part === "reconcile") {
      expect(payload.rows).toEqual([{ key: "demo", amount: "25" }]);
    } else return route.abort();
    writes.push(part);
    return route.fulfill({
      json:
        part === "reconcile"
          ? {
              local: 1,
              external: 1,
              differences: [
                { key: "demo", state: "金额不同", local: "20", external: "25" },
              ],
            }
          : { success: true },
    });
  });
  await page.goto("/enterprise", { waitUntil: "domcontentloaded" });
  const tab = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  await tab("通知中心");
  await page.getByLabel("周降本").check();
  await page.getByLabel("合同到期").check();
  await tab("保存订阅");
  await expect(page.getByText("订阅已保存")).toBeVisible();
  await tab("治理与审批");
  await page.locator('input[name="text"]').first().fill("测试申请");
  await page.getByPlaceholder("影响金额（元）").fill("20000");
  await page.locator('select[name="risk"]').selectOption("high");
  await tab("提交审批");
  await expect(page.getByText("已保存", { exact: true })).toBeVisible();
  await tab("审计与集成");
  await page.getByLabel("核对月份").fill("2026-11");
  await page.getByLabel("外部清单").fill("demo\t25");
  await tab("核对并留档");
  await expect(page.getByText(/demo · 金额不同/)).toBeVisible();
  await tab("检查集成配置");
  await expect(page.getByLabel("通知预览")).toBeVisible();
  await page.getByLabel("通知预览").selectOption("feishu");
  await expect(page.locator("pre").first()).toContainText("msg_type");
  expect(writes).toEqual(["subscriptions", "cases", "reconcile"]);
}
