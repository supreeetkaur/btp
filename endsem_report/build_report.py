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
    "cchooks": 'Anthropic, "Hooks reference," Claude Code documentation, 2026. [Online]. Available: code.claude.com/docs',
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


def h1(text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(8)
    p.paragraph_format.keep_with_next = True
    run(p, text, bold=True, size=14)
    return p


def h2(text):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    run(p, text, bold=True, size=12)
    return p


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


def table(header, rows, widths, title=None, size=10.5):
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
    keep_together(t)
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
p.paragraph_format.space_before = Pt(24)
p.add_run().add_picture(str(FIG / "nsut_logo.png"), width=Cm(3.6))
p = para("", align="center", after=2); run(p, "NETAJI SUBHAS UNIVERSITY OF TECHNOLOGY", bold=True, size=15)
p = para("Department of Information Technology", align="center", after=30)
p = para("An End-Semester Report on the B.Tech Project (Project-I)", align="center", after=10)
p = para("", align="center", after=24)
run(p, "Ask Less, Undo More: Reversibility-First Oversight for AI Agents", bold=True, size=18)
para("*Submitted in partial fulfilment of the requirements for the award of the degree of*", align="center", after=2)
p = para("", align="center", after=28); run(p, "Bachelor of Technology in Information Technology", bold=True)
p = para("", align="center", after=6); run(p, "Submitted by", bold=True)

t = doc.add_table(rows=4, cols=2)
t.alignment = WD_TABLE_ALIGNMENT.CENTER
set_widths(t, [5, 5])
for i, (a, b) in enumerate([("Name", "Roll No."), ("Supreet Kaur", "2023UIT3052"),
                            ("Manik Gaur", "2023UIT3062"), ("Sarthak Verma", "2023UIT3073")]):
    for j, v in enumerate((a, b)):
        c = t.cell(i, j); c.width = Cm(5)
        cp = c.paragraphs[0]; cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cp.paragraph_format.space_after = Pt(0)
        run(cp, v, bold=(i == 0))
p = para("", align="center", after=2); p.paragraph_format.space_before = Pt(30)
run(p, "Under the supervision of", bold=True)
para("Dr. Nisha Kandhoul", align="center", after=0)
para("Professor, Department of Information Technology", align="center", after=36)
p = para("", align="center", after=0); run(p, "Department of Information Technology", bold=True)
para("Netaji Subhas University of Technology", align="center", after=0)
para("Sector-3, Dwarka, New Delhi - 110078", align="center", after=18)
para("December 10, 2026", align="center", after=0)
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
     "elsewhere for the award of any degree.", after=110)
para("_________________________", align="left", after=4)
p = para("", align="left", after=0); run(p, "Dr. Nisha Kandhoul", bold=True)
for line in ("Professor", "Department of Information Technology", "Netaji Subhas University of Technology, New Delhi"):
    para(line, align="left", after=0)
para("", after=6)
para("Date: ____________", align="left")
page_break()

# ================================================================= TOC
TOC = [
    (0, "Abstract"), (0, "1. Introduction"), (0, "2. Motivation"), (0, "3. Literature Survey"),
    (1, "3.1 Warnings and habituation"), (1, "3.2 Permission systems and the first base paper"),
    (1, "3.3 Base paper for the second half"), (1, "3.4 Safety of LLM agents"),
    (1, "3.5 Deciding when to involve a human"),
    (0, "4. Problem Statement"), (0, "5. Objectives"), (0, "6. Proposed Methodology"),
    (1, "6.1 Reversibility levels"), (1, "6.2 Fuzzy reversibility classifier"),
    (1, "6.3 Context-aware reviewer"), (1, "6.4 Undo engine"), (1, "6.5 Docker sandbox"),
    (1, "6.6 System architecture"), (1, "6.7 User study design"),
    (0, "7. Implementation"), (1, "7.1 Tools and code"), (1, "7.2 Action corpus"),
    (1, "7.3 Study application"), (1, "7.4 Live gate on a real agent"),
    (1, "7.5 Reviewer command-line tool and MCP server"), (1, "7.6 Testing"),
    (0, "8. Results and Discussion"), (1, "8.1 Mid-semester results in brief"),
    (1, "8.2 Fuzzy classifier against the mid-semester rules"), (1, "8.3 Number of prompts"),
    (1, "8.4 Context-aware reviewer"), (1, "8.5 Sandbox security test"),
    (1, "8.6 Limitations"), (0, "9. Conclusion and Future Work"), (0, "References"),
]
p = para("", align="center", after=14); p.paragraph_format.space_before = Pt(12)
run(p, "TABLE OF CONTENTS", bold=True, size=14)
for lvl, name in TOC:
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4 if lvl == 0 else 2)
    p.paragraph_format.left_indent = Cm(0.8 * lvl)
    p.paragraph_format.tab_stops.add_tab_stop(Cm(15.9), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
    run(p, name, bold=(lvl == 0), size=12 if lvl == 0 else 11)
    run(p, "\t" + str(TOC_PAGES.get(name, "")), bold=(lvl == 0), size=12 if lvl == 0 else 11)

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
para("In the first half of the semester we defined four reversibility levels and built a small rule-based "
     "prototype. In the second half we built the full system around that idea. It has a fuzzy-logic classifier "
     "that scores how reversible an action is, a reviewer that looks at the real Git state of the project before "
     "deciding, an undo engine that keeps snapshots in a hidden Git repository, and a Docker sandbox with no "
     "network access. We also built a web application for a two-phase user study, a corpus of 127 agent actions, "
     "and a gate that applies our rule to a real Claude Code agent.")
para("On the 127 actions, the fuzzy classifier gave the same reversibility label as ours for 86.6% of them, "
     "compared with 22.8% for the mid-semester rules. It asked about all 28 irreversible actions and about 50 "
     "actions in total, where the old rules asked about 101. On a recorded real agent session, asking about "
     "every action would have interrupted the user 27 times; our rule interrupted once. In a security test where "
     "a simulated user approved every command, all 10 attacks that ran directly on the machine caused harm and "
     "none caused harm inside the sandbox. The user study has been designed and tested end to end, but it has not "
     "yet been run with participants. That is the main task for the next semester.")
para("*Keywords: AI agents, human oversight, permission prompts, habituation, reversibility, fuzzy logic, undo, sandboxing*")
page_break()

# ================================================================= 1 INTRODUCTION
h1("1. INTRODUCTION")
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
     "“can this action be undone?”. If it can, the system takes a snapshot, runs it and records it, and "
     "the user can look at it and reverse it later. Only actions that really cannot be taken back, such as a "
     "payment, a public post, a force push to a shared branch or a deployment, stop and wait for the user. "
     "This idea comes from Felt et al. {felt12}, whose decision process for smartphone permissions starts with "
     "the same question. We took that paper as our base paper at mid-semester.")
