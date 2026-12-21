"""Build the offline CloudLens reader from the three reviewed Markdown sources."""
import re
from base64 import b64encode
from html import escape
from pathlib import Path

from markdown_it import MarkdownIt

DOCS = Path(__file__).resolve().parents[1] / "docs"
SOURCES = [
    ("guide", "产品手册", "按任务查入口、核算口径与操作步骤", "PRODUCT_MANUAL.md"),
    ("review", "回归走查", "测试证据、差异解释与验证边界", "REGRESSION_2026-12-21.md"),
    ("roadmap", "产品规划", "未来 90 天重点与全年交付建议", "PRODUCT_DIRECTION.md"),
]


def render():
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    nav = []
    body = []
    for key, name, intro, filename in SOURCES:
        content = (DOCS / filename).read_text(encoding="utf-8")
        for anchor, _, _, target in SOURCES:
            content = content.replace(f"]({target})", f"](#{anchor})")
        title, *chapters = re.split(r"^## ", content, flags=re.M)
        nav.append(f'<a class="book" href="#{key}">{name}</a>')
        body.append(f'<article id="{key}"><header><small>{intro}</small>{md.render(title)}</header>')
        for index, chapter in enumerate(chapters, 1):
            label, detail = chapter.split("\n", 1)
            label = escape(re.sub(r"^\d+[.]?\s+", "", label))
            anchor = f"{key}-{index}"
            nav.append(f'<a href="#{anchor}"><i>{index:02}</i>{label}</a>')
            body.append(f'<section id="{anchor}"><h2><b>{index:02}</b>{label}</h2>{md.render(detail)}</section>')
        body.append("</article>")
    pages = "".join(body).replace("<table>", '<div class="scroll"><table>').replace("</table>", "</table></div>")
    def inline_figure(match):
        raw = (DOCS / "manual/images" / match[1]).read_bytes()
        return 'src="data:image/png;base64,' + b64encode(raw).decode("ascii") + '"'

    pages = re.sub(r'src="manual/images/([a-z0-9]+\.png)"', inline_figure, pages)
    return TEMPLATE.replace("@NAV@", "".join(nav)).replace("@PAGES@", pages)


