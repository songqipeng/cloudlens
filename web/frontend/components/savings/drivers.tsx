"use client"

import {useEffect, useState} from "react"
import {Track} from "./track"
import {apiGet, apiPost} from "@/lib/api"
import {useAccount} from "@/contexts/account-context"
import {useLocale} from "@/contexts/locale-context"

type Kind = "order"|"usage"|"refund"|"adjustment"
type Driver = {
  kind?:Kind; product_code?:string; cause?:string; terms?:string[]; meter?:string; unit?:string
  volume_delta?:number; rate_delta?:number; prior_qty?:number; qty?:number; prior_rate?:number; rate?:number
  product_name:string; region:string; instance_id:string; subscription_type:string
  prior_days:number; amount:number; delta:number; baseline:number; charges:number
}
type Renewal = {label:string;summary:string;orders:number;count:number;bill_count:number;batch:boolean;amount:number;
  lines:{instance:string;product:string;paid:string;start?:string;end?:string;amount:string}[]}
type Report = {
  renewal?:Renewal|null
  causes?:{kind:Kind;amount:number;baseline:number;delta:number;charges:number}[]
  changes?:Driver[]
  day:string; coverage:{latest:string; n:number; window_days:number}
  components?:{subscription_type:string;amount:number;baseline:number}[]
  schedule?:{enabled:boolean;last_success:string;last_error:string}; drivers:Driver[]
}
const yuan=(n:number)=> Number(n).toLocaleString("zh-CN",{style:"currency",currency:"CNY"})

export function Drivers() {
  const {currentAccount:account}=useAccount()
  const zh=useLocale().locale==="zh"
  const [day,select]=useState<string>()
  useEffect(()=>select(new URLSearchParams(window.location.search).get("day")||""),[])
  const [report,set]=useState<Report|null>()

  useEffect(()=>{
    if(!account||day===undefined)return
    let active=true
    set(undefined)
    apiGet("/v1/anomaly/drivers",{account,day:day||undefined}).then(r=>{if(active)set(r.data)}).catch(()=>{if(active)set(null)})
    return ()=>{active=false}
  },[account,day])
  return <section aria-label={zh?"费用变化归因":"Cost changes"} className="mx-6 mt-4 border rounded-xl p-4 text-sm space-y-3">
    <div className="flex flex-wrap items-center gap-3">
      <h3 className="font-semibold">{zh?"费用变化归因":"Cost changes"}</h3>
      <input className="bg-background rounded border px-2 py-1" type="date" aria-label={zh?"归因日期":"Analysis date"} value={day||report?.day||""} onChange={e=>{
        const next=e.target.value
        select(next)
        const url=new URL(window.location.href)
        if(next)url.searchParams.set("day",next)
        else url.searchParams.delete("day")
        window.history.replaceState(window.history.state,"",url)
      }}/>
      <span className="text-muted-foreground">{zh?"对比前 7 天日均税前费用，按变化金额排序":"Compared with the previous 7-day pretax average"}</span>
    </div>
    {report===undefined&&<p role="status">{zh?"正在核对账单…":"Checking bills…"}</p>}
    {report===null && <p role="alert">{zh?"无法读取，请选择已经结束的账单日":"Unavailable. Choose a closed day."}</p>}
    {report && <>
      <p className="text-muted-foreground">{zh?"已核对账单日":"Verified days"} {report.coverage.n} · {zh?"最近账单":"Latest"} {report.coverage.latest||"—"} ·
        {report.schedule?.enabled ? (zh?" 每日 08:00 后自动同步":" Daily after 08:00 CST") : (zh?" 未启用自动同步":" Sync disabled")}
        {report.schedule?.last_error && <span className="text-amber-600">{zh?" · 同步不完整，等待重试":" · Retry pending"}</span>}
      </p>
      {report.components?.length && Number(report.coverage.window_days)===8 ? <ChangeSummary rows={report.components} zh={zh}/> : null}
      {Number(report.coverage.window_days)!==8 ? <p>{zh?"对比期账单尚未核对完整":"Incomplete comparison window"}</p> :
      <Evidence key={report.day} report={report} account={account||""} zh={zh}/>}
    </>}
  </section>
}

