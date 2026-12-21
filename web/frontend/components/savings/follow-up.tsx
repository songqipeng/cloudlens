"use client"
import {Workflow,type EventRow} from "./workflow"
import {Normalize} from "./normalize"

import {Monthly,type Month} from "./monthly"
import { AlertRow, type Anomaly } from "./drivers"
import Link from "next/link"
import { useEffect, useState } from "react"
import { useAccount } from "@/contexts/account-context"
import { useLocale } from "@/contexts/locale-context"
import { apiGet, apiPost } from "@/lib/api"
export { OpenTasks, Track } from "./track"

const endpoint = "/optimization/tasks"
const button = "rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground disabled:opacity-50"
const money = (n: number) => Number(n).toLocaleString("zh-CN", {style:"currency", currency:"CNY"})

export type Task = {flow?:EventRow[];id:string; title:string; annual:number; instance:string; executed:string; note:string;
  status:"planned"|"waiting"|"manual"|"missing"|"compared"; before:number; after:number; difference:number}

export function Tasks({account}:{account:string}) {
  const zh = useLocale().locale === "zh"
  const [result,setResult] = useState<{data:Task[],today:string,monthly?:Month[]}>()
  const [month,selectMonth]=useState("")
  const [revision,refresh] = useState(0)
  const [error,setError] = useState(false)
  const [busy,setBusy] = useState(false)
  useEffect(()=>{
    let active=true
    setError(false)
    setResult(undefined)
    apiGet(endpoint,{account},{skipDedupe:true}).then(r=>{if(active)setResult(r)}).catch(()=>{if(active)setError(true)})
    return ()=>{active=false}
  },[account,revision])
  const labels = zh ? {planned:"待执行",waiting:"等待满 7 天",manual:"无实例 ID，需人工核验",missing:"日账单不全，待核验",compared:"已对比"}
    : {planned:"Planned",waiting:"Waiting for 7 days",manual:"Manual review required",missing:"Incomplete daily bills",compared:"Compared"}
  return <section className="space-y-3 text-sm">
    <div className="flex justify-between gap-4 items-center">
      <p className="text-muted-foreground">{zh?"仅登记已完成的操作，不会修改云资源。按实例对比执行日前后各 7 天的人民币税前费用，不含执行日。差额为前期减后期，可能受用量和计费周期影响。":"Record completed actions only. No cloud changes. Compare 7 days of CNY pretax bills before and after execution, excluding execution day. Usage and billing cycles may affect the difference."}</p>
      <button className="shrink-0 text-primary" onClick={()=>refresh(v=>v+1)}>{zh?"刷新核验":"Refresh"}</button>
    </div>
    {error && <p role="alert">{zh?"操作失败，请刷新核验后重试":"Request failed. Refresh and retry."}</p>}
    {!result && !error && <p>{zh?"加载中…":"Loading…"}</p>}
    {result && <Outcomes items={result.data} zh={zh}/>}
    {!!result?.monthly?.length&&<Monthly account={account} items={result.data} months={result.monthly} zh={zh} selected={month} select={selectMonth} refresh={()=>refresh(v=>v+1)}/>}
    {result?.data.length===0 && <p>{zh?"清单为空，请在机会总览展开建议并加入清单。":"Expand an opportunity to start tracking."}</p>}
    {result?.data.map(t=><article key={t.id} className="rounded-xl border p-4 space-y-2 break-words">
      <div className="flex flex-wrap justify-between gap-2"><strong>{t.title}</strong><span className="text-primary">{labels[t.status]}</span></div>
      <p className="text-muted-foreground">{t.instance} · {Number(t.annual)>0 ? (zh?"预计年省 ":"Annual estimate ")+money(t.annual) : (zh?"待核查，未估算节省":"Review pending · no estimate")}</p>
      {t.instance&&(!t.executed||t.flow?.length)?<Workflow account={account} zh={zh} id={t.id} annual={t.annual} history={t.flow||[]} refresh={()=>refresh(v=>v+1)}/>:null}
      {t.executed ? <p>{t.executed} · {t.note}</p> : t.flow?.length?null:
        <form className="flex flex-wrap gap-2" onSubmit={async e=>{
          e.preventDefault()
          const data = Object.fromEntries(new FormData(e.currentTarget))
          setBusy(true)
          try {
            await apiPost(endpoint+"/"+t.id+"/execute",data,{account},{retries:1})
            refresh(v=>v+1)
          } catch {setError(true)} finally {setBusy(false)}
        }}>
          <input className="border rounded p-2 bg-background" aria-label={zh?"执行日期":"Execution date"} type="date" name="executed" min="2000-01-01" max={result.today} required/>
          <input className="border rounded p-2 bg-background flex-1" name="note" placeholder={zh?"填写实际执行内容":"Action taken"} required maxLength={500} pattern=".*\S.*"/>
          <button className={button} disabled={busy}>{zh?"登记已执行":"Record execution"}</button>
        </form>}
      {t.instance&&t.executed&&<Normalize account={account} id={t.id} zh={zh}/>}
      {t.status==="compared" && <p className="tabular-nums">{money(t.before)} → {money(t.after)} · {zh?"7 天账单差额":"7-day difference"} <strong className={t.difference<0?"text-amber-600":"text-emerald-600"}>{money(t.difference)}</strong></p>}
    </article>)}
  </section>
}

