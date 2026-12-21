"use client"

import {BillEvidence} from "./bill-evidence"
import {useState} from "react"
import {apiPost,ApiError} from "@/lib/api"
import type {Task} from "./follow-up"

type Entry={id:number;task_id:string;goal:number|null;baseline:number;actual:number;evidence:string;actor:string;recorded:string}
export type Month={month:string;target:number|null;target_id:number;target_actor?:string;target_recorded?:string;net:number|null;entries:Entry[];history:Entry[]}
const money=(n:number|null)=>n==null?"—":Number(n).toLocaleString("zh-CN",{style:"currency",currency:"CNY"})
const field="rounded-md border px-3 py-2 bg-background"
const button="rounded-md bg-primary text-primary-foreground px-3 py-2 disabled:opacity-50"
export function attainment(m:Month){
  return m.net==null||!m.target?"—":Number((100*m.net/m.target).toFixed(1))+"%"
}

export function Monthly({account,months,items,zh,selected,select,refresh}:{
  account:string;months:Month[];items:Task[];zh:boolean;selected:string;select:(m:string)=>void;refresh:()=>void
}){
  const m=months.find(r=>r.month===selected)??months[months.length-1]
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState("")
  const [id,setId]=useState("")
  const task=(key:string)=>items.find(t=>t.id===key)
  const eligible=items.filter(t=>t.executed&&t.executed.slice(0,7)<=m.month)
  const chosen=eligible.find(t=>t.id===id)??eligible[0]
  const current=chosen&&m.entries.find(e=>e.task_id===chosen.id||!!chosen.instance&&task(e.task_id)?.instance===chosen.instance)
  const positive=Math.max(0,...months.flatMap(r=>[Number(r.target),Number(r.net)]))
  const negative=Math.max(0,...months.map(r=>-Number(r.net)))
  const scale=positive+negative||1
  const zero=negative*100/scale
  async function save(form:HTMLFormElement,previous:number){
    setBusy(true)
    setError("")
    try{
      await apiPost("/optimization/tasks/monthly",{month:m.month,previous,...Object.fromEntries(new FormData(form))},{account},{retries:1})
      refresh()
    }catch(e){
      setError(e instanceof ApiError&&e.status===409?(zh?"记录已变化，请刷新核验后重试。":"Changed by another user. Refresh and retry."):(zh?"未能保存，请检查填写内容。":"Could not save. Check your input."))
    }finally{setBusy(false)}
  }
  function detail(e:Entry){
    const t=task(e.task_id)
    return <div key={e.id} className="border-t py-2 break-words">
      <strong>{e.goal!=null?(zh?"目标 ":"Goal ")+money(e.goal):t?.title??e.task_id}</strong> {t?.instance}
      {e.goal==null&&<> · {money(e.baseline)} − {money(e.actual)} = <strong>{money(e.baseline-e.actual)}</strong> · {e.evidence}</>}
      <div className="text-xs text-muted-foreground">{e.actor} · {e.recorded.replace("T"," ")} UTC+8</div>
    </div>
  }
  return <section className="rounded-xl border p-5 space-y-4" aria-label={zh?"降本治理看板":"Savings performance"}>
    <div className="flex justify-between items-center"><h2 className="text-lg font-semibold">{zh?"降本治理看板":"Savings performance"}</h2>
      <span className="text-xs text-muted-foreground">{zh?"近六个月 · 人民币税前":"Last six months · CNY pre-tax"}</span></div>
    <div className="grid grid-cols-6 gap-2">
      {months.map(r=><button key={r.month} disabled={busy} onClick={()=>{select(r.month);setId("");setError("")}} aria-pressed={m===r}
        className="text-left rounded-lg p-3 border aria-pressed:border-primary aria-pressed:bg-primary/5 hover:bg-muted min-w-0">
        <div className="text-muted-foreground">{r.month}</div>
        <div className="mt-2 relative h-20" aria-hidden="true">
          <span className="absolute inset-x-0 border-b" style={{bottom:zero+"%"}}/>
          <span className="absolute left-[10%] bg-slate-400/60 w-1/3 rounded-t" style={{bottom:zero+"%",height:Number(r.target)*100/scale+"%"}}/>
          <span className={"absolute right-[10%] w-1/3 "+(Number(r.net)<0?"bg-amber-500 rounded-b":"bg-emerald-500 rounded-t")}
            style={{bottom:(zero+Math.min(0,Number(r.net))*100/scale)+"%",height:Math.abs(Number(r.net))*100/scale+"%"}}/>
        </div>
        <div className="font-semibold mt-1 tabular-nums break-all">{money(r.net)}</div>
        <div className="text-xs text-muted-foreground break-all">{zh?"目标 ":"Goal "}{money(r.target)}</div>
      </button>)}
    </div>
    <div className="flex gap-4 flex-wrap items-center">
      <strong>{m.month} · {zh?"已确认净节省":"Confirmed net"} {money(m.net)}</strong>
      <span>{zh?"目标达成率":"Attainment"} {attainment(m)}</span>
      <form key={m.month} className="flex gap-2 ml-auto" onSubmit={e=>{e.preventDefault();void save(e.currentTarget,m.target_id)}}>
        <input name="goal" type="number" aria-label={zh?"月度目标":"Monthly goal"} defaultValue={m.target??""} placeholder={zh?"月度目标 ¥":"Goal ¥"} className={field+" w-36"} min="0.01" max="99999999999999.99" step="0.01" required/>
        <button className={button} disabled={busy}>{zh?"保存目标":"Save goal"}</button>
      </form>
    </div>
    <p className="text-xs text-muted-foreground">{zh?"灰色为目标，绿色为节省，橙色为费用增加。仅汇总人工核验的基准费用减实际费用，未核验显示 —。年省估算和 7 天差额单独展示。":"Gray shows goals, green savings and amber increases. Only manually confirmed baseline less actual costs count. — indicates missing evidence."}</p>
    {error&&<p role="alert">{error}</p>}
    <details key={m.month+"details"}>
      <summary className="cursor-pointer font-medium text-primary">{zh?"确认月度节省":"Confirm monthly savings"} · {m.entries.length}</summary>
      {chosen?<form className="mt-3 space-y-3" onSubmit={e=>{e.preventDefault();void save(e.currentTarget,current?.id??0)}}>
        <p>{zh?"选择已执行任务，按同一业务量、同一期间填写费用。同一实例当月多项操作请合并确认，修改会保留旧记录。无实例 ID 的任务按任务单独计算。":"Compare equivalent usage and periods. Combine actions per instance and month. Tasks without IDs count separately. Revisions are retained."}</p>
        <select aria-label={zh?"已执行任务":"Executed task"} className={field+" w-full"} name="task_id" value={chosen.id} onChange={e=>setId(e.target.value)}>
          {eligible.map(t=><option key={t.id} value={t.id}>{t.title} · {t.instance} · {t.executed}</option>)}
        </select>
        {chosen.instance&&<BillEvidence key={chosen.id+"-check"} account={account} month={m.month} taskId={chosen.id} zh={zh} disabled={busy}/>}
        {current&&<div className="text-amber-600">{zh?"将修订已有记录":"Updating existing entry"} · {task(current.task_id)?.title} · {money(current.baseline-current.actual)}</div>}
        <div className="flex gap-2 flex-wrap" key={chosen.id}>
          <input type="number" step="0.01" min="0" name="baseline" defaultValue={current?.baseline} placeholder={zh?"基准费用 ¥":"Baseline ¥"} aria-label={zh?"基准费用":"Baseline"} required className={field+" w-36"}/>
          <input type="number" step="0.01" min="0" name="actual" defaultValue={current?.actual} placeholder={zh?"实际费用 ¥":"Actual ¥"} aria-label={zh?"实际费用":"Actual"} required className={field+" w-36"}/>
          <input name="evidence" defaultValue={current?.evidence} placeholder={zh?"核验依据，如账单编号与基准计算方式":"Evidence and calculation"} maxLength={500} required className={field+" flex-1"}/>
          <button className={button} disabled={busy}>{zh?"保存核验":"Save result"}</button>
        </div>
      </form>:<p className="mt-2">{zh?"截至该月没有已执行任务。":"No actions executed by this month."}</p>}
      {m.entries.map(detail)}
    </details>
    {(m.target_id>0||m.history.length>0)&&<details><summary className="cursor-pointer text-muted-foreground">{zh?"修改记录":"Revision history"} · {m.history.length}</summary>
      {m.target_id>0&&<p>{zh?"当前目标":"Current goal"} · {m.target_actor} · {m.target_recorded?.replace("T"," ")} UTC+8</p>}
      {m.history.map(detail)}
    </details>}
  </section>
}
