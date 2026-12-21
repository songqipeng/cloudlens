#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
任务调度守护进程
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cloudlens.runtime_config import load_environment

load_environment(ROOT)

from cloudlens.core.scheduler import TaskScheduler


def main():
    path = Path("schedules.yaml")
    if not path.is_file():
        sys.exit("请先复制 config/schedules.yaml.example 到 schedules.yaml 并配置任务")
    TaskScheduler(str(path)).start()


if __name__ == "__main__":
    main()
