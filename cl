#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CloudLens CLI - 统一入口 (v2.1.0)
自动使用新的模块化架构
"""

import os
import sys
from pathlib import Path

# 添加当前目录到路径
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# 优先用项目 .venv，避免本机 python3 缺依赖
_venv_python = ROOT / ".venv" / "bin" / "python"
if _venv_python.exists():
    _current = Path(sys.executable).resolve()
    if _current != _venv_python.resolve():
        os.execv(str(_venv_python), [str(_venv_python), str(ROOT / "cl"), *sys.argv[1:]])


from cloudlens.runtime_config import load_environment

load_environment(ROOT)

# 导入并运行新版CLI
from cloudlens.cli.main import cli

if __name__ == '__main__':
    cli()
