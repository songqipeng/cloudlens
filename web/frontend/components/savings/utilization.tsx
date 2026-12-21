"use client"

import {useState} from "react"
import {useLocale} from "@/contexts/locale-context"
import type {SavingsOpportunity} from "@/types/savings"
import {useAccount} from "@/contexts/account-context"
import {EcsSizing} from "./ecs-sizing"
import {Track} from "./track"

type Instance = {
  instance_id:string; name:string; region:string; spec:string; status:string
  level:string; idle:boolean; high_peak:boolean
  cpu?:number; memory?:number; zone?:string; charge_type?:string
  sizing?:{reason:string; target?:string; min_cpu?:number; min_memory?:number; projected_cpu?:number; projected_memory?:number; projected_io?:number}
  metrics:Record<string,number|null>
}
export type Fleet = import("./renewals").RenewalData & {
  checked:string; days:number; items:Instance[]; failed_regions:string[]; skipped:number
  orders?:Record<string,{day:string;amount:number}>
  estimates?:Record<string,SavingsOpportunity>; estimate_error?:boolean
}

function gaps(row:Instance) {
  return row.status?.toLowerCase()==="running" &&
    ["avg_cpu","avg_memory","max_cpu","max_memory","avg_network_bps","max_net_in_pct","max_net_out_pct","max_read_pct","max_write_pct"].some(k=>row.metrics[k]==null)
}

function percent(n:number|null) {
  return n==null?"—":Number(n.toFixed(2))+"%"
}

