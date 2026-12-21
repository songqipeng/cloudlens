"use client"

import {createContext, useContext, useState} from "react"
import {useAccount} from "@/contexts/account-context"
import {useLocale} from "@/contexts/locale-context"
import {apiPost} from "@/lib/api"
import type {SavingsOpportunity} from "@/types/savings"

export const OpenTasks = createContext<(() => void) | null>(null)
const endpoint = "/optimization/tasks"
const button = "rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground disabled:opacity-50"

export function Track({item}: {item: SavingsOpportunity}) {
  const open = useContext(OpenTasks)
  const {currentAccount: account} = useAccount()
  const zh = useLocale().locale === "zh"
  const [state, setState] = useState("")
  const id = item.evidence?.instance_id
  if(state==="saved")return <a className="text-primary" href={`/a/${encodeURIComponent(account||"")}/optimization#tasks`}>{zh?"已加入 · 查看清单":"Added · View tasks"}</a>
  return <div className="mt-2">
    <button className={button} disabled={!account || state==="busy"} onClick={async () => {
      setState("busy")
      try {
        await apiPost(endpoint, {title:item.title, annual:item.annual_savings ?? item.savings_potential ?? 0,
          instance: typeof id==="string" && id!=="(none)" ? id : ""}, {account}, {retries:1})
        setState("saved")
        open?.()
      } catch { setState("error") }
    }}>{zh ? "加入治理清单" : "Track opportunity"}</button>
    {state==="error" && <p role="alert">{zh?"保存失败，请重试":"Save failed. Retry."}</p>}
  </div>
}
