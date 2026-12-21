import {test,expect} from "@playwright/test"

test("成本归因、流水、付款计划和双预算预警",async({page})=>{
  const username=process.env.E2E_AUTH_USERNAME,password=process.env.E2E_AUTH_PASSWORD
  test.skip(!username||!password,"需要本地登录凭据")
  const login=await page.request.post((process.env.E2E_API_BASE||"http://localhost:8000")+"/api/auth/login",{data:{username,password}})
  expect(login.ok()).toBeTruthy()
  const account=process.env.E2E_AUTH_ACCOUNT||"cf"
  const entries=[{instance:"fixture",name:"测试实例",day:"2027-02-02",expires:"2027-02-02",planned:false,amount:333}]
  const month={days:18,cost:12000,discount:50,optimization:null,contract:{matched:0,orders:2,amount:null,lines:[]},
    cash:{expense:100,refund:10,net:90,deposit:50,through:"2026-12-18",matched:1,orders:1,matched_amount:100,rows:[
      {time:"2026-12-16T21:00:00",kind:"expense",channel:"AccountBalance",amount:100,matched:true}]},
    change:{base:10000,delta:2000,alert:true,details:[],drivers:[{product:"ecs",item:"SubscriptionOrder",delta:2000}]}}
  const data={today:"2026-12-19",forecast:18000,planned:0,resource:"projected",cash:"near",limits:{cash:110,resource:15000,threshold:80},
    calendar:{checked:"2026-12-19",entries,unknown:0},history:Array.from({length:6},(_,i)=>({...month,month:"2026-"+String(i+7).padStart(2,"0"),official:i<5}))}
  await page.route("**/cost/finance?*",route=>route.fulfill({json:{data}}))
  await page.route("**/cost/finance/limits?*",async route=>{
    expect(route.request().postDataJSON().cash).toBe("80")
    data.limits.cash=80
    data.cash="over"
    await route.fulfill({json:{success:true}})
  })
  await page.route("**/cost/finance/plan?*",async route=>{
    const payload=route.request().postDataJSON()
    expect(payload.instance).toBe("fixture")
    entries[0].planned=true
    entries[0].day=payload.day
    await route.fulfill({json:{success:true}})
  })
  await page.goto("/a/"+encodeURIComponent(account))
  const f=page.getByTestId("finance")
  await expect(f).toContainText("预计达限")
  await expect(f).toContainText("成本增长预警")
  await expect(f).toContainText("ecs · 订购摊销")
  await f.getByText("设置本月两类预算").click()
  await f.getByLabel("净扣款预算").fill("80")
  await f.getByRole("button",{name:"保存预算"}).click()
  await expect(f).toContainText("已达预算")
  await page.getByRole("button",{name:"账单与付款安排"}).click()
  await f.getByText(/账户现金流水 ·/).click()
  await expect(f.getByText(/续订已核对/)).toBeVisible()
  await expect(f.getByText(/到期参考/)).toHaveCount(0)
  await f.getByRole("button",{name:"60 天"}).click()
  await f.getByText(/到期参考/).click()
  await f.getByLabel("付款日").fill("2026-12-29")
  await f.getByRole("button",{name:"保存计划"}).click()
  await f.getByRole("button",{name:"30 天"}).click()
  await expect(f).toContainText("2026-12-29 · 计划付款")
})
