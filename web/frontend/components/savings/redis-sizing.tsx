"use client"

import {useState} from "react"
import {apiGet} from "@/lib/api"

type Price=number|null
type Choice={
  sku:string;memory:number;qps:number;connections:number;bandwidth:number
  price:Price;monthly:Price;annual:Price;settlement:Price
  risk:string[];ratios?:Record<string,number>
}
type Bandwidth={
  through:string;matched:number;amount:Price;adjustment?:number;rate:Price;hours:number
  peak?:number;peak_end?:string;direction?:string;p95?:number
  options:{cap:number;cost:Price;difference:Price;load:number;exceeded:number;high:number}[]
}
type Sample={status:string;samples:number;expected:number;avg:Price;p95:Price;peak:Price}
type Assessment={missing:string[];risks:string[];blocked:boolean;peak_mbps:Price;minimum_mbps:Price}
type Quote={
  windows:Record<number,Record<string,Sample>>;assessment:Assessment;through:string
  recommended:string|null;connections:number;maintenance:(string|null)[]
  bandwidth_review?:Bandwidth|null
  reason?:string;sku:string;zone:string;memory:number;standard:number;bandwidth:number
  base:Price;choices:Choice[];checked:string
}

const money=(n:Price)=>n==null?"—":Number(n).toLocaleString("zh-CN",{style:"currency",currency:"CNY"})

export function RedisSizing({account,instance,zh}:{account:string;instance:string;zh:boolean}){
  const [data,set]=useState<Quote>()
  const [busy,pending]=useState(false)
  const [error,fail]=useState(false)
  const t=(a:string,b:string)=>zh?a:b
  const names:Record<string,string>=zh?{memory:"内存",connections:"连接",bandwidth:"默认带宽",cpu:"CPU",qps:"QPS",missing:"监控不足",missing30:"30 天带宽数据不足"}:
    {memory:"Memory",connections:"Connections",bandwidth:"Default bandwidth",cpu:"CPU",qps:"QPS",missing:"Incomplete monitoring",missing30:"Incomplete 30-day traffic"}
  async function check(){
    pending(true)
    fail(false)
    set(undefined)
    try{
      const r=await apiGet("/cost/redis-sizing",{account,instance},{timeout:240000,retries:1,skipDedupe:true})
      set(r.data)
    }catch{fail(true)}finally{pending(false)}
  }
  return <section aria-label={t("Redis 容量评估","Redis capacity")} className="space-y-2 border-t pt-2">
    <button onClick={check} disabled={busy} className="rounded-md border bg-background px-3 py-1 disabled:opacity-60">
      {busy?t("正在询价…","Checking…"):t("查询 Redis 降配报价","Compare Redis quotes")}
    </button>
    {error&&<p role="alert">{t("询价失败，请刷新扫描并检查地域和权限。","Refresh the scan and verify region and permissions.")}</p>}
    {data&&(data.reason?<p>{data.reason==="changed"?t("测算期间配置有变，请刷新后重试。","Configuration changed. Refresh and retry."):t("当前支持单可用区包月主从标准架构 Redis 社区版，需无待生效变配。","Requires supported single-zone prepaid standard HA Redis with no pending change.")}</p>:<>
      <p>{data.zone} · {data.sku} · {data.memory/1024} GB · {data.connections.toLocaleString()} {t("连接","connections")} · {t("基础月报价","Base monthly quote")} {money(data.base)}
        {" · "}{t("当前 / 默认带宽","Current / default bandwidth")} {data.bandwidth} / {data.standard} MB/s · {data.checked.slice(0,16).replace("T"," ")} UTC+8</p>
      <div className="border rounded-lg p-3 bg-card space-y-1">
        <strong>{data.recommended?t("优先压测 ","Validate first ")+data.recommended:t("保留当前规格，暂不降配","Keep the current shape")}</strong>
        {!!data.assessment.risks.length&&<p className="text-amber-600">{t("当前触发保护的指标","Checks triggered")} · {data.assessment.risks.map(k=>k==="bandwidth"?t("当前带宽","Current bandwidth"):names[k]).join(" / ")}</p>}
        {!!data.assessment.missing.length&&<p>{t("监控缺口","Incomplete series")} · {data.assessment.missing.join(" / ")}</p>}
        {data.assessment.minimum_mbps!=null&&<p>{t("双向最高峰值","Highest directional peak")} {data.assessment.peak_mbps?.toFixed(2)} MB/s · {t("要将峰值占用控制在 80% 以下，理论总带宽至少需要 ","For peak utilization below 80%, theoretical capacity starts at ")}{data.assessment.minimum_mbps} MB/s{t("，可购档位需另核。",". Check available tiers.")}</p>}
        {data.maintenance.every(Boolean)&&<p>{t("维护窗口","Maintenance")} {data.maintenance.map(v=>v?.replace(/Z$/,"")).join(" – ")} UTC · {t("变更前请核对限流、复制延迟和故障切换余量。","Check throttling, replica lag and failover before changes.")}</p>}
      </div>
      <Windows data={data} zh={zh}/>
      {data.bandwidth_review&&<BandwidthReview value={data.bandwidth_review} zh={zh} assessment={data.assessment}/>}
      {!data.choices.length&&<p>{t("未找到可核对的更小同架构规格。","No comparable smaller shapes found.")}</p>}
      {data.choices.map(c=><div key={c.sku} className="rounded-lg border bg-card p-3 space-y-1">
        <div className="flex flex-wrap gap-3"><strong>{c.memory/1024} GB · {c.sku}</strong>
          <span>{c.bandwidth} MB/s · {c.qps.toLocaleString()} QPS · {c.connections.toLocaleString()} {t("连接","connections")}</span>
          <strong className="text-amber-600">{c.risk.length?t("暂不建议 · ","Hold · ")+c.risk.map(k=>names[k]).join(" / "):
            c.monthly!=null&&c.monthly>0&&c.settlement!=null&&c.settlement<=0?t("可进入压测复核","Validate under load"):t("差价或变配结算需复核","Review price or settlement")}</strong>
        </div>
        {c.ratios&&<div className="flex flex-wrap gap-3">{t("三窗口预计峰值占用","Projected peaks across all windows")}
          {Object.entries(c.ratios).map(([k,n])=><span key={k} className={n>=80?"font-semibold text-amber-600":""}>{names[k]} {n.toFixed(1)}%</span>)}</div>}
        <p>{t("基础月报价","Monthly quote")} {money(c.price)} · {t("每月差价","Monthly difference")} {money(c.monthly)} · {t("年化差价","Annualized")} {money(c.annual)} · {t("本次变配试算","Change quote")} {money(c.settlement)}</p>
      </div>)}
      <p className="text-xs text-muted-foreground">{t("以 7、30、90 天最高峰值对照目标默认上限，达到 80% 或当前 CPU 峰值达到 30% 时暂缓。差价按同区新购单月报价计算，年化按 12 倍估算。变配负数为预估退回。额外带宽能否保留及费用须另核，差价不计入已节省。","Highest peaks over 7, 30 and 90 days vs default limits. Hold at 80% or current CPU peak of 30%. Differences use same-zone monthly purchase quotes × 12. Negative change quotes indicate estimated credits. Verify add-on bandwidth and cost separately. No realized savings recorded.")}</p>
    </>)}
  </section>
}

