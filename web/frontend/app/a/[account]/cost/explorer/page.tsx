"use client"

import {useState,useEffect,useMemo} from "react"
import {useAccount} from "@/contexts/account-context"
import {useLocale} from "@/contexts/locale-context"
import {DashboardLayout} from "@/components/layout/dashboard-layout"
import {CostLinks} from "@/components/savings/follow-up"
import {apiGet} from "@/lib/api"
import {Download,ArrowUpRight} from "lucide-react"

type Amounts={charged:number;accrued:number;base:number;base_accrued:number}
type Report=Amounts & {
  start:string;end:string;prior:string;prior_end:string;rows:(Amounts & {name:string})[]
  gaps:string[];previous_gaps:string[];unknown:number;carried:number;reference:number|null
  lines:number;source:{gross:number|null;discount:number|null;paid:number|null;difference?:number}
  quality:{first:string;latest:string;verified:number;checked:string;mismatches:string[];schedule?:{last_error:string}}
}
const dimensions=[
  ["product_name","产品","Product"],["region","地域","Region"],["instance_id","实例","Instance"],
  ["subscription_type","计费方式","Billing type"],["resource_group","资源组","Resource group"],
  ["cost_unit","财务单元","Cost unit"],["tag","标签组合","Tag set"],["project","项目","Project"],["department","部门","Department"],["day","日","Day"],["week","周","Week"],
  ["month","月","Month"],["quarter","季","Quarter"],["year","年","Year"]
]
const money=(n:number)=>Number(n).toLocaleString("zh-CN",{style:"currency",currency:"CNY"})
const input="rounded-lg bg-background border p-2 min-w-0 w-full text-sm"
const dateOffset=(d:string,n:number)=>new Date(Date.parse(d)+n*86400000).toISOString().slice(0,10)

export default function Explorer(){
  const {currentAccount}=useAccount()
  return <DashboardLayout><CostLinks/>{currentAccount && <ReportView key={currentAccount} account={currentAccount}/>}</DashboardLayout>
}