export type Anomaly = {root_cause?:string;id:string;date:string;deviation_pct:number;current_cost:number;baseline_cost:number;review?:{note:string;state:"open"|"confirmed"|"resolved"}}

export function AlertRow({a,account,refresh}:{a:Anomaly;account:string;refresh:()=>void}){
  const zh=useLocale().locale==="zh"
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState(false)
  const state=a.review?.state || "open"
  const labels=zh?{open:"待确认",confirmed:"处理中",resolved:"已解决"}:{open:"Open",confirmed:"In progress",resolved:"Resolved"}
  const renewal=a.root_cause?.match(/^(批量续订|多笔续订|续订)：/)
  return <details className="border-t mt-2 py-2">
    <summary className="cursor-pointer">{a.date} · {zh?"基线":"Baseline"} {yuan(a.baseline_cost)} → {yuan(a.current_cost)} ({Number(a.deviation_pct).toFixed(1)}%) · <strong>{labels[state]}</strong>
      {renewal&&<span className="ml-2 rounded bg-primary/10 text-primary px-2 py-1">{zh?renewal[1]:renewal[1]==="批量续订"?"Batch renewal":"Renewal"}</span>}
    </summary>
    {a.root_cause&&a.root_cause!=="近七日均值对比"&&<p className="mt-2">{a.root_cause}</p>}
    <a className="inline-block my-2 text-primary underline" href={`/a/${encodeURIComponent(account)}/cost/attribution?day=${a.date}`}>{zh?"查看当天上涨明细":"Inspect increase"}</a>
    {a.review && <p className="break-words mb-2">{a.review.note}</p>}
    <form className="flex flex-wrap gap-2" onSubmit={async e=>{
      e.preventDefault()
      const body=Object.fromEntries(new FormData(e.currentTarget))
      setBusy(true)
      try{await apiPost("/v1/anomaly/review/"+a.date,body,{account});refresh()}
      catch{setError(true)}finally{setBusy(false)}
    }}>
      <select className="border rounded p-2 bg-background" name="state" defaultValue={state==="open"?"confirmed":state==="confirmed"?"resolved":"open"}>
        {Object.entries(labels).map(([k,v])=><option key={k} value={k}>{v}</option>)}
      </select>
      <input className="flex-1 border rounded p-2 bg-background" name="note" placeholder={zh?"确认原因或处理结果":"Review note"} maxLength={500} required/>
      <button className="text-primary" disabled={busy}>{zh?"保存处理记录":"Save review"}</button>
      {error && <span role="alert">{zh?"保存失败":"Save failed"}</span>}
    </form>
  </details>
}

function ChangeSummary({rows,zh}:{rows:NonNullable<Report["components"]>;zh:boolean}) {
  const parts=rows.map(r=>({
    label:r.subscription_type==="Subscription"?(zh?"包年包月":"Subscriptions"):
      r.subscription_type==="PayAsYouGo"?(zh?"按量付费":"Pay as you go"):(r.subscription_type||"—"),
    amount:Number(r.amount),delta:Number(r.amount)-Number(r.baseline)
  })).sort((a,b)=>b.delta-a.delta)
  const total=parts.reduce((t,r)=>({...t,amount:t.amount+r.amount,delta:t.delta+r.delta}),
    {label:zh?"当日合计":"Total",amount:0,delta:0})
  return <div className="grid grid-cols-3 gap-3">
    {[total,...parts].map((r,i)=><div className="rounded-xl bg-muted/50 p-4" key={i}>
      <p>{r.label}</p><strong className="text-xl tabular-nums">{yuan(r.amount)}</strong>
      <p className={r.delta>=0.005?"text-amber-600":"text-muted-foreground"}>
        {zh?"较前 7 天日均 ":"vs prior 7-day mean "}{r.delta>=0.005?"+":""}{yuan(r.delta)}
      </p>
    </div>)}
  </div>
}

