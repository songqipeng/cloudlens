import {test,expect} from "@playwright/test"

test("桌面端项目分摊与部门对账", async ({page})=>{
  test.setTimeout(90000)
  const account=process.env.E2E_AUTH_ACCOUNT || "cf"
  const api=(process.env.E2E_API_BASE || "http://localhost:8000")+"/api/"
  const login=await page.request.post(api+"auth/login",{
    data:{username:process.env.E2E_AUTH_USERNAME,password:process.env.E2E_AUTH_PASSWORD}
  })
  expect(login.ok()).toBeTruthy()
  const query="?account="+encodeURIComponent(account)
  const totals=await Promise.all(["product_name","project","department"].map(async dimension=>{
    const response=await page.request.get(api+"cost/explore"+query+"&dimension="+dimension)
    expect(response.ok()).toBeTruthy()
    return (await response.json()).data
  }))
  for(const r of totals.slice(1)){
    for(const key of ["charged","accrued","base","base_accrued"])expect(r[key]).toBeCloseTo(totals[0][key],6)
  }
  // Keep browser writes separate from the account's real rules.
  let rules:unknown[]=[]
  await page.route("**/cost-allocation/ownership**",async route=>{
    const req=route.request()
    expect(new URL(req.url()).searchParams.get("account")).toBe(account)
    if(req.method()==="POST"){
      const data=req.postDataJSON()
      expect(data.targets.map((t:{percent:number})=>t.percent)).toEqual([70,30])
      rules=[{...data,id:"demo"}]
    }
    if(req.method()==="DELETE")rules=[]
    await route.fulfill({json:{success:true,data:rules}})
  })
  await page.setViewportSize({width:1440,height:900})
  await page.goto("/a/"+encodeURIComponent(account)+"/cost-allocation")
  await page.locator("[name=source_value]").fill("i-demo")
  await page.getByPlaceholder(/比例 %|Share %/).fill("70")
  const save=page.getByRole("button",{name:/保存分摊|Save split/})
  await expect(save).toBeDisabled()
  await page.getByText(/添加对象|Add recipient/).click()
  for(const i of [0,1]){
    await page.getByPlaceholder(/^(项目|Project)$/).nth(i).fill("project"+i)
    await page.getByPlaceholder(/^(部门|Department)$/).nth(i).fill("dept")
  }
  await save.click()
  await expect(page.getByText("project1 / dept · 30%")).toBeVisible()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
  page.once("dialog",d=>d.accept())
  await page.getByText(/删除分摊|Delete split/).click()
  await expect(page.getByText("project1 / dept · 30%")).toHaveCount(0)
})
