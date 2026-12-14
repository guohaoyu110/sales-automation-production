"""
业务文档 PDF 导出
把系统生成的 Markdown 文档（报价单、技师工单、审批单等）排版成 A4 PDF。
内容来源与页面显示、纯文本复制是同一份 Markdown，只维护一份。

中文字体使用 reportlab 内置的 Adobe 标准 CJK 字体 STSong-Light（宋体），
不需要随项目打包字体文件，服务器上也无需安装字体。
"""

import html
import io
import re
from datetime import datetime
from typing import List, Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.fonts import addMapping
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONT = "STSong-Light"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))
# 该字体没有粗体/斜体，把 <b>/<i> 映射回同一字体，强调改用颜色
for bold in (0, 1):
    for italic in (0, 1):
        addMapping(FONT, bold, italic, FONT)

NAVY = colors.HexColor("#1F3A5F")
EMPHASIS = "#0B2545"
GRID = colors.HexColor("#C9D3DF")
LABEL_BG = colors.HexColor("#F2F5F9")
TOTAL_BG = colors.HexColor("#E6EDF5")
NOTE_BG = colors.HexColor("#FFF6E5")
GREY = colors.HexColor("#666666")

PAGE_W, PAGE_H = A4
MARGIN = 16 * mm
CONTENT_W = PAGE_W - 2 * MARGIN


def _style(name, size=9.5, leading=None, color=colors.black, align=TA_LEFT, **kw):
    return ParagraphStyle(
        name, fontName=FONT, fontSize=size, leading=leading or size * 1.45,
        textColor=color, alignment=align, wordWrap="CJK", **kw,
    )


STYLES = {
    "company": _style("company", 15, color=NAVY, spaceAfter=1),
    "title": _style("title", 17, color=NAVY, align=TA_CENTER, spaceBefore=4, spaceAfter=8),
    "section": _style("section", 11.5, color=NAVY, spaceBefore=9, spaceAfter=4),
    "body": _style("body", 9.5),
    "small": _style("small", 8, color=GREY),
    "bullet": _style("bullet", 9.5, leftIndent=10, bulletIndent=2),
    "note": _style("note", 9.5, backColor=NOTE_BG, borderPadding=(5, 6, 5, 6),
                   borderColor=colors.HexColor("#F0C27B"), borderWidth=0.6, spaceBefore=4, spaceAfter=6),
    "cell": _style("cell", 8.8),
    "cell_right": _style("cell_right", 8.8, align=TA_RIGHT),
    "cell_center": _style("cell_center", 8.8, align=TA_CENTER),
    "head": _style("head", 8.8, color=colors.white),
    "head_right": _style("head_right", 8.8, color=colors.white, align=TA_RIGHT),
    "head_center": _style("head_center", 8.8, color=colors.white, align=TA_CENTER),
}

# 宋体字库不含 emoji 和部分符号：先替换成字库里有的字符，再删除 emoji
# "·"(U+00B7) 在该字体里会显示成三角形，换成 "•"
_REPLACE = {"☐": "□", "☑": "■", "−": "-", "✓": "√", "✔": "√", "·": "•", "\ufe0f": ""}
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]")


def _sanitize(text: str) -> str:
    for old, new in _REPLACE.items():
        text = text.replace(old, new)
    return _EMOJI.sub("", text)


LATIN_FONT = "Helvetica"
# 连续的英文/数字/符号（可含中间空格），不含 "*"，以免拆开 Markdown 的 ** 标记
_LATIN_RUN = re.compile(r"[!-)+-~](?:[ !-)+-~]*[!-)+-~])?")