const signed=(v:number)=>Math.abs(v)>0&&Math.abs(v)<0.005?(v>0?"+":"−")+"<¥0.005":(v>=0.005?"+":"")+yuan(v)
const names:Record<Kind,[string,string]>={
  order:["订购","Orders"],usage:["按量","Usage charges"],refund:["退款","Refunds"],adjustment:["其他及调整","Other & adjustments"]
}

function advice(r:Driver,zh:boolean){
  const up=r.delta>0
  const clues:Record<string,[string,string]>={
    order:up?["核对订购周期、续费清单与合同折扣","Check term, renewals and contract rates"]:
      ["前期订购费用回落，核对付款周期","Check prior order timing"],
    refund:up?["前期退款拉低基线，核对退款单","Check refunds that lowered the baseline"]:
      ["退款抵减，单独核对退款单","Check refund credits separately"],
    adjustment:["核对调整单及原账单","Inspect adjustments and original charges"],
    first_seen:["前 7 天无同类费用，核对首次计费时间","No prior charge in window. Check billing start."],
    absent:["当日无同类费用，核对是否延迟入账","No charge today. Check billing delays."],
    volume:["用量变化为主，核对流量、负载和容量","Usage dominates. Check traffic, workload and capacity."],
    rate:["有效单价变化为主，核对阶梯价及优惠","Effective rate dominates. Check tiers and discounts."],
    usage_unknown:["缺少可比计量明细，核对用量与有效单价","No comparable meter. Check usage and effective rates."]
  }
  return clues[r.cause??(r.subscription_type==="Subscription"?"order":"usage_unknown")]?.[zh?0:1]
}

