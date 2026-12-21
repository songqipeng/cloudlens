"use client"

import {DecisionChart} from "./decision-chart"
import {useEffect,useState} from "react"
import {apiGet,apiPost} from "@/lib/api"

type Amount=number|null
type Tx={time:string;channel:string;kind:string;amount:number;matched:boolean}
type Cash={through:string;expense:number;refund:number;net:Amount;deposit:number;other:number;matched:number;orders:number;matched_amount:number;rows:Tx[]}
type Driver={components?:{item:string;delta:number}[];product:string;item:string;instance:string;delta:number;reason:string;base:number;amount:number}
type Month={month:string;days:number;cost:Amount;discount:Amount;official:boolean;optimization:Amount;cash:Cash|null
  change:{base:number;delta:number;alert:boolean;details:Driver[];drivers:Driver[]}|null
  contract:{matched:number;orders:number;amount:Amount;lines:{day:string;instance:string;item:string;rate:number;amount:number}[]}}
type Plan={instance:string;name:string;day:string;expires:string;amount:Amount;planned:boolean}
type Report={today:string;history:Month[];limits:{inherited?:boolean;threshold:number;resource:Amount;cash:Amount};resource:string;cash:string
  calendar:{checked:string;unknown:number;partial:boolean;entries:Plan[]}|null;planned:Amount;forecast:Amount}
const money=(n:Amount|undefined)=>n==null?"—":Number(n).toLocaleString("zh-CN",{style:"currency",currency:"CNY"})
const field="bg-background border rounded px-2 py-1 w-32"
const button="rounded-md border px-3 py-1 hover:border-primary aria-pressed:bg-primary aria-pressed:text-primary-foreground disabled:opacity-50"
const panel="rounded-xl border p-4 bg-card space-y-3 text-sm tabular-nums"
const line="flex flex-wrap gap-3 items-center"
const scroll="max-h-64 overflow-auto divide-y"
const row="flex gap-4 items-center py-2"
type Lang=(zh:string,en:string)=>string

