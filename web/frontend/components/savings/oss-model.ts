// One cohort of equal-size standard objects, one transition, then deletion.
// The input prices are marginal rates after discounts and package credits.
export type Cohort = {
  count:number; gb:number; wait:number; days:number; reads:number; retrieved:number
  standard:number; target:number; put:number; retrieval:number; request:number
}

export function estimateOss(batch:Cohort, archive:boolean) {
  const {count,gb,wait,days,reads,retrieved,standard,target,put,retrieval,request}=batch
  if (Object.values(batch).some(n=>!Number.isFinite(n)||n<0||n>Number.MAX_SAFE_INTEGER)
    || ![count,wait,days].every(Number.isSafeInteger) || !count || !gb || !days
    || (reads===0)!==(retrieved===0)) return null

  const minimum=archive?60:30
  const billed=Math.max(gb,count/16384) // 64 KiB per object
  const before=gb*standard*wait/30
  const baseline=before+gb*standard*days/30
  const storage=billed*target*days/30
  const penalty=billed*target*Math.max(0,minimum-days)/30
  const transition=count*put/10000
  const access=(retrieved*retrieval+reads*request/10000)*days/30
  const total=before+storage+penalty+transition+access
  const net=Number((baseline-total).toFixed(10))
  return {minimum,billed,before,baseline,storage,penalty,transition,access,total,net}
}
