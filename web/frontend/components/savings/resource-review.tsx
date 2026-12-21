"use client"
import {SlbReview} from "./slb-review"

import {useEffect,useState} from "react"
import {apiGet,apiPost} from "@/lib/api"
import {RdsSizing} from "./rds-sizing"
import {EipPricing} from "./eip-pricing"
import {OssLifecycle} from "./oss-lifecycle"
import {RedisSizing} from "./redis-sizing"
import {Track} from "./track"

type Sample={hours:number;avg?:number;peak?:number}
type Asset={product:string;instance:string;region:string;cost:number|null;state:string;metrics:Record<string,Sample>}
type Scan={through:string;checked:string;items:Asset[];issues:string[]}
const labels:Record<string,string>={rds:"RDS",kvstore:"Redis",slb:"SLB",eip:"EIP",oss:"OSS"}
const metrics:Record<string,string>={CpuUsage:"CPU",MemoryUsage:"内存",ConnectionUsage:"连接使用率",IOPSUsage:"IOPS 使用率",DiskUsage:"存储使用率",
  IntranetIn:"入流量",IntranetOut:"出流量",IntranetInRatio:"入方向带宽",IntranetOutRatio:"出方向带宽",UsedQPS:"QPS",InstanceNewConnection:"新建连接",
  InstanceActiveConnection:"活跃连接",InstanceTrafficRX:"入流量",InstanceTrafficTX:"出流量",TotalRequestCount:"请求数",
  "net_rx.rate":"入流量速率","net_tx.rate":"出流量速率"}
const button="border rounded-md px-3 py-1 aria-pressed:bg-primary aria-pressed:text-primary-foreground disabled:opacity-50"
const money=(v:number|null)=>v==null?"—":v.toLocaleString("zh-CN",{style:"currency",currency:"CNY"})

