"use client"
import {Packages} from "./packages"
import {Snapshots} from "./snapshot-review"
import {useState} from "react"
import {Track} from "./track"
import {paymentDates,quote,type Inputs} from "./lab-model"

export type Props={account:string;zh:boolean}
export type Field=[string,string,string,string?]
export const money=(n:number)=>n.toLocaleString("zh-CN",{style:"currency",currency:"CNY"})
export function Fields({fields,zh,values,edit}:{fields:Field[];zh:boolean;values:Record<string,string>;edit:(x:Record<string,string>)=>void}){
  return <div className="grid grid-cols-4 gap-3">{fields.map(([key,cn,en,type])=>
    <label key={key}>{zh?cn:en}<input className="block w-full bg-background border rounded p-1" type={type||"text"} name={key}
      inputMode={type?undefined:"decimal"} value={values[key]??""} onChange={e=>edit({...values,[key]:e.target.value})}/></label>)}</div>
}
export function numeric(fields:Field[],values:Record<string,string>):Inputs{
  return Object.fromEntries(fields.filter(f=>!f[3]).map(([k])=>{
    const s=values[k]??""
    return [k,/^(?:\d+\.?\d*|\.\d+)$/.test(s)&&Number(s)<=1e12?Number(s):NaN]
  }))
}
const terms:Field[]=[
  ["instance","同规格实例 ID","Instance ID","text"],["months","合同月数","Months"],["hours","每月使用小时","Hours/month"],["rate","按量折后元/小时","On demand CNY/h"],
  ["prepaid","包年包月总价","Subscription total"],["commit","节省计划每月承诺费","Monthly commitment"],["covered","每月实际覆盖小时","Covered hours/month"],
  ["preDate","预付日期","Prepay date","date"],["payDate","按量首个结算日","First usage settlement","date"],["planDate","计划首个结算日","First plan settlement","date"]
]
function Renewal({zh}:Props){
  const [v,edit]=useState<Record<string,string>>({})
  const dates=[v.preDate,v.payDate,v.planDate]
  const rows=quote(numeric(terms,v))
  return <details className="border-t py-3" data-testid="terms"><summary className="cursor-pointer font-medium">{zh?"续订方案与付款计划":"Renewal and payment options"}</summary>
    <p className="my-2">{zh?"同一规格、等量服务月试算。节省计划按月付承诺费，未覆盖小时按量结算。请核对逐时覆盖、地域与提前解约风险。日期按拟付款日填写，年化仅供对照。":"Same workload per month. Monthly commitment plus uncovered hours at on-demand rates. Verify hourly coverage, region and lock-in. Dates are planned."}</p>
    <Fields fields={terms} values={v} edit={edit} zh={zh}/>
    {rows&&dates.every(Boolean)&&v.instance?.trim()?<table className="w-full text-right mt-3 tabular-nums"><caption>{v.instance} · {v.months} {zh?"个月":"months"}</caption>
      <thead><tr>{(zh?["计费","首个付款日","每次付款 × 次数","月成本","全期费用","月省 / 年化（比按量）"]:["Mode","First payment","Cash × count","Monthly","Total","Monthly / annual savings"]).map(k=><th key={k}>{k}</th>)}</tr></thead>
      <tbody>{rows.map((r,i)=><tr key={i}><td>{(zh?["包年包月","按量","节省计划"]:["Subscription","On demand","Savings plan"])[i]}</td>
        <td><details><summary>{dates[i]}</summary>{paymentDates(dates[i],i?Number(v.months):1).map(d=><div key={d}>{d}</div>)}</details></td><td>{money(r.payment)} × {i?v.months:1}</td><td>{money(r.monthly)}</td><td>{money(r.total)}</td><td>{money(r.saving)} / {money(r.annual)}{r.saving>0&&<Track key={JSON.stringify(v)} item={{type:"renewal",priority:"medium",title:(i===0?"包年包月":"节省计划")+" · "+dates[i]+" · "+v.months+"月",description:"报价试算",annual_savings:r.annual,evidence:{instance_id:v.instance}}}/>}</td></tr>)}</tbody></table>:
      <p>{zh?"请填齐报价与日期。期限 1–60 个整月，覆盖小时不超过实际用量，每月最多 744 小时。":"Complete the quote and dates. 1–60 months, covered ≤ usage ≤ 744 h."}</p>}
  </details>
}

export function SavingsLab(props:Props){
  return <section className="rounded-xl border p-4 text-sm space-y-2" data-testid="savings-lab">
    <strong>{props.zh?"降本测算与治理":"Savings and governance"}</strong>
    <Renewal {...props}/>
    <Snapshots {...props}/>
    <Packages {...props}/>
  </section>
}
