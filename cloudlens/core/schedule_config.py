"""Shared validation for the CLI and background schedulers."""

from pathlib import Path

import yaml


def load_schedules(path, logger):
    try:
        config = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as error:
        logger.warning("读取调度配置失败: %s", error)
        return {}
    if not isinstance(config, dict) or not isinstance(config.get("schedules", []), list):
        logger.error("schedules 必须是列表")
        return {}
    jobs = []
    names = set()
    for index, item in enumerate(config.get("schedules", []), 1):
        if not isinstance(item, dict) or item.get("enabled", True) is not True:
            continue
        name = item.get("name") or f"任务-{index}"
        command = item.get("command")
        if not isinstance(name, str) or not isinstance(command, str) or not command.strip() or name in names:
            logger.warning("跳过调度任务 %s，任务名重复或配置不完整", index)
            continue
        if not item.get("cron"):
            unit, value = item.get("unit", "minutes"), item.get("interval")
            if unit == "day_at":
                if not isinstance(value, str):
                    logger.warning("任务 %s 缺少执行时间", name)
                    continue
            elif unit not in ("seconds", "minutes", "hours", "days") or type(value) is not int or value <= 0:
                logger.warning("任务 %s 的间隔无效", name)
                continue
        names.add(name)
        jobs.append({**item, "name": name})
    return {**config, "schedules": jobs}
