"use client"

import { useEffect } from "react"
import { useParams, useRouter } from "next/navigation"

/** 旧预算表单不再使用，统一到可保存的预算页。 */
export default function AccountBudgetRedirect() {
  const router = useRouter()
  const params = useParams<{ account: string }>()

  useEffect(() => {
    const account = params?.account
    if (!account) return
    router.replace(`/a/${encodeURIComponent(account)}/budgets`)
  }, [params, router])

  return null
}
