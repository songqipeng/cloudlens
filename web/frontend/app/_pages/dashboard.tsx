"use client"

import {attainment,type Month} from "@/components/savings/monthly"
import { taskSummary } from "@/components/savings/follow-up"
import { useEffect, useState, useRef } from "react"
import Link from "next/link"
import { SummaryCards } from "@/components/summary-cards"
import dynamic from "next/dynamic"


import { Finance } from "@/components/savings/finance"
import { ManagementCost,type Management } from "@/components/savings/management-cost"
import { RenewalScenario } from "@/components/savings/renewal-scenario"
import { UsageOutlook, type Outlook } from "@/components/savings/usage-outlook"
import { RenewalWatch, type Watch } from "@/components/savings/renewal-watch"
import { Renewals } from "@/components/savings/renewals"
import { Utilization, type Fleet } from "@/components/savings/utilization"
import { IdleTable } from "@/components/idle-table"
import {ChevronRight,Wallet,Activity,ListChecks,TrendingDown} from "lucide-react"
import { DashboardLayout } from "@/components/layout/dashboard-layout"
import { Card, CardContent } from "@/components/ui/card"
import { useAccount } from "@/contexts/account-context"
import { useLocale } from "@/contexts/locale-context"
import { apiGet, apiPost, ApiError } from "@/lib/api"
import { toastError, toastSuccess, toastInfo } from "@/components/ui/toast"
import { SmartLoadingProgress, LoadingProgress } from "@/components/loading-progress"

const CostChart=dynamic(()=>import("@/components/cost-chart").then(m=>m.CostChart))
const ResourceReview=dynamic(()=>import("@/components/savings/resource-review").then(m=>m.ResourceReview))
const SavingsLab=dynamic(()=>import("@/components/savings/savings-lab").then(m=>m.SavingsLab))
export default function DashboardPage() {
  const {currentAccount}=useAccount()
  return <AccountDashboard key={currentAccount}/>
}

