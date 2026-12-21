import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";

const account = process.env.E2E_AUTH_ACCOUNT || "cf";
const api = process.env.E2E_API_BASE || "http://localhost:8000";
test.beforeEach(async ({ page }) => {
  const username = process.env.E2E_AUTH_USERNAME,
    password = process.env.E2E_AUTH_PASSWORD;
  test.skip(!username || !password, "需要本机账单账号");
  const login = await page.request.post(api + "/api/auth/login", {
    data: { username, password },
  });
  expect(login.ok()).toBeTruthy();
});
test("经营分析 · 真实账单、预算、合同、资金、月结下载及问答", async ({
  page,
}) => {
  const writes: string[] = [],
    errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/api/operations**", async (route) => {
    const request = route.request(),
      url = new URL(request.url());
    expect(url.searchParams.get("account")).toBe(account);
    if (request.method() === "GET") return route.continue();
    const key = url.pathname.split("/").pop()!;
    if (key === "annual")
      expect(request.postDataJSON().weights).toHaveLength(12);
    writes.push(key);
    return route.fulfill({ json: { success: true } });
  });
  await page.goto("/a/" + encodeURIComponent(account));
  await page
    .getByRole("link", { name: /经营分析与月结/ })
    .first()
    .click();
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  await expect(page.getByText("最近六个月降本")).toBeVisible();
  await page.locator('input[name="label"]').fill("订单");
  await page.locator('input[name="volume"]').fill("500");
  await click("保存业务量");
  await expect.poll(() => writes.length).toBe(1);
  await click("预算与预测");
  await expect(page.getByText("一季度", { exact: true })).toBeVisible();
  await expect(page.getByText("成本执行率", { exact: true })).toBeVisible();
  await page.locator('input[name="resource"]').fill("100000");
  await page.locator('input[name="cash"]').fill("80000");
  await page.getByLabel("付款权重").fill("1,1,1,1,1,1,1,1,1,1,1,4");
  await click("保存年度预算");
  await expect.poll(() => writes.length).toBe(2);
  await click("资金与到期");
  await expect(page.getByText(/统一付款与到期日历/)).toBeVisible();
  await page.getByPlaceholder("产品", { exact: true }).fill("test");
  await page.getByPlaceholder("实例 ID", { exact: true }).fill("fixture");
  const day = page.locator('input[name="day"]');
  await day.fill((await day.getAttribute("min"))!);
  await page.getByPlaceholder("确认付款金额").fill("100");
  await click("登记计划");
  await expect.poll(() => writes.length).toBe(3);
  await click("合同核查");
  await expect(page.getByText(/账单试算续签 PDF/)).toBeVisible();
  await page.getByRole("button", { name: /条件待核实/ }).click();
  await page
    .getByPlaceholder("搜索产品、实例或计费项")
    .fill("fixture-not-on-bill");
  await expect(page.getByText("暂无符合条件的记录")).toBeVisible();
  await click("部门月结");
  await expect(page.getByText(/自动对账 · 截至/)).toBeVisible();
  await expect(page.getByText(/本期分摊规则/)).toBeVisible();
  await expect(page.getByText(/资源成本分摊 ·/)).toBeVisible();
  await page.getByPlaceholder("发票号码").fill("sample");
  await page.getByPlaceholder(/税前金额/).fill("100");
  await click("登记发票");
  await expect
    .poll(() => writes)
    .toEqual(["units", "annual", "payment", "invoice"]);
  await expect(page.getByPlaceholder("发票号码")).toHaveValue("");
  for (const [span, fmt] of [
    ["month", "XLSX"],
    ["month", "PDF"],
    ["quarter", "XLSX"],
    ["year", "PDF"],
  ]) {
    await page.getByLabel("报表周期").selectOption(span);
    const pending = page.waitForEvent("download");
    await click("下载 " + fmt);
    const file = await pending;
    const body = await readFile(await file.path());
    expect(body.subarray(0, 2).toString()).toBe(fmt === "PDF" ? "%P" : "PK");
  }
  await click("决策分析");
  await page.getByPlaceholder(/问本月扣款/).fill("本月扣款多少");
  await expect(page.getByText(/账户净扣款（元）/)).toBeVisible();
  await page.getByPlaceholder(/问本月扣款/).fill("合同折扣");
  await expect(page.getByText(/疑似多计/)).toBeVisible();
  const latest = (
    await page.locator("header").filter({ hasText: "账单核对至" }).innerText()
  ).match(/账单核对至\s*(\d{4}-\d{2}-\d{2})/);
  expect(latest).toBeTruthy();
  await page.getByPlaceholder(/问本月扣款/).fill(latest![1]);
  await expect(page.getByText(/人民币账单较前日变化/)).toBeVisible();
  await click("续订试算");
  await page.getByLabel("月付报价（元）").fill("1000");
  await page.getByLabel("预付应付比例（%）").fill("80");
  await page.getByLabel("服务期（月）").fill("2");
  await page.getByLabel("服务开始日").fill("2027-01-31");
  await page.getByLabel("预付款日").fill("2026-12-19");
  await expect(page.getByText("¥400.00", { exact: true })).toBeVisible();
  await expect(page.getByText(/服务至 2027-03-30/)).toBeVisible();
  expect(errors).toEqual([]);
});

