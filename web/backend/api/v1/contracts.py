# -*- coding: utf-8 -*-
"""框架合同 API：上传 PDF、确认发布、多版本管理"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from web.backend.api_base import handle_api_error
from web.backend.auth_middleware import get_current_username
from cloudlens.core.config import ConfigManager
from cloudlens.core.framework_contract import (
    FrameworkContractStore,
    parse_framework_contract_pdf,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


class ContractUpdateBody(BaseModel):
    title: Optional[str] = None
    contract_no: Optional[str] = None
    cloud_uid: Optional[str] = None
    effective_from: Optional[str] = None
    effective_to: Optional[str] = None
    status: Optional[str] = None
    priority: Optional[int] = None
    notes: Optional[str] = None
    rules: Optional[Dict[str, Any]] = None


class ContractCreateBody(BaseModel):
    title: Optional[str] = "手工框架规则"
    contract_no: Optional[str] = None
    cloud_uid: Optional[str] = None
    effective_from: Optional[str] = None
    effective_to: Optional[str] = None
    status: str = "draft"
    priority: int = 0
    notes: Optional[str] = None
    rules: Dict[str, Any] = Field(default_factory=dict)


def _require_account(account: Optional[str]) -> str:
    cm = ConfigManager()
    if not account:
        accounts = cm.list_accounts()
        if not accounts:
            raise HTTPException(status_code=404, detail="未配置账号")
        account = accounts[0].name
    if not cm.get_account(account):
        raise HTTPException(status_code=404, detail=f"账号不存在: {account}")
    return account


@router.get("/contracts")
def list_contracts(
    account: Optional[str] = Query(None),
    billing_cycle: Optional[str] = Query(None, description="账期 YYYY-MM，用于标注当前生效合同"),
):
    try:
        account_name = _require_account(account)
        store = FrameworkContractStore()
        items = store.list_contracts(account_name)
        active = store.get_active_for_period(account_name, billing_cycle)
        return {
            "success": True,
            "data": {
                "contracts": items,
                "active_contract_id": active.get("id") if active else None,
                "billing_cycle": billing_cycle,
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        raise handle_api_error(e, "list_contracts")


@router.get("/contracts/{contract_id}")
def get_contract(contract_id: str):
    try:
        store = FrameworkContractStore()
        row = store.get_contract(contract_id)
        if not row:
            raise HTTPException(status_code=404, detail="合同不存在")
        return {"success": True, "data": row}
    except HTTPException:
        raise
    except Exception as e:
        raise handle_api_error(e, "get_contract")


@router.post("/contracts/parse-pdf")
async def parse_contract_pdf(
    account: str = Form(...),
    file: UploadFile = File(...),
    preview: bool = Form(False),
    renewals: bool = Form(False),
):
    """上传 PDF → 解析预填 → 保存为 draft（需再调用 publish 确认）"""
    try:
        account_name = _require_account(account)
        if not file.filename or not file.filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="请上传 PDF 文件")
        raw = await file.read(25 * 1024 * 1024 + 1)
        if not raw:
            raise HTTPException(status_code=400, detail="空文件")
        if len(raw) > 25 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="PDF 超过 25MB")

        from starlette.concurrency import run_in_threadpool

        parsed = await run_in_threadpool(parse_framework_contract_pdf, raw)
        if preview:
            from cloudlens.core.framework_contract.terms import mixed_orders
            from cloudlens.core.database import DatabaseFactory
            from cloudlens.core.framework_contract.terms import preview_charges

            config = ConfigManager().get_account(account_name)
            scope = f"{config.access_key_id[:10]}-{config.name}"
            db = DatabaseFactory.create_adapter("mysql")
            if renewals is True:
                from cloudlens.core.cache import CacheManager
                from cloudlens.core.services.renewals import report_with_parts
                from cloudlens.core.services.utilization import cache_type

                fleet = await run_in_threadpool(CacheManager(ttl_seconds=86400).get,
                                               resource_type=cache_type(config), account_name=account_name)
                if not fleet:
                    raise HTTPException(status_code=409, detail="请先刷新 ECS 扫描")
                rows = await run_in_threadpool(report_with_parts, db, config, fleet, [parsed])
                return {"success": True, "data": {"rows": rows, "checked": fleet["checked"]}}
            charges = await run_in_threadpool(preview_charges, db, scope, parsed)
            mixed = await run_in_threadpool(mixed_orders, db, scope, parsed)
            return {"success": True, "data": {
                "rules": parsed["rules"], "warnings": parsed["warnings"], "charges": charges, "mixed": mixed,
                "start": max(parsed.get("effective_from") or "", parsed["rules"].get("pricing_from") or ""),
                "end": parsed.get("effective_to"),
            }}
        store = FrameworkContractStore()
        draft = store.create_draft_from_parse(
            account_name=account_name,
            parsed=parsed,
            pdf_bytes=raw,
            pdf_name=file.filename,
        )
        return {
            "success": True,
            "data": {
                "contract": draft,
                "warnings": parsed.get("warnings") or [],
                "preview_excerpt": parsed.get("preview_excerpt") or "",
                "message": "已解析为草稿，请核对规则后点击「确认发布」",
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        raise handle_api_error(e, "parse_contract_pdf")


@router.post("/contracts")
def create_contract(body: ContractCreateBody, account: Optional[str] = Query(None)):
    try:
        account_name = _require_account(account)
        store = FrameworkContractStore()
        payload = body.model_dump()
        # 直接创建 active 必须走 publish，保证同账号互斥
        want_active = payload.get("status") == "active"
        if want_active:
            payload["status"] = "draft"
        row = store.create_manual(account_name, payload)
        if want_active:
            rules = row.get("rules") or {}
            if not (rules.get("products") or []):
                raise HTTPException(
                    status_code=400, detail="规则中无覆盖产品，无法直接设为生效"
                )
            row = store.publish(row["id"])
        return {"success": True, "data": row}
    except HTTPException:
        raise
    except Exception as e:
        raise handle_api_error(e, "create_contract")


@router.put("/contracts/{contract_id}")
def update_contract(contract_id: str, body: ContractUpdateBody):
    try:
        store = FrameworkContractStore()
        payload = {k: v for k, v in body.model_dump().items() if v is not None}
        if "rules" in body.model_dump(exclude_unset=True):
            payload["rules"] = body.rules
        # 设为 active 统一走 publish，避免绕过互斥产生多份生效合同
        want_active = payload.pop("status", None) == "active"
        if payload:
            row = store.update_contract(contract_id, payload)
        else:
            row = store.get_contract(contract_id)
            if not row:
                raise HTTPException(status_code=404, detail="合同不存在")
        if want_active:
            rules = (row or {}).get("rules") or {}
            if not (rules.get("products") or []):
                raise HTTPException(
                    status_code=400, detail="规则中无覆盖产品，请先编辑补充后再发布"
                )
            row = store.publish(contract_id)
        return {"success": True, "data": row}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise handle_api_error(e, "update_contract")


@router.post("/contracts/{contract_id}/publish")
def publish_contract(contract_id: str):
    """人工确认后发布为 active"""
    try:
        store = FrameworkContractStore()
        row = store.get_contract(contract_id)
        if not row:
            raise HTTPException(status_code=404, detail="合同不存在")
        rules = row.get("rules") or {}
        if not (rules.get("products") or []):
            raise HTTPException(status_code=400, detail="规则中无覆盖产品，请先编辑补充后再发布")
        published = store.publish(contract_id)
        return {
            "success": True,
            "data": published,
            "message": "已发布；同账号其它生效合同已自动归档，扫描将使用此合同",
        }
    except HTTPException:
        raise
    except Exception as e:
        raise handle_api_error(e, "publish_contract")


@router.post("/contracts/{contract_id}/archive")
def archive_contract(contract_id: str):
    try:
        store = FrameworkContractStore()
        if not store.get_contract(contract_id):
            raise HTTPException(status_code=404, detail="合同不存在")
        return {"success": True, "data": store.archive(contract_id)}
    except HTTPException:
        raise
    except Exception as e:
        raise handle_api_error(e, "archive_contract")


@router.get("/contracts/{contract_id}/pdf")
def download_contract_pdf(contract_id: str):
    """下载合同来源 PDF（若已上传）。"""
    try:
        store = FrameworkContractStore()
        row = store.get_contract(contract_id)
        if not row:
            raise HTTPException(status_code=404, detail="合同不存在")
        pdf_path = row.get("source_pdf_path")
        if not pdf_path:
            raise HTTPException(status_code=404, detail="该合同无关联 PDF")
        path = Path(pdf_path)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="PDF 文件不存在或已被删除")
        filename = row.get("source_pdf_name") or path.name
        return FileResponse(
            path=str(path),
            media_type="application/pdf",
            filename=filename,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise handle_api_error(e, "download_contract_pdf")


@router.delete("/contracts/{contract_id}")
def delete_contract(contract_id: str):
    try:
        store = FrameworkContractStore()
        store.delete_contract(contract_id)
        return {"success": True}
    except Exception as e:
        raise handle_api_error(e, "delete_contract")


@router.get("/contracts/billing/parts")
def subscription_parts(account: str, day: str, instance: str):
    """Read one instance's subscription items without replacing synchronized daily totals."""
    from datetime import date
    from cloudlens.core.bill_fetcher import BillFetcher
    from cloudlens.core.database import DatabaseFactory

    try:
        stamp = date.fromisoformat(day).isoformat()
    except ValueError:
        raise HTTPException(422, "账单日期无效")
    if not account or not instance:
        raise HTTPException(422, "请指定账号和实例")
    config = ConfigManager().get_account(_require_account(account))
    scope = f"{config.access_key_id[:10]}-{config.name}"
    db = DatabaseFactory.create_adapter("mysql")
    if not db.query_one(
        """SELECT 1 FROM bill_items WHERE account_id=%s AND billing_date=%s AND instance_id=%s
        AND subscription_type='Subscription' AND currency='CNY' LIMIT 1""", (scope,stamp,instance)
    ):
        raise HTTPException(404, "未找到对应的订阅账单")
    try:
        records = BillFetcher(config.access_key_id,config.access_key_secret).fetch_instance_bill(
            stamp[:7],billing_date=stamp,granularity="DAILY",strict=True,subscription_items=True,page_size=100)
    except Exception:
        raise HTTPException(502, "无法获取完整分项账单")
    parts = [
        {"item":r.get("BillingItem"), "spec":r.get("InstanceSpec"),
         "gross":r["PretaxGrossAmount"],"amount":r["PretaxAmount"]}
        for r in records if r.get("InstanceID")==instance and r.get("Currency")=="CNY"
        and r.get("SubscriptionType")=="Subscription" and r.get("PretaxGrossAmount") is not None
        and r.get("PretaxAmount") is not None
    ]
    if not parts:
        raise HTTPException(404,"云端未返回分项")
    return {"success":True,"data":parts}


