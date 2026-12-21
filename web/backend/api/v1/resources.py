#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
资源管理API模块 - 增强版（支持全资源跨区域扫描）
"""

from fastapi import APIRouter, HTTPException, Query
from typing import Dict, List, Optional, Any
from datetime import datetime
import logging
import concurrent.futures

from web.backend.api_base import handle_api_error
from cloudlens.core.config import ConfigManager, CloudAccount
from cloudlens.core.context import ContextManager
from cloudlens.core.cache import CacheManager
from cloudlens.models.resource import UnifiedResource, ResourceType, ResourceStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

from web.backend.api.dependencies import get_provider_for_account as _get_provider_for_account

from web.backend.services.resource_cost import (
    _get_cost_map, _estimate_monthly_cost, _estimate_monthly_cost_from_spec, _get_cost_map_from_billing,
)


def _fetch_resources_for_region(account_config: CloudAccount, region: str, resource_type: str) -> List[Any]:
    """在新地区中获取特定类型的资源"""
    from cloudlens.core.provider_factory import get_provider
    try:
        if account_config.provider != "aliyun" and resource_type not in ("ecs", "rds", "redis", "vpc"):
            return []
        region_provider = get_provider(account_config, region)
        
        if resource_type == "ecs":
            if region_provider.check_instances_count() > 0:
                return region_provider.list_instances()
        elif resource_type == "rds":
            return region_provider.list_rds()
        elif resource_type == "redis":
            return region_provider.list_redis()
        elif resource_type == "slb":
            return region_provider.list_slb() if hasattr(region_provider, "list_slb") else []
        elif resource_type == "nat":
            return region_provider.list_nat_gateways() if hasattr(region_provider, "list_nat_gateways") else []
        elif resource_type == "eip":
            return region_provider.list_eip() if hasattr(region_provider, "list_eip") else []
        elif resource_type == "vpc":
            vpcs = region_provider.list_vpcs()
            unified_vpcs = []
            for vpc in vpcs:
                vid = vpc.get("id") or vpc.get("VpcId")
                if vid:
                    unified_vpcs.append(UnifiedResource(
                        id=vid, 
                        name=vpc.get("name") or vid, 
                        resource_type=ResourceType.VPC, 
                        status=ResourceStatus.RUNNING, 
                        provider=account_config.provider,
                        region=vpc.get("region") or vpc.get("RegionId", region)
                    ))
            return unified_vpcs
        elif resource_type == "oss":
            # OSS is a global service, but list_buckets returns all buckets regardless of region endpoint.
            # To avoid N times duplication (where N is number of regions), we only fetch when region is "cn-hangzhou".
            if region == "cn-hangzhou":
                 return region_provider.list_buckets() if hasattr(region_provider, "list_buckets") else []
            return []
        elif resource_type == "disk":
            return region_provider.list_disks() if hasattr(region_provider, "list_disks") else []
        elif resource_type == "snapshot":
            return region_provider.list_snapshots() if hasattr(region_provider, "list_snapshots") else []
        elif resource_type == "mongodb":
            return region_provider.list_mongodb() if hasattr(region_provider, "list_mongodb") else []
        elif resource_type == "ack":
            # ACK 集群查询需要特殊处理（直接调用 API，不依赖数据库）
            try:
                from aliyunsdkcore.client import AcsClient
                from aliyunsdkcore.request import CommonRequest
                import json

                # 直接调用阿里云 API，不依赖 ACKAnalyzer（避免数据库初始化问题）
                client = AcsClient(account_config.access_key_id, account_config.access_key_secret, region)
                request = CommonRequest()
                request.set_domain(f"cs.{region}.aliyuncs.com")
                request.set_method("GET")  # 修复：使用 GET 方法
                request.set_version("2015-12-15")
                request.set_uri_pattern("/clusters")  # 修复：使用 URI 路径而不是 Action

                response = client.do_action_with_exception(request)
                data = json.loads(response)

                # 修复：API 返回的是直接的列表，不是包含 "clusters" 键的字典
                clusters = []
                if isinstance(data, list):
                    cluster_list = data
                elif isinstance(data, dict) and "clusters" in data:
                    cluster_list = data["clusters"]
                    if not isinstance(cluster_list, list):
                        cluster_list = [cluster_list]
                else:
                    cluster_list = []

                for cluster in cluster_list:
                    # 获取集群的实际区域（从 cluster.region_id 获取，如果没有则使用查询的区域）
                    cluster_region = cluster.get("region_id") or region
                    
                    # 只添加属于当前查询区域的集群（避免重复）
                    if cluster_region == region:
                        clusters.append({
                            "ClusterId": cluster.get("cluster_id", ""),
                            "Name": cluster.get("name", ""),
                            "ClusterType": cluster.get("cluster_type", ""),
                            "State": cluster.get("state", ""),
                            "RegionId": cluster_region,
                            "KubernetesVersion": cluster.get("current_version", ""),
                            "InitVersion": cluster.get("init_version", ""),
                            "NodeCount": cluster.get("size", 0),
                            "Created": cluster.get("created", ""),
                            "Updated": cluster.get("updated", ""),
                            "VpcId": cluster.get("vpc_id", ""),
                            "VSwitchId": cluster.get("vswitch_id", ""),
                            "SecurityGroupId": cluster.get("security_group_id", ""),
                            "ServiceDomainName": cluster.get("service_domain_name", ""),
                            "ExternalLoadBalancerId": cluster.get("external_loadbalancer_id", ""),
                            "ResourceGroupId": cluster.get("resource_group_id", ""),
                            "MasterUrl": cluster.get("master_url", ""),
                            "Tags": cluster.get("tags", []),
                            "Profile": cluster.get("profile", ""),
                            "MetaData": cluster.get("meta_data", ""),  # 包含插件、网络配置等详细信息
                            "RawData": cluster,  # 保存完整原始数据
                        })

                # 转换为 UnifiedResource
                # 转换为 UnifiedResource
                unified_clusters = []
                for cluster in clusters:
                    if isinstance(cluster, dict):
                        # ACKAnalyzer 返回的键是大写的：ClusterId, Name, State, ClusterType
                        cluster_id = cluster.get("ClusterId") or cluster.get("cluster_id") or cluster.get("id", "")
                        cluster_name = cluster.get("Name") or cluster.get("name") or cluster_id
                        cluster_state = cluster.get("State") or cluster.get("state", "")
                        cluster_type = cluster.get("ClusterType") or cluster.get("cluster_type", "-")

                        if cluster_id:  # 只有有效的 cluster_id 才添加
                            # 保存完整的 ACK 集群数据到 raw_data
                            raw_data = cluster.get("RawData", cluster)
                            unified_clusters.append(UnifiedResource(
                                id=cluster_id,
                                name=cluster_name,
                                resource_type=ResourceType.K8S,
                                status=ResourceStatus.RUNNING if cluster_state.lower() == "running" else ResourceStatus.STOPPED,
                                provider=account_config.provider,
                                region=region,
                                spec=cluster_type,
                                raw_data=raw_data,  # 保存完整原始数据
                                tags={tag.get("key", ""): tag.get("value", "") for tag in cluster.get("Tags", []) if isinstance(tag, dict)} if cluster.get("Tags") else {}
                            ))
                return unified_clusters
            except Exception as e:
                logger.warning(f"Failed to fetch ACK clusters in region {region}: {e}")
                import traceback
                logger.debug(f"ACK query error details: {traceback.format_exc()}")
                return []
            
    except Exception as e:
        logger.warning(f"Failed to fetch {resource_type} in region {region}: {e}")
    return []

def _resource_facets(rows):
    return {k: sorted({r[k] for r in rows if r.get(k)}) for k in ("status", "region")}


def _matching_resources(rows, query, status=None, region=None, sort_by=None, order="asc"):
    term = (query or "").strip().casefold()
    matches = [
        r for r in rows
        if (not status or r.get("status") == status)
        and (not region or r.get("region") == region)
        and (not term or any(term in str(r.get(k) or "").casefold() for k in ("id", "name", "region")))
    ]
    if sort_by in ("name", "cost", "status", "region"):
        matches.sort(key=lambda r: r.get(sort_by) or (0 if sort_by == "cost" else ""), reverse=order == "desc")
    return matches


@router.get("/resources/search/cached")
def search_cached_resources(q: str = Query(min_length=2, max_length=120), account: Optional[str] = None):
    """Search the authorized account's existing inventory without starting scans."""
    _, account_name = _get_provider_for_account(account)
    cache = CacheManager(ttl_seconds=86400)
    matches = []
    if len(q.strip()) >= 2:
        for kind in "ecs rds redis slb nat eip oss disk snapshot vpc mongodb ack".split():
            rows = cache.get(resource_type=kind, account_name=account_name) or []
            for row in _matching_resources(rows, q):
                if row.get("id"):
                    matches.append({"id": row["id"], "name": row.get("name"), "type": kind})
                if len(matches) >= 10:
                    return {"data": matches}
    return {"data": matches}


