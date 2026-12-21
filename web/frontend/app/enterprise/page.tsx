"use client"
import {Brand,ThemeSwitch} from "@/components/layout/identity"
import {Decisions} from "./decisions"
import {Connectors} from "./connectors"
import {Subscriptions} from "./subscriptions"

import { useEffect, useState, type FormEvent } from "react"
import { useAuth } from "@/contexts/auth-context"
import { apiGet, apiPost } from "@/lib/api"
import { Building2, Bell, Sparkles } from "lucide-react"

type Org = {id:string; name:string; account:string; role:string; permissions:string[]}
type Index = {orgs:Org[]; accounts:string[]; admin:boolean; templates:Record<string,string[]>; roles:string[]}
type EventRow = {id:number; actor:string; action:string; detail:string; created:string}
type Overview = {
  start:string; end:string; charges:{product:string; currency:string; amount:number; provider:string}[]
  sync?:{enabled:boolean; last_success:string; last_error:string}
  decision?:{day:string;expected:number;actual:number;delta:number;samples:number}
  delivery?:{channel:string;enabled:boolean;pending:number|null}[]; exports?:string[]; targets?:string[]; cases:{first_actor?:string;levels?:number;risk?:string;amount?:number;origin?:string;owner?:string;due?:string;raised?:number;applied?:number;reverted?:number;proposed?:number|null;prior?:number|null;id:string; title:string; state:string; author:string; reviewer:string; reason:string}[]
  members:{username:string; department:string; role:string}[]
  notifications:EventRow[]; audit:EventRow[]; threshold?:number; matches:{date:string;increase_amount:number}[]
}
const roles:Record<string,string>={owner:"组织管理员",viewer:"查看者",approver:"审批人",analyst:"分析员",operator:"执行人",auditor:"审计员"}
const states:Record<string,string>={pending:"待审批",approved:"待执行",rejected:"已驳回",done:"已登记"}
const panel="rounded-2xl border bg-card p-5 space-y-4 shadow-sm"
const input="min-w-0 max-w-full rounded-lg border px-3 py-2 bg-background"
const button="rounded-lg px-4 py-2 bg-primary text-primary-foreground font-medium disabled:opacity-50"
const number=(n:number)=>Number(n).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2})
function fields(e:FormEvent<HTMLFormElement>){
  e.preventDefault()
  return Object.fromEntries(new FormData(e.currentTarget))
}
function message(e:unknown){
  return e instanceof Error ? e.message.split(" (http")[0] : "请求失败，请重试"
}

export default function Enterprise(){
  const {user,logout}=useAuth()
  const [index,setIndex]=useState<Index>()
  const [selected,select]=useState("")
  const [error,setError]=useState("")
  const [busy,setBusy]=useState(false)
  async function load(){
    try{setIndex(await apiGet<Index>("/enterprise"))}catch(e){setError(message(e))}
  }
  useEffect(()=>{select(new URLSearchParams(location.search).get("org")||"");void load()},[])
  const requested=typeof window!=="undefined"?new URLSearchParams(location.search).get("account"):null
  const bound=index?.orgs.find(o=>requested&&o.account===requested)
  const org=index?.orgs.find(o=>o.id===selected)||bound||index?.orgs[0]
  return <main className="cl-enterprise min-w-[1024px] min-h-screen bg-muted/30 text-sm">
    <header className="border-b bg-card">
      <div className="max-w-6xl mx-auto px-5 py-4 flex items-center flex-wrap gap-4">
        <Brand/><h1 className="text-lg font-semibold">企业工作台</h1>
        {org && <select aria-label="切换组织" className={input} value={org.id} onChange={e=>select(e.target.value)}>
          {index?.orgs.map(o=><option key={o.id} value={o.id}>{o.name}</option>)}
        </select>}
        <span className="ml-auto text-muted-foreground">{user?.username} · {index?.admin?"平台管理员":roles[org?.role||""]}</span>
        {index?.admin && <a href="/" className="text-primary">返回控制台</a>}<ThemeSwitch/><button onClick={logout}>退出</button>
      </div>
    </header>
    <div className="max-w-6xl mx-auto p-5 space-y-5">
      {error && <p role="alert">{error}</p>}
      {index?.admin && <details className="text-muted-foreground"><summary className="cursor-pointer">新建组织</summary>
        <form className="flex flex-wrap gap-3 mt-3" onSubmit={async e=>{
          const data=fields(e)
          setBusy(true);setError("")
          try{const r=await apiPost("/enterprise",data);await load();select(r.id)}
          catch(e){setError(message(e))}finally{setBusy(false)}
        }}>
          <input className={input} name="name" required maxLength={100} placeholder="组织名称"/>
          <select name="account" aria-label="绑定云账号" className={input}><option value="">仅导入账单</option>
            {index.accounts.filter(a=>!index.orgs.some(o=>o.account===a)).map(a=><option key={a}>{a}</option>)}
          </select>
          <button disabled={busy} className={button}>创建组织</button>
        </form></details>}
      {requested&&!bound&&!selected&&index&&<p role="status" className="cl-message">当前账号没有可访问的绑定组织。请核对上方组织后再查询。</p>}
      {org && index ? <Workspace key={org.id} org={org} index={index}/> : <p>{index?"暂无可访问组织，请联系管理员分配权限。":"正在加载组织…"}</p>}
    </div>
  </main>
}