@router.post("/contracts/billing/renewal-parts")
def refresh_renewal_parts(account: str = Form(...), checked: str = Form(...)):
    """Read only the latest order days for the current ECS scan."""
    from cloudlens.core.cache import CacheManager
    from cloudlens.core.services.renewals import report_with_parts
    from cloudlens.core.services.utilization import cache_type

    if not account.strip():
        raise HTTPException(422, "请指定账号")
    config = ConfigManager().get_account(_require_account(account))
    if config.provider != "aliyun":
        raise HTTPException(422, "仅支持阿里云 ECS")
    fleet = CacheManager().get(resource_type=cache_type(config), account_name=config.name)
    if not fleet or fleet.get("checked") != checked:
        raise HTTPException(409, "扫描已更新或过期，请刷新驾驶舱")
    store = FrameworkContractStore()
    active = [c for c in store.list_contracts(config.name) if c["status"] == "active"]
    from cloudlens.core.services.renewal_history import basis
    from cloudlens.core.services.renewal_watch import ensure_watch, watch_key

    ensure_watch(store.db)
    active, meta = basis(store.db, watch_key(config), active)
    rows = report_with_parts(store.db, config, fleet, active, refresh=True)
    return {"success": True, "data": {"rows": rows, "checked": checked}}


def _watch_context(account):
    from cloudlens.core.services.renewal_watch import ensure_watch, watch_key

    if not account.strip():
        raise HTTPException(422, "请指定账号")
    config = ConfigManager().get_account(_require_account(account))
    if config.provider != "aliyun":
        raise HTTPException(422, "仅支持阿里云 ECS")
    db = FrameworkContractStore().db
    ensure_watch(db)
    return db, config, watch_key(config)