test("隔离组织 · 云同步、分派、审批、执行、回滚及通知", async ({ page }) => {
  const org = {
    id: "demo",
    name: "验收组织",
    role: "owner",
    account: "sample",
    permissions: [
      "read",
      "manage",
      "import",
      "submit",
      "execute",
      "approve",
      "audit",
      "events",
    ],
  };
  const workflow = {
    id: "one",
    title: "异常阈值",
    author: "applicant",
    state: "pending",
    owner: "",
    due: "",
    reviewer: "",
    proposed: 200,
    prior: 100,
    applied: 0,
    reverted: 0,
  };
  const writes: string[] = [];
  let actor = "owner";
  await page.route("**/api/**", async (route) => {
    const req = route.request(),
      path = new URL(req.url()).pathname;
    if (path === "/api/auth/me")
      return route.fulfill({ json: { username: actor, role: "user" } });
    if (path === "/api/enterprise")
      return route.fulfill({
        json: {
          orgs: [
            actor === "operator"
              ? { ...org, role: "operator", permissions: ["read", "execute"] }
              : org,
          ],
          accounts: [],
          admin: false,
          roles: [],
          templates: { aws: ["id"], azure: ["id"] },
        },
      });
    if (path === "/api/enterprise/demo")
      return route.fulfill({
        json: {
          start: "2026-11-18",
          end: "2026-12-17",
          threshold: 100,
          notifications: [{ id: 5, action: "case.overdue", detail: "请跟进" }],
          audit: [],
          members: [
            { username: "operator", role: "operator", department: "研发" },
          ],
          matches: [],
          charges: [],
          cases: [workflow],
          targets: ["cn-hangzhou/i-abcdef"],
          exports: ["aws", "azure"],
          delivery: [{ channel: "webhook", enabled: false, pending: 0 }],
        },
      });
    if (path.endsWith("/charges/preview"))
      return route.fulfill({
        json: {
          created: 1,
          changed: 2,
          unchanged: 0,
          start: "2026-11-01",
          end: "2026-11-30",
          delta: { USD: "12.45" },
        },
      });
    if (path.endsWith("/integrations/check"))
      return route.fulfill({
        json: {
          checks: [{ name: "aws", status: "已配置" }],
          examples: { wecom: "示例工单", email: "邮件预览内容" },
        },
      });
    if (req.method() !== "POST" || !path.startsWith("/api/enterprise/demo/"))
      return route.abort();
    const data = req.postDataJSON();
    writes.push(path.slice("/api/enterprise/demo/".length));
    if (path.endsWith("/marker"))
      expect(data).toEqual({
        target: "cn-hangzhou/i-abcdef",
        action: "remove",
      });
    if (path.endsWith("/assign/one")) Object.assign(workflow, data);
    if (path.endsWith("/cases/one")) {
      if (data.state === "approved") workflow.reviewer = actor;
      if (data.state === "done") workflow.applied = 1;
      workflow.state = data.state;
    }
    if (path.endsWith("/rollback/one")) workflow.reverted = 1;
    return route.fulfill({ json: { success: true } });
  });
  const click = (name: string) =>
    page.getByRole("button", { name, exact: true }).click();
  await page.goto("/enterprise");
  await page.getByText("导入多云账单").click();
  const upload = () =>
    page.locator("input[type=file]").setInputFiles({
      name: "demo.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("id\n1"),
    });
  await upload();
  await expect(page.getByText("净变化 USD 12.45")).toBeVisible();
  await click("取消导入");
  expect(writes).toEqual([]);
  await upload();
  await click("确认导入");
  await expect(page.getByText("确认导入")).toHaveCount(0);
  await click("立即同步 AWS");
  await click("立即同步 AZURE");
  await click("治理与审批");
  await page.getByLabel("标签操作").selectOption("remove");
  await click("申请标签变更");
  await expect.poll(() => writes.includes("marker")).toBeTruthy();
  await page.getByLabel("工单负责人").selectOption("operator");
  await page.getByLabel("截止日期").fill("2028-01-01");
  await click("分派");
  await expect(page.getByText(/负责人 operator/)).toBeVisible();
  await page.getByPlaceholder("审批意见").fill("复核通过");
  await click("确认提交");
  await expect(page.getByText(/待执行 · 异常阈值/)).toBeVisible();
  actor = "operator";
  await page.reload();
  await click("治理与审批");
  await page.getByPlaceholder(/填写执行说明/).fill("应用规则");
  await click("确认提交");
  await expect(page.getByText(/已登记 · 异常阈值/)).toBeVisible();
  await expect(page.getByRole("button", { name: "回滚规则" })).toHaveCount(0);
  actor = "owner";
  await page.reload();
  await click("治理与审批");
  page.once("dialog", (dialog) => dialog.accept());
  await click("回滚规则");
  await expect(page.getByText("规则已回滚")).toBeVisible();
  await click("通知中心");
  await click("本页标为已读");
  await click("审计与集成");
  await expect(page.getByText(/webhook · 已停用/)).toBeVisible();
  await click("检查集成配置");
  await expect(page.getByText("AWS · 已配置")).toBeVisible();
  await page.getByLabel("通知预览").selectOption("email");
  await expect(page.getByText(/邮件预览内容/)).toBeVisible();
  expect(writes).toEqual([
    "charges",
    "sync/aws",
    "sync/azure",
    "marker",
    "assign/one",
    "cases/one",
    "cases/one",
    "rollback/one",
    "read/5",
  ]);
});

