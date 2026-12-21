import Link from "next/link"

type Point = { day: string; amount: number; spike?: boolean }
export type Outlook = {
  through: string; booked: number; recent: number; previous: number
  sustained: boolean; rising: number; history: Point[]; estimates: Point[]
}
const money = (n: number) => n.toLocaleString("zh-CN", {style:"currency",currency:"CNY"})

export function UsageOutlook({data, root, zh}:{data?: Outlook|null; root:string; zh:boolean}) {
  if (!data) return <p className="text-sm text-muted-foreground">{zh
    ? "预测暂停，需本月有入账且连续核对近 28 天账单，最新账单距今不超过两天。"
    : "Forecast requires current-month costs and 28 consecutive verified days ending within two days."}</p>
  const {history, estimates, recent, previous, sustained, rising} = data
  const points = [...history,...estimates]
  const peak = Math.max(1,...points.map(p=>p.amount))
  const last = history[history.length-1]
  const change = previous > 0 ? ((recent/previous-1)*100).toFixed(1)+"%" : "—"
  const status = [
    sustained && (zh?"连续上涨预警":"Sustained increase"),
    last.spike && (zh?"最新日突增":"Latest day spike")
  ].filter(Boolean).join(" · ")
  return <section className="border rounded-xl bg-card p-4 space-y-2 text-sm" data-testid="usage-outlook">
    <div className="flex justify-between">
      <strong>{zh?"按量费用趋势":"Metered spend"} · {data.through}</strong>
      <span className={status?"text-amber-600":"text-muted-foreground"}>{status || (zh?"当前无按量预警":"No active usage warning")}</span>
    </div>
    <p>{zh?"近 7 天日均":"7-day average"} <b>{money(recent)}</b> · {zh?"前 7 天":"Prior week"} {money(previous)} · {change} · {rising}/7 {zh?"天高于上周同日":"days higher than last week"}</p>
    <div className="flex h-24 gap-1">
      {points.map(({day,amount,spike},i)=>{
        const actual = i<history.length
        const label = day+" · "+(actual?(zh?"已核对":"Verified"):(zh?"预测":"Estimate"))+" "+money(amount)
        const bar = <span className={"block w-full rounded-t-sm "+(!actual?"bg-primary/25":spike?"bg-amber-500":"bg-primary")} style={{height:amount/peak*100+"%"}}/>
        return actual ? <Link key={day} className="flex flex-1 items-end hover:opacity-70" title={label} aria-label={label} href={root+"/cost/attribution?day="+day}>{bar}</Link>
          : <span key={day} className="flex flex-1 items-end" title={label} aria-label={label}>{bar}</span>
      })}
    </div>
    <div className="flex justify-between text-xs text-muted-foreground">
      <span>{history[0].day} · {zh?"实色为已核对，点击查看归因，橙色为突增":"Solid bars open attribution · amber marks spikes"}</span>
      <span>{zh?"浅色为预测":"Light bars are estimates"} · {estimates[0].day} – {estimates[estimates.length-1].day}</span>
    </div>
    <p className="text-muted-foreground">{zh
      ? "月末预测包含本月已核对净额 "+money(data.booked)+"，其余日期只计过去四周同星期几的按量费用中位数。未计未来续订、新购及退款。"
      : "Includes verified net spend of "+money(data.booked)+" plus median usage for each remaining weekday over four weeks. Excludes future renewals, purchases and refunds."}</p>
    <details className="text-xs text-muted-foreground"><summary className="cursor-pointer">{zh?"预警规则":"Warning thresholds"}</summary>
      {zh?"突增需较此前 7 天日均增加至少 30% 且 ≥100 元，首周仅作基线。周日均增加至少 15% 且 ≥50 元，并有至少 5 天高于上周同日时触发持续上涨预警。":"Spikes require +30% and ¥100 vs prior 7 days after the first week. Sustained increases require +15% and ¥50 daily average with 5 or more days up week over week."}
    </details>
  </section>
}
