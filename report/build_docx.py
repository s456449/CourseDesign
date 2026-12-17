# -*- coding: utf-8 -*-
"""Build the course-design report (.docx) from report_content.py."""
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

import report_content as C

BASE = Path(__file__).resolve().parent
OUT = BASE / "智能家居系统课程设计报告.docx"
HEADER_TEXT = "淮阴工学院《嵌入式系统开发与设计》课程设计报告"
BODY_FONT = "宋体"
HEAD_FONT = "黑体"
EN_FONT = "Times New Roman"
BODY_SIZE = 10.5
BODY_LINE = 1.2
TABLE_SIZE = 8.5
FIGURE_SCALE = 0.88


def set_run_font(run, cn=BODY_FONT, en=EN_FONT, size=BODY_SIZE, bold=False, italic=False):
    run.font.name = en
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = RGBColor(0, 0, 0)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), en)
    rfonts.set(qn("w:hAnsi"), en)
    rfonts.set(qn("w:eastAsia"), cn)


def style_font(style, cn, en, size, bold=False):
    style.font.name = en
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = RGBColor(0, 0, 0)
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), en)
    rfonts.set(qn("w:hAnsi"), en)
    rfonts.set(qn("w:eastAsia"), cn)


def add_para(text, size=BODY_SIZE, cn=BODY_FONT, en=EN_FONT, bold=False,
             align=WD_ALIGN_PARAGRAPH.JUSTIFY, indent=True, before=0, after=0,
             line=BODY_LINE, keep_with_next=False):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.alignment = align
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    pf.line_spacing = line
    pf.first_line_indent = Pt(size * 2) if indent else Pt(0)
    pf.keep_with_next = keep_with_next
    run = p.add_run(text)
    set_run_font(run, cn=cn, en=en, size=size, bold=bold)
    return p


def add_heading(text, level):
    p = doc.add_heading(level=level)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.keep_with_next = True
    run = p.add_run(text)
    size = {1: 15, 2: 13, 3: 11.5}.get(level, 11.5)
    set_run_font(run, cn=HEAD_FONT, en=EN_FONT, size=size, bold=True)
    return p


def add_caption(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.keep_with_next = True
    run = p.add_run(text)
    set_run_font(run, size=9.5)


def add_note(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.left_indent = Cm(0)
    run = p.add_run(text)
    set_run_font(run, size=8.5)
    run.font.color.rgb = RGBColor(0x40, 0x40, 0x40)


def add_figure(path, caption, width_cm):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    run = p.add_run()
    run.add_picture(str(path), width=Cm(width_cm * FIGURE_SCALE))
    add_caption(caption)


def set_cell_shading(cell, fill):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def set_cell_margins(cell, top=40, bottom=40, left=70, right=70):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = tcPr.find(qn("w:tcMar"))
    if tcMar is None:
        tcMar = OxmlElement("w:tcMar")
        tcPr.append(tcMar)
    for key, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        el = tcMar.find(qn("w:" + key))
        if el is None:
            el = OxmlElement("w:" + key)
            tcMar.append(el)
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")


def set_cell_text(cell, text, size=TABLE_SIZE, bold=False, center=False):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER if center else WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.05
    lines = str(text).split("\n")
    for i, line in enumerate(lines):
        run = p.add_run(line)
        set_run_font(run, size=size, bold=bold)
        if i < len(lines) - 1:
            run.add_break()


def mark_header_row(row):
    trPr = row._tr.get_or_add_trPr()
    tblHeader = OxmlElement("w:tblHeader")
    tblHeader.set(qn("w:val"), "true")
    trPr.append(tblHeader)
    cantSplit = OxmlElement("w:cantSplit")
    trPr.append(cantSplit)


def add_table(caption, headers, rows, widths, font_size=TABLE_SIZE):
    add_caption(caption)
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    hdr = table.rows[0]
    mark_header_row(hdr)
    for i, h in enumerate(headers):
        cell = hdr.cells[i]
        cell.width = Cm(widths[i])
        set_cell_shading(cell, "D9E2F3")
        set_cell_margins(cell)
        set_cell_text(cell, h, size=font_size, bold=True, center=True)
    for r in rows:
        row = table.add_row()
        trPr = row._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        for i, val in enumerate(r):
            cell = row.cells[i]
            cell.width = Cm(widths[i])
            set_cell_margins(cell)
            set_cell_text(cell, val, size=font_size)
    # small spacing paragraph after table
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0
    run = p.add_run("")
    set_run_font(run, size=4)
    return table


def add_page_break():
    doc.add_page_break()


def add_field(paragraph, field):
    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " %s " % field
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    txt = OxmlElement("w:t")
    txt.text = "1"
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(txt)
    run._r.append(fld_end)
    return run


def setup_page(section):
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)
    section.header_distance = Cm(1.5)
    section.footer_distance = Cm(1.5)
    section.different_first_page_header_footer = True

    header = section.header
    hp = header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hp.paragraph_format.space_after = Pt(0)
    hr = hp.add_run(HEADER_TEXT)
    set_run_font(hr, size=8.5)
    # bottom border of header
    pPr = hp._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "4")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "808080")
    pBdr.append(bottom)
    pPr.append(pBdr)

    footer = section.footer
    fp = footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp.paragraph_format.space_before = Pt(0)
    fp.paragraph_format.space_after = Pt(0)
    r1 = fp.add_run("第 ")
    set_run_font(r1, size=8.5)
    fr = add_field(fp, "PAGE")
    set_run_font(fr, size=8.5)
    r2 = fp.add_run(" 页")
    set_run_font(r2, size=8.5)


