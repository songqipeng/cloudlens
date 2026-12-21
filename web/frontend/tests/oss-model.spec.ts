import {expect,test} from "@playwright/test"
import {estimateOss} from "../components/savings/oss-model"

const batch={count:10000,gb:100,wait:15,days:30,reads:10000,retrieved:10,
  standard:.2,target:.05,put:.1,retrieval:.02,request:.05}

test("one transition and incremental requests",()=>{
  const r=estimateOss(batch,false)!
  expect(r).toMatchObject({before:10,baseline:30,storage:5,transition:.1,access:.25,net:14.65})
  expect(estimateOss({...batch,days:60},false)?.net).toBe(29.4)
  expect(estimateOss({...batch,retrieved:1000},false)?.net).toBeLessThan(0)
})

test("64 KiB floor and minimum retention",()=>{
  const small={...batch,count:16384,gb:.01,days:15,reads:0,retrieved:0}
  expect(estimateOss(small,false)).toMatchObject({billed:1,penalty:.025,access:0})
  expect(estimateOss(small,true)?.penalty).toBeCloseTo(.075)
  expect(estimateOss({...batch,days:60},true)?.penalty).toBe(0)
})

test("incomplete or contradictory assumptions",()=>{
  for(const change of [{count:0},{count:.1},{target:NaN},{gb:-1},{days:0},{reads:0},{retrieved:0}]){
    expect(estimateOss({...batch,...change},true)).toBeNull()
  }
})
