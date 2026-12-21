"use client"

import {WatchHistory,type Basis} from "./watch-history"
import type {Watch} from "./renewal-watch"
import {useRef, useState} from "react"
import {apiUploadForm} from "@/lib/api"
import {useLocale} from "@/contexts/locale-context"
import {useAccount} from "@/contexts/account-context"

type Renewal = {
  instance_id:string; name:string; region:string; spec:string; expires:string|null; days:number|null
  day?:string; period?:string; unit?:string; amount?:number; paid_rate?:number; refund?:number
  parts?:{item:string;gross:number;amount:number;check:string;candidate_rate?:number}[]
  parts_total?:number; parts_gross?:number; gross?:number
  reference?:number; reference_day?:string; candidate_rate?:number; check:string
}
export type RenewalData = {basis?:Basis;renewals?:Renewal[]; renewal_error?:boolean; checked:string}

const money=(value?:number)=>value==null?"—":"¥"+value.toFixed(2)

export function Renewals({fleet,watch}:{fleet:RenewalData;watch?:Watch|null}) {
  const [updated,setUpdated]=useState<Watch>()
  const searchInput=useRef<HTMLInputElement>(null)
  const {currentAccount}=useAccount()
  const zh=useLocale().locale==="zh"
  const [preview,setPreview]=useState<{rows:Renewal[];file:File}>()
  const [active,setActive]=useState<Renewal[]>()
  const [state,setState]=useState("")
  const [windowDays,setWindowDays]=useState(0)
  const [review,setReview]=useState(false)
  const [search,setSearch]=useState("")
  const rows=preview?.rows??active??fleet.renewals??[]
  const due=(days:number)=>rows.filter(r=>r.days!=null&&r.days>=0&&r.days<=days)
  const flagged=rows.filter(r=>r.check==="review")
  const visible=(windowDays?due(windowDays):rows).filter(r=>(!review||r.check==="review")&&[r.instance_id,r.name,r.spec,r.region].join(" ").toLowerCase().includes(search.trim().toLowerCase()))
  const messages:Record<string,string>=zh?{
    partial:"已对账，部分条款待确认",mismatch:"分项与整单不符",unavailable:"分项读取不完整",
    outside:"订单日无适用合同",no_terms:"缺少分项条款",scope:"规格或期限待核对",mixed:"整单计费，需分项明细",
    unknown:"缺原价",review:"高于候选折扣，需核查",within:"未高于候选折扣",multiple:"同日多笔，需拆分",no_order:"未找到订购记录"
  }:{
    partial:"Reconciled, check terms",mismatch:"Totals differ",unavailable:"Incomplete details",
    outside:"No contract on order date",no_terms:"Missing terms",scope:"Check shape or term",mixed:"Need itemized charges",
    unknown:"Missing list price",review:"Above candidate rate",within:"At or below candidate rate",multiple:"Multiple lines",no_order:"No orders"
  }
  const rate=(v:number)=>zh?Number((v*10).toFixed(2))+" 折":Number((v*100).toFixed(2))+"% paid"
  async function compare(file:File) {
    if(!currentAccount)return
    setReview(false)
    setState("busy")
    setPreview(undefined)
    try {
      const form=new FormData()
      form.append("file",file)
      form.append("account",currentAccount)
      form.append("preview","true")
      form.append("renewals","true")
      const {data}=await apiUploadForm<{data:{rows:Renewal[];checked:string}}>("/contracts/parse-pdf",form)
      if(data.checked!==fleet.checked)throw new Error()
      setPreview({rows:data.rows,file})
      setState("")
    } catch {setState("error")}
  }
  async function refreshParts() {
    if(!currentAccount)return
    setState("busy")
    setReview(false)
    try {
      const form=new FormData()
      form.append("account",currentAccount)
      form.append("checked",fleet.checked)
      const {data}=await apiUploadForm<{data:{rows:Renewal[];checked:string}}>("/contracts/billing/renewal-parts",form)
      if(data.checked!==fleet.checked)throw new Error()
      setActive(data.rows)
      if(preview)await compare(preview.file)
      else setState("")
    } catch {setState("refreshError")}
  }
  if(fleet.renewal_error)return <p role="alert">{zh?"暂时无法读取续费数据":"Renewal data unavailable"}</p>
  if(!rows.length)return null
  return <section className="bg-card border rounded-xl p-5 text-sm space-y-3" aria-label={zh?"ECS 续费核对":"ECS renewals"}>
    <div className="flex items-center flex-wrap gap-3">
      <h2 className="font-semibold text-lg">{zh?"ECS 续费核对":"ECS renewals"}</h2>
      <button className="rounded-md px-3 py-2 border" disabled={state==="busy"} onClick={refreshParts}>
        {state==="busy"?"…":zh?"读取云端分项":"Fetch cloud items"}
      </button>
      <span className="text-muted-foreground">{zh?"已对账":"Reconciled"} {rows.filter(r=>r.parts?.length).length} / {rows.length}</span>
      <button className="rounded-md px-3 py-2 border aria-pressed:bg-primary aria-pressed:text-primary-foreground" aria-pressed={review} onClick={()=>setReview(!review)}>
        {zh?"分项折扣待复核":"Review line rates"} · {flagged.length}
      </button>
      <input ref={searchInput} type="search" className="ml-auto rounded-md border bg-background px-3 py-2" placeholder={zh?"搜索续费实例":"Search renewals"} value={search} onChange={e=>setSearch(e.target.value)}/>
      <label className="cursor-pointer text-primary border rounded-md px-3 py-2">
        {state==="busy"?"…":zh?"只读核对合同 PDF":"Check PDF read-only"}
        <input type="file" hidden accept=".pdf" disabled={state==="busy"} onChange={e=>{
          const file=e.target.files?.[0]
          e.target.value=""
          if(file)void compare(file)
        }}/>
      </label>
    </div>
    <WatchHistory key={preview?.file.name??"default"} basis={fleet.basis} file={preview?.file} onSaved={setUpdated}
      watch={updated?.checked===watch?.checked&&updated?updated:watch} select={id=>{
      setSearch(id)
      setReview(false)
      setWindowDays(0)
      searchInput.current?.focus()
    }}/>
    <p className="text-muted-foreground">{zh?"到期续费预测 · 每台按到期时续 1 个月估算，仅汇总有同规格参考价的实例。点击筛选到期窗口，再次点击取消。":"One-month renewal per expiring instance with a matching reference. Select a window to filter."}</p>
    <div className="grid grid-cols-3 gap-3">
      {[30,60,90].map(days=>{
        const expiring=due(days)
        const priced=expiring.filter(r=>r.reference!=null)
        const cents=priced.reduce((n,r)=>n+Math.round((r.reference??0)*100),0)
        return <button key={days} aria-pressed={windowDays===days} onClick={()=>setWindowDays(windowDays===days?0:days)}
          className="rounded-lg border text-left p-3 aria-pressed:border-primary aria-pressed:bg-primary/5">
          {zh?days+" 天内到期":days+" days"} · {expiring.length}
          <div className="text-xl font-semibold tabular-nums">{priced.length?money(cents/100):"—"}</div>
          <div className="text-xs text-muted-foreground">{zh?"可估算":"Covered"} {priced.length} / {expiring.length}</div>
        </button>
      })}
    </div>
    <div className="text-muted-foreground">{preview?<>{zh?"临时预览":"Preview"} · {preview.file.name}
      <button className="ml-3 text-primary" disabled={state==="busy"} onClick={()=>{setPreview(undefined);setReview(false)}}>{fleet.basis?.filename?(zh?"返回巡检版本":"Use watch version"):(zh?"返回生效合同":"Use active contract")}</button></>:zh?"按巡检版本核对，上传后可先预览。":"Using watch rules. Uploads open in preview."}</div>
    {state==="refreshError"&&<p role="alert">{zh?"分项刷新失败，请重新加载驾驶舱后重试。":"Reload and retry."}</p>}
    {state==="error"&&<p role="alert">{zh?"核对失败，请刷新页面并检查 PDF。":"Refresh the page and check the PDF."}</p>}
    {!!rows.filter(r=>r.check==="mixed").length&&<p className="text-amber-600">{zh?`${rows.filter(r=>r.check==="mixed").length} 台仅有整单记录，无法判断各计费项是否已享受合同折扣。`:"Some orders lack itemized charges. Per-item discounts cannot be verified."}</p>}
    <div className="overflow-auto max-h-96">
      <table className="w-full text-left whitespace-nowrap tabular-nums">
        <thead className="sticky top-0 bg-muted"><tr>{(zh?["到期日（北京时间）","实例 / 规格","最近订购 · 税前","同规格单月参考","订单折扣（税前）","合同核对"]:["Expiry (China)","Instance / type","Last order pre-tax","1-month reference","Pre-tax ratio","Contract check"]).map(h=><th className="p-3" key={h}>{h}</th>)}</tr></thead>
        <tbody>{visible.map(r=><tr key={r.instance_id} className="border-b hover:bg-muted/40">
          <td className="p-3">{r.expires?.slice(0,10)??"—"}
            {r.days!=null&&<div className={r.days<=30?"text-amber-600":"text-muted-foreground"}>{r.days<0?(zh?"已过期":"Expired"):zh?r.days+" 天后":r.days+" days"}</div>}</td>
          <td className="p-3"><div className="max-w-52 truncate" title={r.name}>{r.name}</div><div className="text-xs select-all">{r.instance_id}</div><div className="text-xs text-muted-foreground">{r.spec} · {r.region}</div></td>
          <td className="p-3">{money(r.amount)} {r.period&&<>· {r.period}{r.unit==="月"?"个月":r.unit}</>}
            <div className="text-xs text-muted-foreground">{r.day}</div>
            {r.refund!=null&&<div className="text-xs">{zh?"同日退款":"Same-day refund"} {money(Math.abs(r.refund))}</div>}</td>
          <td className="p-3">{money(r.reference)}<div className="text-xs text-muted-foreground">{r.reference_day}</div></td>
          <td className="p-3">{r.paid_rate==null?"—":rate(r.paid_rate)}</td>
          <td className="p-3">{r.candidate_rate!=null&&<div>{zh?"候选条款":"Candidate"} · {rate(r.candidate_rate)}</div>}
            <div className={r.check==="review"?"text-amber-600":"text-muted-foreground"}>{messages[r.check]}</div>
            {r.parts_total!=null&&<div className="text-xs">{zh?"分项原价 / 税前":"Gross / net"} {money(r.parts_gross)} / {money(r.parts_total)}</div>}
            {r.parts&&<details open={r.check==="review"} className="mt-1">
              <summary className="cursor-pointer text-primary">{zh?"计费明细":"Line items"} · {r.parts.length}</summary>
              {r.parts.map((p,i)=><div key={i} className="border-t py-1 text-xs">
                {p.item} · {money(p.gross)} → {money(p.amount)} {p.gross>0&&rate(p.amount/p.gross)}
                <div className={p.check==="review"?"text-amber-600":"text-muted-foreground"}>
                  {p.candidate_rate!=null&&<>{zh?"候选":"Candidate"} {rate(p.candidate_rate)} · </>}{messages[p.check]}
                </div>
              </div>)}
            </details>}
          </td>
        </tr>)}</tbody>
      </table>
      {!visible.length&&<p className="p-4 text-center">{zh?"没有匹配的实例":"No matches"}</p>}
    </div>
    <p className="text-xs text-muted-foreground">{zh?"近一年已同步的人民币订购记录，退款单列。参考价取同实例同规格最近 1 个月期整单，可能含磁盘，实际续费需询价。税前金额除以原价得到整笔记录的折扣。候选条款仅按订单日期、规格族和期限筛选，仍需核对地域及排除条件。":"Synced CNY orders over the past year. Refunds are separate. Latest one-month same-shape order may include disks. Verify renewal quotes, regional eligibility and exclusions. Rate uses pre-tax amount divided by gross."}</p>
  </section>
}
