"""CSV/Excel/PDF-table/PDF-report exporters for artifacts-visualization.

All exporters take tabular data as `list[dict]` (rows), consistent with the
row-shape already used elsewhere in the repo (e.g. investigation_engine's
compare_segments/drill_down inputs), and write into the exports folder (see output_dirs.py).

PDF generation uses reportlab (pure-Python, no system deps) — the only
library in this module not already covered by requirements.txt.
"""
from __future__ import annotations

import os
import re
import time
import uuid
from datetime import date
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

import pandas as pd
from artifacts_visualization.output_dirs import exports_dir
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.linecharts import HorizontalLineChart
from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

INK = colors.HexColor("#1f2933")
ACCENT = colors.HexColor("#2f5bd3")
MUTED = colors.HexColor("#6b7280")
LINE = colors.HexColor("#d9dee7")
BAND = colors.HexColor("#f4f6fa")
PALETTE = [ACCENT, *map(colors.HexColor, ("#e8833a", "#2a9d8f", "#9b5de5", "#d1495b", "#8d99ae"))]
MARGIN = 54
WIDTH = A4[0] - 2 * MARGIN


def _exports_dir() -> str:
    return str(exports_dir())


def _out_path(prefix: str, ext: str, file_name: str | None = None) -> str:
    """The user's name for the file when given (never overwriting), else a unique one."""
    name = re.sub(r"[^\w .()-]+", " ", file_name or "").strip(" .")
    if name.lower().endswith(f".{ext}"):
        name = name[: -len(ext) - 1]
    if not name:
        return os.path.join(_exports_dir(), f"{prefix}_{int(time.time())}_{uuid.uuid4().hex[:8]}.{ext}")
    name = name[:80]
    path, n = os.path.join(_exports_dir(), f"{name}.{ext}"), 2
    while os.path.exists(path):
        path, n = os.path.join(_exports_dir(), f"{name} ({n}).{ext}"), n + 1
    return path


def export_csv(data: list[dict], filename_prefix: str = "dataset", file_name: str | None = None) -> str:
    df = pd.DataFrame(data)
    path = _out_path(filename_prefix, "csv", file_name)
    df.to_csv(path, index=False)
    return path


def export_excel(
    data: list[dict],
    filename_prefix: str = "dataset",
    sheet_name: str = "Sheet1",
    file_name: str | None = None,
) -> str:
    df = pd.DataFrame(data)
    path = _out_path(filename_prefix, "xlsx", file_name)
    df.to_excel(path, index=False, sheet_name=sheet_name)
    return path


@lru_cache(maxsize=1)
def _fonts() -> tuple[str, str]:
    """Segoe UI where Windows has it (it can print the rupee sign), else the built-in Helvetica."""
    folder = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    regular, bold = folder / "segoeui.ttf", folder / "segoeuib.ttf"
    if regular.is_file() and bold.is_file():
        pdfmetrics.registerFont(TTFont("Body", str(regular)))
        pdfmetrics.registerFont(TTFont("Body-Bold", str(bold)))
        pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold")
        return "Body", "Body-Bold"
    return "Helvetica", "Helvetica-Bold"


def _style(name: str, size: float, **extra) -> ParagraphStyle:
    regular, bold = _fonts()
    font = bold if extra.pop("bold", False) else regular
    extra.setdefault("textColor", INK)
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=size * 1.45, **extra)