function Evidence({report,account,zh}:{report:Report;account:string;zh:boolean}){
  const [kind,setKind]=useState<Kind>()
  const [direction,setDirection]=useState("all")
  const [search,setSearch]=useState("")
  const [limit,setLimit]=useState(10)
  const all=report.changes??report.drivers
  const filtered=all.filter(r=>(!kind||r.kind===kind)&&(direction==="all"||(r.delta>0)===(direction==="up"))&&
    [r.product_name,r.region,r.instance_id].join(" ").toLowerCase().includes(search.trim().toLowerCase()))
  const net=report.causes?.reduce((n,c)=>n+Number(c.delta),0)??0
  const products=new Map<string,number>()
  for(const r of all)if(r.product_name&&(!kind||r.kind===kind)){
    products.set(r.product_name,(products.get(r.product_name)??0)+Number(r.delta))
  }
  const leaders=[...products].sort((a,b)=>Math.abs(b[1])-Math.abs(a[1])).slice(0,3)
  const renewal=report.renewal
  const main=report.causes?.find(c=>Math.sign(c.delta)===Math.sign(net)&&Math.abs(c.delta)>=0.005)
  const reset=()=>{setLimit(10);setSearch("");setKind(undefined);setDirection("all")}
  return <div className="space-y-3">
    {renewal&&<div className="rounded-lg border border-primary/30 bg-primary/5 p-4 space-y-2">
      <strong>{zh?renewal.summary:(renewal.batch?"Batch renewal":"Renewal")+" · "+renewal.orders+" paid orders · "+renewal.count+" suborders · "+yuan(renewal.amount)}</strong>
      <p>{zh?`按付款日、产品、实例和金额匹配了 ${renewal.count} / ${renewal.bill_count} 条正向订购账单。续订按付款日集中入账，服务期见下方明细。`:
        `Matched ${renewal.count} of ${renewal.bill_count} positive subscription lines by payment date, product, instance and amount. Service dates are listed below.`}</p>
      <details>
        <summary className="cursor-pointer text-primary">{zh?"查看续订实例及服务期":"Renewed instances and service periods"}</summary>
        <div className="max-h-72 overflow-auto"><table className="w-full text-left whitespace-nowrap">
          <thead><tr>{(zh?["付款时间（北京）","产品","实例","税前金额","服务开始","服务结束"]:["Paid (UTC+8)","Product","Instance","Pre-tax","Start","End"]).map(h=><th key={h} className="p-2">{h}</th>)}</tr></thead>
          <tbody>{renewal.lines.map((line,i)=><tr key={i} className="border-t">
            <td className="p-2">{line.paid}</td><td className="p-2">{line.product}</td>
            <td className="p-2"><button className="text-primary" onClick={()=>{reset();setKind("order");setSearch(line.instance)}}>{line.instance}</button></td>
            <td className="p-2">{yuan(Number(line.amount))}</td><td className="p-2">{line.start??"—"}</td><td className="p-2">{line.end??"—"}</td>
          </tr>)}</tbody>
        </table></div>
      </details>
    </div>}
    {main&&Math.abs(net)>=0.005&&<p className="font-medium">
      {zh?"当日净变化 ":"Net change "}{signed(net)} · {zh?"主要来自":"Main driver: "}{names[main.kind][zh?0:1]} {signed(main.delta)}
      {main.kind==="order"&&!renewal&&net>0&&(zh?"。订购集中入账，请结合服务期判断持续成本。":". Check service periods before projecting recurring costs.")}
    </p>}
    {!!report.causes?.length&&<div className="flex flex-wrap gap-2">
      {report.causes.map(c=><button key={c.kind} aria-pressed={kind===c.kind}
        className="rounded-lg border px-3 py-2 text-left aria-pressed:border-primary aria-pressed:bg-primary/5"
        onClick={()=>{setKind(kind===c.kind?undefined:c.kind);setLimit(10)}}>
        <span className="font-medium">{names[c.kind][zh?0:1]} · {signed(c.delta)}</span>
        <div className="text-xs text-muted-foreground">{yuan(c.baseline)} → {yuan(c.amount)} · {c.charges}{zh?" 笔":" lines"}</div>
      </button>)}
    </div>}
    <div className="flex flex-wrap gap-2 items-center">
      {leaders.length>1&&<div className="basis-full flex gap-2 items-center flex-wrap text-xs">
        <span className="text-muted-foreground">{zh?"主要产品净变化":"Largest product changes"}</span>
        {leaders.map(([product,delta])=><button key={product} className="rounded-md px-2 py-1 bg-muted hover:text-primary"
          onClick={()=>{setSearch(product);setDirection("all");setLimit(10)}}>{product} · {signed(delta)}</button>)}
      </div>}
      {["all","up","down"].map((d,i)=><button key={d} aria-pressed={direction===d}
        className="rounded-md px-3 py-2 border aria-pressed:bg-primary aria-pressed:text-primary-foreground"
        onClick={()=>{setDirection(d);setLimit(10)}}>{(zh?["全部变化","费用上涨","费用下降"]:["All","Increases","Decreases"])[i]}</button>)}
      <input type="search" className="border rounded-md px-3 py-2 bg-background" value={search}
        placeholder={zh?"搜索产品、地域或实例":"Product, region or instance"} onChange={e=>{setSearch(e.target.value);setLimit(10)}}/>
      <button className="text-primary" onClick={reset}>{zh?"重置":"Reset"}</button>
      <span className="ml-auto tabular-nums">{filtered.length}{zh?" 项 · 筛选净变化 ":" rows · Net "}{signed(filtered.reduce((n,r)=>n+Number(r.delta),0))}</span>
    </div>
    {!filtered.length?<p>{zh?"没有匹配的变化项":"No matching changes"}</p>:
      <div className="overflow-x-auto"><table className="w-full text-left">
        <thead className="text-muted-foreground whitespace-nowrap"><tr>{(zh?["产品 / 地域","实例","前期日均","当日","变化","账单依据与建议","跟进"]:["Product / Region","Instance","Average","Day","Change","Evidence and action","Follow-up"]).map(h=><th key={h} className="p-2">{h}</th>)}</tr></thead>
        <tbody>{filtered.slice(0,limit).map(r=>{
          const confirmed=r.kind==="order"&&r.charges===1&&renewal?.lines.find(l=>l.product===r.product_code&&l.instance===r.instance_id&&Number(l.amount)===Number(r.amount))
          const label=confirmed?(zh?"已核对续订":"Renewal confirmed"):r.kind?names[r.kind][zh?0:1]:r.subscription_type
          return <tr key={JSON.stringify([r.product_name,r.region,r.instance_id,r.subscription_type,r.kind])} className="border-t">
            <td className="p-2 min-w-28">{r.product_name}<div className="text-xs text-muted-foreground">{r.region||"—"}</div></td>
            <td className="p-2 min-w-32 max-w-56 break-all"><a className="text-primary underline" href={`/a/${encodeURIComponent(account)}/optimization?${new URLSearchParams(r.instance_id?{instance:r.instance_id}:{product:r.product_name})}`}>{r.instance_id||r.product_name}</a></td>
            <td className="p-2 whitespace-nowrap">{yuan(r.baseline)}</td><td className="p-2 whitespace-nowrap">{yuan(r.amount)}</td>
            <td className={"p-2 font-semibold whitespace-nowrap "+(r.delta>0?"text-amber-600":"text-emerald-600")}>{signed(r.delta)}</td>
            <td className="p-2 min-w-52"><div>{label} · {r.charges}{zh?" 笔":" lines"} {r.terms?.map(t=>t.replace(/^(\d+)月$/,"$1个月")).join(" / ")}</div>
              <div className="text-xs text-muted-foreground">{confirmed?(zh?"核对服务期和续费折扣":"Check term and renewal rate"):advice(r,zh)}</div>
              {r.volume_delta!=null&&r.rate_delta!=null&&<details className="text-xs mt-1">
                <summary className="cursor-pointer text-primary">{zh?"用量与有效单价拆分":"Usage and rate breakdown"}</summary>
                <div>{r.meter} · {r.prior_qty?.toFixed(3)} → {r.qty?.toFixed(3)} {r.unit}</div>
                <div>¥{r.prior_rate?.toFixed(6)} → ¥{r.rate?.toFixed(6)} / {r.unit}</div>
                <div>{zh?"用量影响 ":"Usage "}{signed(r.volume_delta)} · {zh?"单价影响 ":"Rate "}{signed(r.rate_delta)}</div>
              </details>}
            </td>
            <td className="p-2 whitespace-nowrap">{r.delta>=0.005&&<Track item={{title:report.day+" 核查费用上涨 · "+r.product_name+" · "+(r.region||"—")+" · "+r.subscription_type+(r.kind?" · "+names[r.kind][0]:""),
              priority:"medium",type:"anomaly",annual_savings:0,description:"",evidence:{instance_id:r.instance_id}}}/>}</td>
          </tr>
        })}</tbody>
      </table></div>}
    {filtered.length>limit&&<button className="text-primary" onClick={()=>setLimit(limit+20)}>{zh?"显示更多":"Show more"}</button>}
    <p className="text-xs text-muted-foreground">{zh?"汇总使用取整前的金额。退款减少也会使净费用上涨。仅对同计量项、单位及规格的按量账单分解，先按前期有效单价计算用量影响，再按当日用量计算单价影响。":"Totals use unrounded amounts. Smaller refunds can increase net spend. For comparable meters, usage effects use prior rates and rate effects use current quantities."}</p>
  </div>
}