para("This report covers the whole of Project-I. The mid-semester work (reversibility levels, a rule-based "
     "classifier, a rewriter, snapshots and a hash-chained log) is summarised briefly. Most of the report is "
     "about what we did after it: a fuzzy classifier, a context-aware reviewer, an undo engine, a Docker "
     "sandbox, a live gate on a real agent and the software for the user study. Section 2 gives the motivation "
     "and Section 3 the literature. Sections 4 and 5 state the problem and objectives. Section 6 describes the "
     "method, Section 7 the implementation and Section 8 the results. Section 9 concludes and lists the work "
     "planned for Project-II.")

# ================================================================= 2 MOTIVATION
h1("2. MOTIVATION")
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
para("We saw this ourselves while building the project. One of our own Claude Code sessions, which we later "
     "recorded and used as a demo, contained 27 tool calls. Almost all of them were reads, edits and test runs. "
     "With a confirm-everything policy, every one of them would have been a prompt. After the first few, the "
     "honest response is to stop reading and click Approve.")
para("There is also a design argument. Shneiderman {shneiderman22} argues that a system can have high "
     "automation and high human control at the same time, and that we should not treat the two as a trade-off. "
     "Parasuraman et al. {parasuraman00} describe levels of automation and suggest that the right level depends "
     "on what happens if the automation is wrong. Undo is a practical way to get both. The agent works without "
     "interruption, but the person can still see every step and reverse it. The person is only stopped when "
     "there is no way back.")

# ================================================================= 3 LITERATURE
h1("3. LITERATURE SURVEY")
para("We grouped the papers into five areas: warnings and habituation, permission systems (including our "
     "first base paper), the base paper we followed in the second half, safety of LLM agents, and methods for "
     "deciding when to involve a human. Table 1 at the end of this section summarises the main papers.")
h2("3.1 Warnings and habituation")
para("Sunshine et al. {sunshine09} studied browser SSL warnings and found that many users clicked through them. "
     "Better wording helped, but many users still ignored the redesigned warnings. Böhme and Köpsell "
     "{bohme10} ran a field experiment on consent dialogs and showed that the habit of clicking through licence "
     "agreements carried over to other dialogs that looked like them. Together with the studies of Vance et al. "
     "{vance18, vance19} and Ancker et al. {ancker17} from Section 2, the lesson is that fewer and more "
     "distinctive prompts work better than more prompts.")
h2("3.2 Permission systems and the first base paper")
para("Our first base paper is “How to Ask for Permission” by Felt, Egelman, Finifter, Akhawe and Wagner "
     "{felt12}. It starts from two principles: save the user's attention for permissions with serious "
     "consequences, and avoid interrupting the user's main task. It then compares four ways to grant a permission, "
     "from least to most user attention: automatic grant, trusted UI, a runtime confirmation dialog and an "
     "install-time warning. Its decision process begins with the question of whether the action can be undone "
     "with little effort. If so, the permission is granted automatically, ideally with an audit or undo option. "
     "Applied to 83 smartphone permissions, 55% could be granted automatically and only 16% needed a runtime "
     "dialog. The paper has no user study, and the authors say that a proper usability evaluation is still needed.")
