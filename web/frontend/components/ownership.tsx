import {useEffect,useState} from "react"
import {apiGet,apiPost,apiDelete} from "@/lib/api"
import {useLocale} from "@/contexts/locale-context"

const endpoint="/cost-allocation/ownership"
const blank={project:"",department:"",percent:100}
type Rule={id:string;field_name:string;source_value:string;targets:typeof blank[]}
const input="border rounded-md p-2 min-w-0 bg-background"
export function Ownership({account}:{account:string}){
  const zh=useLocale().locale==="zh"
  const fields:Record<string,string>={instance_id:zh?"实例":"Instance",resource_group:zh?"资源组":"Resource group",cost_unit:zh?"财务单元":"Cost unit",product_name:zh?"产品":"Product"}
  const [rules,setRules]=useState<Rule[]>()
  const [targets,set]=useState([blank])
  const [busy,lock]=useState(false)
  const [error,fail]=useState(false)
  const [revision,reload]=useState(0)
  useEffect(()=>{
    let active=true
    fail(false)
    apiGet(endpoint,{account}).then(r=>{if(active)setRules(r.data)}).catch(()=>{if(active)fail(true)})
    return ()=>{active=false}
  },[account,revision])
  async function save(form?:HTMLFormElement,id?:string){
    lock(true)
    try{
      if(form){
        await apiPost(endpoint,{...Object.fromEntries(new FormData(form)),targets},{account})
        form.reset()
        set([blank])
      }else await apiDelete(endpoint+"/"+id,{account})
      reload(n=>n+1)
    }catch{fail(true)}finally{lock(false)}
  }
  const total=targets.reduce((n,t)=>n+t.percent,0)
  return <section className="border rounded-xl p-4 space-y-3 text-sm">
    <h3 className="font-semibold text-lg">{zh?"项目与部门分摊":"Project and department splits"}</h3>
    <p className="text-muted-foreground">{zh?"按实例、资源组、财务单元、产品依次精确匹配，首条命中生效。当前规则适用于全部历史和对比期，未命中归入未分配。":"Exact match in priority order: instance, resource group, cost unit, product. Current rules apply to both periods and all history. Unmatched costs remain unassigned."}</p>
    <form className="space-y-2" onSubmit={e=>{e.preventDefault();save(e.currentTarget)}}>
      <div className="flex gap-2">
        <select className={input} name="field_name" aria-label={zh?"匹配字段":"Field"}>{Object.entries(fields).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
        <input className={input+" flex-1"} name="source_value" required maxLength={255} placeholder={zh?"账单字段原值":"Exact bill value"}/>
      </div>
      {targets.map((t,i)=><div key={i} className="grid grid-cols-2 sm:grid-cols-[1fr_1fr_6rem_auto] gap-2">
        {(["project","department","percent"] as const).map((k,j)=>{
          const label=(zh?["项目","部门","比例 %"]:["Project","Department","Share %"])[j]
          return <input key={k} className={input} required type={j===2?"number":"text"} min={1} max={100} maxLength={100} placeholder={label} aria-label={label} value={t[k]} onChange={e=>set(targets.map((v,n)=>n===i?{...v,[k]:j===2?Number(e.target.value):e.target.value}:v))}/>
        })}
        <button type="button" disabled={targets.length===1} onClick={()=>set(targets.filter((_,n)=>n!==i))}>{zh?"移除":"Remove"}</button>
      </div>)}
      <div className="flex items-center gap-3 flex-wrap">
        <button type="button" className="text-primary" onClick={()=>set([...targets,{...blank,percent:100-total}])}>{zh?"+ 添加对象":"+ Add recipient"}</button>
        <span>{total}% / 100%</span>
        <button disabled={busy||!rules||total!==100} className="rounded-lg bg-primary text-primary-foreground p-2 disabled:opacity-50">{zh?"保存分摊":"Save split"}</button>
      </div>
    </form>
    {error && <button className="text-destructive" onClick={()=>reload(n=>n+1)}>{zh?"操作失败，请检查重复条件或点击重新加载":"Check duplicate conditions or click to reload"}</button>}
    {rules?.map(r=><div key={r.id} className="border-t pt-2 break-all">
      <strong>{fields[r.field_name]} · {r.source_value}</strong>
      {r.targets.map((t,i)=><p key={i}>{t.project} / {t.department} · {t.percent}%</p>)}
      <button disabled={busy} className="text-destructive" onClick={()=>confirm(zh?"删除该分摊规则？":"Delete this split?")&&save(undefined,r.id)}>{zh?"删除分摊":"Delete split"}</button>
    </div>)}
    <a className="inline-block text-primary" href={"/a/"+encodeURIComponent(account)+"/cost/explorer?dimension=project"}>{zh?"查看项目分摊明细 ↗":"View project costs ↗"}</a>
  </section>
}
