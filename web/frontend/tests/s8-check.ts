import {expect,type Page} from "@playwright/test"

export async function verifyS8(page:Page,root:string){
 await page.getByRole("button",{name:"技术管理",exact:true}).click()
 const lab=page.getByTestId("savings-lab")
 await expect(lab).toBeVisible({timeout:45000})
 await lab.getByText("续订方案与付款计划").click()
 async function fill(values:Record<string,string>){
   for(const [k,v] of Object.entries(values))await lab.locator('input:visible[name="'+k+'"]').fill(v)
 }
 await fill({instance:"demo",months:"12",hours:"100",rate:"2",prepaid:"1200",commit:"130",covered:"80",preDate:"2026-12-21",payDate:"2027-01-31",planDate:"2027-01-20"})
 await expect(lab.locator("tbody tr")).toHaveCount(3)
 await lab.locator("td summary").nth(1).click()
 await expect(lab.getByText("2027-02-28")).toBeVisible()
 await lab.locator("td summary").nth(1).click()
 await lab.getByText("资源包到期与续购").click()
 await lab.getByText("读取资源包").click()
 await expect(lab.getByText(/接口未返回资源包|载入试算/).first()).toBeVisible({timeout:30000})
 await fill({total:"100",left:"40",days:"5",daily:"3",term:"30",lot:"20"})
 await expect(lab.getByText(/使用率 60%.*浪费 25.*续购量 80/)).toBeVisible()
 await lab.screenshot({path:"../../output/playwright/s8/lab.png"})
 await lab.getByText("快照保留与孤立检查").click()
 await fill({region:"cn-hongkong"})
 await lab.getByText("只读核对").click()
 await expect(lab.getByText(/份快照/)).toBeVisible({timeout:45000})
 const task={id:"a".repeat(32),title:"S8 demo",annual:10,instance:"demo",status:"planned",flow:[] as object[]}
 // Isolate changes to the test browser. Backend persistence is covered by test_s8_governance.
 await page.route("**/optimization/tasks**",async route=>{
  const req=route.request()
  if(req.method()==="POST"){
    const v=req.postDataJSON()
    expect(v.step).toBe("assign")
    task.flow.push({...v,actor:"demo",recorded:"2026-12-20"})
  }
  await route.fulfill({json:{data:[task],today:"2026-12-21"}})
 })
 await page.goto(root+"/optimization#tasks",{waitUntil:"domcontentloaded"})
 await page.getByText(/审批与收益入账/).first().click()
 await page.getByPlaceholder("负责人登录名").fill("demo-owner")
 await page.getByPlaceholder("处理依据").fill("demo note")
 await page.getByRole("button",{name:"分派并提交审批"}).click()
 await expect(page.getByRole("button",{name:"批准",exact:true})).toBeVisible()
}
