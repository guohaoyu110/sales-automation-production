"""
Markdown → 纯文本
把系统生成的业务文档（Markdown）转换成可以直接粘贴到邮件/微信的纯文本：
去掉 # ** > 等标记，表格转换成"字段：值"或按列对齐的行。
"""

import re
from typing import List

RULE = "─" * 36


def _strip_inline(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\w)\*(.+?)\*(?!\w)", r"\1", text)
    text = text.replace("`", "")
    return text.strip()


def _parse_row(line: str) -> List[str]:
    return [_strip_inline(cell) for cell in line.strip().strip("|").split("|")]


def _is_separator(line: str) -> bool:
    return bool(re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?", line.strip()))


def _table_to_text(lines: List[str]) -> List[str]:
    rows = [_parse_row(line) for line in lines if not _is_separator(line)]
    if not rows:
        return []
    header, data = rows[0], rows[1:]

    # 单行数据的"标签表"：报价单号 | 日期 | ... → 每列一行 "报价单号：xxx"
    if len(data) == 1:
        return [f"{h}：{v}" for h, v in zip(header, data[0]) if h or v]

    # 两列的"项目-值"表 → "项目：值"
    if len(header) == 2:
        return [f"{row[0]}：{row[1]}" if len(row) > 1 and row[1] else row[0] for row in data]

    # 多列明细表 → 表头一行 + 每行用 " | " 分隔（跳过空单元格，例如"小计"行前面的空列）
    out = [" | ".join(header)]
    out += [" | ".join(cell for cell in row if cell) for row in data]
    return out


def markdown_to_plain_text(markdown: str) -> str:
    out: List[str] = []
    table: List[str] = []

    def flush_table():
        if table:
            out.extend(_table_to_text(table))
            out.append("")
            table.clear()

    for raw in markdown.splitlines():
        line = raw.rstrip()
        if line.lstrip().startswith("|"):
            table.append(line)
            continue
        flush_table()

        stripped = line.strip()
        if not stripped:
            if out and out[-1] != "":
                out.append("")
            continue
        if re.fullmatch(r"-{3,}", stripped):
            out.append(RULE)
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level, text = len(heading.group(1)), _strip_inline(heading.group(2))
            if out and out[-1] != "":
                out.append("")
            out.append(f"【{text}】" if level >= 4 else text)
            continue
        if stripped.startswith(">"):
            out.append(_strip_inline(stripped.lstrip("> ")))
            continue
        if stripped.startswith(("- ", "* ")):
            out.append("· " + _strip_inline(stripped[2:]))
            continue
        out.append(_strip_inline(stripped))

    flush_table()
    text = "\n".join(out)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
