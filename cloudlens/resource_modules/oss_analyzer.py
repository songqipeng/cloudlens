#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OSS对象存储分析模块
分析OSS存储桶的使用情况和成本优化
"""

import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from hashlib import sha256

import msgpack
import oss2
from aliyunsdkcore.client import AcsClient
from aliyunsdkcore.request import CommonRequest

from cloudlens.core.analyzer_registry import AnalyzerRegistry
from cloudlens.core.base_analyzer import BaseResourceAnalyzer
from cloudlens.utils.concurrent_helper import process_concurrently
from cloudlens.utils.error_handler import ErrorHandler
from cloudlens.utils.logger import get_logger


@AnalyzerRegistry.register("oss", "OSS对象存储", "📦")
class OSSAnalyzer(BaseResourceAnalyzer):
    def __init__(self, access_key_id=None, access_key_secret=None, tenant_name=None):
        """初始化OSS分析器"""
        # 如果没有传入参数，尝试从配置文件读取
        if access_key_id is None or access_key_secret is None:
            try:
                with open("config.json", "r") as f:
                    config = json.load(f)
                    access_key_id = access_key_id or config.get("access_key_id")
                    access_key_secret = access_key_secret or config.get("access_key_secret")
            except FileNotFoundError:
                pass  # BaseResourceAnalyzer might handle this or we let it fail later

        super().__init__(
            access_key_id=access_key_id,
            access_key_secret=access_key_secret,
            tenant_name=tenant_name or "default",
        )

        self.client = AcsClient(
            self.access_key_id, self.access_key_secret, "cn-hangzhou"  # OSS默认区域
        )

        scope = sha256(f"{self.tenant_name}:{self.access_key_id}".encode()).hexdigest()[:20]
        self.db_path = f"oss_monitoring_{scope}.db"
        self.logger = get_logger("oss_analyzer")
        self.cache_file = f"oss_data_{scope}.msgpack"
        self.init_database()

    def get_resource_type(self) -> str:
        return "oss"

    def get_all_regions(self):
        return sorted({bucket["Region"] for bucket in self.get_all_oss_buckets()})

    def init_database(self):
        """初始化数据库"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        # 创建OSS存储桶表
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS oss_buckets (
                bucket_name TEXT PRIMARY KEY,
                region TEXT,
                creation_date TEXT,
                storage_class TEXT,
                redundancy_type TEXT,
                versioning_status TEXT,
                encryption_status TEXT,
                access_control TEXT,
                created_time TEXT,
                updated_time TEXT
            )
        """
        )

        # 创建OSS监控数据表
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS oss_metrics (
                bucket_name TEXT,
                metric_name TEXT,
                metric_value REAL,
                timestamp TEXT,
                PRIMARY KEY (bucket_name, metric_name, timestamp)
            )
        """
        )

        # 创建OSS成本数据表
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS oss_costs (
                bucket_name TEXT PRIMARY KEY,
                storage_cost REAL,
                request_cost REAL,
                data_transfer_cost REAL,
                total_cost REAL,
                timestamp TEXT
            )
        """
        )

        conn.commit()
        conn.close()

    def get_all_oss_buckets(self):
        """获取所有OSS存储桶"""
        self.logger.info("🔍 开始获取OSS存储桶信息...")

        all_buckets = []

        region = "cn-hangzhou"
        try:
            auth = oss2.Auth(self.access_key_id, self.access_key_secret)
            service = oss2.Service(auth, f"https://oss-{region}.aliyuncs.com")
            for bucket in oss2.BucketIterator(service):
                bucket_info = {
                    "BucketName": bucket.name,
                    "Region": bucket.location.removeprefix("oss-"),
                    "CreationDate": str(bucket.creation_date) if bucket.creation_date else "",
                    "StorageClass": (
                        bucket.storage_class if hasattr(bucket, "storage_class") else "Standard"
                    ),
                    "RedundancyType": (
                        bucket.redundancy_type if hasattr(bucket, "redundancy_type") else "LRS"
                    ),
                    "VersioningStatus": "Unknown",
                    "EncryptionStatus": "Unknown",
                    "AccessControl": "Unknown",
                    "CreatedTime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "UpdatedTime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
                all_buckets.append(bucket_info)
                self.logger.info(f"    ✅ 找到存储桶: {bucket_info['BucketName']}")

        except Exception as e:
            ErrorHandler.handle_api_error(e, "OSS", region)
            ErrorHandler.handle_region_error(e, region, "OSS")
            return []

        self.logger.info(f"共找到 {len(all_buckets)} 个OSS存储桶")
        return all_buckets

    def get_instances(self, region: str):
        """获取指定区域的OSS存储桶 (BaseResourceAnalyzer接口)"""
        return [bucket for bucket in self.get_all_oss_buckets() if bucket["Region"] == region]

    def get_metrics(self, region: str, instance_id: str, days: int = 14):
        """获取OSS存储桶的监控数据 (BaseResourceAnalyzer接口)"""
        return self.get_oss_metrics(instance_id, region, days)

    def get_oss_metrics(self, bucket_name, region, days=14):
        """获取OSS存储桶的监控数据"""
        try:
            from cloudlens.core.bill_sync import TZ
            from cloudlens.core.services.metric_series import collect

            end = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
            activity = collect(
                self.client, None, self.tenant_name, self.access_key_id, region,
                "acs_oss_dashboard", "TotalRequestCount", "BucketName", bucket_name, end, days
            )

            # OSS监控指标 - 使用正确的指标名称
            metrics = {
                "StorageCapacity": "存储容量",
                "ObjectCount": "对象数量",
                "GetRequestCount": "GET请求数",
                "PutRequestCount": "PUT请求数",
                "DeleteRequestCount": "DELETE请求数",
                "HeadRequestCount": "HEAD请求数",
                "PostRequestCount": "POST请求数",
                "TrafficIn": "入流量",
                "TrafficOut": "出流量",
                "FirstByteLatency": "首字节延迟",
                "Availability": "可用性",
                "ErrorRate": "错误率",
            }

            metrics_data = {}
            if activity["status"] == "complete":
                metrics_data["请求峰值"] = activity["peak"]
                metrics_data["总请求数"] = activity["avg"]
            end_time = datetime.now()
            start_time = end_time - timedelta(days=days)

            for metric_name, metric_desc in metrics.items():
                try:
                    request = CommonRequest()
                    request.set_domain(f"cms.{region}.aliyuncs.com")
                    request.set_method("POST")
                    request.set_version("2019-01-01")
                    request.set_action_name("DescribeMetricData")
                    request.add_query_param("RegionId", region)
                    request.add_query_param("Namespace", "acs_oss_dashboard")
                    request.add_query_param("MetricName", metric_name)
                    request.add_query_param("StartTime", start_time.strftime("%Y-%m-%dT%H:%M:%SZ"))
                    request.add_query_param("EndTime", end_time.strftime("%Y-%m-%dT%H:%M:%SZ"))
                    request.add_query_param("Period", "86400")  # 1天聚合
                    request.add_query_param("Dimensions", f'{{"BucketName":"{bucket_name}"}}')
                    request.add_query_param("Statistics", "Average")

                    response = self.client.do_action_with_exception(request)
                    data = json.loads(response)

                    if "Datapoints" in data and data["Datapoints"]:
                        if isinstance(data["Datapoints"], str):
                            dps = json.loads(data["Datapoints"])
                        else:
                            dps = data["Datapoints"]

                        if dps and len(dps) > 0:
                            # 计算所有数据点的平均值
                            total = 0
                            count = 0
                            for dp in dps:
                                if "Average" in dp and dp["Average"] is not None:
                                    total += float(dp["Average"])
                                    count += 1

                            if count > 0:
                                metrics_data[metric_desc] = total / count

                except Exception as e:
                    self.logger.info(f"指标 {metric_name} 获取失败: {e}")

            return metrics_data

        except Exception as e:
            self.logger.info(f"    ❌ 获取监控数据失败: {e}")
            return {}

    def is_idle(self, instance, metrics, thresholds=None):
        """判断OSS存储桶是否闲置 (BaseResourceAnalyzer接口)"""
        is_idle = self.is_oss_idle(metrics)
        conditions = []
        if is_idle:
            conditions = [self.get_idle_reason(metrics)]
        return is_idle, conditions

    def get_optimization_suggestions(self, instance, metrics):
        """获取优化建议 (BaseResourceAnalyzer接口)"""
        return self.get_optimization_suggestion(metrics, instance.get("BucketName", ""))

    def is_oss_idle(self, metrics):
        return metrics.get("请求峰值") == 0

    def get_idle_reason(self, metrics):
        if "请求峰值" not in metrics:
            return "请求监控不足"
        return "完整窗口未观测到请求" if self.is_oss_idle(metrics) else "有访问活动"

    def get_optimization_suggestion(self, metrics, bucket_name):
        if "请求峰值" not in metrics:
            return "请求监控不足，先核对权限及采样"
        return "按对象访问记录和保留要求核算转储及取回成本，桶级指标不能证明数据可删除"

    def save_to_database(self, buckets, metrics_data):
        """保存数据到数据库"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        # 保存存储桶信息
        for bucket in buckets:
            cursor.execute(
                """
                INSERT OR REPLACE INTO oss_buckets 
                (bucket_name, region, creation_date, storage_class, redundancy_type, 
                 versioning_status, encryption_status, access_control, created_time, updated_time)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    bucket["BucketName"],
                    bucket["Region"],
                    bucket["CreationDate"],
                    bucket["StorageClass"],
                    bucket["RedundancyType"],
                    bucket["VersioningStatus"],
                    bucket["EncryptionStatus"],
                    bucket["AccessControl"],
                    bucket["CreatedTime"],
                    bucket["UpdatedTime"],
                ),
            )

        # 保存监控数据
        for bucket_name, metrics in metrics_data.items():
            for metric_name, metric_value in metrics.items():
                cursor.execute(
                    """
                    INSERT INTO oss_metrics 
                    (bucket_name, metric_name, metric_value, timestamp)
                    VALUES (?, ?, ?, ?)
                """,
                    (
                        bucket_name,
                        metric_name,
                        metric_value,
                        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    ),
                )

        conn.commit()
        conn.close()

    def analyze(self, regions=None, days=14):
        """分析资源 (BaseResourceAnalyzer接口)"""
        return self.analyze_oss_buckets(regions, days)

    def generate_report(self, idle_instances):
        """生成报告 (BaseResourceAnalyzer接口)"""
        pass

    def analyze_oss_buckets(self, regions=None, days=14):
        """分析OSS存储桶"""
        self.logger.info("开始OSS资源分析...")

        # 检查缓存
        if not regions and os.path.exists(self.cache_file):
            cache_time = os.path.getmtime(self.cache_file)
            if time.time() - cache_time < 86400:  # 24小时内
                self.logger.info("使用缓存数据...")
                with open(self.cache_file, "rb") as f:
                    cached_data = msgpack.unpack(f, raw=False, strict_map_key=False)
                    buckets = cached_data.get("buckets", [])
                    metrics_data = cached_data.get("metrics", {})
            else:
                self.logger.info("缓存过期，重新获取数据...")
                buckets = self.get_all_oss_buckets()
                metrics_data = {}
        else:
            self.logger.info("首次运行，获取数据...")
            buckets = self.get_all_oss_buckets()
            metrics_data = {}

        if not buckets:
            self.logger.error("未找到OSS存储桶")
            return []

        if regions:
            buckets = [b for b in buckets if b["Region"] in regions]
        if not buckets:
            return []

        # 获取监控数据
        self.logger.info("开始获取监控数据...")

        # 定义单个存储桶处理函数（用于并发）
        def process_single_bucket(bucket_item):
            """处理单个存储桶（用于并发）"""
            bucket = bucket_item
            bucket_name = bucket["BucketName"]
            region = bucket["Region"]

            try:
                metrics = self.get_oss_metrics(bucket_name, region, days)
                is_idle = self.is_oss_idle(metrics)

                bucket["is_idle"] = is_idle
                bucket["metrics"] = metrics

                return {"success": True, "bucket_name": bucket_name, "metrics": metrics}
            except Exception as e:
                ErrorHandler.handle_api_error(e, "OSS", region, bucket_name)
                ErrorHandler.handle_instance_error(
                    e, bucket_name, region, "OSS", continue_on_error=True
                )
                return {
                    "success": False,
                    "bucket_name": bucket_name,
                    "metrics": {},
                    "error": str(e),
                }

        # 并发获取监控数据
        self.logger.info("并发获取监控数据（最多10个并发线程）...")

        def progress_callback(completed, total):
            progress_pct = completed / total * 100
            sys.stdout.write(f"\r📊 监控数据进度: {completed}/{total} ({progress_pct:.1f}%)")
            sys.stdout.flush()

        monitoring_results = process_concurrently(
            buckets,
            process_single_bucket,
            max_workers=10,
            description="OSS监控数据采集",
            progress_callback=progress_callback,
        )

        # 换行

        # 整理监控数据
        metrics_data = {}
        success_count = 0
        fail_count = 0

        results = {r["bucket_name"]: r for r in monitoring_results if r}
        for bucket in buckets:
            bucket_name = bucket["BucketName"]
            result = results.get(bucket_name)

            if result and result.get("success"):
                metrics_data[bucket_name] = result["metrics"]
                bucket["metrics"] = result["metrics"]
                bucket["is_idle"] = self.is_oss_idle(result["metrics"])
                success_count += 1
            else:
                metrics_data[bucket_name] = {}
                bucket["metrics"] = {}
                bucket["is_idle"] = False
                fail_count += 1

        self.logger.info(f"监控数据获取完成: 成功 {success_count} 个, 失败 {fail_count} 个")

        # 保存数据
        self.save_to_database(buckets, metrics_data)

        # 保存缓存
        cache_data = {
            "buckets": buckets,
            "metrics": metrics_data,
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        if not regions:
            with open(self.cache_file, "wb") as f:
                msgpack.pack(cache_data, f)

        # 生成报告
        self.generate_oss_report(buckets)

        self.logger.info("OSS分析完成")
        return [bucket for bucket in buckets if bucket["is_idle"]]

    def generate_oss_report(self, buckets):
        """生成OSS报告"""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # 筛选闲置存储桶
        idle_buckets = [bucket for bucket in buckets if bucket.get("is_idle", False)]

        self.logger.info(
            f"分析结果: 共 {len(buckets)} 个OSS存储桶，其中 {len(idle_buckets)} 个闲置"
        )

        if not idle_buckets:
            self.logger.info("没有发现闲置的OSS存储桶")
            return

        # 生成HTML报告
        html_file = f"oss_idle_report_{timestamp}.html"
        self.generate_html_report(idle_buckets, html_file)

        # 生成Excel报告
        excel_file = f"oss_idle_report_{timestamp}.xlsx"
        self.generate_excel_report(idle_buckets, excel_file)

        self.logger.info("📄 报告已生成:")
        self.logger.info(f"  HTML: {html_file}")
        self.logger.info(f"  Excel: {excel_file}")

    def generate_html_report(self, idle_buckets, filename):
        """生成HTML报告"""
        html_content = f"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>OSS闲置存储桶报告</title>
    <style>
        body {{ font-family: 'Microsoft YaHei', Arial, sans-serif; margin: 20px; background-color: #f5f5f5; }}
        .container {{ max-width: 1200px; margin: 0 auto; background: white; padding: 20px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }}
        h1 {{ color: #2c3e50; text-align: center; border-bottom: 3px solid #e74c3c; padding-bottom: 20px; }}
        .summary {{ background: #ecf0f1; padding: 15px; border-radius: 8px; margin: 20px 0; }}
        table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
        th, td {{ border: 1px solid #ddd; padding: 12px; text-align: left; }}
        th {{ background-color: #3498db; color: white; font-weight: bold; }}
        tr:nth-child(even) {{ background-color: #f2f2f2; }}
        tr:hover {{ background-color: #e8f4f8; }}
        .idle-reason {{ color: #e74c3c; font-weight: bold; }}
        .optimization {{ color: #27ae60; font-style: italic; }}
        .footer {{ text-align: center; margin-top: 30px; color: #7f8c8d; font-size: 0.9em; }}
    </style>
</head>
<body>
    <div class="container">
        <h1>☁️ OSS闲置存储桶分析报告</h1>
        
        <div class="summary">
            <h3>📋 报告摘要</h3>
            <p><strong>生成时间:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
            <p><strong>闲置存储桶数量:</strong> {len(idle_buckets)} 个</p>
            <p><strong>闲置判断标准:</strong> 完整监控窗口内请求峰值为零，仅作复核线索</p>
        </div>
        
        <table>
            <thead>
                <tr>
                    <th>存储桶名称</th>
                    <th>区域</th>
                    <th>存储类型</th>
                    <th>冗余类型</th>
                    <th>版本控制</th>
                    <th>加密状态</th>
                    <th>访问控制</th>
                    <th>存储容量(GB)</th>
                    <th>对象数量</th>
                    <th>GET请求数</th>
                    <th>PUT请求数</th>
                    <th>DELETE请求数</th>
                    <th>闲置原因</th>
                    <th>优化建议</th>
                </tr>
            </thead>
            <tbody>
"""

        for bucket in idle_buckets:
            metrics = bucket.get("metrics", {})
            idle_reason = self.get_idle_reason(metrics)
            optimization = self.get_optimization_suggestion(metrics, bucket["BucketName"])

            html_content += f"""
                <tr>
                    <td>{bucket['BucketName']}</td>
                    <td>{bucket['Region']}</td>
                    <td>{bucket['StorageClass']}</td>
                    <td>{bucket['RedundancyType']}</td>
                    <td>{bucket['VersioningStatus']}</td>
                    <td>{bucket['EncryptionStatus']}</td>
                    <td>{bucket['AccessControl']}</td>
                    <td>{round(metrics['存储容量']/1024**3, 2) if '存储容量' in metrics else '—'}</td>
                    <td>{metrics.get('对象数量', '—')}</td>
                    <td>{metrics.get('GET请求数', '—')}</td>
                    <td>{metrics.get('PUT请求数', '—')}</td>
                    <td>{metrics.get('DELETE请求数', '—')}</td>
                    <td class="idle-reason">{idle_reason}</td>
                    <td class="optimization">{optimization}</td>
                </tr>
"""

        html_content += """
            </tbody>
        </table>
        
        <div class="footer">
            <p>本报告由阿里云资源分析工具自动生成 | OSS闲置存储桶分析</p>
        </div>
    </div>
</body>
</html>
"""

        with open(filename, "w", encoding="utf-8") as f:
            f.write(html_content)

    def generate_excel_report(self, idle_buckets, filename):
        """生成Excel报告"""
        try:
            import pandas as pd

            data = []
            for bucket in idle_buckets:
                metrics = bucket.get("metrics", {})
                idle_reason = self.get_idle_reason(metrics)
                optimization = self.get_optimization_suggestion(metrics, bucket["BucketName"])

                data.append(
                    {
                        "存储桶名称": bucket["BucketName"],
                        "区域": bucket["Region"],
                        "存储类型": bucket["StorageClass"],
                        "冗余类型": bucket["RedundancyType"],
                        "版本控制": bucket["VersioningStatus"],
                        "加密状态": bucket["EncryptionStatus"],
                        "访问控制": bucket["AccessControl"],
                        "存储容量(GB)": round(metrics["存储容量"] / 1024**3, 2) if "存储容量" in metrics else None,
                        "对象数量": metrics.get("对象数量"),
                        "GET请求数": metrics.get("GET请求数"),
                        "PUT请求数": metrics.get("PUT请求数"),
                        "DELETE请求数": metrics.get("DELETE请求数"),
                        "闲置原因": idle_reason,
                        "优化建议": optimization,
                    }
                )

            df = pd.DataFrame(data)
            df.to_excel(filename, index=False, engine="openpyxl")

        except ImportError:
            self.logger.warning(" pandas未安装，跳过Excel报告生成")


def main(access_key_id=None, access_key_secret=None):
    """主函数"""
    analyzer = OSSAnalyzer(access_key_id, access_key_secret)
    analyzer.analyze_oss_buckets()


if __name__ == "__main__":
    main()
