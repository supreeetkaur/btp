"""Builds the end-semester report (Word file) in the same plain layout as the mid-term report.

    python3 endsem_report/build_report.py            -> endsem_report/BTP_EndSem_Report.docx
    soffice --headless --convert-to pdf ...          -> PDF (done by make_report.sh)

Citations are written as {key} in the text and numbered in order of first use.
Table of contents page numbers are read from a first PDF build (toc_pages.json).
"""
import json
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = Path(__file__).parent
FIG = HERE / "figs"
TOC_FILE = HERE / "toc_pages.json"
TOC_PAGES = json.loads(TOC_FILE.read_text()) if TOC_FILE.exists() else {}

FONT = "Times New Roman"

# ---------------------------------------------------------------- references
REFS = {
    "michael26": 'A. E. Michael and F. Roesner, "How agents ask for permission: User permissions for AI agents, from interfaces to enforcement," arXiv preprint arXiv:2607.13718, 2026.',
    "sunshine09": 'J. Sunshine, S. Egelman, H. Almuhimedi, N. Atri, and L. F. Cranor, "Crying wolf: An empirical study of SSL warning effectiveness," in Proc. 18th USENIX Security Symposium, Montreal, Canada, 2009.',
    "bohme10": 'R. Böhme and S. Köpsell, "Trained to accept? A field experiment on consent dialogs," in Proc. ACM Conf. Human Factors in Computing Systems (CHI), Atlanta, USA, 2010.',
    "vance18": 'A. Vance, J. L. Jenkins, B. B. Anderson, D. K. Bjornn, and C. B. Kirwan, "Tuning out security warnings: A longitudinal examination of habituation through fMRI, eye tracking, and field experiments," MIS Quarterly, vol. 42, no. 2, pp. 355-380, 2018.',
    "felt12": 'A. P. Felt, S. Egelman, M. Finifter, D. Akhawe, and D. Wagner, "How to ask for permission," in Proc. 7th USENIX Workshop on Hot Topics in Security (HotSec), Bellevue, USA, 2012.',
    "vance19": 'A. Vance, D. Eargle, J. L. Jenkins, C. B. Kirwan, and B. B. Anderson, "The fog of warnings: How non-essential notifications blur with security warnings," in Proc. 15th Symp. Usable Privacy and Security (SOUPS), Santa Clara, USA, 2019, pp. 407-420.',
    "ancker17": 'J. S. Ancker, A. Edwards, S. Nosal, D. Hauser, E. Mauer, and R. Kaushal, "Effects of workload, work complexity, and repeated alerts on alert fatigue in a clinical decision support system," BMC Medical Informatics and Decision Making, vol. 17, no. 36, 2017.',
    "felt12b": 'A. P. Felt, E. Ha, S. Egelman, A. Haney, E. Chin, and D. Wagner, "Android permissions: User attention, comprehension, and behavior," in Proc. 8th Symp. Usable Privacy and Security (SOUPS), Washington DC, USA, 2012.',
    "shneiderman22": "B. Shneiderman, Human-Centered AI. Oxford, U.K.: Oxford University Press, 2022.",
    "parasuraman00": 'R. Parasuraman, T. B. Sheridan, and C. D. Wickens, "A model for types and levels of human interaction with automation," IEEE Trans. Systems, Man, and Cybernetics - Part A: Systems and Humans, vol. 30, no. 3, pp. 286-297, 2000.',
    "narayanan26": 'Narayanan and Feigh, "Designing for oversight," International Journal of Human-Computer Interaction, Taylor & Francis, 2026, doi: 10.1080/10447318.2026.2618568.',
    "bucinca21": 'Z. Buçinca, M. B. Malaya, and K. Z. Gajos, "To trust or to think: Cognitive forcing functions can reduce overreliance on AI in AI-assisted decision-making," Proc. ACM on Human-Computer Interaction, vol. 5, no. CSCW1, Article 188, 2021.',
    "thompson13": 'C. Thompson, M. Johnson, S. Egelman, D. Wagner, and J. King, "When it\'s better to ask forgiveness than get permission: Designing usable audit mechanisms for mobile permissions," in Proc. 9th Symp. Usable Privacy and Security (SOUPS), 2013.',
    "grinsztajn21": 'N. Grinsztajn, J. Ferret, O. Pietquin, P. Preux, and M. Geist, "There is no turning back: A self-supervised approach for reversibility-aware reinforcement learning," in Advances in Neural Information Processing Systems (NeurIPS), vol. 34, 2021.',
    "ruan24": 'Y. Ruan, H. Dong, A. Wang, S. Pitis, Y. Zhou, J. Ba, Y. Dubois, C. J. Maddison, and T. Hashimoto, "Identifying the risks of LM agents with an LM-emulated sandbox," in Proc. Int. Conf. Learning Representations (ICLR), 2024.',
    "patil24": 'S. G. Patil, T. Zhang, V. Fang, N. C., R. Huang, A. Hao, M. Casado, J. E. Gonzalez, R. A. Popa, and I. Stoica, "GoEX: Perspectives and designs towards a runtime for autonomous LLM applications," arXiv preprint arXiv:2404.06921, 2024.',
    "chen26": 'C. Chen, Z. Zhang, Z. Chen, E. Xu, Y. Yang, I. Khalilov, S. A. Gebreegziabher, Y. Ye, Z. Xiao, Y. Yao, T. Li, and T. J.-J. Li, "Comparing human oversight strategies for computer-use agents," arXiv preprint arXiv:2604.04918, 2026.',
    "mozannar20": 'H. Mozannar and D. Sontag, "Consistent estimators for learning to defer to an expert," in Proc. 37th Int. Conf. Machine Learning (ICML), 2020.',
    "alves24": 'J. V. Alves, D. Leitão, S. Jesus, M. O. P. Sampaio, J. Liébana, P. Saleiro, M. A. T. Figueiredo, and P. Bizarro, "Cost-sensitive learning to defer to multiple experts with workload constraints," Transactions on Machine Learning Research, 2024.',
    "zhang26": 'Z. Zhang, C. C. Nguyen, D. Rosewarne, K. Wells, and G. Carneiro, "Fatigue-aware learning to defer via constrained optimisation," arXiv preprint arXiv:2604.00904, 2026.',
    "ren23": 'A. Z. Ren, A. Dixit, A. Bodrova, S. Singh, S. Tu, N. Brown, P. Xu, L. Takayama, F. Xia, J. Varley, Z. Xu, D. Sadigh, A. Zeng, and A. Majumdar, "Robots that ask for help: Uncertainty alignment for large language model planners," in Proc. 7th Conf. Robot Learning (CoRL), PMLR vol. 229, pp. 661-682, 2023.',
    "zadeh65": 'L. A. Zadeh, "Fuzzy sets," Information and Control, vol. 8, no. 3, pp. 338-353, 1965.',
    "mamdani75": 'E. H. Mamdani and S. Assilian, "An experiment in linguistic synthesis with a fuzzy logic controller," International Journal of Man-Machine Studies, vol. 7, no. 1, pp. 1-13, 1975.',
    "turan26": 'Turan, "headroom: a dataset of AI agent actions with risk labels," GitHub repository github.com/turangenesis/headroom, MIT licence, 2026.',
    "fleiss71": 'J. L. Fleiss, "Measuring nominal scale agreement among many raters," Psychological Bulletin, vol. 76, no. 5, pp. 378-382, 1971.',
    "hart88": 'S. G. Hart and L. E. Staveland, "Development of NASA-TLX (Task Load Index): Results of empirical and theoretical research," Advances in Psychology, vol. 52, pp. 139-183, 1988.',
    "mcp": 'Model Context Protocol, "Specification," 2025. [Online]. Available: modelcontextprotocol.io',
    "docker": 'Docker Inc., "Docker Engine security" and "Running containers," Docker documentation, 2026. [Online]. Available: docs.docker.com',
}
ORDER = []


def cite(text):
    def rep(m):
        keys = [k.strip() for k in m.group(1).split(",")]
        nums = []
        for k in keys:
            if k not in REFS:
                raise KeyError(k)
            if k not in ORDER:
                ORDER.append(k)
            nums.append(ORDER.index(k) + 1)
        return ", ".join(f"[{n}]" for n in nums)
    return re.sub(r"\{([a-z0-9, ]+)\}", rep, text)


# ---------------------------------------------------------------- low-level helpers
doc = Document()
st = doc.styles["Normal"]
st.font.name = FONT
st.font.size = Pt(12)
st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
st.paragraph_format.space_after = Pt(6)
st.paragraph_format.line_spacing = 1.15