TEMPLATE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>CloudLens · 产品手册、回归报告与发展规划</title>
<style>
*{box-sizing:border-box}html{scroll-padding-top:78px}body{margin:0;background:#f4f6f8;color:#22354b;
font:16px/1.85 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
a{color:#006e73;text-underline-offset:4px}nav,aside{position:fixed;z-index:2}nav{inset:0 0 auto;height:64px;
background:#112842;display:flex;align-items:center;gap:22px;padding:0 32px;color:#eef9fa;font-size:14px}
nav strong{font:700 21px system-ui;letter-spacing:-.6px;margin-right:18px}nav a{color:#c5d7e8;text-decoration:none}
nav a:hover,nav a.on{color:#79edded}nav span{margin-left:auto;opacity:.75;font-variant-numeric:tabular-nums}
button,input{font:inherit;border:1px solid #d8e1e6;border-radius:7px;padding:5px 12px}
button{color:white;cursor:pointer;background:#214463;border-color:#52708a}
aside{top:64px;bottom:0;width:286px;background:white;overflow:auto;border-right:1px solid #dce3eb;padding:18px}
aside a{display:flex;gap:10px;text-decoration:none;padding:6px 8px;
color:#364b60;font-size:14px;line-height:1.6;border-radius:5px}
aside a:hover,aside .on{color:#00676c;background:#e0f5f1}aside i{color:#72899d;font:12px/2 monospace}
aside .book{margin-top:14px;font-size:16px;font-weight:bold;color:#102f4e}
.search{background:white;position:sticky;top:-18px;padding:10px 0}input{width:100%;font-size:14px;background:#f4f7f9}
output{display:block;font-size:13px;color:#566d82}main{margin:64px 0 0 286px;padding:10px 4vw 60px}
article{max-width:1024px;margin:auto}
header,section{border:1px solid #dfe7ed;background:white;margin:20px auto;padding:30px 4%;border-radius:12px}
header{background:#173953;color:white;border:none;border-left:6px solid #23b6a5}header a,header small{color:#8de1d9}
h1,h2,h3{line-height:1.42;margin:0 0 16px}h1{font-size:30px;margin-top:10px}
h2{color:#103154;font-size:23px;display:flex;gap:12px;align-items:baseline}h2 b{color:#087b78;font:600 17px monospace}
h3{margin:26px 0 12px;font-size:18px;color:#14605f}p{margin:12px 0}ul,ol{padding-left:24px}li{margin:8px 0}
li::marker{color:#007a75;font-weight:600}p:last-child{margin-bottom:0}
.scroll{overflow:auto;margin:18px 0}table{border-collapse:collapse;font-size:14px;line-height:1.7;width:100%}
th,td{text-align:left;vertical-align:top;padding:11px 13px;border:1px solid #dce6ec;min-width:95px}
td:first-child{font-weight:600;color:#193855;min-width:120px}th{color:#125557;background:#e1f2f0}
tr:nth-child(even){background:#f7f9fa}pre{overflow:auto;padding:16px;background:#122d43;color:#e6f5f5;font-size:13px;white-space:pre-wrap;overflow-wrap:anywhere}
article img{display:block;max-width:100%;height:auto;margin:auto}
code{overflow-wrap:anywhere}footer{margin:32px auto;max-width:1024px;color:#546e80;font-size:13px}
@media(max-width:960px){aside{width:228px}main{margin-left:228px;padding:8px 16px}nav{gap:12px;padding:0 16px}}
@media print{nav,aside,footer{display:none}main{margin:0;padding:0}body{background:white;font-size:10pt;color:black}
header,section{border:0;background:white;color:black;margin:0;padding:8px 0}header a,header small{color:#00635e}
.scroll{overflow:visible}article+article{break-before:page}h1,h2,h3{break-after:avoid}tr{break-inside:avoid}th,td,td:first-child{min-width:0;padding:5px;font-size:9pt}
pre{background:white;color:black;font-size:8pt}@page{size:A4;margin:15mm}}
</style>
<nav><strong>CloudLens</strong>
<a href="#guide">产品手册</a><a href="#review">回归走查</a><a href="#roadmap">产品规划</a>
<span>2026.12.21</span><button onclick="window.print()">打印当前内容</button></nav>
<aside><div class="search"><input type="search" aria-label="搜索全文" placeholder="搜索全文，如 合同、月结">
<output aria-live="polite"></output></div>@NAV@</aside>
<main>@PAGES@
<footer>CloudLens · 本地评审版　/　附录中的项目文档链接需要同目录文件。搜索后打印仅含匹配章节。</footer></main>
<script>
const input=document.querySelector("input"),sections=[...document.querySelectorAll("section")];
function filter(){
 const q=input.value.trim().toLowerCase();let n=0;
 for(const el of sections){
  el.hidden=!el.textContent.toLowerCase().includes(q);
  document.querySelector('aside a[href="#'+el.id+'"]').hidden=el.hidden;
  if(!el.hidden)n++;
 }
 for(const el of document.querySelectorAll("article")){
  el.hidden=!el.querySelector("section:not([hidden])");
  document.querySelector('aside a[href="#'+el.id+'"]').hidden=el.hidden;
 }
 document.querySelector("output").textContent=q?(n?"匹配 "+n+" 章":"没有匹配章节，请更换关键词"):"";
}
input.oninput=()=>{filter();window.scrollTo(0,0)};
document.addEventListener("click",e=>{
 const link=e.target.closest('a[href^="#"]');if(!link)return;
 const dest=document.querySelector(link.hash);if(dest&&dest.hidden){input.value="";filter()}
});
function here(){
 const id=location.hash||"#guide";
 for(const a of document.querySelectorAll("nav a,aside a"))
   a.classList.toggle("on",a.hash===id||(a.closest("nav")&&a.hash===id.split("-")[0]));
}
window.onhashchange=here;here();
</script><style>[hidden]{display:none!important}</style></html>"""

if __name__ == "__main__":
    (DOCS / "CloudLens.html").write_text(render(), encoding="utf-8")
