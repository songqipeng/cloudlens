"use client"

import {useEffect,useState} from "react"
import {apiGet} from "@/lib/api"

export type Volume={
  id:string;region:string;size:number;category:string;kind:string;charge:string
  state:"attached"|"detached"|"verify";level:string|null;host:string|null
  detached:string|null;iops:number|null;throughput:number|null
}
type Series={samples:number;expected:number;peak:number|null;p95:number|null;load:number|null}
type Evidence={
  days:number;through:string;filesystems:(Series & {device:string;latest:number|null})[]
  filesystem_status:string;io:Record<string,Series>;io_error:boolean;incomplete:boolean;risks:string[]
}
const value=(v:number|null,suffix="")=>v==null?"—":v.toLocaleString("en-US",{maximumFractionDigits:2})+suffix

function Detail({disk,account,zh,week}:{disk:Volume;account:string;zh:boolean;week?:Evidence}){
  const t=(a:string,b:string)=>zh?a:b
  const [days,select]=useState(7)
  const [data,set]=useState<Evidence>()
  const [error,fail]=useState(false)
  useEffect(()=>{
    let active=true
    set(undefined)
    fail(false)
    if(days===7&&week){set(week);return}
    apiGet("/optimization/disk-capacity",{account,region:disk.region,disk:disk.id,days},{timeout:120000,retries:1,skipDedupe:true})
      .then(r=>{if(active)set(r.data)}).catch(()=>{if(active)fail(true)})
    return ()=>{active=false}
  },[days,account,disk,week])
  const labels:Record<string,string>={capacity:t("文件系统","Filesystem"),iops:"IOPS",throughput:t("吞吐量","Throughput")}
  return <section aria-label={t("单盘监控","Disk monitoring")} className="bg-muted/40 rounded-lg p-4 space-y-3">
    <div className="flex gap-3 items-center">
      <strong>{disk.id}</strong>
      {[7,30,90].map(n=><button key={n} onClick={()=>select(n)} aria-pressed={days===n}
        className="border rounded px-3 py-1 aria-pressed:bg-primary aria-pressed:text-primary-foreground">{n}{t(" 天"," days")}</button>)}
      {data&&<span>{t("截至","Through")} {data.through.slice(0,16).replace("T"," ")} UTC</span>}
    </div>
    {error?<p role="alert">{t("请刷新清单，检查挂载状态或查询权限。","Refresh inventory and verify permissions.")}</p>:
      !data?<p role="status">{t("正在读取文件系统与单盘性能…","Loading filesystem and disk metrics…")}</p>:<>
        {!!data.risks.length&&<p className="text-amber-600 font-semibold">{data.risks.map(k=>labels[k]).join(" / ")} {t("达到 80% 阈值，优先核查容量和性能余量。","reached 80%. Check headroom.")}</p>}
        {data.incomplete&&<p className="text-amber-600">{t("监控或限额不完整，暂停优化判断。","Incomplete data or limits. Hold changes.")}</p>}
        {!data.filesystems.length&&<p>{t("未取得可匹配的文件系统数据，已用空间未知。","No matched filesystem. Used capacity unknown.")} {data.filesystem_status}</p>}
        {data.io_error&&<p>{t("部分性能数据请求失败，请核对监控权限和可查询时间范围。","Some I/O requests failed. Verify access and retention.")}</p>}
        <table className="w-full tabular-nums text-right"><thead><tr>
          {(zh?["指标","小时数","最近一小时均值","P95","最高值","性能限额占用"]:["Metric","Hours","Last hour mean","P95","Max","Limit used"]).map((v,i)=><th key={v} className={i?"":"text-left"}>{v}</th>)}
        </tr></thead><tbody>
          {data.filesystems.map(f=><tr key={f.device}><td className="text-left">{f.device}</td><td>{f.samples}/{f.expected}</td>
            <td>{value(f.latest,"%")}</td><td>{value(f.p95,"%")}</td><td>{value(f.peak,"%")}</td><td>—</td></tr>)}
          {Object.entries(data.io).map(([k,m])=><tr key={k}><td className="text-left">{labels[k]} {k==="throughput"?"(MiB/s)":""}</td>
            <td>{m.samples}/{m.expected}</td><td>—</td><td>{value(m.p95)}</td><td>{value(m.peak)}</td><td>{value(m.load,"%")}</td></tr>)}
        </tbody></table>
        <p className="text-xs text-muted-foreground">{t("文件系统按序列号匹配并逐分区展示，不推算整盘已用空间。P95 基于可用小时样本，单盘 I/O 小时值可能遗漏瞬时高峰。变更前需复核业务峰值和备份。","Partitions are matched by disk serial. No whole-disk usage inferred. P95 uses available hourly samples. Check bursts and backups before changes.")}</p>
      </>}
  </section>
}

