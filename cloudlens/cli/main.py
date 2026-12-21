#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CloudLens CLI - 新版入口 (模块化架构)
"""
import click
import sys
import os

# 添加当前目录到 path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from cloudlens.cli.commands.config_cmd import config
from cloudlens.cli.commands.query_cmd import query
from cloudlens.cli.commands.cache_cmd import cache
from cloudlens.cli.commands.misc_cmd import dashboard, repl, scheduler
from cloudlens.cli.commands.analyze_cmd import analyze
from cloudlens.cli.commands.remediate_cmd import remediate  # 新增
from cloudlens.cli.commands.bill_cmd import bill  # 账单管理
from cloudlens.cli.commands.savings_cmd import savings  # 省钱机会


@click.group()
@click.version_option(version="2.1.0", prog_name="CloudLens CLI")
@click.pass_context
def cli(ctx):
    """
    CloudLens CLI - 多云资源治理工具
    
    \b
    🌐 统一视图 · 💰 智能分析 · 🔒 安全合规 · 📊 降本增效
    """
    # 初始化结构化日志
    from cloudlens.core.structured_logging import setup_structured_logging, get_structured_logger
    import uuid
    import structlog
    
    # 配置日志 (默认输出到文件)
    log_file = os.path.expanduser("~/.cloudlens/logs/cloudlens.log")
    setup_structured_logging(log_level="INFO", log_file=log_file, json_format=True)
    
    # 生成并绑定 Trace ID
    trace_id = str(uuid.uuid4())
    structlog.contextvars.bind_contextvars(trace_id=trace_id)
    
    logger = get_structured_logger("cli")
    logger.info("cli_started", command=sys.argv[1:] if len(sys.argv) > 1 else "help")

    # 如果没有子命令，显示帮助信息
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


# 注册命令组
cli.add_command(config)
cli.add_command(query)
cli.add_command(cache)
cli.add_command(analyze)
cli.add_command(remediate)  # 新增
cli.add_command(bill)  # 账单管理
cli.add_command(savings)  # 省钱机会 / 框架合同

# 注册单个命令
cli.add_command(dashboard)
cli.add_command(repl)
cli.add_command(scheduler)


# 为了兼容性，保留一些快捷别名
@cli.command('dash', hidden=True)
def dash_alias():
    """dashboard的快捷别名"""
    from cloudlens.cli.commands.misc_cmd import dashboard
    ctx = click.get_current_context()
    ctx.invoke(dashboard)



def report_data(account):
    from cloudlens.core.config import ConfigManager
    from cloudlens.core.provider_factory import get_provider
    config=ConfigManager().get_account(account)
    if not config:
        raise click.ClickException("账号不存在")
    provider=get_provider(config)
    return provider, dict(ecs=provider.list_instances(),rds=provider.list_rds(),redis=provider.list_redis(),eip=provider.list_eip())


@cli.group()
def report():
    """导出资源清单。"""


@report.command("generate")
@click.option("--account",required=True)
@click.option("--format",type=click.Choice(["excel","html"]),required=True)
@click.option("--output",required=True)
def generate_report(account,format,output):
    from cloudlens.core.report_generator import ReportGenerator
    _,data=report_data(account)
    if format=="excel":
        ReportGenerator.generate_excel(account,data,output)
        click.echo("Excel report saved: "+output)
    else:
        ReportGenerator.save_html(ReportGenerator.generate_html(account,data),output)
        click.echo("HTML report saved: "+output)


@cli.group()
def topology():
    """导出资源拓扑。"""


@topology.command("generate")
@click.option("--account",required=True)
@click.option("--output",required=True)
def generate_topology(account,output):
    from cloudlens.core.topology_generator import TopologyGenerator
    provider,data=report_data(account)
    text=TopologyGenerator.generate_markdown_report(account,data["ecs"],provider.list_vpcs(),data["rds"],data["redis"],data["eip"])
    with open(output,"w",encoding="utf-8") as stream:
        stream.write(text)
    click.echo("Topology saved: "+output)


if __name__ == '__main__':
    cli()
