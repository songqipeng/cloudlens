export type Inputs=Record<string,number>
export const cents=(v:number)=>Math.round(v*100)/100

export function quote(x:Inputs) {
  const {months,hours,prepaid,rate,commit,covered}=x
  if(!Number.isInteger(months)||months<1||months>60||hours>744||covered>hours||
     ![hours,prepaid,rate,commit,covered].every(v=>Number.isFinite(v)&&v>=0)||!hours||!rate||!prepaid||!commit) return
  const usage=cents(hours*rate)
  const plan=cents(commit+(hours-covered)*rate)
  return [prepaid,usage*months,plan*months].map((total,index)=>({
    total:cents(total), monthly:cents(total/months), payment:cents(index?total/months:total),
    saving:cents(usage-total/months), annual:cents(12*(usage-total/months))
  }))
}

export function paymentDates(first:string,count:number){
  const [year,month,day]=first.split("-").map(Number)
  return Array.from({length:count},(_,i)=>{
    const last=new Date(Date.UTC(year,month+i,0))
    last.setUTCDate(Math.min(day,last.getUTCDate()))
    return last.toISOString().slice(0,10)
  })
}

export function packagePlan(x:Inputs){
 const {total,left,daily,days,term,lot}=x
 if(![total,left,daily,days,term,lot].every(v=>Number.isFinite(v)&&v>=0)||!total||left>total||!lot||!Number.isInteger(term)||term<1)return
 const waste=Math.max(0,left-daily*days)
 const need=daily*term
 return {usage:100*(total-left)/total,waste,buy:Math.floor(need/lot+1e-10)*lot}
}
