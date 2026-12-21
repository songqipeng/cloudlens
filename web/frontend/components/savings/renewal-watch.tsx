"use client"

import {useState} from "react"
import {useLocale} from "@/contexts/locale-context"

type Notice = {instance:string; kind:string; day?:string; expires?:string; items:string[]; handling?:{state:string;actor:string;recorded:string;note:string}}
export type Watch = {
  state:string; run?:number; checked?:string; total?:number; matched?:number; gaps?:number; alerts?:Notice[]
}

export function RenewalWatch({watch,select,edit}:{watch:Watch;select?:(id:string)=>void;edit?:(a:Notice)=>void}) {
  const zh=useLocale().locale==="zh"
  const states:Record<string,string>=zh?{
    complete:"今日已巡检",running:"正在巡检",disabled:"每日账单同步未启用",waiting:"等待今日账单同步",
    pending:"等待巡检",failed:"巡检未完成，将自动重试",unavailable:"无法读取巡检状态"
  }:{
    complete:"Checked today",running:"Running",disabled:"Daily sync disabled",waiting:"Waiting for daily sync",
    pending:"Pending",failed:"Incomplete · retry scheduled",unavailable:"Status unavailable"
  }
  const labels:Record<string,string>=zh?{
    month:"30 天内到期",week:"7 天内到期",one:"明日到期",today:"今日到期",expired:"已过期",
    unknown_expiry:"缺少到期时间",review:"分项价格偏高",mismatch:"账单金额不符",
    unavailable:"分项读取失败",no_order:"无订购记录",full_price:"原价计费待核实"
  }:{
    month:"Due within 30 days",week:"Due within 7 days",one:"Due tomorrow",today:"Due today",expired:"Expired",
    unknown_expiry:"Missing expiry",review:"High item charge",mismatch:"Totals differ",
    unavailable:"Missing line items",no_order:"No order",full_price:"Check full price"
  }
  const alerts=watch.alerts??[]
  const [closed,setClosed]=useState(false)
  const done=alerts.filter(a=>a.handling?.state==="resolved")
  const pending=alerts.filter(a=>a.handling?.state!=="resolved")
  const statuses:Record<string,string>=zh?{investigating:"核查中",resolved:"已处理",reopened:"已重开"}:{investigating:"Investigating",resolved:"Resolved",reopened:"Reopened"}
  return <section aria-label={zh?"每日续费巡检":"Daily renewal checks"} className="rounded-lg border p-4 space-y-2 text-sm">
    <div className="flex flex-wrap items-center gap-3">
      <strong>{zh?"每日续费巡检":"Daily renewal checks"}</strong>
      <span role="status">{states[watch.state]}</span>
      {watch.checked&&<span className="text-muted-foreground">{zh?"上次结果":"Last report"} · {watch.checked.slice(0,16).replace("T"," ")} UTC+8</span>}
      {watch.checked&&<span className="ml-auto">{zh?"分项对账":"Reconciled"} {watch.matched} / {watch.total} · {zh?"提醒":"Alerts"} {alerts.length}</span>}
    </div>
    <p className="text-xs text-muted-foreground">{zh?"北京时间每天 08:00 后，账单同步成功再巡检。临时预览不会改变巡检依据。":"Runs after successful daily sync from 08:00 UTC+8. Previews do not change the watch rules."}</p>
    {!!watch.gaps&&<p className="text-amber-600">{zh?`${watch.gaps} 台缺少可核验的分项条款或匹配信息，请核对合同。`:`Check contract terms or eligibility for ${watch.gaps} instances.`}</p>}
    {!!alerts.length&&<div className="flex gap-2">
      {[false,true].map(flag=><button key={String(flag)} aria-pressed={flag===closed} onClick={()=>setClosed(flag)}
        className="rounded-md border px-3 py-1 aria-pressed:bg-primary aria-pressed:text-primary-foreground">
        {flag?(zh?"已处理":"Resolved"):(zh?"待跟进":"Open")} · {flag?done.length:pending.length}
      </button>)}
    </div>}
    <div className="max-h-64 overflow-auto">
      {!!alerts.length&&!(closed?done:pending).length&&<p className="p-2 text-muted-foreground">{zh?"该状态下暂无提醒":"No alerts in this view"}</p>}
      {(closed?done:pending).map(a=>{
        const expiry=["month","week","one","today","expired"].includes(a.kind)
        return <div key={a.instance+a.kind} className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t py-2">
          <strong className={a.kind==="month"?"text-amber-600":"text-destructive"}>{labels[a.kind]}</strong>
          <span className="font-mono">{a.instance}</span>
          <span>{expiry?a.expires?.slice(0,10):a.day} {a.items.join(" · ")}</span>
          <span>{a.handling?statuses[a.handling.state]:(zh?"未处理":"New")}</span>
          {select&&<button className="ml-auto text-primary" onClick={()=>select(a.instance)}>{zh?"查看实例":"View instance"}</button>}
          {watch.run&&edit&&<button className="text-primary" onClick={()=>edit(a)}>{closed?(zh?"重新打开":"Reopen"):(zh?"记录处理":"Add note")}</button>}
          {a.handling&&<p className="basis-full text-xs text-muted-foreground break-words">{a.handling.recorded} · {a.handling.actor} · {a.handling.note}</p>}
        </div>
      })}
    </div>
  </section>
}