export function Utilization({fleet}:{fleet:Fleet}) {
  const zh=useLocale().locale==="zh"
  const {currentAccount}=useAccount()
  const [selected,select]=useState<Instance>()
  const [filter,setFilter]=useState(0)
  const [query,setQuery]=useState("")
  const groups=[
    fleet.items, fleet.items.filter(r=>r.idle), fleet.items.filter(gaps), fleet.items.filter(r=>r.high_peak)
  ]
  const labels=zh?["全部","闲置待核查","监控缺口","峰值 ≥ 80%"]:["All","Review idle","Monitoring gaps","Peak ≥ 80%"]
  const rows=groups[filter].filter(r=>[r.name,r.instance_id,r.spec,r.region].join(" ").toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a,b)=>Number(b.idle)-Number(a.idle))
  const levels:Record<string,string>=zh?{
    stopped_prepaid:"预付费停机",observing:"观察中",no_data:"缺少数据",exempt:"已豁免",
    critical_idle:"严重闲置",low_utilization:"低利用率",normal:"未触发闲置规则"
  }:{}
  const reasons:Record<string,string>=zh?{
    metrics:"需至少 7 天完整小时采样",shape:"缺少规格或可用区",capacity:"保留当前容量",
    io_capacity:"预计网络或磁盘峰值过高",no_peer:"未找到合适的同区样本",candidate:"候选规格",peak:"峰值过高"
  }:{
    metrics:"Need 7+ days of hourly samples",shape:"Missing shape or zone",capacity:"Keep current capacity",
    io_capacity:"Projected I/O peak too high",no_peer:"No suitable zonal peer",candidate:"Candidate",peak:"Peak too high"
  }
  return <section aria-label={zh?"ECS 利用率":"ECS utilization"} className="rounded-xl border bg-card p-5 space-y-4 text-sm">
    <div className="flex justify-between items-center">
      <h2 className="font-semibold text-lg">{zh?"ECS 利用率":"ECS utilization"}</h2>
      <span className="text-muted-foreground">{zh?"近 "+fleet.days+" 天":"Last "+fleet.days+" days"} · {new Date(fleet.checked).toLocaleString()}</span>
    </div>
    {!!(fleet.failed_regions.length||fleet.skipped) && <p role="alert" className="text-amber-600">
      {zh?"扫描不完整，失败地域":"Incomplete scan · Failed regions"} {fleet.failed_regions.join(", ")||"—"} · {zh?"跳过实例":"Skipped"} {fleet.skipped}
    </p>}
    {fleet.estimate_error && <p role="alert">{zh?"降本估算暂不可用":"Estimates unavailable"}</p>}
    <div className="flex flex-wrap items-center gap-2">
      {labels.map((label,i)=><button key={i} aria-pressed={filter===i} onClick={()=>setFilter(i)}
        className="px-3 py-2 rounded-md border aria-pressed:bg-primary aria-pressed:text-primary-foreground">{label} · {groups[i].length}</button>)}
      <input type="search" className="ml-auto border rounded-md px-3 py-2 bg-background" value={query} onChange={e=>setQuery(e.target.value)}
        placeholder={zh?"搜索实例、地域或规格":"Instance, region or type"}/>
    </div>
    {selected&&currentAccount&&<EcsSizing key={currentAccount+selected.instance_id+fleet.checked} account={currentAccount} id={selected.instance_id} spec={selected.spec} zh={zh} close={()=>select(undefined)}/>}
    <div className="overflow-auto max-h-[480px]">
      <table className="w-full text-left tabular-nums whitespace-nowrap">
        <thead className="sticky top-0 bg-muted"><tr>
          {(zh?["实例 / 地域","规格 / 状态","CPU 均值 / 峰值","内存均值 / 峰值","内网 / 磁盘峰值","容量评估","订单 / 年节省估算"]:["Instance / region","Type / state","CPU avg / peak","RAM avg / peak","Network / disk peaks","Capacity","Orders / est. yearly"]).map(h=><th key={h} className="p-3 font-medium">{h}</th>)}
        </tr></thead>
        <tbody>{rows.map(r=>{
          const m=r.metrics
          const item=!r.high_peak&&!gaps(r)?fleet.estimates?.[r.instance_id]:undefined
          const evidence=item?.evidence
          const plan=gaps(r)?undefined:r.sizing
          const order=fleet.orders?.[r.instance_id]
          const monthly=evidence?.verified_30d
          const target=evidence?.target_30d
          return <tr key={r.instance_id} className="border-b hover:bg-muted/40">
            <td className="p-3">{r.name}<div className="text-xs text-muted-foreground select-all">{r.instance_id}</div>{r.region}</td>
            <td className="p-3">{r.spec}
              {!!r.cpu&&!!r.memory&&<div className="text-xs">{r.cpu} vCPU · {r.memory/1024} GiB</div>}
              <div className="text-muted-foreground">{r.status} · {r.charge_type==="PrePaid"?(zh?"包年包月":"Subscription"):r.charge_type==="PostPaid"?(zh?"按量":"On demand"):r.charge_type||"—"}</div></td>
            {["cpu","memory"].map(k=><td className="p-3" key={k}>{percent(m["avg_"+k])} / {percent(m["max_"+k])}
              <div className="text-xs text-muted-foreground">P95 {percent(m["p95_"+k])} · {m[k+"_samples"]??"—"} {zh?"个采样点":"samples"}</div></td>)}
            <td className="p-3 text-xs">
              <div>{zh?"内网入 / 出":"Net in / out"} {percent(m.max_net_in_pct)} / {percent(m.max_net_out_pct)}</div>
              <div>{zh?"读 / 写 IOPS":"Read / write IOPS"} {percent(m.max_read_pct)} / {percent(m.max_write_pct)}</div>
              <div className="text-muted-foreground">{zh?"网络均值":"Avg net"} {m.avg_network_bps==null?"—":(m.avg_network_bps/1000).toLocaleString()+" Kbps"}</div>
            </td>
            <td className="p-3">{levels[r.level]??r.level}
              {r.high_peak&&<div className="text-amber-600">{zh?"先核查峰值":"Check peaks first"}</div>}
              {plan&&!r.high_peak&&<div className="text-primary">{reasons[plan.reason]} {plan.target}</div>}
              {plan?.min_cpu&&plan.min_memory&&<div className="text-xs">{zh?"至少":"Min"} {plan.min_cpu} vCPU · {Math.ceil(plan.min_memory/1024*10)/10} GiB</div>}
              {plan?.target&&<div className="text-xs">{zh?"预计峰值":"Est. peaks"} CPU {plan.projected_cpu}% · RAM {plan.projected_memory}% · I/O {percent(plan.projected_io??null)}</div>}
              {gaps(r)&&<div className="text-amber-600">{zh?"监控缺口":"Monitoring gap"}</div>}
            </td>
            <td className="p-3">
              {order&&<div className="text-xs">{order.day} · {zh?"订购税前":"Order pre-tax"} ¥{order.amount.toFixed(2)}</div>}
              {item?<>
              <strong>¥{item.annual_savings.toLocaleString()}</strong>
              {typeof monthly==="number"&&typeof target==="number"&&<div className="text-xs">(¥{monthly} − ¥{target}) × 12</div>}
              <Track item={item}/>
            </>:r.idle?(zh?"暂不计入年省":"Excluded from savings"):"—"}
            {r.charge_type==="PrePaid"&&r.status==="Running"&&<button className="block text-primary mt-1" onClick={()=>select(r)}>
              {zh?"查询降配报价":"Compare smaller types"}
            </button>}</td>
          </tr>
        })}</tbody>
      </table>
      {!rows.length&&<p className="text-center p-6">{zh?"暂无匹配实例":"No matching instances"}</p>}
    </div>
    <p className="text-xs text-muted-foreground">{zh?"容量按峰值线性推算，仅比较本账号同可用区、同规格族、同计费方式的实例。变配前需确认库存、网络和磁盘性能。订购金额为最近一个订购日的税前合计，可能包含磁盘，不代表月费。年省按近 30 天完整按量计算费与候选规格样本最高计算费之差 × 12 估算。":"Linear peak projections use same-account peers in the same zone, family and billing mode. Check availability, network and disk limits. Latest order-day totals may include disks. Annual estimates use 12 times the difference between 30-day on-demand compute costs and the highest eligible peer cost."}</p>
    <p className="text-xs text-muted-foreground">{zh?"— 表示数据或估算不可用。网络取内外网各方向平均速率的最大值。CPU、内存、内网或磁盘 IOPS 峰值达到 80% 或缺测时暂停降配估算。I/O 按 CPU 与内存缩减倍数中的较大值做压力预估，目标规格限额须另核。":"— indicates unavailable data or estimates. Network shows the highest directional mean. Hold on missing data or CPU, RAM, intranet or disk IOPS peaks ≥ 80%. I/O stress uses the larger CPU or RAM reduction factor. Verify target limits."}</p>
  </section>
}