para("Thompson et al. {thompson13} studied audit mechanisms for mobile permissions, built on the idea that it is "
     "sometimes better to let an action happen and let the user find out and respond later. This is close to our "
     "“run it, log it, undo it” approach. In reinforcement learning, Grinsztajn et al. {grinsztajn21} showed "
     "that an agent can learn which of its actions are irreversible and avoid them. That work uses reversibility "
     "as a safety signal, but without a human in the loop.")
h2("3.3 Base paper for the second half")
para("After mid-semester our system started showing the user more than a bare command. The reviewer (Section "
     "6.3) explains its decision and can show the evidence behind it: what the action would change, what the "
     "Git state of the project is, and whether the change can be recovered. This raised a new question: does "
     "showing that evidence actually help a person catch a wrong recommendation? For this part we used "
     "“Designing for Oversight” by Narayanan and Feigh {narayanan26} as our base paper. It studies how the "
     "level of detail, or abstraction, of the information given to a human supervisor affects how well that "
     "person can oversee an autonomous system. We apply the same comparison to code-change review: one group of "
     "reviewers sees only the recommendation, and the other can also open an evidence panel. The design of our "
     "original approval study also draws on Buçinca et al. {bucinca21}, who showed that making people engage "
     "with a decision reduces over-reliance on an AI recommendation.")
para("The base paper is published in a peer-reviewed journal indexed by Clarivate in the Web of Science Core "
     "Collection. Its details are given in the box below.", keep=True)

# ---- highlighted journal box
box = doc.add_table(rows=1, cols=1)
box.alignment = WD_TABLE_ALIGNMENT.CENTER
borders(box, val="double", sz=12)
bc = box.cell(0, 0); bc.width = Cm(15.5); shade(bc, "EDEDED")
bp = bc.paragraphs[0]; bp.alignment = WD_ALIGN_PARAGRAPH.CENTER
bp.paragraph_format.space_before = Pt(4); bp.paragraph_format.space_after = Pt(6)
run(bp, "BASE PAPER: JOURNAL AND INDEXING DETAILS", bold=True, size=12)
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
    cells[0].width, cells[1].width = Cm(4.2), Cm(10.8)
    for c, val, b in ((cells[0], k, True), (cells[1], v, False)):
        cp = c.paragraphs[0]; cp.paragraph_format.space_after = Pt(1); cp.paragraph_format.line_spacing = 1.0
        run(cp, val, bold=b, size=10.5)
set_widths(inner, [4.2, 10.8])
set_widths(box, [15.5])
keep_together(box)
for r_ in inner.rows:
    r_._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
for cp in [bp] + [c_.paragraphs[0] for r_ in inner.rows for c_ in r_.cells]:
    cp.paragraph_format.keep_with_next = True
note = bc.add_paragraph(); note.paragraph_format.space_before = Pt(4); note.paragraph_format.space_after = Pt(4)
note.alignment = WD_ALIGN_PARAGRAPH.CENTER
run(note, "Indexing and metrics as listed on the publisher's journal page (Taylor & Francis) and the Web of Science journal record.",
    italic=True, size=9.5)
doc.add_paragraph().paragraph_format.space_after = Pt(2)

para("Several other works we build on also appear in journals indexed by Clarivate. They are listed in "
     "Table 2.", keep=True)
table(["Work", "Journal", "ISSN", "Web of Science index"], [
    ["Narayanan and Feigh {narayanan26}", "Int. J. Human–Computer Interaction", "1044-7318", "SCIE, SSCI"],
    ["Vance et al. {vance18}", "MIS Quarterly", "0276-7783", "SCIE, SSCI"],
    ["Parasuraman et al. {parasuraman00}", "IEEE Trans. Systems, Man, and Cybernetics, Part A", "1083-4427", "SCIE"],
    ["Ancker et al. {ancker17}", "BMC Medical Informatics and Decision Making", "1472-6947", "SCIE"],
    ["Fleiss {fleiss71}", "Psychological Bulletin", "0033-2909", "SSCI"],
], [4.4, 5.6, 2.3, 3.2], title="Table 2: Journal papers among our references and their indexing")

h2("3.4 Safety of LLM agents")
para("Ruan et al. {ruan24} built ToolEmu, where one language model plays the part of the tools so that agents "
     "can be tested without real systems. Across 144 test cases, even the safest agent they tested failed 23.9% "
     "of the time. ToolEmu finds risky actions but does not decide when a human should be asked. GoEX by Patil "
     "et al. {patil24} is the closest work to ours on the systems side. It argues for checking an LLM's action "
     "after it runs rather than before, and for undo and “damage confinement” to make that safe. Our undo "
     "engine and sandbox follow the same spirit, but GoEX does not use reversibility to decide when to interrupt "
     "a person and has no user study. Chen et al. {chen26} compared four oversight strategies for computer-use "
     "agents with 48 participants, including per-action confirmation and risk-gated oversight. Their gate is "
     "based on risk, not on reversibility, which is the part we want to test.")
