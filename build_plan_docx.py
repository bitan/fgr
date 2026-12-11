"""Build FaceGate-Timetable.docx - tables-first 13-week development timetable.

Single source of truth for tasks/owners: facegate-tasks.csv
Run: python build_plan_docx.py
Output: FaceGate-Timetable.docx (same folder)
"""

import csv
import collections
import os

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

HERE = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(HERE, "facegate-tasks.csv")
OUT_PATH = os.path.join(HERE, "FaceGate-Timetable.docx")

NAVY = "1F3864"
ACCENT = "2E75B6"
ZEBRA = "EEF3F9"
BORDER = "B4C4DA"
MUTED = "595959"
WHITE = "FFFFFF"

BODY = 9.5
SMALL = 8.5

# --------------------------------------------------------------------------- #
# team
# --------------------------------------------------------------------------- #
TEAM_ORDER = ["Raeey", "Mohamed", "Bitaniya", "Awel", "Hamdi"]

ROLES = {
    "Raeey": (
        "Technical lead",
        "Vision pipeline and models; backend, security and data store; test automation; "
        "technical documentation; coordination",
        "Working pipeline, edge app v0, backend + audit log, v1.1 fixes",
    ),
    "Mohamed": (
        "Infrastructure and integration",
        "Gate hardware and deployment; offline sync; load and robustness tests; second gate",
        "Two gates installed and running, offline/load/robustness results",
    ),
    "Bitaniya": (
        "Data, ethics and enrolment",
        "Consent and dataset; enrolment tooling and gallery; usability testing",
        "Consent pack, gallery v1, enrolment tool, SUS and timing results",
    ),
    "Awel": (
        "Operations and stakeholders",
        "Requirements and stakeholder liaison; pilot operations; SOP and gatekeeper training",
        "Signed requirements, pilot run at gates 1 and 2, trained gatekeepers",
    ),
    "Hamdi": (
        "Measurement and analysis",
        "Evaluation metrics; dashboards; fairness and cost-benefit; final report",
        "Metric sheets, ROC/DET and fairness tables, cost-benefit, report",
    ),
}

# workstream: L = lead, S = support, - = not involved
WORKSTREAMS = [
    ("A. Requirements and stakeholders", {"Awel": "L", "Bitaniya": "S", "Raeey": "S"}),
    ("B. Data, consent and enrolment", {"Bitaniya": "L", "Awel": "S", "Raeey": "S"}),
    ("C. Vision pipeline and models", {"Raeey": "L", "Mohamed": "S"}),
    ("D. Gate hardware and infrastructure", {"Mohamed": "L", "Raeey": "S"}),
    ("E. Backend, security and data store", {"Raeey": "L", "Hamdi": "S"}),
    ("F. Test automation and load", {"Raeey": "L", "Mohamed": "S", "Hamdi": "S"}),
    ("G. Measurement and analysis", {"Hamdi": "L", "Bitaniya": "S", "Raeey": "S"}),
    ("H. Pilot operations, SOP and training", {"Awel": "L", "Mohamed": "S"}),
    ("I. Documentation and reporting", {"Raeey": "L", "Hamdi": "L", "Bitaniya": "S"}),
    ("J. Coordination and schedule", {"Raeey": "L", "Awel": "S"}),
]

OTHER_DUTIES = {
    "Raeey": "Owns the critical path: pipeline, thresholds, edge app, backend crypto, fixes. Reviewer for all technical artifacts.",
    "Mohamed": "Backup on edge app and backend deploy; if Raeey slips, Mohamed takes gate-2 deployment.",
    "Bitaniya": "Runs enrolment clinics weekly; keeps the consent register and gallery quality report current.",
    "Awel": "Single point of contact for gatekeepers and registrar; owns the pilot schedule.",
    "Hamdi": "Keeps the metrics CSV weekly; owns the results chapter and the fairness report.",
}

REVIEW_PARTNER = {
    "Raeey": "Mohamed",
    "Mohamed": "Raeey",
    "Bitaniya": "Hamdi",
    "Awel": "Bitaniya",
    "Hamdi": "Hamdi",
}


# --------------------------------------------------------------------------- #
# xml helpers
# --------------------------------------------------------------------------- #
def shade(cell, hex_fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tc_pr.append(shd)


def repeat_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    tr_pr.append(el)


def no_split(row):
    tr_pr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:cantSplit")
    el.set(qn("w:val"), "true")
    tr_pr.append(el)


def table_borders(table, color=BORDER, size=4):
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), str(size))
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color)
        borders.append(el)
    tbl_pr.append(borders)


def cell_margins(table, top=40, bottom=40, left=70, right=70):
    tbl_pr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for edge, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tbl_pr.append(mar)


TBLPR_ORDER = [
    "w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual",
    "w:tblStyleRowBandSize", "w:tblStyleColBandSize", "w:tblW", "w:jc",
    "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout",
    "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription",
]


def reorder_tbl_pr(tbl_pr):
    """Sort tblPr children into schema order so Word accepts the table."""
    children = list(tbl_pr)
    order = {qn(tag): i for i, tag in enumerate(TBLPR_ORDER)}
    for el in children:
        tbl_pr.remove(el)
    for el in sorted(children, key=lambda e: order.get(e.tag, len(TBLPR_ORDER))):
        tbl_pr.append(el)