function AccountDashboard() {
  const [loading, setLoading] = useState(true)
  const [summary, setSummary] = useState<any>(null)
  const [chartData, setChartData] = useState<any>(null)
  const [watch,setWatch] = useState<Watch|null>(null)
  const [fleet,setFleet] = useState<Fleet|null>(null)
  const [idleData, setIdleData] = useState<any>([])
  const [error, setError] = useState<string | null>(null)
  const [errorStatus, setErrorStatus] = useState<number | null>(null)
  const [scanning, setScanning] = useState(false)
  const [loadingMessage, setLoadingMessage] = useState<string>("")
  const loadingStartTime = useRef<number | null>(null)
  const [scanProgress, setScanProgress] = useState<{
    current: number
    total: number
    percent: number
    message: string
    stage: string
    status: string
  } | null>(null)
  const progressPollInterval = useRef<NodeJS.Timeout | null>(null)
  const { currentAccount } = useAccount()

  const { t } = useLocale()
  const [view,setView]=useState(()=>{
    if(typeof window==="undefined")return 0
    const id=Number(new URLSearchParams(location.search).get("workspace"))
    return [1,2,3].includes(id)?id:0
  })
  function changeView(i:number){
    const url=new URL(location.href)
    if(i)url.searchParams.set("workspace",String(i));else url.searchParams.delete("workspace")
    window.history.replaceState(window.history.state,"",url)
    setView(i)
  }
  const zh=useLocale().locale==="zh"
  const [expanded,expand]=useState(false)
  const [trendError,trendFailed]=useState(false)
  useEffect(()=>{
    if(!expanded||!currentAccount||chartData)return
    let active=true
    trendFailed(false)
    apiGet("/dashboard/trend",{account:currentAccount,days:30}).then(r=>{
      if(!active)return
      const rows=r?.chart_data
      if(Array.isArray(rows)&&rows.length)setChartData({dates:rows.map(x=>x.date),costs:rows.map(x=>Number(x.total_cost??x.cost))})
      else if(rows?.dates?.length&&rows?.costs)setChartData(rows)
      else trendFailed(true)
    }).catch(()=>{if(active)trendFailed(true)})
    return ()=>{active=false}
  },[expanded,currentAccount,chartData])
  const [verified,setVerified]=useState<any>(null)
  useEffect(()=>{
    let active=true
    setVerified(null)
    if(currentAccount) apiGet("/cost/overview",{account:currentAccount}).then(r=>{
      if(active&&r?.data?.source==="verified")setVerified(r.data)
    }).catch(()=>{if(active)setVerified(null)})
    return ()=>{active=false}
  },[currentAccount])

  // 轮询获取扫描进度
  async function pollScanProgress(account: string) {
    try {
      const progress = await apiGet("/analyze/progress", { account }, { timeout: 5000 })

      if (!progress) {
        // 如果还没有进度，继续轮询
        progressPollInterval.current = setTimeout(() => {
          pollScanProgress(account)
        }, 1000)
        return
      }

      if (progress?.status === "running" || progress?.status === "initializing") {
        setScanProgress({
          current: progress.current || 0,
          total: progress.total || 100,
          percent: progress.percent || 0,
          message: progress.message || "正在扫描...",
          stage: progress.stage || "",
          status: progress.status || "running"
        })

        // 继续轮询
        progressPollInterval.current = setTimeout(() => {
          pollScanProgress(account)
        }, 1000) // 每秒轮询一次
      } else if (progress?.status === "completed") {
        // 扫描完成 - 立即停止扫描状态，清除进度条
        setScanning(false)
        setScanProgress(null)

        // 清除轮询
        if (progressPollInterval.current) {
          clearTimeout(progressPollInterval.current)
          progressPollInterval.current = null
        }

        // 显示成功消息
        const count = progress?.result?.count ?? 0
        const message = count > 0
          ? `扫描完成！发现 ${count} 个闲置资源`
          : `扫描完成！当前账号下暂无闲置资源`
        toastSuccess(message, 2000)

        // 立即刷新数据（不延迟）
        async function refreshData() {
          try {
            const apiOptions = { timeout: 60000, retries: 2 } as any

            // 重新获取闲置资源数据
            const idleD = await apiGet("/dashboard/idle", { account: currentAccount }, apiOptions)
            console.log("[Dashboard] ✅ 扫描完成后的 Idle 数据:", idleD)

            // 处理不同的数据格式
            let idleArray: any[] = []
            if (idleD && typeof idleD === 'object') {
              if (Array.isArray(idleD)) {
                idleArray = idleD
              } else if (idleD.data && Array.isArray(idleD.data)) {
                idleArray = idleD.data
              } else if (idleD.success && idleD.data && Array.isArray(idleD.data)) {
                idleArray = idleD.data
              }
            }

            console.log(`[Dashboard] ✅ 设置 Idle 数据: ${idleArray.length} 条`)
            setIdleData(idleArray)
            setFleet(idleD?.fleet ?? null)
            setWatch(idleD?.watch ?? null)

            // 重新获取摘要数据
            const sumData = await apiGet("/dashboard/summary", { account: currentAccount }, apiOptions)
            console.log("[Dashboard] ✅ 扫描完成后的 Summary 数据:", sumData)

            // 处理不同的数据格式
            if (sumData && typeof sumData === 'object') {
              const actualData = sumData.success && sumData.data ? sumData.data : sumData
              console.log("[Dashboard] ✅ 扫描完成后的 Summary 数据:", actualData)
              setSummary((prev: any) => ({
                ...(prev || {}),
                ...actualData,
                loading: false
              }))
            }
          } catch (e) {
            console.error("[Dashboard] ❌ 刷新数据失败:", e)
            // 如果刷新失败，则刷新整个页面
            setTimeout(() => {
              window.location.reload()
            }, 1000)
          }
        }

        // 立即刷新数据
        refreshData()
      } else if (progress?.status === "failed") {
        // 扫描失败
        setScanning(false)
        setScanProgress(null)
        if (progressPollInterval.current) {
          clearTimeout(progressPollInterval.current)
          progressPollInterval.current = null
        }
        toastError(progress?.error || "扫描失败")
      } else if (progress?.status === "not_found") {
        // 任务不存在，可能是刚启动，继续轮询
        progressPollInterval.current = setTimeout(() => {
          pollScanProgress(account)
        }, 1000)
      }
    } catch (e) {
      console.warn("[Dashboard] 获取进度失败:", e)
      // 继续轮询，不中断（可能是网络问题或后端还没准备好）
      progressPollInterval.current = setTimeout(() => {
        pollScanProgress(account)
      }, 2000) // 失败后2秒再试
    }
  }

  async function handleScan() {
    if (!currentAccount) {
      toastError(t.dashboard.selectAccount)
      return
    }

    setScanning(true)
    // 立即显示初始进度条
    setScanProgress({
      current: 0,
      total: 100,
      percent: 0,
      message: "正在启动扫描任务...",
      stage: "initializing",
      status: "running"
    })

    // 清除之前的轮询
    if (progressPollInterval.current) {
      clearTimeout(progressPollInterval.current)
      progressPollInterval.current = null
    }

    // 立即开始轮询（不等待 API 响应）
    setTimeout(() => {
      pollScanProgress(currentAccount)
    }, 500) // 500ms 后开始轮询，给后端一点时间初始化

    try {
      // 启动扫描任务（前台执行）
      const result = await apiPost(
        "/analyze/trigger",
        {
          account: currentAccount,
          days: 7,
          force: true,
        },
        { account: currentAccount },
        {
          timeout: 300000, // 300秒超时（5分钟）
          retries: 1,
        }
      )

      console.log("[Dashboard] 扫描请求响应:", result)

      // 如果立即返回成功（可能是缓存）
      if (result?.status === "success") {
        const count = result?.count ?? 0
        const message = count > 0
          ? `扫描完成！发现 ${count} 个闲置资源`
          : `扫描完成！当前账号下暂无闲置资源`

        toastSuccess(message, 2000)
        setTimeout(() => {
          window.location.reload()
        }, 1000)
        setScanning(false)
        setScanProgress(null)
        return
      }

      // 如果返回 processing，继续轮询（已经在上面开始了）
      if (result?.status === "processing") {
        console.log("[Dashboard] 扫描任务已在后台启动，继续轮询进度...")
      }

    } catch (e) {
      console.error("[Dashboard] 扫描失败:", e)

      // 清除轮询
      if (progressPollInterval.current) {
        clearTimeout(progressPollInterval.current)
        progressPollInterval.current = null
      }

      // 处理不同类型的错误
      let errorMessage = t.dashboard.scanFailed || "扫描失败"
      let showInstallHint = false

      if (e instanceof ApiError) {
        const detail = e.detail?.detail || e.detail?.error || e.message

        if (e.status === 408 || detail?.includes("超时") || detail?.includes("Timeout")) {
          errorMessage = detail || "请求超时，请稍后重试"
        } else if (e.status === 503 && (detail?.includes("aliyunsdkcore") || detail?.includes("缺少必要的依赖"))) {
          errorMessage = "分析服务不可用：缺少必要的依赖包"
          showInstallHint = true
        } else {
          errorMessage = `${errorMessage}: ${detail}`
        }
      } else if (e instanceof Error) {
        errorMessage = `${errorMessage}: ${e.message}`
      } else {
        errorMessage = `${errorMessage}: ${String(e)}`
      }

      toastError(errorMessage)

      if (showInstallHint) {
        console.error(`
[CloudLens] 缺少必要的依赖包，请运行以下命令安装：

pip install aliyun-python-sdk-core>=2.16.0

或者安装所有依赖：

pip install -r requirements.txt

安装完成后，请重启后端服务。
        `)
      }

      setScanning(false)
    }
  }

  // 组件卸载时清除轮询
  useEffect(() => {
    return () => {
      if (progressPollInterval.current) {
        clearTimeout(progressPollInterval.current)
        progressPollInterval.current = null
      }
    }
  }, [])

  useEffect(() => {
    async function fetchData() {
      if (!currentAccount) {
        setLoading(false)
        return
      }

      // 账号切换时先清空旧数据，避免短暂显示上一账号内容
      setLoading(true)
      loadingStartTime.current = Date.now()
      setError(null)
      setErrorStatus(null)
      setSummary(null)
      setChartData(null)
      setIdleData([])
      setFleet(null)
      setWatch(null)
      setLoadingMessage(t.dashboard.loading || "正在加载仪表盘数据...")

      console.log("[Dashboard] 当前账号:", currentAccount)

      try {
        // dashboard API 可能需要较长时间，增加超时时间到 180 秒（3分钟）
        // Idle API 从缓存读取，应该很快，但为了保险起见，设置较长的超时
        const apiOptions = { timeout: 180000, retries: 2 } as any

        setLoadingMessage(t.dashboard.loadingSummary || "正在加载摘要数据...")
        const sumData = await apiGet("/dashboard/summary", { account: currentAccount }, apiOptions)
        console.log("[Dashboard] ✅ 初始加载 Summary 数据:", sumData)

        // 处理不同的数据格式：可能是 {success: true, data: {...}} 或直接是对象
        if (sumData && typeof sumData === 'object') {
          const actualData = sumData.success && sumData.data ? sumData.data : sumData
          console.log("[Dashboard] ✅ 设置 Summary 数据:", actualData)
          // 只设置 summary API 提供的核心字段，其他字段由后续的API补充
          setSummary((prev: any) => ({
            ...(prev || {}),
            total_cost: actualData.total_cost ?? prev?.total_cost ?? 0,
            idle_count: actualData.idle_count ?? prev?.idle_count ?? 0,
            loading: actualData.loading ?? false
          }))
        } else {
          console.warn("[Dashboard] ⚠️  Summary 数据格式错误:", sumData)
          setSummary(null)
        }

        // 如果返回的是加载中的状态，轮询等待数据加载完成
        const currentSummary = sumData?.success && sumData?.data ? sumData.data : sumData
        if (currentSummary && (currentSummary.loading === true || (currentSummary.total_resources === 0 && currentSummary.resource_breakdown?.ecs === 0 && currentSummary.resource_breakdown?.rds === 0 && currentSummary.resource_breakdown?.redis === 0))) {
          console.log("[Dashboard] ⏳ Summary 数据正在加载中，开始轮询...")

          // 轮询等待数据加载完成（最多等待60秒）
          let pollCount = 0
          const maxPolls = 30 // 30次 * 2秒 = 60秒

          const pollSummary = async () => {
            if (pollCount >= maxPolls) {
              console.warn("[Dashboard] ⚠️ 轮询超时，停止等待")
              setLoading(false)
              return
            }

            pollCount++
            console.log(`[Dashboard] 轮询 Summary (${pollCount}/${maxPolls})...`)

            try {
              await new Promise(resolve => setTimeout(resolve, 2000)) // 等待2秒
              const refreshedData = await apiGet("/dashboard/summary", { account: currentAccount }, { timeout: 10000 })

              const refreshedSummary = refreshedData?.success && refreshedData?.data ? refreshedData.data : refreshedData

              // 检查数据是否已加载完成
              if (refreshedSummary && !refreshedSummary.loading && refreshedSummary.total_resources > 0) {
                console.log("[Dashboard] ✅ Summary 数据已加载完成:", refreshedSummary)
                // 只更新 summary API 应该提供的字段，保留从其他API获取的数据
                setSummary((prev: any) => ({
                  ...(prev || {}),
                  total_cost: refreshedSummary.total_cost ?? prev?.total_cost ?? 0,
                  idle_count: refreshedSummary.idle_count ?? prev?.idle_count ?? 0,
                  loading: false
                }))
                setLoading(false)
                return
              }

              // 如果还在加载中，继续轮询
              if (refreshedSummary && refreshedSummary.loading === true) {
                pollSummary()
              } else {
                // 数据已返回但可能仍为0，停止轮询
                console.log("[Dashboard] Summary 数据已返回，停止轮询")
                // 只更新 summary API 应该提供的字段，保留从其他API获取的数据
                setSummary((prev: any) => ({
                  ...(prev || {}),
                  total_cost: refreshedSummary.total_cost ?? prev?.total_cost ?? 0,
                  idle_count: refreshedSummary.idle_count ?? prev?.idle_count ?? 0,
                  loading: false
                }))
                setLoading(false)
              }
            } catch (e) {
              console.error("[Dashboard] 轮询 Summary 失败:", e)
              // 继续轮询，不中断
              pollSummary()
            }
          }

          // 开始轮询
          pollSummary()
        } else {
          // 数据已加载完成，正常显示
          setLoading(false)
        }

        setLoadingMessage(t.dashboard.loadingIdle || "正在加载闲置资源...")
        try {
          const idleD = await apiGet("/dashboard/idle", { account: currentAccount }, apiOptions)
          console.log("[Dashboard] ✅ 初始加载 Idle 数据:", idleD)

          // 处理不同的数据格式：可能是 {success: true, data: []} 或直接是数组
          let idleArray: any[] = []
          if (idleD && typeof idleD === 'object') {
            if (Array.isArray(idleD)) {
              idleArray = idleD
            } else if (idleD.data && Array.isArray(idleD.data)) {
              idleArray = idleD.data
            } else if (idleD.success && idleD.data && Array.isArray(idleD.data)) {
              idleArray = idleD.data
            } else {
              console.warn("[Dashboard] ⚠️  Idle 数据格式异常:", idleD)
            }
          }

          console.log(`[Dashboard] ✅ 设置 Idle 数据: ${idleArray.length} 条`)
          setIdleData(idleArray)
          setFleet(idleD?.fleet ?? null)
          setWatch(idleD?.watch ?? null)

          // 使用 idle 数据更新 summary（无论 summary 是否存在）
          console.log(`[Dashboard] 📊 更新 summary.idle_count: ${idleArray.length}`)
          setSummary((prev: any) => {
            const updated = {
              ...(prev || {}),
              idle_count: idleArray.length,
            }
            console.log(`[Dashboard] ✅ Summary 更新后:`, updated)
            return updated
          })
        } catch (e) {
          console.error("[Dashboard] ❌ 获取 Idle 数据失败:", e)
          setIdleData([])
          setFleet(null)
          setWatch(null)
        }

        // 并行获取其他数据来补充 summary（无论 summary 是否存在或是否在加载中）
        console.log("[Dashboard] ⏳ 从其他API补充 summary 数据...")

        // 并行获取所有补充数据
        const [securityData, ecsRes, rdsRes, redisRes, optimizationData, costOverviewData] = await Promise.allSettled([
          apiGet("/security/overview", { account: currentAccount }, { timeout: 30000, retries: 1 }),
          apiGet("/resources", { type: "ecs", account: currentAccount }, { timeout: 20000, retries: 1 }),
          apiGet("/resources", { type: "rds", account: currentAccount }, { timeout: 20000, retries: 1 }),
          apiGet("/resources", { type: "redis", account: currentAccount }, { timeout: 20000, retries: 1 }),
          apiGet(
            "/optimization/savings-opportunities",
            { account: currentAccount, include_legacy: true },
            { timeout: 60000, retries: 1 }
          ),
          apiGet("/cost/overview", { account: currentAccount }, { timeout: 20000, retries: 1 }),
        ])

        // 处理安全概览数据（包含标签覆盖率和告警数量）
        if (securityData.status === 'fulfilled' && securityData.value) {
          try {
            const securityInfo = securityData.value?.data || securityData.value
            const tagCoverage = securityInfo?.tag_coverage || 0
            const alertCount = securityInfo?.alert_count || securityInfo?.summary?.alert_count || 0

            console.log(`[Dashboard] 📊 安全概览数据: 标签覆盖率=${tagCoverage}%, 告警数量=${alertCount}`)

            // 无论是否为0都更新，因为可能是真实数据
            console.log("[Dashboard] ✅ 更新安全概览数据到 summary")
            setSummary((prev: any) => ({
              ...(prev || {}),
              alert_count: alertCount,
              tag_coverage: tagCoverage,
            }))
          } catch (e) {
            console.warn("[Dashboard] ⚠️ 处理安全概览数据失败:", e)
          }
        } else {
          console.warn(`[Dashboard] ⚠️ 安全概览API调用失败: ${securityData.status}`)
        }

        // 处理资源统计数据
        try {
          // API返回格式可能是 {success: true, data: [...]} 或 {total: number, data: [...]}
          const getResourceCount = (res: any) => {
            if (res.status !== 'fulfilled' || !res.value) return 0
            const value = res.value
            // 检查是否有 total 字段
            if (value.total !== undefined) return value.total
            // 检查是否有 pagination.total 字段
            if (value.pagination?.total !== undefined) return value.pagination.total
            // 检查是否有 data 数组
            if (Array.isArray(value.data)) return value.data.length
            // 如果直接是数组
            if (Array.isArray(value)) return value.length
            // 检查 data.total
            if (value.data?.total !== undefined) return value.data.total
            return 0
          }

          const ecsCount = getResourceCount(ecsRes)
          const rdsCount = getResourceCount(rdsRes)
          const redisCount = getResourceCount(redisRes)
          const totalResources = ecsCount + rdsCount + redisCount

          console.log(`[Dashboard] 📊 资源统计数据: ECS=${ecsCount}, RDS=${rdsCount}, Redis=${redisCount}, 总计=${totalResources}`)

          // 无论是否为0都更新，因为可能是真实数据
          console.log(`[Dashboard] ✅ 更新资源统计数据到 summary`)
          setSummary((prev: any) => ({
            ...(prev || {}),
            total_resources: totalResources,
            resource_breakdown: {
              ecs: ecsCount,
              rds: rdsCount,
              redis: redisCount,
            },
          }))
        } catch (e) {
          console.warn("[Dashboard] ⚠️ 处理资源统计数据失败:", e)
        }

        // 处理省钱机会数据（年化可省，与 Optimization 页同源）
        if (optimizationData.status === 'fulfilled' && optimizationData.value) {
          try {
            const optimizationInfo = optimizationData.value?.data || optimizationData.value
            const savingsPotential =
              optimizationInfo?.summary?.annual_savings_total ??
              optimizationInfo?.summary?.total_savings_potential ??
              optimizationInfo?.total_savings_potential ??
              0

            console.log(`[Dashboard] 📊 年化可省: ${savingsPotential}`)

            setSummary((prev: any) => ({
              ...(prev || {}),
              savings_potential: savingsPotential,
            }))
          } catch (e) {
            console.warn("[Dashboard] ⚠️ 处理省钱机会数据失败:", e)
          }
        } else {
          console.warn(`[Dashboard] ⚠️ 省钱机会API调用失败: ${optimizationData.status}`)
        }

        if (costOverviewData.status === "fulfilled" && costOverviewData.value) {
          const overview = costOverviewData.value?.data || costOverviewData.value
          const mom = Number(overview?.mom)
          const comparedDays = Number(overview?.comparable_days)
          if (overview?.mom!=null && Number.isFinite(mom)) {
            setSummary((prev: any) => ({
              ...(prev || {}),
              trend_pct: mom,
              cost_trend: mom > 1 ? "上升" : mom < -1 ? "下降" : "平稳",
              compared_days: Number.isFinite(comparedDays) ? comparedDays : undefined,
            }))
          }
        }

        setLoadingMessage("")
        setLoading(false)
        // 延迟清除开始时间，让进度动画完成
        setTimeout(() => {
          loadingStartTime.current = null
        }, 500)
      } catch (e: any) {
        console.error("[Dashboard] 加载失败:", e)
        // 安全提取可读错误信息，避免 [object Object]
        let errorMsg = "加载失败"
        if (e instanceof ApiError) {
          errorMsg = e.message || (typeof e.detail === "string" ? e.detail : e.detail?.detail ?? e.detail?.error ?? errorMsg)
        } else if (e instanceof Error) {
          errorMsg = e.message
        } else if (typeof e === "string") {
          errorMsg = e
        } else if (e?.detail != null) {
          const d = e.detail
          errorMsg = typeof d === "string" ? d : (d?.detail ?? d?.message ?? errorMsg)
        } else if (e?.message != null) {
          errorMsg = String(e.message)
        }
        if (typeof errorMsg !== "string") errorMsg = "加载失败"
        setError(errorMsg)
        setErrorStatus(e instanceof ApiError ? e.status : null)
        setLoadingMessage("")
        setLoading(false)
        loadingStartTime.current = null

        // 如果 summary 数据已加载，至少显示这部分
        if (!summary) {
          console.error("[Dashboard] 无法获取任何数据")
        }
      }
    }

    fetchData()
  }, [currentAccount])

  if (!currentAccount) {
    return (
      <DashboardLayout>
        <div className="min-h-screen flex items-center justify-center">
          <div className="text-center space-y-4 max-w-md mx-auto p-6">
            <div className="w-16 h-16 bg-yellow-500/10 rounded-full flex items-center justify-center mx-auto">
              <svg className="w-8 h-8 text-yellow-500" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"
                />
              </svg>
            </div>
            <div>
              <h3 className="text-xl font-semibold text-foreground mb-2">{t.dashboard.selectAccount}</h3>
              <p className="text-muted-foreground text-sm mb-4">{t.dashboard.selectAccountDesc}</p>
              <Link
                href="/settings/accounts"
                className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:bg-primary/90 transition-colors"
              >
                {t.dashboard.goToAccountManagement}
              </Link>
            </div>
          </div>
        </div>
      </DashboardLayout>
    )
  }

  if (loading) {
    return (
      <DashboardLayout>
        <div className="p-6 md:p-8 max-w-[1600px] mx-auto">
          {verified && <VerifiedCards view={view} key={currentAccount} fleet={scanning?null:fleet} report={verified} account={currentAccount}/>}
          <SmartLoadingProgress
            message={loadingMessage || t.dashboard.loading || "正在加载仪表盘数据..."}
            subMessage={t.dashboard.loadingDesc || "正在从云端获取最新数据，请稍候..."}
            loading={loading}
            startTime={loadingStartTime.current || undefined}
            estimatedDuration={30} // 预估30秒
          />
        </div>
      </DashboardLayout>
    )
  }

  if (error) {
    // 兜底：若错误信息里仍包含 [object Object]（旧构建或异常路径），替换为可读文案
    const displayError =
      typeof error === "string" && error.includes("[object Object]")
        ? "请求失败。若为账号相关，请先在设置中添加该账号或切换账号后重试。"
        : error
    // 仪表盘 summary 接口 404 多为账号未配置，直接提示去添加账号
    const isAccountNotFound = errorStatus === 404
    const accountSettingsHref = currentAccount ? `/a/${encodeURIComponent(currentAccount)}/settings/accounts` : "/settings/accounts"
    return (
      <DashboardLayout>
        <div className="min-h-screen flex items-center justify-center">
          <div className="text-center space-y-4 max-w-md mx-auto p-6">
            <div className="w-16 h-16 bg-red-500/10 rounded-full flex items-center justify-center mx-auto">
              <svg className="w-8 h-8 text-red-500" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"
                />
              </svg>
            </div>
            <div>
              <h3 className="text-xl font-semibold text-foreground mb-2">{t.common.error}</h3>
              <p className="text-muted-foreground text-sm">{displayError}</p>
              {isAccountNotFound && (
                <p className="text-muted-foreground text-sm mt-2">
                  请先在设置中添加账号「{currentAccount}」，或切换到已配置的账号。
                </p>
              )}
              <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
                {isAccountNotFound && (
                  <Link
                    href={accountSettingsHref}
                    className="inline-flex px-4 py-2 bg-primary text-primary-foreground rounded-lg text-sm font-medium hover:bg-primary/90 transition-colors"
                  >
                    {t.dashboard.goToAccountManagement}
                  </Link>
                )}
                <button
                  onClick={() => window.location.reload()}
                  className="px-4 py-2 bg-secondary text-secondary-foreground rounded-lg text-sm font-medium hover:bg-secondary/90 transition-colors"
                >
                  {t.common.refresh}
                </button>
              </div>
            </div>
          </div>
        </div>
      </DashboardLayout>
    )
  }

  return (
    <DashboardLayout>
      <div className="cl-dashboard p-6">
        {/* Header */}
        <div className="cl-hero">
          <h1 className="text-xl sm:text-2xl md:text-3xl font-bold tracking-tight text-foreground">{zh?"管理驾驶舱":t.dashboard.title}</h1>
          <div className="cl-tabs" role="group" aria-label={zh?"工作视角":"Workspace"}>
          {(zh?["资源成本与降本","技术管理","运维巡检","账单与付款安排"]:["Cost & savings","Engineering","Operations","Billing & payments"]).map((label,i)=>
          <button key={i} aria-pressed={view===i} onClick={()=>changeView(i)}>{label}</button>)}</div>
          <button
            onClick={handleScan}
            disabled={scanning}
            className="px-3 py-2 sm:px-5 sm:py-2.5 bg-primary text-primary-foreground rounded-lg text-xs sm:text-sm font-medium hover:bg-primary/90 transition-all duration-200 shadow-md shadow-primary/20 hover:shadow-lg hover:shadow-primary/30 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-1.5 sm:gap-2 whitespace-nowrap hover:-translate-y-0.5 flex-shrink-0"
          >
            {scanning ? (
              <>
                <svg className="animate-spin h-3.5 w-3.5 sm:h-4 sm:w-4" fill="none" viewBox="0 0 24 24">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                  <path
                    className="opacity-75"
                    fill="currentColor"
                    d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
                  ></path>
                </svg>
                <span className="hidden sm:inline">{t.dashboard.scanning}</span>
                <span className="sm:hidden">扫描中</span>
              </>
            ) : (
              <>
                <svg className="w-3.5 h-3.5 sm:w-4 sm:h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
                </svg>
                <span className="hidden sm:inline">{t.dashboard.scanNow}</span>
                <span className="sm:hidden">扫描</span>
              </>
            )}
          </button>
        </div>

        {verified && <VerifiedCards view={view} key={currentAccount} fleet={scanning?null:fleet} report={verified} account={currentAccount}/>}
        <SummaryCards
          hideCost={!!verified}
          totalCost={summary?.total_cost ?? 0}
          idleCount={summary?.idle_count ?? 0}
          trend={summary?.cost_trend ?? "N/A"}
          trendPct={summary?.trend_pct ?? 0}
          totalResources={summary?.total_resources ?? 0}
          resourceBreakdown={summary?.resource_breakdown ?? { ecs: 0, rds: 0, redis: 0 }}
          alertCount={summary?.alert_count ?? 0}
          tagCoverage={summary?.tag_coverage ?? 0}
          savingsPotential={summary?.savings_potential ?? 0}
          securityHref={currentAccount ? `/a/${encodeURIComponent(currentAccount)}/security` : "/security"}
          comparedDays={summary?.compared_days}
        />

        {(view===2 || !verified) && <>
        {!scanning && watch && !fleet?.renewals?.length && <RenewalWatch watch={watch}/>}
        {fleet && !scanning && <Renewals key={fleet.checked} fleet={fleet} watch={watch}/>}
        {fleet && !scanning && <Utilization fleet={fleet}/>}

        </>}
        {(view===1 || !verified) && <details open={expanded} onToggle={e=>expand(e.currentTarget.open)} className="cl-panel p-4"><summary className="text-sm font-medium">{zh?"每日入账趋势与统计":"Daily bill trend"}</summary>
        {expanded&&!chartData&&<p role="status">{trendError?(zh?"暂无趋势数据":"No trend available"):(zh?"正在加载…":"Loading…")}</p>}
        {expanded&&chartData && (
          <div className="w-full space-y-4">
            {/* 成本趋势统计摘要卡片 */}
            {(() => {
              // 从chartData计算统计信息
              const rawCosts = chartData.costs || []
              if (rawCosts.length === 0) return null

              const spends = rawCosts.map((cost: number) => Math.max(0, Number(cost) || 0))
              const netTotal = rawCosts.reduce((sum: number, cost: number) => sum + (Number(cost) || 0), 0)
              const refundTotal = rawCosts.reduce((sum: number, cost: number) => {
                const value = Number(cost) || 0
                return sum + (value < 0 ? value : 0)
              }, 0)
              const avgDailyCost = rawCosts.length > 0 ? netTotal / rawCosts.length : 0
              const maxDailyCost = Math.max(...spends)
              const positiveSpends = spends.filter((cost: number) => cost > 0)
              const minDailyCost = positiveSpends.length > 0 ? Math.min(...positiveSpends) : 0

              // 近 30 日前后半段只比支出，不和卡片上的「较上月」混用
              let trendPct = 0
              let trend = "平稳"
              if (spends.length >= 2) {
                const midpoint = Math.floor(spends.length / 2)
                const firstHalf = spends.slice(0, midpoint)
                const secondHalf = spends.slice(midpoint)
                const firstAvg = firstHalf.reduce((sum: number, cost: number) => sum + cost, 0) / (firstHalf.length || 1)
                const secondAvg = secondHalf.reduce((sum: number, cost: number) => sum + cost, 0) / (secondHalf.length || 1)
                if (firstAvg > 0) {
                  trendPct = ((secondAvg - firstAvg) / firstAvg) * 100
                  trend = trendPct > 0 ? "上升" : trendPct < 0 ? "下降" : "平稳"
                }
              }

              return (
                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-5 gap-2 sm:gap-4">
                  <Card className="glass border border-border/50 shadow-xl">
                    <CardContent className="p-3 sm:pt-6 sm:p-6">
                      <div className="text-xs sm:text-sm text-muted-foreground mb-1 sm:mb-2">
                        {t.dashboard.netTotal}
                      </div>
                      <div className="text-lg sm:text-2xl font-bold">
                        ¥{netTotal.toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}
                      </div>
                    </CardContent>
                  </Card>
                  <Card className="glass border border-border/50 shadow-xl">
                    <CardContent className="p-3 sm:pt-6 sm:p-6">
                      <div className="text-xs sm:text-sm text-muted-foreground mb-1 sm:mb-2">
                        {t.dashboard.avgNet}
                      </div>
                      <div className="text-lg sm:text-2xl font-bold">
                        ¥{avgDailyCost.toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}
                      </div>
                    </CardContent>
                  </Card>
                  <Card className="glass border border-border/50 shadow-xl">
                    <CardContent className="p-3 sm:pt-6 sm:p-6">
                      <div className="text-xs sm:text-sm text-muted-foreground mb-1 sm:mb-2">
                        {t.dashboard.maxDailyCost || "最高日成本"}
                      </div>
                      <div className="text-lg sm:text-2xl font-bold">
                        ¥{maxDailyCost.toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}
                      </div>
                    </CardContent>
                  </Card>
                  <Card className="glass border border-border/50 shadow-xl">
                    <CardContent className="p-3 sm:pt-6 sm:p-6">
                      <div className="text-xs sm:text-sm text-muted-foreground mb-1 sm:mb-2">
                        {refundTotal < 0 ? t.dashboard.refundTotal : t.dashboard.minDailySpend}
                      </div>
                      <div className="text-lg sm:text-2xl font-bold">
                        ¥{(refundTotal < 0 ? refundTotal : minDailyCost).toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}
                      </div>
                    </CardContent>
                  </Card>
                  <Card className="glass border border-border/50 shadow-xl col-span-2 sm:col-span-1">
                    <CardContent className="p-3 sm:pt-6 sm:p-6">
                      <div className="text-xs sm:text-sm text-muted-foreground mb-1 sm:mb-2">
                        {t.dashboard.halfWindowTrend}
                      </div>
                      <div className={`text-lg sm:text-2xl font-bold flex items-center gap-1 sm:gap-2 ${trend === "上升" ? "text-red-500" : trend === "下降" ? "text-green-500" : "text-muted-foreground"
                        }`}>
                        {trend === "上升" ? "↑" : trend === "下降" ? "↓" : "→"} {Math.abs(trendPct).toFixed(1)}%
                      </div>
                      <div className={`text-[10px] sm:text-xs mt-0.5 sm:mt-1 ${trend === "上升" ? "text-red-500" : trend === "下降" ? "text-green-500" : "text-muted-foreground"
                        }`}>
                        {trend}
                      </div>
                    </CardContent>
                  </Card>
                </div>
              )
            })()}

            {/* 成本趋势图表 */}
            <CostChart data={chartData} account={currentAccount} />
          </div>
        )}

        </details>}
        <div className="w-full">
          {(!fleet || scanning) && <IdleTable
            data={idleData}
            scanning={scanning}
            scanProgress={scanProgress}
          />}
        </div>
      </div>
    </DashboardLayout>
  )
}