@router.get("/contracts/watch/history")
def renewal_history(account: str):
    from cloudlens.core.services.renewal_history import history
    db, _, scope = _watch_context(account)
    return {"success": True, "data": history(db, scope)}


@router.post("/contracts/watch/version")
def select_watch_version(account: str = Form(...), expected: str = Form(...),
                         version: str = Form(...), file: Optional[UploadFile] = File(None),
                         actor: str = Depends(get_current_username)):
    from datetime import datetime
    from cloudlens.core.bill_sync import TZ
    from cloudlens.core.services.renewal_history import switch
    from cloudlens.core.services.renewal_watch import run_account, status

    db, config, _ = _watch_context(account)
    if status(db, config)["state"] == "disabled":
        raise HTTPException(409, "请先开启每日账单同步")
    raw = None
    if version == "upload":
        if not file or not (file.filename or "").lower().endswith(".pdf"):
            raise HTTPException(422, "请选择合同 PDF")
        raw = file.file.read(25 * 1024 * 1024 + 1)
        if not raw or len(raw) > 25 * 1024 * 1024:
            raise HTTPException(422, "PDF 为空或超过 25MB")
    elif version != "active" and (len(version) != 64 or any(c not in "0123456789abcdef" for c in version)):
        raise HTTPException(422, "无效的巡检版本")
    try:
        switch(db, config, version, expected, actor, raw, file.filename if file else None)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    try:
        run_account(db, config, datetime.now(TZ))
    except Exception as exc:
        logger.warning("巡检版本已切换，重新巡检失败: %s", type(exc).__name__)
    return {"success": True, "data": status(db, config)}


class WatchNote(BaseModel):
    run: int
    instance: str = Field(min_length=1, max_length=200)
    kind: str = Field(min_length=1, max_length=40)
    state: str
    note: str = Field(min_length=1, max_length=500)


@router.post("/contracts/watch/notes")
def record_watch_note(account: str, body: WatchNote, actor: str = Depends(get_current_username)):
    from cloudlens.core.services.renewal_history import add_note

    db, config, scope = _watch_context(account)
    try:
        add_note(db, scope, body.run, body.instance, body.kind, body.state, body.note, actor)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    from cloudlens.core.services.renewal_watch import status

    try:
        return {"success": True, "data": status(db, config)}
    except Exception:
        logger.warning("处理记录已保存，未能刷新巡检状态", exc_info=True)
        return {"success": True}