function Windows({data,zh}:{data:Quote;zh:boolean}){
  const [days,select]=useState(30)
  const labels:Record<string,string>={CpuUsage:"CPU",MemoryUsage:"内存",ConnectionUsage:"连接数",UsedQPS:"QPS",
    IntranetInRatio:"入带宽占用",IntranetOutRatio:"出带宽占用",IntranetIn:"入流量",IntranetOut:"出流量"}
  return <div className="rounded-lg bg-card p-3 space-y-2">
    <div className="flex items-center gap-2">
      {[7,30,90].map(n=><button key={n} aria-pressed={days===n} onClick={()=>select(n)}
        className="rounded border px-2 py-1 aria-pressed:bg-primary aria-pressed:text-primary-foreground">{n}{zh?" 天":" days"}</button>)}
      <span>{zh?"截至":"Through"} {data.through} · {zh?"P95 按小时均值计算，切换周期不改变推荐。":"P95 of hourly means. Period selection does not change the recommendation."}</span>
    </div>
    <table className="w-full text-right tabular-nums"><thead><tr>
      <th className="text-left">{zh?"指标":"Metric"}</th><th>{zh?"小时样本":"Hours"}</th>
      <th>{zh?"均值":"Mean"}</th><th>P95</th><th>{zh?"峰值":"Peak"}</th>
    </tr></thead><tbody>{Object.entries(data.windows[days]).map(([k,s])=>{
      const rate=k==="IntranetIn"||k==="IntranetOut"
      const fmt=(v:Price)=>v==null?"—":(rate?v/1048576:v).toFixed(2)+(rate?" MB/s":k==="UsedQPS"?"":"%")
      const high=(s.peak??0)>=(k==="CpuUsage"?30:rate?data.bandwidth*1048576*.8:k==="UsedQPS"?Infinity:80)
      return <tr key={k}><td className="text-left">{zh?labels[k]||k:k}</td><td>{s.samples}/{s.expected}</td>
        {s.status==="complete"?<><td>{fmt(s.avg)}</td><td>{fmt(s.p95)}</td><td className={high?"text-amber-600 font-semibold":""}>{fmt(s.peak)}</td></>:
          <td colSpan={3}>{zh?"监控不完整":"Incomplete"} · {s.status}</td>}</tr>
    })}</tbody></table>
  </div>
}

