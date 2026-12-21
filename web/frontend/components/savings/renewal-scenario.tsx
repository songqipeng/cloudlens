import {useState} from "react"
import type {RenewalData} from "./renewals"

const dayMs = 86400000
const beijing = (stamp:string) => Math.floor((Date.parse(stamp)+8*3600000)/dayMs)
const dateLabel = (day:number) => new Date(day*dayMs).toISOString().slice(0,10)
const money = (value:number) => value.toLocaleString("zh-CN",{style:"currency",currency:"CNY"})

export function renewalCandidates(fleet:RenewalData, yesterday:string) {
  const today = Date.parse(yesterday)/dayMs+1
  const checked = beijing(fleet.checked)
  if (!Number.isInteger(today) || !Number.isFinite(checked) || checked<today-1 || checked>today ||
      fleet.renewal_error || !fleet.renewals) return null
  const month = dateLabel(today).slice(0,7)
  const rows = fleet.renewals
  const candidates = rows.flatMap(row=>{
    const expiry = beijing(row.expires||"")
    if (!Number.isFinite(expiry) || expiry<today) return []
    const due = dateLabel(expiry).startsWith(month)
    if (!due && expiry>today+30) return []
    const id = row.instance_id
    // Only the latest same-shape monthly order can serve as a one-month proxy.
    const unique = !!id && rows.filter(r=>r.instance_id===id).length===1
    const usable = unique &&
      row.day && row.day<=yesterday && row.day===row.reference_day &&
      !row.refund && !["multiple","mismatch","unavailable","no_order"].includes(row.check) &&
      Number.isFinite(row.reference) && (row.reference??0)>0
    return [{id, unique, refund:!!row.refund, due, expires:dateLabel(expiry), cents:usable?Math.round(row.reference! * 100):0}]
  })
  return {candidates, unknown:rows.filter(r=>!Number.isFinite(beijing(r.expires||""))).length}
}

export function RenewalScenario({fleet,yesterday,base,zh}:{
  fleet:RenewalData; yesterday:string; base:number; zh:boolean
}) {
  const [chosen,setChosen]=useState<string[]>([])
  const [quotes,setQuotes]=useState<Record<string,string>>({})
  const plan=renewalCandidates(fleet,yesterday)
  if (!plan) return <p className="text-sm text-muted-foreground">{zh?"续费试算不可用，请刷新 ECS 扫描结果。":"Refresh the ECS scan to estimate renewals."}</p>
  const {candidates,unknown}=plan
  const priced=candidates.map(row=>{
    const quote=quotes[row.id]||""
    const manual=row.unique && /^\d{1,8}(?:\.\d{1,2})?$/.test(quote)?Math.round(Number(quote)*100):0
    return {...row,manual:!row.cents,cents:row.cents||manual}
  })
  const selected=priced.filter(r=>r.cents && chosen.includes(r.id))
  const extra=selected.reduce((sum,r)=>sum+r.cents,0)/100
  const due=candidates.filter(r=>r.due).length
  return <section data-testid="renewal-scenario" className="rounded-xl border bg-card p-4 space-y-2 text-sm">
    <div className="flex justify-between gap-4">
      <strong>{zh?"ECS 本月续费试算":"ECS renewal scenario"} · {zh?"本月到期":"Due this month"} {due}</strong>
      <span aria-live="polite">{zh?"已选":"Selected"} {selected.length} · +{money(extra)} · {zh?"试算月末合计":"Projected total"} <b>{money(base+extra)}</b></span>
    </div>
    <p className="text-muted-foreground">{zh?"仅勾选本月计划支付且尚未付款的实例。按同规格单月订单或手填报价估算，刷新即重置，不会下单或修改基础预测。":"Select unpaid renewals planned this month. Uses a matching one-month order or manual quote. Refresh to reset. No orders or changes to the baseline."}</p>
    {unknown>0 && <p>{zh?"到期日未知，未纳入":"Missing expiry, excluded"} · {unknown}</p>}
    <details>
      <summary className="cursor-pointer text-primary">{zh?"本月到期及未来 30 天可提前续费清单":"Due this month or in the next 30 days"} · {candidates.length} · {zh?"扫描日期":"Scanned"} {dateLabel(beijing(fleet.checked))}</summary>
      <div className="max-h-64 overflow-auto">
        {priced.map(({id,due,expires,cents,unique,manual,refund},i)=><div key={id+i} className="flex gap-3 items-center border-t py-2">
          <input type="checkbox" aria-label={id} disabled={!cents} checked={!!cents&&chosen.includes(id)}
            onChange={()=>setChosen(old=>old.includes(id)?old.filter(x=>x!==id):[...old,id])}/>
          <code>{id}</code><span>{expires} · {due?(zh?"本月到期":"Due this month"):(zh?"提前续费":"Early renewal")}</span>
          <span className="ml-auto">{!unique?(zh?"实例标识重复或缺失":"Duplicate or missing ID"):manual?
            (refund?(zh?"同日有退款":"Same-day refund"):(zh?"单月价格待核实":"Unverified price")):money(cents/100)}</span>
          {unique && manual && <input className="border rounded p-1 w-40 bg-background" inputMode="decimal"
            aria-label={(zh?"续费报价 ":"Renewal quote ")+id} placeholder={zh?"填写税前报价（元）":"Pretax quote (CNY)"}
            value={quotes[id]??""} onChange={e=>{
              const value=e.target.value
              setQuotes(old=>({...old,[id]:value}))
              setChosen(old=>old.filter(x=>x!==id))
            }}/>}
        </div>)}
      </div>
    </details>
  </section>
}