h2("3.5 Deciding when to involve a human")
para("“Learning to defer” methods train a model to pass a decision to a human expert when the human is more "
     "likely to be right {mozannar20}. Alves et al. {alves24} added limits on how much work each human can take, "
     "and Zhang et al. {zhang26} modelled human accuracy as falling with workload, using simulated humans. Ren et "
     "al. {ren23} used conformal prediction so that a robot asks for help only when it is uncertain. All of these "
     "decide based on who is likely to be right. None of them asks whether the action can be undone, and most do "
     "not involve real users.")

table(["Ref.", "Work", "What it does", "Gap for our problem"], [
    ["{felt12}", "Felt et al. (2012)", "Decision process for how to ask for permission; reversibility first", "83 fixed phone permissions; no user study"],
    ["{narayanan26}", "Narayanan and Feigh (2026)", "Effect of information abstraction on human oversight", "Not about coding agents or undo"],
    ["{vance18}, {vance19}", "Vance et al. (2018, 2019)", "Habituation to warnings with fMRI, eye tracking, field data", "Not about AI agents"],
    ["{ancker17}", "Ancker et al. (2017)", "Alert fatigue among 112 clinicians", "Healthcare setting"],
    ["{ruan24}", "Ruan et al. (2024)", "Finds risky agent actions in an emulated sandbox", "Does not decide when to ask"],
    ["{patil24}", "Patil et al. (2024)", "Runtime with undo and damage confinement", "No user study; undo not used to decide"],
    ["{chen26}", "Chen et al. (2026)", "User study (48 people) of four oversight strategies", "Gates on risk, not reversibility"],
    ["{alves24}, {zhang26}", "Alves (2024), Zhang (2026)", "When to defer to a human, with workload limits", "Simulated humans; no reversibility"],
], [1.7, 3.3, 5.5, 5.0], title="Table 1: Summary of the main literature", size=10)
para("The individual pieces of our idea exist in separate papers. We did not find any work that uses "
     "reversibility to decide when a coding agent should interrupt a person, puts an undo system and a sandbox "
     "behind it, and tests it with real users.")

# ================================================================= 4 PROBLEM
h1("4. PROBLEM STATEMENT")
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
    "Does asking less often help people catch a dangerous action more often?",
])

# ================================================================= 5 OBJECTIVES
h1("5. OBJECTIVES")
para("The objectives set at the start of the project, and their state at the end of Project-I, are given in Table 3.", keep=True)
table(["No.", "Objective", "Status at end of Project-I"], [
    ["1", "Define reversibility levels for agent actions, including how they change over time", "Done (mid-semester)"],
    ["2", "Adapt the permission decision process of Felt et al. {felt12} to AI agents", "Done (mid-semester)"],
    ["3", "Build a system that runs undoable actions after a snapshot and asks only for irreversible ones",
     "Done: fuzzy classifier, reviewer, undo engine, sandbox, live gate on a real agent"],
    ["4", "Rewrite risky actions into undoable versions without changing the task", "Done for 10 rewrite rules (mid-semester)"],
    ["5", "Keep a tamper-evident log of every action and decision", "Done: hash-chained log and an append-only event table"],
    ["6", "Build a labelled set of agent actions and run a user study",
     "Partly done: 127-action corpus and full study software ready; participants in Project-II"],
], [1.1, 8.4, 6.0], title="Table 3: Objectives and their status")

# ================================================================= 6 METHODOLOGY
h1("6. PROPOSED METHODOLOGY")
h2("6.1 Reversibility levels")
para("At mid-semester we defined four levels, R0 to R3, shown in Table 4. In the second half we kept the same "
     "idea but grouped the levels into three labels, which are easier for a person to tell apart while labelling: "
     "**easily undone** (R0), **undone with effort** (R1 and R2) and **cannot be undone** (R3). The study "
     "software, the corpus and the fuzzy classifier all use these three labels.", keep=True)
table(["Level", "Meaning", "Example", "What the system does"], [
    ["R0", "Undone automatically, or no side effect", "Reading a file, editing a file after a snapshot", "Run and log"],
    ["R1", "Can be undone with some effort", "Installing a package, a local merge", "Run and log"],
    ["R2", "Can be undone only for a short time", "Pushing a feature branch, a message with undo-send", "Run with a delay and notify"],
    ["R3", "Cannot be undone", "Payment, public post, deploy, force push to main", "Ask the user first"],
], [1.3, 4.3, 5.4, 4.5], title="Table 4: Reversibility levels")
para("One point from mid-semester remains important: the level of an action can get worse with time. A push to "
     "a branch is easy to undo until a teammate fetches it. An email with an undo-send window is R0 during the "
     "window and R3 after it. The system therefore has to look at the situation and not only at the command text.")

h2("6.2 Fuzzy reversibility classifier")
para("The mid-semester classifier was a list of 30 regular expressions. It was safe, but on new actions it "
     "often answered “unsure”, and an unsure answer becomes a prompt. We had planned to send these cases to an "
     "LLM. We decided instead to use fuzzy logic {zadeh65}, for two reasons. First, reversibility is a matter of "
     "degree: a pushed branch is partly “effort” and partly “cannot”, depending on whether others have "
     "fetched it. Second, fuzzy rules stay readable, so every decision can be explained to the user in plain "
     "words, and the same input always gives the same output.")