def set_widths(table, widths):
    """Pin a table to exact column widths (fixed layout, not autofit)."""
    table.autofit = False
    for row in table.rows:
        for idx, width in enumerate(widths):
            row.cells[idx].width = Inches(width)

    tbl = table._tbl
    tbl_pr = tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)

    width_el = OxmlElement("w:tblW")
    width_el.set(qn("w:w"), str(int(sum(widths) * 1440)))
    width_el.set(qn("w:type"), "dxa")
    tbl_pr.append(width_el)

    grid = tbl.find(qn("w:tblGrid"))
    if grid is not None:
        for col, width in zip(grid.findall(qn("w:gridCol")), widths):
            col.set(qn("w:w"), str(int(width * 1440)))


def field(paragraph, instr):
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    code = OxmlElement("w:instrText")
    code.set(qn("xml:space"), "preserve")
    code.text = instr
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(code)
    run._r.append(end)
    return run


# --------------------------------------------------------------------------- #
# content helpers
# --------------------------------------------------------------------------- #
def write_cell(cell, text, bold=False, size=BODY, color=None, align=None):
    cell.text = ""
    lines = str(text).split("\n")
    for i, line in enumerate(lines):
        par = cell.paragraphs[0] if i == 0 else cell.add_paragraph()
        par.paragraph_format.space_before = Pt(0)
        par.paragraph_format.space_after = Pt(0)
        par.paragraph_format.line_spacing = 1.02
        if align is not None:
            par.alignment = align
        run = par.add_run(line)
        run.bold = bold
        run.font.size = Pt(size)
        if color:
            run.font.color.rgb = RGBColor.from_string(color)


def add_table(doc, headers, rows, widths, size=BODY, zebra=True, center=()):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    header = table.rows[0]
    for i, text in enumerate(headers):
        write_cell(
            header.cells[i], text, bold=True, size=size, color=WHITE,
            align=WD_ALIGN_PARAGRAPH.CENTER,
        )
        shade(header.cells[i], NAVY)
    repeat_header(header)

    for r_idx, values in enumerate(rows):
        row = table.add_row()
        no_split(row)
        for c_idx, value in enumerate(values):
            align = WD_ALIGN_PARAGRAPH.CENTER if c_idx in center else None
            write_cell(row.cells[c_idx], value, size=size, align=align)
            if zebra and r_idx % 2 == 1:
                shade(row.cells[c_idx], ZEBRA)

    set_widths(table, widths)
    table_borders(table)
    cell_margins(table)
    reorder_tbl_pr(table._tbl.tblPr)
    return table


def note_row(table, text, fill="E7EEF7"):
    row = table.add_row()
    merged = row.cells[0].merge(row.cells[-1])
    write_cell(merged, text, bold=True, size=SMALL, color=NAVY)
    shade(merged, fill)
    return row


def spacer(doc, points=8):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(0)
    par.paragraph_format.space_after = Pt(0)
    par.paragraph_format.line_spacing = 1
    par.add_run("").font.size = Pt(points)


def caption(doc, text):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(2)
    par.paragraph_format.space_after = Pt(8)
    run = par.add_run(text)
    run.italic = True
    run.font.size = Pt(8)
    run.font.color.rgb = RGBColor.from_string(MUTED)


def heading(doc, text, size=13, new_page=False):
    par = doc.add_paragraph()
    par.paragraph_format.page_break_before = new_page
    par.paragraph_format.space_before = Pt(14)
    par.paragraph_format.space_after = Pt(6)
    par.paragraph_format.keep_with_next = True
    run = par.add_run(text)
    run.bold = True
    run.font.size = Pt(size)
    run.font.color.rgb = RGBColor.from_string(NAVY)
    bottom = OxmlElement("w:pBdr")
    edge = OxmlElement("w:bottom")
    edge.set(qn("w:val"), "single")
    edge.set(qn("w:sz"), "6")
    edge.set(qn("w:space"), "2")
    edge.set(qn("w:color"), ACCENT)
    bottom.append(edge)
    par._p.get_or_add_pPr().append(bottom)
    return par


def landscape_section(doc):
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = Inches(11), Inches(8.5)
    sec.left_margin = sec.right_margin = Inches(0.7)
    sec.top_margin = sec.bottom_margin = Inches(0.65)
    return sec


def portrait_section(doc):
    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    sec.orientation = WD_ORIENT.PORTRAIT
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = Inches(0.8)
    sec.top_margin = sec.bottom_margin = Inches(0.75)
    return sec


