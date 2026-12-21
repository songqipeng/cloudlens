#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
成本分析API

提供以下功能：
- 成本概览 (MoM/YoY对比)
- 成本构成分析
- 预算管理
"""

from cloudlens.core.billing.overview import get_billing_overview_from_db as _get_billing_overview_from_db
from fastapi import APIRouter, HTTPException, Query
from typing import List, Dict, Optional, Any
from datetime import date, datetime, timedelta
from web.backend.services import verified_costs
import logging

from cloudlens.core.cache import CacheManager
from cloudlens.runtime_config import billing_ttl
import uuid

logger = logging.getLogger(__name__)

# 创建路由器
router = APIRouter(prefix="/api")


# ==================== 辅助函数 ====================

from web.backend.api.dependencies import get_account, get_provider_for_account as _get_provider_for_account


def _get_billing_cycle_default() -> str:
    """获取默认账期（当前月份）"""
    return datetime.now().strftime("%Y-%m")


from cloudlens.providers.aliyun.billing import query_bill_overview as _bss_query_bill_overview
from cloudlens.providers.aliyun.billing import query_instance_bill as _bss_query_instance_bill
from web.backend.services.cost_service import CostService, get_billing_overview_totals as _get_billing_overview_totals


@router.get("/cost/explore")
def explore_cost(account: str, start: Optional[date]=None, end: Optional[date]=None,
                 prior: Optional[date]=None, dimension: str="product_name",
                 search: str=Query("",max_length=200)):
    data=verified_costs.explore(get_account(account),start,end,prior,dimension,search)
    return {"success":True,"data":data}


@router.get("/cost/overview")
def get_cost_overview(
    account: Optional[str] = None,
    force_refresh: bool = Query(False, description="强制刷新缓存")
):
    """获取成本概览（优先账单口径，带24小时缓存）"""
    account_config = get_account(account)
    snap=verified_costs.snapshot(account_config)
    if snap:
        report = verified_costs.overview(snap, include_outlook=True)
        report["management"] = verified_costs.management(snap, account_config)
        return {"success": True, "data": report, "cached": False}
    account_name = account_config.name
    cache_manager = CacheManager(ttl_seconds=billing_ttl())

    now = datetime.now()
    key = now.strftime("cost_comparison_%Y-%m-%d")
    if not force_refresh:
        cached = cache_manager.get(resource_type=key, account_name=account_name)
        if cached is not None:
            return {"success": True, "data": cached, "cached": True}

    try:
        result = CostService(cache=cache_manager).comparison(account_config, now, force_refresh)
        cache_manager.set(resource_type=key, account_name=account_name, data=result)
        return {"success": True, "data": result, "cached": False}
    except Exception as e:
        logger.error(f"❌ 获取成本概览失败: {str(e)}", exc_info=True)
        return {
            "success": False,
            "error": str(e),
            "data": {
                "current_month": 0,
                "last_month": 0,
                "yoy": 0,
                "mom": 0,
            },
            "cached": False,
        }


@router.get("/cost/attribution")
def get_cost_attribution(
    account: Optional[str] = None,
    current_cycle: Optional[str] = Query(None, description="当前账期 YYYY-MM，默认上一个自然月"),
    compare_cycle: Optional[str] = Query(None, description="对比账期 YYYY-MM"),
    compare_type: str = Query("mom", description="对比类型：mom / yoy / custom"),
):
    """对比两个账期的账单，拆解成本变化原因。

    只读本地 bill_items，不调用云厂商写接口。多云账单只要落入同一张表即可复用。
    """
    account_config = get_account(account)
    account_name = account_config.name
    access_key_id = account_config.access_key_id if account_config else None

    try:
        from cloudlens.core.cost_attribution import CostAttributionEngine

        engine = CostAttributionEngine()
        report = engine.analyze(
            account_name=account_name,
            current_cycle=current_cycle,
            compare_cycle=compare_cycle,
            compare_type=compare_type,
            access_key_id=access_key_id,
        )
        return {
            "success": True,
            "data": report,
        }
    except ValueError as e:
        logger.error("成本归因参数错误: %s", e)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("成本归因分析失败")
        raise HTTPException(status_code=500, detail=f"成本归因分析失败: {e}")


@router.get("/cost/breakdown")
def get_cost_breakdown(
    account: Optional[str] = None,
    force_refresh: bool = Query(False, description="强制刷新缓存"),
    billing_cycle: Optional[str] = Query(None, description="账期 yyyy-MM，默认当月"),
):
    """获取成本构成（优先账单口径，带24小时缓存）"""
    account_config = get_account(account)
    account_name = account_config.name
    if not billing_cycle:
        snap=verified_costs.snapshot(account_config)
        if snap:
            return {"success":True,"data":verified_costs.breakdown(snap),"cached":False}
    billing_cycle = billing_cycle or _get_billing_cycle_default()
    cache_key = f"cost_breakdown_net_{billing_cycle}"

    # 初始化缓存管理器
    cache_manager = CacheManager(ttl_seconds=billing_ttl())

    # 尝试从缓存获取数据
    if not force_refresh:
        cached_result = cache_manager.get(
            resource_type=cache_key,
            account_name=account_name
        )
        if cached_result is not None:
            return {
                "success": True,
                "data": cached_result,
                "cached": True,
            }

    # 计算新数据

    try:
        totals = _get_billing_overview_totals(
            account_config,
            billing_cycle=billing_cycle, force_refresh=force_refresh
        )

        result_data = CostService.breakdown(totals)
        if not result_data["by_type"]:
            return {"success": True, "data": result_data, "cached": False}

        # 保存到缓存
        cache_manager.set(
            resource_type=cache_key,
            account_name=account_name,
            data=result_data
        )

        return {
            "success": True,
            "data": result_data,
            "cached": False,
        }
    except Exception as e:
        logger.exception("获取成本构成失败")
        raise HTTPException(status_code=502, detail="获取成本构成失败") from e


@router.get("/cost/budget")
def get_budget(account: Optional[str] = None):
    """获取预算信息"""
    from cloudlens.core.budget_manager import BudgetStorage
    from cloudlens.core.bill_storage import BillStorageManager
    
    account_config = get_account(account)
    account_name = account_config.name
    
    # 构造正确的 account_id 格式：{access_key_id[:10]}-{account_name}
    account_id = f"{account_config.access_key_id[:10]}-{account_config.name}"
    
    storage = BudgetStorage()
    budgets = storage.list_budgets(account_id=account_id)
    
    bill_storage = BillStorageManager()
    
    results = []
    total_monthly_budget = 0.0
    total_spent = 0.0
    
    for b in budgets:
        status = storage.calculate_budget_status(b, account_id, bill_storage)
        results.append({
            "budget": b.to_dict(),
            "status": status.to_dict()
        })
        if b.period == "monthly":
            total_monthly_budget += b.amount
            total_spent += status.spent

    return {
        "success": True,
        "data": {
            "budgets": results,
            "monthly_budget": round(total_monthly_budget, 2),
            "current_month_spent": round(total_spent, 2),
            "usage_rate": round((total_spent / total_monthly_budget * 100) if total_monthly_budget > 0 else 0, 2),
        }
    }


@router.post("/cost/budget")
def set_budget(budget_data: Dict[str, Any], account: Optional[str] = None):
    """设置或更新预算"""
    from cloudlens.core.budget_manager import BudgetStorage, Budget, AlertThreshold
    from datetime import datetime
    
    account_config = get_account(account)
    account_name = account_config.name
    account_id = f"{account_config.access_key_id[:10]}-{account_config.name}"
    
    storage = BudgetStorage()
    
    # 简单的默认逻辑：如果是设置总预算
    name = budget_data.get("name", "Default Monthly Budget")
    amount = float(budget_data.get("amount", 0))
    period = budget_data.get("period", "monthly")
    
    # 构建预算对象
    now = datetime.now()
    if period == "monthly":
        start_date = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        if now.month == 12:
            end_date = datetime(now.year + 1, 1, 1)
        else:
            end_date = datetime(now.year, now.month + 1, 1)
    else:
        # 简化处理
        start_date = now
        end_date = now + timedelta(days=30)

    # 检查是否已存在同名预算以决定是更新还是创建
    existing = storage.list_budgets(account_id=account_id)
    target_budget = None
    for b in existing:
        if b.name == name:
            target_budget = b
            break
            
    if target_budget:
        target_budget.amount = amount
        target_budget.period = period
        target_budget.start_date = start_date
        target_budget.end_date = end_date
        storage.update_budget(target_budget)
    else:
        new_budget = Budget(
            id=str(uuid.uuid4()),
            name=name,
            amount=amount,
            period=period,
            type="total",
            start_date=start_date,
            end_date=end_date,
            account_id=account_id,
            alerts=[
                AlertThreshold(percentage=80),
                AlertThreshold(percentage=100)
            ]
        )
        storage.create_budget(new_budget)
    
    return {
        "success": True,
        "message": "预算设置成功"
    }


from pydantic import BaseModel, Field
from fastapi import Depends
from decimal import Decimal
from web.backend.auth_middleware import get_current_username


class FinanceLimits(BaseModel):
    month: str
    resource: Optional[Decimal] = Field(...,gt=0,max_digits=16,decimal_places=2)
    cash: Optional[Decimal] = Field(...,gt=0,max_digits=16,decimal_places=2)
    threshold: int = Field(ge=1,le=100)


@router.get("/cost/finance")
def finance(account: str):
    from web.backend.services.finance_report import report
    config=get_account(account)
    snap=verified_costs.snapshot(config,True)
    if not snap:
        raise HTTPException(422,"仅支持阿里云")
    return {"data":report(snap,config)}


@router.post("/cost/finance/limits")
def finance_limits(account: str, limits: FinanceLimits, actor: str=Depends(get_current_username)):
    from cloudlens.core.billing.finance import TZ
    snap=verified_costs.snapshot(get_account(account),True)
    if not snap or limits.month!=str(snap[2])[:7]:
        raise HTTPException(422,"请刷新后设置当月预算")
    db,key=snap[:2]
    db.execute("""INSERT INTO finance_limits VALUES(%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE resource=VALUES(resource),cash=VALUES(cash),threshold=VALUES(threshold),
        actor=VALUES(actor),updated=VALUES(updated)""",
        (key,limits.month,limits.resource,limits.cash,limits.threshold,actor,datetime.now(TZ).replace(tzinfo=None)))
    return {"success":True}


class PaymentPlan(BaseModel):
    instance: str = Field(min_length=1,max_length=150)
    expires: date
    day: date
    amount: Optional[Decimal] = Field(...,gt=0,max_digits=16,decimal_places=2)


@router.post("/cost/finance/plan")
def save_plan(account: str, plan: PaymentPlan, actor: str=Depends(get_current_username)):
    from cloudlens.core.billing.finance import TZ
    from web.backend.services.finance_report import calendar
    config=get_account(account)
    snap=verified_costs.snapshot(config,True)
    if not snap:
        raise HTTPException(422,"仅支持阿里云")
    db,key,today=snap[:3]
    if plan.amount is None:
        db.execute("DELETE FROM finance_plans WHERE scope=%s AND instance=%s AND expires=%s",
                   (key,plan.instance,plan.expires))
    else:
        schedule=calendar(db,key,config,today)
        if not today<=plan.day<=plan.expires or not schedule or not any(
                x["instance"]==plan.instance and x["expires"]==plan.expires for x in schedule["entries"]):
            raise HTTPException(422,"请核对最新实例、付款日及到期日")
        db.execute("""INSERT INTO finance_plans VALUES(%s,%s,%s,%s,%s,%s,%s)
            ON DUPLICATE KEY UPDATE pay_day=VALUES(pay_day),amount=VALUES(amount),
            actor=VALUES(actor),updated=VALUES(updated)""",
            (key,plan.instance,plan.expires,plan.day,plan.amount,actor,datetime.now(TZ).replace(tzinfo=None)))
    return {"success":True}


@router.get("/cost/resource-review")
def resource_review(account: str):
    from cloudlens.core.services.resource_review import scope
    config=get_account(account)
    if config.provider!="aliyun":
        raise HTTPException(422,"仅支持阿里云")
    return {"data":CacheManager().get(scope(config),config.name)}


@router.post("/cost/resource-review")
def refresh_review(account: str):
    from web.backend.services.resource_review import refresh
    return {"data":refresh(get_account(account))}


def _resource_sizing(account, instance, product, compare):
    from cloudlens.core.services.resource_review import scope
    from cloudlens.core.bill_sync import TZ
    config=get_account(account)
    if config.provider!="aliyun":
        raise HTTPException(422,"仅支持阿里云")
    report=CacheManager().get(scope(config),config.name)
    if not report or not 1<=(datetime.now(TZ).date()-date.fromisoformat(report["through"])).days<=2:
        raise HTTPException(409,"请刷新监控")
    row=next((r for r in report["items"] if r["product"]==product and r["instance"]==instance),None)
    if not row:
        raise HTTPException(404,"未找到该账号的资源实例")
    try:
        return {"data":compare(config,row,date.fromisoformat(report["through"]))}
    except Exception:
        raise HTTPException(502,"暂时无法读取实例规格及报价") from None


@router.get("/cost/slb-review")
def slb_review(account: str, instance: str):
    from cloudlens.core.services.slb_review import review
    return _resource_sizing(account, instance, "slb", review)


@router.get("/cost/oss-lifecycle")
def oss_lifecycle(account: str, instance: str):
    from cloudlens.core.services.oss_lifecycle import inspect_bucket
    return _resource_sizing(account, instance, "oss", inspect_bucket)


@router.get("/cost/eip-pricing")
def eip_pricing(account: str, instance: str):
    from cloudlens.core.services.eip_pricing import compare
    return _resource_sizing(account, instance, "eip", compare)


@router.get("/cost/redis-sizing")
def redis_sizing(account: str, instance: str):
    from cloudlens.core.services.redis_sizing import compare
    return _resource_sizing(account, instance, "kvstore", compare)


@router.get("/cost/rds-sizing")
def rds_sizing(account: str, instance: str):
    from cloudlens.core.services.rds_sizing import compare
    return _resource_sizing(account, instance, "rds", compare)


@router.get("/cost/ecs-sizing")
def ecs_sizing(account: str, instance: str):
    from cloudlens.core.services.utilization import cache_type
    from cloudlens.core.services.ecs_sizing import compare
    from cloudlens.core.bill_sync import TZ
    config=get_account(account)
    if config.provider!="aliyun":
        raise HTTPException(422,"仅支持阿里云")
    fleet=CacheManager().get(cache_type(config),config.name)
    if not fleet or not 0<=(datetime.now(TZ)-datetime.fromisoformat(fleet["checked"])).total_seconds()<=86400:
        raise HTTPException(409,"请刷新 ECS 扫描")
    row=next((r for r in fleet["items"] if r["instance_id"]==instance),None)
    if not row:
        raise HTTPException(404,"未找到该账号的 ECS 实例")
    try:
        return {"data":compare(config,row)}
    except Exception:
        raise HTTPException(502,"暂时无法获取 ECS 规格或监控")


@router.get("/cost/snapshot-review")
def snapshot_review(account: str, region: str = Query(pattern=r"^[a-z]{2}-[a-z0-9-]{2,35}$"),
                    keep: int = Query(2, ge=1, le=1000), days: int = Query(30, ge=1, le=36500)):
    from cloudlens.core.services.snapshot_policy import scan
    config = get_account(account)
    if config.provider != "aliyun":
        raise HTTPException(422, "仅支持阿里云")
    try:
        return {"data": scan(config, region, keep, days)}
    except Exception:
        raise HTTPException(502, "快照清单不完整，请核对地域及权限") from None


@router.get("/cost/package-review")
def package_review(account: str):
    from cloudlens.core.services.package_review import packages
    config = get_account(account)
    if config.provider != "aliyun":
        raise HTTPException(422, "仅支持阿里云")
    try:
        return {"data": packages(config)}
    except Exception:
        raise HTTPException(502, "资源包清单不完整") from None