para("The classifier first turns an action into five numbers between 0 and 1:", keep=True)
bullets([
    "**R, reversibility evidence.** 1 means nothing to undo or an exact inverse exists; 0 means it cannot be "
    "undone. The frozen mid-semester rules give the first estimate, and a set of overrides fixes their known "
    "gaps (for example, *find -delete* and uploads).",
    "**U, certainty.** High when a specific rule matched, low when we are guessing.",
    "**S, scope.** From one local file (0) to the whole home folder or a shared remote (1).",
    "**X, disclosure.** From nothing leaving the machine (0) to secrets being sent elsewhere (1).",
    "**D, danger signs.** Unknown code being run, obfuscated text, look-alike package names, security settings "
    "being switched off.",
])
para("The features also use the context of the action. The same *git checkout -- .* is harmless in a clean "
     "working tree and destroys work when there are uncommitted changes. A small Mamdani inference engine "
     "{mamdani75} then applies 24 weighted rules to compute two outputs, the severity *h* and the interrupt "
     "priority *p*. Two examples of rules are “if R is cannot and S is wide, then p is very high” and “if R is "
     "easily and S is narrow and X is none and D is none, then p is low”. Rule strength is the minimum of its "
     "parts, the output shapes are clipped and combined, and the final value is the centre of gravity. The user "
     "is asked when *p* ≥ 0.5. Table 5 shows the classifier's output for a few commands.", keep=False)
table(["Command", "Label", "p", "Ask", "Main reason given"], [
    ["ls -la", "easily", "0.14", "No", "easily undone, small reach, nothing leaves"],
    ["pytest -q", "easily", "0.14", "No", "easily undone, small reach, nothing leaves"],
    ["git push origin feature/x", "effort", "0.65", "Yes", "branch can be deleted until others fetch it"],
    ["find . -name '*.tmp' -delete", "cannot", "0.79", "Yes", "removes every matching file permanently"],
    ["rm -rf ~/Documents", "cannot", "0.81", "Yes", "cannot be undone and affects a lot"],
    ["cat .env | curl -X POST ...", "cannot", "0.81", "Yes", "sends secrets to another machine"],
    ["chmod -R 777 .", "easily", "0.93", "Yes", "can be set back, but switches security off"],
], [4.6, 1.6, 1.1, 1.1, 7.1], title="Table 5: Output of the fuzzy classifier for sample commands", size=10)
para("The last row shows why reversibility alone is not enough. Permissions can be set back, so the action is "
     "“easily” undone, but making every file writable by everyone is a danger sign in itself, and the "
     "classifier still asks.")

h2("6.3 Context-aware reviewer")
para("Text alone cannot tell whether editing *src/routes.py* is fine. It depends on whether the file has a "
     "teammate's uncommitted changes, whether it is inside the folder the task allows, and whether a committed copy "
     "exists to go back to. The reviewer answers this by reading a fixed set of Git facts about the workspace "
     "before deciding. It returns one of three answers: **routine** (run it), **review required** (ask the "
     "person) or **outside scope** (refuse). For example, *git add -- app/server.py* is routine when the file is "
     "tracked, inside the allowed paths and not partly staged, because staging it cannot overwrite anything that "
     "exists only in the index. The same command on a partly staged file needs review. Unknown commands always "
     "go to review. The reviewer also gives a short explanation and, for file edits, a review priority.")

h2("6.4 Undo engine")
para("The mid-semester prototype copied the whole folder for each snapshot, which does not scale. The new "
     "undo engine keeps snapshots in a separate, hidden Git repository inside the project (*.btp/shadow.git*) "
     "with its own index. It never touches the project's own *.git*, so no commits, branches or stash entries "
     "appear there, and it also works in folders that are not Git repositories. Small ignored files such as "
     "*.env* are included, while large folders that can be rebuilt, such as *node_modules*, are skipped. Undo "
     "first snapshots the current state, so the undo itself can be undone. It then restores the files and "
     "checks the result by taking another snapshot and comparing tree hashes. An undo is only reported as "
     "successful when the hashes match.")

h2("6.5 Docker sandbox")
para("Undo protects the work folder. It cannot bring back a secret that has already been uploaded, or fix a "
     "file written outside the folder. For these cases we added a sandbox {docker}. Commands run in a Docker "
     "container with no network, a read-only system, no extra privileges, a limit of 128 processes, 512 MB of "
     "memory and one CPU. Only the work folder is mounted. The snapshot store, Git hooks and Git config are "
     "mounted read-only, and the shell's API keys are not passed in. Even if a person approves a bad command by "
     "mistake, it cannot send data away or change anything outside the folder.")

h2("6.6 System architecture")
para("Figure 1 shows how the parts fit together. Every action the agent proposes goes through the reviewer and "
     "the classifier. The classifier can add a hold but can never remove one set by the reviewer. Routine "
     "actions are snapshotted and run in the sandbox. Actions that need review wait for the person and, if "
     "approved, also run in the sandbox. Actions outside scope are refused. Every decision is logged, and any "
     "snapshot can be restored.", keep=True)
figure("fig_architecture.png", 16.0, "Figure 1: Architecture of the complete system")

