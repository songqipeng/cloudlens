"""Read the CloudLens development queue without changing it."""
from pathlib import Path
import re


def current(plan):
    table, sep, history = plan.partition("## 执行记录")
    if not sep:
        raise ValueError("缺少执行记录")
    seen = set()
    pending = None
    for line in table.splitlines():
        if not line.startswith("|") or line.startswith(("| 编号", "|---")):
            continue
        fields = [s.strip() for s in line.strip("|").split("|")]
        if len(fields) != 5 or not all(fields):
            raise ValueError(f"任务列不完整 {line}")
        key, priority, status, title, criteria = fields
        if not re.fullmatch(r"(?:S\d{2}|UX)-\d{2}", key) or key in seen:
            raise ValueError(f"编号无效或重复 {key}")
        seen.add(key)
        if status not in {"待开始", "进行中", "待验收", "阻塞", "已完成"}:
            raise ValueError(f"{key} 状态无效")
        if pending and status != "待开始":
            raise ValueError(f"{key} 越过了未完成任务，请检查执行顺序")
        if status == "已完成":
            if not any(key in row and "验收通过" in row for row in history.splitlines()):
                raise ValueError(f"{key} 缺少验收记录")
        elif not pending:
            pending = f"{key} {priority} {status} {title}\n验收条件  {criteria}"
    if not seen:
        raise ValueError("任务表为空")
    return f"共 {len(seen)} 项\n" + (pending or "全部完成")


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "docs/DEVELOPMENT_PLAN.md"
    try:
        print(current(path.read_text(encoding="utf-8")))
    except ValueError as error:
        raise SystemExit(str(error))
