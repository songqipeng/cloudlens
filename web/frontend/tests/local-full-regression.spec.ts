import { test, expect, Page } from "@playwright/test"
import { mkdirSync } from "fs"
import { join } from "path"

const AUTH_USERNAME = process.env.E2E_AUTH_USERNAME || "admin"
const AUTH_PASSWORD = process.env.E2E_AUTH_PASSWORD || "CloudLensAdmin2024!"
const ACCOUNT = process.env.E2E_AUTH_ACCOUNT || "cf"
const API_BASE = process.env.E2E_API_BASE || "http://localhost:8000"
const SCREENSHOT_DIR = join(process.cwd(), "test-recordings", "local-regression")

mkdirSync(SCREENSHOT_DIR, { recursive: true })

const PAGES: Array<{ name: string; path: string; expectText: RegExp; settleMs: number }> = [
  { name: "仪表盘", path: "", expectText: /仪表盘|总预估成本|立即扫描/, settleMs: 2500 },
  { name: "资源", path: "/resources", expectText: /资源管理|资源列表|ECS/, settleMs: 2000 },
  { name: "成本分析", path: "/cost", expectText: /成本分析|本月成本|成本构成/, settleMs: 2500 },
  { name: "成本透视", path: "/cost/explorer", expectText: /成本透视|Cost explorer/, settleMs: 1500 },
  { name: "成本归因", path: "/cost/attribution", expectText: /成本归因|账单数据不足|环比/, settleMs: 2000 },
  { name: "成本趋势", path: "/cost-trend", expectText: /成本趋势|暂无|选择/, settleMs: 1500 },
  { name: "预算管理", path: "/budgets", expectText: /预算管理|新建预算/, settleMs: 1500 },
  { name: "折扣分析", path: "/discounts", expectText: /折扣分析|暂无折扣数据|高级折扣/, settleMs: 4000 },
  { name: "虚拟标签", path: "/virtual-tags", expectText: /虚拟标签|新建标签|匹配规则/, settleMs: 1500 },
  { name: "告警", path: "/alerts", expectText: /告警管理|告警规则|暂无/, settleMs: 1500 },
  { name: "成本分配", path: "/cost-allocation", expectText: /成本分配|分配规则|暂无/, settleMs: 1500 },
  { name: "AI优化", path: "/ai-optimizer", expectText: /优化建议|省钱机会|暂无预测/, settleMs: 1500 },
  { name: "安全", path: "/security", expectText: /安全合规|安全评分/, settleMs: 2500 },
  { name: "省钱机会", path: "/optimization", expectText: /省钱机会|年化可省|框架合同/, settleMs: 3000 },
  { name: "报告", path: "/reports", expectText: /报告生成|选择报告类型/, settleMs: 1500 },
  { name: "设置", path: "/settings", expectText: /设置|闲置检测|通知配置/, settleMs: 1500 },
]

function accountPath(suffix: string): string {
  return `/a/${encodeURIComponent(ACCOUNT)}${suffix}`
}

async function assertNoCrash(page: Page, name: string) {
  const body = (await page.locator("body").innerText()) || ""
  expect(body, `${name} 出现 [object Object]`).not.toContain("[object Object]")
  expect(body, `${name} 出现 Application error`).not.toContain("Application error")
  expect(body, `${name} 出现 client-side exception`).not.toContain("client-side exception")
  expect(body, `${name} 出现 Internal Server Error`).not.toMatch(/Internal Server Error/i)
}

test.describe.configure({ mode: "serial" })

