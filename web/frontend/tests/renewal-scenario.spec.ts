import {test,expect} from "@playwright/test"
import {renewalCandidates} from "../components/savings/renewal-scenario"

const row={instance_id:"one",name:"",region:"",spec:"",expires:"2027-01-07T16:00:00Z",days:20,
  reference:498.36,day:"2026-12-07",reference_day:"2026-12-07",check:"within"}
const fleet={checked:"2026-12-18T14:22:34Z",renewals:[row]}

test("北京时间跨年、提前续费和已延长到期日",()=>{
  const result=renewalCandidates({...fleet,renewals:[row,
    {...row,instance_id:"two",expires:"2026-12-30T16:00:00Z"},
    {...row,instance_id:"three",expires:"2027-02-08T00:00:00Z"}]},"2026-12-18")
  expect(result?.candidates.map(({id,due,expires,cents})=>({id,due,expires,cents}))).toEqual([{id:"one",due:false,expires:"2027-01-08",cents:49836},
    {id:"two",due:true,expires:"2026-12-31",cents:49836}])
})

test("拒绝过期快照、重复实例、退款和历史旧价",()=>{
  expect(renewalCandidates(fleet,"2026-12-19")).toBeNull()
  const result=renewalCandidates({...fleet,renewals:[row,row,{...row,instance_id:"two",refund:-10},
    {...row,instance_id:"three",day:"2026-12-16"}]},"2026-12-18")
  expect(result?.candidates.map(r=>r.cents)).toEqual([0,0,0,0])
})
