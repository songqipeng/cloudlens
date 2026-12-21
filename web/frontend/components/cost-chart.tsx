"use client"

import { useState, useEffect } from "react"
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card"
import { AreaChart, Area, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts';
import { apiGet } from "@/lib/api"
import { CostDateRangeSelector, CostDateRange } from "@/components/cost-date-range-selector"
import { useLocale } from "@/contexts/locale-context"

interface ChartData {
    dates: string[]
    costs: number[]
}

interface CostChartProps {
    data: ChartData
    account?: string
    granularity?: 'daily' | 'monthly'  // 数据粒度提示
}

export function CostChart({ data, account, granularity }: CostChartProps) {
    const { t, locale } = useLocale()
    
    // 初始化：默认显示全部历史数据（从有计费数据开始至今的按月柱状图）
    const getDefaultRange = (): CostDateRange => {
        // 不设置日期范围，表示全部历史数据
        return {
            startDate: null,
            endDate: null
        }
    }
    
    const [dateRange, setDateRange] = useState<CostDateRange>(getDefaultRange())
    // 初始数据为空，等待useEffect加载
    const [ready,init]=useState(false)
    const [busy,pending]=useState(false)
    const [failed,fail]=useState(false)
    const [chartData, setChartData] = useState<ChartData | null>(null)
    
    useEffect(() => {
        if(!ready)return
        let cancelled = false
        async function load() {
            try {
                // 构建请求参数
                const params: any = { account }
                
                // 如果提供了日期范围，使用日期范围；否则使用days参数（从快捷选项推断）
                if (dateRange.startDate && dateRange.endDate) {
                    // 自定义日期范围
                    params.start_date = dateRange.startDate
                    params.end_date = dateRange.endDate
                    // 如果日期范围超过90天，使用月度粒度
                    const start = new Date(dateRange.startDate)
                    const end = new Date(dateRange.endDate)
                    const diffDays = Math.ceil((end.getTime() - start.getTime()) / (1000 * 60 * 60 * 24))
                    if (diffDays > 90) {
                        params.granularity = 'monthly'
                    }
                } else if (!dateRange.startDate && !dateRange.endDate) {
                    // 全部历史数据，默认使用月度粒度
                    params.days = 0
                    params.granularity = 'monthly'
                } else {
                    // 默认30天（不应该到达这里，但作为fallback）
                    params.days = 30
                }
                
                pending(true);fail(false)
                const result = await apiGet('/dashboard/trend', params)
                if (!cancelled && result?.chart_data) {
                    // 处理新格式：chart_data 可能是数组格式 [{date, total_cost, ...}] 或旧格式 {dates, costs}
                    if (Array.isArray(result.chart_data) && result.chart_data.length > 0) {
                        // 新格式：转换为旧格式
                        const dates = result.chart_data.map((item: any) => item.date || '')
                        const costs = result.chart_data.map((item: any) => Number(item.total_cost) || Number(item.cost) || 0)
                        setChartData({ dates, costs })
                    } else if (result.chart_data.dates && result.chart_data.costs) {
                        // 旧格式：直接使用
                        setChartData(result.chart_data)
                    } else {
                        fail(true)
                        console.warn("[CostChart] ⚠️ 数据格式异常:", result.chart_data)
                    }
                }
                if(!cancelled&&!result?.chart_data)fail(true)
            } catch (e) {
                if(!cancelled)fail(true)
                if (!cancelled) console.error("Failed to fetch trend:", e)
            } finally {if(!cancelled)pending(false)}
        }
        // 总是加载数据，即使传入了初始数据
        if (account) {
            load()
        } else if (data && data.dates && data.dates.length > 0) {
            // 如果没有账号但有初始数据，使用初始数据
            setChartData(data)
        }
        return () => { cancelled = true }
    }, [dateRange, account,ready])
    
    // 如果传入了初始数据且当前没有数据，使用初始数据
    useEffect(() => {
        if (!chartData && data && data.dates && data.dates.length > 0) {
            setChartData(data)
        }
    }, [data, chartData])
    
    // 处理日期范围变化
    const handleDateRangeChange = (range: CostDateRange) => {
        init(true)
        setDateRange(range)
    }
    
    // 使用当前数据或传入的初始数据
    const displayData = chartData || (data && data.dates && data.dates.length > 0 ? data : null)
    
    if (!displayData || !displayData.dates) return null;

    // 判断是否为月度数据：
    // 1. 如果明确指定了granularity='monthly'，则认为是月度数据
    // 2. 或者数据量 <= 24 且所有日期都是月初（YYYY-MM-01格式）或日期格式为YYYY-MM
    const isMonthlyData = (() => {
        // 如果明确指定了granularity，直接使用
        if (granularity === 'monthly' && !dateRange.startDate) return true
        if (granularity === 'daily') return false
        
        // 否则根据数据特征判断
        if (displayData.dates.length > 24) return false
        // 检查是否所有日期都是月初（YYYY-MM-01）或格式为YYYY-MM
        const allMonthly = displayData.dates.every(d => {
            if (!d) return false
            // 如果是YYYY-MM格式（7个字符）
            if (d.length === 7 && d.includes('-')) return true
            // 如果是YYYY-MM-DD格式，检查是否是月初（-01结尾）
            if (d.length === 10 && d.endsWith('-01')) return true
            return false
        })
        return allMonthly && displayData.dates.length > 0
    })()
    
    // 根据数据量决定日期显示格式
    const dateFormat = displayData.dates.length > 90 || isMonthlyData ? 'YYYY-MM' : 'MM-DD'
    const processedData = displayData.dates.map((date, index) => {
        let displayDate = date
        if (dateFormat === 'YYYY-MM') {
            // 如果是YYYY-MM-DD格式，提取YYYY-MM部分
            if (date.length === 10) {
                displayDate = date.substring(0, 7)
            } else if (date.length === 7) {
                displayDate = date
            }
        } else {
            // MM-DD格式
            if (date.length >= 5) {
                displayDate = date.substring(5)
            }
        }
        const rawCost = Number(displayData.costs[index]) || 0
        return {
            date: displayDate,
            fullDate: date,  // 保存完整日期用于工具提示
            cost: Math.max(0, rawCost),
            refund: rawCost < 0 ? rawCost : 0,
        }
    })
    const refundTotal = displayData.costs.reduce((sum, cost) => {
        const value = Number(cost) || 0
        return sum + (value < 0 ? value : 0)
    }, 0)
    const refundDays = processedData.filter((item) => item.refund < 0)

    return (
        <Card className="animate-fade-in">
            <CardHeader className="pb-4">
                <div className="flex flex-col gap-3">
                    <div>
                        <CardTitle className="text-xl font-semibold">{t.cost.costTrend}</CardTitle>
                        <CardDescription className="mt-1.5">
                            {dateRange.startDate && dateRange.endDate
                                ? `${dateRange.startDate} ${t.common.to} ${dateRange.endDate} ${t.cost.costTrend}`
                                : !dateRange.startDate && !dateRange.endDate
                                    ? t.dashboard.costTrendChart
                                    : t.cost.costTrend}
                            {refundTotal < 0 && (
                                <span className="block text-emerald-400">
                                    {t.dashboard.refundTotal} ¥{refundTotal.toLocaleString('zh-CN', { maximumFractionDigits: 0 })}
                                    {locale === 'zh' ? '。曲线按支出绘制，退款日没被抹成 0：' : '. Line shows spend. Refund days: '}
                                    {refundDays.map((item) => `${item.fullDate || item.date} ¥${item.refund.toLocaleString('zh-CN', { maximumFractionDigits: 0 })}`).join(locale === 'zh' ? '；' : '; ')}
                                </span>
                            )}
                        </CardDescription>
                    </div>
                    {/* Finout 风格：日期范围选择器 */}
                    <CostDateRangeSelector 
                        onChange={handleDateRangeChange}
                        className="min-w-0 max-w-full"
                    />
                </div>
            </CardHeader>
            <CardContent>
                {busy&&<p role="status">{locale==="zh"?"正在更新趋势…":"Updating…"}</p>}
                {failed&&<p role="alert">{locale==="zh"?"趋势读取失败，请重选日期":"Trend unavailable. Select dates again."}</p>}
                <div hidden={busy||failed} className="h-[335px] w-full">
                    <ResponsiveContainer width="100%" height="100%">
                        {isMonthlyData ? (
                            // 月度数据使用柱状图
                            <BarChart 
                                data={processedData} 
                                margin={{ 
                                    top: 10, 
                                    right: 20, 
                                    left: 0, 
                                    bottom: 40
                                }}
                            >
                                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                                <XAxis
                                    dataKey="date"
                                    stroke="rgba(255,255,255,0.2)"
                                    fontSize={12}
                                    tickLine={false}
                                    axisLine={false}
                                    angle={-45}
                                    textAnchor="end"
                                    height={60}
                                    tick={{ fill: 'var(--muted-foreground)' }}
                                />
                                <YAxis
                                    stroke="rgba(255,255,255,0.2)"
                                    fontSize={12}
                                    tickLine={false}
                                    axisLine={false}
                                    domain={[0, 'auto']}
                                    tick={{ fill: 'var(--muted-foreground)' }}
                                    tickFormatter={(value) => {
                                        if (value >= 10000) return `¥${Number((value / 10000).toFixed(3))}万`
                                        return `¥${value}`
                                    }}
                                />
                                <Tooltip
                                    contentStyle={{ 
                                        background: 'rgba(15, 15, 20, 0.95)', 
                                        border: '1px solid rgba(255,255,255,0.1)', 
                                        borderRadius: '12px', 
                                        color: '#fff', 
                                        boxShadow: '0 8px 24px rgba(0, 0, 0, 0.3)',
                                        padding: '12px 16px',
                                        backdropFilter: 'blur(20px)'
                                    }}
                                    itemStyle={{ color: '#fff', padding: '4px 0', fontSize: '14px' }}
                                    labelStyle={{ color: '#94a3b8', marginBottom: '8px', fontWeight: 600, fontSize: '12px' }}
                                    formatter={(value: any, name: any, props: any) => {
                                        const refund = Number(props.payload?.refund) || 0
                                        const spend = `¥${Number(value).toLocaleString()}`
                                        const text = refund < 0
                                            ? `${spend}（${t.dashboard.refundTotal} ¥${refund.toLocaleString()}）`
                                            : spend
                                        return [text, locale === 'zh' ? '支出' : 'Spend']
                                    }}
                                    labelFormatter={(label: any, payload: any) => {
                                        const fullDate = payload?.[0]?.payload?.fullDate || label
                                        return fullDate ? `日期: ${fullDate}` : label
                                    }}
                                />
                                <Bar 
                                    dataKey="cost" 
                                    fill="#3b82f6"
                                    radius={[4, 4, 0, 0]}
                                />
                            </BarChart>
                        ) : (
                            // 日度数据使用面积图
                            <AreaChart 
                                data={processedData} 
                                margin={{ 
                                    top: 10, 
                                    right: 20, 
                                    left: 0, 
                                    bottom: displayData.dates.length > 90 ? 60 : 0 
                                }}
                            >
                                <defs>
                                    {/* Finout 风格：蓝色渐变 */}
                                    <linearGradient id="colorCost" x1="0" y1="0" x2="0" y2="1">
                                        <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.3} />
                                        <stop offset="50%" stopColor="#3b82f6" stopOpacity={0.15} />
                                        <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
                                    </linearGradient>
                                </defs>
                                {/* Finout 风格：更淡的网格线 */}
                                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                                <XAxis
                                    dataKey="date"
                                    stroke="rgba(255,255,255,0.2)"
                                    fontSize={12}
                                    tickLine={false}
                                    axisLine={false}
                                    minTickGap={displayData.dates.length > 90 ? 20 : 30}
                                    angle={displayData.dates.length > 90 ? -45 : 0}
                                    textAnchor={displayData.dates.length > 90 ? 'end' : 'middle'}
                                    height={displayData.dates.length > 90 ? 60 : 30}
                                    tick={{ fill: 'var(--muted-foreground)' }}
                                />
                                <YAxis
                                    stroke="rgba(255,255,255,0.2)"
                                    fontSize={12}
                                    tickLine={false}
                                    axisLine={false}
                                    domain={[0, 'auto']}
                                    tick={{ fill: 'var(--muted-foreground)' }}
                                    tickFormatter={(value) => {
                                        if (value >= 10000) return `¥${Number((value / 10000).toFixed(3))}万`
                                        return `¥${value}`
                                    }}
                                />
                                {/* Finout 风格：更专业的工具提示 */}
                                <Tooltip
                                    contentStyle={{ 
                                        background: 'rgba(15, 15, 20, 0.95)', 
                                        border: '1px solid rgba(255,255,255,0.1)', 
                                        borderRadius: '12px', 
                                        color: '#fff', 
                                        boxShadow: '0 8px 24px rgba(0, 0, 0, 0.3)',
                                        padding: '12px 16px',
                                        backdropFilter: 'blur(20px)'
                                    }}
                                    itemStyle={{ color: '#fff', padding: '4px 0', fontSize: '14px' }}
                                    labelStyle={{ color: '#94a3b8', marginBottom: '8px', fontWeight: 600, fontSize: '12px' }}
                                    formatter={(value: any, name: any, props: any) => {
                                        const refund = Number(props.payload?.refund) || 0
                                        const spend = `¥${Number(value).toLocaleString()}`
                                        const text = refund < 0
                                            ? `${spend}（${t.dashboard.refundTotal} ¥${refund.toLocaleString()}）`
                                            : spend
                                        return [text, locale === 'zh' ? '支出' : 'Spend']
                                    }}
                                    labelFormatter={(label: any, payload: any) => {
                                        const fullDate = payload?.[0]?.payload?.fullDate || label
                                        return fullDate ? `日期: ${fullDate}` : label
                                    }}
                                />
                                <Area
                                    type="monotone"
                                    dataKey="cost"
                                    stroke="#3b82f6"
                                    strokeWidth={2}
                                    fillOpacity={1}
                                    fill="url(#colorCost)"
                                    dot={false}
                                    activeDot={{ r: 6, fill: '#3b82f6', strokeWidth: 2, stroke: '#fff', strokeOpacity: 0.8 }}
                                />
                            </AreaChart>
                        )}
                    </ResponsiveContainer>
                </div>
            </CardContent>
        </Card>
    )
}
