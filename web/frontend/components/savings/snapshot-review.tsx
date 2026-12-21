"use client"
import {useState} from "react"
import {apiGet} from "@/lib/api"
import {Track} from "./track"

type Row={id:string;disk:string;age:number|null;expired:boolean|null;orphan:boolean|null;overdue:boolean;protected:boolean}
export function Snapshots({account,zh}:{account:string;zh:boolean}){
 const [rows,set]=useState<Row[]>()
 const [busy,wait]=useState(false)
 const [error,fail]=useState(false)
 const t=(cn:string,en:string)=>zh?cn:en
 const flag=(v:boolean|null)=>v==null?"—":v?t("是","Yes"):t("否","No")
 return <details className="border-t py-3"><summary>{t("快照保留与孤立检查","Snapshot retention")}</summary>
 <p>{t("仅列复核线索。保留每盘最近成功备份、保留期内、标签、关联和状态不明的快照。源盘不可见可能是权限限制，需核对异地复制、合规及恢复需求。","Review only. Protect recent, tagged, linked or uncertain backups. Verify disk visibility, replication and recovery requirements.")}</p>
 <form onChange={()=>set(undefined)} onSubmit={async e=>{
 e.preventDefault()
 const args=Object.fromEntries(new FormData(e.currentTarget))
 wait(true);fail(false);set(undefined)
 try{set((await apiGet("/cost/snapshot-review",{account,...args},{timeout:180000,retries:1,skipDedupe:true})).data)}
 catch{fail(true)}finally{wait(false)}
 }}><fieldset disabled={busy} className="flex gap-4 my-3">
 <label>{t("地域","Region")} <input className="bg-background border" name="region" placeholder="cn-hongkong" required/></label>
 <label>{t("至少保留份数","Keep latest")} <input className="bg-background border w-16" name="keep" type="number" min="1" defaultValue="2" required/></label>
 <label>{t("保留天数","Days")} <input className="bg-background border w-20" name="days" type="number" min="1" defaultValue="30" required/></label>
 <button className="text-primary">{busy?"…":t("只读核对","Scan")}</button></fieldset></form>
 {error&&<p role="alert">{t("清单不完整，请核对地域和权限","Check region and permissions")}</p>}
 {rows&&<div className="max-h-96 overflow-auto">{rows.length} {t("份快照","snapshots")}
 <table className="w-full text-left"><thead><tr>{(zh?["快照","源盘","天数","云端到期","超保留期","疑似孤立","处置"]:["Snapshot","Disk","Age","Expired","Overdue","Orphan?","Action"]).map(h=><th key={h}>{h}</th>)}</tr></thead>
 <tbody>{rows.map(r=><tr key={r.id}><td>{r.id}</td><td>{r.disk}</td><td>{r.age??"—"}</td><td>{flag(r.expired)}</td><td>{flag(r.overdue)}</td><td>{flag(r.orphan)}</td>
 <td>{r.protected?t("保护","Protected"):<Track item={{type:"snapshot",title:t("复核快照保留","Review backup"),priority:"medium",description:r.disk,annual_savings:0,evidence:{instance_id:r.id}}}/>}</td></tr>)}</tbody></table></div>}
 </details>
}