export function Finance({account,finance,zh,actions}:{actions?:React.ReactNode;account:string;finance:boolean;zh:boolean}){
  const t:Lang=(a,b)=>zh?a:b
  const [data,set]=useState<Report>()
  const [err,error]=useState(false)
  const [busy,pending]=useState(false)
  const [rev,reload]=useState(0)
  const [index,select]=useState(5)
  useEffect(()=>{select(5)},[finance])
  const [days,windowDays]=useState(30)
  useEffect(()=>{
    let active=true
    error(false)
    apiGet("/cost/finance",{account},{skipDedupe:true}).then(r=>{if(active)set(r.data)}).catch(()=>{if(active)error(true)})
    return ()=>{active=false}
  },[account,rev])
  async function save(path:string,values:unknown){
    pending(true)
    try{
      await apiPost("/cost/finance/"+path,values,{account})
      reload(n=>n+1)
    }catch{error(true)}finally{pending(false)}
  }
  if(err)return <div role="alert" className={panel}>{t("读取或保存失败，请核对后刷新","Read or save failed. Please refresh.")} <button className={button} onClick={()=>reload(n=>n+1)}>{t("刷新","Retry")}</button></div>
  if(!data)return <p>{t("正在核对成本与流水…","Checking costs and ledger…")}</p>
  const {history,limits,calendar,today}=data
  const latest=history[5],m=history[index],c=m.cash
  const labels:Record<string,string>={expense:t("消费扣款","Consumption"),refund:t("退款","Refund"),deposit:t("充值","Deposit"),other:t("其他","Other"),
    net:t("净变化","Net change"),SubscriptionOrder:t("订购摊销","Subscription"),PayAsYouGoBill:t("按量","Metered"),Refund:t("退款","Refund"),
    new:t("本期新增费用","New charge"),gone:t("本期未发生","Absent"),changed:t("金额变化","Changed"),
    over:t("已达预算","Limit reached"),near:t("接近预算","Near limit"),projected:t("预计达限","Projected over"),ok:t("限额内","Within limit"),unset:t("未设置","Unset"),unknown:t("数据待核对","Pending")}


  const entries=calendar?.entries.filter(e=>Date.parse(e.day)<=Date.parse(today)+days*86400000)??[]
  const total=entries.reduce((a,b)=>a+Number(b.amount??0),0)
  return <div className="space-y-3" data-testid="finance">
    <div className="cl-feature"><DecisionChart history={history} finance={finance} index={index} select={select} zh={zh} root={"/a/"+encodeURIComponent(account)}/>{actions}</div>
    <section className={panel}>
      <div className={line}><strong>{today.slice(0,7)} · {t("预算预警","Budget warnings")}</strong>
        {(["resource","cash"] as const).map(k=><span key={k} className={["over","near","projected"].includes(data[k])?"font-semibold text-amber-600":""}>
          {k==="resource"?t("资源成本","Cost"):t("净扣款","Cash")} {money(k==="resource"?latest.cost:latest.cash?.net)} / {money(limits[k])} · {labels[data[k]]}</span>)}
      </div>
      <div className="text-muted-foreground">{t("月末成本预测（已购服务期 + 按量趋势）","Projected cost (paid terms + metered trend)")} {money(data.forecast)} · {t("本月剩余付款计划","Remaining planned payments")} {money(data.planned)} · {t("现金预警计入已登记计划，不含未确认续费","Cash warnings include dated plans only")}</div>
      {limits.inherited&&<p>{t("预警沿用年度预算拆分。保存本月设置后，仅覆盖本月预警。","Warnings use the annual allocation until overridden for this month.")}</p>}
      <details><summary className="cursor-pointer text-primary">{t("设置本月两类预算","Set monthly budgets")}</summary>
        <form key={rev} className={line+" mt-2"} onSubmit={e=>{
          e.preventDefault()
          const v=new FormData(e.currentTarget)
          save("limits",{month:latest.month,resource:v.get("resource")||null,cash:v.get("cash")||null,threshold:Number(v.get("threshold"))})
        }}>
          {(["resource","cash","threshold"] as const).map((k,i)=><label key={k}>{[t("成本预算","Cost"),t("净扣款预算","Cash"),t("预警比例 %","Warning %")][i]} <input className={field} type="number" name={k} required={i===2} min={i===2?1:0.01} max={i===2?100:99999999999999} step={i===2?1:0.01} defaultValue={i!==2&&limits[k]===0?"":limits[k]??""}/></label>)}
          <button disabled={busy} className={button}>{t("保存预算","Save budgets")}</button>{t("金额留空关闭该项","Blank disables that limit")}
        </form>
      </details>
    </section>
    <section className={panel}>
      <strong>{finance?t("半年账户净扣款","Six months of net debits"):t("半年资源成本与降本","Six months of resource costs and savings")}</strong>
      <select aria-label={t("查看月份","View month")} className="ml-4 p-1 bg-muted rounded" value={index} onChange={e=>select(Number(e.target.value))}>{history.map((x,i)=><option value={i} key={x.month}>{x.month}</option>)}</select>
      {finance?(c?<CashDetail c={c} t={t} labels={labels}/>:t("流水未同步","Ledger unavailable")):<>
        <div className={line}><strong>{m.month} · {m.days} {t("天","days")}</strong>
          <span>{t("摊销折扣","Allocated discount")} {money(m.discount)}</span>
          <span>{t("ECS 合同优惠估算（订单日）","ECS contract estimate (order date)")} {money(m.contract.amount)}</span>
          <span>{t("优化确认净节省","Verified optimization savings")} {money(m.optimization)}</span>
        </div>
        <details><summary className="cursor-pointer text-primary">{t("合同分项依据 · 覆盖订单","Contract evidence · orders covered")} {m.contract.matched}/{m.contract.orders}</summary>
          <p>{t("仅统计可对账且符合候选条款的 ECS 分项，按合同优惠上限估算。与摊销折扣和任务节省不可相加。","Reconciled eligible ECS items capped at contract savings. Do not add to discounts or task savings.")}</p>
          <div className={scroll}>{m.contract.lines.map((x,i)=><div key={i} className={row}>{x.day} <code>{x.instance}</code>{x.item} · {Math.round(x.rate*100)}% {t("应付","payable")}<b className="ml-auto">{money(x.amount)}</b></div>)}</div>
        </details>
        {m.change?<div>
          <div className={line}><strong className={m.change.alert?"text-amber-600":""}>{m.change.alert?t("成本增长预警","Cost increase"):t("成本变化","Cost change")} {money(m.change.delta)}</strong>
            <span>{m.official?t("按上月日均折算基准","Prior daily rate normalized"):t("上月同期估算","Prior MTD estimate")} {money(m.change.base)}</span></div>
          <div className={line+" my-2"}>{m.change.drivers.slice(0,4).map((d,i)=><span key={i} className="rounded bg-muted px-2 py-1">{d.product} · {labels[d.item]??d.item} {d.delta>0?"+":""}{money(d.delta)}</span>)}</div>
          <details><summary className="cursor-pointer text-primary">{t("产品净变化 · 展开核对订购、按量与退款","Product changes by charge type")}</summary>
            <div className={scroll}>{m.change.drivers.map(d=><div key={d.product} className={row}>
              <b>{d.product} {money(d.delta)}</b>{d.components?.map(v=><span key={v.item}>{labels[v.item]??v.item} {money(v.delta)}</span>)}
            </div>)}</div>
          </details>
          <details><summary className="cursor-pointer text-primary">{t("实例增减明细 · 最多 15 项","Largest instance changes · up to 15")}</summary>
            <div className={scroll}>{m.change.details.map((d,i)=><div className={row} key={i}><span>{d.product} · {labels[d.item]??d.item}</span><code className="break-all">{d.instance||"—"}</code>
              <span>{labels[d.reason]}</span><span className="ml-auto whitespace-nowrap">{money(d.base)} → {money(d.amount)} · {money(d.delta)}</span></div>)}</div>
          </details>
        </div>:t("同期数据不足，暂停比较","Insufficient comparison data")}
        <p className="text-xs text-muted-foreground">{t("完整月采用云厂商月摊销，本月按已核对天数估算。较基准增加至少 10% 且达到 1,000 元时预警。点击月份查看归因，缺失显示 —。","Closed months use provider accruals. MTD is estimated. Alert at +10% and ¥1,000. Select a month for drivers. — means unavailable.")}</p>
      </>}
    </section>
    {finance&&<section className={panel}>
      <div className={line}><strong>{t("ECS 付款日历","ECS payment calendar")}</strong>{[30,60,90].map(n=><button key={n} className={button} aria-pressed={days===n} onClick={()=>windowDays(n)}>{n} {t("天","days")}</button>)}</div>
      {calendar?<>
        <p>{t("扫描","Scanned")} {calendar.checked} · {entries.length} {t("台 · 已知金额","instances · priced")} {money(total)} · {entries.filter(x=>x.amount==null).length} {t("台待报价","unpriced")} · {calendar.unknown} {t("台到期日未知","unknown expiry")} {calendar.partial&&t(" · 扫描不完整"," · partial scan")}</p>
        <p className="text-xs text-muted-foreground">{t("未登记时按到期日及同规格单月价格参考。登记仅用于预算，不会扣款。到期日变化后旧计划自动排除。","Defaults to expiry and matching one-month price. Plans never trigger payments. Changed expiries exclude old plans.")}</p>
        <div className={scroll}>{entries.map(x=><details key={x.instance+x.expires+rev} className="py-2">
          <summary className="cursor-pointer">{x.day} · {x.day<today?t("已过计划日，请核实","Overdue"):x.planned?t("计划付款","Planned"):t("到期参考","Expiry estimate")} · {x.name} <code>{x.instance}</code> · {money(x.amount)}</summary>
          <form className={line+" mt-2"} onSubmit={e=>{
            e.preventDefault()
            const v=new FormData(e.currentTarget)
            save("plan",{instance:x.instance,expires:x.expires,day:v.get("day"),amount:v.get("amount")})
          }}>
            <span>{t("到期","Expires")} {x.expires}</span>
            <label>{t("付款日","Payment date")} <input className={field+" w-40"} name="day" type="date" required min={today} max={x.expires} defaultValue={x.day}/></label>
            <label>{t("计划金额","Planned amount")} <input className={field} name="amount" type="number" min=".01" step=".01" required defaultValue={x.amount??""}/></label>
            <button className={button} disabled={busy}>{t("保存计划","Save plan")}</button>
            {x.planned&&<button type="button" className={button} disabled={busy} onClick={()=>save("plan",{instance:x.instance,expires:x.expires,day:x.day,amount:null})}>{t("取消计划","Cancel plan")}</button>}
          </form>
        </details>)}</div>
      </>:t("请刷新 ECS 扫描后查看日历","Refresh the ECS scan to view the calendar")}
    </section>}
  </div>
}