function BandwidthReview({value:v,zh,assessment}:{value:Bandwidth;zh:boolean;assessment:Assessment}){
  const t=(a:string,b:string)=>zh?a:b
  const current=v.options[0]
  const primary=v.options.find(x=>!assessment.blocked&&assessment.minimum_mbps!=null&&x.cap>=assessment.minimum_mbps&&x.cap<current.cap&&x.load<80&&x.difference!=null&&x.difference>0)
  return <section className="border rounded-lg bg-card p-3 space-y-2 tabular-nums" data-testid="bandwidth-review">
    <div className="flex items-center justify-between">
      <strong>{t("额外带宽 · 近 30 天","Additional bandwidth · 30 days")} · {v.through}</strong>
      <span>{t("逐日核对","Matched days")} {v.matched}/30 · {t("双向监控","Paired hours")} {v.hours}/720</span>
    </div>
    <p>{t("带宽计费","Bandwidth charges")} {money(v.amount)} · {t("实例抹零调整","Instance rounding")} {v.adjustment==null?"—":v.adjustment.toFixed(4)}
      {" · "}{t("折后单价","Effective rate")} {v.rate==null?"—":"¥"+v.rate.toFixed(4)} / (MB/s · h)</p>
    {v.rate==null&&<p className="text-amber-600">{t("未核实连续 30 天同档同价，暂停费用试算。","Price estimates require 30 verified days at the same tier and rate.")}</p>}
    {current?<>
      <p>{t("小时峰值的 P95","P95 of hourly peaks")} {v.p95?.toFixed(2)} MB/s · {v.direction==="out"?t("出方向","Outbound"):t("入方向","Inbound")} {t("最高","peak")} {v.peak?.toFixed(2)} MB/s
        {" · "}{t("峰值小时截至","Hour ending")} {v.peak_end?.slice(0,16).replace("T"," ")} UTC+8</p>
      <p className="font-semibold text-amber-600">{current.exceeded>0?
        t("已有小时峰值达到当前配置，暂不建议缩减带宽。请核查突发流量及限流记录。","Peaks already reach the current limit. Check traffic bursts and throttling before any reduction."):
        assessment.blocked?t("长周期带宽峰值偏高或样本不完整，暂缓缩减带宽。","Hold due to high long-term bandwidth or missing data."):
        primary?t("可复核档位","Candidate for review")+" "+primary.cap+" MB/s":
        t("暂无满足余量和价格要求的缩减方案。","No smaller tier meets headroom and price criteria.")}</p>
      <table className="w-full text-right text-xs">
        <thead><tr>{(zh?["总带宽 MB/s","峰值占用","≥80% 小时数","≥100% 小时数","30 天带宽费","理论差价"]:["Total MB/s","Peak","Hours ≥80%","Hours ≥100%","30-day cost","Difference"]).map(h=><th key={h} className="py-2">{h}</th>)}</tr></thead>
        <tbody>{v.options.map((x,i)=><tr key={x.cap} className="border-t">
          <td className="py-2">{i===0?t("当前 ","Current "):""}{x.cap}</td>
          <td className={x.load>=100?"text-destructive":x.load>=80?"text-amber-600":""}>{x.load.toFixed(1)}%</td>
          <td>{x.high}</td><td>{x.exceeded}</td><td>{money(x.cost)}</td><td>{i===0?"—":money(x.difference)}</td>
        </tr>)}</tbody>
      </table>
      <p className="text-xs text-muted-foreground">{t("每小时取入、出方向较高峰值，达到上限的小时数不等于持续限流时长。试算保持当前实例规格，按超出默认带宽的部分线性估价，未确认可购档位，不计入节省。","Each hour uses the higher directional peak. Counts do not measure throttling duration. Estimates scale additional bandwidth linearly at the current shape. Tiers are illustrative and excluded from savings.")}</p>
    </>:<p>{t("监控不完整，暂停带宽推荐。","Monitoring incomplete. No bandwidth recommendation.")}</p>}
  </section>
}