export function CostLinks({showAlerts=false}:{showAlerts?:boolean}) {
  const {currentAccount:account} = useAccount()
  const zh = useLocale().locale==="zh"
  const [version,reload]=useState(0)
  const [alerts,setAlerts]=useState<Anomaly[]|null>()
  useEffect(()=>{
    if(!account || !showAlerts)return
    let active=true
    setAlerts(undefined)
    apiGet("/v1/anomaly/list",{account,limit:31}).then(r=>{if(active)setAlerts(Array.isArray(r.data)?r.data:null)}).catch(()=>{if(active)setAlerts(null)})
    return ()=>{active=false}
  },[account,showAlerts,version])
  if(!account)return null
  const top=alerts?.filter(a=>a.review?.state!=="resolved").sort((a,b)=>b.current_cost-b.baseline_cost-(a.current_cost-a.baseline_cost))[0]
  return <div className={showAlerts?"space-y-2":"cl-links"}>
    <nav className="cl-subnav">
      {[["cost","成本总览","Costs"],["cost/explorer","成本透视","Explorer"],["cost/attribution","成本归因","Attribution"],["budgets","预算管理","Budgets"],["optimization","降本机会","Savings"],["optimization#tasks","治理清单","Follow-up"]].map(([path,cn,en])=>
        <Link key={path} className="hover:underline" href={"/a/"+encodeURIComponent(account)+"/"+path}>{zh?cn:en}</Link>)}
    </nav>
    {showAlerts && <details className="cl-message space-y-2"><summary>
      {zh?"近 30 天成本异常":"Recent cost anomalies"} · {alerts?.length??"—"}
      {top&&<span>{zh?"未解决中增额最高":"Largest open increase"}　{top.date}　{top.root_cause?.match(/^(批量续订|多笔续订|续订)：/)?.[1]}　+{money(top.current_cost-top.baseline_cost)}</span>}
      </summary>

      <p className="text-muted-foreground mt-1">{zh?"每日检测已核对账单，与前 7 天均值相比上涨至少 30% 且增加至少 100 元时提示。":"Daily alerts for increases of at least 30% and ¥100 vs the preceding week."}</p>
      {alerts===null ? <p>{zh?"异常记录读取失败":"Unavailable"}</p> : alerts?.length===0 ? <p>{zh?"暂无检测记录":"No records"}</p> :
        alerts?.map(a=><AlertRow key={account+a.date} a={a} account={account} refresh={()=>reload(v=>v+1)}/>)}
    </details>}
  </div>
}

export function taskSummary(items:Task[]){
  const done=items.filter(t=>t.executed)
  const compared=items.filter(t=>t.status==="compared")
  const unique=compared.filter(t=>!compared.some(other=>other.id!==t.id && other.instance===t.instance && Math.abs(Date.parse(t.executed)-Date.parse(other.executed))<=14*86400000))
  return {done,compared,unique}
}

function Outcomes({items,zh}:{items:Task[];zh:boolean}){
  const {done,compared,unique}=taskSummary(items)
  const metrics=[
    [zh?"清单预计年省":"Annual estimate",money(items.reduce((n,t)=>n+Number(t.annual),0))],
    [zh?"执行率":"Executed",items.length?Math.round(done.length*100/items.length)+"%":"—"],
    [zh?"已对比 / 待核验":"Compared / Pending",compared.length+" / "+(done.length-compared.length)],
    [zh?"7 天费用减少额":"7-day decrease",unique.length?money(unique.reduce((n,t)=>n+Number(t.difference),0)):"—"]
  ]
  return <div><div className="grid grid-cols-2 lg:grid-cols-4 gap-3">{metrics.map(([k,v])=>
    <div className="rounded-xl border p-4" key={k}><p className="text-muted-foreground">{k}</p><strong className="text-xl tabular-nums">{v}</strong></div>)}</div>
    {unique.length!==compared.length && <p>{zh?"同实例对比窗口重叠，相关任务未计入汇总。":"Overlapping instance windows excluded."}</p>}</div>
}