export function DiskCapacity({account,rows,zh}:{account:string;rows:Volume[];zh:boolean}){
  const [chosen,choose]=useState<Volume>()
  const [query,search]=useState("")
  const t=(a:string,b:string)=>zh?a:b
  const labels={attached:t("已挂载","Attached"),detached:t("未挂载","Detached"),verify:t("待核实","Verify")}
  const [batch,store]=useState<Record<string,Evidence>>({})
  const [busy,loading]=useState(false)
  const [checked,done]=useState(false)
  const [mode,filter]=useState("all")
  const attached=rows.filter(d=>d.state==="attached")
  async function scan(){
    loading(true)
    choose(undefined)
    const next:Record<string,Evidence>={}
    try{
      for(const region of new Set(attached.map(d=>d.region))){
        const ids=attached.filter(d=>d.region===region).map(d=>d.id)
        for(let n=0;n<ids.length;n+=50){
          const disks=ids.slice(n,n+50).join(",")
          try{
            const result=await apiGet("/optimization/disk-capacity-batch",{account,region,disks},{timeout:180000,retries:1,skipDedupe:true})
            Object.assign(next,result.data)
          }catch{continue}
        }
      }
      store(next)
      done(true)
    }finally{loading(false)}
  }
  const match=(d:Volume,k:string)=>k==="all"|| (d.state==="attached"&&(k==="gap"?(!batch[d.id]||batch[d.id].incomplete):!!batch[d.id]?.risks.length))
  const filtered=rows.filter(d=>match(d,mode)).filter(d=>[d.host,d.id,d.category,d.level,labels[d.state]].some(v=>v?.toLowerCase().includes(query.toLowerCase())))
  return <div className="space-y-3 border-t pt-4">
    <div className="flex items-center gap-3">
      <strong>{t("全部云盘","All disks")} · {rows.length}</strong>
      <span>{t("已挂载","Attached")} {rows.filter(d=>d.state==="attached").length}</span>
      <input type="search" placeholder={t("云盘、主机、类型或性能等级","Disk, host, category or tier")} value={query}
        onChange={e=>{search(e.target.value);choose(undefined)}} className="border rounded p-2 ml-auto w-64 bg-background"/>
    </div>
    <div className="flex gap-3 items-center">
      <button disabled={busy||!attached.length} className="text-primary disabled:opacity-50" onClick={scan}>{busy?t("读取中…","Loading…"):t("批量核查近 7 天","Inspect last 7 days")}</button>
      {checked&&["all","risk","gap"].map((k,i)=><button key={k} aria-pressed={mode===k} className="rounded border px-2 py-1 aria-pressed:bg-primary aria-pressed:text-primary-foreground" onClick={()=>{filter(k);choose(undefined)}}>
        {(zh?["全部","峰值 ≥ 80%","监控缺口"]:["All","Peak ≥ 80%","Incomplete"])[i]} · {rows.filter(d=>match(d,k)).length}
      </button>)}
    </div>
    {chosen&&<Detail week={batch[chosen.id]} key={chosen.id} disk={chosen} account={account} zh={zh}/>}
    <div className="overflow-auto max-h-96">
      <table className="w-full text-left whitespace-nowrap tabular-nums"><thead className="sticky top-0 bg-muted"><tr>
        {(zh?["云盘 / 主机","挂载状态","容量","类型 / 等级","IOPS 上限","吞吐上限","容量核查"]:["Disk / host","Status","Size","Type / tier","IOPS limit","Throughput","Usage"]).map(v=><th key={v} className="p-2">{v}</th>)}
      </tr></thead><tbody>{filtered.map(d=><tr key={d.id} className="border-b">
        <td className="p-2">{d.id}<div className="text-xs text-muted-foreground">{d.region} · {d.host||"—"}</div></td>
        <td>{labels[d.state]}<div className="text-xs">{d.kind==="system"?t("系统盘","System"):d.kind==="data"?t("数据盘","Data"):"—"}</div></td>
        <td>{d.size} GiB</td><td>{d.category} · {d.level||(d.category==="cloud_auto"?"AutoPL":"—")}</td>
        <td>{value(d.iops)}</td><td>{value(d.throughput," MiB/s")}</td>
        <td>{checked&&d.state==="attached"&&<div className="text-xs">
          {batch[d.id]?.filesystems.length?t("分区峰值 ","FS peak ")+value(Math.max(...batch[d.id].filesystems.map(f=>f.peak??0)),"%"):t("容量未知","Unknown")}
          {batch[d.id]?.risks.map(k=><span key={k} className="text-amber-600"> · {k==="capacity"?t("容量","Capacity"):k==="iops"?"IOPS":t("吞吐","Throughput")}</span>)}
          {match(d,"gap")&&<span> · {t("缺测","Gap")}</span>}
        </div>}{d.state==="attached"?<button className="text-primary" onClick={()=>choose(chosen===d?undefined:d)}>{chosen===d?t("收起","Close"):t("查看监控","Inspect")}</button>:t("已用未知","Unknown")}</td>
      </tr>)}</tbody></table>
    </div>
  </div>
}
