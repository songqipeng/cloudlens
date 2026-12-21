import { test, expect } from "@playwright/test"

test("成本页从 A 切到 B 再返回，账号、链接和金额保持一致", async ({ page }) => {
  const user = process.env.E2E_AUTH_USERNAME
  const password = process.env.E2E_AUTH_PASSWORD
  test.skip(!user || !password, "需要本地登录凭据")
  const accounts = ["sample-a", "sample-ab"]
  await page.route("**/api/**", async route => {
    const url = new URL(route.request().url())
    if (url.pathname.includes("/auth/")) return route.continue()
    const account = url.searchParams.get("account")
    const amount = account === accounts[0] ? 12345 : account === accounts[1] ? 67890 : 0
    const data = url.pathname.endsWith("/accounts")
      ? accounts.map(name => ({ name, region: "local" }))
      : { current_month: amount, last_month: 50, categories: [], total: amount }
    await route.fulfill({ json: { success: true, data } })
  })
  await page.goto("/a/sample-a/cost")
  await page.getByPlaceholder(/请输入用户名|Enter username/).fill(user!)
  await page.getByPlaceholder("••••••••••••").fill(password!)
  await page.getByRole("button", { name: /登录|Sign in/ }).click()
  for (const [step, index] of [0, 1, 0].entries()) {
    const account = accounts[index]
    await expect(page).toHaveURL(new RegExp("/a/" + account + "/cost$"))
    await expect(page.getByText(index ? "¥67,890.00" : "¥12,345.00", { exact: true }).first()).toBeVisible()
    await expect(page.getByText(index ? "¥12,345.00" : "¥67,890.00", { exact: true })).toHaveCount(0)
    await expect(page.getByRole("link", { name: "仪表盘" }).first()).toHaveAttribute("href", "/a/" + account)
    await expect.poll(() => page.evaluate(() => localStorage.getItem("currentAccount"))).toBe(account)
    if (step === 2) break
    await page.locator('button[aria-haspopup="menu"]:visible').first().click()
    await page.getByText(accounts[1 - index], { exact: true }).last().click()
  }
})