@router.get("/resources")
def list_resources(
    type: str = Query("ecs"),
    page: int = Query(1, ge=1),
    pageSize: int = Query(20, ge=1, le=100),
    account: Optional[str] = None,
    sortBy: Optional[str] = None,
    sortOrder: Optional[str] = Query("asc", pattern="^(asc|desc)$"),
    filter: Optional[str] = None,
    status: Optional[str] = None,
    region: Optional[str] = None,
    force_refresh: bool = Query(False),
):
    provider, account_name = _get_provider_for_account(account)
    cache_manager = CacheManager(ttl_seconds=86400)
    
    if not force_refresh:
        cached = cache_manager.get(resource_type=type, account_name=account_name)
        if cached:
            inventory = cached
            cached = _matching_resources(inventory, filter, status, region, sortBy, sortOrder)
            total_count = len(cached)
            total_pages = (total_count + pageSize - 1) // pageSize
            return {
                "success": True,
                "data": cached[(page-1)*pageSize : page*pageSize],
                "pagination": {
                    "total": total_count,
                    "page": page,
                    "pageSize": pageSize,
                    "totalPages": total_pages
                },
                "facets": _resource_facets(inventory),
                "cached": True
            }
    
    cm = ConfigManager()
    account_config = cm.get_account(account_name)
    
    # 获取所有区域
    from cloudlens.core.services.analysis_service import AnalysisService
    all_regions = AnalysisService.regions_for(account_config)
    
    all_resources = []
    
    # 并发查询（加速）
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(_fetch_resources_for_region, account_config, region, type): region for region in all_regions}
        for future in concurrent.futures.as_completed(futures):
            try:
                region_resources = future.result()
                if region_resources:
                    logger.info(f"区域 {futures[future]} 找到 {len(region_resources)} 个 {type} 资源")
                all_resources.extend(region_resources)
            except Exception as e:
                region = futures.get(future, "unknown")
                logger.warning(f"查询区域 {region} 的 {type} 资源失败: {e}")
    
    logger.info(f"总共获取到 {len(all_resources)} 个 {type} 资源")

    cost_map = _get_cost_map(type, account_config) if type != "vpc" else {}
    result = []
    
    for r in all_resources:
        if isinstance(r, dict):
            rid = r.get("id") or r.get("ResourceId") or r.get("name")
            if not rid: continue
            cost = cost_map.get(rid, 0.0)
            result.append({
                "id": rid, "name": r.get("name") or rid, "type": type, 
                "status": str(r.get("status") or "Running"),
                "region": str(r.get("region") or r.get("RegionId") or ""), 
                "spec": str(r.get("spec") or "-"),
                "cost": float(cost), "tags": {}, "created_time": None, 
                "public_ips": [r.get("ip_address")] if r.get("ip_address") else [], 
                "private_ips": [], "vpc_id": r.get("vpc_id")
            })
        else:
            cost = cost_map.get(r.id) or _estimate_monthly_cost(r)
            # 处理 created_time：可能是 datetime 对象或字符串
            created_time = None
            if hasattr(r, "created_time") and r.created_time:
                if isinstance(r.created_time, str):
                    created_time = r.created_time
                elif hasattr(r.created_time, "isoformat"):
                    created_time = r.created_time.isoformat()
                else:
                    created_time = str(r.created_time)
            
            result.append({
                "id": r.id, "name": r.name or r.id, "type": type, 
                "status": r.status.value if hasattr(r.status, "value") else str(r.status),
                "region": r.region, "spec": r.spec or "-", "cost": float(cost), 
                "tags": r.tags if hasattr(r, "tags") else {},
                "created_time": created_time,
                "public_ips": r.public_ips if hasattr(r, "public_ips") else [],
                "private_ips": r.private_ips if hasattr(r, "private_ips") else [],
                "vpc_id": r.vpc_id if hasattr(r, "vpc_id") else None
            })

    cache_manager.set(resource_type=type, account_name=account_name, data=result)
    
    facets = _resource_facets(result)
    result = _matching_resources(result, filter, status, region, sortBy, sortOrder)
    start = (page - 1) * pageSize
    end = start + pageSize
    total_count = len(result)
    total_pages = (total_count + pageSize - 1) // pageSize
    
    return {
        "success": True,
        "data": result[start:end],
        "facets": facets,
        "pagination": {
            "total": total_count,
            "page": page,
            "pageSize": pageSize,
            "totalPages": total_pages
        }
    }

