"""Preserve searchable Chinese text in Chrome PDFs, then verify links and pages."""

import re
import unicodedata
from pathlib import Path

from pypdf import PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parents[1]
PDF = ROOT / "output/pdf/CloudLens-Product-Manual.pdf"
# On macOS, some PingFang glyphs are shared with CJK radicals. Chrome sometimes
# emits the radical code in the text layer. Only change ToUnicode, never outlines.
VARIANTS = str.maketrans("⺟⺠⻅⻆⻋⻓⻔⻚⻛⻜⻬", "母民见角车长门页风飞齐")


def unicode_line(match):
    start, end, value = match.groups()
    count = int(end, 16) - int(start, 16) + 1 if end else 1
    chars = "".join(chr(int(value, 16) + i) for i in range(count))
    text = unicodedata.normalize("NFKC", chars.translate(VARIANTS))
    if text == chars:
        return match[0]
    codes = " ".join(f"<{ord(c):04X}>" for c in text)
    if end:
        return f"<{start}> <{end}> [{codes}]"
    return f"<{start}> {codes}"


def normalize(reader):
    writer = PdfWriter(clone_from=reader)
    seen = set()
    for page in writer.pages:
        for ref in page["/Resources"].get("/Font", {}).values():
            font = ref.get_object()
            if "/ToUnicode" not in font or ref.idnum in seen:
                continue
            seen.add(ref.idnum)
            cmap = font["/ToUnicode"]
            data = cmap.get_data().decode("ascii")
            corrected = re.sub(
                r"^<([0-9A-F]+)> (?:<([0-9A-F]+)> )?<(2[EF][0-9A-F]{2})>$", unicode_line, data, flags=re.M
            )
            if data != corrected:
                cmap.set_data(corrected.encode("ascii"))
    return writer


def verify(reader):
    body = (ROOT / "docs/PRODUCT_MANUAL.md").read_text()
    titles = ["产品手册", "CloudLens 能帮你做什么", "四项核心能力", "从你的工作开始"]
    titles += re.findall(r"^## [0-9]{2} (.*)$", body, re.M)[1:]
    targets = {k: reader.get_destination_page_number(v) + 1 for k, v in reader.named_destinations.items()}
    assert targets["/contents"] == 4 and targets["/features"] == 3
    links = 0
    for n, (p, title) in enumerate(zip(reader.pages, titles, strict=True), 1):
        text = p.extract_text()
        assert not re.search(r"[\u2e80-\u2fff]", text), n
        assert re.sub(r"\s+", "", title) in re.sub(r"\s+", "", text), (n, title)
        assert 594 < p.mediabox.width < 597 and 840 < p.mediabox.height < 844
        if n >= 5:
            assert targets[f"/topic{n - 3:02}"] == n
        for ref in p["/Annots"]:
            link = ref.get_object()
            assert link["/Dest"] in targets and "/A" not in link
            links += 1
    html = PDF.with_suffix(".html").read_text()
    rows = re.findall(r'<a href="#(topic\d+|features)">[^<>]*<b>(\d+)</b>', html)
    assert len(rows) == len(titles) - 2
    assert all(int(num) == targets["/" + key] for key, num in rows)
    print(f"Verified {len(titles)} pages, {links} internal links, {len(targets)} destinations")


if __name__ == "__main__":
    candidate = PDF.with_suffix(".checked.pdf")
    normalize(PdfReader(PDF)).write(candidate)
    verify(PdfReader(candidate))
    candidate.replace(PDF)
