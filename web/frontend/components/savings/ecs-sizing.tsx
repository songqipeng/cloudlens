"use client"

import {useEffect,useState} from "react"
import {apiGet} from "@/lib/api"
import {Track} from "./track"

type Choice={
  sku:string;cpu:number;ram:number;price:number|null;monthly:number|null;annual:number|null
  risks:string[];ratios:Record<string,number>
}
type Report={
  reason?:string;through:string;checked:string;base:number|null;choices:Choice[]
  stats:Record<string,{peak:number|null;hours:number}>
}
const money=(n:number|null)=>n==null?"—":Number(n).toLocaleString("zh-CN",{style:"currency",currency:"CNY"})

export function EcsSizing({account,id,spec,zh,close}:{
  account:string;id:string;spec:string;zh:boolean;close:()=>void
}){
  const t=(a:string,b:string)=>zh?a:b
  const [report,set]=useState<Report>()
  const [failed,fail]=useState(false)
  const names:Record<string,string>={
    cpu:"CPU",ram:t("内存","RAM"),rx:t("内网入","Inbound"),tx:t("内网出","Outbound"),
    net_in_pct:t("内网入占用","Inbound load"),net_out_pct:t("内网出占用","Outbound load"),
    read_pct:t("读 IOPS 占用","Read IOPS load"),write_pct:t("写 IOPS 占用","Write IOPS load"),
    read:t("读 IOPS","Read IOPS"),write:t("写 IOPS","Write IOPS"),
    price:t("无可核实正差价","No verified advantage"),missing:t("指标或限额不足","Missing data or limits")
  }
  useEffect(()=>{
    let active=true
    apiGet("/cost/ecs-sizing",{account,instance:id},{timeout:60000,retries:1,skipDedupe:true})
      .then(r=>{if(active)set(r.data)}).catch(()=>{if(active)fail(true)})
    return ()=>{active=false}
  },[account,id])
  return <section aria-label={t("ECS 降配测算","ECS downsizing")} className="rounded-lg bg-muted/40 border p-4 space-y-3">
    <div className="flex gap-3 items-center">
      <strong>{t("续费降配测算","Renewal sizing")}</strong><code>{id}</code>{spec}
      <button className="text-primary ml-auto" onClick={close}>{t("关闭测算","Close")}</button>
    </div>
    {failed?<p role="alert">{t("询价失败，请检查权限并刷新 ECS 扫描。","Refresh the scan and verify permissions.")}</p>:
      !report?<p role="status">{t("正在查询可用规格、监控和计算费…","Checking stock, metrics and prices…")}</p>:
      report.reason?<p>{t("仅支持配置未变的运行中包月 Linux VPC 实例。","Requires an unchanged running prepaid Linux VPC instance.")}</p>:<>
      <p>{t("当前规格计算月价","Current monthly compute")} <strong>{money(report.base)}</strong> · {t("询价时间","Quoted")} {report.checked.slice(0,16).replace("T"," ")} UTC+8</p>
      <p>{report.through} · {t("近 30 个完整日峰值","Last 30 closed days · peaks")}</p>
      <div className="grid grid-cols-5 gap-2">{Object.entries(report.stats).map(([k,m])=>{
        const network=k==="rx"||k==="tx"
        return <div key={k} className="border rounded p-2 bg-card">
          <div className="text-xs text-muted-foreground">{names[k]} · {m.hours}/720 h</div>
          <strong>{m.peak==null?"—":(m.peak/(network?1e6:1)).toFixed(2)+(network?" Mbps":k==="ram"||k==="cpu"||k.endsWith("_pct")?"%":"")}</strong>
        </div>
      })}</div>
      {!report.choices.length&&<p>{t("没有可核对的同区同族更小规格。","No smaller same-zone, same-family target returned.")}</p>}
      {report.choices.map(c=><div key={c.sku} className="bg-card rounded-lg border p-3 space-y-2">
        <div className="flex flex-wrap gap-3">
          <strong>{c.sku}</strong><span>{c.cpu} vCPU · {c.ram/1024} GiB</span>
          <strong className={c.risks.length?"text-amber-600":"text-primary"}>{c.risks.length?
            t("暂缓降配 · ","Hold · ")+c.risks.map(k=>names[k]).join(" / "):t("待压测核验","Validate under load")}</strong>
        </div>
        <div className="flex flex-wrap gap-3">{t("预计峰值占用","Projected peaks")}
          {Object.entries(c.ratios).map(([k,v])=><span key={k} className={v>=80?"text-destructive":""}>{names[k]} {v.toFixed(1)}%</span>)}
        </div>
        <p>{t("计算月价","Compute per month")} {money(c.price)} · {t("理论月差价","Monthly difference")} {money(c.monthly)} · {t("年化差价","Annualized")} {money(c.annual)}</p>
        {!c.risks.length&&<Track item={{type:"ecs_quote",title:spec+" → "+c.sku+" · "+id,description:"ECS",annual_savings:0,priority:"medium",evidence:{instance_id:id}}}/>}
      </div>)}
      <p className="text-xs text-muted-foreground">{t("仅比较同区同族可续费降配的规格。I/O 占用按 CPU 与内存缩减倍数中的较大值做压力预估，峰值达到 80% 或样本不足时暂缓。价格取同区新购单月计算分项，未计磁盘、镜像和带宽，年化按 12 倍估算。实际续费价、磁盘性能及容灾余量需另核，差价不计入降本成果。","Same-zone family renewal targets. I/O stress uses the larger CPU or RAM reduction factor. Hold at 80% projected peak or incomplete coverage. One-month new compute quotes × 12 exclude disks, images and bandwidth. Check renewal pricing, storage limits and failover. No realized savings recorded.")}</p>
    </>}
  </section>
}
