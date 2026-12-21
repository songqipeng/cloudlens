"""Dashboard aggregation and historical trends."""

import logging
from typing import Optional

from fastapi import HTTPException

from cloudlens.core.cache import CacheManager
from cloudlens.core.cost_trend_analyzer import CostTrendAnalyzer
from cloudlens.runtime_config import billing_ttl
from web.backend.api.dependencies import get_account
from web.backend.repositories.bill_repository import BillRepository
from web.backend.services.cost_service import get_billing_overview_totals as _get_billing_overview_totals
from web.backend.services.resource_cost import _estimate_monthly_cost_from_spec, _get_cost_map

logger = logging.getLogger(__name__)


def _update_dashboard_summary_cache(account: str, account_config, force_refresh: bool = False):
    """更新 dashboard summary 缓存（后台任务）"""
    import logging

    logger = logging.getLogger(__name__)

    # 初始化所有变量，确保即使某些步骤失败也能返回有效数据
    total_cost = 0.0
    trend = "数据不足"
    trend_pct = 0.0
    idle_count = 0
    total_resources = 0
    resource_breakdown = {"ecs": 0, "rds": 0, "redis": 0}
    ecs_running = 0
    ecs_stopped = 0
    tag_coverage = 0.0
    alert_count = 0
    savings_potential = 0.0
    billing_total_cost = None
    current_totals = None
    last_totals = None

    # Get Cost Data - 使用真实账单数据比较本月和上月（优化：并行获取）
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta

    now = datetime.now()
    current_cycle = now.strftime("%Y-%m")
    first_day_this_month = now.replace(day=1)
    last_day_last_month = first_day_this_month - timedelta(days=1)
    last_cycle = last_day_last_month.strftime("%Y-%m")

    try:
        # 并行获取本月和上月的账单数据（优化性能）
        def get_current_totals():
            try:
                return _get_billing_overview_totals(account_config, billing_cycle=current_cycle, force_refresh=False)
            except Exception as e:
                logger.error(f"获取本月账单数据失败: {str(e)}")
                return None

        def get_last_totals():
            try:
                totals = _get_billing_overview_totals(account_config, billing_cycle=last_cycle, force_refresh=False)
                # 如果数据库没有上月数据，尝试通过API获取
                if totals is None:
                    logger.info(f"上月数据不可用，尝试通过API获取: {last_cycle}")
                    return _get_billing_overview_totals(account_config, billing_cycle=last_cycle, force_refresh=True)
                return totals
            except Exception as e:
                logger.error(f"获取上月账单数据失败: {str(e)}")
                return None

        # 使用线程池并行执行（避免阻塞）
        with ThreadPoolExecutor(max_workers=2) as executor:
            current_future = executor.submit(get_current_totals)
            last_future = executor.submit(get_last_totals)

            # 等待结果（设置超时：30秒）
            try:
                current_totals = current_future.result(timeout=30)
                last_totals = last_future.result(timeout=30)
            except Exception as e:
                logger.warning(f"获取账单数据超时或失败: {str(e)}")

        # 使用本月数据作为 billing_total_cost
        if current_totals:
            billing_total_cost = float(current_totals.get("total_pretax") or 0.0)

        current_cost = float((current_totals or {}).get("total_pretax") or 0.0)
        last_cost = float((last_totals or {}).get("total_pretax") or 0.0)

        # 计算趋势（本月 vs 上月）
        if last_cost > 0:
            trend_pct = ((current_cost - last_cost) / last_cost) * 100
            if trend_pct > 1:
                trend = "上升"
            elif trend_pct < -1:
                trend = "下降"
            else:
                trend = "平稳"
        else:
            trend = "数据不足"
            trend_pct = 0.0

        # 使用本月成本作为total_cost（如果账单数据可用）
        if billing_total_cost is not None:
            total_cost = current_cost
        else:
            # 如果账单数据不可用，尝试使用历史趋势数据
            analyzer = CostTrendAnalyzer()
            try:
                history, analysis = analyzer.get_cost_trend(account, days=30)
                if isinstance(analysis, dict) and "error" not in analysis:
                    total_cost = analysis.get("latest_cost", 0.0)
                else:
                    total_cost = None
            except Exception:
                total_cost = None

        logger.debug("成本变化 %s → %s: %.2f%%", last_cycle, current_cycle, trend_pct)

    except Exception as e:
        logger.error(f"计算成本趋势失败: {str(e)}")
        # Fallback: 使用历史趋势数据
        analyzer = CostTrendAnalyzer()
        try:
            history, analysis = analyzer.get_cost_trend(account, days=30)
            if isinstance(analysis, dict) and "error" in analysis:
                total_cost = None
                trend = "N/A"
                trend_pct = 0.0
            else:
                total_cost = analysis.get("latest_cost", 0.0)
                trend = analysis.get("trend", "Unknown")
                trend_pct = analysis.get("total_change_pct", 0.0)
        except Exception:
            total_cost = None
            trend = "N/A"
            trend_pct = 0.0

    idle_data = None
    # Get Idle Data - 优化：优先使用缓存，避免耗时分析
    try:
        cache_manager = CacheManager(ttl_seconds=billing_ttl())
        idle_count = 0

        # 优先从缓存获取（避免耗时分析）
        idle_data = cache_manager.get(resource_type="dashboard_idle", account_name=account)
        if idle_data is None:
            idle_data = cache_manager.get(resource_type="idle_result", account_name=account)

        if idle_data:
            idle_count = len(idle_data) if idle_data else 0
            logger.info(f"从缓存获取闲置资源数量: {idle_count} (账号: {account})")
        else:
            # 缓存为空，返回0（后台任务中不进行耗时分析）
            logger.info(f"缓存为空，跳过分析 (账号: {account})")
            idle_count = 0

    except Exception as e:
        logger.warning(f"获取闲置资源数据失败: {str(e)}")
        idle_count = 0

    # Get Resource Statistics (Consistent Global View)
    try:
        instances, rds_list, redis_list = _get_global_resources_consistent(account, account_config, force_refresh)
    except Exception as e:
        logger.warning(f"获取一致性全局资源失败: {str(e)}")
        instances, rds_list, redis_list = [], [], []

    # 确保变量存在
    instances = instances or []
    rds_list = rds_list or []
    redis_list = redis_list or []

    # 计算资源统计（确保在所有情况下都能执行）
    resource_breakdown = {
        "ecs": len(instances) if instances else 0,
        "rds": len(rds_list) if rds_list else 0,
        "redis": len(redis_list) if redis_list else 0,
    }
    total_resources = sum(resource_breakdown.values())
    all_resources = instances + rds_list + redis_list

    # ECS 按状态统计（来自资源列表，用于「有几台服务器、几台开机/关机」等问答）
    ecs_running = 0
    ecs_stopped = 0
    for i in instances:
        st = getattr(i, "status", None) if not isinstance(i, dict) else i.get("status")
        if st is None:
            continue
        s = str(st).upper()
        if "RUNNING" in s:
            ecs_running += 1
        elif "STOPPED" in s:
            ecs_stopped += 1

    # 详细日志输出，便于调试
    logger.info(f"资源统计结果 (账号: {account}):")
    logger.info(f"  总数: {total_resources}")

    # Tag Coverage - 统计所有资源（ECS + RDS + Redis）的标签覆盖率
    # 计算标签覆盖率和安全告警 (Consistent via SecurityComplianceAnalyzer)
    try:
        from cloudlens.core.security_compliance import SecurityComplianceAnalyzer
        from cloudlens.core.security_scanner import PublicIPScanner

        analyzer = SecurityComplianceAnalyzer()

        # 1. 标签覆盖率 (与安全页面逻辑完全对齐)
        tag_coverage, no_tags = analyzer.check_missing_tags(all_resources)

        # 2. 安全告警 (公网暴露 + 停止实例 + 抢占式实例 + 扫描漏洞)
        exposed = analyzer.detect_public_exposure(all_resources)
        stopped_instances = analyzer.check_stopped_instances(instances)
        # 新增：加入抢占式实例统计，对齐安全页面
        preemptible_instances = analyzer.check_preemptible_instances(instances)

        try:
            # 获取最近一次扫描的高风险项
            last_scan = PublicIPScanner.load_last_results()
            high_risk_count = last_scan.get("summary", {}).get("high_risk_count", 0) if last_scan else 0

            # 汇总告警数: 公网暴露 + 长期停止 + 抢占式实例 + 扫描漏洞 (与 security/overview 保持一致)
            alert_count = len(exposed) + len(stopped_instances) + len(preemptible_instances) + high_risk_count
            logger.debug("安全告警总数 %d", alert_count)
        except Exception as e:
            logger.warning(f"计算安全告警失败: {str(e)}")
            alert_count = 0
            stopped_instances = []

    except Exception:
        logger.exception("计算标签和安全指标失败")
        tag_coverage = 0.0
        alert_count = 0
        stopped_instances = []
        preemptible_instances = []

    # --- [NEW] 中间保存: 资源统计和标签覆盖率已完成,先存入缓存 ---
    try:
        interim_result = {
            "account": account,
            "total_cost": total_cost or 0.0,
            "idle_count": len(idle_data) if idle_data else 0,
            "cost_trend": "计算中...",
            "trend_pct": 0.0,
            "total_resources": total_resources,
            "resource_breakdown": resource_breakdown,
            "ecs_running": ecs_running,
            "ecs_stopped": ecs_stopped,
            "alert_count": alert_count,
            "tag_coverage": tag_coverage,
            "savings_potential": 0.0,  # 初始为0，后续计算
            "loading": True,  # 标记为还在加载详情
        }
        cache_manager.set(resource_type="dashboard_summary", account_name=account, data=interim_result)
        logger.info("✅ 已保存中间缓存 (资源统计已完成)")
    except Exception as e:
        logger.warning(f"保存中间缓存失败: {str(e)}")
    # -------------------------------------------------------------
    # Savings Potential: Calculate based on actual cost of idle resources
    savings_potential = 0.0
    if idle_data and account_config:
        # Get cost map for ECS resources (idle_data typically contains ECS instances)
        cost_map = _get_cost_map("ecs", account_config)

        # Calculate total cost of idle resources
        for idle_item in idle_data:
            instance_id = idle_item.get("instance_id") or idle_item.get("id")
            if instance_id:
                # Try to get real cost from cost_map
                cost = cost_map.get(instance_id)
                if cost is None:
                    # If not found, try to estimate from resource spec
                    spec = idle_item.get("spec", "")
                    if spec:
                        cost = _estimate_monthly_cost_from_spec(spec, "ecs")
                    else:
                        # Default fallback estimate
                        cost = 300  # Average ECS cost
                savings_potential += cost

        # 新增：累加停止实例的潜在节省（假设节省70%的磁盘/预留等费用）
        if stopped_instances:
            for stop_item in stopped_instances:
                instance_id = stop_item.get("id")
                if instance_id:
                    cost = cost_map.get(instance_id) or 300
                    savings_potential += cost * 0.7

        # Ensure savings potential doesn't exceed total cost
        if total_cost is not None:
            savings_potential = min(savings_potential, max(0.0, float(total_cost)) * 0.95)  # Cap at 95% of total cost

    # 如果成本趋势没有历史数据，则用"当前资源月度成本（折后优先）"作为统一口径的 total_cost
    if total_cost is None and account_config:
        estimated_total = 0.0
        for kind, resources in (("ecs", instances), ("rds", rds_list), ("redis", redis_list)):
            if not resources:
                continue
            costs = _get_cost_map(kind, account_config)
            for resource in resources:
                if isinstance(resource, dict):
                    rid, spec = resource.get("id"), resource.get("spec")
                else:
                    rid, spec = resource.id, resource.spec
                amount = costs.get(rid)
                if amount is None:
                    amount = _estimate_monthly_cost_from_spec(spec, kind)
                estimated_total += float(amount or 0)

        total_cost = round(float(estimated_total), 2)
        # 再做一次 savings cap（此时 total_cost 已可用）
        savings_potential = min(float(savings_potential), max(0.0, float(total_cost)) * 0.95) if total_cost else 0.0

    # 用账单全量口径覆盖 total_cost（更贴近真实账单）
    if billing_total_cost is not None:
        total_cost = round(float(billing_total_cost), 2)
        savings_potential = min(float(savings_potential), max(0.0, float(total_cost)) * 0.95) if total_cost else 0.0

    # 确保所有必需字段都有值（最终检查）
    if total_cost is None:
        total_cost = 0.0
    if trend is None or trend == "":
        trend = "数据不足"
    if trend_pct is None:
        trend_pct = 0.0
    if idle_count is None:
        idle_count = 0
    if total_resources is None:
        total_resources = 0
    if resource_breakdown is None:
        resource_breakdown = {"ecs": 0, "rds": 0, "redis": 0}
    if tag_coverage is None:
        tag_coverage = 0.0
    if alert_count is None:
        alert_count = 0
    if savings_potential is None:
        savings_potential = 0.0

    result_data = {
        "account": str(account),
        "total_cost": float(total_cost),
        "idle_count": int(idle_count),
        "cost_trend": str(trend),
        "trend_pct": float(trend_pct),
        "total_resources": int(total_resources),
        "resource_breakdown": dict(resource_breakdown),
        "ecs_running": int(ecs_running) if ecs_running is not None else 0,
        "ecs_stopped": int(ecs_stopped) if ecs_stopped is not None else 0,
        "alert_count": int(alert_count),
        "tag_coverage": round(float(tag_coverage), 2),
        "savings_potential": float(savings_potential),
    }

    # 保存到缓存（24小时有效）
    try:
        cache_manager = CacheManager(ttl_seconds=billing_ttl())
        cache_manager.set(resource_type="dashboard_summary", account_name=account, data=result_data)
        logger.info(f"✅ 缓存已保存: {account}")
        return result_data
    except Exception as e:
        logger.warning(f"⚠️ 保存缓存失败: {str(e)}")
        return result_data