def _inline(text: str) -> str:
    """Markdown 行内格式 → reportlab 段落标记。
    英文和数字用 Helvetica 排版：宋体里的西文空格过窄，"YJ 1995" 会显示成 "YJ1995"。"""
    text = html.escape(_sanitize(text), quote=False)
    text = _LATIN_RUN.sub(lambda m: f'<font name="{LATIN_FONT}">{m.group(0)}</font>', text)
    text = re.sub(r"\*\*(.+?)\*\*", rf'<font color="{EMPHASIS}"><b>\1</b></font>', text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", text)
    return text.replace("`", "").strip()


def _is_separator(line: str) -> bool:
    return bool(re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?", line.strip()))


def _cells(line: str) -> List[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _alignments(separator: Optional[str], ncols: int) -> List[str]:
    if not separator:
        return ["left"] * ncols
    result = []
    for cell in _cells(separator):
        if cell.endswith(":") and cell.startswith(":"):
            result.append("center")
        elif cell.endswith(":"):
            result.append("right")
        else:
            result.append("left")
    return (result + ["left"] * ncols)[:ncols]


def _visible_len(text: str) -> float:
    """估算显示宽度：中文按2个字符宽"""
    plain = re.sub(r"\*\*|`", "", text)
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in plain)


CELL_PADDING = 10  # 左右内边距合计（pt）


def _min_token_width(text: str) -> float:
    """单元格里最长的不可断开英文/数字串（如零件编号 BRAKE-WRANGLER-YJ）的宽度。
    中文可以在任意字之间换行，只有连续的英文/数字/符号不能断。"""
    plain = re.sub(r"\*\*|`", "", text)
    tokens = re.findall(r"[\x21-\x7e]+", plain)
    # 英文/数字按 Helvetica 排版（见 _inline），宽度也要按 Helvetica 计算，留 2pt 余量
    return max((pdfmetrics.stringWidth(t, LATIN_FONT, 8.8) for t in tokens), default=0) + CELL_PADDING + 2


def _column_widths(rows: List[List[str]], ncols: int) -> List[float]:
    # 每列至少容纳最长的不可断开串，剩余宽度按内容长度分配
    minimum = [max(_min_token_width(r[col]) for r in rows) for col in range(ncols)]
    weights = [min(max(max(_visible_len(r[col]) for r in rows), 6), 60) for col in range(ncols)]
    if sum(minimum) >= CONTENT_W:
        return [CONTENT_W * m / sum(minimum) for m in minimum]
    widths = [CONTENT_W * w / sum(weights) for w in weights]
    # 把不够宽的列补到最小宽度，从其他列按比例扣回
    for _ in range(ncols):
        short = [i for i in range(ncols) if widths[i] < minimum[i] - 0.01]
        if not short:
            break
        deficit = sum(minimum[i] - widths[i] for i in short)
        for i in short:
            widths[i] = minimum[i]
        donors = [i for i in range(ncols) if i not in short and widths[i] > minimum[i]]
        room = sum(widths[i] - minimum[i] for i in donors)
        for i in donors:
            widths[i] -= deficit * (widths[i] - minimum[i]) / room
    return widths


def _table(lines: List[str]) -> Table:
    separator = next((l for l in lines if _is_separator(l)), None)
    rows = [_cells(l) for l in lines if not _is_separator(l)]
    ncols = max(len(r) for r in rows)
    rows = [r + [""] * (ncols - len(r)) for r in rows]
    aligns = _alignments(separator, ncols)
    has_header = separator is not None

    data = []
    for r_idx, row in enumerate(rows):
        header = has_header and r_idx == 0
        cells = []
        for c_idx, cell in enumerate(row):
            key = ("head" if header else "cell") + {"left": "", "right": "_right", "center": "_center"}[aligns[c_idx]]
            cells.append(Paragraph(_inline(cell), STYLES[key]))
        data.append(cells)

    table = Table(data, colWidths=_column_widths(rows, ncols), repeatRows=1 if has_header else 0)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.5, GRID),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]
    if has_header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), NAVY))
    # "项目 | 内容" 两列表：左列做标签底色
    if ncols == 2 and len(rows) > 2:
        style.append(("BACKGROUND", (0, 1), (0, -1), LABEL_BG))
    # 合计行（单元格内容为加粗）加底色
    for r_idx, row in enumerate(rows):
        if r_idx == 0 and has_header:
            continue
        filled = [c for c in row if c]
        if filled and all(c.startswith("**") and c.endswith("**") for c in filled):
            style.append(("BACKGROUND", (0, r_idx), (-1, r_idx), TOTAL_BG))
    table.setStyle(TableStyle(style))
    return table


def _flowables(markdown: str) -> list:
    story, table_lines = [], []
    first_heading = True

    def flush_table():
        if table_lines:
            story.append(_table(table_lines))
            story.append(Spacer(1, 4))
            table_lines.clear()

    for raw in markdown.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if stripped.startswith("|"):
            table_lines.append(stripped)
            continue
        flush_table()

        if not stripped:
            continue
        if re.fullmatch(r"-{3,}", stripped):
            story.append(HRFlowable(width="100%", thickness=0.8, color=NAVY, spaceBefore=4, spaceAfter=6))
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level, text = len(heading.group(1)), heading.group(2)
            if first_heading and level == 3:
                story.append(Paragraph(_inline(text), STYLES["company"]))   # 信头公司名
            elif level <= 2:
                story.append(Paragraph(_inline(text), STYLES["title"]))     # 文档标题
            else:
                story.append(Paragraph(_inline(text), STYLES["section"]))   # 章节标题
            first_heading = False
            continue
        if stripped.startswith(">"):
            story.append(Paragraph(_inline(stripped.lstrip("> ")), STYLES["note"]))
            continue
        if stripped.startswith(("- ", "* ")):
            story.append(Paragraph(_inline(stripped[2:]), STYLES["bullet"], bulletText="•"))
            continue
        numbered = re.match(r"^(\d+)\.\s+(.*)$", stripped)
        if numbered:
            story.append(Paragraph(_inline(numbered.group(2)), STYLES["bullet"], bulletText=f"{numbered.group(1)}."))
            continue
        if re.fullmatch(r"\*[^*].*[^*]\*", stripped):
            story.append(Paragraph(_inline(stripped.strip("*")), STYLES["small"]))
            continue
        story.append(Paragraph(_inline(stripped), STYLES["body"]))

    flush_table()
    return story


def markdown_to_pdf(markdown: str, title: str = "业务文档", footer: str = "") -> bytes:
    """把业务文档 Markdown 转成 PDF，返回文件内容（bytes）"""
    buffer = io.BytesIO()
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")

    def draw_footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(FONT, 7.5)
        canvas.setFillColor(GREY)
        canvas.drawString(MARGIN, 9 * mm, _sanitize(footer))
        canvas.drawRightString(PAGE_W - MARGIN, 9 * mm, f"{title} ｜ 第 {doc.page} 页 ｜ 生成于 {generated}")
        canvas.setStrokeColor(GRID)
        canvas.line(MARGIN, 12 * mm, PAGE_W - MARGIN, 12 * mm)
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
        topMargin=14 * mm, bottomMargin=18 * mm, title=title, author=footer or "RESTOMOD",
    )
    doc.build(_flowables(markdown), onFirstPage=draw_footer, onLaterPages=draw_footer)
    return buffer.getvalue()