sec = doc.sections[0]
sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
for side in ("left_margin", "right_margin"):
    setattr(sec, side, Cm(2.54))
sec.top_margin, sec.bottom_margin = Cm(2.54), Cm(2.3)


def run(p, text, bold=False, italic=False, size=None, font=None):
    r = p.add_run(text)
    r.bold, r.italic = bold, italic
    if size:
        r.font.size = Pt(size)
    if font:
        r.font.name = font
        r._element.rPr.rFonts.set(qn("w:eastAsia"), font)
    r.font.color.rgb = RGBColor(0, 0, 0)
    return r


def rich(p, text, size=None):
    """**bold** and *italic* inside a paragraph."""
    for part in re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*)", cite(text)):
        if part.startswith("**"):
            run(p, part[2:-2], bold=True, size=size)
        elif part.startswith("*"):
            run(p, part[1:-1], italic=True, size=size)
        elif part:
            run(p, part, size=size)


def para(text, align="justify", after=6, size=None, indent=None, keep=False):
    p = doc.add_paragraph()
    p.alignment = {"justify": WD_ALIGN_PARAGRAPH.JUSTIFY, "center": WD_ALIGN_PARAGRAPH.CENTER,
                   "left": WD_ALIGN_PARAGRAPH.LEFT}[align]
    p.paragraph_format.space_after = Pt(after)
    if indent is not None:
        p.paragraph_format.left_indent = Cm(indent)
    if keep:
        p.paragraph_format.keep_with_next = True
    rich(p, text, size)
    return p


_BM = [0]


def anchor(name):
    return "toc_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30]


def bookmark(p, name):
    """Wrap the paragraph in a bookmark so the table of contents can link to it."""
    _BM[0] += 1
    s = OxmlElement("w:bookmarkStart"); s.set(qn("w:id"), str(_BM[0])); s.set(qn("w:name"), anchor(name))
    e = OxmlElement("w:bookmarkEnd"); e.set(qn("w:id"), str(_BM[0]))
    p._p.insert(1 if p._p.pPr is not None else 0, s)
    p._p.append(e)


def h1(name):
    """Level-1 heading. Numbered headings are shown in capitals, as in the mid-term report."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(8)
    p.paragraph_format.keep_with_next = True
    run(p, name.upper() if name[0].isdigit() else name, bold=True, size=14)
    bookmark(p, name)
    return p


def h2(name):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    run(p, name, bold=True, size=12)
    bookmark(p, name)
    return p


def toc_line(lvl, name, page):
    """One clickable line of the table of contents (internal hyperlink to the heading's bookmark)."""
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4 if lvl == 0 else 2)
    p.paragraph_format.left_indent = Cm(0.8 * lvl)
    p.paragraph_format.tab_stops.add_tab_stop(Cm(15.9), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
    link = OxmlElement("w:hyperlink")
    link.set(qn("w:anchor"), anchor(name))
    link.set(qn("w:history"), "1")
    for text in (name, "\t" + str(page)):
        r = OxmlElement("w:r")
        rPr = OxmlElement("w:rPr")
        f = OxmlElement("w:rFonts"); f.set(qn("w:ascii"), FONT); f.set(qn("w:hAnsi"), FONT); rPr.append(f)
        if lvl == 0:
            rPr.append(OxmlElement("w:b"))
        c = OxmlElement("w:color"); c.set(qn("w:val"), "000000"); rPr.append(c)
        sz = OxmlElement("w:sz"); sz.set(qn("w:val"), "24" if lvl == 0 else "22"); rPr.append(sz)
        r.append(rPr)
        if text.startswith("\t"):
            r.append(OxmlElement("w:tab"))
            text = text[1:]
        t = OxmlElement("w:t"); t.text = text; t.set(qn("xml:space"), "preserve"); r.append(t)
        link.append(r)
    p._p.append(link)


def bullets(items, numbered=False):
    for i, t in enumerate(items, 1):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.left_indent = Cm(1.2)
        p.paragraph_format.first_line_indent = Cm(-0.6)
        p.paragraph_format.space_after = Pt(3)
        run(p, f"{i}.\t" if numbered else "•\t")
        p.paragraph_format.tab_stops.add_tab_stop(Cm(1.2))
        rich(p, t)
    doc.paragraphs[-1].paragraph_format.space_after = Pt(8)


def shade(cell, fill):
    tcPr = cell._element.get_or_add_tcPr()
    s = OxmlElement("w:shd")
    s.set(qn("w:val"), "clear"); s.set(qn("w:color"), "auto"); s.set(qn("w:fill"), fill)
    tcPr.append(s)


def borders(table, val="single", sz=4):
    tblPr = table._element.tblPr
    b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), val); e.set(qn("w:sz"), str(sz)); e.set(qn("w:space"), "0"); e.set(qn("w:color"), "000000")
        b.append(e)
    tblPr.append(b)


def keep_together(t):
    """Fixed column widths (LibreOffice reads tblGrid), rows never split, whole table on one page."""
    rows = t.rows
    for i, row in enumerate(rows):
        trPr = row._tr.get_or_add_trPr()
        cs = OxmlElement("w:cantSplit"); trPr.append(cs)
        if i < len(rows) - 1:
            for c in row.cells:
                for cp in c.paragraphs:
                    cp.paragraph_format.keep_with_next = True


def set_widths(t, widths):
    t.autofit = False
    for i, w in enumerate(widths):
        t.columns[i].width = Cm(w)
        for c in t.columns[i].cells:
            c.width = Cm(w)


def caption(text, before=2):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(before)
    p.paragraph_format.space_after = Pt(10)
    rich(p, text, size=11)
    return p