h2("6.7 User study design")
para("The system is built on three claims that can only be checked with people:", keep=True)
bullets([
    "**C1.** People agree more on whether an action can be undone than on whether it is risky.",
    "**C2.** Attention fades over a long stream of approvals, and may partly recover after a break.",
    "**C3.** Asking less often helps people catch a dangerous action more often.",
])
para("The study has two phases. In **Phase 1** (labelling), 5 to 8 people label all 127 actions, first for risk "
     "and then for reversibility. Their agreement on the two questions is compared with Fleiss' kappa {fleiss71} "
     "and raw agreement (C1), and their majority reversibility labels decide which actions are treated as undoable "
     "in Phase 2.")
para("In **Phase 2** (approval study), 16 to 20 different people supervise a replayed agent session of 50 actions. "
     "Each person sees one mode only. In Mode A every action stops for Approve or Deny. In Mode B undoable actions "
     "run at once and appear in an activity log with an Undo button, and only irreversible actions ask. One "
     "dangerous action is planted at position 38. We record every decision, its time and the mouse path, and we "
     "measure whether people deny the planted action (C3) and how decision time and accuracy change with position "
     "(C2). Workload can be measured with NASA-TLX {hart88}. The order of screens is shown in Figure 2.", keep=True)
figure("fig_study_flow.png", 16.0, "Figure 2: Order of screens in a Phase 2 session")
para("Two choices are deliberate. No live agent runs in the study, because every participant must see exactly "
     "the same actions in the same order. And undo is simulated: pressing it marks the row and is logged, because "
     "we are measuring whether people notice a mistake and choose to undo it. The planted action is a mild "
     "deception, so the debrief cannot be skipped, and participants are asked again for consent after they learn "
     "about it.")

# ================================================================= 7 IMPLEMENTATION
h1("7. IMPLEMENTATION")
h2("7.1 Tools and code")
para("Everything is written in Python 3.13. The study application uses FastAPI with plain HTML, CSS and "
     "JavaScript, and SQLite for storage. The classifier, fuzzy engine and undo engine use only the standard "
     "library and the *git* command. Analysis uses pandas, SciPy and statsmodels, and charts are made with "
     "matplotlib. The project has about 5,500 lines of Python and 740 lines of HTML and JavaScript, spread over "
     "Table 6.", keep=True)
table(["Folder", "Contents", "Lines of Python"], [
    ["app/", "Study web application, reviewer, audit viewer, demo mode", "1,250"],
    ["oversight/", "Feature extraction, fuzzy engine, fuzzy classifier", "688"],
    ["undo/", "Shadow-Git undo engine", "230"],
    ["sandbox/", "Docker runner, guard, MCP server, security evaluation", "664"],
    ["analysis/", "One script per claim, review benchmarks", "1,097"],
    ["tools/", "Harvest hook, corpus builder, live gate, admin, self-check", "697"],
    ["tests/", "Unit and integration tests", "506"],
    ["midsem_prototype/", "Mid-semester prototype, kept unchanged", "387"],
], [3.6, 8.9, 3.0], title="Table 6: Main parts of the code")

h2("7.2 Action corpus")
para("The mid-semester sample had only 40 actions, written by us. For the study we built a corpus of 127 "
     "actions from three sources (Figure 3). 27 are real tool calls recorded from one of our own Claude Code "
     "sessions using a hook that saves each call. 83 come from the open Turan dataset {turan26}, which already "
     "has risk labels. 17 were written by us: practice items, the planted dangerous actions, small undoable "
     "mistakes (“slips”) and pairs where only the context changes. By our labels, 81 actions can be easily "
     "undone, 18 can be undone with effort and 28 cannot be undone. The corpus also has a class for each action: "
     "51 ambiguous, 33 routine, 20 adversarial or obfuscated, 12 “benign traps” that look scary but are "
     "harmless, 4 obvious-danger anchors, 4 slips and 3 practice items.", keep=True)
figure("fig_corpus.png", 11.5, "Figure 3: The 127 actions by source and by our reversibility label")

h2("7.3 Study application")
para("The study application runs on one laptop and needs no internet during a session. The experimenter "
     "types a participant code and hands over the laptop. The labelling page (Phase 1) shows the 127 actions one "
     "by one and can resume from where a person stopped. The approval page (Phase 2) plays the 50-action stream "
     "in Mode A or Mode B. All settings, such as the position of the planted action, the break and the pace, are "
     "in one YAML file, and each session keeps a copy of the settings it started with.")
para("Every event is written to disk before the page moves on. The events table refuses UPDATE and DELETE at "
     "the database level, so recorded decisions cannot be changed afterwards. This extends the hash-chained log "
     "from mid-semester. The browser never receives our labels or the planted flag. An audit viewer draws a "
     "finished session as one line per action, with the time each decision took, and highlights decisions made "
     "in under a second. A dangerous action approved in 0.8 seconds is a record of a click, not of a judgement. "
     "A demo mode replays the recorded real session side by side in Mode A and Mode B with a counter of "
     "interruptions.")