def build_cover():
    for _ in range(2):
        add_para("", size=12, indent=False, after=0, before=0)
    add_para("淮阴工学院自动化学院", size=22, cn=HEAD_FONT, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, before=0, after=18, line=1.2)
    add_para("嵌入式系统开发与设计", size=18, cn=HEAD_FONT,
             align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, before=0, after=2, line=1.2)
    add_para("课程设计报告", size=30, cn=HEAD_FONT, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, before=2, after=36, line=1.2)
    add_para(C.TITLE_CN, size=26, cn=HEAD_FONT, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, before=0, after=4, line=1.3)
    add_para(C.SUBTITLE_CN, size=15, cn=HEAD_FONT,
             align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, before=0, after=44, line=1.3)
    fields = [
        ("学    院", "自动化学院"),
        ("专    业", "________________"),
        ("班    级", "________________"),
        ("姓    名", "________________"),
        ("学    号", "________________"),
        ("指导教师", "沈骞、张宇翔"),
        ("完成日期", "2026 年 12 月"),
    ]
    for label, value in fields:
        add_para("%s：%s" % (label, value), size=14,
                 align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, before=0, after=6, line=1.2)
    add_page_break()


def build_abstracts():
    add_para("摘  要", size=18, cn=HEAD_FONT, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, before=0, after=18, line=1.2)
    add_para(C.ABSTRACT_CN, size=11, indent=True, after=10, line=1.35)
    p = doc.add_paragraph()
    p.paragraph_format.first_line_indent = Pt(22)
    p.paragraph_format.line_spacing = 1.35
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    r = p.add_run("关键词：")
    set_run_font(r, size=11, bold=True)
    r = p.add_run(C.KEYWORDS_CN)
    set_run_font(r, size=11)
    add_page_break()

    add_para(C.TITLE_EN, size=15, cn=EN_FONT, en=EN_FONT, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, before=0, after=8, line=1.2)
    add_para("Abstract", size=14, cn=EN_FONT, en=EN_FONT, bold=True,
             align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, before=0, after=10, line=1.2)
    add_para(C.ABSTRACT_EN, size=11, en=EN_FONT, indent=True, after=10, line=1.35)
    p = doc.add_paragraph()
    p.paragraph_format.first_line_indent = Pt(22)
    p.paragraph_format.line_spacing = 1.35
    r = p.add_run("Keywords: ")
    set_run_font(r, en=EN_FONT, size=11, bold=True)
    r = p.add_run(C.KEYWORDS_EN)
    set_run_font(r, en=EN_FONT, size=11)
    add_page_break()