function CashDetail({c,t,labels}:{c:Cash;t:Lang;labels:Record<string,string>}){
  return <>
    <div className={line}><strong>{t("截至","Through")} {c.through}</strong>{t("扣款","Debits")} {money(c.expense)} · {t("退款","Refunds")} {money(c.refund)} · {t("净扣款","Net")} {money(c.net)} · {t("充值（单列）","Deposits (separate)")} {money(c.deposit)}</div>
    <p>{t("按主订单号与金额匹配续费","Renewals matched by order ID and amount")} {c.matched}/{c.orders} · {money(c.matched_amount)} {c.other>0&&t("存在未分类流水，净额暂停汇总","Unclassified flows; net withheld")}</p>
    <details><summary className="cursor-pointer text-primary">{t("账户现金流水 · 按云端记账时间","Cash ledger · provider timestamps")} ({c.rows.length})</summary>
      <div className={scroll}>{c.rows.map((r,i)=><div className={row} key={i}>{r.time.replace("T"," ")} <span>{labels[r.kind]}</span>{r.channel} {r.matched&&t("续订已核对","Renewal matched")}<b className="ml-auto">{money(r.amount)}</b></div>)}</div>
    </details>
    <p className="text-xs text-muted-foreground">{t("账户净扣款为消费扣款减退款，可能结算往期账单。充值单列，不重复计入消费。","Net debits equal consumption less refunds and may settle earlier bills. Deposits are separate.")}</p>
  </>
}
