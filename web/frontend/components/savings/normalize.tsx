"use client"
import {useState} from "react"
import {apiPost} from "@/lib/api"
import {Fields,money,type Field} from "./savings-lab"
const inputs:Field[]=[
 ["before","调整前净成本","Prior net"],["after","调整后净成本","New net"],
 ["volume","原业务量","Prior units"],["new_volume","新业务量","New units"],
 ["paid","原实付比例 %","Prior paid %"],["new_paid","新实付比例 %","New paid %"],
 ["p95","原 P95 延迟 ms","Prior P95 ms"],["new_p95","新 P95 延迟 ms","New P95 ms"],["limit","延迟上限 ms","Limit ms"]
]
export function Normalize({account,id,zh,accept}:{account:string;id:string;zh:boolean;accept?:(v:Record<string,string>)=>void}){
 const [v,set]=useState<Record<string,string>>({})
 const [report,show]=useState<{net:number;usage:number;discount:number;safe:boolean;latency_change:number}>()
 const [busy,wait]=useState(false)
 const [error,fail]=useState(false)
 return <details className="p-2 border rounded"><summary>{zh?"同口径核验":"Normalize savings"}</summary>
 <p>{zh?"填同实例、同币种、同业务单位的前后完整周期。按新业务量和原实付比例还原，适用于成本随用量线性变化的场景。入账时后期须为所选完整月份。":"Same instance and currency, linear costs. Use new volume and prior discount. Use a full post-change month."}</p>
 <fieldset disabled={busy}><Fields fields={inputs} zh={zh} values={v} edit={x=>{show(undefined);set(x);fail(false)}}/></fieldset>
 <button disabled={busy} className="text-primary" onClick={async()=>{
 wait(true);fail(false)
 try{const res=await apiPost("/optimization/tasks/"+id+"/normalize",v,{account});show(res.data)}
 catch{fail(true)}finally{wait(false)}
 }}>{zh?"拆分差额":"Compare"}</button>
 {error&&<p role="alert">{zh?"请核对输入、实付比例和权限":"Check values and permissions"}</p>}
 {report&&<p>{zh?"用量 / 折扣 / 优化贡献":"Usage / discount / optimization"} · {[report.usage,report.discount,report.net].map(n=>money(Number(n))).join(" / ")} · Δ P95 {report.latency_change} ms · {report.safe?(zh?"达标":"OK"):(zh?"超限，停止入账":"Blocked")}
 {accept&&report.safe&&Number(report.net)>0&&<button className="ml-3 text-primary" disabled={busy} onClick={()=>accept(v)}>{zh?"确认核验并入账":"Post verified savings"}</button>}</p>}
 </details>
}
