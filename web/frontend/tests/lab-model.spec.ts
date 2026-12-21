import {test,expect} from "@playwright/test"
import {quote,paymentDates,packagePlan} from "../components/savings/lab-model"

test("separate upfront cash, unused commitment and uncovered hours",()=>{
  const v={months:12,hours:100,rate:2,prepaid:1200,commit:130,covered:80}
  const rows=quote(v)!
  expect(rows[0]).toMatchObject({payment:1200,monthly:100,annual:1200})
  expect(rows[2]).toMatchObject({monthly:170,total:2040})
  expect(quote({...v,covered:101})).toBeUndefined()
  expect(quote({...v,covered:0})![2].saving).toBe(-130)
})
test("month end recovers",()=>expect(paymentDates("2028-01-31",3)).toEqual(["2028-01-31","2028-02-29","2028-03-31"]))
test("expiry, purchase lots and missing values",()=>{
 const x={total:100,left:40,daily:3,days:5,term:30,lot:20}
 expect(packagePlan(x)).toEqual({usage:60,waste:25,buy:80})
 expect(packagePlan({...x,days:0})?.waste).toBe(40)
 expect(packagePlan({...x,left:110})).toBeUndefined()
 expect(packagePlan({...x,daily:NaN})).toBeUndefined()
})