test.describe("本地 Chrome 全量回归", () => {
  test.use({ viewport: { width: 1600, height: 1000 } })
  // headed 模式 + 折扣页多次请求较慢，给足 10 分钟
  test.setTimeout(600000)

  test("登录后遍历全部业务页，页面可打开且无客户端崩溃", async ({ page }) => {
    const failures = new Set<string>()
    page.on("pageerror", error => failures.add(error.message))
    page.on("response", response => {
      const path = new URL(response.url()).pathname
      if (path.startsWith("/api/") && response.status() >= 500) failures.add(path + " " + response.status())
    })
    await openDashboard(page)
    for (const item of PAGES) {
      const url = accountPath(item.path)
      await test.step(item.name, async () => {
        await page.goto(url, { waitUntil: "domcontentloaded", timeout: 45000 })
        await expect(page.locator("body"), `${item.name} 未渲染预期内容`).toContainText(item.expectText, {
          timeout: 45000,
        })
        await page.waitForTimeout(item.settleMs)
        await expect(page.getByText(/^正在加载.*|^加载中[.…]*$/).first()).toBeHidden({ timeout: 90000 })
        if (item.path === "/cost-allocation") {
          await expect(page.getByRole("heading", { name: /成本分配/ }).first()).toBeVisible()
        }
        await assertNoCrash(page, item.name)
        await page.screenshot({
          path: join(SCREENSHOT_DIR, `${item.name}.png`),
          fullPage: true,
        })
      })
    }

    await page.goto(accountPath("/discounts"), { waitUntil: "domcontentloaded", timeout: 45000 })
    await expect(page.locator("body")).toContainText(/折扣分析|暂无折扣数据|高级折扣/, { timeout: 45000 })
    await page.waitForTimeout(2000)
    const tabNames = ["总览", "时间分析", "产品分析", "区域分析", "计费分析", "高级分析"]
    for (const tab of tabNames) {
      await test.step(`折扣分析-${tab}`, async () => {
        const tabBtn = page.getByRole("tab", { name: tab }).or(page.getByRole("button", { name: tab }))
        await expect(tabBtn.first()).toBeVisible({ timeout: 90000 })
        await tabBtn.first().click()
        await expect(tabBtn.first()).toHaveAttribute("aria-pressed", "true")
        await page.waitForTimeout(1200)
        await assertNoCrash(page, `折扣分析-${tab}`)
        await page.screenshot({
          path: join(SCREENSHOT_DIR, `折扣分析-${tab}.png`),
          fullPage: true,
        })
      })
    }
    expect([...failures]).toEqual([])
  })
})

import {verifyS8} from "./s8-check"
async function openDashboard(page:Page){
    // API 登录注入 cookie，避免 UI 输入框偶发未写入用户名
    const loginRes = await page.request.post(`${API_BASE}/api/auth/login`, {
      data: { username: AUTH_USERNAME, password: AUTH_PASSWORD },
    })
    expect(loginRes.ok(), `登录失败 HTTP ${loginRes.status()}`).toBeTruthy()
    const setCookie = loginRes.headersArray().filter((h) => h.name.toLowerCase() === "set-cookie")
    const tokenMatch = setCookie.map((h) => h.value).join("\n").match(/cloudlens_auth_token=([^;]+)/)
    expect(tokenMatch, "登录响应未返回 cloudlens_auth_token").toBeTruthy()
    await page.context().addCookies([
      {
        name: "cloudlens_auth_token",
        value: tokenMatch![1],
        domain: "localhost",
        path: "/",
        httpOnly: true,
        sameSite: "Lax",
      },
    ])
    await page.goto(accountPath(""), { waitUntil: "domcontentloaded", timeout: 45000 })
    await expect.poll(async () => page.url(), { timeout: 30000 }).not.toContain("/login")

}
test("S08 续订、快照、资源包与审批",async({page})=>{
  await openDashboard(page)
  await verifyS8(page,accountPath(""))
})

import {verifyBusiness} from "./business-check"
test("S09 业务归属、公共成本、单位成本与经营分析",async({page})=>{
  await openDashboard(page)
  await verifyBusiness(page,accountPath("/operations"))
})

import {verifyEnterprise} from "./enterprise-check"
test("S11 订阅、治理申请、差异与通知预览",async({page})=>{
  await openDashboard(page)
  await verifyEnterprise(page)
})

test("S10 本地决策与原始证据",async({page})=>{
  await openDashboard(page)
  await page.goto("/enterprise",{waitUntil:"domcontentloaded"})
  await page.getByRole("button",{name:"AI 决策中心",exact:true}).click()
  async function ask(question:string,expected:string){
    await page.getByLabel("决策问题").fill(question)
    await page.getByRole("button",{name:"提问",exact:true}).click()
    await expect(page.getByRole("heading",{name:question,exact:true})).toBeVisible({timeout:30000})
    await expect(page.getByText(expected).first()).toBeVisible()
  }
  await ask("2026年12月 ECS 费用","已核对账单原始行")
  await ask("这些实例的合同折扣","合同核对")
  await expect(page.getByText(/· ecs ·/)).toBeVisible()
  await page.getByRole("button",{name:"新对话"}).click()
  await ask("2026年12月16日为什么上涨","批量续订")
  await expect(page.getByText(/已付款续订子订单 · 17 条/)).toBeVisible()
  await ask("目标降本15% 月增长2% 资源调整-500","目标降本方案")
  await expect(page.getByText(/按时间顺序回测 · 6 条/)).toBeVisible()
  await ask("2026年12月经营报告","经营管理月报")
  await expect(page.getByText(/适用及冲突条款 ·/)).toBeVisible()
  await page.getByLabel(/筛选合同核对/).fill("ecs")
  await expect(page.getByText(/匹配 [0-9]+ 条/)).toBeVisible()
  await page.getByRole("button",{name:/1. 2026年12月16日/}).click()
  await expect(page.getByText(/已付款续订子订单 · 17 条/)).toBeVisible()
  await ask("最近半年费用为什么上涨","产品入账变化")
})
