import {test, expect} from "@playwright/test"

test.beforeEach(async ({page})=>{
  const username=process.env.E2E_AUTH_USERNAME
  const password=process.env.E2E_AUTH_PASSWORD
  test.skip(!username||!password,"需要本地登录凭据")
  const login=await page.request.post((process.env.E2E_API_BASE||"http://localhost:8000")+"/api/auth/login",{data:{username,password}})
  expect(login.ok()).toBeTruthy()
  await page.setViewportSize({width:1280,height:768})
})

test("桌面侧栏切换语言、账号弹层与当前页面",async({page})=>{
  const root="/a/"+encodeURIComponent(process.env.E2E_AUTH_ACCOUNT||"cf")
  await page.goto(root+"/cost/explorer")
  const sidebar=page.locator("aside").filter({has:page.getByRole("navigation",{name:/主导航|Main navigation/})})
  await expect(sidebar.locator('[aria-current="page"]')).toHaveText("成本透视")
  await expect(sidebar.locator('button[aria-haspopup="menu"]')).toHaveCount(1)
  await sidebar.locator('[aria-haspopup="menu"]').click()
  await expect(sidebar.getByPlaceholder(/搜索账号/)).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(sidebar.getByPlaceholder(/搜索账号/)).toHaveCount(0)
  await sidebar.getByRole("button",{name:"EN",exact:true}).click()
  await expect(page.locator("html")).toHaveAttribute("lang","en")
  await sidebar.getByRole("link",{name:"Cost drivers"}).click()
  await expect(page).toHaveURL(root+"/cost/attribution")
  await expect(sidebar.locator('[aria-current="page"]')).toHaveText("Cost drivers")
  await page.setViewportSize({width:1024,height:720})
  await expect(sidebar).toBeInViewport()
  await expect(sidebar.getByRole("button",{name:/Sign Out/})).toBeInViewport()
})

const permissions:Record<string,string[]>={
  viewer:[],analyst:["import","submit"],approver:["approve","audit"],
  operator:["execute"],auditor:["audit","events"],owner:["import","submit","approve","execute","audit","events","manage"]
}
for(const [role,grants] of Object.entries(permissions)){
  test("组织成员权限与桌面布局 · "+role,async({page})=>{
    const can=(p:string)=>grants.includes(p)
    const org={id:"demo",name:"验收组织",account:"sample",role,permissions:["read",...grants]}
    const overview={start:"2026-11-18",end:"2026-12-17",notifications:[],audit:[],members:[],matches:[],
      charges:[{product:"compute".repeat(14),provider:"aliyun",amount:123456.78,currency:"CNY"}],
      cases:["pending","approved","pending","approved","approved","approved"].map((state,i)=>({
        owner:i===1||i===3?"tester":i===5?"someone-else":undefined,
        id:String(i),state,title:"case-"+i,author:i===2?"tester":"author",reviewer:i===3?"tester":"reviewer",reason:""
      }))}
    // Intercept the entire API for the simulated member, including any unexpected writes.
    const calls:string[]=[]
    await page.route("**/api/**",async route=>{
      const path=new URL(route.request().url()).pathname
      calls.push(route.request().method()+" "+path)
      if(route.request().method()!=="GET")return route.abort()
      if(path==="/api/auth/me")return route.fulfill({json:{username:"tester",role:"user"}})
      if(path==="/api/enterprise")return route.fulfill({json:{orgs:[org],accounts:[],admin:false,templates:{aws:["id"]},roles:Object.keys(permissions)}})
      if(can("events")&&path==="/api/enterprise/demo/reconcile")return route.fulfill({json:[]})
      if(path==="/api/enterprise/demo")return route.fulfill({json:overview})
      return route.fulfill({status:403,json:{detail:"denied"}})
    })
    await page.goto("/a/sample/cost")
    await expect(page).toHaveURL(/\/enterprise$/)
    await expect(page.getByText("费用构成")).toBeVisible()
    await expect(page.getByText("导入多云账单")).toHaveCount(Number(can("import")))
    await expect(page.getByText("新建组织")).toHaveCount(0)
    await expect(page.getByText("组织成员",{exact:true})).toHaveCount(Number(can("manage")))
    await expect(page.getByText("审计与集成")).toHaveCount(Number(can("audit")))
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
    await page.getByText("治理与审批").click()
    await expect(page.getByText("提交审批")).toHaveCount(Number(can("submit")))
    await expect(page.getByPlaceholder("审批意见")).toHaveCount(Number(can("approve")))
    await expect(page.getByPlaceholder("登记实际执行结果")).toHaveCount(Number(can("execute")))
    for(const id of [2,3,4,5])await expect(page.locator("article").filter({hasText:"case-"+id}).locator("form")).toHaveCount(0)
    if(can("audit")){
      await page.getByText("审计与集成").click()
      await expect(page.getByText("下载明细")).toHaveCount(Number(can("events")))
    }
    const history="GET /api/enterprise/demo/reconcile"
    if(can("events")){
      await expect(page.getByLabel("核对历史")).toBeVisible()
      await expect.poll(()=>calls.includes(history)).toBe(true)
    }
    expect(calls.filter(c=>!(can("events")&&c===history)&&!/^GET \/api\/(auth\/me|enterprise(\/demo)?)$/.test(c))).toEqual([])
  })
}