test("隔离复核 · 排除差异保留原始账单", async ({ page }) => {
  let decision: unknown = null;
  await page.route("**/api/operations/audit**", async (route) => {
    const req = route.request();
    if (req.method() === "POST") {
      const data = req.postDataJSON();
      expect(data).toEqual({
        subject: "fixture",
        rev: 0,
        state: "excluded",
        note: "ticket-6",
      });
      decision = { actor: "tester", rev: 1, payload: data };
      return route.fulfill({ json: { success: true } });
    }
    return route.fulfill({
      json: {
        days: 1,
        details: 1,
        rows: [
          {
            subject: "fixture",
            product: "ecs",
            code: "vm",
            part: "实例",
            instance: "i-example",
            status: "review",
            first: "2026-12-01",
            last: "2026-12-01",
            count: 1,
            gross: 100,
            amount: 70,
            rate: 0.5,
            difference: 20,
            decision,
          },
        ],
      },
    });
  });
  await page.goto("/a/" + encodeURIComponent(account) + "/operations");
  await page.getByRole("button", { name: "合同核查" }).click();
  await page.getByText("待复核 · 复核").click();
  await page.getByLabel("复核结论").selectOption("excluded");
  await page.getByPlaceholder("依据或工单号").fill("ticket-6");
  await page.getByRole("button", { name: "保存复核" }).click();
  await expect(page.getByText("已排除 · 复核")).toBeVisible();
  await expect(
    page.getByText(/疑似多计 20.00 元 · 其中待复核 0.00/),
  ).toBeVisible();
});

test("批量发票 · 真实预览与隔离提交", async ({ page }) => {
  let posted = 0;
  await page.route("**/api/operations/invoices/import**", async (route) => {
    const url = new URL(route.request().url());
    if (!url.searchParams.has("confirm")) return route.continue();
    expect(url.searchParams.get("confirm")).toMatch(/^[a-f0-9]{64}$/);
    posted++;
    return route.fulfill({ json: { added: 2, skipped: 0 } });
  });
  await page.goto("/a/" + encodeURIComponent(account) + "/operations");
  await page.getByRole("button", { name: "部门月结" }).click();
  await page.getByText("批量导入发票 · CSV").click();
  const period = await page.getByLabel("分析月份").inputValue();
  const load = (number: string) =>
    page.getByLabel("选择发票 CSV").setInputFiles({
      name: "invoices.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(
        "账号,账期,发票号码,税前金额\n" +
          account +
          "," +
          period +
          ",QA-0001,102.30\n" +
          account +
          "," +
          period +
          "," +
          number +
          ",-2.30",
      ),
    });
  async function downloadExcel(name: string) {
    const pending = page.waitForEvent("download");
    await page.getByRole("button", { name }).click();
    const dl = await pending;
    expect(dl.suggestedFilename()).toMatch(/\.xlsx$/);
    expect((await readFile(await dl.path())).subarray(0, 2).toString()).toBe(
      "PK",
    );
  }
  await downloadExcel("下载 Excel 模板");
  await load("QA-0001");
  const confirm = page.getByRole("button", { name: "确认导入发票" });
  await expect(page.getByText("文件内票号重复")).toHaveCount(2);
  await expect(confirm).toBeDisabled();
  await page.getByLabel("只看错误行").check();
  await downloadExcel("导出核对清单");
  await load("QA-0002");
  await expect(page.getByText(/新增税前净额 100.00 元/)).toBeVisible();
  await expect(page.getByText("新增红票")).toBeVisible();
  expect(posted).toBe(0);
  await confirm.click();
  await expect(page.getByText(/已导入 2 张发票/)).toBeVisible();
  expect(posted).toBe(1);
});
