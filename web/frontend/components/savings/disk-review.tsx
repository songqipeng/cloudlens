"use client"

import {useEffect,useState} from "react"
import {apiGet} from "@/lib/api"
import {useLocale} from "@/contexts/locale-context"
import {DiskCapacity,type Volume} from "./disk-capacity"
import {Track} from "./track"

type Disk = {id:string;region:string;size:number;category:string;detached?:string;amount:number|null;yesterday:number|null;days:number}
type Report = {inventory?:Volume[];billing_error?:boolean;items:Disk[];start:string;end:string;missing:string[];checked:number;failed:string[];regions:string[];as_of:string}
const money=(v:number|null)=>v==null?"—":v.toLocaleString("zh-CN",{style:"currency",currency:"CNY"})

export function DiskReview({account}:{account:string}) {
  const zh=useLocale().locale==="zh"
  const [region,pick]=useState("all")
  const [regions,options]=useState<string[]>([])
  const [report,set]=useState<Report>()
  const [revision,refresh]=useState(0)
  const [error,fail]=useState(false)
  useEffect(()=>{
    let active=true
    set(undefined)
    fail(false)
    apiGet("/optimization/unattached-disks",{account,region},{timeout:90000,retries:1}).then(r=>{
      if(active){options(r.data.regions);set(r.data)}
    }).catch(()=>{if(active)fail(true)})
    return ()=>{active=false}
  },[account,region,revision])
  const disks=report?.items||[]
  const priced=disks.filter(d=>d.amount!=null)
  return <section className="rounded-xl border p-5 space-y-4 text-sm">
    <div className="flex gap-4 items-center">
      <h2 className="font-semibold text-lg">{zh?"云盘容量与闲置核查":"Disk capacity and idle review"}</h2>
      <select className="ml-auto bg-background rounded border p-2" aria-label={zh?"云盘地域":"Disk region"} value={region} onChange={e=>pick(e.target.value)}>
        <option value="all">{zh?"全部可查询地域":"All discovered regions"}</option>
        {regions.map(r=><option key={r}>{r}</option>)}
      </select>
      <button className="text-primary disabled:opacity-50" disabled={!report&&!error} onClick={()=>refresh(n=>n+1)}>{zh?"刷新状态":"Refresh"}</button>
    </div>
    <p className="text-muted-foreground">{zh?"下列费用仅统计当前未挂载的按量数据盘。历史费用包含曾挂载期间的消费，请先确认用途和备份。加入清单不会释放资源。":"Live Aliyun inventory. Past costs may include attached periods. Check ownership and backups. Tracking never releases a disk."}</p>
    {error?<p role="alert">{zh?"查询失败，请检查阿里云账号权限和同步状态后重试。":"Check Aliyun permissions and billing sync, then retry."}</p>:!report?<p role="status">{zh?"正在查询云盘和已核对账单…":"Checking disks and verified bills…"}</p>:<>
      <p>{zh?"查询时间":"Checked"} {report.as_of.slice(0,19).replace("T"," ")} UTC+8 · {report.checked} {zh?"个地域查询成功":"regions checked"} · {report.start} — {report.end}</p>
      {!!report.failed.length&&<p role="alert" className="text-amber-600">{zh?"未能查询以下地域，结果不完整":"Incomplete inventory"} · {report.failed.join(", ")}</p>}
      {report.billing_error?<p role="alert">{zh?"账单服务不可用，仅显示云盘清单。":"Billing unavailable. Inventory only."}</p>:!!report.missing.length&&<p role="alert">{zh?"账单未核对完整，暂不显示本期合计":"Period totals unavailable due to billing gaps"} · {report.missing.join(", ")}</p>}
      {report.checked>0&&<>
        <div className="grid grid-cols-3 gap-4">{[
          [zh?"未挂载按量数据盘":"Unattached PAYG data disks",disks.length],
          [zh?"合计容量":"Capacity",disks.reduce((n,d)=>n+d.size,0)+" GiB"],
          [zh?"已匹配税前费用":"Matched pretax charges",priced.length?money(priced.reduce((n,d)=>n+Number(d.amount),0)):"—"]
        ].map(([label,value])=><div key={label} className="bg-muted/50 rounded-xl p-4"><p className="text-muted-foreground">{label}</p><strong className="text-xl">{value}</strong></div>)}</div>
        {priced.length<disks.length&&<p>{zh?"未计入合计的云盘":"Excluded from total"} · {disks.length-priced.length}</p>}
        {disks.map(d=><article key={d.id} className="flex items-center gap-5 border-t pt-3">
          <div className="flex-1"><strong>{d.id}</strong><p className="text-muted-foreground">{d.region} · {d.category} · {d.size} GiB {d.detached&&" · "+(zh?"卸载于 ":"Detached ")+d.detached.slice(0,10)}</p></div>
          <div>{zh?"本期":"Period"} {money(d.amount)}<p className="text-muted-foreground">{d.days} {zh?"个计费日":"billed days"}</p></div>
          <div>{zh?"昨日":"Yesterday"} {money(d.yesterday)}</div>
          <Track item={{title:"核查未挂载云盘 · "+d.region+" · "+d.id,type:"disk",priority:"medium",annual_savings:0,description:"",evidence:{instance_id:d.id}}}/>
        </article>)}
        {report.inventory&&<DiskCapacity key={account+report.as_of} account={account} rows={report.inventory} zh={zh}/>}
      </>}
    </>}
  </section>
}
