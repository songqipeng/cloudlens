"""
成本分配API端点
"""

from uuid import uuid4
from fastapi import Depends
from web.backend.auth_middleware import get_current_username
from cloudlens.core.billing.ownership import ensure_history, log_change
from cloudlens.core.enterprise import transaction
from pydantic import StrictInt
from cloudlens.core.billing.ownership import FIELDS, read_rules
from cloudlens.core.database import DatabaseFactory
from fastapi import APIRouter, HTTPException, Query
from typing import Optional, Dict, Any, List
from pydantic import BaseModel
import logging
import json

from cloudlens.core.cost_allocation import (
    CostAllocationStorage, CostAllocator, AllocationRule, AllocationMethod
)
from cloudlens.core.bill_storage import BillStorageManager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/cost-allocation", tags=["cost-allocation"])

# 初始化存储和服务（延迟初始化，避免导入时连接MySQL）
_allocation_storage = None
_allocator = None

def _get_allocation_storage():
    """获取成本分配存储管理器（懒加载）"""
    global _allocation_storage
    if _allocation_storage is None:
        _allocation_storage = CostAllocationStorage()
    return _allocation_storage

def _get_allocator():
    """获取成本分配器（懒加载）"""
    global _allocator
    if _allocator is None:
        _allocator = CostAllocator(_get_allocation_storage(), "data/bills.db")
    return _allocator


# Pydantic模型
class AllocationRuleRequest(BaseModel):
    name: str
    description: Optional[str] = None
    method: str = AllocationMethod.EQUAL.value
    account_id: Optional[str] = None
    service_filter: Optional[str] = None
    tag_filter: Optional[str] = None
    date_range: Optional[str] = None
    allocation_targets: Optional[str] = None
    allocation_weights: Optional[str] = None
    enabled: bool = True


# API端点
def _allocation_account_id(account: Optional[str]) -> Optional[str]:
    if not account:
        return None
    from cloudlens.core.config import ConfigManager

    config = ConfigManager().get_account(account)
    if not config:
        raise HTTPException(status_code=404, detail="Account not found")
    return f"{config.access_key_id[:10]}-{config.name}"


