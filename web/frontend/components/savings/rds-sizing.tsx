"use client"

import {useState} from "react"
import {apiGet} from "@/lib/api"

type Value = number | null
type Sample = {status:string; samples:number; expected:number; avg:Value; p95:Value; peak:Value}
type Shape = {sku:string; cpu:number; memory:number; storage:number; connections:Value; iops:Value}
type Choice = Shape & {
  risks:string[]; missing:string[]; ratios:Record<string,number>; review:boolean
  price:Value; monthly:Value; annual:Value
}
type Report = {
  reason?:string; current:Shape; through:string; checked:string; maintenance?:string
  base:Value; choices:Choice[]; windows:Record<number,Record<string,Sample>>
}

const pct=(v:Value)=>v==null?"—":v.toFixed(2)+"%"
const money=(v:Value)=>v==null?"—":Number(v).toLocaleString("zh-CN",{style:"currency",currency:"CNY"})

export function RdsSizing({account,instance,zh}:{account:string;instance:string;zh:boolean}){
  const [data,set]=useState<Report>()
  const [days,select]=useState(30)
  const [busy,pending]=useState(false)
  const [error,fail]=useState(false)
  const t=(a:string,b:string)=>zh?a:b
  const labels:Record<string,string>={cpu:"CPU",memory:t("内存","RAM"),connections:t("连接数","Connections"),iops:"IOPS",storage:t("存储","Storage")}
  const names=(keys:string[])=>keys.map(k=>labels[k]).join(" / ")
  const limits=(s:Shape)=>s.cpu+" vCPU · "+s.memory+" GiB · "+s.storage+" GB · "+(s.connections??"—")+t(" 连接"," connections")+" · "+(s.iops??"—")+" IOPS"
  async function load(){
    pending(true)
    fail(false)
    set(undefined)
    try {
      const res=await apiGet("/cost/rds-sizing",{account,instance},{timeout:180000,retries:1,skipDedupe:true})
      set(res.data)
    } catch {fail(true)}
    finally {pending(false)}
  }
  return <section aria-label={t("RDS 容量评估","RDS capacity")} className="space-y-3 border-t pt-3">
    <button className="text-primary disabled:opacity-60" disabled={busy} onClick={load}>
      {busy?t("正在核对监控、规格和报价…","Checking metrics, limits and quotes…"):t("测算 RDS 降配","Compare RDS sizes")}
    </button>
    {error&&<p role="alert">{t("请刷新扫描并检查云监控与规格查询权限。","Refresh the scan and check permissions.")}</p>}
    {data&&(data.reason?<p>{t("请核对地域和配置，仅支持运行中的包月 MySQL 高可用 ESSD 实例。","Check region and configuration. Requires running prepaid HA MySQL on ESSD.")}</p>:<>
      <div><strong>{data.current.sku}</strong> · {limits(data.current)} · {t("新购月报价","Monthly quote")} {money(data.base)}</div>
      <div className="flex gap-2 items-center">
        {[7,30,90].map(n=><button key={n} className="border rounded px-2 py-1 aria-pressed:bg-primary aria-pressed:text-primary-foreground"
          aria-pressed={days===n} onClick={()=>select(n)}>{n}{t(" 天"," days")}</button>)}
        <span>{t("截至","Through")} {data.through}</span>
      </div>
      <table className="w-full text-right tabular-nums"><thead><tr>
        <th className="text-left">{t("使用率","Utilization")}</th><th>{t("小时样本","Hours")}</th>
        <th>{t("平均","Mean")}</th><th>P95</th><th>{t("峰值","Peak")}</th>
      </tr></thead><tbody>{Object.entries(data.windows[days]).map(([key,s])=>
        <tr key={key}><td className="text-left">{labels[key]}</td><td>{s.samples}/{s.expected}</td>
          {s.status==="complete"?<><td>{pct(s.avg)}</td><td>{pct(s.p95)}</td>
            <td className={(s.peak??0)>=80?"text-amber-600 font-semibold":""}>{pct(s.peak)}</td></>:
            <td colSpan={3}>{t("样本不足","Incomplete")} · {s.status}</td>}</tr>)}</tbody></table>
      <p>{t("P95 按小时平均值计算，切换天数只影响上表。降配按三个窗口中的最高峰值线性推算。现有或预计占用达到 80%、缺少数据或无正差价时暂缓。","P95 uses hourly means. The table follows the selected period. Sizing scales the highest peak across all windows. Hold at 80%, on missing data or without a positive difference.")}</p>
      {!data.choices.length&&<p>{t("没有匹配的同族更小规格。","No smaller matching type.")}</p>}
      {data.choices.map(c=><div key={c.sku} className="border bg-card rounded p-3 space-y-1">
        <strong>{c.sku}</strong> · {limits(c)}
        <div className={c.review?"text-primary":"text-amber-600"}>
          {c.review?t("可进入压测复核","Review under load"):t("暂缓降配","Hold")}
          {!!c.risks.length&&" · "+t("峰值风险 ","Peak risk ")+names(c.risks)}
          {!!c.missing.length&&" · "+t("缺少限额或样本 ","Missing limits or samples ")+names(c.missing)}
          {(!c.monthly||c.monthly<=0)&&" · "+t("无已核实正差价","No verified price advantage")}
        </div>
        <div>{t("预计峰值","Projected peaks")} · {Object.entries(c.ratios).map(([k,v])=>labels[k]+" "+pct(v)).join(" · ")}</div>
        <p>{t("月报价","Monthly quote")} {money(c.price)} · {t("月差价","Monthly difference")} {money(c.monthly)} · {t("年化差价","Annualized difference")} {money(c.annual)}</p>
      </div>)}
      <p className="text-xs text-muted-foreground">{t("同地域、同存储容量的单月新购询价，年化按 12 倍估算。实际续费和变配结算需另核，未计入降本。","New one-month quotes in the same region with unchanged storage, annualized ×12. Verify renewal and change orders separately. Excluded from savings.")} {data.checked.slice(0,16).replace("T"," ")} UTC+8
      {data.maintenance&&" · "+t("维护窗口 ","Maintenance ")+data.maintenance}</p>
    </>)}
  </section>
}
