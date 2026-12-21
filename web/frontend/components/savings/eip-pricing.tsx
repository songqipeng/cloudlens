"use client"

import {useState} from "react"
import {apiGet} from "@/lib/api"

type Value=number|null
type Sample={status:string;samples:number;expected:number;avg:Value;p95:Value;peak:Value}
type Report={
  reason?:string;through:string;mbps:number;region:string;matched:number;missing:string[]
  gb:Value;rate:Value;traffic:Value;fixed:Value;threshold:Value;threshold30:Value;difference:Value
  windows:Record<number,Sample>;rates:number[];source:string;risk:boolean;incomplete:boolean;review:boolean
}
const fmt=(n:Value,d=2)=>n==null?"—":n.toLocaleString("en-US",{maximumFractionDigits:d})
const yuan=(n:Value)=>n==null?"—":"¥"+fmt(n,n>0&&n<0.01?7:2)

export function EipPricing({account,instance,zh}:{account:string;instance:string;zh:boolean}){
  const [data,set]=useState<Report>()
  const [busy,pending]=useState(false)
  const [error,fail]=useState(false)
  const [input,edit]=useState("")
  const t=(cn:string,en:string)=>zh?cn:en
  async function load(){
    pending(true)
    set(undefined)
    fail(false)
    edit("")
    try{
      const r=await apiGet("/cost/eip-pricing",{account,instance},{timeout:240000,retries:1,skipDedupe:true})
      set(r.data)
    }catch{fail(true)}finally{pending(false)}
  }
  const custom=/^\d+(\.\d+)?$/.test(input)&&Number.isFinite(Number(input))&&Number(input)>0&&Number(input)<1e9
  const fixed=custom&&data?.matched?Number(input)*data.matched:data?.fixed??null
  const delta=fixed!=null&&data?.traffic!=null?Number((fixed-data.traffic).toFixed(8)):null
  const matchedThreshold=fixed!=null&&data?.rate?fixed/data.rate:null
  const threshold=custom&&data?.rate?Number(input)*30/data.rate:data?.threshold30??null
  return <section aria-label={t("公网计费比较","EIP pricing")} className="border-t pt-3 space-y-3">
    <button className="text-primary disabled:opacity-50" onClick={load} disabled={busy}>
      {busy?t("正在核对 CDT 明细与监控…","Reconciling traffic…"):t("比较公网计费方式","Compare network charges")}
    </button>
    {error&&<p role="alert">{t("请刷新资源筛查并核对账单和监控权限。","Refresh inventory and verify permissions.")}</p>}
    {data&&(data.reason?<p>{data.reason==="changed"?t("配置已变化，请刷新。","Configuration changed. Refresh."):t("仅支持已收录地域的独立 BGP 按量流量 EIP。","Requires a supported standalone BGP traffic-billed EIP.")}</p>:<>
      <p>{data.region} · {data.mbps} Mbps · {t("截至","Through")} {data.through} · {t("近 30 天已核对","Matched days")} {data.matched}/30</p>
      {!!data.missing.length&&<p className="text-amber-600">{t("缺少可核对用量，仅比较匹配日期，暂停切换建议。","Missing usage. Matched dates only. Hold changes.")} {data.matched>0&&data.missing.join(", ")}</p>}
      {data.matched>0&&<>
        <div className="grid grid-cols-3 gap-3 tabular-nums">
          <div className="rounded-lg border p-3 bg-card">{t("出向计费用量","Billed outbound")}<strong className="block text-lg">{fmt(data.gb,6)} GB</strong>{t("实际均价","Blended rate")} {data.rate==null?"—":"¥"+fmt(data.rate,6)}/GB</div>
          <div className="rounded-lg border p-3 bg-card">{t("按流量 · 实际税前","Traffic · billed")}<strong className="block text-lg">{yuan(data.traffic)}</strong>{t("CDT 账单","CDT ledger")}</div>
          <div className="rounded-lg border p-3 bg-card">{t("同带宽上限 · 固定费用试算","Fixed · same cap")}<strong className="block text-lg">{yuan(fixed)}</strong>{custom?t("自填报价","Custom quote"):t("公开参考价","Public rate")}</div>
        </div>
        <label className="flex gap-3 items-center">{t("固定带宽合同总价（元/天，不含 IP 保有费）","Fixed quote in CNY/day excluding IP fee")}
          <input type="text" inputMode="decimal" value={input} onChange={e=>edit(e.target.value)} placeholder={t("留空使用公开价","Public rate")} className="border rounded px-2 py-1 bg-background"/>
        </label>
        {input&&!custom?<p role="alert">{t("请输入有效的正数，当前仍显示公开价。","Enter a positive quote. Public rates shown.")}</p>:
        <p className="font-semibold">{delta===0?t("两者费用相同","Equal cost"):delta!=null&&delta>0?t("按流量少付 ","Traffic costs less by ")+yuan(delta):t("固定带宽少付 ","Fixed costs less by ")+yuan(delta==null?null:-delta)}
          {data.matched<30&&matchedThreshold!=null&&<> · {t("已核对日期临界点","Matched break-even")} {fmt(matchedThreshold)} GB</>}
          {" · "}{t("30 天流量临界点","30-day break-even")} {threshold==null?t("无法计算","Unavailable"):fmt(threshold)+" GB"}
        </p>}
        <p className="text-xs text-muted-foreground">{t("临界点按固定日费 × 天数 ÷ 实际每 GB 均价估算。阶梯价、免费额度和合同变化会改变结果。仅比较出向网络费，保有费另核，差价不计入已实现降本。","Break-even uses fixed charges for the period divided by the observed GB rate. Tiers, allowances and discounts may change. IP fees excluded. No realized savings.")}</p>
      </>}
      <table className="w-full text-right tabular-nums"><thead><tr>
        {(zh?["出向 Mbps","小时样本","均值","P95","峰值"]:["Outbound Mbps","Hours","Mean","P95","Peak"]).map(h=><th key={h}>{h}</th>)}
      </tr></thead><tbody>{[7,30,90].map(n=>{
        const v=data.windows[n]
        return <tr key={n}><td>{n}{t(" 天"," days")}</td><td>{v.samples}/{v.expected}</td>
          {v.status==="complete"?[v.avg,v.p95,v.peak].map((x,i)=><td key={i}>{x==null?"—":fmt(x/1e6,4)}</td>):<td colSpan={3}>{t("缺测","Incomplete")} · {v.status}</td>}</tr>
      })}</tbody></table>
      {data.risk&&<p>{t("峰值达到带宽上限的 80%，先核对突发流量和限速。","Peak reached 80%. Check bursts and throttling.")}</p>}
      {data.incomplete&&<p>{t("监控不完整，暂停切换建议。","Incomplete monitoring. Hold changes.")}</p>}
      {data.review&&!input&&<p>{t("可复核固定带宽方案，切换前请确认合同折扣、可购档位和生效时间。","Review fixed pricing, discounts and effective date.")}</p>}
      <p className="text-xs text-muted-foreground"><a href={data.source} className="underline" target="_blank" rel="noreferrer">{t("阿里云 BGP 公开价","Aliyun BGP rates")}</a> · {t("前 5 Mbps","First 5 Mbps")} ¥{data.rates[0]} · {t("超出部分","Above 5 Mbps")} ¥{data.rates[1]} / Mbps / {t("天","day")}</p>
    </>)}
  </section>
}
