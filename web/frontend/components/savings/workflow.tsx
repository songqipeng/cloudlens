"use client"
import {useState} from "react"
import {apiPost} from "@/lib/api"
import {Normalize} from "./normalize"

export type EventRow={step:string;actor:string;owner:string;note:string;recorded:string;executed?:string;payload:string}
const transitions:Record<string,string[]>={start:["assign"],assign:["approve","reject"],approve:["execute","fail"],execute:["fail","rollback"],fail:["rollback"],rollback:["assign"],reject:["assign"],post:[]}
export function Workflow({id,account,history,zh,annual,refresh}:{id:string;account:string;history:EventRow[];zh:boolean;annual:number;refresh:()=>void}){
 const [busy,wait]=useState(false)
 const [note,reason]=useState("")
 const [owner,assign]=useState("")
 const [amount,estimate]=useState(String(annual))
 const [date,when]=useState("")
 const [error,fail]=useState("")
 const t=(a:string,b:string)=>zh?a:b
 const labels:Record<string,string>={assign:t("分派并提交审批","Assign"),approve:t("批准","Approve"),reject:t("拒绝","Reject"),execute:t("登记执行成功","Record execution"),fail:t("登记失败","Failure"),rollback:t("登记回滚完成","Rollback"),post:t("收益已入账","Posted")}
 const step=history.at(-1)?.step||"start"
 const actions=transitions[step]||[]
 async function send(action:string,evidence?:Record<string,string>){
  wait(true);fail("")
  try{
   await apiPost("/optimization/tasks/"+id+"/flow",{step:action,version:history.length,note,owner,annual:action==="assign"?amount:undefined,
    executed:action==="execute"?date:undefined,month:action==="post"?date:"",evidence},{account},{retries:1})
   refresh()
  }catch(e){fail(e instanceof Error?e.message:t("请刷新后重试","Retry"))}finally{wait(false)}
 }
 const input="border rounded px-2 py-1 bg-background"
 return <details open={!!history.length} className="border-t py-2"><summary>{t("审批与收益入账","Approval and posting")} · {labels[step]||t("待分派","Unassigned")}</summary>
 <p>{t("仅记录外部执行和回滚。由分派人及负责人之外的管理员审批，负责人登记结果。请附变更单及监控依据。","External actions only. Independent admin approval, owner records outcome. Include change and monitoring references.")}</p>
 {history.map((r,i)=><details key={i}><summary>{r.recorded} · {r.actor} · {labels[r.step]} · {r.owner} {r.executed} · {r.note}</summary><code className="break-all">{r.payload}</code></details>)}
 {step!=="post"&&<fieldset disabled={busy} className="space-y-2 my-2">
 <div className="flex flex-wrap gap-2">
 {actions.includes("assign")&&<><input className={input} placeholder={t("负责人登录名","Owner")} value={owner} onChange={e=>assign(e.target.value)}/>
 <label>{t("预计年省 ¥","Annual ¥")}<input className={input} type="number" min="0" step=".01" value={amount} onChange={e=>estimate(e.target.value)}/></label></>}
 {["approve","execute"].includes(step)&&<label>{step==="approve"?t("执行日","Execution date"):t("入账月份","Posting month")}<input className={input} type={step==="approve"?"date":"month"} value={date} onChange={e=>when(e.target.value)}/></label>}
 <input className={input} placeholder={t("处理依据","Evidence")} maxLength={300} value={note} onChange={e=>reason(e.target.value)}/>
 {actions.map(a=><button className="text-primary" key={a} disabled={!note.trim()} onClick={()=>send(a)}>{labels[a]}</button>)}
 </div>
 {step==="execute"&&<Normalize account={account} id={id} zh={zh} accept={v=>send("post",v)}/>}
 </fieldset>}
 {error&&<p role="alert">{error}</p>}
 </details>
}
