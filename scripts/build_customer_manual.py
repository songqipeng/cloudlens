"""Build the single-file customer edition with local screenshots, no network."""

import re
from base64 import b64encode
from html import escape
from pathlib import Path

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
ASSETS = DOCS / "manual"
OUT = ROOT / "output/pdf/CloudLens-Product-Manual.html"
GROUPS = {1: "认识产品", 4: "成本分析", 8: "资源与降本", 12: "合同与预算", 16: "资金与核算", 21: "决策与协作"}
LOGO = """<svg viewBox="0 0 36 36" aria-hidden="true"><rect width="36" height="36" rx="10" fill="#2563eb"/>
<g fill="none" stroke-linecap="round"><path d="M7 20a11 11 0 1 1 20 4" stroke="white" stroke-width="3"/>
<path d="m7 27 8-9 5 4 8-10" stroke="#71f2dc" stroke-width="3.2" stroke-linejoin="round"/></g></svg>"""
BRAND = f'<span class="brand">{LOGO}CloudLens</span>'


def png(key):
    raw = (ASSETS / "images" / f"{key}.png").read_bytes()
    return "data:image/png;base64," + b64encode(raw).decode("ascii")


# Regions are relative to the captured viewport and leave the controls unobscured.
HIGHLIGHTS = {
    "compare": (3.7, 36, 46.5, 19),
    "drivers": (3.8, 20.2, 18, 4.3),
    "cost": (1.1, 57, 12, 14),
    "tasks": (3.5, 72.5, 17.5, 7),
    "invoice": (3.7, 61, 28, 17),
    "funds": (4, 42, 13, 11),
    "calendar": (80.5, 74, 10.5, 15),
    "contract": (79.6, 89.5, 11, 4.5),
}
FEATURES = [
    ("12 月 16 日入账增量", "+12,000 元", "3 笔续订　全部匹配", 7),
    ("实例规格费待复核", "100 元", "约定 70%　实际 80%", 12),
    ("净成本下降 320 元", "150 元", "资源优化贡献", 11),
    ("12 月 28 日付款缺口", "3,000 元", "应付 8,000　余额 5,000", 16),
]


def highlights(content, md):
    heading, intro = content.split("\n", 1)
    lead, *parts = intro.split("### ")
    result = f"<h2>{escape(heading)}</h2>{md.render(lead)}"
    for part, (label, value, sub, target) in zip(parts, FEATURES, strict=True):
        title, details = part.split("\n", 1)
        result += (
            f'<div class="feature"><div><span>{label}</span><strong>{value}</strong>'
            f"<small>{sub}</small></div><div><h3>{escape(title)}</h3>{md.render(details)}"
            f'<a href="#topic{target:02}">查看操作步骤　→</a></div></div>'
        )
    return result


def figure(match):
    key, caption = match.groups()
    hint = ""
    if key in HIGHLIGHTS:
        x, y, w, h = HIGHLIGHTS[key]
        hint = f'<i style="left:{x}%;top:{y}%;width:{w}%;height:{h}%"></i>'
    return (
        f'<figure class="pic-{key}"><div class="photo"><img src="{png(key)}" alt="{caption}" '
        f'tabindex="0" role="button" title="放大图片">{hint}</div><figcaption>{caption}</figcaption></figure>'
    )


def render():
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    intro, *sections = re.split(r"^## ", (DOCS / "PRODUCT_MANUAL.md").read_text(), flags=re.M)
    title, subject, tagline = [escape(s.strip("# ")) for s in intro.splitlines() if s.strip()]
    features = highlights(sections.pop(1), md)
    bodies, links, nav = [], [], []
    for i, section in enumerate(sections, 1):
        heading, content = section.strip().split("\n", 1)
        num, name = heading.split(" ", 1)
        assert int(num) == i
        name = escape(name)
        if i in GROUPS:
            group = GROUPS[i]
            links.append([])
        anchor = f"topic{num}"
        links[-1].append(f'<a href="#{anchor}">{name}<b>{i + (1 if i == 1 else 3):02}</b></a>')
        nav.append(f'<a href="#{anchor}"><small>{num}</small>{name}</a>')
        body = re.sub(r'<p><img src="manual/images/([a-z0-9]+)\.png" alt="([^"]*)" /></p>', figure, md.render(content))
        if 'src="manual/' in body:
            raise ValueError(f"Unembedded image in {heading}")
        if i == 1:
            body = body.replace("<table>", '<table class="key">', 1)
        if i == 11:
            body = body.replace("</table>", '</table><div class="split"><b>优化 150 元</b><b>折扣 170 元</b></div>', 1)
        bodies.append((anchor, group, f"<h2><em>{num}</em>{name}</h2>{body}"))
    links[0].insert(1, '<a href="#features">四项核心能力<b>03</b></a>')
    nav.insert(1, '<a href="#features"><small>◆</small>四项核心能力</a>')
    bodies.insert(1, ("features", "产品亮点", features))
    index = "".join(
        f"<div><h3>{group}</h3>{''.join(rows)}</div>" for group, rows in zip(GROUPS.values(), links, strict=True)
    )
    roles = [
        ("技术负责人", 3, "驾驶舱", 11, "核验收益"),
        ("运维人员", 6, "异常明细", 9, "降配风险"),
        ("财务人员", 16, "资金计划", 20, "锁账报表"),
        ("采购人员", 12, "合同差异", 13, "续订试算"),
    ]
    routes = "".join(
        f'<div><b>{role}</b><a href="#topic{i:02}">{a}</a> → <a href="#topic{j:02}">{b}</a></div>'
        for role, i, a, j, b in roles
    )
    bodies.insert(
        2,
        (
            "contents",
            "阅读指引",
            f'<h2>从你的工作开始</h2><div class="roles">{routes}</div>'
            f'<div class="toc">{index}</div>'
            '<p class="hint">右侧数字为页码。点击标题跳转，页脚可返回目录。网页版支持搜索及放大配图。</p>',
        ),
    )
    pages = []
    for n, (anchor, group, body) in enumerate(bodies, 2):
        pages.append(
            f'<section id="{anchor}"><header>{BRAND}<span>产品手册　 /　 {group}</span></header>'
            f'<article>{body}</article><footer><a href="#contents">返回目录</a>'
            f"<span>桌面版　 ·　 2026.12</span><b>{n:02}　/　{len(bodies) + 1}</b></footer></section>"
        )
    template = (ASSETS / "reader.template").read_text()
    values = dict(
        title=title,
        subject=subject,
        tagline=tagline,
        brand=BRAND,
        nav="".join(nav),
        cover=png("dashboard"),
        pages="".join(pages),
    )
    return re.sub(r"@([a-z]+)@", lambda m: values[m[1]], template)


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True, parents=True)
    OUT.write_text(render(), encoding="utf-8")
    print(OUT)