function ReportView({account}:{account:string}){
  const zh=useLocale().locale==="zh"
  const [params,setParams]=useState({dimension:"product_name",search:"",start:"",end:"",prior:""})
  useEffect(()=>{
    const query=new URLSearchParams(location.search)
    const dimension=query.get("dimension")
    const end=query.get("end")
    if(query.get("basis")==="billed")toggle(false)
    if(end&&/^\d{4}-\d{2}-\d{2}$/.test(end)){
      const start=end.slice(0,8)+"01"
      const prior=dateOffset(start,-1).slice(0,8)+"01"
      setParams(v=>({...v,start,end,prior:Number(end.slice(-2))<=Number(dateOffset(start,-1).slice(-2))?prior:""}))
    }
    if(dimension==="project"||dimension==="department")setParams(v=>({...v,dimension}))
  },[])
  const [report,setReport]=useState<Report>()
  const [error,setError]=useState(false)
  const [accrue,toggle]=useState(true)
  const [limit,more]=useState(30)
  useEffect(()=>{
    let active=true
    setReport(undefined);setError(false);more(30)
    const query=Object.fromEntries(Object.entries(params).filter(([,v])=>v))
    apiGet("/cost/explore",{account,...query}).then(r=>{
      if(active && Array.isArray(r?.data?.rows))setReport(r.data)
      else if(active)setError(true)
    }).catch(()=>{if(active)setError(true)})
    return ()=>{active=false}
  },[params,account])
  const temporal=dimensions.slice(9).some(([k])=>k===params.dimension)
  const gap=!!report && !!(report.gaps.length||report.previous_gaps.length)
  const rows=useMemo(()=>{
    const list=report?.rows.map(r=>({...r,delta:accrue?r.accrued-r.base_accrued:r.charged-r.base}))||[]
    return temporal?list:list.sort((a,b)=>b.delta-a.delta)
  },[report,accrue,temporal])
  const label=dimensions.find(([key])=>key===params.dimension)?.[zh?1:2]
  const max=Math.max(1,...rows.flatMap(r=>[Math.abs(r.accrued),Math.abs(r.charged)]))
  function download(){
    if(!report)return
    const escape=(v:string)=>'"'+v.replace(/^[\s]*[=+@-]/,"'$&").replaceAll('"','""')+'"'
    const body=rows.map(r=>[escape(r.name),report.start,report.end,r.charged,r.accrued,report.prior,report.prior_end,r.base,r.base_accrued].join(","))
    const url=URL.createObjectURL(new Blob(["\ufeff"+["dimension,start,end,pretax_CNY,estimated_accrual_CNY,prior_start,prior_end,prior_pretax_CNY,prior_accrual_CNY",...body].join("\r\n")],{type:"text/csv;charset=utf-8"}))
    const a=document.createElement("a");a.href=url;a.download=params.dimension+"-"+report.end+".csv";a.click()
    setTimeout(()=>URL.revokeObjectURL(url),1000)
  }
  return <div className="mx-auto max-w-[1400px] p-4 sm:p-7 space-y-5 text-sm">
    <header className="flex flex-wrap gap-4 justify-between items-center">
      <div><h1 className="text-2xl font-bold">{zh?"成本透视":"Cost explorer"}</h1>
        <p className="text-muted-foreground mt-1">{account} · {zh?"已核对的人民币税前账单":"Verified CNY pretax bills"}</p></div>
      <button onClick={download} disabled={!report||!rows.length||gap||Math.abs(report.source.difference||0)>0.005} className="border rounded-lg px-3 py-2 inline-flex gap-2 disabled:opacity-40"><Download size={16}/>{zh?"导出对比 CSV":"Export CSV"}</button>
    </header>
    <form key={report?.start+":"+report?.end+params.dimension} className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3 items-end rounded-xl border p-4" onSubmit={e=>{
      e.preventDefault()
      const form=new FormData(e.currentTarget)
      const start=String(form.get("start")),end=String(form.get("end"))
      const prior=String(form.get("prior"))
      setParams({start,end,prior,search:String(form.get("search")).trim(),dimension:String(form.get("dimension"))})
    }}>
      <label>{zh?"起始日":"From"}<input type="date" className={input} name="start" required defaultValue={report?.start||params.start}/></label>
      <label>{zh?"截止日":"Through"}<input type="date" className={input} name="end" required defaultValue={report?.end||params.end}/></label>
      <label>{zh?"对比起始日":"Compare from"}<input type="date" className={input} name="prior" defaultValue={params.prior}/></label>
      <label>{zh?"分组":"Group by"}<select name="dimension" className={input} defaultValue={params.dimension}>{dimensions.map(([k,cn,en])=><option key={k} value={k}>{zh?cn:en}</option>)}</select></label>
      <label>{zh?"筛选":"Search"}<input name="search" className={input} defaultValue={params.search} placeholder={zh?"产品、实例、标签…":"Product, instance…"}/></label>
      <button className="bg-primary text-primary-foreground rounded-lg p-2" type="submit">{zh?"应用筛选":"Apply"}</button>
    </form>
    {error && <p role="alert">{zh?"查询失败。请检查账号、日期及网络。每期最多 366 天，对比期须早于本期。":"Check the account, dates and connection. Limit 366 days; comparison must precede the selected period."}</p>}
    {!report && !error && <p role="status">{zh?"正在核对明细…":"Reconciling…"}</p>}
    {report && <>
      <div className="flex gap-2 items-center flex-wrap text-muted-foreground">
        {temporal && <span>{zh?"按区间内相同日序对齐":"Aligned by day offset"}</span>}
        <span>{report.start} — {report.end} · {zh?"对比":"vs"} {report.prior} — {report.prior_end}</span>
        {[7,30,90].map(n=><button key={n} className="px-2 py-1 border rounded" disabled={!report.quality.latest}
          onClick={()=>setParams({...params,start:dateOffset(report.quality.latest,1-n),end:report.quality.latest,prior:""})}>{zh?"近 "+n+" 天":n+" days"}</button>)}
        <button className="text-primary" onClick={()=>setParams({start:"",end:"",prior:"",dimension:"product_name",search:""})}>{zh?"重置":"Reset"}</button>
      </div>
      {gap && <p role="alert" className="rounded-lg bg-amber-500/10 p-3">{zh?"账单不全，以下仅含已核对记录，暂停比较及导出。缺失天数（本期 / 对比期）":"Partial data. Comparison and export disabled. Missing days (current / prior)"} {report.gaps.length} / {report.previous_gaps.length}</p>}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[[zh?"本期入账":"Billed",report.charged],[zh?"估算摊销":"Est. accrual",report.accrued],[zh?"其中前期转入":"Carried in",report.carried],[zh?"较对比期变化":"Change",accrue?report.accrued-report.base_accrued:report.charged-report.base]].map(([k,v],i)=>
          <div className="border rounded-xl bg-card p-4" key={k}><span className="text-muted-foreground">{k}</span>
            <p className="text-2xl font-semibold mt-2 tabular-nums">{(gap&&i===3)||!rows.length?"—":money(Number(v))}</p></div>)}
      </div>
      <div className="text-muted-foreground flex flex-wrap gap-x-5 gap-y-1">
        <span>{zh?"本期入账明细":"Billed lines"} {report.lines}</span>
        <span>{zh?"税前原价":"Pretax gross"} {report.source.gross==null?"—":money(report.source.gross)}</span>
        <span>{zh?"账单折扣":"Invoice discount"} {report.source.discount==null?"—":money(report.source.discount)}</span>
        <span>{zh?"实付":"Payment"} {report.source.paid==null?(zh?"原始账单未提供":"Unavailable"):money(report.source.paid)}</span>
      </div>
      {Math.abs(report.source.difference||0)>0.005 && <p role="alert" className="text-amber-600">{zh?"入账与原始记录存在差异，请检查账单":"Mismatch with raw charges"}</p>}
      <p className="text-muted-foreground leading-relaxed">{zh?"优先按匹配订单的服务起止日期摊销，缺少订单时从入账日起估算。按量、退款和未知期限费用在入账日计入。仅含可用历史，未包含历史起点前的订购。期限不明笔数":"Matched orders use service dates. Otherwise estimates start on billing date. Usage, refunds and unknown terms booked as billed. Earlier purchases excluded. Unknown terms"} {report.unknown}</p>
      <section className="rounded-xl border overflow-hidden">
        <div className="flex gap-2 flex-wrap p-4 items-center">
          <strong className="mr-auto">{label} · {rows.length}</strong>
          {[(zh?"按入账比较":"Compare billed"),(zh?"按摊销比较":"Compare accrual")].map((v,i)=><button key={v} aria-pressed={accrue===!!i} className={"px-3 py-2 rounded-lg "+(accrue===!!i?"bg-primary text-primary-foreground":"bg-muted")} onClick={()=>toggle(!!i)}>{v}</button>)}
        </div>
        <div className="overflow-x-auto"><table className="w-full tabular-nums whitespace-nowrap text-right">
          <thead className="bg-muted/60 text-muted-foreground"><tr>{(zh?[label,"入账","估算摊销","对比期","增减"]: [label,"Billed","Accrued","Prior","Change"]).map((k,i)=><th key={k} className={"p-3 "+(!i?"text-left":"")}>{k}</th>)}</tr></thead>
          <tbody>{rows.slice(0,limit).map(r=><tr key={r.name} className="border-t hover:bg-muted/30">
            <td className="text-left p-3 max-w-96 break-all whitespace-normal">{r.name}
              {params.dimension==="day" && <a className="text-primary inline-flex ml-2" aria-label={zh?"当天归因":"Daily drivers"} href={`/a/${encodeURIComponent(account)}/cost/attribution?day=${r.name}`}><ArrowUpRight size={15}/></a>}</td>
            {[r.charged,r.accrued].map((v,i)=><td key={i} className="p-3">{money(v)}<div className={"rounded h-1 mt-1 ml-auto "+(i?"bg-teal-500":"bg-blue-500")} style={{width:100*Math.abs(v)/max+"%"}}/></td>)}
            <td className="p-3">{gap?"—":money(accrue?r.base_accrued:r.base)}</td>
            <td className={"p-3 "+(r.delta>0?"text-amber-600":"text-teal-600")}>{gap?"—":money(r.delta)}</td>
          </tr>)}</tbody>
        </table></div>
        {!rows.length && <p className="p-5">{zh?"没有匹配的明细":"No matching items"}</p>}
        {limit<rows.length && <button className="text-primary w-full py-3" onClick={()=>more(n=>n+50)}>{zh?"显示更多":"More"}</button>}
      </section>
      <details className="rounded-xl border p-4 space-y-2" open={gap||!!report.quality.mismatches.length}>
        <summary className="cursor-pointer">{zh?"数据质量":"Data quality"} · {report.quality.first||"—"} — {report.quality.latest||"—"} · {report.quality.verified} {zh?"个已核对日":"verified days"}</summary>
        <p>{zh?"最近检查":"Checked"} {report.quality.checked?.replace("T"," ")||"—"} · {zh?"异常日":"Failed days"} {report.quality.mismatches.length} {report.quality.schedule?.last_error}</p>
        <p>{zh?"入账与原始明细金额差额":"Raw charge difference"} {report.source.difference==null?"—":money(report.source.difference)}</p>
        <p>{zh?"汇总与账单差额":"Reconciliation difference"} {report.reference==null||gap?"—":money(report.charged-report.reference)}</p>
        {gap && <p className="break-words">{[...report.gaps,...report.previous_gaps].join(", ")}</p>}
      </details>
    </>}
  </div>
}