@router.get("/resources/export")
def export_resources(
    type: str = Query("ecs"),
    format: str = Query("csv", pattern="^(csv|excel)$"),
    account: Optional[str] = None,
    filter: Optional[str] = None,
    status: Optional[str] = None,
    region: Optional[str] = None,
):
    """导出资源列表"""
    try:
        # Apply the same filters and cost basis as the list, before pagination.
        result = list_resources(type=type, page=1, pageSize=2**31-1, account=account,
                                sortBy=None, sortOrder="asc", filter=filter,
                                status=status, region=region, force_refresh=False)

        def cell(value):
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                return "'" + value
            return value

        fields = {"ID": "id", "名称": "name", "类型": "type", "状态": "status", "区域": "region",
                  "规格": "spec", "月成本(¥)": "cost", "创建时间": "created_time"}
        export_data = [{label: cell(r.get(k)) for label, k in fields.items()} for r in result["data"]]
        # 生成导出文件
        if format == "csv":
            import csv
            import io
            from fastapi.responses import StreamingResponse

            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=fields.keys())
            writer.writeheader()
            writer.writerows(export_data)

            return StreamingResponse(
                iter([output.getvalue()]),
                media_type="text/csv",
                headers={"Content-Disposition": f"attachment; filename=resources_{type}_{datetime.now().strftime('%Y%m%d')}.csv"}
            )
        elif format == "excel":
            try:
                import pandas as pd
                import io
                from fastapi.responses import StreamingResponse

                df = pd.DataFrame(export_data, columns=list(fields))
                output = io.BytesIO()
                with pd.ExcelWriter(output, engine='openpyxl') as writer:
                    df.to_excel(writer, index=False, sheet_name='资源列表')

                output.seek(0)
                return StreamingResponse(
                    iter([output.read()]),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=resources_{type}_{datetime.now().strftime('%Y%m%d')}.xlsx"}
                )
            except ImportError:
                logger.error("pandas 或 openpyxl 未安装，无法导出 Excel")
                raise HTTPException(status_code=500, detail="Excel 导出功能需要安装 pandas 和 openpyxl")

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"导出资源列表失败: {e}")
        raise HTTPException(status_code=500, detail=f"导出失败: {str(e)}")