# --------------------------------------------------------------------------- #
# task data
# --------------------------------------------------------------------------- #
def load_tasks():
    tasks = []
    with open(CSV_PATH, encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            owners = [o.strip() for o in row["Owner"].split("+") if o.strip()]
            unknown = [o for o in owners if o not in ROLES]
            if not owners or unknown:
                raise ValueError(f"bad owner in week {row['Week']}: {row['Owner']!r}")
            tasks.append(
                {
                    "week": int(row["Week"]),
                    "dates": row["Dates"],
                    "phase": row["Phase"],
                    "task": row["Task"],
                    "deliverable": row["Deliverable"],
                    "owners": owners,
                    "lead": owners[0],
                }
            )
    return tasks


def workload(tasks):
    leads = collections.Counter()
    total = collections.Counter()
    for t in tasks:
        leads[t["lead"]] += 1
        for owner in t["owners"]:
            total[owner] += 1
    return leads, total


# --------------------------------------------------------------------------- #
# document
# --------------------------------------------------------------------------- #
def build():
    tasks = load_tasks()
    leads, total = workload(tasks)

    doc = Document()
    base = doc.styles["Normal"]
    base.font.name = "Calibri"
    base.font.size = Pt(BODY)

    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = Inches(0.8)
    sec.top_margin = sec.bottom_margin = Inches(0.75)

    # ---------------- cover block ----------------
    eyebrow = doc.add_paragraph()
    eyebrow.paragraph_format.space_after = Pt(2)
    run = eyebrow.add_run("UNIVERSITY GATE IDENTITY VERIFICATION")
    run.bold = True
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor.from_string(ACCENT)
    run.font.all_caps = True

    title = doc.add_paragraph()
    title.paragraph_format.space_before = Pt(0)
    title.paragraph_format.space_after = Pt(4)
    run = title.add_run("FaceGate - 13-Week Development Timetable")
    run.bold = True
    run.font.size = Pt(22)
    run.font.color.rgb = RGBColor.from_string(NAVY)

    sub = doc.add_paragraph()
    sub.paragraph_format.space_after = Pt(2)
    run = sub.add_run("19 Oct 2026  \u2192  17 Jan 2027  |  requirements \u2192 prototype \u2192 test \u2192 evaluate \u2192 run back")
    run.font.size = Pt(11)
    run.font.color.rgb = RGBColor.from_string("404040")

    meta = doc.add_paragraph()
    meta.paragraph_format.space_after = Pt(10)
    run = meta.add_run(
        "Team of 5: Raeey (technical lead) \u00b7 Mohamed \u00b7 Bitaniya \u00b7 Awel \u00b7 Hamdi"
        "   \u00b7   Advisor: ____________   \u00b7   Draft v2"
    )
    run.font.size = Pt(8.5)
    run.font.color.rgb = RGBColor.from_string(MUTED)

    # ---------------- 1. at a glance ----------------
    heading(doc, "1.  Project at a glance")
    add_table(
        doc,
        ["Item", "Detail"],
        [
            ["Problem",
             "Students who leave the gate without their ID have no fast, trusted way to prove identity on return; "
             "each case becomes an argument with the gatekeeper."],
            ["v1 scope",
             "Face verification at 2 campus gates: capture \u2192 verify \u2192 show match card (photo, name, student ID) "
             "\u2192 log the decision. The gatekeeper stays the decision-maker."],
            ["Out of scope (v1)",
             "Auto-opening turnstiles, caf\u00e9 / office / library rollout, attendance grading, fingerprint, multi-campus. "
             "Parked as Phase 2."],
            ["Pilot size",
             "150\u2013300 consented students  \u00b7  gate 1 (weeks 6\u20139)  \u00b7  gate 2 shadow (week 12)."],
            ["Team (5 students)",
             "Raeey \u2013 technical lead (pipeline, models, backend, security, fixes)  \u00b7  "
             "Mohamed \u2013 infrastructure and deployment  \u00b7  "
             "Bitaniya \u2013 data, consent and enrolment  \u00b7  "
             "Awel \u2013 operations, stakeholders and training  \u00b7  "
             "Hamdi \u2013 measurement, analysis and report.  See section 2 for the assignment matrix."],
            ["Stack",
             "Python 3.11, OpenCV, ONNX Runtime, InsightFace (SCRFD detection + ArcFace embedding), FastAPI, "
             "SQLite at the gate / Postgres on the server, Docker, pytest."],
            ["Hardware per gate",
             "Intel N100 mini-PC or Raspberry Pi 5 (8 GB), 1080p fixed-focus camera, IR / LED lighting, UPS. "
             "~$200\u2013300 per gate."],
            ["Data rule",
             "Self-hosted only, no cloud face API. Consent + retention policy signed before the first capture."],
            ["Success test",
             "TAR \u2265 95% at FAR \u2264 0.1% on real gate conditions, < 1.5 s per verification, "
             "\u2264 5% print/screen spoof acceptance."],
        ],
        widths=[1.35, 5.55],
    )

    # ---------------- 2. team and assignments ----------------
    heading(doc, "2.  Team, roles and assignments", new_page=True)
    add_table(
        doc,
        ["Student", "Role", "Owns", "Main deliverable"],
        [[name, ROLES[name][0], ROLES[name][1], ROLES[name][2]] for name in TEAM_ORDER],
        widths=[0.8, 1.35, 2.9, 1.85],
        size=SMALL,
    )

    heading(doc, "2.1  Who leads which workstream", size=11.5)
    rows = []
    for workstream, who in WORKSTREAMS:
        rows.append([workstream] + [who.get(name, "\u2013") for name in TEAM_ORDER])
    matrix = add_table(
        doc,
        ["Workstream", "Raeey", "Mohamed", "Bitaniya", "Awel", "Hamdi"],
        rows,
        widths=[2.3, 0.92, 0.92, 0.92, 0.92, 0.92],
        size=SMALL,
        zebra=False,
        center=(1, 2, 3, 4, 5),
    )
    for r_idx, (_, who) in enumerate(WORKSTREAMS, start=1):
        for c_idx, name in enumerate(TEAM_ORDER, start=1):
            cell = matrix.rows[r_idx].cells[c_idx]
            if who.get(name) == "L":
                shade(cell, ACCENT)
                for par in cell.paragraphs:
                    for run in par.runs:
                        run.font.color.rgb = RGBColor.from_string(WHITE)
                        run.bold = True
            elif who.get(name) == "S":
                shade(cell, ZEBRA)
    caption(doc, "L = lead and accountable  \u00b7  S = support and reviewer  \u00b7  \u2013 = not involved. "
                 "Every lead has at least one named support, so no artifact depends on one person alone. "
                 "Technical workstreams (C, D, E, F) sit mostly with Raeey, as requested.")

    heading(doc, "2.2  Workload balance", size=11.5)
    roles_rows = []
    for name in TEAM_ORDER:
        roles_rows.append([
            name,
            str(leads[name]),
            str(total[name]),
            OTHER_DUTIES[name],
            REVIEW_PARTNER[name],
        ])
    balance = add_table(
        doc,
        ["Student", "Lead", "Total", "Additional duties / note", "Peer reviewer"],
        roles_rows,
        widths=[0.8, 0.5, 0.5, 3.85, 1.25],
        size=SMALL,
        center=(1, 2),
    )
    note_row(
        balance,
        f"Raeey leads {leads['Raeey']} of {len(tasks)} tasks and touches {total['Raeey']} "
        f"({round(100 * total['Raeey'] / len(tasks))}% of the plan) \u2014 intentional, since the technical work sits with him. "
        "Risk: single point of failure. Mitigation: Mohamed is his backup on edge app and deployment, "
        "Hamdi backs up test automation, and every technical artifact gets a named reviewer.",
    )

    # ---------------- 3. phase summary ----------------
    heading(doc, "3.  Phases, dates and exit gates", new_page=True)
    add_table(
        doc,
        ["#", "Phase", "Weeks", "Dates", "Goal", "Exit gate"],
        [
            ["1", "Requirements analysis", "1\u20132", "19 Oct \u2013 1 Nov",
             "Know the real gate problem and what \u201ccorrect\u201d means",
             "Requirements signed; consent pack approved; hardware ordered; 150+ students booked"],
            ["2", "Prototyping (models + kit)", "3\u20136", "2 \u2013 29 Nov",
             "Working pipeline on real gate hardware",
             "Gate 1 runs end-to-end under 1.5 s p95; M2 demo given"],
            ["3", "Testing", "7\u20138", "30 Nov \u2013 13 Dec",
             "Numbers, not opinions",
             "Full metric sheet: accuracy, fairness, spoof, load, security, usability"],
            ["3b", "Shadow pilot", "9", "14 \u2013 20 Dec",
             "Measure real behaviour, refuse nobody",
             "500+ real attempts logged; no unresolved P0 bug"],
            ["4", "Evaluation", "10", "21 \u2013 27 Dec",
             "Decide: ship, fix, or stop",
             "Evaluation report + signed go/no-go record"],
            ["5", "Run back (iterate)", "11\u201312", "28 Dec \u2013 10 Jan",
             "Fix the top failure modes, re-measure",
             "v1.1 meets targets; gate 2 shadowed; staff trained"],
            ["\u2013", "Buffer + handover", "13", "11 \u2013 17 Jan",
             "Absorb slippage, demo, submit",
             "Final demo, SOP signed, report delivered"],
        ],
        widths=[0.35, 1.55, 0.6, 1.15, 1.6, 1.65],
        size=SMALL,
        center=(0, 2),
    )

    # ---------------- 4. timeline (landscape) ----------------
    landscape_section(doc)
    heading(doc, "4.  Timeline: 13 weeks at a glance")

    weeks = list(range(1, 14))
    spans = [
        ("1. Requirements analysis", 1, 2, "Awel, Bitaniya, Raeey"),
        ("2. Prototyping", 3, 6, "Raeey, Mohamed"),
        ("3. Testing", 7, 8, "Hamdi, Raeey, Mohamed"),
        ("3b. Shadow pilot", 9, 9, "Awel, Bitaniya"),
        ("4. Evaluation", 10, 10, "Hamdi, Raeey"),
        ("5. Run back / iteration 2", 11, 12, "Raeey, Bitaniya, Mohamed"),
        ("Buffer + handover", 13, 13, "Raeey, Hamdi, Awel"),
    ]
    rows = []
    for label, start, end, who in spans:
        row = [label]
        for w in weeks:
            row.append("\u25a0" if start <= w <= end else "")
        rows.append(row)

    gantt = add_table(
        doc,
        ["Phase"] + [f"W{w}" for w in weeks],
        rows,
        widths=[2.5] + [0.5] * 13,
        size=SMALL,
        zebra=False,
        center=tuple(range(1, 14)),
    )
    for r_idx, (_, start, end, _who) in enumerate(spans, start=1):
        for w in weeks:
            if start <= w <= end:
                shade(gantt.rows[r_idx].cells[w], ACCENT)
                for par in gantt.rows[r_idx].cells[w].paragraphs:
                    for run in par.runs:
                        run.font.color.rgb = RGBColor.from_string(WHITE)

    mile_row = gantt.add_row()
    no_split(mile_row)
    write_cell(mile_row.cells[0], "Milestones", bold=True, size=SMALL)
    shade(mile_row.cells[0], "D9E2F3")
    marks = {2: "M1", 6: "M2", 9: "M3", 10: "M4", 11: "M5", 13: "M6"}
    for w in weeks:
        write_cell(
            mile_row.cells[w], marks.get(w, ""), bold=True, size=7,
            color=NAVY, align=WD_ALIGN_PARAGRAPH.CENTER,
        )
        shade(mile_row.cells[w], "D9E2F3")
    caption(doc, "Shaded cells = active weeks.  M = milestone gate (see table below).")

    heading(doc, "4.1  Milestone gates", size=11.5)
    add_table(
        doc,
        ["ID", "Week", "Milestone", "Accountable", "What must be true"],
        [
            ["M1", "2", "Requirements frozen", "Awel + Raeey",
             "Requirements v1.0 signed by advisor + security office; consent pack approved; hardware ordered; pilot cohort booked."],
            ["M2", "6", "Gate 1 prototype live", "Raeey + Mohamed",
             "End-to-end capture \u2192 decision at gate 1, p95 < 1.5 s, offline queue proven, demo given to advisor + 2 gatekeepers."],
            ["M3", "9", "Shadow pilot complete", "Awel + Hamdi",
             "500+ real no-ID attempts logged through the system; false accept / false reject / override counts recorded."],
            ["M4", "10", "Go / no-go", "Raeey + Hamdi",
             "Metrics compared with targets; cost-benefit and compliance reviewed; written decision to ship, iterate, or restrict."],
            ["M5", "11", "Iteration 2 done", "Raeey",
             "Top 3 failure modes fixed; regression suite re-run; anti-spoof re-tested; per-gate thresholds set."],
            ["M6", "13", "Handover", "Awel + Raeey",
             "Gatekeepers trained, SOP signed, runbook + model card delivered, final demo and report submitted."],
        ],
        widths=[0.42, 0.5, 1.55, 1.2, 5.63],
        size=SMALL,
        center=(0, 1),
    )

    # ---------------- 5. phase work plans (portrait) ----------------
    portrait_section(doc)
    heading(doc, "5.  Week-by-week work plan")

    phases = [
        ("Phase 1 \u2014 Requirements analysis  (weeks 1\u20132)", [
            ["1", "Awel\n+Bitaniya\n+Raeey", "Problem and stakeholders",
             "\u2013 Shadow the gate for 2 peak mornings; count no-ID cases per day and the minutes each argument takes. (Awel)\n"
             "\u2013 Interview head gatekeeper, 2\u20133 gatekeepers, registrar / student affairs, campus security, IT, 2 students who were stopped. (Awel, Bitaniya)\n"
             "\u2013 Map today's process, including the informal workarounds (those are the real requirements). (Awel)\n"
             "\u2013 Draft functional + non-functional requirements. (Raeey: non-functional)",
             "Baseline counts; current-process map; requirements v0.9"],
            ["2", "Raeey\n+Awel\n+Bitaniya\n+Mohamed", "Sign-off and data groundwork",
             "\u2013 Review with advisor + security office; freeze scope (new ideas \u2192 parking-lot.md). (Raeey, Awel)\n"
             "\u2013 Consent form + privacy notice in local language; retention and access rules. (Bitaniya)\n"
             "\u2013 Capture protocol (3\u20135 images per student, \u00b120\u00b0 yaw, with/without glasses, 1.2\u20131.5 m). (Bitaniya, Raeey)\n"
             "\u2013 Order hardware; recruit pilot cohort; book gate 1 + backup gate. (Mohamed orders, Awel books)",
             "Requirements v1.0 signed; consent pack; purchase order; 150+ students scheduled"],
        ], "Exit gate: requirements signed, consent pack approved, hardware ordered, cohort booked.  Owned by Awel + Raeey."),

        ("Phase 2 \u2014 Prototyping: models and the things needed  (weeks 3\u20136)", [
            ["3", "Raeey\n+Mohamed\n+Bitaniya", "Bench baseline",
             "\u2013 Build detect \u2192 align \u2192 embed \u2192 match pipeline on the laptop. (Raeey)\n"
             "\u2013 Compare SCRFD with ArcFace w600k_r50 vs buffalo_s / MobileFaceNet on your own data \u2014 not published numbers. (Raeey, Mohamed)\n"
             "\u2013 Enrol the first 40\u201360 students; build the gallery. (Bitaniya, Awel)\n"
             "\u2013 Capture a held-out test set incl. evening and glasses. (Bitaniya, Hamdi)",
             "Working baseline; model comparison table; gallery v1; test set v1"],
            ["4", "Raeey\n+Mohamed\n+Hamdi", "Thresholds, liveness, failure codes",
             "\u2013 Same-person vs impostor score distributions; operating point at TAR @ FAR = 1e-3; margin rule; minimum quality gate. (Raeey)\n"
             "\u2013 Passive liveness (MiniFASNet) against print, phone screen, replayed video. (Raeey, Mohamed)\n"
             "\u2013 Reason-code taxonomy: low_light, blur, occluded, ambiguous, spoof_suspect, not_enrolled. (Hamdi, Raeey)\n"
             "\u2013 Pick the edge model by latency-vs-accuracy trade-off. (Raeey)",
             "Threshold policy; liveness report v0; reason-code spec; model decision note"],
            ["5", "Raeey\n+Mohamed\n+Bitaniya\n+Hamdi", "Gate station and backend",
             "\u2013 Edge app: capture UI, 3-frame consensus, result card (photo, name, ID, confidence), Verified / Reject / Override. (Raeey, Mohamed)\n"
             "\u2013 FastAPI + SQLite (WAL), embeddings encrypted (AES-GCM, key in OS keystore), sync queue, append-only audit log. (Raeey)\n"
             "\u2013 Enrolment tool with quality check and dedupe. (Bitaniya, Raeey)\n"
             "\u2013 Dashboard skeleton: verifications, override reasons, failures by reason code. (Hamdi, Mohamed)",
             "Edge app v0; backend + audit log; enrolment tool v1; dashboard v0"],
            ["6", "Mohamed\n+Raeey\n+Awel", "Integrate at the gate",
             "\u2013 Mount camera + lighting at gate 1; measure face size, exposure, queue geometry, network and UPS behaviour. (Mohamed, Awel)\n"
             "\u2013 End-to-end timing; pull the cable for 1 h and confirm zero data loss + clean resync. (Raeey, Mohamed)\n"
             "\u2013 M2 demo to advisor and gatekeepers; collect complaints in writing. (Raeey, Awel)",
             "Gate 1 running; latency table; offline test result; M2 demo notes"],
        ], "Exit gate: one gate runs the full flow, latency and offline behaviour measured, demo done.  Owned by Raeey + Mohamed."),

        ("Phase 3 \u2014 Testing  (weeks 7\u20139)", [
            ["7", "Hamdi\n+Raeey\n+Mohamed", "Accuracy, fairness, spoof",
             "\u2013 TAR/FRR at fixed FAR; ROC + DET curves; EER. (Hamdi, Raeey)\n"
             "\u2013 Breakdown by condition: day / night, glasses, headwear or veil, mask, distance. (Hamdi)\n"
             "\u2013 Fairness: same metrics by gender, skin tone, glasses; report the spread, do not hide it. (Hamdi, Bitaniya)\n"
             "\u2013 Spoof: APCER / BPCER on the week-4 attack set plus 2 untuned attack types. (Raeey, Hamdi)\n"
             "\u2013 Robustness: blur, crowd, backlight, partial face. (Mohamed)",
             "Accuracy sheet; per-condition table; per-group table; anti-spoof results"],
            ["8", "Raeey\n+Mohamed\n+Bitaniya\n+Awel", "System, security, usability",
             "\u2013 Load: 2 / 5 / 10 concurrent verifications; class-change rush simulation; DB growth. (Mohamed, Raeey)\n"
             "\u2013 Security: API auth, encryption at rest (verify with a hex dump), no secrets in git, log redaction, audit tamper test. (Raeey)\n"
             "\u2013 Usability: 5 gatekeepers + 10 students unaided; time per person; mis-taps; SUS score. (Bitaniya, Awel)\n"
             "\u2013 Automate everything in pytest so week-11 changes are re-measured. (Raeey, Hamdi)",
             "Load results; security checklist; SUS + timing; regression suite"],
            ["9", "Awel\n+Bitaniya\n+Hamdi", "Shadow pilot at gate 1",
             "\u2013 System advises, gatekeeper decides. Nobody is refused because of the software. (Awel, Bitaniya)\n"
             "\u2013 Target 500+ real no-ID attempts; log false accepts, false rejects, overrides, time saved. (Hamdi, Bitaniya)\n"
             "\u2013 Raeey on call for hot fixes; this week is the only source of truth for real FAR/FRR \u2014 do not skip it.",
             "Shadow dataset; real-world metric sheet"],
        ], "Exit gate: metric sheet complete, shadow data collected, no unresolved P0 bug.  Owned by Awel + Hamdi."),

        ("Phase 4 \u2014 Evaluation  (week 10, 21\u201327 Dec)", [
            ["10", "Hamdi\n+Raeey\n+Bitaniya\n+Awel", "Evaluate and decide",
             "\u2013 Compare measured numbers with the targets in section 6. Report failures honestly. (Hamdi, Raeey)\n"
             "\u2013 Cost-benefit: minutes saved per 100 no-ID cases, gatekeeper workload, cost per gate, break-even. (Hamdi, Awel)\n"
             "\u2013 Compliance review: consent coverage, retention actually enforced, access log reviewed. (Bitaniya, Awel)\n"
             "\u2013 Go / no-go meeting: (a) enforce at gate 1, (b) one more iteration, (c) keep as gatekeeper aid only. (Raeey, Awel)",
             "Evaluation report; cost-benefit section; compliance sign-off; decision record"],
        ], "Exit gate: signed go/no-go decision with the evidence attached.  Owned by Hamdi + Raeey."),

        ("Phase 5 \u2014 Run back: iterate and harden  (weeks 11\u201313)", [
            ["11", "Raeey\n+Bitaniya\n+Hamdi", "Iteration 2 (run back)",
             "\u2013 Take the top 3 failure modes from the reason-code histogram and fix only those. (Raeey)\n"
             "\u2013 Top up enrolment where data was thin; re-enrol poor-quality templates. (Bitaniya, Awel)\n"
             "\u2013 Re-run the full regression suite and re-plot DET; re-test anti-spoof to prove nothing broke. (Raeey, Hamdi)\n"
             "\u2013 Per-gate thresholds; clearer \u201cambiguous \u2192 ask for ID\u201d path. (Raeey, Mohamed)",
             "v1.1 build; updated DET; updated APCER/BPCER; threshold config"],
            ["12", "Mohamed\n+Awel\n+Raeey", "Gate 2 and handover",
             "\u2013 Shadow at gate 2 (different lighting / geometry) for 2\u20133 days to prove generalisation. (Mohamed, Awel)\n"
             "\u2013 One-page gatekeeper SOP with pictures; 30-min hands-on training. (Awel, Bitaniya)\n"
             "\u2013 Runbook, backup/restore and key-rotation drill, incident log template. (Raeey, Mohamed)\n"
             "\u2013 Architecture doc, model card (data, limits, bias findings), API reference. (Raeey, Hamdi)",
             "2-gate evidence; trained staff; SOP + runbook; docs set"],
            ["13", "Raeey\n+Hamdi\n+Awel", "Buffer and demo",
             "\u2013 Reserved for slippage \u2014 there will be some (hardware, exam weeks, a lighting surprise). (Raeey)\n"
             "\u2013 Final demo with one gate still running in shadow so the numbers are live. (Raeey, Awel)\n"
             "\u2013 Report / defense submission. (Hamdi, Raeey)",
             "Final demo; submitted report"],
        ], "Exit gate: v1.1 meets targets, staff trained, documentation handed over.  Owned by Raeey + Awel."),
    ]

    for title_text, rows, exit_line in phases:
        heading(doc, title_text, size=11.5)
        table = add_table(
            doc,
            ["Wk", "Who", "Focus", "Key tasks (owner in brackets)", "Output"],
            rows,
            widths=[0.35, 0.75, 1.1, 2.95, 1.75],
            size=SMALL,
            center=(0,),
        )
        note_row(table, exit_line)
        spacer(doc, 4)

    # ---------------- 6. targets ----------------
    heading(doc, "6.  Targets used in evaluation (week 10)")
    add_table(
        doc,
        ["Metric", "Minimum", "Target", "How it is measured"],
        [
            ["TAR @ FAR = 0.1% (gate conditions)", "\u2265 90%", "\u2265 95%", "Held-out identities + shadow pilot data"],
            ["EER", "\u2264 5%", "\u2264 3%", "Score distributions, dev + held-out"],
            ["Latency capture \u2192 decision (p95)", "\u2264 3 s", "\u2264 1.5 s", "Gate hardware, 100 timed runs"],
            ["APCER (print / screen attacks)", "\u2264 10%", "\u2264 5%", "Attack set, untuned types included"],
            ["BPCER (genuine users rejected)", "\u2264 15%", "\u2264 10%", "Genuine attempts at the gate"],
            ["Enrolment success, first attempt", "95%", "\u2265 98%", "Enrolment station log"],
            ["Fairness spread across groups", "\u2264 6 pp", "\u2264 3 pp", "TAR by gender, skin tone, glasses"],
            ["Offline data loss in 1 h outage", "0", "0", "Cable-pull test + sync audit"],
            ["Gatekeeper override rate (real cases)", "\u2264 20%", "\u2264 10%", "Shadow pilot log"],
            ["Time saved per no-ID case", "1 min", "2 min", "Stopwatch vs week-1 baseline"],
        ],
        widths=[2.2, 0.85, 0.75, 3.1],
        size=SMALL,
        center=(1, 2),
    )

    # ---------------- 7. build list ----------------
    heading(doc, "7.  Build list: hardware and software")
    add_table(
        doc,
        ["Item", "Specification", "Qty", "Est. cost", "Owner"],
        [
            ["Edge compute", "Intel N100 mini-PC (recommended) or Raspberry Pi 5 (8 GB)", "3", "$150\u2013200 ea", "Mohamed"],
            ["Camera", "1080p USB or Pi Camera 3, fixed focus, 2 m mount, 1.2\u20131.5 m capture distance", "3", "$30\u201360 ea", "Mohamed"],
            ["Lighting", "IR illuminator or small LED panel \u2014 non-negotiable for the evening gate", "2", "$25\u201350", "Mohamed"],
            ["Mount + enclosure", "Bracket, weather cover, cable / conduit", "2 gates", "$60 total", "Mohamed"],
            ["Power", "UPS or 12 V backup per gate", "2", "$40\u201380 ea", "Mohamed"],
            ["Enrolment station", "Laptop + webcam + backdrop (borrow)", "1", "$0", "Bitaniya"],
            ["Models (open source)", "SCRFD detection, ArcFace w600k_r50 / buffalo_s embedding, MiniFASNet liveness, ONNX Runtime", "\u2013", "$0", "Raeey"],
            ["Backend + dashboard", "FastAPI, SQLite (gate) / Postgres (server), React or HTML+HTMX, Docker, pytest", "\u2013", "$0", "Raeey"],
        ],
        widths=[1.15, 3.6, 0.55, 0.8, 0.8],
        size=SMALL,
        center=(2, 3),
    )
    caption(doc, "No per-verification cost: everything runs on campus hardware, so student biometrics never leave the university.")

    # ---------------- 8. risks ----------------
    heading(doc, "8.  Risk register")
    add_table(
        doc,
        ["#", "Risk", "Impact", "Mitigation", "Owner", "When"],
        [
            ["1", "Raeey is on the critical path for most technical work", "One person's illness or exams stalls the plan", "Mohamed backs up edge app + deployment, Hamdi backs up test automation; every artifact gets a named reviewer", "Raeey", "Always"],
            ["2", "Hardware arrives late", "Kills the week-6 milestone", "Order in week 1; prototype on laptop + webcam meanwhile", "Mohamed", "W1"],
            ["3", "Gate lighting ruins accuracy", "High false reject at night", "Lighting kit, quality gate, per-gate threshold; measure in week 3 not week 12", "Raeey", "W3"],
            ["4", "Not enough consented students", "No credible test set", "Start consent week 1; over-recruit 20%; target 150 by week 4", "Bitaniya", "W1\u20134"],
            ["5", "Spoofing with a friend's photo", "Security failure", "Passive liveness + gatekeeper photo review + audit log; report APCER honestly", "Raeey", "W4, W7"],
            ["6", "Scope creep (caf\u00e9, offices, attendance)", "Misses the 3-month deadline", "Freeze scope week 2; new ideas go to parking-lot.md", "Awel", "W2"],
            ["7", "Team capacity around exams and holidays", "Slippage", "Light week 10, buffer week 13; shadow mode before enforcement", "Raeey", "Always"],
            ["8", "Privacy / legal objection", "Pilot blocked", "Consent + retention policy signed before first capture", "Bitaniya", "W2"],
            ["9", "Accuracy differs across groups", "Ethical and reputational harm", "Per-group metrics in week 7; never hide a large spread", "Hamdi", "W7"],
        ],
        widths=[0.3, 1.6, 1.3, 2.5, 0.65, 0.55],
        size=SMALL,
        center=(0, 4, 5),
    )

    # ---------------- 9. rhythm ----------------
    heading(doc, "9.  Operating rhythm")
    add_table(
        doc,
        ["When", "What", "Who", "Output"],
        [
            ["Mon 09:00 (30 min)", "Pick the week's 3 outcomes; check the phase exit gate", "Raeey chairs, all attend", "3 outcomes + owner"],
            ["Wed", "Build check: does it run on the actual gate hardware, or only on the laptop?", "Raeey + Mohamed", "Go / fix list"],
            ["Fri (15 min)", "Demo; commit the week's metrics CSV; log a 5-line status", "Rotating presenter", "Demo notes + log.md entry"],
            ["Each phase end", "One-page gate review signed by the advisor", "Phase owner presents", "Met / not met / deferred + why"],
            ["Rule", "A metric you did not measure is a metric you do not have", "Hamdi enforces", "No verbal estimates in week 10"],
        ],
        widths=[1.25, 3.05, 1.5, 1.1],
        size=SMALL,
    )

    # ---------------- 10. chapter mapping ----------------
    heading(doc, "10.  If this is an academic project: report chapters")
    add_table(
        doc,
        ["Weeks", "Report chapters", "Drafts by"],
        [
            ["1\u20132", "Introduction, problem statement, requirements, literature review", "Awel + Raeey"],
            ["3\u20136", "Methodology: pipeline, model choice, dataset, ethics", "Raeey + Bitaniya"],
            ["7\u20139", "Implementation and testing setup", "Hamdi + Raeey"],
            ["10", "Results, evaluation, discussion, limitations", "Hamdi"],
            ["11\u201313", "Conclusions, future work, appendices (consent forms, tables, code)", "Hamdi + Raeey"],
        ],
        widths=[0.8, 4.7, 1.4],
        size=SMALL,
        center=(0,),
    )

    # ---------------- 11. definition of done ----------------
    heading(doc, "11.  Definition of done for v1")
    add_table(
        doc,
        ["#", "Done means", "Signed off by"],
        [
            ["1", "Gates 1 and 2 verify in < 1.5 s p95, survive a network outage, and store all biometric data encrypted.", "Raeey"],
            ["2", "TAR \u2265 95% at FAR \u2264 0.1% on gate-condition data, with per-group numbers reported.", "Hamdi"],
            ["3", "APCER \u2264 5% on the attack set; the ID-card fallback always stays available.", "Raeey"],
            ["4", "Audit log complete, consent on file for every enrolled student, retention job tested.", "Bitaniya"],
            ["5", "Gatekeepers trained, SOP signed, runbook and model card delivered.", "Awel"],
            ["6", "Evaluation report with a go/no-go decision and a documented list of what to fix next.", "Hamdi + Raeey"],
        ],
        widths=[0.35, 5.35, 1.2],
        size=SMALL,
        center=(0,),
    )

    # ---------------- 12. assignments by student ----------------
    heading(doc, "12.  Assignments by student", new_page=True)
    caption(doc,
            "Same 49 tasks as the appendix, grouped per person. Wk* marks the task that person leads. "
            "\u201cWith\u201d lists co-owners, \u201csolo\u201d means sole owner.")

    for idx, name in enumerate(TEAM_ORDER, start=1):
        mine = [t for t in tasks if name in t["owners"]]
        heading(
            doc,
            f"12.{idx}  {name} \u2014 {ROLES[name][0]}   "
            f"({leads[name]} lead \u00b7 {total[name]} total)",
            size=11,
        )
        rows = []
        for t in sorted(mine, key=lambda x: x["week"]):
            wk = f"{t['week']}*" if t["lead"] == name else str(t["week"])
            others = [o for o in t["owners"] if o != name]
            rows.append([
                wk,
                t["phase"],
                t["task"],
                t["deliverable"],
                " + ".join(others) if others else "solo",
            ])
        add_table(
            doc,
            ["Wk", "Phase", "Task", "Output", "With"],
            rows,
            widths=[0.4, 0.85, 2.7, 1.85, 1.1],
            size=8.5,
            center=(0,),
        )
        spacer(doc, 4)

    # ---------------- 13. appendix: master schedule (landscape) ----------------
    landscape_section(doc)
    heading(doc, "13.  Appendix: master task schedule")

    rows = []
    for t in tasks:
        rows.append([
            t["week"], t["dates"], t["phase"], t["task"], t["deliverable"],
            " + ".join(t["owners"]), "\u2610",
        ])

    add_table(
        doc,
        ["Wk", "Dates", "Phase", "Task", "Deliverable", "Owner (lead first)", "Done"],
        rows,
        widths=[0.35, 1.0, 0.9, 3.2, 2.25, 1.2, 0.5],
        size=8,
        center=(0, 6),
    )
    caption(doc, f"{len(rows)} tasks \u2014 tick the last column as you go, or import facegate-tasks.csv into your tracker.")

    # ---------------- footer ----------------
    for section in [doc.sections[0]]:
        footer = section.footer
        par = footer.paragraphs[0]
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        par.paragraph_format.space_before = Pt(0)
        run = par.add_run("FaceGate \u00b7 13-week timetable \u00b7 page ")
        run.font.size = Pt(7.5)
        run.font.color.rgb = RGBColor.from_string(MUTED)
        r = field(par, "PAGE")
        r.font.size = Pt(7.5)
        r.font.color.rgb = RGBColor.from_string(MUTED)
        run = par.add_run(" of ")
        run.font.size = Pt(7.5)
        run.font.color.rgb = RGBColor.from_string(MUTED)
        r = field(par, "NUMPAGES")
        r.font.size = Pt(7.5)
        r.font.color.rgb = RGBColor.from_string(MUTED)

    props = doc.core_properties
    props.title = "FaceGate - 13-Week Development Timetable"
    props.subject = "Face recognition verification at university gates"
    props.author = "FaceGate project team (5 students)"
    props.category = "Project schedule"

    doc.save(OUT_PATH)
    return OUT_PATH


if __name__ == "__main__":
    path = build()
    print("wrote", path, os.path.getsize(path), "bytes")
