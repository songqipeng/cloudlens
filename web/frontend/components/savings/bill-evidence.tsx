"use client"

import {useState} from "react"
import {apiGet} from "@/lib/api"

type Evidence={
  reason?:string;mode?:"subscription"|"daily"|"accrued";prior?:string;order_day?:string;start?:string;end?:string
  old_spec?:string;new_spec?:string;region?:string;records?:number;baseline?:number;actual?:number;net?:number
}

const reasons:Record<string,[string,string]>={
  bucket:["OSS 费用无法按桶唯一匹配，请人工核对","Bucket cost not uniquely attributable"],
  manual:["任务缺少实例 ID 或执行日期","Missing instance or execution date"],
  overlap:["同一实例在核验期内还有其他操作，请合并核算","Other actions on the instance require joint review"],
  intermediate:["执行后另有规格、地域、计费方式变化或退款","Intermediate changes or refunds require review"],
  waiting:["尚未达到完整对比周期","Waiting for a complete comparison period"],
  missing:["缺少执行前或所选月份的实例账单","Missing pre-action or selected month bills"],
  mixed:["同日或同月有多笔订购、退款或调整","Multiple orders or adjustments"],
  term:["前后并非两笔单月订购，无法直接比较","Orders are not both one-month subscriptions"],
  stale:["执行前的单月订单距执行日超过 45 天","Prior order more than 45 days before action"],
  coverage:["日费用有缺口、重复或服务期未核实","Missing or duplicate daily charges"],
  hours:["存在非全天运行或其他计费方式","Partial-day usage or mixed billing modes"],
  adjustment:["存在退款、缺失金额、分项或非人民币账单","Refund, missing amount, itemized or non-CNY charges"],
  region:["地域缺失或发生变化","Region missing or changed"],
  shape:["规格缺失、冲突或期间发生多次变化","Missing, conflicting or unstable specifications"],
  unverified:["部分日期尚未完成账单同步核对","Daily bill verification incomplete"]
}
const amount=(v?:number)=>"¥"+Number(v).toFixed(2)

export function BillEvidence({account,taskId,month,zh,disabled}:{
  account:string;taskId:string;month:string;zh:boolean;disabled:boolean
}){
  const [data,setData]=useState<Evidence>()
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState(false)
  async function check(){
    setBusy(true)
    setError(false)
    setData(undefined)
    try{
      const result=await apiGet<{data:Evidence}>("/optimization/tasks/"+encodeURIComponent(taskId)+"/verification",
        {account,month},{retries:1})
      setData(result.data)
    }catch{setError(true)}finally{setBusy(false)}
  }
  const period=data?.mode==="subscription"?data.order_day:data?.start+" – "+data?.end
  const basis=data?.mode==="subscription"?(zh?"单月订购整单":"Monthly orders"):
    (zh?"执行前 7 天日均 × "+data?.records+" 个完整日":"Prior 7-day average × "+data?.records+" full days")
  const source=data?.mode==="accrued"?
    [zh?"摊销差额，需核对业务量":"Accrual difference, verify workload",basis,data.prior+" → "+period].join(" · "):
    [basis,data?.prior+" → "+period,data?.region,data?.old_spec+" → "+data?.new_spec].join(" · ")
  return <div className="rounded-md border bg-muted/30 p-3 space-y-2">
    <button type="button" disabled={busy||disabled} onClick={check} className="text-primary font-medium disabled:opacity-50">
      {busy?"…":zh?"自动核验实例账单":"Check instance bills"}
    </button>
    {error&&<p role="alert">{zh?"账单读取失败，请重试":"Could not read bills. Retry."}</p>}
    {data?.reason&&<p role="status" className="text-amber-600">{zh?"需人工核验 · ":"Manual review · "}{reasons[data.reason]?.[zh?0:1]??data.reason}</p>}
    {data?.reason&&data.start&&<p className="text-xs text-muted-foreground">
      {data.start} – {data.end} · {data.records} {zh?"条账单":"records"}
      {data.old_spec&&data.new_spec&&<> · {data.old_spec} → {data.new_spec}</>}
    </p>}
    {data?.mode&&<>
      <p>{source}</p>
      <div className="flex gap-4 flex-wrap items-center tabular-nums">
        <span>{zh?"基准":"Baseline"} {amount(data.baseline)}</span>
        <span>{zh?"实际":"Actual"} {amount(data.actual)}</span>
        <strong className={Number(data.net)<0?"text-amber-600":"text-emerald-600"}>{zh?"差额":"Change"} {amount(data.net)}</strong>
        <button type="button" className="text-primary border rounded-md px-3 py-1" disabled={disabled} onClick={e=>{
          const form=e.currentTarget.form
          if(!form)return
          for(const [name,value] of Object.entries({baseline:data.baseline,actual:data.actual,evidence:source})){
            const input=form.elements.namedItem(name)
            if(input instanceof HTMLInputElement)input.value=String(value)
          }
        }}>{zh?"填入核验表":"Use values"}</button>
      </div>
      <p className="text-xs text-muted-foreground">{zh?"仅供核对。整单可能含磁盘、网络及折扣变化，确认用量与业务范围可比后再保存。":"Check usage, disks, network and discounts before confirming."}</p>
    </>}
  </div>
}