@router.get("/resources/{resource_id}")
def get_resource_detail(
    resource_id: str,
    account: Optional[str] = None,
    resource_type: Optional[str] = Query(None, alias="type"),  # 同时支持 type 和 resource_type
    type: Optional[str] = None  # 兼容前端传递的 type 参数
):
    """获取资源详情"""
    # 优先使用 resource_type，如果没有则使用 type
    final_type = resource_type or type
    logger.info(f"[api_resources] 收到请求: resource_id={resource_id}, type={final_type}, account={account}")

    try:
        provider, account_name = _get_provider_for_account(account)
        cm = ConfigManager()
        account_config = cm.get_account(account_name)

        # 如果提供了 resource_type，直接查询该类型
        if final_type:
            from cloudlens.core.services.analysis_service import AnalysisService
            all_regions = AnalysisService.regions_for(account_config)
            
            # 在所有区域中查找资源
            resource = None
            found_region = None
            for region in all_regions:
                resources = _fetch_resources_for_region(account_config, region, final_type)
                found = next((r for r in resources if (r.id if hasattr(r, 'id') else r.get('id', '')) == resource_id), None)
                if found:
                    resource = found
                    found_region = region
                    logger.info(f"找到资源 {resource_id} 在区域 {region}, 类型: {final_type}, has raw_data: {hasattr(resource, 'raw_data')}")
                    break

            if resource:
                # 转换为字典格式
                if hasattr(resource, 'id'):
                    cost_map = _get_cost_map(final_type, account_config) if final_type != "vpc" else {}
                    cost = cost_map.get(resource.id) or _estimate_monthly_cost(resource)

                    # 基础数据
                    result_data = {
                        "id": resource.id,
                        "name": resource.name or resource.id,
                        "type": final_type,
                        "status": resource.status.value if hasattr(resource.status, "value") else str(resource.status),
                        "region": resource.region,
                        "spec": resource.spec or "-",
                        "cost": float(cost or 0),
                        "tags": resource.tags if hasattr(resource, "tags") else {},
                        "created_time": resource.created_time.isoformat() if hasattr(resource, "created_time") and resource.created_time else None,
                        "public_ips": resource.public_ips if hasattr(resource, "public_ips") else [],
                        "private_ips": resource.private_ips if hasattr(resource, "private_ips") else [],
                        "vpc_id": resource.vpc_id if hasattr(resource, "vpc_id") else None
                    }
                    
                    # 如果是 ACK 资源，添加详细信息
                    if final_type == "ack":
                        logger.info(f"处理 ACK 资源详情: {resource.id}, has raw_data: {hasattr(resource, 'raw_data')}")
                        if hasattr(resource, "raw_data") and resource.raw_data:
                            raw_data = resource.raw_data
                            # 注意：不能使用 type() 因为参数名为 type，会覆盖内置函数
                            logger.info(f"raw_data 类型: {raw_data.__class__.__name__}, 是字典: {isinstance(raw_data, dict)}")

                            # 如果 raw_data 是字符串，尝试解析为 JSON
                            if isinstance(raw_data, str):
                                logger.warning(f"raw_data 是字符串类型，尝试解析为 JSON")
                                try:
                                    import json as json_lib
                                    raw_data = json_lib.loads(raw_data)
                                    logger.info(f"成功解析 raw_data 为字典")
                                except Exception as parse_error:
                                    logger.error(f"解析 raw_data 失败: {parse_error}")
                                    raw_data = None
                        else:
                            logger.warning(f"ACK 资源 {resource.id} 没有 raw_data 或 raw_data 为空")
                            raw_data = None

                        if raw_data:
                            import json as json_lib
                            
                            # 解析 meta_data（包含插件、网络配置等）
                            meta_data = {}
                            if isinstance(raw_data.get("meta_data"), str):
                                try:
                                    meta_data = json_lib.loads(raw_data.get("meta_data", "{}"))
                                except:
                                    pass
                            elif isinstance(raw_data.get("meta_data"), dict):
                                meta_data = raw_data.get("meta_data", {})
                            
                            # 解析 master_url
                            master_url = {}
                            if isinstance(raw_data.get("master_url"), str):
                                try:
                                    master_url = json_lib.loads(raw_data.get("master_url", "{}"))
                                except:
                                    pass
                            elif isinstance(raw_data.get("master_url"), dict):
                                master_url = raw_data.get("master_url", {})
                            
                            # 提取插件信息
                            addons = []
                            if "Addons" in meta_data:
                                addons = meta_data.get("Addons", [])
                            
                            # 提取网络配置
                            network_info = {}
                            if "Capabilities" in meta_data:
                                caps = meta_data.get("Capabilities", {})
                                network_info = {
                                    "network": caps.get("Network", ""),
                                    "proxy_mode": caps.get("ProxyMode", ""),
                                    "node_cidr_mask": caps.get("NodeCIDRMask", ""),
                                }
                            
                            # 添加 ACK 特定信息
                            result_data.update({
                                "ack_details": {
                                    "cluster_id": raw_data.get("cluster_id", ""),
                                    "cluster_type": raw_data.get("cluster_type", ""),
                                    "cluster_spec": raw_data.get("cluster_spec", ""),
                                    "kubernetes_version": raw_data.get("current_version", ""),
                                    "init_version": raw_data.get("init_version", ""),
                                    "node_count": raw_data.get("size", 0),
                                    "created": raw_data.get("created", ""),
                                    "updated": raw_data.get("updated", ""),
                                    "cluster_domain": raw_data.get("cluster_domain", ""),
                                    "timezone": raw_data.get("timezone", ""),
                                    "deletion_protection": raw_data.get("deletion_protection", False),
                                    "network_mode": raw_data.get("network_mode", ""),
                                    "proxy_mode": raw_data.get("proxy_mode", ""),
                                    "vpc_id": raw_data.get("vpc_id", ""),
                                    "vswitch_id": raw_data.get("vswitch_id", ""),
                                    "vswitch_ids": raw_data.get("vswitch_ids", []),
                                    "security_group_id": raw_data.get("security_group_id", ""),
                                    "external_loadbalancer_id": raw_data.get("external_loadbalancer_id", ""),
                                    "service_domain_name": raw_data.get("service_domain_name", ""),
                                    "service_cidr": raw_data.get("service_cidr", ""),
                                    "master_url": master_url,
                                    "resource_group_id": raw_data.get("resource_group_id", ""),
                                    "profile": raw_data.get("profile", ""),
                                    "addons": addons,
                                    "network_info": network_info,
                                }
                            })
                    
                    return {
                        "success": True,
                        "data": result_data
                    }
        
        # 如果没有提供 resource_type，尝试从所有类型中查找
        resource_types = ["ecs", "rds", "redis", "slb", "nat", "eip", "oss", "disk", "snapshot", "vpc", "mongodb", "ack"]
        for rt in resource_types:
            try:
                from cloudlens.core.services.analysis_service import AnalysisService
                all_regions = AnalysisService.regions_for(account_config)
                for region in all_regions:
                    resources = _fetch_resources_for_region(account_config, region, rt)
                    resource = next((r for r in resources if (r.id if hasattr(r, 'id') else r.get('id', '')) == resource_id), None)
                    if resource:
                        if hasattr(resource, 'id'):
                            cost_map = _get_cost_map(rt, account_config) if rt != "vpc" else {}
                            cost = cost_map.get(resource.id) or _estimate_monthly_cost(resource)
                            return {
                                "success": True,
                                "data": {
                                    "id": resource.id,
                                    "name": resource.name or resource.id,
                                    "type": rt,
                                    "status": resource.status.value if hasattr(resource.status, "value") else str(resource.status),
                                    "region": resource.region,
                                    "spec": resource.spec or "-",
                                    "cost": float(cost or 0),
                                    "tags": resource.tags if hasattr(resource, "tags") else {},
                                    "created_time": resource.created_time.isoformat() if hasattr(resource, "created_time") and resource.created_time else None,
                                    "public_ips": resource.public_ips if hasattr(resource, "public_ips") else [],
                                    "private_ips": resource.private_ips if hasattr(resource, "private_ips") else [],
                                    "vpc_id": resource.vpc_id if hasattr(resource, "vpc_id") else None
                                }
                            }
            except Exception as e:
                logger.debug(f"查询 {rt} 类型资源失败: {e}")
                continue
        
        # 如果找不到资源，返回基本信息
        return {
            "success": True,
            "data": {
                "id": resource_id,
                "name": resource_id,
                "type": resource_type or "unknown",
                "status": "Unknown",
                "region": "",
                "spec": "-",
                "cost": 0.0,
                "tags": {},
                "created_time": None,
                "public_ips": [],
                "private_ips": [],
                "vpc_id": None
            }
        }
    except Exception as e:
        import traceback
        logger.error(f"获取资源详情失败: {e}")
        logger.error(f"完整错误堆栈:\n{traceback.format_exc()}")
        return {
            "success": False,
            "error": str(e),
            "data": {
                "id": resource_id,
                "name": resource_id,
                "type": resource_type or "unknown",
                "status": "Unknown",
                "region": "",
                "spec": "-",
                "cost": 0.0,
                "tags": {},
                "created_time": None,
                "public_ips": [],
                "private_ips": [],
                "vpc_id": None
            }
        }

@router.get("/resources/{resource_id}/metrics")
def get_resource_metrics(
    resource_id: str,
    resource_type: str = Query("ecs"),
    days: int = Query(7, ge=1, le=90),
    account: Optional[str] = None,
    region: str = ""
):
    """获取资源的监控指标"""
    from cloudlens.core.monitor import CloudMonitor, UnsupportedProduct

    try:
        provider, account_name = _get_provider_for_account(account)
        cm = ConfigManager()
        account_config = cm.get_account(account_name)
        
        if not account_config or account_config.provider != "aliyun":
            return {"success": False, "status": "unsupported", "error": "当前监控接口仅支持阿里云账号"}
        monitor = CloudMonitor(account_config, history=CacheManager(ttl_seconds=100 * 86400), region=region)
        metrics = monitor.resource_metrics(resource_type, resource_id, days)
        return {"success": True, "data": metrics}
    except UnsupportedProduct as exc:
        return {"success": False, "status": "unsupported", "error": str(exc)}
    except Exception as e:
        logger.error(f"获取资源 {resource_id} 的监控指标失败: {e}")
        return {"success": False, "error": "监控查询失败"}
