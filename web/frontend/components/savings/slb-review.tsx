"use client"
import {useState} from "react"
import {apiGet} from "@/lib/api"
import {Track} from "./track"
type Sample={status:string;samples:number;avg:number;p95:number;peak:number}
type Report={windows:Record<number,Record<string,Sample>>;state:"low"|"quiet"|"missing"|"active";minimum?:number[]}
export function SlbReview({account,instance,zh}:{account:string;instance:string;zh:boolean}){
 const [data,set]=useState<Report>()
 const [busy,wait]=useState(false)
 const [error,fail]=useState(false)
 const labels=zh?{low:"持续低流量，复核较小规格",quiet:"无活动，核对灾备与监听后再考虑停用",missing:"样本不足，维持规格",active:"存在明显负载，维持规格"}:
 {low:"Review smaller capacity",quiet:"Check standby and listeners before retirement",missing:"Incomplete, hold",active:"Keep capacity"}
 return <div className="space-y-2">
 <button disabled={busy} className="text-primary" onClick={async()=>{
 wait(true);fail(false);set(undefined)
 try{set((await apiGet("/cost/slb-review",{account,instance},{timeout:240000,retries:1})).data)}
 catch{fail(true)}finally{wait(false)}
 }}>{busy?"…":zh?"复核 CLB 规格":"Review CLB capacity"}</button>
 {error&&<p role="alert">{zh?"请刷新扫描并检查权限":"Refresh and check permissions"}</p>}
 {data&&<>
 <strong>{labels[data.state]}</strong>
 <table className="w-full text-right"><thead><tr>{(zh?["天","指标","小时","均值","P95","峰值"]:["Days","Metric","Hours","Mean","P95","Peak"]).map(h=><th key={h}>{h}</th>)}</tr></thead>
 <tbody>{[7,30,90].map(n=>Object.entries(data.windows[n]).map(([k,s])=><tr key={n+k}><td>{n}</td><td>{k}</td><td>{s.samples}/{24*n}</td>
 {s.status==="complete"?[s.avg,s.p95,s.peak].map((x,i)=><td key={i}>{x.toFixed(2)}</td>):<td colSpan={3}>{s.status}</td>}</tr>))}</tbody></table>
 <p>{zh?"低流量筛查要求全部峰值低于新建 10 次/秒、活跃连接 100、双向各 1 Mbps。核对突发、QPS、协议和故障切换容量后再变配。":"Screen below 10 CPS, 100 active and 1 Mbps each way. Verify bursts, QPS, protocols and failover."}</p>
 {data.minimum&&<p>{zh?"按双倍峰值筛选规格下限（新建/秒、活跃、入和出 bit/s）":"Minimum at 2× peaks (CPS, active, RX/TX bit/s)"} {data.minimum.join(" / ")}</p>}
 {data.state==="low"&&<Track item={{type:"slb",title:labels.low,description:"CLB",priority:"medium",annual_savings:0,evidence:{instance_id:instance}}}/>}
 </>}
 </div>
}
