"""Paginate finance report rows with repeatable headers and exact column widths."""

from pathlib import Path


def render(out, rows, statements):
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    path = Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")
    font = "CloudLensCJK" if path.exists() else "STSong-Light"
    if font not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font, str(path), subfontIndex=0) if path.exists() else UnicodeCIDFont(font))
    canvas = Canvas(out, pagesize=A4)
    canvas.setTitle("CloudLens 资源成本与付款明细")
    first, last = statements[0]["period"], statements[-1]["period"]
    interval = first if first == last else f"{first} 至 {last}"
    if first != last:
        rows = [rows[0], *rows[-4:], *rows[1:-4]]
    dark = "#153550"
    teal = "#086C67"
    muted = "#4E657A"

    def text(x, y, value, size=10, color=dark, right=False):
        canvas.setFillColor(HexColor(color))
        canvas.setFont(font, size)
        draw = canvas.drawRightString if right else canvas.drawString
        draw(x, y, str(value))

    def bar(y, h, color):
        canvas.setFillColor(HexColor(color))
        canvas.rect(32, y, 531, h, fill=1, stroke=0)

    def header():
        text(40, 798, "CloudLens", 14, teal)
        text(122, 797, "资源成本与付款明细", 17)
        text(555, 798, interval, 11, muted, True)
        bar(752, 26, dark)
        for x, v in zip((40, 120, 234, 555), rows[0]):
            text(x, 761, v, 10, "#FFFFFF", x == 555)
        bar(48, 0.7, "#D3E0EB")
        text(40, 30, "金额按人民币列示，缺少数据的项目不计为零。", 9, muted)
        text(555, 30, f"第 {canvas.getPageNumber()} 页", 9, muted, True)
        return 752

    def wrap(name):
        line = ""
        for char in str(name).replace(" · ", " / ").replace("·", "/").replace("\n", " "):
            if pdfmetrics.stringWidth(line + char, font, 10) > 205:
                yield line
                line = ""
            line += char
        yield line

    y = header()
    for i, (period, label, name, value) in enumerate(rows[1:]):
        parts = list(wrap(name))
        while parts:
            count = min(40, len(parts))
            height = 16 * count + 6
            if y - height < 54:
                canvas.showPage()
                y = header()
            if label == "合计":
                bar(y - height, height, "#E3F2F0")
            elif i % 2:
                bar(y - height, height, "#F3F7FB")
            text(40, y - 15, period, 10, muted)
            text(120, y - 15, label, 10, teal if label == "合计" else dark)
            for j, line in enumerate(parts[:count]):
                text(234, y - 15 - 16 * j, line)
            if value is not None:
                text(555, y - 15, f"{float(value):,.4f}", 10, teal if label == "合计" else dark, True)
            y -= height
            parts = parts[count:]
            value = None
    canvas.save()
