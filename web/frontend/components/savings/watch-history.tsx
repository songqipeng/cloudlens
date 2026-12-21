"use client"

import {RenewalWatch,type Watch} from "./renewal-watch"
import {useState} from "react"
import {apiGet,apiPost,apiUploadForm} from "@/lib/api"
import {useLocale} from "@/contexts/locale-context"
import {useAccount} from "@/contexts/account-context"

export type Basis={version:string;filename?:string;start?:string;end?:string}
type EventRow={id:number;actor:string;recorded:string;kind:string;payload:{
  basis?:Basis;version?:string;previous?:string;filename?:string;checked?:string
  matched?:number;total?:number;gaps?:number;error?:string;alerts?:{instance:string;kind:string;expires?:string;items:string[]}[]
  run?:number;instance?:string;kind?:string;state?:string;note?:string
}}
type Ledger={selected:string;versions:{version_id:string;filename:string}[];events:EventRow[]}
const control="rounded-md border px-3 py-1.5 bg-background disabled:opacity-50"

export function WatchHistory({basis,file,watch,select,onSaved}:{basis?:Basis;file?:File;watch?:Watch|null;select:(id:string)=>void;onSaved:(updated:Watch)=>void}) {
  const zh=useLocale().locale==="zh"
  const {currentAccount:account}=useAccount()
  const [ledger,setLedger]=useState<Ledger>()
  const [open,setOpen]=useState(false)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState("")
  const [version,setVersion]=useState("")
  const [target,setTarget]=useState<{run:number;instance:string;kind:string}>()
  const [state,setState]=useState("investigating")
  const [note,setNote]=useState("")
  const names:Record<string,string>=zh?{
    switch:"切换版本",run:"巡检",baseline:"切换前结果",failed:"巡检失败",note:"处理记录",
    investigating:"核查中",resolved:"已处理",reopened:"重新打开",month:"30 天内到期",week:"7 天内到期",one:"明日到期",
    expired:"已过期",today:"今日到期",review:"价格偏高",mismatch:"金额不符",full_price:"原价待核实",
    unavailable:"分项缺失",unknown_expiry:"到期日缺失",no_order:"无订购记录"
  }:{}
  const label=(id:string)=>id==="active"?(zh?"系统生效合同":"Active contract"):id.slice(0,12)
  async function load(){
    setBusy(true)
    setError("")
    try{
      const r=await apiGet<{data:Ledger}>("/contracts/watch/history",{account})
      setLedger(r.data)
      setVersion(file?"upload":r.data.selected)
    }catch{setError(zh?"巡检记录读取失败":"History unavailable")}
    finally{setBusy(false)}
  }
  async function apply(){
    if(!ledger||!account||!version)return
    setBusy(true)
    setError("")
    try{
      const form=new FormData()
      form.append("account",account)
      form.append("expected",ledger.selected)
      form.append("version",version)
      if(version==="upload"&&file)form.append("file",file)
      await apiUploadForm("/contracts/watch/version",form)
      window.location.reload()
    }catch(e){setError(e instanceof Error?e.message:"Request failed");setBusy(false)}
  }
  async function save(){
    if(!target||!note.trim())return
    setBusy(true)
    setError("")
    try{
      const res=await apiPost<{data?:Watch}>("/contracts/watch/notes",{...target,state,note:note.trim()},{account})
      if(res.data)onSaved(res.data)
      else if(!open)setError(zh?"记录已保存，请刷新查看最新状态":"Saved. Refresh to see status.")
      setTarget(undefined)
      setNote("")
      if(open)await load()
    }catch{setError(zh?"处理记录保存失败":"Save failed")}
    finally{setBusy(false)}
  }
  return <div className="space-y-2">
    <div className="flex items-center gap-3 flex-wrap">
      <span>{zh?"巡检依据":"Watch rules"} · {basis?.filename} {label(basis?.version??"active")} {basis?.start&&` · ${basis.start} – ${basis.end}`}</span>
      <button className="text-primary" aria-expanded={open} disabled={busy} onClick={()=>{
        setOpen(!open)
        if(!open)void load()
      }}>{open?(zh?"收起记录":"Collapse"):(zh?"版本与巡检历史":"Versions and history")}</button>
    </div>
    {watch&&<RenewalWatch watch={watch} select={select} edit={a=>{
      if(!watch.run||busy)return
      setTarget({instance:a.instance,kind:a.kind,run:watch.run})
      setState(a.handling?.state==="resolved"?"reopened":"investigating")
      setNote("")
      setError("")
    }}/>}
    {error&&<p role="alert">{error}</p>}
        {target&&<div className="flex gap-2 items-center flex-wrap">
          <span>#{target.run} · {target.instance} · {names[target.kind]??target.kind}</span>
          <select aria-label={zh?"处理状态":"Status"} className={control} disabled={busy} value={state} onChange={e=>setState(e.target.value)}>
            {["investigating","resolved","reopened"].map(k=><option key={k} value={k}>{names[k]??k}</option>)}
          </select>
          <input className={control+" flex-1"} placeholder={zh?"填写处理说明":"Handling note"} maxLength={500} value={note} disabled={busy} onChange={e=>setNote(e.target.value)}/>
          <button className={control} disabled={busy||!note.trim()} onClick={save}>{zh?"保存记录":"Save note"}</button>
          <button disabled={busy} onClick={()=>setTarget(undefined)}>{zh?"取消":"Cancel"}</button>
        </div>}
    {open&&<div className="border rounded-lg p-3 space-y-3">
      {busy&&<span role="status">{zh?"正在处理…":"Working…"}</span>}
      {ledger&&<>
        <div className="flex gap-2 items-center flex-wrap">
          <select aria-label={zh?"选择巡检版本":"Watch version"} className={control+" max-w-sm"} value={version} disabled={busy} onChange={e=>setVersion(e.target.value)}>
            {file&&<option value="upload">{zh?"预览文件":"Preview"} · {file.name}</option>}
            <option value="active">{label("active")}</option>
            {ledger.versions.map(v=><option key={v.version_id} value={v.version_id}>{v.filename} · {label(v.version_id)}</option>)}
          </select>
          <button className={control} disabled={busy||version===ledger.selected||!version} onClick={apply}>{zh?"应用到巡检并重查":"Apply and recheck"}</button>
        </div>
        <p className="text-xs text-muted-foreground">{zh?"仅影响本账号的 ECS 巡检和续费核对。应用预览会保存解析条款和文件指纹，保留系统生效合同。可重新选择历史版本。":"Only affects renewal checks for this account. Saves terms and fingerprint, keeping the active contract intact."}</p>
        <div className="max-h-72 overflow-auto">
          <p className="text-xs text-muted-foreground">{zh?"最近 100 条记录 · 北京时间":"Last 100 records · UTC+8"}</p>
          {ledger.events.map(e=>{
            const p=e.payload
            return <div className="border-t py-2 space-y-1 break-words" key={e.id}>
              <div>#{e.id} · {names[e.kind]??e.kind} · {(p.checked??e.recorded).slice(0,19).replace("T"," ")} · {e.actor}</div>
              {p.version&&<p>{label(p.previous??"active")} → {p.filename} {label(p.version)}</p>}
              {p.error&&<p className="text-destructive">{p.error}</p>}
              {p.basis&&<p>{label(p.basis.version)} · {zh?"对账":"Reconciled"} {p.matched}/{p.total} · {zh?"待确认":"Gaps"} {p.gaps}</p>}
              {p.note&&<p>#{p.run} · {p.instance} · {names[p.kind!]??p.kind} · {names[p.state!]??p.state} · {p.note}</p>}
              {!!p.alerts?.length&&<details>
                <summary className="cursor-pointer text-primary">{zh?"查看提醒":"Alerts"} · {p.alerts.length}</summary>
                {p.alerts.map(a=><div className="flex gap-3 py-1" key={a.instance+a.kind}>
                  <span>{a.instance} · {names[a.kind]??a.kind} {a.expires?.slice(0,10)} {a.items.join(" · ")}</span>
                  <button className="text-primary" disabled={busy} onClick={()=>{setTarget({run:e.id,instance:a.instance,kind:a.kind});setNote("");setState("investigating")}}>{zh?"记录处理":"Add note"}</button>
                </div>)}
              </details>}
            </div>
          })}
        </div>
      </>}
    </div>}
  </div>
}