@router.get("/rules")
def list_allocation_rules(
    account: Optional[str] = None,
    enabled_only: bool = Query(False, description="仅返回启用的规则")
) -> Dict[str, Any]:
    """获取成本分配规则列表"""
    account_id = _allocation_account_id(account)
    try:
        rules = _get_allocation_storage().list_rules(account_id=account_id, enabled_only=enabled_only)
        
        return {
            "success": True,
            "data": [
                {
                    "id": rule.id,
                    "name": rule.name,
                    "description": rule.description,
                    "method": rule.method,
                    "account_id": rule.account_id,
                    "enabled": rule.enabled,
                    "created_at": rule.created_at.isoformat() if rule.created_at else None,
                    "updated_at": rule.updated_at.isoformat() if rule.updated_at else None
                }
                for rule in rules
            ]
        }
    except Exception as e:
        logger.error(f"获取成本分配规则列表失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"获取成本分配规则列表失败: {str(e)}")


@router.get("/rules/{rule_id}")
def get_allocation_rule(rule_id: str) -> Dict[str, Any]:
    """获取成本分配规则详情"""
    try:
        rule = _get_allocation_storage().get_rule(rule_id)
        if not rule:
            raise HTTPException(status_code=404, detail=f"成本分配规则 {rule_id} 不存在")
        
        return {
            "success": True,
            "data": {
                "id": rule.id,
                "name": rule.name,
                "description": rule.description,
                "method": rule.method,
                "account_id": rule.account_id,
                "service_filter": rule.service_filter,
                "tag_filter": rule.tag_filter,
                "date_range": rule.date_range,
                "allocation_targets": rule.allocation_targets,
                "allocation_weights": rule.allocation_weights,
                "enabled": rule.enabled,
                "created_at": rule.created_at.isoformat() if rule.created_at else None,
                "updated_at": rule.updated_at.isoformat() if rule.updated_at else None
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取成本分配规则详情失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"获取成本分配规则详情失败: {str(e)}")


@router.post("/rules")
def create_allocation_rule(req: AllocationRuleRequest, account: Optional[str] = None) -> Dict[str, Any]:
    """创建成本分配规则"""
    try:
        account_id = req.account_id
        if not account_id and account:
            from cloudlens.core.config import ConfigManager
            cm = ConfigManager()
            account_config = cm.get_account(account)
            if account_config:
                account_id = f"{account_config.access_key_id[:10]}-{account}"
        
        rule = AllocationRule(
            id="",  # 将在存储时生成
            name=req.name,
            description=req.description,
            method=req.method,
            account_id=account_id,
            service_filter=req.service_filter,
            tag_filter=req.tag_filter,
            date_range=req.date_range,
            allocation_targets=req.allocation_targets,
            allocation_weights=req.allocation_weights,
            enabled=req.enabled
        )
        
        rule_id = _get_allocation_storage().create_rule(rule)
        rule.id = rule_id
        
        return {
            "success": True,
            "data": {
                "id": rule.id,
                "name": rule.name,
                "method": rule.method
            }
        }
    except Exception as e:
        logger.error(f"创建成本分配规则失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"创建成本分配规则失败: {str(e)}")


@router.put("/rules/{rule_id}")
def update_allocation_rule(rule_id: str, req: AllocationRuleRequest) -> Dict[str, Any]:
    """更新成本分配规则"""
    try:
        existing_rule = _get_allocation_storage().get_rule(rule_id)
        if not existing_rule:
            raise HTTPException(status_code=404, detail=f"成本分配规则 {rule_id} 不存在")
        
        rule = AllocationRule(
            id=rule_id,
            name=req.name,
            description=req.description,
            method=req.method,
            account_id=req.account_id or existing_rule.account_id,
            service_filter=req.service_filter,
            tag_filter=req.tag_filter,
            date_range=req.date_range,
            allocation_targets=req.allocation_targets,
            allocation_weights=req.allocation_weights,
            enabled=req.enabled,
            created_at=existing_rule.created_at
        )
        
        success = _get_allocation_storage().update_rule(rule)
        if not success:
            raise HTTPException(status_code=500, detail="更新成本分配规则失败")
        
        return {
            "success": True,
            "data": {
                "id": rule.id,
                "name": rule.name
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"更新成本分配规则失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"更新成本分配规则失败: {str(e)}")


@router.delete("/rules/{rule_id}")
def delete_allocation_rule(rule_id: str) -> Dict[str, Any]:
    """删除成本分配规则"""
    try:
        success = _get_allocation_storage().delete_rule(rule_id)
        if not success:
            raise HTTPException(status_code=404, detail=f"成本分配规则 {rule_id} 不存在")
        
        return {
            "success": True,
            "message": "成本分配规则已删除"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"删除成本分配规则失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"删除成本分配规则失败: {str(e)}")


@router.post("/rules/{rule_id}/execute")
def execute_allocation(rule_id: str, account: Optional[str] = None) -> Dict[str, Any]:
    """执行成本分配"""
    try:
        rule = _get_allocation_storage().get_rule(rule_id)
        if not rule:
            raise HTTPException(status_code=404, detail=f"成本分配规则 {rule_id} 不存在")
        
        if not rule.enabled:
            raise HTTPException(status_code=400, detail="成本分配规则未启用")
        
        # 执行分配
        result = _get_allocator().allocate(rule)
        
        # 保存结果
        result_id = _get_allocation_storage().save_result(result)
        result.id = result_id
        
        return {
            "success": True,
            "data": {
                "id": result.id,
                "rule_id": result.rule_id,
                "rule_name": result.rule_name,
                "period": result.period,
                "total_cost": result.total_cost,
                "allocated_cost": result.allocated_cost,
                "unallocated_cost": result.unallocated_cost,
                "allocations": json.loads(result.allocations) if result.allocations else []
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"执行成本分配失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"执行成本分配失败: {str(e)}")


@router.get("/results")
def list_allocation_results(
    rule_id: Optional[str] = None,
    period: Optional[str] = None,
    limit: int = Query(100, ge=1, le=1000),
    account: Optional[str] = None,
) -> Dict[str, Any]:
    """获取成本分配结果列表"""
    account_id = _allocation_account_id(account)
    try:
        results = _get_allocation_storage().list_results(
            rule_id=rule_id, period=period, limit=limit, account_id=account_id
        )
        
        return {
            "success": True,
            "data": [
                {
                    "id": result.id,
                    "rule_id": result.rule_id,
                    "rule_name": result.rule_name,
                    "period": result.period,
                    "total_cost": result.total_cost,
                    "allocated_cost": result.allocated_cost,
                    "unallocated_cost": result.unallocated_cost,
                    "allocations": json.loads(result.allocations) if result.allocations else [],
                    "created_at": result.created_at.isoformat() if result.created_at else None
                }
                for result in results
            ]
        }
    except Exception as e:
        logger.error(f"获取成本分配结果列表失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"获取成本分配结果列表失败: {str(e)}")


@router.get("/results/{result_id}")
def get_allocation_result(result_id: str) -> Dict[str, Any]:
    """获取成本分配结果详情"""
    try:
        results = _get_allocation_storage().list_results(limit=1000)
        result = next((r for r in results if r.id == result_id), None)
        
        if not result:
            raise HTTPException(status_code=404, detail=f"成本分配结果 {result_id} 不存在")
        
        return {
            "success": True,
            "data": {
                "id": result.id,
                "rule_id": result.rule_id,
                "rule_name": result.rule_name,
                "period": result.period,
                "total_cost": result.total_cost,
                "allocated_cost": result.allocated_cost,
                "unallocated_cost": result.unallocated_cost,
                "allocations": json.loads(result.allocations) if result.allocations else [],
                "created_at": result.created_at.isoformat() if result.created_at else None
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取成本分配结果详情失败: {str(e)}")
        raise HTTPException(status_code=500, detail=f"获取成本分配结果详情失败: {str(e)}")








class SplitTarget(BaseModel):
    project: str
    department: str
    percent: StrictInt


class OwnershipRule(BaseModel):
    field_name: str
    source_value: str
    targets: List[SplitTarget]


def ownership_store(account):
    scope = _allocation_account_id(account)
    if not scope:
        raise HTTPException(422, "请选择账号")
    db = DatabaseFactory.create_adapter("mysql")
    return db, scope, read_rules(db, scope)


@router.get("/ownership")
def ownership(account: str):
    return {"success": True, "data": ownership_store(account)[2]}


@router.post("/ownership")
def add_ownership(rule: OwnershipRule, account: str, actor=Depends(get_current_username)):
    rule.source_value = rule.source_value.strip()
    if rule.field_name not in FIELDS or not 1 <= len(rule.source_value) <= 255:
        raise HTTPException(422, "无效的匹配条件")
    targets = []
    seen = set()
    for target in rule.targets:
        pair = target.project.strip(), target.department.strip()
        if pair in seen or target.percent <= 0 or any(not n or len(n)>100 or n=="未分配" for n in pair):
            raise HTTPException(422, "请检查分摊对象和比例")
        seen.add(pair)
        targets.append(dict(project=pair[0], department=pair[1], percent=target.percent))
    if sum(t["percent"] for t in targets) != 100:
        raise HTTPException(422, "比例合计必须为 100%")
    db, scope, _ = ownership_store(account)
    uid = uuid4().hex
    ensure_history(db)
    with transaction(db):
        db.execute("""INSERT INTO billing_ownership (id,scope,field_name,source_value,targets)
            VALUES (%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE id=id""",
            (uid, scope, rule.field_name, rule.source_value, json.dumps(targets)))
        if not db.query_one("SELECT id FROM billing_ownership WHERE id=%s AND scope=%s", (uid, scope)):
            raise HTTPException(409, "已有相同条件")
        log_change(db,scope,actor,"add",dict(id=uid,field_name=rule.field_name,source_value=rule.source_value,targets=targets))
    return {"success": True, "data": uid}


@router.delete("/ownership/{uid}")
def remove_ownership(uid: str, account: str, actor=Depends(get_current_username)):
    db, scope, _ = ownership_store(account)
    ensure_history(db)
    with transaction(db):
        row=db.query_one("SELECT id,field_name,source_value,targets FROM billing_ownership WHERE scope=%s AND id=%s FOR UPDATE",(scope,uid))
        if row:
            if isinstance(row["targets"],str):
                row["targets"]=json.loads(row["targets"])
            log_change(db,scope,actor,"remove",row)
            db.execute("DELETE FROM billing_ownership WHERE scope=%s AND id=%s", (scope, uid))
    return {"success": True}