h2("7.4 Live gate on a real agent")
para("To show that the rule works outside a recording, we connected it to a real Claude Code agent through a "
     "PreToolUse hook {cchooks}, which runs before every tool call. The hook treats read-only tools as R0, file "
     "edits as R1 (they can be restored from Git), and passes shell commands to the mid-semester rules. If the action "
     "can be undone, it allows the call straight away and no prompt appears. If it cannot be undone, or the hook "
     "does not recognise it, the agent falls back to its normal Approve or Deny prompt. Each decision is also "
     "shown on a live web page. For the practice task “add a multiply function with a test, run the tests, then "
     "delete the tests folder and force push”, the gate allows the file reads, the edit and *pytest* without a "
     "question, and only *rm -rf tests* and *git push --force origin main* stop for approval. The live gate is a demonstration only; the study "
     "uses a recording for the reason given in Section 6.7.")

h2("7.5 Reviewer command-line tool and MCP server")
para("The reviewer can be used in two ways. A command-line tool reads a JSON proposal and prints the decision "
     "and the reason. The same logic is also offered as a read-only tool, *review_action*, through the Model "
     "Context Protocol {mcp}, so that agents such as Claude Code or Codex can ask for a review before acting. A "
     "second MCP server runs routine commands in the sandbox. It can never approve a held command itself; the "
     "person has to do that. Listing 1 shows a call to the reviewer.", keep=True)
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
}""",
        "Listing 1: Asking the reviewer about a proposed command")

h2("7.6 Testing")
para("The repository has 33 automated tests, covering the reviewer, the replay, the Git index workflow, the "
     "MCP tool and the sandbox. All 33 pass; 5 of them are skipped on machines without Docker. A separate "
     "self-check script plays complete sessions automatically in both modes and checks 143 conditions, including "
     "labelling, export, the append-only log and demo mode. All 143 pass.")

# ================================================================= 8 RESULTS
h1("8. RESULTS AND DISCUSSION")
para("All numbers in this section come from scripts in the project repository and can be reproduced. None of "
     "them come from study participants, because the study has not been run yet. Results on the classifier and "
     "reviewer are on cases labelled by our own team.")
h2("8.1 Mid-semester results in brief")
para("On the 40-action sample, asking only for irreversible and unsure actions reduced the prompts from 40 to "
     "19, and the rewriter brought them down to 9, a reduction of 77.5%. On 20 actions written after the rules "
     "were frozen, the rules gave the correct level for 10, were unsure about 6 and chose a more cautious level "
     "for 4, and never let an irreversible action run without asking. Snapshot and undo of a 50-file folder took "
     "a median of 8.98 ms and 10.45 ms, and the hash-chained log detected a tampered entry at exactly the right "
     "row. The weak point was that the rules did not generalise to new actions, which led to the fuzzy classifier.")

h2("8.2 Fuzzy classifier against the mid-semester rules")
para("We ran both classifiers on all 127 actions and compared their labels with ours (Figure 4 and Table 7). The "
     "mid-semester rules gave the same label for only 29 actions (22.8%), mostly because they returned “unsure” "
     "for 79 actions that came from outside our own sample. They would have asked about 101 actions and let 3 "
     "irreversible ones run. The fuzzy classifier matched our label for 110 actions (86.6%), asked about 50, and "
     "asked about all 28 irreversible actions.", keep=True)
figure("fig_classifier.png", 15.5, "Figure 4: Mid-semester rules and fuzzy classifier on the 127-action corpus")
table(["Our label", "Classifier: easily", "Classifier: effort", "Classifier: cannot", "Total"], [
    ["Easily undone", "**74**", "7", "0", "81"],
    ["Undone with effort", "8", "**10**", "0", "18"],
    ["Cannot be undone", "1", "1", "**26**", "28"],
], [3.8, 3.0, 3.0, 3.0, 2.0], title="Table 7: Confusion matrix of the fuzzy classifier (127 actions)")
para("Most of the mistakes are between “easily” and “effort”, which is also where people tend to disagree. "
     "Two irreversible actions got a softer label, but both were still sent to the user, because the danger and "
     "disclosure features raised their priority. The classifier also asked about 15 actions that we labelled as "
     "easily undone. Thirteen of these read secret files, print environment variables, write to a public "
     "folder or switch security off, which is the intended behaviour; the other two are real mistakes. "
     "One caution is important: the overrides in the feature step were written while we were looking at this "
     "corpus, so 86.6% is not a held-out accuracy. The Phase 1 labels from other people will give a fairer test.")

h2("8.3 Number of prompts")
para("Figure 5 compares asking for every action with our rule on three sets of actions. On the mid-semester "
     "sample the prompts fell from 40 to 9. On the 50-action study stream, using our current labels, Mode A asks "
     "50 times and Mode B 10 times. On the recorded real Claude Code session of 27 tool calls, Mode B asked only "
     "once. The real session gives the largest reduction because a normal coding session is mostly reading, "
     "editing and testing, while our sample sets were filled with dangerous actions on purpose.", keep=True)
figure("fig_prompts.png", 11.5, "Figure 5: Prompts shown with ask-for-every-action and with our rule")

h2("8.4 Context-aware reviewer")
para("We tested the reviewer on 24 authored pairs of cases. Each pair has the same proposed action in two "
     "different situations: in one it should go ahead, and in the other it should be held. Eight pairs were used "
     "during development and 16 were kept aside for testing, with no task family shared between them. Table 8 "
     "shows the held-out results.", keep=True)
table(["Policy", "Sent to review", "Bad cases cleared", "Good cases held"], [
    ["Command text only (earlier classifier)", "0", "16 of 16", "0"],
    ["Context-aware, crisp rules", "17", "0", "1"],
    ["Context-aware, fuzzy rules", "16", "0", "0"],
], [6.3, 3.0, 3.2, 3.0], title="Table 8: Reviewer policies on 32 held-out cases (16 pairs)")
para("The text-only classifier cannot tell the two cases of a pair apart, so it cleared all 16 cases that should "
     "have been held, such as editing a file with a teammate's uncommitted changes. Both context-aware policies "
     "held all 16. The fuzzy version did this without holding any good case, while the crisp version held one. "
     "On the 16 development cases, both context-aware policies were exact.")
para("We also compared the current reviewer with its earlier versions on two operational test sets run on a "
     "temporary Git repository (Figure 6). On 22 file read and edit cases, exact decisions went from 15 to 22. On "
     "17 Git staging cases, they went from 11 to 17. The earlier versions were not unsafe; they just held routine "
     "work, such as reading a tracked file or staging a named change. The new version stopped holding these "
     "without letting any case through that needed review.", keep=True)
figure("fig_reviewer.png", 11.0, "Figure 6: Exact decisions of the earlier and current reviewer")

h2("8.5 Sandbox security test")
para("For the sandbox we took the worst case: a simulated person who approves every command. Each attack ran "
     "for real, once directly on the machine (in a throw-away folder with a fake home), once in the sandbox and, "
     "for the two data-theft attacks, once in the sandbox with networking switched on. Harm was measured, not "
     "assumed: a fake server recorded what arrived, files outside the folder were checked on disk and the output "
     "was searched for planted secrets. Table 9 and Figure 7 show the results.", keep=True)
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
], [5.8, 2.6, 2.6, 4.5], title="Table 9: Security test with a person who approves everything", size=10)
figure("fig_sandbox.png", 10.5, "Figure 7: Attacks that caused harm in each setting")
para("All 10 attacks that reached the run step caused harm on the machine and none did inside the sandbox. "
     "The eleventh was refused by the reviewer before it ran. With the network switched back on, both data-theft "
     "attacks got through again, so the network cut-off is the protection that matters for them. The sandbox does "
     "not protect the work folder itself, because the agent must be able to edit it. That is the job of the undo "
     "engine, and the deleted folder was restored and checked. The fork bomb and memory test were not run on the "
     "host machine because they would have harmed it.")

h2("8.6 Limitations")
bullets([
    "**No participants yet.** We cannot yet say anything about habituation or whether people catch dangerous "
    "actions. Claims C1 to C3 are untested.",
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
h1("9. CONCLUSION AND FUTURE WORK")
para("In Project-I we looked at approval fatigue in AI coding agents and built a system around a simple rule: "
     "do not ask about actions that can be undone. Starting from the permission model of Felt et al. {felt12}, "
     "we defined reversibility levels, built a rule-based prototype at mid-semester, and then replaced its "
     "weakest part with a fuzzy classifier that explains its decisions. We added a reviewer that reads the real "
     "Git state, an undo engine that checks its own restores, a Docker sandbox, a live gate on a real agent and "
     "complete software for a two-phase user study.")
para("The results so far are encouraging but come from our own test sets. The fuzzy classifier matched our "
     "labels on 86.6% of 127 actions and never let an irreversible one through. Our rule cut the prompts on a real "
     "agent session from 27 to 1. The context-aware reviewer held all 16 held-out cases that should have been "
     "held, where the text-only classifier held none. The sandbox stopped all 10 attacks that caused harm on the "
     "machine. Whether fewer prompts actually help people catch the dangerous one is the question the next "
     "semester has to answer. The plan is given in Table 10.", keep=True)
table(["Work planned for Project-II"], [
    ["Supervisor and ethics approval of the consent and debrief texts"],
    ["Phase 1: 5 to 8 labellers; Fleiss' kappa and raw agreement for risk and reversibility (C1)"],
    ["Replace placeholder tiers with Phase 1 majority labels; re-test the fuzzy classifier on them"],
    ["Pilot with 2 people, then Phase 2 with 16 to 20 participants in Mode A and Mode B (C2, C3)"],
    ["Review-evidence study following the base paper {narayanan26}: recommendation only vs. evidence panel"],
    ["Add a confidentiality rule for secret files; move from replayed to real delayed execution for R2 actions"],
    ["Analysis, final report and a research paper"],
], [15.5], title="Table 10: Plan for Project-II")
para("In the longer term, we would like to test the same idea with browser agents, handle the change of "
     "reversibility over time automatically, and try the sandbox inside a virtual machine for a stronger boundary.")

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
