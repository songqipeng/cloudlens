#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
缓存装饰器
简化API缓存的使用
"""

from functools import wraps
from typing import Callable, Optional, Any
import inspect
import hashlib
import json
import logging

logger = logging.getLogger(__name__)


def _should_cache_response(result: Any) -> bool:
    """空的折扣分析不入库，否则账单同步后会长时间看不到数据。"""
    if not isinstance(result, dict):
        return True
    if result.get("success") is False:
        return False
    data = result.get("data") if isinstance(result.get("data"), dict) else result
    if not isinstance(data, dict):
        return True
    if data.get("success") is False:
        return False
    for key in ("quarters", "years", "products"):
        if key in data and data.get(key) == []:
            return False
    return True


def _request_key(signature, prefix, include_params, args, kwargs):
    params = signature.bind(*args, **kwargs).arguments
    refresh = params.pop("force_refresh", False)
    account = params.get("account") or params.get("account_name")
    if include_params:
        encoded = json.dumps(params, sort_keys=True, default=str).encode()
        prefix += "_" + hashlib.sha256(encoded).hexdigest()[:24]
    if len(prefix)>50:
        prefix=prefix[:17]+"_"+hashlib.sha256(prefix.encode()).hexdigest()[:32]
    return account, refresh, prefix


def cache_response(
    ttl_seconds: int = 3600,
    key_prefix: str = "",
    include_params: bool = True
):
    """
    缓存API响应装饰器

    Args:
        ttl_seconds: 缓存时间（秒），默认1小时
        key_prefix: 缓存键前缀
        include_params: 是否将函数参数包含在缓存键中

    Example:
        @cache_response(ttl_seconds=1800, key_prefix="cost_overview")
        def get_cost_overview(account: str, month: str):
            # 计算逻辑
            return result
    """
    def decorator(func: Callable) -> Callable:
        signature = inspect.signature(func)

        @wraps(func)
        def wrapper(*args, **kwargs):
            from cloudlens.core.cache import CacheManager

            account, force_refresh, cache_key = _request_key(
                signature, key_prefix or func.__name__, include_params, args, kwargs
            )
            cache_manager = CacheManager(ttl_seconds=ttl_seconds)

            # 检查缓存
            if not force_refresh and account:
                cached = cache_manager.get(
                    resource_type=cache_key,
                    account_name=account
                )
                if cached is not None:
                    logger.debug(f"Cache hit: {cache_key} for account {account}")
                    # 如果返回值是字典，添加cached标记
                    if isinstance(cached, dict):
                        cached['_cached'] = True
                    return cached

            # 执行函数
            logger.debug(f"Cache miss: {cache_key} for account {account}")
            result = func(*args, **kwargs)

            # 保存到缓存（空账单结果不缓存，避免同步后仍命中空数据）
            if account and result is not None and _should_cache_response(result):
                cache_manager.set(
                    resource_type=cache_key,
                    account_name=account,
                    data=result
                )
                # 添加cached=False标记
                if isinstance(result, dict):
                    result['_cached'] = False

            return result

        return wrapper
    return decorator


def cache_async_response(
    ttl_seconds: int = 3600,
    key_prefix: str = "",
    include_params: bool = True
):
    """
    异步版本的缓存装饰器

    Args:
        ttl_seconds: 缓存时间（秒）
        key_prefix: 缓存键前缀
        include_params: 是否将函数参数包含在缓存键中

    Example:
        @cache_async_response(ttl_seconds=600)
        async def get_resource_list(account: str):
            # 异步查询
            return result
    """
    def decorator(func: Callable) -> Callable:
        signature = inspect.signature(func)

        @wraps(func)
        async def wrapper(*args, **kwargs):
            from cloudlens.core.cache import CacheManager

            account, force_refresh, cache_key = _request_key(
                signature, key_prefix or func.__name__, include_params, args, kwargs
            )
            cache_manager = CacheManager(ttl_seconds=ttl_seconds)

            # 检查缓存
            if not force_refresh and account:
                cached = cache_manager.get(
                    resource_type=cache_key,
                    account_name=account
                )
                if cached is not None:
                    logger.debug(f"Cache hit: {cache_key}")
                    if isinstance(cached, dict):
                        cached['_cached'] = True
                    return cached

            # 执行异步函数
            result = await func(*args, **kwargs)

            # 保存到缓存
            if account and result is not None and _should_cache_response(result):
                cache_manager.set(
                    resource_type=cache_key,
                    account_name=account,
                    data=result
                )
                if isinstance(result, dict):
                    result['_cached'] = False

            return result

        return wrapper
    return decorator


class SmartCache:
    """
    智能缓存类

    提供更高级的缓存功能：
    - 自动过期
    - 缓存预热
    - 缓存统计
    """

    def __init__(self, ttl_seconds: int = 3600):
        from cloudlens.core.cache import CacheManager
        self.cache = CacheManager(ttl_seconds=ttl_seconds)
        self.stats = {
            'hits': 0,
            'misses': 0,
            'sets': 0
        }

    def get_or_compute(
        self,
        key: str,
        compute_func: Callable,
        account: str,
        **kwargs
    ) -> Any:
        """
        获取缓存或计算

        Args:
            key: 缓存键
            compute_func: 计算函数
            account: 账号名
            **kwargs: 传递给compute_func的参数

        Returns:
            缓存值或计算结果
        """
        # 尝试从缓存获取
        cached = self.cache.get(resource_type=key, account_name=account)
        if cached is not None:
            self.stats['hits'] += 1
            logger.debug(f"Smart cache hit: {key}")
            return cached

        # 缓存未命中，执行计算
        self.stats['misses'] += 1
        logger.debug(f"Smart cache miss: {key}, computing...")

        result = compute_func(**kwargs)

        # 保存到缓存
        self.cache.set(
            resource_type=key,
            account_name=account,
            data=result
        )
        self.stats['sets'] += 1

        return result

    def invalidate(self, key: str, account: str):
        """使缓存失效"""
        self.cache.clear(resource_type=key, account_name=account)

    def get_stats(self) -> dict:
        """获取缓存统计"""
        total = self.stats['hits'] + self.stats['misses']
        hit_rate = (self.stats['hits'] / total * 100) if total > 0 else 0

        return {
            **self.stats,
            'total_requests': total,
            'hit_rate_percent': round(hit_rate, 2)
        }