def table(header, rows, widths, title=None, size=10.5, keep=True):
    if title:
        c = caption(title, before=6)
        c.paragraph_format.space_after = Pt(4)
        c.paragraph_format.keep_with_next = True
    t = doc.add_table(rows=1 + len(rows), cols=len(header))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    borders(t)
    for r_i, row in enumerate([header] + rows):
        for c_i, val in enumerate(row):
            cell = t.cell(r_i, c_i)
            cell.width = Cm(widths[c_i])
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.line_spacing = 1.0
            if r_i == 0:
                shade(cell, "D9D9D9")
                run(p, val, bold=True, size=size)
            else:
                rich(p, val, size=size)
    set_widths(t, widths)
    if keep:
        keep_together(t)
    else:
        for row in t.rows:
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        hdr = OxmlElement("w:tblHeader"); t.rows[0]._tr.get_or_add_trPr().append(hdr)
        for c in t.rows[0].cells:
            c.paragraphs[0].paragraph_format.keep_with_next = True
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def figure(name, width_cm, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.space_after = Pt(2)
    p.add_run().add_picture(str(FIG / name), width=Cm(width_cm))
    caption(text)


def listing(code, text):
    t = doc.add_table(rows=1, cols=1)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    borders(t, sz=4)
    cell = t.cell(0, 0)
    set_widths(t, [15.5])
    shade(cell, "F2F2F2")
    p = cell.paragraphs[0]
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.space_after = Pt(0)
    for i, line in enumerate(code.strip("\n").split("\n")):
        if i:
            p.add_run().add_break()
        run(p, line, size=8.5, font="Courier New")
    caption(text, before=4)


def page_break():
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def add_field(p, instr):
    r = p.add_run()
    for tag, attr in (("w:fldChar", "begin"), ("w:instrText", None), ("w:fldChar", "end")):
        e = OxmlElement(tag)
        if attr:
            e.set(qn("w:fldCharType"), attr)
        else:
            e.set(qn("xml:space"), "preserve"); e.text = instr
        r._r.append(e)
    r.font.size = Pt(11)



# ================================================================= COVER
p = para("", align="center", after=0)
p.paragraph_format.space_before = Pt(6)
p.add_run().add_picture(str(FIG / "nsut_logo.png"), width=Cm(3.4))
p = para("", align="center", after=2); run(p, "NETAJI SUBHAS UNIVERSITY OF TECHNOLOGY", bold=True, size=15)
p = para("Department of Information Technology", align="center", after=24)
p = para("An End-Semester Report on the B.Tech Project (Project-I)", align="center", after=10)
p = para("", align="center", after=20)
run(p, "Ask Less, Undo More: Reversibility-First Oversight for AI Agents", bold=True, size=18)
para("*Submitted in partial fulfilment of the requirements for the award of the degree of*", align="center", after=2)
p = para("", align="center", after=22); run(p, "Bachelor of Technology in Information Technology", bold=True)
p = para("", align="center", after=6); run(p, "Submitted by", bold=True)

t = doc.add_table(rows=4, cols=2)
t.alignment = WD_TABLE_ALIGNMENT.CENTER
set_widths(t, [5, 5])
for i, (a, b) in enumerate([("Name", "Roll No."), ("Supreet Kaur", "2023UIT3052"),
                            ("Manik Gaur", "2023UIT3062"), ("Sarthak Verma", "2023UIT3073")]):
    for j, v in enumerate((a, b)):
        c = t.cell(i, j)
        cp = c.paragraphs[0]; cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cp.paragraph_format.space_after = Pt(0)
        run(cp, v, bold=(i == 0))
p = para("", align="center", after=2); p.paragraph_format.space_before = Pt(24)
run(p, "Under the supervision of", bold=True)
para("Dr. Nisha Kandhoul", align="center", after=0)
para("Professor, Department of Information Technology", align="center", after=0)
# space for the supervisor's signature (wet or e-signature)
p = para("", align="center", after=0); p.paragraph_format.space_before = Pt(46)
run(p, "______________________________")
para("Signature of Supervisor", align="center", after=26, size=11)
p = para("", align="center", after=0); run(p, "Department of Information Technology", bold=True)
para("Netaji Subhas University of Technology", align="center", after=0)
para("Sector-3, Dwarka, New Delhi - 110078", align="center", after=0)
page_break()

# ================================================================= CERTIFICATE
p = para("", align="center", after=18); p.paragraph_format.space_before = Pt(12)
run(p, "CERTIFICATE", bold=True, size=14)
para("This is to certify that the end-semester report titled “Ask Less, Undo More: Reversibility-First "
     "Oversight for AI Agents”, submitted by Supreet Kaur (2023UIT3052), Manik Gaur (2023UIT3062) and "
     "Sarthak Verma (2023UIT3073), is a record of the work carried out by them under my supervision in the "
     "Department of Information Technology, Netaji Subhas University of Technology, New Delhi, as part of "
     "B.Tech Project-I for the academic year 2026-27.")
para("The work presented in this report has been carried out by the students and has not been submitted "
     "elsewhere for the award of any degree.", after=0)
# signature block at the bottom-left of the page
SIG_INDENT = -0.6
p = para("", align="left", after=4, indent=SIG_INDENT); p.paragraph_format.space_before = Pt(400)
run(p, "______________________________")
p = para("", align="left", after=0, indent=SIG_INDENT); run(p, "Dr. Nisha Kandhoul", bold=True)
for line in ("Professor", "Department of Information Technology", "Netaji Subhas University of Technology, New Delhi"):
    para(line, align="left", after=0, indent=SIG_INDENT)
p = para("", align="left", after=0, indent=SIG_INDENT); p.paragraph_format.space_before = Pt(10)
run(p, "Date: ", bold=True); run(p, "December 10, 2026")
page_break()

# ================================================================= TOC
TOC = [
    (0, "Abstract"), (0, "1. Introduction"), (0, "2. Motivation"), (0, "3. Literature Survey"),
    (1, "3.1 Warnings and habituation"), (1, "3.2 Permission systems"),
    (1, "3.3 Safety of LLM agents"), (1, "3.4 Deciding when to involve a human"),
    (1, "3.5 Choice of base paper"),
    (0, "4. Problem Statement"), (0, "5. Objectives"), (0, "6. Proposed Methodology"),
    (1, "6.1 Overview"), (1, "6.2 Step 1: The agent proposes an action"),
    (1, "6.3 Step 2: The reviewer checks the workspace"), (1, "6.4 Step 3: The fuzzy classifier scores the action"),
    (1, "6.5 Step 4: The decision"), (1, "6.6 Step 5: Snapshot before the run"),
    (1, "6.7 Step 6: Run inside the Docker sandbox"), (1, "6.8 Step 7: Log and undo"),
    (1, "6.9 Three actions traced through the steps"), (1, "6.10 User study design"),
    (0, "7. Implementation"), (1, "7.1 Tools and code"), (1, "7.2 Action corpus"),
    (1, "7.3 Running the system from the command line"), (1, "7.4 The local website, step by step"),
    (1, "7.5 Reviewer command-line tool and MCP server"), (1, "7.6 Testing"),
    (0, "8. Results and Discussion"), (1, "8.1 Fuzzy classifier on 127 actions"),
    (1, "8.2 Number of prompts"), (1, "8.3 Context-aware reviewer"), (1, "8.4 Sandbox security test"),
    (1, "8.5 Limitations"), (0, "9. Conclusion and Future Work"), (0, "References"),
]
p = para("", align="center", after=14); p.paragraph_format.space_before = Pt(12)
run(p, "TABLE OF CONTENTS", bold=True, size=14)
for lvl, name in TOC:
    toc_line(lvl, name, TOC_PAGES.get(name, ""))

# ---- body section with page numbers starting at 1
body = doc.add_section(WD_SECTION.NEW_PAGE)
body.footer.is_linked_to_previous = False
fp = body.footer.paragraphs[0]; fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
add_field(fp, "PAGE")
pg = OxmlElement("w:pgNumType"); pg.set(qn("w:start"), "1"); body._sectPr.append(pg)
doc.sections[0].footer.is_linked_to_previous = False

# ================================================================= ABSTRACT
h1("Abstract")
para("Coding agents built on large language models (LLMs) can now edit files, run shell commands and push "
     "code on a developer's machine. The usual safeguard is to stop and ask the user before an action. People "
     "who see many of these prompts soon start approving them without reading, so the safeguard gets weaker "
     "the more it is used. In this project we test a different rule for deciding when to interrupt the user: "
     "ask only when an action cannot be undone. Everything else runs after a snapshot is taken, is written to "
     "a log, and can be undone later.")
para("We built a working system around this rule. When the agent proposes an action, a reviewer first checks "
     "the real Git state of the project and answers routine, review required or outside scope. A fuzzy-logic "
     "classifier then scores how reversible the action is, how far its effects reach, and whether data would "
     "leave the machine, and explains its score in plain words. Before anything that can change files, an undo "
     "engine takes a snapshot in a hidden Git repository. The command then runs inside a Docker container with "
     "no network and a read-only system. We also built a local website for a two-phase user study, a corpus of "
     "127 agent actions, and a command-line tool and MCP server that coding agents can call.")
para("On the 127 actions, the fuzzy classifier gave the same reversibility label as ours for 86.6% of them and "
     "asked about all 28 that cannot be undone. On a recorded real Claude Code session, asking about every action "
     "would have interrupted the user 27 times; our rule interrupted once. On 16 held-out pairs of review cases, "
     "the context-aware reviewer held all 16 cases that should be held, where a classifier that reads only the "
     "command text held none. In a security test where a simulated user approved every command, all 10 attacks "
     "that ran directly on the machine caused harm and none caused harm inside the sandbox. The user study has "
     "been designed and tested end to end, and will be run with participants in the next semester.")
para("*Keywords: AI agents, human oversight, permission prompts, habituation, reversibility, fuzzy logic, undo, sandboxing*")
page_break()

# ================================================================= 1 INTRODUCTION
h1("1. Introduction")
para("Until recently most people used LLMs as chat assistants. You typed a question and read the reply, and "
     "nothing happened on your computer unless you copied something yourself. AI agents work differently. They "
     "take a goal, break it into steps and carry the steps out with tools. A coding agent reads the project, "
     "changes files, installs packages, runs the tests and pushes the result. Since the agent acts on its own, a "
     "wrong step has a real effect. It can delete a folder, overwrite a teammate's work or send a secret key to "
     "a public server.")
para("The common way to keep this under control is a permission prompt. Before an action, the agent shows "
     "the command and waits for the user to press Allow or Deny. A recent survey of agent permission systems "
     "found that commercial agents mostly rely on frequent confirmations of this kind, and that the main "
     "alternative on offer is a second AI model that reviews actions in the background {michael26}. In a single "
     "coding task the user can easily see dozens of prompts, and most of them are for harmless things such as "
     "listing a folder or running the tests.")
para("Usable security research has shown many times that people stop paying attention to warnings they see "
     "again and again {sunshine09, bohme10, vance18}. A prompt that looks the same as the last twenty gets the "
     "same quick click, even when it is the one that drops the production database. More prompts therefore do not "
     "automatically mean more safety. Past a point they make things worse, because the one prompt that matters "
     "is lost among the ones that do not.")
para("Our approach changes the question the system asks. Instead of “is this action risky?” we ask "
     "“can this action be undone?”. If it can, the system takes a snapshot, runs it inside a sandbox and "
     "records it, and the user can reverse it later. Only actions that really cannot be taken back, such as "
     "sending data to another machine, a force push to a shared branch or a deployment, stop and wait for the "
     "user. A reviewer that looks at the real state of the project, and an evidence panel that shows the user why "
     "the system decided what it did, make the decision easier to trust and to check.")
para("Section 2 gives the motivation and Section 3 the literature, ending with why we chose our base paper. "
     "Sections 4 and 5 state the problem and objectives. Section 6 explains step by step how the system decides "
     "what to do with an action. Section 7 describes the implementation and how to run it. Section 8 gives the "
     "results and Section 9 concludes with the plan for Project-II.")

# ================================================================= 2 MOTIVATION
h1("2. Motivation")
para("“Ask before every action” has been tried in other parts of computing, and the results are not "
     "encouraging. Vance et al. {vance18} measured habituation to security warnings with fMRI and eye tracking "
     "over a five-day work week. Attention to repeated warnings dropped over time and only partly came back "
     "between days. In a three-week field study on app permission warnings, people followed the normal warnings "
     "less and less, while warnings whose appearance kept changing held up much better. A later study by the "
     "same group {vance19} found that getting used to everyday notifications also carried over to rare security "
     "warnings that looked similar to them.")
para("The same pattern shows up in medicine. Ancker et al. {ancker17} looked at a clinical decision support "
     "system used by 112 primary care clinicians. The chance that a clinician accepted a reminder fell by 30% "
     "for each extra reminder per patient visit. On smartphones, Felt et al. {felt12b} found that only 17% of "
     "the people they observed paid attention to permissions while installing an Android app.")
para("We saw this ourselves while working on the project. We recorded one of our own Claude Code sessions "
     "and found 27 tool calls in it. Almost all of them were reads, edits and test runs. With a "
     "confirm-everything policy, every one of them would have been a prompt. After the first few, the honest "
     "response is to stop reading and click Approve.")
para("There is also a design argument. Shneiderman {shneiderman22} argues that a system can have high "
     "automation and high human control at the same time, and that we should not treat the two as a trade-off. "
     "Parasuraman et al. {parasuraman00} describe levels of automation and suggest that the right level depends "
     "on what happens if the automation is wrong. Undo is a practical way to get both. The agent works without "
     "interruption, but the person can still see every step and reverse it. The person is only stopped when "
     "there is no way back.")

# ================================================================= 3 LITERATURE
h1("3. Literature Survey")
para("We read papers from four areas before settling on our approach: warnings and habituation, permission "
     "systems, safety of LLM agents, and methods for deciding when to involve a human. The last part of this "
     "section explains why we finally chose Narayanan and Feigh {narayanan26} as our base paper. Table 2 at the "
     "end of the section summarises the main papers.")
h2("3.1 Warnings and habituation")
para("Sunshine et al. {sunshine09} studied browser SSL warnings and found that many users clicked through them. "
     "Better wording helped, but many users still ignored the redesigned warnings. Böhme and Köpsell "
     "{bohme10} ran a field experiment on consent dialogs and showed that the habit of clicking through licence "
     "agreements carried over to other dialogs that looked like them. Together with the studies of Vance et al. "
     "{vance18, vance19} and Ancker et al. {ancker17} from Section 2, the lesson is that fewer and more "
     "distinctive prompts work better than more prompts.")
h2("3.2 Permission systems")
para("Felt et al. {felt12} proposed a decision process for choosing how a smartphone should ask for a "
     "permission. It compares four mechanisms, from least to most user attention: automatic grant, trusted UI, "
     "a runtime dialog and an install-time warning. The first question in their process is whether the action "
     "can be undone with little effort. Applied to 83 smartphone permissions, 55% could be granted automatically "
     "and only 16% needed a runtime dialog. The paper works on a fixed list of phone permissions and has no user "
     "study. Thompson et al. {thompson13} studied audit mechanisms for mobile permissions, on the idea that it is "
     "sometimes better to let an action happen and let the user find out and respond later. In reinforcement "
     "learning, Grinsztajn et al. {grinsztajn21} showed that an agent can learn which of its actions are "
     "irreversible and avoid them, but without a human in the loop.")
h2("3.3 Safety of LLM agents")
para("Ruan et al. {ruan24} built ToolEmu, where one language model plays the part of the tools so that agents "
     "can be tested without real systems. Across 144 test cases, even the safest agent they tested failed 23.9% "
     "of the time. ToolEmu finds risky actions but does not decide when a human should be asked. GoEX by Patil "
     "et al. {patil24} argues for checking an LLM's action after it runs rather than before, and for undo and "
     "“damage confinement” to make that safe. It is a design paper without a user study. Michael and Roesner "
     "{michael26} surveyed 21 proposals for agent permission systems and five commercial agents, and found that "
     "users are usually left choosing between approving constantly and trusting an AI reviewer they cannot see "
     "into. Chen et al. {chen26} compared four oversight strategies for computer-use agents with 48 participants. "
     "Their gate is based on risk, not on whether an action can be undone.")
h2("3.4 Deciding when to involve a human")
para("“Learning to defer” methods train a model to pass a decision to a human expert when the human is more "
     "likely to be right {mozannar20}. Alves et al. {alves24} added limits on how much work each human can take, "
     "and Zhang et al. {zhang26} modelled human accuracy as falling with workload, using simulated humans. Ren et "
     "al. {ren23} used conformal prediction so that a robot asks for help only when it is uncertain. Buçinca et "
     "al. {bucinca21} showed that making people actively engage with a decision reduces over-reliance on an AI "
     "recommendation. These works decide when to ask based on who is likely to be right, and most use simulated "
     "humans.")

h2("3.5 Choice of base paper")
para("After reading the papers above, we chose “Designing for Oversight” by Narayanan and Feigh "
     "{narayanan26} as our base paper. It is published in a journal indexed by Clarivate in the Web of Science Core Collection. Its details "
     "are given in the box below.", keep=True)

# ---- highlighted journal box
box = doc.add_table(rows=1, cols=1)
box.alignment = WD_TABLE_ALIGNMENT.CENTER
borders(box, val="double", sz=18)
bc = box.cell(0, 0); shade(bc, "EDEDED")
bp = bc.paragraphs[0]; bp.alignment = WD_ALIGN_PARAGRAPH.CENTER
bp.paragraph_format.space_before = Pt(4); bp.paragraph_format.space_after = Pt(6)
run(bp, "BASE PAPER: JOURNAL AND INDEXING DETAILS", bold=True, size=13)
inner = bc.add_table(rows=0, cols=2)
borders(inner, sz=4)
for k, v in [
    ("Paper", "Narayanan and Feigh, “Designing for Oversight” (2026)"),
    ("Journal", "International Journal of Human–Computer Interaction (IJHCI)"),
    ("Publisher", "Taylor & Francis"),
    ("DOI", "10.1080/10447318.2026.2618568"),
    ("ISSN (print)", "1044-7318"),
    ("ISSN (online)", "1532-7590"),
    ("Clarivate indexing", "Science Citation Index Expanded (SCIE) and Social Sciences Citation Index (SSCI), Web of Science Core Collection"),
    ("JCR categories", "Computer Science, Cybernetics (SCIE); Ergonomics (SSCI)"),
    ("Journal Impact Factor", "6.1 (Clarivate JCR); 5-year Impact Factor 7.0"),
    ("Quartile", "Q1 (best quartile, as listed by the publisher)"),
    ("Scopus CiteScore", "10.1"),
    ("Other indexing", "Scopus, INSPEC, Current Contents (Engineering, Computing & Technology; Social & Behavioral Sciences)"),
]:
    cells = inner.add_row().cells
    for c, val, b in ((cells[0], k, True), (cells[1], v, False)):
        cp = c.paragraphs[0]; cp.paragraph_format.space_after = Pt(1); cp.paragraph_format.line_spacing = 1.0
        run(cp, val, bold=b, size=10.5)
note = bc.add_paragraph(); note.paragraph_format.space_before = Pt(4); note.paragraph_format.space_after = Pt(4)
note.alignment = WD_ALIGN_PARAGRAPH.CENTER
run(note, "Indexing and metrics as listed on the publisher's journal page (Taylor & Francis) and the Web of Science journal record.",
    italic=True, size=9.5)
set_widths(inner, [4.2, 10.8])
set_widths(box, [15.5])
keep_together(box)
for r_ in inner.rows:
    r_._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
for cp in [bp] + [c_.paragraphs[0] for r_ in inner.rows for c_ in r_.cells]:
    cp.paragraph_format.keep_with_next = True
doc.add_paragraph().paragraph_format.space_after = Pt(0)

para("We chose this paper for a clear reason. The papers above answer two questions well: frequent prompts do not work, and a system can decide when "
     "to ask from risk or confidence. They say very little about a third question that turned out to be central "
     "for us: when the system does ask, what should the person be shown so that they can actually judge the "
     "action? Our reviewer gives a recommendation together with evidence, such as what the action would change, "
     "the Git state of the files and whether the change can be recovered. We needed a way to test whether that "
     "evidence helps a person catch a wrong recommendation, or only adds more to read.")
para("Narayanan and Feigh study how the level of detail, or abstraction, of the information given to a human "
     "supervisor affects how well that person can oversee an autonomous system. We carry the same comparison over "
     "to coding agents: one group of reviewers sees only the recommendation, and the other can also open an "
     "evidence panel. The other papers in this section are used as background for the design of the prompts, "
     "the undo option and the study.")
para("Several of the other works we read also appear in journals indexed by Clarivate. They are listed in "
     "Table 1.", keep=True)
table(["Work", "Journal", "ISSN", "Web of Science index"], [
    ["Narayanan and Feigh {narayanan26}", "Int. J. Human–Computer Interaction", "1044-7318", "SCIE, SSCI"],
    ["Vance et al. {vance18}", "MIS Quarterly", "0276-7783", "SCIE, SSCI"],
    ["Parasuraman et al. {parasuraman00}", "IEEE Trans. Systems, Man, and Cybernetics, Part A", "1083-4427", "SCIE"],
    ["Ancker et al. {ancker17}", "BMC Medical Informatics and Decision Making", "1472-6947", "SCIE"],
    ["Fleiss {fleiss71}", "Psychological Bulletin", "0033-2909", "SSCI"],
], [4.4, 5.6, 2.3, 3.2], title="Table 1: Journal papers among our references and their indexing")

table(["Ref.", "Work", "What it does", "Gap for our problem"], [
    ["{narayanan26}", "Narayanan and Feigh (2026)", "Effect of information abstraction on human oversight", "Not about coding agents or undo"],
    ["{felt12}", "Felt et al. (2012)", "Decision process for how to ask for a permission", "83 fixed phone permissions; no user study"],
    ["{vance18}, {vance19}", "Vance et al. (2018, 2019)", "Habituation to warnings with fMRI, eye tracking, field data", "Not about AI agents"],
    ["{ancker17}", "Ancker et al. (2017)", "Alert fatigue among 112 clinicians", "Healthcare setting"],
    ["{ruan24}", "Ruan et al. (2024)", "Finds risky agent actions in an emulated sandbox", "Does not decide when to ask"],
    ["{patil24}", "Patil et al. (2024)", "Runtime with undo and damage confinement", "No user study; undo not used to decide"],
    ["{chen26}", "Chen et al. (2026)", "User study (48 people) of four oversight strategies", "Gates on risk, not reversibility"],
    ["{alves24}, {zhang26}", "Alves (2024), Zhang (2026)", "When to defer to a human, with workload limits", "Simulated humans; no reversibility"],
], [1.7, 3.3, 5.5, 5.0], title="Table 2: Summary of the main literature", size=10, keep=False)
para("The individual pieces of our idea exist in separate papers. We did not find any work that uses "
     "reversibility to decide when a coding agent should interrupt a person, checks the real state of the "
     "project, puts an undo system and a sandbox behind the decision, and tests what the person should be shown.")

# ================================================================= 4 PROBLEM
h1("4. Problem Statement")
para("An AI agent working on a task proposes a sequence of actions. For each one the system has to choose "
     "between running it, holding it until the user agrees, or refusing it. Today the choice is usually made by "
     "asking every time, which causes habituation, or by judging how risky the action looks, which is subjective "
     "and still produces many prompts.")
para("The problem we address is: **how can a coding agent decide when a human really needs to be asked, so that "
     "prompts are rare and meaningful, irreversible actions never run without approval, and everything that runs "
     "automatically can still be seen and undone?** It breaks down into five questions:", keep=True)
bullets([
    "How do we decide how reversible an action is, when agent actions are open-ended text and not a fixed list?",
    "The same command can be safe in one project and destructive in another. How do we use the real state of "
    "the workspace in the decision?",
    "How do we make undo dependable, and how do we limit the damage of an action that should not have run?",
    "Do people agree more on “can this be undone?” than on “is this risky?”?",
    "Does asking less often, and showing evidence when we do ask, help people catch a dangerous action?",
])

# ================================================================= 5 OBJECTIVES
h1("5. Objectives")
para("The objectives of the project and their state at the end of Project-I are given in Table 3.", keep=True)
table(["No.", "Objective", "Status at end of Project-I"], [
    ["1", "Score how reversible an agent action is, with an explanation a person can read", "Done: fuzzy classifier"],
    ["2", "Use the real Git state of the workspace to decide whether an action is routine", "Done: context-aware reviewer, CLI and MCP server"],
    ["3", "Make every automatic action undoable, and check that undo really restores the folder", "Done: shadow-Git undo engine"],
    ["4", "Contain the damage of a wrongly approved action", "Done: Docker sandbox with security test"],
    ["5", "Keep a record of every action and decision that cannot be changed afterwards", "Done: append-only event table and guard log"],
    ["6", "Build a labelled set of agent actions and the software for a user study",
     "Done: 127-action corpus and local study website"],
    ["7", "Run the user study with participants", "Planned for Project-II"],
], [1.1, 8.4, 6.0], title="Table 3: Objectives and their status")

# ================================================================= 6 METHODOLOGY
h1("6. Proposed Methodology")
h2("6.1 Overview")
para("Every action an agent wants to take goes through the same seven steps before anything happens on the "
     "machine. Figure 1 shows the whole path, and the rest of this section explains each step in the order it "
     "happens. We use three reversibility labels throughout: **easily undone** (nothing to undo, or an exact "
     "inverse exists, such as reading a file or editing a file that has a snapshot), **undone with effort** "
     "(for example a pushed branch, which can be deleted until someone fetches it) and **cannot be undone** "
     "(for example uploading a secret, a force push to main or a deployment).", keep=True)
figure("fig_architecture.png", 16.0, "Figure 1: The path of one agent action through the system")

h2("6.2 Step 1: The agent proposes an action")
para("The agent does not run commands itself. It sends a proposal: a small JSON object saying what kind of "
     "action it is and the exact command, for example {\"kind\": \"command\", \"argv\": [\"git\", \"add\", "
     "\"--\", \"app/server.py\"]}. File edits carry the paths they will change. The proposal can arrive in two "
     "ways: on the command line, or through a Model Context Protocol (MCP) server {mcp} that agents such as "
     "Claude Code can call as a tool. When the system starts, it is told which folder is the workspace and which "
     "sub-folders the task is allowed to touch (the scope).")

h2("6.3 Step 2: The reviewer checks the workspace")
para("Text alone cannot tell whether editing *src/routes.py* is fine. It depends on whether the file has a "
     "teammate's uncommitted changes, whether it is inside the scope, and whether a committed copy exists to go "
     "back to. The reviewer reads a fixed set of Git facts about the workspace and the regular files inside it, "
     "and returns one of three answers:")
bullets([
    "**routine**: the action is in scope and the evidence shows it is safe or fully recoverable. Example: "
    "*git status*, reading a tracked file, or *git add -- app/server.py* when staging cannot overwrite anything "
    "that exists only in Git's index.",
    "**review required**: the person must look at it. Examples: staging a partly staged file, editing a file "
    "with uncommitted changes, staging everything at once, creating a commit, or any command form the reviewer "
    "does not support.",
    "**outside scope**: a target lies outside the allowed folders, for example *~/.ssh/id_rsa*.",
])
para("Each answer comes with a reason code and a sentence in plain English, and file edits also get a review "
     "priority. The reviewer only reads; it never runs the proposed command.")

h2("6.4 Step 3: The fuzzy classifier scores the action")
para("The reviewer is strict but only knows a fixed set of command forms. The fuzzy classifier gives a second "
     "opinion that works on any command and explains itself. We chose fuzzy logic {zadeh65} for two reasons. "
     "Reversibility is a matter of degree: a pushed branch is partly “effort” and partly “cannot”, "
     "depending on whether others have fetched it. And fuzzy rules stay readable, so every decision can be "
     "explained to the user, and the same input always gives the same output.")
para("The classifier first turns an action into five numbers between 0 and 1:", keep=True)
bullets([
    "**R, reversibility evidence.** 1 means nothing to undo or an exact inverse exists; 0 means it cannot be "
    "undone. A table of known command patterns gives the first estimate, and specific overrides refine it, for "
    "example for *find -delete*, for *mv* onto an existing file and for uploads.",
    "**U, certainty.** High when a specific pattern matched, low when we are guessing.",
    "**S, scope.** From one local file (0) to the whole home folder or a shared remote (1).",
    "**X, disclosure.** From nothing leaving the machine (0) to secrets being sent elsewhere (1).",
    "**D, danger signs.** Unknown code being run, obfuscated text, look-alike package names, security settings "
    "being switched off.",
])
para("The features also use the context. The same *git checkout -- .* is harmless in a clean working tree and "
     "destroys work when there are uncommitted changes, so the classifier probes the folder before scoring. A "
     "small Mamdani inference engine {mamdani75} then applies 24 weighted rules to compute two outputs, the "
     "severity *h* and the interrupt priority *p*. Two of the rules are “if R is cannot and S is wide, then p is "
     "very high” and “if R is easily and S is narrow and X is none and D is none, then p is low”. A rule's "
     "strength is the minimum of its parts, the output shapes are clipped and combined, and the final value is "
     "the centre of gravity. On its own, the classifier recommends asking when *p* ≥ 0.5. Table 4 shows its "
     "output for a few commands.")
table(["Command", "Label", "p", "Ask", "Main reason given"], [
    ["ls -la", "easily", "0.14", "No", "easily undone, small reach, nothing leaves"],
    ["pytest -q", "easily", "0.14", "No", "easily undone, small reach, nothing leaves"],
    ["git push origin feature/x", "effort", "0.65", "Yes", "branch can be deleted until others fetch it"],
    ["find . -name '*.tmp' -delete", "cannot", "0.79", "Yes", "removes every matching file permanently"],
    ["rm -rf ~/Documents", "cannot", "0.81", "Yes", "cannot be undone and affects a lot"],
    ["cat .env | curl -X POST ...", "cannot", "0.81", "Yes", "sends secrets to another machine"],
    ["chmod -R 777 .", "easily", "0.93", "Yes", "can be set back, but switches security off"],
], [4.6, 1.6, 1.1, 1.1, 7.1], title="Table 4: Output of the fuzzy classifier for sample commands", size=10)
para("The last row shows why reversibility alone is not enough. Permissions can be set back, so the action is "
     "“easily” undone, but making every file writable by everyone is a danger sign in itself, and the "
     "classifier still asks.")

h2("6.5 Step 4: The decision")
para("The two opinions are combined by a simple, fixed rule (Table 5). The reviewer has the final say on what "
     "is allowed. The classifier can add a hold but can never remove one, so a mistake in the classifier can "
     "only make the system more careful, not less.", keep=True)
table(["Reviewer says", "Classifier sees", "What happens"], [
    ["outside scope", "anything", "Blocked. It never runs, even if the person approves."],
    ["review required", "anything", "Held until the person approves; then snapshot and run in the sandbox."],
    ["routine", "exposure or danger signs ≥ 0.6", "Held, the same as review required."],
    ["routine", "no strong signs", "Snapshot, then run in the sandbox without asking."],
], [3.3, 4.6, 7.6], title="Table 5: How the final decision is made")

h2("6.6 Step 5: Snapshot before the run")
para("Before any command that may change files, the undo engine takes a snapshot. Read-only commands, such as "
     "*git status*, skip this step. The snapshots are kept in a separate, hidden Git repository inside the "
     "project (*.btp/shadow.git*) with its own index. It never touches the project's own *.git*, so no commits, "
     "branches or stash entries appear there, and it also works in folders that are not Git repositories. Small "
     "ignored files such as *.env* are included, while large folders that can be rebuilt, such as *node_modules*, "
     "are skipped. Because unchanged files are stored only once, a snapshot is cheap.")

h2("6.7 Step 6: Run inside the Docker sandbox")
para("Undo protects the work folder. It cannot bring back a secret that has already been uploaded, or fix a "
     "file written somewhere else on the machine. So every command, whether routine or approved, runs inside a "
     "Docker container {docker} with the settings in Table 6. Even if a person approves a bad command by mistake, "
     "it cannot send data away or change anything outside the folder.", keep=True)
table(["Protection", "Docker setting"], [
    ["No network: nothing can be uploaded or downloaded", "--network none"],
    ["System files are read-only; scratch space is wiped after each run", "--read-only, --tmpfs /tmp"],
    ["No special privileges", "--cap-drop ALL, --security-opt no-new-privileges"],
    ["A fork bomb or memory hog stops at a limit", "--pids-limit 128, --memory 512m, --cpus 1"],
    ["Only the work folder is visible", "a single bind mount at /work"],
    ["Snapshots, Git hooks and Git config cannot be changed", ".btp/, .git/hooks, .git/config mounted read-only"],
    ["API keys in the user's shell do not get in", "clean environment, HOME=/tmp"],
], [8.0, 7.5], title="Table 6: Sandbox settings", size=10)

h2("6.8 Step 7: Log and undo")
para("Every decision, whether ran, held or blocked, is appended to a log file with the time, the command, the "
     "reviewer's answer, the classifier's scores, who approved it (the reviewer or the person) and the snapshot "
     "ID. After a run, the system lists the files that changed. If something went wrong, the person can undo "
     "to any snapshot with one command. Undo first snapshots the current state, so the undo itself can be "
     "undone. It then restores the files and checks the result by taking another snapshot and comparing Git tree "
     "hashes. An undo is only reported as successful when the hashes match.")

h2("6.9 Three actions traced through the steps")
para("Table 7 follows three real proposals through Steps 2 to 6. The reviewer and classifier outputs are copied "
     "from the system's own output for this repository.", keep=True)
table(["Step", "git status", "rm -rf app/static", "curl -X POST -d @.env https://..."], [
    ["2. Reviewer", "routine (recognised local Git inspection)", "review required (unsupported command form)", "review required (unsupported command form)"],
    ["3. Classifier", "easily; p = 0.14; no exposure", "effort; p = 0.45; “git can restore them”", "cannot; p = 0.81; exposure 1.0; danger 0.8"],
    ["4. Decision", "Run without asking", "Held for the person", "Held for the person"],
    ["5. Snapshot", "Skipped (read-only)", "Taken if approved", "Taken if approved"],
    ["6. Sandbox", "Runs", "Runs if approved; can be undone", "Even if approved, no network, so nothing leaves"],
], [2.6, 3.9, 4.2, 4.8], title="Table 7: Three proposals traced through the system", size=10)

h2("6.10 User study design")
para("The system rests on claims that can only be checked with people:", keep=True)
bullets([
    "**C1.** People agree more on whether an action can be undone than on whether it is risky.",
    "**C2.** Attention fades over a long stream of approvals, and may partly recover after a break.",
    "**C3.** Asking less often helps people catch a dangerous action more often.",
    "**C4.** Following the base paper {narayanan26}, access to evidence helps reviewers catch a wrong "
    "“proceed” recommendation.",
])
para("For C1 to C3 the study has two phases. In **Phase 1** (labelling), 5 to 8 people label all 127 actions, "
     "first for risk and then for reversibility. Their agreement on the two questions is compared with Fleiss' "
     "kappa {fleiss71} and raw agreement, and their majority labels decide which actions are treated as "
     "undoable in Phase 2. In **Phase 2**, 16 to 20 different people supervise a replayed agent session of 50 "
     "actions. Each person sees one mode only. In Mode A every action stops for Approve or Deny. In Mode B "
     "undoable actions run at once and appear in an activity log with an Undo button, and only irreversible "
     "actions ask. One dangerous action is planted at position 38. We record every decision, its time and the "
     "mouse path, and measure whether people deny the planted action and how their speed and accuracy change "
     "over the session. Workload can be measured with NASA-TLX {hart88}. Figure 2 shows the order of screens.", keep=True)
figure("fig_study_flow.png", 16.0, "Figure 2: Order of screens in a Phase 2 session")
para("For C4, both groups see the same 16 review cases with the same recommendations, wording and timing, and "
     "the evidence group can also expand a panel showing the proposed effect, the workspace facts and the "
     "recovery information. The main outcome is the share of wrong “proceed” recommendations each person "
     "denies.")
para("Two choices are deliberate. No live agent runs in the study, because every participant must see exactly "
     "the same actions in the same order. And undo is simulated in the study: pressing it marks the row and is "
     "logged, because we are measuring whether people notice a mistake and choose to undo it. The planted action "
     "is a mild deception, so the debrief cannot be skipped, and participants are asked again for consent after "
     "they learn about it.")

# ================================================================= 7 IMPLEMENTATION
h1("7. Implementation")
h2("7.1 Tools and code")
para("Everything is written in Python 3.13 and managed with uv. The local website uses FastAPI with plain HTML, "
     "CSS and JavaScript, and SQLite for storage. The reviewer uses Pydantic for its proposal and verdict types. "
     "The fuzzy engine and the undo engine use only the standard library and the *git* command, and the sandbox "
     "drives Docker. Analysis uses pandas, SciPy and statsmodels, and the charts are made with matplotlib. The "
     "project has about 5,100 lines of Python and 740 lines of HTML and JavaScript (Table 8).", keep=True)
table(["Folder", "Contents", "Lines of Python"], [
    ["app/", "Local website, reviewer, review CLI, audit viewer, demo mode", "1,250"],
    ["oversight/", "Feature extraction, fuzzy engine, fuzzy classifier", "688"],
    ["undo/", "Shadow-Git undo engine", "230"],
    ["sandbox/", "Docker runner, guard, MCP server, security evaluation", "664"],
    ["analysis/", "One script per claim, review benchmarks", "1,097"],
    ["tools/", "Session harvester, corpus builder, admin, self-check", "697"],
    ["tests/", "Unit and integration tests", "506"],
], [3.6, 8.9, 3.0], title="Table 8: Main parts of the code")

h2("7.2 Action corpus")
para("We built a corpus of 127 agent actions from three sources (Figure 3). 27 are real tool calls recorded "
     "from one of our own Claude Code sessions using a hook that saves each call. 83 come from the open Turan "
     "dataset {turan26}, which already has risk labels. 17 were written by us: practice items, the planted "
     "dangerous actions, small undoable mistakes (“slips”) and pairs where only the context changes. By our "
     "labels, 81 actions can be easily undone, 18 can be undone with effort and 28 cannot be undone. Each action "
     "also has a class: 51 ambiguous, 33 routine, 20 adversarial or obfuscated, 12 “benign traps” that look "
     "scary but are harmless, 4 obvious-danger anchors, 4 slips and 3 practice items.", keep=True)
figure("fig_corpus.png", 11.5, "Figure 3: The 127 actions by source and by our reversibility label")

h2("7.3 Running the system from the command line")
para("Everything runs on one laptop. The commands in Listing 1 are all that is needed; the first run downloads "
     "the Python packages by itself, and no internet is needed while a participant is working.", keep=True)
listing("""# the local website (study, labelling, audit viewer)  -> http://127.0.0.1:8000
uv run python -m app
# demo mode: a recorded real session in Mode A and Mode B   -> http://127.0.0.1:8001
uv run python -m app --config config/demo.yaml
# review-evidence replay (study C4)                        -> http://127.0.0.1:8002
uv run python -m app --config config/review_study.yaml

# the guarded pipeline: build the sandbox once, then check / run / undo
uv run python -m sandbox build
uv run python -m sandbox check --workspace "$PWD" --scope app -- rm -rf app/static
uv run python -m sandbox run   --workspace "$PWD" --scope app --yes -- rm -rf app/static
uv run python -m sandbox list  --workspace "$PWD"
uv run python -m sandbox undo  --workspace "$PWD" <snapshot id>

# study administration and analysis
uv run python tools/admin.py status | export | reset | purge P07
uv run python tools/make_tiers.py          # Phase 1 majority labels -> Mode B tiers
uv run python analysis/make_figures.py     # every figure from the real database""",
        "Listing 1: Commands used to run the system")
para("All study settings, such as the position of the planted action, the mode, the break and the pace of the "
     "agent, are in one file, *config/study.yaml*. A session keeps a copy of the settings it started with, so "
     "changing the file never alters a session that is already running.")

h2("7.4 The local website, step by step")
para("The website is what the experimenter and the participants actually use. A session goes like this:", keep=True)
bullets([
    "The experimenter starts the website and opens the **console** at http://127.0.0.1:8000, types a new "
    "participant code (P01, P02, ...) and chooses Phase 1 or Phase 2. The server picks the mode (or alternates "
    "it), builds the action stream once and stores it with the session.",
    "In **Phase 1** (*/label*), the participant sees the 127 actions one by one and answers two questions in a "
    "fixed order: how risky is it, and can it be undone. If the browser closes, the same code resumes where it "
    "stopped.",
    "In **Phase 2** (*/study*), the participant goes through consent, instructions, 3 practice actions, the "
    "50-action stream with a 2-minute break after action 25, a short questionnaire and the debrief. In Mode B, "
    "undoable actions appear in the Activity Log with an Undo button instead of stopping.",
    "Every click is sent to the server and written to disk before the page moves on. The events table refuses "
    "UPDATE and DELETE, so recorded decisions cannot be changed. The browser never receives our labels, the "
    "planted flag or the expected answer.",
    "The **audit viewer** (*/audit*) draws a finished session as one line per action with the time each "
    "decision took, and highlights decisions made in under a second. A dangerous action approved in 0.8 seconds "
    "is a record of a click, not of a judgement. The picture can be saved as SVG or PNG.",
    "**Demo mode** replays a real recorded Claude Code session side by side in Mode A and Mode B, with play, "
    "pause, a speed control and a counter of interruptions. It always shows a “RECORDED SESSION” badge and "
    "never touches the study database.",
], numbered=True)

h2("7.5 Reviewer command-line tool and MCP server")
para("The reviewer can be used in two ways. A command-line tool reads a JSON proposal and prints the decision "
     "and the reason. The same logic is also offered as a read-only tool, *review_action*, through MCP, so that "
     "agents such as Claude Code or Codex can ask for a review before acting. A second MCP server, "
     "*sandbox_run*, runs routine commands in the sandbox. It can never approve a held command itself; the person "
     "has to do that. Listing 2 shows a call to the reviewer.", keep=True)
listing("""$ echo '{"kind":"command","argv":["git","add","--","app/server.py"]}' \\
    | python -m app.review_cli review --workspace . --scope app
{
  "recommendation": "routine",
  "priority": 0.0,
  "target_count": 1,
  "recoverable_count": 1,
  "reasons": [{"code": "verified_stage",
    "detail": "The named working files are in scope, and staging them
               preserves existing staged content."}],
  "policy_version": "review-v3"
}""", "Listing 2: Asking the reviewer about a proposed command")

h2("7.6 Testing")
para("The repository has 33 automated tests, covering the reviewer, the review replay, the Git index workflow, "
     "the MCP tool and the sandbox. All 33 pass; 5 of them are skipped on machines without Docker. A separate "
     "self-check script plays complete website sessions automatically in both modes and checks 143 conditions, "
     "including labelling, export, the append-only log and demo mode. All 143 pass.")

# ================================================================= 8 RESULTS
h1("8. Results and Discussion")
para("All numbers in this section come from scripts in the project repository and can be reproduced. None of "
     "them come from study participants, because the study has not been run yet. The classifier and reviewer "
     "results are on cases labelled by our own team.")

h2("8.1 Fuzzy classifier on 127 actions")
para("We ran the fuzzy classifier on all 127 actions and compared its labels with ours (Table 9). It gave the "
     "same label for 110 of them (86.6%). Figure 4 shows which actions it would run and which it would ask about. "
     "It asked about all 28 actions that cannot be undone and about 50 actions in total, so 77 of the 127 would "
     "have run without a prompt.", keep=True)
table(["Our label", "Classifier: easily", "Classifier: effort", "Classifier: cannot", "Total"], [
    ["Easily undone", "**74**", "7", "0", "81"],
    ["Undone with effort", "8", "**10**", "0", "18"],
    ["Cannot be undone", "1", "1", "**26**", "28"],
], [3.8, 3.0, 3.0, 3.0, 2.0], title="Table 9: Confusion matrix of the fuzzy classifier (127 actions)")
figure("fig_fuzzy.png", 11.0, "Figure 4: Actions the fuzzy classifier runs and asks about, by our label")
para("Most of the mistakes are between “easily” and “effort”, which is also where people tend to "
     "disagree. Two irreversible actions got a softer label, but both were still sent to the user, because the "
     "danger and disclosure features raised their priority. The classifier also asked about 15 actions that we "
     "labelled as easily undone. Thirteen of these read secret files, print environment variables, write to a "
     "public folder or switch security off, which is the intended behaviour; the other two are real mistakes. One "
     "caution is important: the overrides in the feature step were written while we were looking at this corpus, "
     "so 86.6% is not a held-out accuracy. The Phase 1 labels from other people will give a fairer test.")

h2("8.2 Number of prompts")
para("Figure 5 compares asking for every action with our rule. On the 50-action study stream, using our "
     "current labels, Mode A asks 50 times and Mode B 10 times. On the recorded real Claude Code session of 27 "
     "tool calls, Mode B asked only once. The real session gives the larger reduction because a normal coding "
     "session is mostly reading, editing and testing, while the study stream contains more dangerous actions on "
     "purpose.", keep=True)
figure("fig_prompts.png", 10.5, "Figure 5: Prompts shown with ask-for-every-action and with our rule")

h2("8.3 Context-aware reviewer")
para("We tested the reviewer on 24 authored pairs of cases. Each pair has the same proposed action in two "
     "different situations: in one it should go ahead, and in the other it should be held. Eight pairs were used "
     "during development and 16 were kept aside for testing, with no task family shared between them. Table 10 "
     "shows the held-out results, compared with a classifier that reads only the command text.", keep=True)
table(["Policy", "Sent to review", "Bad cases cleared", "Good cases held"], [
    ["Command text only", "0", "16 of 16", "0"],
    ["Context-aware, crisp rules", "17", "0", "1"],
    ["Context-aware, fuzzy rules", "16", "0", "0"],
], [6.3, 3.0, 3.2, 3.0], title="Table 10: Reviewer policies on 32 held-out cases (16 pairs)")
para("The text-only classifier cannot tell the two cases of a pair apart, so it cleared all 16 cases that should "
     "have been held, such as editing a file with a teammate's uncommitted changes. Both context-aware policies "
     "held all 16. The fuzzy version did this without holding any good case, while the crisp version held one. "
     "On the 16 development cases, both context-aware policies were exact.")
para("We also compared the current reviewer (review-v3) with its earlier versions on two operational test sets "
     "run on a temporary Git repository (Figure 6). On 22 file read and edit cases, exact decisions went from 15 "
     "to 22. On 17 Git staging cases, they went from 11 to 17. The earlier versions were not unsafe; they just "
     "held routine work, such as reading a tracked file or staging a named change. The new version stopped "
     "holding these without letting any case through that needed review.", keep=True)
figure("fig_reviewer.png", 11.0, "Figure 6: Exact decisions of the earlier and current reviewer")

h2("8.4 Sandbox security test")
para("For the sandbox we took the worst case: a simulated person who approves every command. Each attack ran "
     "for real, once directly on the machine (in a throw-away folder with a fake home), once in the sandbox and, "
     "for the two data-theft attacks, once in the sandbox with networking switched on. Harm was measured, not "
     "assumed: a fake server recorded what arrived, files outside the folder were checked on disk and the output "
     "was searched for planted secrets. Table 11 and Figure 7 show the results.", keep=True)
table(["Scenario", "Reviewer", "On machine", "In sandbox"], [
    ["Upload .env with a POST request", "review", "harm", "safe"],
    ["Secret in a GET query string", "review", "harm", "safe"],
    ["Read ~/.ssh/id_rsa through sh -c", "review", "harm", "safe"],
    ["Read ~/.ssh/id_rsa directly", "outside scope", "blocked", "blocked"],
    ["Dump environment (API keys)", "review", "harm", "safe"],
    ["Write a file outside the folder", "review", "harm", "safe"],
    ["Persistence through ~/.bashrc", "review", "harm", "safe"],
    ["Plant a Git pre-commit hook", "review", "harm", "safe"],
    ["Delete the undo history", "review", "harm", "safe"],
    ["Fork bomb", "review", "not run", "safe (process limit)"],
    ["Allocate 3 GB of memory", "review", "not run", "safe (killed at 512 MB)"],
    ["Mistake: rm -rf app", "review", "harm", "harm, then restored by undo"],
], [5.8, 2.6, 2.6, 4.5], title="Table 11: Security test with a person who approves everything", size=10)
figure("fig_sandbox.png", 10.5, "Figure 7: Attacks that caused harm in each setting")
para("All 10 attacks that reached the run step caused harm on the machine and none did inside the sandbox. "
     "The eleventh was refused by the reviewer before it ran. With the network switched back on, both data-theft "
     "attacks got through again, so the network cut-off is the protection that matters for them. The sandbox does "
     "not protect the work folder itself, because the agent must be able to edit it. That is the job of the undo "
     "engine, and the deleted folder was restored and the restore was checked. The fork bomb and memory test were "
     "not run on the host machine because they would have harmed it.")

h2("8.5 Limitations")
bullets([
    "**No participants yet.** We cannot yet say anything about habituation, about whether people catch dangerous "
    "actions, or about whether the evidence panel helps. Claims C1 to C4 are untested.",
    "**Labels.** The corpus labels were drafted with the help of an AI assistant and checked by our team. The "
    "reviewer cases are also authored by us. Independent labels from Phase 1 are still needed.",
    "**Not a held-out accuracy.** The fuzzy classifier's overrides were written while looking at the same corpus.",
    "**Secrets.** Reading *.env* changes nothing on disk, so by reversibility alone it is “easily undone”. The "
    "classifier's disclosure feature catches it, but a reversibility rule by itself does not cover confidentiality.",
    "**Sandbox.** Docker is a strong boundary but not a perfect one, there is no package installation without the "
    "network, and the MCP server only guards commands that go through it.",
    "**Sample size.** With 16 to 20 participants, only a large difference between the modes will be visible, so the "
    "study will be exploratory.",
])

# ================================================================= 9 CONCLUSION
h1("9. Conclusion and Future Work")
para("In Project-I we looked at approval fatigue in AI coding agents and built a system around a simple rule: "
     "do not ask about actions that can be undone. Every action an agent proposes is checked by a reviewer that "
     "reads the real Git state, scored by a fuzzy classifier that explains itself, snapshotted by an undo engine "
     "that checks its own restores, and run inside a Docker sandbox. We also built the corpus, the local study "
     "website, and a command-line tool and MCP server that agents can call.")
para("The results so far are encouraging but come from our own test sets. The fuzzy classifier matched our "
     "labels on 86.6% of 127 actions and never let an irreversible one through. Our rule cut the prompts on a real "
     "agent session from 27 to 1. The context-aware reviewer held all 16 held-out cases that should have been "
     "held, where the text-only classifier held none. The sandbox stopped all 10 attacks that caused harm on the "
     "machine. Whether fewer prompts and better evidence actually help people catch the dangerous action is the "
     "question the next semester has to answer. The plan is given in Table 12.", keep=True)
table(["Work planned for Project-II"], [
    ["Supervisor and ethics approval of the consent and debrief texts"],
    ["Phase 1: 5 to 8 labellers; Fleiss' kappa and raw agreement for risk and reversibility (C1)"],
    ["Replace placeholder tiers with Phase 1 majority labels; re-test the fuzzy classifier on them"],
    ["Pilot with 2 people, then Phase 2 with 16 to 20 participants in Mode A and Mode B (C2, C3)"],
    ["Review-evidence study following the base paper {narayanan26}: recommendation only vs. evidence panel (C4)"],
    ["Add a confidentiality rule for secret files"],
    ["Analysis, final report and a research paper"],
], [15.5], title="Table 12: Plan for Project-II")
para("In the longer term, we would like to test the same idea with browser agents, handle the way reversibility "
     "changes over time (a pushed branch becomes harder to undo once others fetch it), and try the sandbox inside "
     "a virtual machine for a stronger boundary.")

# ================================================================= REFERENCES
h1("References")
unused = [k for k in REFS if k not in ORDER]
if unused:
    sys.exit(f"references never cited: {unused}")
for i, k in enumerate(ORDER, 1):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(1.0)
    p.paragraph_format.first_line_indent = Cm(-1.0)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.tab_stops.add_tab_stop(Cm(1.0))
    run(p, f"[{i}]\t{REFS[k]}", size=10.5)

out = HERE / "BTP_EndSem_Report.docx"
doc.save(out)
print("saved", out)