export function ResourceReview({account,zh,through}:{account:string;zh:boolean;through?:string}){
  const t=(a:string,b:string)=>zh?a:b
  const [data,set]=useState<Scan|null>(null)
  const [busy,pending]=useState(false)
  const [error,fail]=useState(false)
  const [product,choose]=useState("")
  const [state,filter]=useState("")
  const [version,refresh]=useState(0)
  useEffect(()=>{
    let active=true
    const url="/cost/resource-review"
    pending(true)
    fail(false)
    const request=version?apiPost(url,{}, {account},{timeout:180000,retries:1}):apiGet(url,{account},{skipDedupe:true})
    request.then(r=>{if(active)set(r.data)}).catch(()=>{if(active)fail(true)}).finally(()=>{if(active)pending(false)})
    return ()=>{active=false}
  },[account,version])
  const states:Record<string,string>={low:t("低负载待核查","Low load"),throughput:t("需核对吞吐","Check throughput"),
    quiet:t("未观测到活动","No observed activity"),missing:t("监控不足","Insufficient data"),active:t("未命中筛查","No flag")}
  const guidance:Record<string,string>={
    throughput:t("CPU、内存负载较低，仍有吞吐需求。先核对峰值 QPS、带宽和容灾余量，暂不建议降配。","Review peak QPS, bandwidth and failover capacity before resizing."),
    low:t("核对业务峰值、备库角色和故障切换需求。","Check demand peaks, replica role and failover."),
    quiet:t("先核查备用链路、归档保留和业务依赖。","Check standby paths, retention and dependencies."),
    missing:t("核对实例存续、监控权限及采样覆盖，不能据此判断闲置。","Verify lifecycle, permissions and coverage. Missing data is inconclusive.")}
  const all=data?.items??[]
  const visible=all.filter(r=>(!product||r.product===product)&&(!state||r.state===state))
  const stale=data&&through&&data.through!==through
  return <section className="space-y-3 border rounded-xl p-4 bg-card text-sm" aria-label={t("多产品资源筛查","Resource review")}>
    <div className="flex items-center gap-3">
      <strong>{t("多产品资源筛查","Resource review")}</strong>
      {data&&<span>{t("截至","Through")} {data.through} · {all.length} {t("项","items")}</span>}
      <button disabled={busy} className={button+" ml-auto"} onClick={()=>refresh(v=>v+1)}>
        {busy?t("读取中…","Loading…"):t("只读扫描","Read-only scan")}</button>
    </div>
    {error&&<p role="alert">{t("扫描未完成。请检查最近 30 天账单和监控权限。","Scan unavailable. Check billing history and monitoring permissions.")}</p>}
    {stale&&<p className="text-amber-600">{t("扫描与账单日期不一致，请重新扫描。","Scan date differs from billing date. Scan again.")}</p>}
    {data?.issues.includes("oss")&&<p>{t("OSS 清单读取失败","OSS inventory unavailable")}</p>}
    <p className="text-muted-foreground">{t("近 7 天逐小时核对，费用为近 30 天摊销成本，未计作节省。EIP 含可匹配的 CDT 流量。OSS 按桶检查请求量，不分摊账号级费用。","7 days of hourly observations and 30-day accrued costs, excluded from savings. EIP includes matching CDT traffic. Bucket requests exclude account-level costs.")}</p>
    {data&&<>
      <div className="flex flex-wrap items-center gap-2">
        {["",...Object.keys(labels)].map(p=><button key={p} aria-pressed={product===p} className={button} onClick={()=>choose(p)}>
          {labels[p]||t("全部","All")} · {all.filter(x=>!p||x.product===p).length}
        </button>)}
        <select className={button+" ml-auto bg-background"} aria-label={t("筛查状态","Review status")} value={state} onChange={e=>filter(e.target.value)}>
          <option value="">{t("全部状态","All states")}</option>
          {Object.keys(states).map(s=><option key={s} value={s}>{states[s]} · {all.filter(r=>r.state===s&&(!product||r.product===product)).length}</option>)}
        </select>
      </div>
      <div className="overflow-auto divide-y" style={{maxHeight:visible.length>6?"70vh":undefined}}>
        {!visible.length&&<p>{t("当前条件下无记录","No matching records")}</p>}
        {visible.map(r=><details key={r.product+r.instance+data.checked} className="py-2">
          <summary className="cursor-pointer"><span className="inline-grid w-[95%] grid-cols-[1fr_3fr_1fr_2fr_1fr] items-center gap-2">
            <strong>{labels[r.product]}</strong><code className="break-all">{r.instance}</code><span>{r.region}</span>
            <span className={r.state==="active"?"text-muted-foreground":"text-amber-600"}>{states[r.state]}</span>
            <span className="text-right tabular-nums">{money(r.cost)}</span>
          </span></summary>
          <div className="p-3 mt-2 rounded bg-muted/40 space-y-2">
            {Object.entries(r.metrics).map(([k,m])=>{
              const unit=/Usage$|Ratio$/.test(k)?"%":""
              const raw=k==="IntranetIn"||k==="IntranetOut"
              const fmt=(v?:number)=>v==null?"—":(raw?v/1048576:v).toLocaleString("en-US",{maximumFractionDigits:3})+(raw?" MB/s":unit)
              return <div key={k} className="grid grid-cols-4 gap-3 tabular-nums">
                <span>{zh?metrics[k]||k:k}</span><span>{m.hours}/168 h</span>
                <span>{t("平均","Mean")} {fmt(m.avg)}</span><span>{t("峰值","Peak")} {fmt(m.peak)}</span>
              </div>
            })}
            {r.product==="slb"&&!stale&&<SlbReview key={account+r.instance} account={account} instance={r.instance} zh={zh}/>}
            {r.product==="oss"&&!stale&&<OssLifecycle key={account+r.instance} account={account} instance={r.instance} zh={zh}/>}
            {r.product==="eip"&&!stale&&<EipPricing key={account+r.instance} account={account} instance={r.instance} zh={zh}/>}
            {r.product==="rds"&&!stale&&<RdsSizing key={account+r.instance} account={account} instance={r.instance} zh={zh}/>}
            {r.product==="kvstore"&&!stale&&<RedisSizing key={account+r.instance} account={account} instance={r.instance} zh={zh}/>}
            {r.state!=="active"&&<><p>{guidance[r.state]}</p>
              {!stale&&<Track item={{type:"resource_review",priority:"medium",title:labels[r.product]+" · "+states[r.state]+" · "+r.instance,
                description:guidance[r.state],annual_savings:0,evidence:{instance_id:r.instance}}}/>}</>}
          </div>
        </details>)}
      </div>
      <details className="text-xs text-muted-foreground"><summary className="cursor-pointer">{t("筛查规则","How checks work")}</summary>
        {t("每项指标须有 168 个小时样本。数据库 CPU 均值低于 10%、峰值低于 30%，内存峰值低于 60%，连接和 RDS IOPS 峰值低于 20%，RDS 存储峰值低于 80%。Redis 有 QPS 或带宽峰值达到 20% 时单独复核。SLB、EIP、OSS 仅在所有观测指标均为零时提示无活动。","Requires 168 hours per metric. Databases: CPU mean below 10%, peak below 30%, memory peak below 60%, connections and RDS IOPS below 20%, RDS storage below 80%. Redis with QPS or 20% bandwidth needs further review. Other resources require all-zero readings to flag inactivity.")}
      </details>
    </>}
  </section>
}