def _inline(text: str) -> str:
    """Escape for reportlab's markup, keeping **bold** and dropping backticks."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escape(str(text).replace("`", "")))


def _table(rows: list[list[str]]) -> Table:
    columns = max(len(r) for r in rows)
    cell, header = _style("cell", 9), _style("header", 9, bold=True, textColor=colors.white)
    data = [
        [Paragraph(_inline(v), header if i == 0 else cell) for v in r + [""] * (columns - len(r))]
        for i, r in enumerate(rows)
    ]
    table = Table(data, colWidths=[WIDTH / columns] * columns, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BAND]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return table


def _blocks(body: str) -> list:
    """The small part of Markdown that models write: headings, bullets, tables, paragraphs."""
    flow: list = []
    text: list[str] = []
    rows: list[list[str]] = []
    body_style = _style("body", 10.5, spaceAfter=6)
    bullet_style = _style("bullet", 10.5, leftIndent=16, bulletIndent=4, spaceAfter=2)

    def flush() -> None:
        if text:
            flow.append(Paragraph(_inline(" ".join(text)), body_style))
            text.clear()
        if rows:
            flow.extend([_table(rows), Spacer(1, 10)])
            rows.clear()

    for raw in str(body).splitlines():
        line = raw.strip()
        bullet = re.match(r"(?:[-*\u2022]|(\d+)[.)])\s+(.*)", line)
        if "|" in line and (line.startswith("|") or line.count("|") >= 2 or rows):
            if text:
                flush()
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                rows.append(cells)
        elif not line:
            flush()
        elif line.startswith("#"):
            flush()
            flow.append(Paragraph(_inline(line.lstrip("# ")), _style("h3", 11.5, bold=True, spaceAfter=4)))
        elif bullet:
            flush()
            mark = f"{bullet[1]}." if bullet[1] else "\u2022"
            flow.append(Paragraph(_inline(bullet[2]), bullet_style, bulletText=mark))
        else:
            if rows:
                flush()
            text.append(line)
    flush()
    return flow


def _chart(payload: dict) -> list:
    """A static bar, line or pie chart from chart_data.prepare's payload."""
    labels = [str(v) for v in payload["labels"]]
    series = [[v or 0 for v in s["data"]] for s in payload["series"]]
    drawing = Drawing(WIDTH, 220)
    regular, _ = _fonts()
    if payload["type"] in ("pie", "doughnut"):
        chart = Pie()
        chart.x, chart.y, chart.width, chart.height = WIDTH / 2 - 85, 25, 170, 170
        chart.data = series[0]
        chart.labels = [f"{name}: {value:,g}" for name, value in zip(labels, series[0])]
        chart.slices.fontName = regular
        for i in range(len(labels)):
            chart.slices[i].fillColor = PALETTE[i % len(PALETTE)]
    else:
        line = payload["type"] in ("line", "area")
        chart = HorizontalLineChart() if line else VerticalBarChart()
        chart.x, chart.y, chart.width, chart.height = 45, 45, WIDTH - 60, 160
        chart.data = series
        chart.categoryAxis.categoryNames = labels
        chart.categoryAxis.labels.fontName = chart.valueAxis.labels.fontName = regular
        if len(labels) > 6:
            chart.categoryAxis.labels.angle = 30
            chart.categoryAxis.labels.boxAnchor = "ne"
        chart.valueAxis.valueMin = min(0, *(v for s in series for v in s))
        styles = chart.lines if line else chart.bars
        for i in range(len(series)):
            if line:
                styles[i].strokeColor = PALETTE[i % len(PALETTE)]
            else:
                styles[i].fillColor = PALETTE[i % len(PALETTE)]
    drawing.add(chart)
    return [drawing, Spacer(1, 10)]


def _build(path: str, title: str, flow: list) -> str:
    regular, _ = _fonts()

    def footer(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont(regular, 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, 30, "Causly Analyst")
        canvas.drawRightString(A4[0] - MARGIN, 30, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        path, pagesize=A4, title=title,
        leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=MARGIN,
    )
    heading = [
        Paragraph(_inline(title), _style("title", 20, bold=True)),
        Paragraph(f"{date.today():%d %B %Y}", _style("date", 9, textColor=MUTED, spaceAfter=16)),
    ]
    doc.build(heading + flow, onFirstPage=footer, onLaterPages=footer)
    return path


def export_pdf_table(
    data: list[dict], title: str = "Dataset", filename_prefix: str = "dataset", file_name: str | None = None
) -> str:
    """Render tabular data as a PDF table."""
    df = pd.DataFrame(data)
    rows = [[str(c) for c in df.columns]] + df.astype(str).values.tolist()
    return _build(_out_path(filename_prefix, "pdf", file_name or title), title, [_table(rows)])


def export_report(
    title: str, sections: list[dict], filename_prefix: str = "report", file_name: str | None = None
) -> str:
    """Render a report (title + heading/body sections, each optionally with a chart) as PDF."""
    flow: list = []
    for section in sections:
        flow.append(Paragraph(
            _inline(section["heading"]),
            _style("h2", 13.5, bold=True, textColor=ACCENT, spaceBefore=10, spaceAfter=6, keepWithNext=1),
        ))
        flow.extend(_blocks(section["body"]))
        if section.get("chart_data"):
            flow.extend(_chart(section["chart_data"]))
    return _build(_out_path(filename_prefix, "pdf", file_name or title), title, flow)