test("资源页筛选与表格在桌面窗口下可用",async({page})=>{
  const root="/a/"+encodeURIComponent(process.env.E2E_AUTH_ACCOUNT||"cf")
  await page.goto(root+"/resources")
  await page.getByRole("button",{name:"筛选",exact:true}).click()
  await expect(page.getByText("全部状态",{exact:true})).toHaveCount(1)
  await expect(page.getByRole("button",{name:"ACK",exact:true})).toBeInViewport()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
})

test("云盘和归因可跟进，未确认收益不计入年省",async({page})=>{
  const root="/a/"+encodeURIComponent(process.env.E2E_AUTH_ACCOUNT||"cf")
  const tasks:Record<string,unknown>[]=[]
  await page.route("**/optimization/tasks**",async route=>{
    if(route.request().method()==="POST"){
      tasks.push({...route.request().postDataJSON(),status:"planned",id:String(tasks.length)})
    }
    await route.fulfill({json:{success:true,data:tasks,today:"2026-12-18"}})
  })
  await page.route("**/optimization/unattached-disks?*",r=>r.fulfill({json:{success:true,data:{
    checked:1,failed:["unreachable"],regions:["demo","unreachable"],missing:[],start:"2026-12-01",
    end:"2026-12-17",as_of:"2026-12-18T10:00:00+08:00",
    items:[{id:"d-demo",size:100,region:"demo",category:"cloud",days:10,yesterday:1,amount:10}]
  }}}))
  await page.route("**/anomaly/drivers?*",r=>r.fulfill({json:{success:true,data:{
    day:"2026-12-16",coverage:{n:8,latest:"2026-12-17",window_days:8},
    components:[{subscription_type:"Subscription",amount:500,baseline:0},{subscription_type:"PayAsYouGo",amount:45,baseline:50}],
    drivers:[{instance_id:"i-demo",product_name:"ECS",region:"demo",amount:500,baseline:0,delta:500,charges:1,prior_days:0,subscription_type:"Subscription"}]
  }}}))
  await page.goto(root+"/optimization#disks")
  await expect(page.getByText(/结果不完整/)).toBeVisible()
  await page.getByText("加入治理清单",{exact:true}).first().click()
  await expect(page.getByText(/核查未挂载云盘/)).toBeVisible()
  await page.goto(root+"/cost/attribution?day=2026-12-16")
  await expect(page.getByText(/545.00/).first()).toBeVisible()
  await page.getByText("加入治理清单",{exact:true}).first().click()
  await page.getByText(/已加入 · 查看清单/).click()
  await expect(page.getByText(/2026-12-16 核查费用上涨/)).toBeVisible()
  expect(tasks.map(t=>[t.instance,t.annual])).toEqual([["d-demo",0],["i-demo",0]])
})

