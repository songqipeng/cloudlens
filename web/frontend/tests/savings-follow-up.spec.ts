import { test, expect } from "@playwright/test"

test("成本异常入口与治理清单", async ({page}) => {
  test.setTimeout(90000)
  const account = process.env.E2E_AUTH_ACCOUNT || "cf"
  const root = "/a/" + encodeURIComponent(account)
  const login = await page.request.post((process.env.E2E_API_BASE || "http://localhost:8000")+"/api/auth/login", {
    data: {username:process.env.E2E_AUTH_USERNAME, password:process.env.E2E_AUTH_PASSWORD}
  })
  expect(login.ok()).toBeTruthy()
  const realList = await page.request.get((process.env.E2E_API_BASE || "http://localhost:8000")+"/api/optimization/tasks?account="+encodeURIComponent(account))
  expect(realList.ok()).toBeTruthy()
  expect(Array.isArray((await realList.json()).data)).toBeTruthy()
  const item = {id:"demo", type:"framework_wrong_purchase", title:"E2E sample", priority:"high", annual_savings:120, evidence:{instance_id:"demo"}}
  await page.route("**/optimization/savings-opportunities?*", route=>route.fulfill({json:{success:true,data:{opportunities:[item],summary:{annual_savings_total:120}}}}))
  // Isolate writes from the user's persistent follow-up list.
  let tasks: Record<string,unknown>[] = []
  await page.route("**/optimization/tasks**", async route=>{
    const req=route.request()
    expect(new URL(req.url()).searchParams.get("account")).toBe(account)
    if(req.method()==="POST"){
      const body=req.postDataJSON()
      if(req.url().includes("/execute")){
        expect(body.executed).toBe("2026-09-10")
        tasks=[{...tasks[0],...body,status:"missing"}]
      } else {
        expect(body.instance).toBe("demo")
        tasks=[{...body,id:"demo",status:"planned"}]
      }
    }
    await route.fulfill({json:{success:true,data:tasks,today:"2026-12-17"}})
  })
  const anomalies = page.waitForResponse(r=>r.url().includes("/v1/anomaly/list?") && r.request().method()==="GET")
  await page.goto(root+"/cost",{waitUntil:"domcontentloaded"})
  await expect(page.getByText(/近 30 天成本异常|Recent cost anomalies/)).toBeVisible({timeout:30000})
  expect((await anomalies).ok()).toBeTruthy()
  await page.locator('nav a[href="'+root+'/optimization"]').last().click()
  await page.getByText(item.title).first().click()
  await page.getByRole("button",{name:/加入治理清单|Track opportunity/}).click()
  await page.locator('input[name="executed"]').fill("2026-09-10")
  await page.locator('input[name="note"]').fill("E2E action")
  await page.getByRole("button",{name:/登记已执行|Record execution/}).click()
  await expect(page.getByText(/日账单不全|Incomplete daily bills/)).toBeVisible()
  await page.reload({waitUntil:"domcontentloaded"})
  await expect(page).toHaveURL(/#tasks$/)
  await expect(page.getByText(/E2E action/)).toBeVisible()
})
