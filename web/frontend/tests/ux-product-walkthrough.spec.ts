import { execFileSync } from "child_process"
import { test, expect } from "@playwright/test"

const USER = process.env.E2E_AUTH_USERNAME || "admin"
const PASS = process.env.E2E_AUTH_PASSWORD || "CloudLensAdmin2024!"
const ACCOUNT = process.env.E2E_AUTH_ACCOUNT || "cf"

test.use({
  launchOptions: {
    slowMo: 700,
    args: ["--window-position=40,40", "--window-size=1440,920"],
  },
  viewport: { width: 1440, height: 900 },
})

function focusChrome() {
  try {
    execFileSync("osascript", ["-e", 'tell application "Google Chrome" to activate'], {
      timeout: 3000,
    })
  } catch {
    // 没有辅助功能权限时，窗口仍会打开，只是不一定抢到最前
  }
}

test("可见走查：把本机 Chrome 拉到前台", async ({ page }) => {
  const watch = async (ms: number) => {
    focusChrome()
    await page.bringToFront()
    await page.waitForTimeout(Math.min(ms,2000))
  }
  const crashes: string[] = []
  page.on("pageerror", (error) => crashes.push(error.message))

  await page.goto(`/a/${ACCOUNT}`, { waitUntil: "domcontentloaded" })
  await expect.poll(() => page.url(), { timeout: 20000 }).toContain("/login")
  await expect(page.getByRole("button", { name: "登录" })).toBeVisible()
  await watch(5000)

  await page.getByPlaceholder("请输入用户名").fill(USER)
  await page.getByPlaceholder("••••••••••••").fill(PASS)
  await watch(2000)
  await page.getByRole("button", { name: "登录" }).click()

  await expect.poll(() => page.url(), { timeout: 30000 }).toContain(`/a/${ACCOUNT}`)
  await expect(page.getByText("安全问题").first()).toBeVisible({ timeout: 60000 })
  await expect(page.getByText("年化估算，类型间可能重叠").first()).toBeVisible()
  const response=await page.request.get((process.env.E2E_API_BASE||"http://localhost:8000")+"/api/cost/overview?account="+encodeURIComponent(ACCOUNT))
  expect(response.ok()).toBeTruthy()
  const {management}= (await response.json()).data
  expect(management.through).toMatch(/^20\d\d-\d\d-\d\d$/)
  const card=page.getByTestId("management-cost")
  const money=(n:number)=>n.toLocaleString("zh-CN",{style:"currency",currency:"CNY"})
  await expect(card).toContainText(management.through)
  await expect(card.getByRole("link",{name:/本月资源成本/})).toContainText(money(management.accrued))
  await expect(card.getByRole("link",{name:/较上月同期/})).toContainText(money(management.accrued-management.previous))
  await page.getByRole("button",{name:"账单与付款安排"}).click()
  await expect(card.getByRole("link",{name:/本月账单净额/})).toContainText(money(management.booked))
  await expect(page.getByText(/配置地域/).first()).toBeVisible()
  await watch(2000)

  await page.locator("aside").getByRole("link", { name: "告警", exact: true }).click()
  await expect.poll(() => page.url(), { timeout: 20000 }).toContain("/alerts")
  await expect(page.getByText("This page could not be found")).toHaveCount(0)
  await watch(6000)

  await page.locator("aside").getByRole("link", { name: "成本分配", exact: true }).click()
  await expect.poll(() => page.url(), { timeout: 20000 }).toContain("/cost-allocation")
  await expect(page.getByText("This page could not be found")).toHaveCount(0)
  await watch(6000)

  await page.locator("aside").getByRole("link", { name: "AI 优化", exact: true }).click()
  await expect.poll(() => page.url(), { timeout: 20000 }).toContain("/ai-optimizer")
  await expect(page.getByText(/省钱机会/).first()).toBeVisible()
  await watch(6000)

  await page.locator("aside").getByRole("link", { name: "预算管理", exact: true }).click()
  await expect.poll(() => page.url(), { timeout: 20000 }).toMatch(/\/budgets$/)
  await expect(page.getByText(/新建预算|预算/).first()).toBeVisible()
  await watch(5000)

  await page.goto(`/a/${ACCOUNT}/cost/attribution`, { waitUntil: "domcontentloaded" })
  await expect(page.getByText(/成本归因/).last()).toBeVisible({ timeout: 30000 })
  await watch(7000)

  await page.goto(`/a/${ACCOUNT}`, { waitUntil: "domcontentloaded" })
  await expect(page.getByText("安全问题").first()).toBeVisible({ timeout: 60000 })
  await watch(12000)

  expect(crashes, crashes.join("\n")).toEqual([])
})