def _get_global_resources_consistent(account_name: str, account_config, force_refresh: bool = False):
    """
    统一的全局资源获取函数，确保所有 Overview 接口看到的是同一份数据。
    支持 ECS, RDS, Redis 全地域扫描 + 账户级缓存。
    """
    cache_manager = CacheManager(ttl_seconds=3600)  # 1小时缓存
    cache_key = f"resource_list_{account_name}"

    if not force_refresh:
        cached_all = cache_manager.get(resource_type=cache_key, account_name=account_name)
        if cached_all:
            logger.info(f"♻️ 使用全局一致性资源缓存: {account_name}")
            return cached_all.get("instances", []), cached_all.get("rds", []), cached_all.get("redis", [])

    logger.info(f"🔍 开始全球资源扫描 (越过缓存: {force_refresh}) - 账号: {account_name}")
    from cloudlens.core.provider_factory import get_provider
    from cloudlens.core.services.analysis_service import AnalysisService

    # 1. 扫描 ECS
    all_regions = AnalysisService.regions_for(account_config)

    def fetch_ecs():
        res = []
        for r in all_regions:
            try:
                p = get_provider(account_config, r)
                count = p.check_instances_count()
                if count > 0:
                    region_instances = p.list_instances()
                    res.extend(region_instances)
                    logger.info(f"  [Scan ECS] 地域 {r}: 发现 {len(region_instances)} 个实例")
            except Exception as e:
                logger.debug(f"  [Scan ECS] 地域 {r} 失败: {e}")
        return res

    # 2. 扫描 RDS/Redis (这里简化为多线程或多地域)
    def fetch_rds():
        res = []
        for r in all_regions:
            try:
                p = get_provider(account_config, r)
                rds_list = p.list_rds()
                if rds_list:
                    res.extend(rds_list)
                    logger.info(f"  [Scan RDS] 地域 {r}: 发现 {len(rds_list)} 个实例")
            except Exception:
                logger.warning("区域 %s 资源查询失败", r, exc_info=True)
        return res

    def fetch_redis():
        res = []
        for r in all_regions:
            try:
                p = get_provider(account_config, r)
                redis_list = p.list_redis()
                if redis_list:
                    res.extend(redis_list)
                    logger.info(f"  [Scan Redis] 地域 {r}: 发现 {len(redis_list)} 个实例")
            except Exception:
                logger.warning("区域 %s 资源查询失败", r, exc_info=True)
        return res

    # 为了速度，使用线程池
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        f_ecs = executor.submit(fetch_ecs)
        f_rds = executor.submit(fetch_rds)
        f_redis = executor.submit(fetch_redis)

        instances = f_ecs.result()
        rds_list = f_rds.result()
        redis_list = f_redis.result()

    logger.info(f"✅ 全球扫描完成: ECS={len(instances)}, RDS={len(rds_list)}, Redis={len(redis_list)}")

    # 全为 0 时不写入缓存，避免因 API 失败或账号/地域问题导致的错误“0 台”被长期缓存（用户实际可能有实例）
    if len(instances) == 0 and len(rds_list) == 0 and len(redis_list) == 0:
        logger.warning("全球扫描结果全为 0，本次不缓存，下次请求将重新扫描")
        return instances, rds_list, redis_list

    # 序列化为 dict 以便缓存（使用增强后的 to_dict）
    data_to_cache = {
        "instances": [i.to_dict() if hasattr(i, "to_dict") else i for i in instances],
        "rds": [i.to_dict() if hasattr(i, "to_dict") else i for i in rds_list],
        "redis": [i.to_dict() if hasattr(i, "to_dict") else i for i in redis_list],
    }
    cache_manager.set(resource_type=cache_key, account_name=account_name, data=data_to_cache)

    return instances, rds_list, redis_list