test("驾驶舱区分零负载、监控缺口和短时高峰",async({page})=>{
  const metrics={max_net_in_pct:5,max_net_out_pct:7,max_read_pct:2,max_write_pct:3,avg_cpu:0,max_cpu:1,avg_memory:10,max_memory:20,avg_network_bps:0,cpu_samples:168,memory_samples:168}
  const row={name:"sample",status:"Running",spec:"ecs.test",region:"cn-test",level:"low_utilization",idle:true,high_peak:false,metrics}
  await page.route("**/dashboard/idle?*",route=>route.fulfill({json:{success:true,data:[],fleet:{
    checked:new Date().toISOString(),days:7,failed_regions:["cn-failed"],skipped:1,
    orders:{"i-peak":{day:"2026-12-16",amount:950.18}},
    estimates:{"i-zero":{annual_savings:600,evidence:{verified_30d:120,target_30d:70}}},
    items:[{...row,instance_id:"i-zero",sizing:{reason:"candidate",target:"ecs.test.large",projected_cpu:2,projected_memory:40}},{...row,instance_id:"i-gap",metrics:{...metrics,avg_memory:null,max_memory:null,memory_samples:0}},
      {...row,instance_id:"i-peak",high_peak:true,metrics:{...metrics,max_cpu:2,max_write_pct:92}}]
  }}}))
  await page.goto("/a/"+encodeURIComponent(process.env.E2E_AUTH_ACCOUNT||"cf"))
  await page.getByRole("button",{name:"运维巡检",exact:true}).click()
  const panel=page.getByRole("region",{name:"ECS 利用率"})
  await expect(panel.getByRole("alert")).toContainText("cn-failed")
  await expect(panel.getByRole("cell",{name:/^0% \/ 1% /})).toHaveCount(2)
  await expect(panel.getByText(/候选规格 ecs.test.large/)).toBeVisible()
  await expect(panel.getByText("(¥120 − ¥70) × 12")).toBeVisible()
  await expect(panel.getByText(/订购税前 ¥950.18/)).toBeVisible()
  await panel.getByRole("button",{name:/监控缺口/}).click()
  await expect(panel.locator("tbody tr")).toHaveCount(1)
  await expect(panel.getByText("i-gap")).toBeVisible()
  await panel.getByRole("button",{name:/峰值/}).click()
  await expect(panel.getByText("i-peak")).toBeVisible()
  await expect(panel.getByText("读 / 写 IOPS 2% / 92%")).toBeVisible()
  await panel.getByRole("searchbox").fill("i-zero")
  await expect(panel.getByText("暂无匹配实例")).toBeVisible()
})

