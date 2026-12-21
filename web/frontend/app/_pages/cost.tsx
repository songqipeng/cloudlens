"use client"

import { useEffect, useState } from "react"
import Link from "next/link"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { CostChart } from "@/components/cost-chart"
import { PieChart, Pie, Cell, ResponsiveContainer, Legend, Tooltip } from "recharts"
import { CostLinks } from "@/components/savings/follow-up"
import { DashboardLayout } from "@/components/layout/dashboard-layout"
import { useAccount } from "@/contexts/account-context"
import { useLocale } from "@/contexts/locale-context"
import { apiGet } from "@/lib/api"
import { RabbitLoading } from "@/components/loading"

export default function CostPage() {
  const { currentAccount, loading: accountLoading } = useAccount()
  const { t, locale } = useLocale()
  const [overview, setOverview] = useState<any>(null)
  const [trend, setTrend] = useState<any>(null)
  const [breakdown, setBreakdown] = useState<any>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (accountLoading) {
      setLoading(true)
      return
    }
    if (!currentAccount) {
      setLoading(false)
      setOverview(null)
      setTrend(null)
      setBreakdown(null)
      return
    }
    let active = true
    setLoading(true)
    setOverview(null)
    setTrend(null)
    setBreakdown(null)
    void fetchData(() => active)
    return () => { active = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentAccount, accountLoading])

  const fetchData = async (isActive: () => boolean) => {
    if (!currentAccount) return

    try {
      const [overviewData, trendData, breakdownData] = await Promise.all([
        apiGet("/cost/overview", { account: currentAccount }).catch((e) => {
          console.error("获取成本概览失败:", e)
          return { success: false, data: null, error: String(e) }
        }),
        // 默认使用月度粒度和全部历史数据（从有计费数据开始至今）
        apiGet("/dashboard/trend", { 
          account: currentAccount, 
          granularity: 'monthly',
          days: 0  // 0表示获取所有历史数据
        }).catch((e) => {
          console.error("获取成本趋势失败:", e)
          return { chart_data: null }
        }),
        apiGet("/cost/breakdown", { account: currentAccount }).catch((e) => {
          console.error("获取成本构成失败:", e)
          return { data: null }
        }),
      ])

      if (!isActive()) return
      if (overviewData?.data && overviewData.success!==false) {
        setOverview(overviewData.data)
        // 如果上月成本为0，记录警告
        if (overviewData.data.last_month === 0 && overviewData.data.last_cycle) {
          console.warn(`⚠️ 上月成本为0: 账期=${overviewData.data.last_cycle}, 可能原因：1) 数据库中没有该账期数据 2) API查询失败 3) 该账期确实无成本`)
        }
      } else if (overviewData?.error) {
        console.error("成本概览API返回错误:", overviewData.error)
      }

      if (trendData?.chart_data) {
        // 处理新格式：chart_data 可能是数组格式 [{date, total_cost, ...}] 或旧格式 {dates, costs}
        if (Array.isArray(trendData.chart_data) && trendData.chart_data.length > 0) {
          // 新格式：转换为旧格式
          const dates = trendData.chart_data.map((item: any) => item.date || '')
          const costs = trendData.chart_data.map((item: any) => Number(item.total_cost) || Number(item.cost) || 0)
          setTrend({ dates, costs })
        } else if (trendData.chart_data.dates && trendData.chart_data.costs) {
          // 旧格式：直接使用
          setTrend(trendData.chart_data)
        } else {
          setTrend(null)
        }
      } else {
        setTrend(null)
      }

      if (breakdownData?.data) {
        setBreakdown(breakdownData.data)
      }
    } catch (e) {
      console.error("Failed to fetch cost data:", e)
    } finally {
      if (isActive()) setLoading(false)
    }
  }

  const COLORS = ["#3b82f6", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6"]

  // 产品码 → 更友好的展示名称（账单 ProductCode）
  const PRODUCT_NAME_MAP: Record<string, string> = {
    ecs: "云服务器 ECS",
    rds: "云数据库 RDS",
    kvstore: "云数据库 Redis",
    redis: "云数据库 Redis",
    yundisk: "云盘",
    snapshot: "快照",
    slb: "负载均衡",
    nat_gw: "NAT 网关",
    eip: "弹性公网 IP",
    oss: "对象存储 OSS",
    sls: "日志服务 SLS",
    arms: "应用监控 ARMS",
    csk: "容器服务 ACK",
    emr: "E-MapReduce",
    rdc: "云效",
    cas: "SSL 证书服务",
    cdt: "云数据传输 CDT",
    prometheus: "Prometheus",
    kms: "KMS",
    nas: "文件存储 NAS",
  }

  const currency = (n: number) => `¥${Math.round(n || 0).toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 0 })}`

  // 账单口径：优先使用后端返回的 categories（带 code/name/amount）
  const rawCategories: Array<{ code: string; name?: string; amount: number }> =
    (breakdown?.categories as any[])?.map((c: any) => ({
      code: String(c?.code || ""),
      name: String(c?.name || ""),
      amount: Number(c?.amount || 0),
    })) ||
    (breakdown?.by_type
      ? Object.entries(breakdown.by_type).map(([code, amount]) => ({
        code,
        name: "",
        amount: Number(amount || 0),
      }))
      : [])

  const normalized = rawCategories
    .filter((c) => c.code && c.amount > 0)
    .map((c) => ({
      code: c.code,
      name: PRODUCT_NAME_MAP[c.code] || c.name || c.code,
      value: c.amount,
    }))
    .sort((a, b) => b.value - a.value)

  // TopN + 其他（让饼图更像商业产品）
  const TOP_N = 6
  const breakdownData = (() => {
    const top = normalized.slice(0, TOP_N)
    const rest = normalized.slice(TOP_N)
    const restSum = rest.reduce((s, x) => s + x.value, 0)
    if (restSum <= 0) return top
    return [...top, { code: "other", name: t.costAnalysis.other, value: restSum }]
  })()

  return (
    <DashboardLayout>

      <div className="p-6 md:p-8 max-w-[1600px] mx-auto space-y-6">
        <div className="flex flex-wrap gap-3 items-center justify-between">
          <div>
            <h2 className="text-3xl font-bold tracking-tight">{t.costAnalysis.title}</h2>
            <p className="text-muted-foreground mt-1">{locale==="zh"?"按入账日期分析，续订会影响当期账单。按服务期查看请进入成本透视。":"Billed by posting date, including renewals. Explore for accruals."}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Link
              href={currentAccount ? `/a/${encodeURIComponent(currentAccount)}/cost/attribution` : '/cost/attribution'}
              className="px-4 py-2 rounded-lg bg-primary text-primary-foreground hover:bg-primary/90 transition-all text-sm font-medium"
            >
              {t.costAnalysis.attribution}
            </Link>
            <Link
              href={currentAccount ? `/a/${encodeURIComponent(currentAccount)}/cost-trend` : '/cost-trend'}
              className="px-4 py-2 rounded-lg border border-white/10 text-sm font-medium hover:bg-white/5 transition-all"
            >
              {locale === 'zh' ? '成本趋势分析' : 'Cost Trend Analysis'}
            </Link>
          </div>
        </div>

        <CostLinks showAlerts />
        {loading || accountLoading ? (
          <div className="flex items-center justify-center h-64">
            <RabbitLoading delay={3000} />
          </div>
        ) : (
          <>
            {overview?.source==="verified" && <Link className="block text-sm text-primary" href={`/a/${encodeURIComponent(currentAccount||"")}/cost/explorer`}>
              {locale==="zh"?"已核对人民币税前账单 · 截至":"Verified CNY pretax · through"} {overview.through} · {locale==="zh"?"查看摊销与数据质量":"Accrual & quality"} →
            </Link>}
            {!overview && <p role="alert">{locale==="zh"?"费用概览暂不可用":"Cost overview unavailable"}</p>}
            <div className="grid gap-4 md:grid-cols-4">
              <Card className="glass border border-border/50 hover:shadow-xl transition-all">
                <CardHeader>
                  <CardTitle className="text-sm text-muted-foreground">{overview?.source==="verified"?(locale==="zh"?"本月账单净额":"Billed MTD"):t.costAnalysis.currentMonthCost}</CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="text-3xl font-bold">{overview?.current_month==null?"—":"¥"+Number(overview.current_month).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2})}</div>
                </CardContent>
              </Card>

              <Card className="glass border border-border/50 hover:shadow-xl transition-all">
                <CardHeader>
                  <CardTitle className="text-sm text-muted-foreground">{overview?.source==="verified"?(locale==="zh"?"上月同期":"Prior month to date"):t.costAnalysis.lastMonthCost}</CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="text-3xl font-bold">{overview?.last_month==null?"—":"¥"+Number(overview.last_month).toLocaleString("zh-CN",{minimumFractionDigits:2,maximumFractionDigits:2})}</div>
                </CardContent>
              </Card>

              <Card className="glass border border-border/50 hover:shadow-xl transition-all">
                <CardHeader>
                  <CardTitle className="text-sm text-muted-foreground">{t.costAnalysis.momGrowth}</CardTitle>
                </CardHeader>
                <CardContent>
                  <div className={`text-3xl font-bold ${(overview?.mom || 0) > 0 ? "text-[var(--warning)]" : "text-[var(--success)]"}`}>
                    {overview?.mom==null?"—":(overview.mom>0?"+":"")+overview.mom.toFixed(1)+"%"}
                  </div>
                </CardContent>
              </Card>

              <Card className="glass border border-border/50 hover:shadow-xl transition-all">
                <CardHeader>
                  <CardTitle className="text-sm text-muted-foreground">{t.costAnalysis.yoyGrowth}</CardTitle>
                </CardHeader>
                <CardContent>
                  <div className={`text-3xl font-bold ${(overview?.yoy || 0) > 0 ? "text-[var(--warning)]" : "text-[var(--success)]"}`}>
                    {overview?.yoy==null?"—":(overview.yoy>0?"+":"")+overview.yoy.toFixed(1)+"%"}
                  </div>
                </CardContent>
              </Card>
            </div>

            <div className="grid gap-4 grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
              {trend && <CostChart data={trend} account={currentAccount || undefined} granularity="monthly" />}

              <Card className="glass border border-border/50 shadow-xl">
                <CardHeader>
                  <CardTitle>{t.costAnalysis.costBreakdown}</CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="h-[390px]">
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie
                          isAnimationActive={false}
                          data={breakdownData}
                          cx="50%"
                          cy="50%"
                          labelLine={false}
                          label={false}
                          innerRadius="49%" outerRadius="73%"
                          fill="#8884d8"
                          dataKey="value"
                        >
                          {breakdownData.map((entry: any, index: number) => (
                            <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} />
                          ))}
                        </Pie>
                        <Tooltip
                          formatter={(value: any, name: any) => [currency(Number(value || 0)), name]}
                          contentStyle={{
                            background: "rgba(15, 15, 20, 0.95)",
                            border: "1px solid rgba(255, 255, 255, 0.1)",
                            borderRadius: "12px",
                            boxShadow: "0 8px 24px rgba(0, 0, 0, 0.5)",
                            color: "#ffffff",
                            padding: "12px 16px",
                            backdropFilter: "blur(20px)",
                          }}
                          itemStyle={{
                            color: "#ffffff",
                            padding: "6px 0",
                            fontSize: "14px",
                            fontWeight: 500,
                          }}
                          labelStyle={{
                            color: "#94a3b8",
                            marginBottom: "8px",
                            fontWeight: 600,
                            fontSize: "13px",
                          }}
                          cursor={{ fill: "rgba(255, 255, 255, 0.1)" }}
                        />
                        <Legend iconType="circle" iconSize={8} wrapperStyle={{fontSize:12}} formatter={(name,entry:any)=>name+" "+currency(entry.payload?.value)}/>
                      </PieChart>
                    </ResponsiveContainer>
                  </div>
                </CardContent>
              </Card>
            </div>
          </>
        )}
      </div>
    </DashboardLayout>
  )
}