def render_blocks(blocks):
    for block in blocks:
        kind = block[0]
        if kind == "h1":
            add_heading(block[1], 1)
            p = doc.paragraphs[-1]
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(10)
        elif kind == "h2":
            add_heading(block[1], 2)
            p = doc.paragraphs[-1]
            p.paragraph_format.space_before = Pt(12)
            p.paragraph_format.space_after = Pt(4)
        elif kind == "h3":
            add_heading(block[1], 3)
            p = doc.paragraphs[-1]
            p.paragraph_format.space_before = Pt(8)
            p.paragraph_format.space_after = Pt(2)
        elif kind == "p":
            add_para(block[1], size=BODY_SIZE, indent=True, after=0, line=BODY_LINE)
        elif kind == "note":
            add_note(block[1])
        elif kind == "fig":
            add_figure(BASE / block[1], block[2], block[3])
        elif kind == "table":
            add_table(block[1], block[2], block[3], block[4], block[5] if len(block) > 5 else TABLE_SIZE)
        elif kind == "pagebreak":
            add_page_break()
        else:
            raise ValueError("unknown block type: %r" % (kind,))


def compact_blocks(blocks):
    """Drop redundant subsections/tables so the main body stays within 10-20 pages."""
    omit_titles = {
        "2.5 本章小结", "3.6 本章小结", "4.6 程序设计要点", "4.7 本章小结",
        "5.6 本章小结", "6.5 优化方向", "6.6 本章小结", "7.4 展望",
    }
    omit_tables = {"表 4-1 主要软件模块与职责"}
    out = []
    skip_para = False
    for b in blocks:
        if b[0] in ("h1", "h2", "h3"):
            if b[1] in omit_titles:
                skip_para = True
                continue
            skip_para = False
            out.append(b)
        elif b[0] == "table" and b[1] in omit_tables:
            continue
        elif b[0] == "p" and skip_para:
            continue
        else:
            out.append(b)
    return out


def render_references():
    for idx, ref in enumerate(C.REFERENCES, 1):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        pf = p.paragraph_format
        pf.left_indent = Cm(0.85)
        pf.first_line_indent = Cm(-0.85)
        pf.space_before = Pt(0)
        pf.space_after = Pt(3)
        pf.line_spacing = 1.15
        r = p.add_run("[%d] %s" % (idx, ref))
        set_run_font(r, size=10)


def build():
    global doc
    doc = Document()
    doc.core_properties.title = "智能家居系统课程设计报告"
    doc.core_properties.subject = "嵌入式系统开发与设计课程设计"
    doc.core_properties.author = "课程设计小组"
    doc.core_properties.comments = "基于 XC-IOT-VLA 实验箱的智能家居系统"

    normal = doc.styles["Normal"]
    style_font(normal, BODY_FONT, EN_FONT, BODY_SIZE, False)
    normal.paragraph_format.line_spacing = BODY_LINE
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    for level, size in ((1, 15), (2, 13), (3, 11.5)):
        st = doc.styles["Heading %d" % level]
        style_font(st, HEAD_FONT, EN_FONT, size, True)
        st.paragraph_format.keep_with_next = True
        st.paragraph_format.space_before = Pt(8)
        st.paragraph_format.space_after = Pt(4)
        st.paragraph_format.line_spacing = 1.25

    section = doc.sections[0]
    setup_page(section)

    build_cover()
    build_abstracts()
    # 为控制正文篇幅，章节之间不强制分页；仅附录保留单独起页。
    blocks = [b for b in C.BLOCKS if b[0] != "pagebreak"]
    render_blocks(compact_blocks(blocks))
    render_references()
    render_blocks(C.APPENDIX)

    doc.save(str(OUT))
    print("saved", OUT)


if __name__ == "__main__":
    build()