function VerifiedCards({report,account,fleet,view}:{view:number;fleet:Fleet|null;report:{management?:Management|null;outlook?:Outlook|null;current_month:number|null;yesterday:number|null;forecast:number|null;mom:number|null;through:string};account:string}) {
  const zh=useLocale().locale==="zh"
  const root="/a/"+encodeURIComponent(account)
  const finance=view===3
  if(view===2)return null
  return <section className="space-y-4">
    {report.management?<ManagementCost data={report.management} root={root} zh={zh} finance={finance} forecast={report.forecast}/>:
      <p>{zh?"本月账单尚未连续核对，暂不汇总。":"Waiting for complete month-to-date bills."}</p>}
    {view===1?<><ResourceReview account={account} zh={zh} through={report.management?.through}/>
    <SavingsLab key={"lab-"+account} account={account} zh={zh}/>
    <UsageOutlook data={report.outlook} root={root} zh={zh}/></>:
    <Finance account={account} finance={finance} zh={zh} actions={<Governance key={account} account={account} zh={zh} month={report.through.slice(0,7)}/>}/>}
    {finance && fleet && report.outlook && report.forecast!=null &&
      <RenewalScenario key={account+fleet.checked+report.through} fleet={fleet} yesterday={report.through} base={report.forecast} zh={zh}/>}
  </section>
}