test("续费窗口、分项复核和只读合同预览",async({page})=>{
  const row={instance_id:"i-near",name:"sample",region:"cn-test",spec:"ecs.g7.large",days:21,expires:"2027-01-08T00:00:00+08:00",
    day:"2026-12-16",period:"38",unit:"天",amount:950.18,reference:750.14,refund:-60,check:"no_terms"}
  const renewals=[row,{...row,instance_id:"i-far",days:65,expires:"2027-02-21T00:00:00+08:00"}]
  const checked=new Date().toISOString()
  await page.route("**/dashboard/idle?*",route=>route.fulfill({json:{success:true,data:[],fleet:{
    checked,days:7,failed_regions:[],skipped:0,items:[],renewals
  }}}))
  await page.route("**/contracts/parse-pdf*",route=>{
    const body=route.request().postDataBuffer()?.toString()
    expect(body).toMatch(/name="preview"\s+true/)
    expect(body).toMatch(/name="renewals"\s+true/)
    return route.fulfill({json:{success:true,data:{checked,rows:renewals.map((r,i)=>({...r,check:i?"mixed":"review",candidate_rate:0.5}))}}})
  })
  await page.goto("/a/"+encodeURIComponent(process.env.E2E_AUTH_ACCOUNT||"cf"))
  await page.getByRole("button",{name:"运维巡检",exact:true}).click()
  const panel=page.getByRole("region",{name:"ECS 续费核对"})
  await panel.getByRole("button",{name:/30 天/}).click()
  await expect(panel.locator("tbody tr")).toHaveCount(1)
  await expect(panel.getByText(/同日退款 ¥60/)).toBeVisible()
  await expect(panel.locator("tbody").getByText("¥750.14")).toBeVisible()
  await expect(panel.getByRole("button",{name:/90 天/})).toContainText("¥1500.28")
  await page.route("**/contracts/billing/renewal-parts*",route=>route.fulfill({json:{success:true,data:{
    checked,rows:renewals.map(r=>({...r,check:"partial",parts:[{item:"实例",amount:950.18,gross:1900.36,check:"no_terms"}]}))
  }}}))
  await panel.getByText("读取云端分项").click()
  await panel.locator("summary").click()
  await expect(panel.getByText(/实例 · ¥1900.36 → ¥950.18/)).toBeVisible()
  await panel.locator('input[type=file]').setInputFiles({name:"test.pdf",mimeType:"application/pdf",buffer:Buffer.from("fixture")})
  await expect(panel.getByText(/高于候选折扣/)).toBeVisible()
  await panel.getByRole("button",{name:/30 天/}).click()
  await panel.getByRole("button",{name:/分项折扣待复核/}).click()
  await expect(panel.locator("tbody tr")).toHaveCount(1)
  await panel.getByText("返回生效合同").click()
  await expect(panel.getByText("已对账，部分条款待确认")).toHaveCount(2)
})

test("巡检提醒跳转到对应续费实例并清除冲突筛选",async({page})=>{
  const checked=new Date().toISOString()
  const renewals=["i-near","i-far"].map((id,i)=>({instance_id:id,name:id,days:i?50:2,check:"within"}))
  await page.route("**/dashboard/idle?*",route=>route.fulfill({json:{success:true,data:[],
    watch:{checked,state:"complete",matched:2,total:2,gaps:1,alerts:[{kind:"week",instance:"i-near",items:[]}]},
    fleet:{checked,days:7,failed_regions:[],skipped:0,items:[],renewals}
  }}))
  await page.goto("/a/"+encodeURIComponent(process.env.E2E_AUTH_ACCOUNT||"cf"))
  await page.getByRole("button",{name:"运维巡检",exact:true}).click()
  const panel=page.getByRole("region",{name:"ECS 续费核对"})
  const watch=panel.getByRole("region",{name:"每日续费巡检"})
  await expect(watch.getByText("7 天内到期")).toBeVisible()
  await panel.getByRole("searchbox").fill("i-far")
  await panel.getByRole("button",{name:/分项折扣待复核/}).click()
  await watch.getByRole("button",{name:"查看实例"}).click()
  await expect(panel.getByRole("searchbox")).toHaveValue("i-near")
  await expect(panel.locator("tbody tr")).toHaveCount(1)
  await expect(panel.locator("tbody")).toContainText("i-near")
})

