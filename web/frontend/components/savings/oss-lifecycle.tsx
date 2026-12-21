"use client"

import {useState} from "react"
import {apiGet} from "@/lib/api"
import {estimateOss, type Cohort} from "./oss-model"

type Sample={status:string;samples:number;expected:number;avg:number|null;p95:number|null;peak:number|null}
type Rule={expires:number|null;transitions:{tier:string;days:number|null;access:boolean}[]}
type Report={standard_bytes:number|null;objects:number|null;rules:Rule[]|null;windows:Record<number,Sample>;through:string}
const fields:[keyof Cohort,string,string][]=[
  ["count","对象数量","Object count"],["gb","合计容量 GB","Total GB"],
  ["wait","转储前天数","Days before transition"],["days","转储后至删除天数","Days until deletion after transition"],
  ["reads","每 30 天取回请求数","Retrieval requests / 30 days"],["retrieved","每 30 天取回 GB","Retrieved GB / 30 days"],
  ["standard","标准价 元/GB/月","Standard CNY/GB/month"],["target","目标价 元/GB/月","Target CNY/GB/month"],
  ["put","转储 PUT 元/万次","Transition CNY/10k PUTs"],["retrieval","取回 元/GB","Retrieval CNY/GB"],
  ["request","取回请求增量 元/万次","Extra CNY/10k retrievals"],
]
const fmt=(n:number|null)=>n==null?"—":n.toLocaleString("en-US",{maximumFractionDigits:6})

export function OssLifecycle({account,instance,zh}:{account:string;instance:string;zh:boolean}){
  const t=(cn:string,en:string)=>zh?cn:en
  const [data,set]=useState<Report>()
  const [state,status]=useState("idle")
  const [archive,select]=useState(false)
  const [values,edit]=useState<Partial<Record<keyof Cohort,string>>>({})
  async function load(){
    status("busy")
    set(undefined)
    try{
      const res=await apiGet("/cost/oss-lifecycle",{account,instance},{timeout:180000,retries:1,skipDedupe:true})
      set(res.data)
      status("done")
    }catch{status("error")}
  }
  const batch=Object.fromEntries(fields.map(([key])=>{
    const s=values[key]??""
    return [key,/^(?:\d+\.?\d*|\.\d+)$/.test(s)?Number(s):NaN]
  })) as Cohort
  const result=estimateOss(batch,archive)
  const over=data&&((data.objects!=null&&batch.count>data.objects)||
    (data.standard_bytes!=null&&batch.gb*2**30>data.standard_bytes))
  return <section aria-label={t("OSS 生命周期","OSS lifecycle")} className="border-t pt-3 space-y-3">
    <button className="text-primary" disabled={state==="busy"} onClick={load}>
      {state==="busy"?t("读取中…","Loading…"):t("测算 OSS 转储净收益","Estimate OSS savings")}
    </button>
    {state==="error"&&<p role="alert">{t("读取失败，请刷新筛查并核实权限。","Refresh inventory and check permissions.")}</p>}
    {data&&<>
      <p>{t("标准存储","Standard")} {fmt(data.standard_bytes==null?null:data.standard_bytes/2**30)} GB · {fmt(data.objects)} {t("个对象","objects")} ·
        {data.rules==null?t(" 生命周期不可读"," Lifecycle unavailable"):t(" 已启用规则 "," Enabled rules ")+data.rules.length}</p>
      {data.rules?.map((r,i)=><p key={i}>#{i+1} {r.transitions.map((v,j)=><span key={j}>{v.tier} · {v.access?t("按访问","Access"):t("按修改","Modified")} {fmt(v.days)} {t("天","days")} </span>)}
        {r.expires!=null&&t("到期天数 ","Expires after days ")+r.expires}
        {!r.transitions.length&&r.expires==null&&t("未显示按天转储或到期动作","No timed transition or expiry shown")}</p>)}
      <table className="w-full text-right tabular-nums"><thead><tr>
        {(zh?["成功 GET · 截至 "+data.through,"小时样本","均值","P95","峰值"]:["GET through "+data.through,"Hours","Mean","P95","Peak"]).map(h=><th key={h}>{h}</th>)}
      </tr></thead><tbody>{[7,30,90].map(n=>{
        const v=data.windows[n]
        return <tr key={n}><td>{n}{t(" 天"," days")}</td><td>{v.samples}/{v.expected}</td>
          {v.status==="complete"?[v.avg,v.p95,v.peak].map((x,i)=><td key={i}>{fmt(x)}</td>):<td colSpan={3}>{t("缺测","Incomplete")} · {v.status}</td>}</tr>
      })}</tbody></table>
      <p>{t("仅作情景试算。请根据对象访问日志选择同大小、同保留期的一批标准对象，核对规则前缀、标签、历史版本和折后边际单价。桶级 GET 不等于取回量。","Model equal-sized standard objects with the same retention. Check logs, prefixes, tags, versions and marginal prices. Bucket GETs do not measure retrieval volume.")}</p>
      <label>{t("目标存储 ","Target ")}<select className="border rounded bg-background p-1" value={archive?"archive":"ia"} onChange={e=>{
        select(e.target.value==="archive")
        edit(({target,put,retrieval,request,reads,retrieved,...rest})=>rest)
      }}><option value="ia">{t("低频访问","Infrequent access")}</option><option value="archive">{t("归档","Archive")}</option></select></label>
      <div className="grid grid-cols-4 gap-3">{fields.map(([key,cn,en])=><label key={key}>{t(cn,en)}
        <input className="block w-full border rounded p-1 bg-background" inputMode="decimal" value={values[key]??""}
          onChange={e=>edit({...values,[key]:e.target.value})}/>
      </label>)}</div>
      {over?<p role="alert">{t("批次超过当前标准存储量或对象数。","Exceeds standard inventory.")}</p>:!result?
        <p>{t("请填齐非负数。对象数与转储后天数为正整数，容量须大于零，取回请求与取回量须同时为零或同时为正。","Fill all fields. Use positive count, size and retention. Retrievals and volume must both be zero or positive.")}</p>:
        <div className="p-3 rounded-lg border bg-card space-y-2 tabular-nums" aria-live="polite">
          <strong className="text-base">{result.net<0?t("预计多付","Extra cost"):t("周期净收益","Net savings")} ¥{fmt(Math.abs(result.net))}</strong>
          <p>{t("全程标准","Baseline")} ¥{fmt(result.baseline)} · {t("分层合计","Tiered")} ¥{fmt(result.total)} · {t("目标计费容量","Billed")} {fmt(result.billed)} GB</p>
          <p>{t("转储前","Before")} ¥{fmt(result.before)} + {t("目标存储","Storage")} ¥{fmt(result.storage)} + {t("不足期补费","Early deletion")} ¥{fmt(result.penalty)} + {t("转储请求","Transition")} ¥{fmt(result.transition)} + {t("取回及请求","Retrieval")} ¥{fmt(result.access)}</p>
        </div>}
      <p className="text-muted-foreground">{t("按 30 天折月，每对象至少 64 KB，需确认规则允许小文件转储。最低计费","30-day months, 64 KB minimum per object. Verify small-file eligibility. Minimum days ")} {archive?60:30}
        {t(" 天。仅模拟一次转储后删除，不含流量、额外副本及其他操作，不计入已实现降本。"," days. One transition then deletion. Excludes network, copies and other operations. No realized savings.")}
        {archive&&t(" 归档需核对解冻延迟与直读费用。"," Check restore latency and direct-read costs.")}</p>
    </>}
  </section>
}
