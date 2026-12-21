"use client"
import {useState} from "react"
import {apiGet} from "@/lib/api"
import {packagePlan} from "./lab-model"
import {Fields,numeric,type Field,type Props} from "./savings-lab"

type Pack=Record<string,string>
const fields:Field[]=[
 ["total","总量","Total"],["left","余额","Remaining"],["days","剩余天数","Days left"],
 ["daily","预计日均抵扣量","Daily demand"],["term","续购有效天数","Next term days"],["lot","最小购买单位","Lot size"]
]
const fmt=(n:number)=>n.toLocaleString("en-US",{maximumFractionDigits:5})
export function Packages({account,zh}:Props){
 const [rows,set]=useState<Pack[]>()
 const [busy,wait]=useState(false)
 const [error,fail]=useState(false)
 const [v,edit]=useState<Record<string,string>>({})
 const [name,choose]=useState("")
 const t=(a:string,b:string)=>zh?a:b
 const r=packagePlan(numeric(fields,v))
 return <details className="border-t py-3 space-y-2"><summary>{t("资源包到期与续购","Package expiry and renewal")}</summary>
 <button disabled={busy} className="text-primary" onClick={async()=>{
 wait(true);fail(false);set(undefined);edit({});choose("")
 try{set((await apiGet("/cost/package-review",{account},{skipDedupe:true,retries:1})).data)}
 catch{fail(true)}finally{wait(false)}
 }}>{busy?"…":t("读取资源包","Read packages")}</button>
 {error&&<p role="alert">{t("清单不可用，请检查权限","Check permissions")}</p>}
 {rows?.length===0&&<p>{t("接口未返回资源包，可手动试算。","No packages returned. Manual modeling available.")}</p>}
 {rows?.map((p,i)=>{
 const days=(Date.parse(p.ExpiryTime)-Date.now())/86400000
 const valid=p.TotalAmountUnit&&p.TotalAmountUnit===p.RemainingAmountUnit&&Number(p.TotalAmount)>0&&p.RemainingAmount!=null&&String(p.RemainingAmount).trim()!==""&&Number(p.RemainingAmount)>=0&&Number(p.RemainingAmount)<=Number(p.TotalAmount)&&Number.isFinite(days)&&["Available","Expired"].includes(p.Status)
 return <div key={i}>{p.InstanceId} · {p.PackageType} · {p.Status} · {p.ExpiryTime} · {p.RemainingAmount}/{p.TotalAmount} {p.TotalAmountUnit}
 {valid?<button className="ml-3 text-primary" onClick={()=>{choose(p.InstanceId+" · "+p.TotalAmountUnit);edit({total:p.TotalAmount,left:p.RemainingAmount,days:String(p.Status==="Expired"?0:Math.max(0,days))})}}>{fmt(100*(1-Number(p.RemainingAmount)/Number(p.TotalAmount)))}% · {t("载入试算","Model")}</button>:" —"}</div>
 })}
 <p>{name} {t("仅适用同单位的一次性总量包。按稳定日用量，期满清零，续购按下期净需求向下取整，余量按量付费。周期重置包须另核。","Non-resetting units only. Stable demand, no rollover. Buy whole lots, pay the remainder on demand.")}</p>
 <Fields fields={fields} zh={zh} values={v} edit={edit}/>
 {r?<strong>{t("使用率","Usage")} {fmt(r.usage)}% · {t("预计到期浪费","Waste")} {fmt(r.waste)} · {t("建议到期续购量","Renew")} {fmt(r.buy)}</strong>:<p>{t("请填齐非负数，余额不得超过总量。","Enter valid quantities.")}</p>}
 </details>
}