test("巡检历史只对选中的提醒追加处理记录",async({page})=>{
  const checked=new Date().toISOString()
  const alerts=[{instance:"i-watch",kind:"review",items:["实例"]}]
  const events:Record<string,unknown>[]=[{id:12,actor:"scheduler",kind:"run",recorded:checked,payload:{
    checked,basis:{version:"active"},total:1,matched:1,gaps:0,alerts
  }}]
  await page.route("**/dashboard/idle?*",route=>route.fulfill({json:{success:true,data:[],fleet:{
    checked,days:7,items:[],failed_regions:[],skipped:0,renewals:[{instance_id:"i-watch",days:52,check:"review"}]
  }}}))
  await page.route("**/contracts/watch/history?*",route=>route.fulfill({json:{success:true,data:{
    selected:"active",versions:[],events
  }}}))
  await page.route("**/contracts/watch/notes?*",route=>{
    const body=route.request().postDataJSON()
    expect(body).toEqual({run:12,instance:"i-watch",kind:"review",state:"resolved",note:"已核对分项金额"})
    events.unshift({id:13,actor:"tester",kind:"note",recorded:checked,payload:body})
    return route.fulfill({json:{success:true}})
  })
  await page.goto("/a/"+encodeURIComponent(process.env.E2E_AUTH_ACCOUNT||"cf"))
  await page.getByRole("button",{name:"运维巡检",exact:true}).click()
  const panel=page.getByRole("region",{name:"ECS 续费核对"})
  await panel.getByText("版本与巡检历史").click()
  await panel.getByText(/查看提醒 · 1/).click()
  await panel.getByText("记录处理").click()
  await expect(panel.getByText("保存记录")).toBeDisabled()
  await panel.getByRole("combobox",{name:"处理状态"}).selectOption("resolved")
  await panel.getByPlaceholder("填写处理说明").fill("已核对分项金额")
  await panel.getByText("保存记录").click()
  await expect(panel.getByText(/已处理 · 已核对分项金额/)).toBeVisible()
  await expect(panel.getByText(/#12 · 巡检/)).toBeVisible()
})

for (const [route, heading] of [["custom-dashboards", "自定义仪表盘"], ["discounts-advanced", "高级折扣分析"], ["settings/accounts", "账号管理"], ["security/cis", "CIS合规检查"]]) {
  test("独立页面走查 · " + heading, async ({ page }) => {
    const errors: string[] = []
    page.on("pageerror", error => errors.push(error.message))
    page.on("response", response => {
      const path = new URL(response.url()).pathname
      if (path.startsWith("/api/") && response.status() >= 500) errors.push(path)
    })
    await page.goto("/a/" + encodeURIComponent(process.env.E2E_AUTH_ACCOUNT || "cf") + "/" + route)
    await expect(page.getByRole("heading", { name: heading, exact: true }).first()).toBeVisible()
    await expect(page.getByText(/^正在加载.*|^加载中[.…]*$/).first()).toBeHidden()
    expect(errors).toEqual([])
  })
}

test("旧预算地址保留账号并跳转", async ({page}) => {
  const root="/a/"+encodeURIComponent(process.env.E2E_AUTH_ACCOUNT||"cf")
  await page.goto(root+"/cost/budget")
  await expect(page).toHaveURL(root+"/budgets")
  await expect(page.getByText("预算管理").last()).toBeVisible()
})

test("自定义仪表盘详情 · 隔离数据", async ({page}) => {
  const account=process.env.E2E_AUTH_ACCOUNT||"cf"
  await page.route("**/api/dashboards/walkthrough**", async route=>{
    expect(route.request().method()).toBe("GET")
    expect(new URL(route.request().url()).searchParams.get("account")).toBe(account)
    await route.fulfill({json:{success:true,data:{id:"walkthrough",name:"核算组看板",widgets:[]}}})
  })
  await page.goto("/a/"+encodeURIComponent(account)+"/custom-dashboards/walkthrough")
  await expect(page.getByRole("heading",{name:"核算组看板"})).toBeVisible()
})

test("ECS 列表进入资源详情", async ({page}) => {
  const account=process.env.E2E_AUTH_ACCOUNT||"cf"
  await page.goto("/a/"+encodeURIComponent(account)+"/resources")
  await page.getByRole("button",{name:"ECS",exact:true}).click()
  const response=page.waitForResponse(r=>/^\/api\/resources\/[^/]+$/.test(new URL(r.url()).pathname)&&r.request().method()==="GET")
  await page.locator("tbody tr.cursor-pointer").first().click()
  const detail=await response
  const url=new URL(detail.url())
  expect(url.searchParams.get("account")).toBe(account)
  expect(url.searchParams.get("type")).toBe("ecs")
  expect(detail.ok()).toBeTruthy()
  const item=(await detail.json()).data
  await expect(page.getByRole("heading",{name:item.name||item.id,exact:true})).toBeVisible()
})