function Workspace({org,index}:{org:Org;index:Index}){
  const {user}=useAuth()
  const [data,setData]=useState<Overview>()
  const [tab,choose]=useState(()=>org.account && typeof window!=="undefined" && [null,org.account].includes(new URLSearchParams(location.search).get("account")) && new URLSearchParams(location.search).get("view")==="ai"?"AI 决策中心":"费用与决策")
  const [provider,pick]=useState("aws")
  const [exportDay,setExportDay]=useState("")
  const [feedback,show]=useState("")
  const [busy,setBusy]=useState(false)
  const [preview,setPreview]=useState<{csv:string;provider:string;created:number;changed:number;unchanged:number;start:string;end:string;delta:Record<string,string>}>()
  const [checks,setChecks]=useState<{checks:{name:string;status:string}[];examples:Record<string,unknown>}>()
  const [channel,setChannel]=useState("wecom")
  const path="/enterprise/"+org.id
  const can=(permission:string)=>org.permissions.includes(permission)
  async function refresh(){
    try{setData(await apiGet<Overview>(path))}catch(e){show(message(e))}
  }
  useEffect(()=>{void refresh()},[path])
  async function post(route:string,body:unknown,form?:HTMLFormElement){
    setBusy(true);show("")
    try{
      const r=await apiPost(route==="/auth/register"?route:path+route,body)
      form?.reset()
      if(route==="/charges")setPreview(undefined)
      show(r.created!=null?"新增 "+r.created+" 条工单":r.rows?"已处理 "+r.rows+" 行":"已保存")
      await refresh()
    }catch(e){show(message(e))}finally{setBusy(false)}
  }
  async function downloadLedger(){
    setBusy(true)
    try{
      const day=exportDay||data?.end
      const rows:unknown[]=[]
      let offset:number|null=0
      while(offset!==null){
        const page:{rows:unknown[];next_offset:number|null}=await apiGet(path+"/charges",{provider,day,offset})
        rows.push(...page.rows)
        offset=page.next_offset
      }
      if(!rows.length){show("所选日期暂无可用明细");return}
      const url=URL.createObjectURL(new Blob([JSON.stringify(rows,null,2)],{type:"application/json"}))
      const a=document.createElement("a")
      a.href=url
      a.download=provider+"-"+day+".json"
      a.click()
      setTimeout(()=>URL.revokeObjectURL(url),1000)
      show("已导出 "+rows.length+" 行")
    }catch(e){show(message(e))}finally{setBusy(false)}
  }
  const tabs=["费用与决策","治理与审批","通知中心"]
  if(org.account)tabs.splice(1,0,"AI 决策中心")
  if(can("manage"))tabs.push("组织成员")
  if(can("audit"))tabs.push("审计与集成")
  if(!data)return <p>{feedback||"加载工作台…"}</p>
  const totals:Record<string,number>={}
  data.charges.forEach(c=>{totals[c.currency]=(totals[c.currency]||0)+Number(c.amount)})
  const model=data.decision
  return <>
    <div className="flex gap-3 flex-wrap items-center">
      <details className="relative"><summary className="text-primary">{roles[org.role]||"当前角色"} · 查看权限</summary>
        <div className="absolute top-full mt-2 z-30 p-4 cl-panel w-64 space-y-2">{Object.entries({import:"账单导入",submit:"提交治理",approve:"审批",execute:"执行",manage:"成员管理",audit:"审计",events:"事件记录"}).map(([k,v])=><div key={k} className="flex justify-between">{v}<span className={can(k)?"text-[var(--success)]":"text-muted-foreground"}>{can(k)?"已授权":"未授权"}</span></div>)}</div>
      </details>
      <span className="text-muted-foreground">{data.start} 至 {data.end} · {org.account||"导入账单"}</span>
      <button className="ml-auto flex gap-2 items-center" onClick={()=>choose("通知中心")}><Bell size={16}/>{data.notifications.length} 条未读</button>
      <button className="text-primary" disabled={busy} onClick={()=>refresh()}>刷新</button>
    </div>
    <nav className="flex gap-x-6 flex-wrap border-b">{tabs.map(t=><button key={t} aria-pressed={tab===t} onClick={()=>{choose(t);pick("aws");show("");setPreview(undefined);setChecks(undefined)}}
      className={"py-3 border-b-2 "+(tab===t?"text-primary border-primary font-semibold":"border-transparent text-muted-foreground")}>{t}</button>)}</nav>
    {feedback && <p role="status" className="rounded-lg bg-muted p-3">{feedback}</p>}
    <fieldset disabled={busy} className="min-w-0 space-y-5">
    {tab==="AI 决策中心" && <Decisions path={path} audit={can("audit")}/>}
    {tab==="费用与决策" && <>
      <div className="grid gap-4 md:grid-cols-3">
        <div className={panel}><h2>近 30 天费用 · 按币种</h2>
          {Object.entries(totals).map(([c,n])=><p className="text-2xl font-semibold tabular-nums" key={c}>{c} {number(n)}</p>)}
          {!data.charges.length && <p>暂无账单</p>}
          <p className="text-muted-foreground">各云采用原账单金额，未折算汇率。</p>
        </div>
        <div className={panel+" md:col-span-2"}><h2 className="flex gap-2 items-center font-semibold"><Sparkles size={17}/>AI 辅助决策 · 阿里云人民币账单</h2>
          {model ? <>
            <div className="flex gap-6 flex-wrap tabular-nums">{[["预期",model.expected],["实际",model.actual],["偏差",model.delta]].map(([k,v])=><p key={k}>{k}<br/><b className="text-lg">¥{number(Number(v))}</b></p>)}</div>
            <p>{model.day} · {model.delta>0?"费用高于预期，优先核对订购、续费和用量变化。":"费用未高于预期，建议保持观察。"}
              {index.admin && org.account && <a className="text-primary" href={`/a/${encodeURIComponent(org.account)}/cost/attribution?day=${model.day}`}> 查看归因</a>}</p>
            <p className="text-xs text-muted-foreground">本地极端随机树用 {model.samples} 个历史样本估算，未使用目标日金额训练。单次采购会放大偏差。</p>
            {can("submit") && <button className={button} onClick={()=>post("/cases",{text:model.day+" 费用偏差 ¥"+number(model.delta)+"，核查订购、续费与用量"})}>提交核查申请</button>}
          </> : <p>需要至少 29 个连续已核对日，且包含昨天。</p>}
        </div>
      </div>
      {can("import") && <details className={panel}><summary className="cursor-pointer font-semibold">导入多云账单</summary>
        {data.exports?.map(source=><button key={source} className={button} onClick={()=>post("/sync/"+source,{})}>立即同步 {source.toUpperCase()}</button>)}
        <select aria-label="云服务商" className={input} value={provider} onChange={e=>{pick(e.target.value);setPreview(undefined)}}>{Object.keys(index.templates).filter(k=>k!=="aliyun"||!org.account).map(k=><option key={k} value={k}>{k.toUpperCase()}</option>)}</select>
        <p className="break-words text-muted-foreground">UTF-8 CSV，最多 5000 行，日期使用 YYYY-MM-DD。相同云账号和行标识重复导入会更新原记录。请为没有 LineId 的来源提供稳定行号。</p>
        <a className="text-primary" download={provider+".csv"} href={"data:text/csv;charset=utf-8,"+encodeURIComponent(index.templates[provider].join(",")+"\n")}>下载列模板</a>
        <input className="block max-w-full" type="file" accept=".csv" onChange={async e=>{
          const file=e.target.files?.[0];e.target.value=""
          setPreview(undefined)
          if(!file)return
          if(file.size>3000000){show("文件超过 3 MB");return}
          setBusy(true);show("")
          try{
            const csv=await file.text()
            const result=await apiPost(path+"/charges/preview",{provider,csv})
            setPreview({...result,provider,csv})
          }catch(err){show(message(err))}finally{setBusy(false)}
        }}/>
        {preview&&preview.provider===provider&&<section className="rounded-xl bg-muted p-4 space-y-3">
          <h3 className="font-semibold">导入预览 · {provider.toUpperCase()} · {preview.start} 至 {preview.end}</h3>
          <p>新增 {preview.created} 行 · 更新 {preview.changed} 行 · 不变 {preview.unchanged} 行</p>
          {Object.entries(preview.delta).map(([currency,amount])=><p key={currency}>净变化 {currency} {amount}</p>)}
          <p>预览按当前账单计算。已有行会按文件内容更新，未列出的行保留。</p>
          <button className={button} disabled={!preview.created&&!preview.changed} onClick={()=>post("/charges",{provider,csv:preview.csv})}>确认导入</button>
          <button className="ml-4" onClick={()=>setPreview(undefined)}>取消导入</button>
        </section>}
      </details>}
      <section className={panel}><h2 className="font-semibold">费用构成</h2>
        {data.charges.map((c,i)=><div className="grid grid-cols-[minmax(0,1fr)_auto] sm:grid-cols-[5rem_minmax(0,1fr)_auto] gap-3 border-t pt-3" key={i}>
          <span className="text-muted-foreground col-span-2 sm:col-span-1">{c.provider.toUpperCase()}</span><span className="break-all">{c.product}</span><b className="tabular-nums">{c.currency} {number(c.amount)}</b>
        </div>)}
      </section>
    </>}
    {tab==="治理与审批" && <>
      {org.account && can("manage") && <section className={panel}><h2 className="font-semibold">自动治理 · 异常转工单</h2>
        <p className="text-muted-foreground">{data.sync?.enabled?"最近成功同步 "+(data.sync.last_success||"待首次同步"):"尚未启用日同步，当前只能手动运行"} {data.sync?.last_error?" · 等待同步重试":""}</p>
        <p>每日同步后检查最近 30 天未解决的异常。达到指定增量时每天最多生成一张待审批工单。不会变更云资源。</p>
        <form className="flex gap-3 flex-wrap" onSubmit={e=>post("/rule",fields(e))}>
          <input key={data.threshold} className={input} required type="number" min="0.01" step="0.01" name="threshold" defaultValue={data.threshold||""} placeholder="高于基线的金额（元）"/>
          <button className={button}>提交启用审批</button>
          {data.threshold && <><button type="button" onClick={()=>post("/run",{})}>立即运行 · 命中 {data.matches.length} 天</button>
            <button type="button" onClick={()=>post("/rule",{threshold:null})}>申请暂停规则</button></>}
        </form>
      </section>}
      {!!data.targets?.length && can("manage") && <section className={panel}>
        <h2>阿里云 ECS · 复核标签</h2>
        <p>仅允许变更本组织的复核标签。审批并分派后，执行人确认时将调用云接口。</p>
        <form className="flex gap-2" onSubmit={e=>post("/marker",fields(e))}>
          <select aria-label="白名单实例" name="target">{data.targets.map(t=><option key={t}>{t}</option>)}</select>
          <select aria-label="标签操作" name="action"><option value="add">添加标签</option><option value="remove">移除标签</option></select>
          <button className={button}>申请标签变更</button>
        </form>
      </section>}
      {can("submit") && <form className="flex flex-wrap gap-2" onSubmit={e=>post("/cases",fields(e),e.currentTarget)}>
        <input className={input+" flex-1"} name="text" required maxLength={300} placeholder="申请内容、范围和预期效果"/>
        <input className={input} type="number" step=".01" name="amount" required min="0" placeholder="影响金额（元）"/>
        <select className={input} name="risk"><option value="normal">普通（万元起双审）</option><option value="high">高风险（双审）</option></select><button className={button}>提交审批</button>
      </form>}
      {!data.cases.length && <p>暂无治理工单</p>}
      {data.cases.map(c=>{
        const review=(!c.first_actor||(can("manage")&&c.first_actor!==user?.username))&&c.state==="pending"&&can("approve")&&c.author!==user?.username&&c.owner!==user?.username
        const marker=c.origin?.startsWith("ecs:")
        const done=!!c.owner&&c.state==="approved"&&can("execute")&&c.reviewer!==user?.username&&(!c.owner||c.owner===user?.username)
        return <article key={c.id} className={panel}><p className="font-semibold break-words">{states[c.state]} · {c.title}</p>
          <p className="text-muted-foreground">申请人 {c.author} · 审批人 {c.reviewer||"待分配"} · {c.reason||"等待处理"}</p>
          {c.levels&&<p>影响金额 ¥{number(Number(c.amount))} · {c.risk==="high"?"高风险":"普通"} · {c.levels===2?"双审，初审 "+(c.first_actor||"待处理")+"，管理员终审":"单级审批"}</p>}
          {c.owner&&<p>负责人 {c.owner} · 截止 {c.due} {c.raised?"· 已升级":""}</p>}
          {can("manage")&&data.members.some(m=>["owner","operator"].includes(m.role))&&["pending","approved"].includes(c.state)&&<form className="flex gap-2" onSubmit={e=>post("/assign/"+c.id,fields(e))}>
            <select aria-label="工单负责人" className={input} name="owner" required defaultValue={c.owner||""}><option value="">选择执行人</option>
            {data.members.filter(m=>["operator","owner"].includes(m.role)&&m.username!==c.reviewer&&m.username!==c.first_actor).map(m=><option key={m.username}>{m.username}</option>)}</select>
            <input className={input} required type="date" aria-label="截止日期" name="due" defaultValue={c.due}/><button className={button}>分派</button>
          </form>}
          {c.reverted?<p>规则已回滚</p>:can("manage")&&!!c.applied&&<button className={button} onClick={()=>confirm("恢复申请时的规则？")&&post("/rollback/"+c.id,{})}>回滚规则</button>}
          {(review||done)&&<form className="flex flex-wrap gap-2" onSubmit={e=>{e.preventDefault();if(!marker||!done||confirm("将在云端执行："+c.title))post("/cases/"+c.id,fields(e))}}>
            <input className={input+" flex-1"} name="text" required maxLength={300} placeholder={done?(c.prior!=null||c.proposed!=null?"填写执行说明，提交后自动应用规则":"登记实际执行结果"):"审批意见"}/>
            <select className={input} name="state">{done?<option value="done">{marker?"执行云端标签变更":c.prior!=null||c.proposed!=null?"执行规则":"已执行"}</option>:<><option value="approved">通过</option><option value="rejected">驳回</option></>}</select>
            <button className={button}>确认提交</button>
          </form>}
        </article>
      })}
    </>}
    {tab==="组织成员" && <>
      {index.admin && <details className={panel}><summary className="cursor-pointer">注册普通登录用户</summary>
        <form className="flex flex-wrap gap-3" onSubmit={e=>post("/auth/register",fields(e),e.currentTarget)}>
          <input name="username" required className={input} placeholder="登录名"/><input name="password" autoComplete="new-password" type="password" minLength={12} required className={input} placeholder="初始密码，至少 12 位"/><button className={button}>注册</button>
        </form></details>}
      <section className={panel}>
        <form className="flex gap-2 flex-wrap" onSubmit={e=>post("/members",fields(e),e.currentTarget)}>
          <input className={input} required name="username" placeholder="已注册的普通用户"/><input className={input} required name="department" placeholder="所属部门"/>
          <select name="role" className={input}>{index.roles.map(r=><option key={r} value={r}>{roles[r]}</option>)}</select><button className={button}>分配或更新权限</button>
        </form>
        <p className="text-muted-foreground">查看者可读账单和工单。分析员可导入和申请，审批人可审核，执行人可登记结果，审计员可拉取事件。组织管理员拥有以上权限。</p>
        {data.members.map(m=><div className="flex flex-wrap break-all gap-4 border-t pt-3" key={m.username}>{m.username} · {m.department} · {roles[m.role]}
          {m.username!==user?.username && <button className="ml-auto text-destructive" onClick={()=>{if(confirm("确定移除该成员的组织访问权限？"))post("/members",{...m,role:"remove"})}}>移除</button>}
        </div>)}
      </section>
    </>}
    {tab==="审计与集成" && can("events") && <section className={panel}>
      <Connectors path={path} manage={can("manage")}/>
      <h2 className="font-semibold">通知投递</h2>
      <button className={button} onClick={async()=>{
        setBusy(true);show("");setChecks(undefined)
        try{setChecks(await apiGet(path+"/integrations/check"))}catch(err){show(message(err))}finally{setBusy(false)}
      }}>检查集成配置</button>
      {checks&&<div className="space-y-3">
        <p>仅检查本地配置格式，不连接外部服务。以下为模拟通知。</p>
        <div className="grid grid-cols-3 gap-2">{checks.checks.map(c=><p className="bg-muted p-3 rounded-lg" key={c.name}>{c.name.toUpperCase()} · {c.status}</p>)}</div>
        <select aria-label="通知预览" className={input} value={channel} onChange={e=>setChannel(e.target.value)}>{Object.keys(checks.examples).map(k=><option key={k} value={k}>{k.toUpperCase()}</option>)}</select>
        <pre className="bg-muted p-3 whitespace-pre-wrap break-words">{JSON.stringify(checks.examples[channel],null,2)}</pre>
      </div>}
      {data.delivery?.length?data.delivery.map(d=><p key={d.channel}>{d.channel} · {d.enabled?"已启用":"已停用"} · {d.pending==null?"尚未初始化":"待发送 "+d.pending+" 条"}</p>):<p>仅站内通知，未配置外发渠道。</p>}
      <h2 className="font-semibold">统一账单明细 · JSON</h2>
      <div className="flex flex-wrap gap-3">
        <select aria-label="导出云服务商" className={input} value={provider} onChange={e=>pick(e.target.value)}>
          {Object.keys(index.templates).map(k=><option key={k} value={k}>{k.toUpperCase()}</option>)}
        </select>
        <input type="date" aria-label="明细日期" value={exportDay||data.end} max={data.end} onChange={e=>setExportDay(e.target.value)} className={input}/>
        <button className={button} onClick={downloadLedger}>下载明细</button>
      </div>
      <code className="block break-all">GET /api{path}/charges?day={exportDay||data.end}&amp;provider={provider}&amp;offset=0</code>
    </section>}
    {tab==="通知中心"&&can("manage")&&<Subscriptions path={path}/>}
    {(tab==="通知中心"||tab==="审计与集成") && <section className={panel}>
      {tab==="通知中心" ? data.notifications.length?<button className={button} onClick={()=>post("/read/"+data.notifications[data.notifications.length-1].id,{})}>本页标为已读</button>:<p>暂无未读通知</p>:
        <><h2>最近 100 条组织事件</h2>{can("events")&&<p className="break-all">系统集成使用已认证的 GET /api{path}/events?after=0，每次最多 100 条，下一次传入最后一条 id。</p>}</>}
      {(tab==="通知中心"?data.notifications:data.audit).map(row=><div key={row.id} className="border-t pt-3 break-words">
        <p className="text-muted-foreground">{row.created} · {row.actor} {row.action}</p>{row.detail}
      </div>)}
    </section>}
    </fieldset>
  </>
}