def get_trend(
    account: Optional[str] = None,
    days: int = 30,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    granularity: Optional[str] = "daily",
    force_refresh: bool = False,
):
    """Get cost trend chart data（带24小时缓存）

    Args:
        account: 账号名称
        days: 查询天数，0表示获取所有历史数据（当start_date和end_date都提供时，此参数被忽略）
        start_date: 开始日期 YYYY-MM-DD格式
        end_date: 结束日期 YYYY-MM-DD格式
        granularity: 数据粒度，daily(按天) 或 monthly(按月)，默认daily
        force_refresh: 是否强制刷新缓存
    """
    if not account:
        raise HTTPException(status_code=400, detail="账号参数是必需的")

    # 验证granularity参数
    if granularity not in ["daily", "monthly"]:
        granularity = "daily"

    # 如果提供了日期范围，使用日期范围；否则使用days参数
    if start_date and end_date:
        cache_key = f"dashboard_trend_{granularity}_{start_date}_{end_date}"
    else:
        cache_key = f"dashboard_trend_{granularity}_{days}"

    # 初始化缓存管理器，TTL设置为24小时（86400秒）
    cache_manager = CacheManager(ttl_seconds=billing_ttl())

    # 尝试从缓存获取数据
    cached_result = None
    if not force_refresh:
        cached_result = cache_manager.get(resource_type=cache_key, account_name=account)

    # 如果缓存有效，直接使用缓存数据
    if cached_result is not None:
        return {
            **cached_result,
            "cached": True,
        }

    analyzer = CostTrendAnalyzer()
    try:
        # 如果提供了日期范围，计算days参数；否则使用传入的days
        if start_date and end_date:
            from datetime import datetime

            start = datetime.strptime(start_date, "%Y-%m-%d")
            end = datetime.strptime(end_date, "%Y-%m-%d")
            calculated_days = (end - start).days
            # 使用日期范围生成报告
            report = analyzer.generate_trend_report(account, calculated_days, start_date=start_date, end_date=end_date)
        else:
            # 如果granularity是monthly且days=0，直接按账期查询并聚合
            if granularity == "monthly" and days == 0:
                config = get_account(account)
                rows = BillRepository().monthly_totals(config)

                if not rows:
                    return {
                        "account": account,
                        "period_days": 0,
                        "granularity": granularity,
                        "analysis": {"error": "No cost history available"},
                        "chart_data": None,
                        "cost_by_type": {},
                        "cost_by_region": {},
                        "snapshots_count": 0,
                        "summary": None,
                        "cached": False,
                    }

                # 转换为图表数据格式
                monthly_chart_data = []
                for row in rows:
                    billing_cycle = row["billing_cycle"] if isinstance(row, dict) else row[0]
                    monthly_cost = float(row["monthly_cost"] or 0) if isinstance(row, dict) else float(row[1] or 0)
                    # 使用月初日期格式 YYYY-MM-01
                    year, month = map(int, billing_cycle.split("-"))
                    date_str = f"{year}-{month:02d}-01"
                    monthly_chart_data.append({"date": date_str, "total_cost": monthly_cost, "breakdown": {}})

                # 计算统计信息
                monthly_costs = [item["total_cost"] for item in monthly_chart_data]
                summary = {
                    "total_cost": sum(monthly_costs) if monthly_costs else 0,
                    "avg_monthly_cost": sum(monthly_costs) / len(monthly_costs) if monthly_costs else 0,
                    "max_monthly_cost": max(monthly_costs) if monthly_costs else 0,
                    "min_monthly_cost": min(monthly_costs) if monthly_costs else 0,
                    "trend": "平稳",
                    "trend_pct": 0.0,
                }

                # 如果有多个月份，计算趋势
                if len(monthly_costs) >= 2:
                    latest = monthly_costs[-1]
                    previous = monthly_costs[-2]
                    if previous > 0:
                        trend_pct = ((latest - previous) / previous) * 100
                        summary["trend_pct"] = round(trend_pct, 2)
                        if trend_pct > 5:
                            summary["trend"] = "上升"
                        elif trend_pct < -5:
                            summary["trend"] = "下降"

                result = {
                    "account": account,
                    "period_days": 0,
                    "granularity": granularity,
                    "chart_data": monthly_chart_data,
                    "summary": summary,
                    "cost_by_type": {},
                    "cost_by_region": {},
                    "snapshots_count": len(monthly_chart_data),
                    "cached": False,
                }

                # 保存到缓存
                cache_manager.set(resource_type=cache_key, account_name=account, data=result)
                return result
            else:
                report = analyzer.generate_trend_report(account, days)

        if "error" in report:
            # 趋势图常见的"无数据/数据不足"不应该作为服务端错误；
            # 返回 200 + 空 chart_data，前端可自然降级为"不展示趋势图"。
            err = report.get("error") or "No trend data"
            if err in ("No cost history available", "Insufficient data for trend analysis"):
                return {
                    "account": account,
                    "period_days": days,
                    "granularity": granularity,
                    "analysis": {"error": err},
                    "chart_data": None,
                    "cost_by_type": {},
                    "cost_by_region": {},
                    "snapshots_count": 0,
                    "summary": None,
                    "cached": False,
                }
            raise HTTPException(status_code=404, detail=err)

        # 转换数据格式以支持新的前端需求
        chart_data = report.get("chart_data", {})
        dates = chart_data.get("dates", [])
        costs = chart_data.get("costs", [])

        # 根据granularity转换数据格式
        if granularity == "monthly":
            # 按月聚合数据
            monthly_data = {}
            for i, date in enumerate(dates):
                # 提取月份（YYYY-MM格式）
                if len(date) >= 7:
                    month_key = date[:7]  # YYYY-MM
                elif len(date) == 10:
                    month_key = date[:7]  # YYYY-MM-DD -> YYYY-MM
                else:
                    # 如果日期格式不对，尝试解析
                    try:
                        from datetime import datetime

                        date_obj = datetime.strptime(date, "%Y-%m-%d")
                        month_key = date_obj.strftime("%Y-%m")
                    except (ValueError, TypeError):
                        month_key = date[:7] if len(date) >= 7 else date

                if month_key not in monthly_data:
                    monthly_data[month_key] = {
                        "date": f"{month_key}-01",  # 使用月初日期格式 YYYY-MM-01
                        "total_cost": 0,
                        "breakdown": {},
                    }
                monthly_data[month_key]["total_cost"] += costs[i] if i < len(costs) else 0

                # 如果有资源类型分解，也聚合
                cost_by_type = report.get("cost_by_type", {})
                if cost_by_type and isinstance(cost_by_type, dict):
                    for type_name, type_cost in cost_by_type.items():
                        if type_name not in monthly_data[month_key]["breakdown"]:
                            monthly_data[month_key]["breakdown"][type_name] = 0
                        # 简化：平均分配（实际应该按日期计算）
                        monthly_data[month_key]["breakdown"][type_name] += type_cost / len(dates) if dates else 0

            # 转换为列表格式，并按日期排序（从早到晚）
            chart_data_list = sorted(monthly_data.values(), key=lambda x: x["date"])

            # 计算月度统计
            monthly_costs = [item["total_cost"] for item in chart_data_list]
            summary = {
                "total_cost": sum(monthly_costs) if monthly_costs else 0,
                "avg_monthly_cost": sum(monthly_costs) / len(monthly_costs) if monthly_costs else 0,
                "max_monthly_cost": max(monthly_costs) if monthly_costs else 0,
                "min_monthly_cost": min(monthly_costs) if monthly_costs else 0,
                "trend": report.get("analysis", {}).get("trend", "平稳"),
                "trend_pct": report.get("analysis", {}).get("total_change_pct", 0.0),
            }
        else:
            # 按天数据（保持原有格式，但转换为新格式）
            chart_data_list = []
            for i, date in enumerate(dates):
                item = {"date": date, "total_cost": costs[i] if i < len(costs) else 0, "breakdown": {}}

                # 如果有资源类型分解，添加到breakdown
                cost_by_type = report.get("cost_by_type", {})
                if cost_by_type and isinstance(cost_by_type, dict):
                    # 简化：平均分配（实际应该从快照数据中提取）
                    for type_name, type_cost in cost_by_type.items():
                        item["breakdown"][type_name] = type_cost / len(dates) if dates else 0

                chart_data_list.append(item)

            # 计算日统计
            daily_costs = [item["total_cost"] for item in chart_data_list]
            summary = {
                "total_cost": sum(daily_costs) if daily_costs else 0,
                "avg_daily_cost": sum(daily_costs) / len(daily_costs) if daily_costs else 0,
                "max_daily_cost": max(daily_costs) if daily_costs else 0,
                "min_daily_cost": min(daily_costs) if daily_costs else 0,
                "trend": report.get("analysis", {}).get("trend", "平稳"),
                "trend_pct": report.get("analysis", {}).get("total_change_pct", 0.0),
            }

        # 构建新的响应格式
        result = {
            "account": account,
            "period_days": days,
            "granularity": granularity,
            "chart_data": chart_data_list,
            "summary": summary,
            "cost_by_type": report.get("cost_by_type", {}),
            "cost_by_region": report.get("cost_by_region", {}),
            "snapshots_count": report.get("snapshots_count", 0),
            "cached": False,
        }

        # 保存到缓存（24小时有效）
        cache_manager.set(resource_type=cache_key, account_name=account, data=result)

        return result
    except HTTPException:
        # 不要把 4xx 再包装成 500，否则前端只能看到 "Internal Server Error"
        raise
    except Exception as e:
        logger.exception(f"获取成本趋势失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))