function Governance({account,zh,month}:{account:string;zh:boolean;month:string}){
  const [budget,setBudget]=useState<{risk:number;active:number;unknown:number}>()
  const [alerts,setAlerts]=useState<number>()
  const [monthly,setMonthly]=useState<Month>()
  const [tasks,setTasks]=useState<Parameters<typeof taskSummary>[0]>()
  useEffect(()=>{
    let active=true
    apiGet("/dashboard/budget-risk",{account}).then(r=>{if(active)setBudget(r)}).catch(()=>{})
    apiGet("/v1/anomaly/list",{account,limit:200}).then(r=>{
      if(active)setAlerts(r.data.filter((a:{review?:{state:string}})=>a.review?.state!=="resolved").length)
    }).catch(()=>{})
    apiGet("/optimization/tasks",{account}).then(r=>{if(active&&Array.isArray(r.data)){setTasks(r.data);setMonthly(r.monthly?.find((m:Month)=>m.month===month))}}).catch(()=>{})
    return ()=>{active=false}
  },[account,month])
  const {done}=taskSummary(tasks||[])
  const metrics=[
    [zh?"风险预算 / 生效中":"At risk / Active",budget?.active?budget.risk+" / "+budget.active+(budget.unknown?" · "+budget.unknown+(zh?" 待核验":" pending"):""):budget?(zh?"暂无生效预算":"No active budget"):"—","budgets"],
    [zh?"近期未解决异常":"Recent unresolved alerts",alerts?.toString()??"—","cost"],
    [zh?"降本已执行 / 总数":"Executed / Total",tasks?done.length+" / "+tasks.length:"—","optimization#tasks"],
    [zh?"本月确认净节省 / 目标达成率":"MTD confirmed / goal progress",monthly?.net!=null?Number(monthly.net).toLocaleString("zh-CN",{style:"currency",currency:"CNY"})+" / "+attainment(monthly):"—","optimization#tasks"]
  ]
  const icons=[Wallet,Activity,ListChecks,TrendingDown]
  return <section className="cl-panel cl-actions">
    <h2>{zh?"预算与治理":"Budget and governance"}</h2>
    {metrics.map(([label,value,path],i)=>{
      const Icon=icons[i]
      return <Link key={label} href={"/a/"+encodeURIComponent(account)+"/"+path}>
      <Icon size={34}/><div><span className="text-muted-foreground">{label}</span>
      <b>{value}</b></div><ChevronRight size={15}/></Link>
    })}
  </section>
}
