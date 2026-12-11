"""Build FaceGate-Complete-Guide.docx - the teaching document.

Everything in one place: the problem, how a face becomes 512 numbers, how the
model was trained, the code module by module, the database, the request paths,
the measurements, and the gaps. Run: python build_guide_docx.py
"""

import os

from PIL import Image

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from build_plan_docx import (
    ACCENT, MUTED, NAVY, add_table, caption, field, spacer,
)
from db.schema_check import summary, parse_schema

HERE = os.path.dirname(os.path.abspath(__file__))
FIG = os.path.join(HERE, "diagrams", "png")
OUT = os.path.join(HERE, "FaceGate-Complete-Guide.docx")

PAGE_W = 6.9
CODE_FILL = "F4F6F9"
CALL_FILL = "EDF3FB"
WARN_FILL = "FDF3E3"
GOOD_FILL = "EDF7EE"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def h1(doc, number, title, eyebrow=None):
    """Part heading: a full-width band, then the title."""
    par = doc.add_paragraph()
    par.paragraph_format.page_break_before = True
    par.paragraph_format.space_before = Pt(60)
    par.paragraph_format.space_after = Pt(2)
    run = par.add_run(eyebrow or "PART %s" % number)
    run.bold = True
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor.from_string(ACCENT)

    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(0)
    par.paragraph_format.space_after = Pt(10)
    run = par.add_run(title)
    run.bold = True
    run.font.size = Pt(22)
    run.font.color.rgb = RGBColor.from_string(NAVY)
    return par


def h2(doc, number, title, new_page=False):
    par = doc.add_paragraph()
    par.paragraph_format.page_break_before = new_page
    par.paragraph_format.space_before = Pt(16)
    par.paragraph_format.space_after = Pt(4)
    par.paragraph_format.keep_with_next = True
    run = par.add_run(("%s  %s" % (number, title)) if number else title)
    run.bold = True
    run.font.size = Pt(14)
    run.font.color.rgb = RGBColor.from_string(NAVY)
    bottom = OxmlElement("w:pBdr")
    edge = OxmlElement("w:bottom")
    edge.set(qn("w:val"), "single")
    edge.set(qn("w:sz"), "6")
    edge.set(qn("w:space"), "3")
    edge.set(qn("w:color"), ACCENT)
    bottom.append(edge)
    par._p.get_or_add_pPr().append(bottom)
    return par


def h3(doc, title):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(10)
    par.paragraph_format.space_after = Pt(3)
    par.paragraph_format.keep_with_next = True
    run = par.add_run(title)
    run.bold = True
    run.font.size = Pt(10.5)
    run.font.color.rgb = RGBColor.from_string(ACCENT)
    return par


CODE_INK = "1F4E79"


def rich(par, text, size, italic=False, color=None):
    """Add text to a paragraph, rendering `backticked` spans as inline code.

    The prose was written with backticks around identifiers; stripping them
    loses the distinction between 'the threshold column' and 'decision_policy',
    and leaving them prints markdown in a Word file. Odd segments become Consolas.
    """
    for i, chunk in enumerate(str(text).split("`")):
        if not chunk:
            continue
        run = par.add_run(chunk)
        run.italic = italic
        if i % 2 == 1:
            run.font.name = "Consolas"
            run.font.size = Pt(max(size - 0.9, 7.0))
            run.font.color.rgb = RGBColor.from_string(CODE_INK)
        else:
            run.font.size = Pt(size)
            if color:
                run.font.color.rgb = RGBColor.from_string(color)
    return par


def p(doc, text, size=9.8, space_after=6, italic=False, color=None, align=None):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(0)
    par.paragraph_format.space_after = Pt(space_after)
    par.paragraph_format.line_spacing = 1.12
    if align is not None:
        par.alignment = align
    rich(par, text, size, italic=italic, color=color)
    return par


def lead(doc, text):
    return p(doc, text, size=10.5, color="404040", space_after=8, italic=False)


def bullets(doc, items, size=9.6, space_after=2):
    for item in items:
        par = doc.add_paragraph(style="List Bullet")
        par.paragraph_format.space_before = Pt(0)
        par.paragraph_format.space_after = Pt(space_after)
        par.paragraph_format.line_spacing = 1.1
        rich(par, item, size)


def numbered(doc, items, size=9.6):
    for item in items:
        par = doc.add_paragraph(style="List Number")
        par.paragraph_format.space_before = Pt(0)
        par.paragraph_format.space_after = Pt(3)
        par.paragraph_format.line_spacing = 1.1
        rich(par, item, size)


def shade_paragraph(par, fill):
    pPr = par._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    pPr.append(shd)


def border(par, color=ACCENT, sz="18", side="left"):
    pPr = par._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    edge = OxmlElement("w:%s" % side)
    edge.set(qn("w:val"), "single")
    edge.set(qn("w:sz"), sz)
    edge.set(qn("w:space"), "6")
    edge.set(qn("w:color"), color)
    pBdr.append(edge)
    pPr.append(pBdr)


def callout(doc, label, text, fill=CALL_FILL, color=ACCENT):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(6)
    par.paragraph_format.space_after = Pt(8)
    par.paragraph_format.left_indent = Inches(0.08)
    par.paragraph_format.line_spacing = 1.1
    shade_paragraph(par, fill)
    border(par, color=color)
    run = par.add_run("%s  " % label)
    run.bold = True
    run.font.size = Pt(9.2)
    run.font.color.rgb = RGBColor.from_string(NAVY)
    rich(par, text, 9.2)
    return par


def why(doc, text):
    callout(doc, "Why this matters", text)


def trap(doc, text):
    callout(doc, "The trap", text, fill=WARN_FILL, color="C58B1B")


def measured(doc, text):
    callout(doc, "Measured", text, fill=GOOD_FILL, color="2E7D32")


def code(doc, text, title=None):
    if title:
        par = doc.add_paragraph()
        par.paragraph_format.space_before = Pt(4)
        par.paragraph_format.space_after = Pt(1)
        par.paragraph_format.keep_with_next = True
        run = par.add_run(title)
        run.italic = True
        run.font.size = Pt(8.2)
        run.font.color.rgb = RGBColor.from_string(MUTED)

    lines = text.strip("\n").split("\n")
    for i, line in enumerate(lines):
        par = doc.add_paragraph()
        par.paragraph_format.space_before = Pt(0)
        par.paragraph_format.space_after = Pt(0)
        par.paragraph_format.line_spacing = 1.0
        par.paragraph_format.left_indent = Inches(0.06)
        par.paragraph_format.keep_together = True
        shade_paragraph(par, CODE_FILL)
        run = par.add_run(line if line else " ")
        run.font.name = "Consolas"
        run.font.size = Pt(7.8)
        if line.strip().startswith("#"):
            run.font.color.rgb = RGBColor.from_string("5A6B7D")
    spacer(doc, 5)


def formula(doc, text, note=None):
    par = doc.add_paragraph()
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    par.paragraph_format.space_before = Pt(6)
    par.paragraph_format.space_after = Pt(2 if note else 8)
    run = par.add_run(text)
    run.font.name = "Cambria Math"
    run.italic = True
    run.font.size = Pt(11)
    run.font.color.rgb = RGBColor.from_string(NAVY)
    if note:
        par2 = doc.add_paragraph()
        par2.alignment = WD_ALIGN_PARAGRAPH.CENTER
        par2.paragraph_format.space_before = Pt(0)
        par2.paragraph_format.space_after = Pt(8)
        run = par2.add_run(note)
        run.italic = True
        run.font.size = Pt(8.2)
        run.font.color.rgb = RGBColor.from_string(MUTED)


def table(doc, headers, rows, widths, size=8.4, center=()):
    # Cells are plain text: backticks would print as markdown inside a table.
    clean = [tuple(str(cell).replace("`", "") for cell in row) for row in rows]
    return add_table(doc, headers, clean, widths, size=size, center=center)


def fig(doc, name, number, text, max_w=PAGE_W, max_h=3.6):
    path = os.path.join(FIG, name)
    w, h = Image.open(path).size
    width = max_w
    if width * h / w > max_h:
        width = max_h * w / h
    par = doc.add_paragraph()
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    par.paragraph_format.space_before = Pt(4)
    par.paragraph_format.space_after = Pt(0)
    par.paragraph_format.keep_with_next = True
    par.add_run().add_picture(path, width=Inches(width))
    caption(doc, "Figure %s - %s" % (number, text))


# --------------------------------------------------------------------------- #
# cover and orientation
# --------------------------------------------------------------------------- #
def part_cover(doc, stats):
    eyebrow = doc.add_paragraph()
    eyebrow.paragraph_format.space_after = Pt(2)
    run = eyebrow.add_run("UNIVERSITY GATE IDENTITY VERIFICATION")
    run.bold = True
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor.from_string(ACCENT)

    title = doc.add_paragraph()
    title.paragraph_format.space_after = Pt(2)
    run = title.add_run("FaceGate")
    run.bold = True
    run.font.size = Pt(30)
    run.font.color.rgb = RGBColor.from_string(NAVY)

    sub = doc.add_paragraph()
    sub.paragraph_format.space_after = Pt(10)
    run = sub.add_run("The complete engineering guide")
    run.font.size = Pt(15)
    run.font.color.rgb = RGBColor.from_string(ACCENT)

    lede = doc.add_paragraph()
    lede.paragraph_format.space_after = Pt(14)
    run = lede.add_run(
        "How a photograph of a face becomes 512 numbers, why those numbers can be "
        "compared, how the model was trained to produce them, and everything that had "
        "to be built around them so that a gate can open for the right person and stay "
        "shut for everyone else. Written to be read start to finish by someone who has "
        "not seen this system before."
    )
    run.font.size = Pt(10.5)
    run.font.color.rgb = RGBColor.from_string(MUTED)

    table(
        doc,
        ["Item", "Detail"],
        [("What this covers", "The recogniser, the training, the code, the database, the request paths, "
                              "the measurements, and the parts that are not finished"),
         ("Who it is for", "A new team member, an examiner, a reviewer, or the person who has to operate "
                            "or defend this system"),
         ("Assumed knowledge", "Comfort with variables and percentages. No machine learning, no SQL. "
                               "Appendix A supplies the rest of the mathematics"),
         ("The code it describes", "backend/ (FastAPI service), vision/ (detector, aligner, embedder), "
                                    "training/ (metrics and the Colab notebook), db/schema.sql"),
         ("Schema as documented", "%d tables, %d columns, %d foreign keys, %d indexes"
                                  % (stats["tables"], stats["columns"], stats["foreign_keys"],
                                     stats["indexes"])),
         ("Companion documents", "FaceGate-System-Design (architecture), FaceGate-Database-Design "
                                 "(DDL reference), FaceGate-Timetable (schedule)")],
        [1.45, 5.45],
        size=8.6,
    )

    spacer(doc, 10)
    note = doc.add_paragraph()
    note.paragraph_format.space_before = Pt(6)
    run = note.add_run(
        "Every number in this guide was measured on the machine that built it (12-core CPU, no GPU, "
        "onnxruntime 1.24) or comes from the file named beside it. Where something has not been "
        "verified, the text says so in the same breath as the claim."
    )
    run.italic = True
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor.from_string(MUTED)


def part_contents(doc):
    h2(doc, "", "Contents", new_page=True)
    p(doc, "Parts I to VIII are the argument; the four appendices are the reference material you "
            "come back to. Sections are numbered continuously, so 'see 17.3' is always unambiguous.")

    rows = [
        ("I", "Orientation", "1-3",
         "The problem, the system on one page, and the vocabulary needed for the rest"),
        ("II", "How a machine recognises a face", "4-10",
         "Pixels to detections to aligned crops to embeddings, the ArcFace training recipe, "
         "the learning curve, and the cost of one decision in milliseconds"),
        ("III", "The code", "11-21",
         "Every module that matters, what it does and why it is shaped that way"),
        ("IV", "The database", "22-29",
         "37 tables, normalisation from first principles, the vector index, the audit chain, "
         "consent and retention"),
        ("V", "The three paths through the system", "30-33",
         "Kiosk enrolment, batch enrolment with human review, and verification, traced request "
         "by request"),
        ("VI", "What we know and what we do not", "34-36",
         "The measurements, the threshold arithmetic, and an honest list of gaps"),
        ("VII", "People", "37-39",
         "Privacy, consent, fairness and the human in the loop"),
        ("VIII", "Where to go next", "40",
         "The work that would turn this into a system you can trust at a real gate"),
        ("A", "Mathematics you need", "A1-A6", "Vectors, cosine, softmax, cross-entropy, gradient descent, SVD"),
        ("B", "Exercises with answers", "B1-B10", "Check that the ideas landed"),
        ("C", "Command reference", "C1-C3", "Run it, test it, rebuild it"),
        ("D", "Glossary", "-", "The words, in the sense this system uses them"),
    ]
    table(doc, ["Part", "Title", "Sections", "What it covers"], rows, [0.5, 1.85, 0.75, 3.8], size=8.6)

    spacer(doc, 8)
    h3(doc, "Three ways to read this")
    p(doc, "If you have twenty minutes and a presentation to give, read section 2, the table in 7.4, "
            "and section 34. That is the system in miniature: what it does, what the numbers mean, "
            "and what we actually measured.")
    p(doc, "If you are joining the project, read Part II before Part III. The code makes sense only "
            "once you accept that an embedding is a point on a sphere and that 'similar' means 'same "
            "direction'. Twelve pages of Part II will save you a week of reading Python.")
    p(doc, "If you are reviewing or examining it, start at 34 and work backwards into whichever part "
            "explains a number you doubt. Every claim is traceable to a file, a test or a command.")


def part_one(doc):
    h1(doc, "I", "Orientation")
    lead(doc, "Three short sections to fix the problem, the shape of the solution, and the words. "
              "Nothing here is about neural networks yet.")

    # ------------------------------------------------------------------ 1
    h2(doc, "1", "The problem the system solves")
    p(doc, "A university has gates. Twenty thousand students, staff, contractors and visitors pass "
            "through them; the main gate alone sees forty thousand crossings on a lecture day. Each "
            "crossing is a small identity question - is this person a member of the university, and is "
            "this particular person allowed through this particular door - and each answer is currently "
            "given by a guard glancing at a laminated card.")
    p(doc, "That works when the queue is short and the guard knows the students. It fails in three "
            "ordinary ways: the card is left in a room and the student is locked out of their own "
            "campus; the card is lent to a friend, so the door opens for someone who is not a member; "
            "and the guard is asked to remember twenty thousand faces, which no one can do.")
    p(doc, "FaceGate replaces the glance with a measurement. A camera at the barrier captures a frame, "
            "the recogniser turns the face into a vector, the vector is compared against the enrolled "
            "population, and a decision is taken in a few hundred milliseconds - with the frame, the "
            "score and the reason recorded so that the decision can be explained later.")

    h3(doc, "1.1  The four jobs every system like this has to do")
    p(doc, "It is worth separating them, because they fail differently and they are built by different "
            "people:")
    table(
        doc,
        ["Job", "Question it answers", "What 'good' looks like"],
        [("Capture", "Is there a usable picture of one face?",
          "A sharp, evenly lit frame with the head roughly frontal, refused early and explained well when it is not"),
         ("Compare", "Whose face does this resemble, and by how much?",
          "The same person scores high, everyone else scores low, and the scores are stable across cameras and lighting"),
         ("Decide", "Given those scores and the policy, may this person pass?",
          "A short, exhaustive rule set that a reviewer can read in one sitting and that never silently admits"),
         ("Account", "Who went through, when, on what score, under which consent?",
          "An append-only record that a student can be shown and an auditor can trust")],
        [0.95, 2.2, 3.75],
        size=8.6,
    )
    p(doc, "Almost every failure in a deployed biometric system is a failure in one of these four, and "
            "the most common is the first: a system that recognises faces beautifully on studio portraits "
            "and refuses a student standing under a fluorescent light in a hurry. Section 13 is about that "
            "job, and it is the cheapest accuracy work in the whole project.")

    h3(doc, "1.2  Two ways to be wrong, and why they are not symmetric")
    p(doc, "A gate decision can be wrong in two directions, and they cost different things.")
    p(doc, "A false accept - letting in someone who is not a member - is a security failure. It is the "
            "reason the building has gates. A false reject - refusing a student who is a member - is an "
            "operational and human failure: a queue forms, the guard is asked to override, and the "
            "override path becomes the new normal, which quietly turns the gate into theatre.")
    p(doc, "The two are traded against each other by a single number, the threshold. Move it up and you "
            "buy security with refusals; move it down and you buy convenience with risk. Section 35 does "
            "the arithmetic for a real gate, and it is the most important calculation in this document, "
            "because it is the one a decision about deployment actually rests on.")
    why(doc, "A system with no explicit threshold still has one. It is whatever the default happened to "
             "be when the library was written. Making the number explicit, per site, with its own row in "
             "the database and its own audit trail, is the difference between a policy and an accident.")

    h3(doc, "1.3  What is deliberately not in scope")
    bullets(doc, [
        "Surveillance. Nothing here identifies people walking past a camera. A verification is started by "
        "a person standing at a barrier, and only that person's frame is analysed.",
        "Emotion, age or ethnicity estimation. The model outputs one vector and nothing else, and the "
        "database has no column for any inferred attribute.",
        "A ranking of students. Every decision is a comparison against the person's own enrolled template "
        "and the policy in force, not against a scoreboard.",
    ])

    # ------------------------------------------------------------------ 2
    h2(doc, "2", "The system on one page", new_page=True)
    p(doc, "Four moving parts: a camera, a recogniser, a service that owns the data and the rules, and a "
            "database. The interesting design decisions are about which part does what and what crosses "
            "the network.")

    fig(doc, "02-three-tier.png", 1, "The three tiers: capture at the edge, decisions in the service, "
                                      "identity and history in the database", PAGE_W, 4.2)

    h3(doc, "2.1  The two paths into the recogniser")
    p(doc, "There are two ways to get a face into this system, and the difference matters for privacy and "
            "for architecture.")
    table(
        doc,
        ["", "Embedding at the edge", "Frame sent to the server"],
        [("What crosses the network", "512 numbers (2 KB) per attempt", "A JPEG, 100-400 KB"),
         ("Where the model runs", "On the kiosk", "On the server"),
         ("Hardware", "A device with a GPU or a fast NPU", "A thin client; any camera plus a browser"),
         ("Privacy", "The image never leaves the gate", "The image is in transit and in server memory"),
         ("What the server can verify", "The score, not the pixels - the device is trusted", "Everything: quality, alignment, spoof cues"),
         ("Where it is used here", "`/v1/verify` (JSON, embedding in)", "`/v1/verify/frame`, `/v1/admin/.../photos`")],
        [1.45, 2.75, 2.7],
        size=8.4,
    )
    p(doc, "Both paths exist in the code and both reach the same pure decision function, which is what "
            "stops the two drifting apart. The production design leans on the first: an embedding is not a "
            "photograph, and not sending photographs is the single biggest privacy decision in the system. "
            "The second exists because a demo, a benchmark and a fallback kiosk cannot run a 288 MB model, "
            "and because a reviewer can only check the recogniser end to end if the frame endpoint exists.")

    h3(doc, "2.2  Shadow mode")
    p(doc, "`gate.mode` is either `shadow` or `enforce`, and the seeded main gate runs in shadow. In shadow "
            "mode every crossing is analysed and recorded, and the turnstile is opened by the card as "
            "before. Nobody is refused, and the operations team gets the one thing that cannot be obtained "
            "any other way: the real distribution of scores at that door, in that lighting, with that "
            "queue. Section 35 shows how those numbers turn into a threshold. A deployment that skips "
            "shadow mode is choosing its threshold by intuition and discovering its error rate in public.")

    h3(doc, "2.3  The stack, and why each piece is there")
    table(
        doc,
        ["Piece", "Choice", "Why this and not the obvious alternative"],
        [("Detector", "SCRFD 10GF", "Returns five landmarks with the box, so alignment needs no second model; small enough for a CPU at 480 px"),
         ("Recogniser", "ArcFace w600k_r50", "512-d embedding with a well-published accuracy baseline, and a training recipe that can be reproduced and fine-tuned"),
         ("Runtime", "onnxruntime, CPU", "The same artefact runs on the server, a laptop and a small edge board; no CUDA to install for a demo"),
         ("Service", "FastAPI", "Typed request models, dependency injection for auth, and a generated OpenAPI page a reviewer can click through"),
         ("Database", "PostgreSQL 16 + pgvector", "The vectors live beside the consent, the policy and the audit trail, so a decision and its justification commit together"),
         ("Vector index", "HNSW, cosine", "Sub-linear search over 20,000 templates on one machine, with no separate service to operate"),
         ("Console", "Plain HTML/CSS/JS", "No build step, no npm, one origin, and a cache policy you can read in one file")],
        [1.0, 1.55, 4.35],
        size=8.4,
    )
    trap(doc, "The stack is not the contribution. Swapping ArcFace for a newer model changes one file and no "
              "interface. What is specific to this system is the set of decisions that are hard to reverse: "
              "consent as a row that a template points at, a review queue instead of an automatic reject, a "
              "hash-chained audit log, and a quality gate that refuses before inference instead of apologising "
              "afterwards.")

    # ------------------------------------------------------------------ 3
    h2(doc, "3", "The vocabulary", new_page=True)
    p(doc, "These words are used precisely throughout, and several of them are used loosely in the "
            "popular writing about face recognition. The right-hand column is the definition this system "
            "actually implements.")
    table(
        doc,
        ["Term", "Meaning here"],
        [("Frame", "One image submitted for analysis. Bytes in, one decoded BGR array out."),
         ("Detection", "A bounding box plus five landmark points plus a confidence score, for one face in a frame."),
         ("Landmark", "A point on the face; this system uses the eyes, nose tip and two mouth corners."),
         ("Alignment", "Warping the detected face so those five points land where the model expects them, at 112x112."),
         ("Embedding", "The 512 numbers the recogniser outputs for one aligned face. Synonym for 'template' at rest."),
         ("Template", "An embedding as stored, with an id, a model version and a status. What the database holds."),
         ("Gallery", "The set of templates a probe is compared against. In PostgreSQL, the rows in `face_template`."),
         ("Probe", "The template of the person being verified right now."),
         ("Cosine similarity", "A number from -1 to 1 measuring the angle between two embeddings. 1 means identical direction."),
         ("Score", "The cosine similarity of the best match in a verification. What the threshold is applied to."),
         ("Threshold", "The minimum score at which a match counts as the same person. Here 0.42 by default, per policy row."),
         ("Margin", "Best score minus runner-up. If a second person is nearly as close, the answer is 'review', not 'allow'."),
         ("1:1 verification", "Is this person who they claim to be? Compares one probe against one template."),
         ("1:N identification", "Who is this? Compares one probe against the whole gallery. This system does 1:N and then checks the claim implicitly."),
         ("Open set", "The probe may belong to nobody enrolled. The honest setting for a campus gate, and the one accuracy numbers must be quoted in."),
         ("Closed set", "Every probe is assumed to be enrolled. Rank-1 accuracy in a closed set is always flattering."),
         ("FAR", "False accept rate: the fraction of impostor comparisons that score above the threshold."),
         ("FRR", "False reject rate: the fraction of genuine comparisons that score below it."),
         ("TAR@FAR", "True accept rate at a fixed false accept rate. The standard way to quote accuracy for a security system."),
         ("EER", "Equal error rate: the point where FAR and FRR are equal. A single-number summary, and a misleading one on its own."),
         ("PAD", "Presentation attack detection - spotting a photo, a screen or a mask. Not implemented in this build."),
         ("APCER / BPCER", "Attack accepted as genuine / genuine rejected, the two PAD error rates."),
         ("Liveness", "The score PAD produces. `null` here, which the policy treats as 'not measured', never as 'live'."),
         ("Enrolment", "Turning a person into a template, with consent, under a session and with quality evidence."),
         ("Review queue", "Rows in `enrolment_review`: batches a rule refused to decide, waiting for a registrar."),
         ("Shadow mode", "Gate records decisions but does not act on them. Used to collect real scores before enforcement."),
         ("3NF", "Third normal form: no repeating groups, no partial dependencies, no transitive dependencies.")],
        [1.55, 5.35],
        size=8.2,
    )
    why(doc, "The most expensive confusion in this field is between 1:1 and 1:N, and between open and "
             "closed set. A paper quoting 99.8% rank-1 on a closed set has told you nothing about whether "
             "the system can tell a student from a stranger. Everything in section 34 is quoted the honest "
             "way, and section 9.7 explains why.")


def part_two_a(doc):
    h1(doc, "II", "How a machine recognises a face")
    lead(doc, "This part is the core of the guide. It follows one frame from a camera through four "
              "transformations: bytes to an array, an array to boxes and landmarks, a box to a 112x112 "
              "crop, and a crop to 512 numbers that can be compared. Then it explains how the model that "
              "performs that last step was trained, how to read its learning curve, and what one decision "
              "costs in milliseconds.")

    # ------------------------------------------------------------------ 4
    h2(doc, "4", "Step 0: an image is numbers")
    p(doc, "Everything that follows depends on one idea that is easy to state and easy to lose sight of: "
            "a digital image is not a picture, it is a rectangular grid of numbers. A face recogniser is "
            "a sequence of arithmetic operations applied to that grid.")

    h3(doc, "4.1  Pixels, channels and arrays")
    p(doc, "A greyscale image is a two-dimensional array: height rows, width columns, and each entry is a "
            "brightness from 0 (black) to 255 (white). A colour image is three such arrays stacked, one "
            "per channel - red, green and blue - and we normally write the shape as (height, width, 3).")
    p(doc, "So the aligned face that this system feeds to its recogniser is a 112 x 112 x 3 array: twelve "
            "thousand five hundred and forty-four pixels, thirty-seven thousand six hundred and thirty-two "
            "individual byte values, each between 0 and 255. That is the entire input. When the model is "
            "described as having 'learned to recognise faces', what it has actually learned is a function "
            "from thirty-seven thousand six hundred and thirty-two numbers to five hundred and twelve.")
    table(
        doc,
        ["Stage", "What it holds", "Shape / size"],
        [("Bytes on the wire", "A JPEG or PNG as the camera produced it", "100-400 KB for a gate frame"),
         ("Decoded array", "Height x width x 3 bytes, after EXIF rotation", "up to 1600 x 1600 x 3, about 7.7 MB"),
         ("Aligned crop", "The face warped into the canonical frame", "112 x 112 x 3 = 37,632 bytes"),
         ("Model input blob", "The same pixels, float32, channel-first, scaled to [-1, 1]", "1 x 3 x 112 x 112 x 4 = 150,528 bytes"),
         ("Embedding", "The recogniser's output", "512 float32 = 2 KB"),
         ("Stored template", "The embedding plus identity, model version and status", "1 row in `face_template`")],
        [1.3, 3.6, 2.0],
        size=8.4,
    )
    p(doc, "Two conventions cause most of the confusion in this code, so they are worth naming now. "
            "OpenCV - which the vision package uses - stores channels in blue-green-red order, while PIL and "
            "most other libraries use red-green-blue. And every image library numbers pixels row-first, so "
            "a coordinate pair is written (x, y) but indexes an array as `array[y, x]`. A face box of "
            "(x1, y1, x2, y2) becomes `array[y1:y2, x1:x2]`.")

    h3(doc, "4.2  The exact preprocessing, and why each part of it is not optional")
    p(doc, "The recogniser was trained on inputs with a specific distribution. If the input at inference "
            "does not match, the model still runs and still produces 512 numbers - they are simply the "
            "wrong numbers, and the accuracy loss is silent. The preprocessing therefore has to match the "
            "training recipe exactly, which for ArcFace means three things:")
    code(doc, """
blob = cv2.dnn.blobFromImage(
    aligned_bgr,
    1.0 / 127.5,          # scale: divide every pixel by 127.5
    (112, 112),           # target size
    (127.5, 127.5, 127.5),# mean: subtract 127.5 from every channel
    swapRB=True,          # BGR (OpenCV) -> RGB (what the model saw in training)
)
""", "vision/arcface.py - ArcFaceEmbedder._blob")
    numbered(doc, [
        "Scale and mean together map a byte 0..255 onto -1.0..1.0. Zero becomes -1, 127.5 becomes 0, "
        "255 becomes +1. Centring on zero keeps the first layer's activations symmetric, which is how the "
        "network was trained.",
        "Channel swap, because the training pipeline used RGB and OpenCV decodes BGR. Getting this wrong "
        "produces a model that works but noticeably worse - a classic half-point-to-two-point accuracy bug.",
        "Channel-first layout (1 x 3 x 112 x 112), because convolution kernels in the ONNX graph expect "
        "channels as the second axis.",
    ])
    trap(doc, "Normalisation bugs do not raise errors. A model fed 0..255 instead of -1..1 still returns a "
              "512-d vector, still returns it in under a millisecond, and still matches the right person most "
              "of the time. It just matches everyone else slightly better too. This is why vision/tests "
              "asserts the blob statistics rather than only the output shape.")

    h3(doc, "4.3  Why 112 x 112")
    p(doc, "112 is not a property of faces; it is a property of this model's training recipe. ArcFace was "
            "trained on crops where those five landmarks sit at five fixed coordinates inside a 112-pixel "
            "square. Section 6 gives the coordinates. A different size would need a different model, and "
            "section 6 explains why scaling the template is the wrong way to get there.")
    p(doc, "112 is also a deliberate compromise. Larger crops carry more detail and measurably help with "
            "very large galleries; smaller ones are faster. At 112, a modern recognition model reaches "
            "accuracy far beyond what a gate needs, at roughly a tenth of the compute of a 224-pixel crop. "
            "For twenty thousand students at a barrier, that trade is obviously right.")

    # ------------------------------------------------------------------ 5
    h2(doc, "5", "Step 1: finding the face (SCRFD)", new_page=True)
    p(doc, "The recogniser does not look for faces. It looks at a 112 x 112 crop that has already been "
            "cut out for it. Everything before that crop is a separate model, and its job is to answer "
            "'where is the face, and where are the eyes'.")
    p(doc, "This system uses SCRFD - Sample and Computation Redistribution for Face Detection - in its "
            "10-gigabyte-FLOPs configuration, `det_10g.onnx`, 16.9 MB. SCRFD is a single-stage, "
            "anchor-based detector. It looks at the image once, at three different magnifications, and for "
            "every position at every magnification predicts whether there is a face there and how to "
            "adjust a reference box to fit it.")

    h3(doc, "5.1  Anchors and the three strides")
    p(doc, "An anchor is a reference box at a known position. The detector does not predict a box from "
            "nothing; it predicts a small correction to a box that is already there. The corrections are "
            "predicted on a coarse grid whose spacing is called the stride, and the network uses three "
            "grids: stride 8 (a prediction every 8 pixels), 16, and 32.")
    p(doc, "The arithmetic is worth doing once, because it explains both the shape of the model's output "
            "tensors and why a bigger input costs more than linearly:")
    table(
        doc,
        ["Stride", "Grid at 480 x 480", "Anchors (2 per cell)", "Finds faces of about"],
        [("8", "60 x 60", "7,200", "15-60 px"),
         ("16", "30 x 30", "1,800", "50-150 px"),
         ("32", "15 x 15", "450", "120 px and larger")],
        [0.8, 1.7, 1.8, 2.6],
        size=8.6,
        center=(0, 1, 2),
    )
    p(doc, "At a detection size of 480 there are therefore 9,450 candidate positions; at 640 there are "
            "16,800, which is why the config comment records that 480 measured the same box size as 640 on "
            "the sample set and was about 1.5 times faster. The default here is 480.")
    p(doc, "The graph returns nine tensors - three per stride - and they are not helpfully named. The "
            "decoder identifies them by shape instead of by name, which is what makes it survive a "
            "re-export from PyTorch with different tensor names:")
    code(doc, """
last dimension 1  -> per-anchor score            (N, 1)
last dimension 4  -> box distances from anchor   (N, 4)
last dimension 10 -> landmark distances          (N, 10)   # five (x, y) pairs
""", "vision/scrfd.py - decode()")

    h3(doc, "5.2  Decoding: distances become a box")
    p(doc, "The network predicts how far each edge of the box is from the anchor's centre, in units of the "
            "stride. Decoding multiplies by the stride and adds or subtracts from the anchor position:")
    code(doc, """
def distance2bbox(points, distances):
    # points: anchor centres, (N, 2).  distances: (N, 4) in stride units.
    x1 = points[:, 0] - distances[:, 0]     # left   = centre - offset
    y1 = points[:, 1] - distances[:, 1]     # top    = centre - offset
    x2 = points[:, 0] + distances[:, 2]     # right  = centre + offset
    y2 = points[:, 1] + distances[:, 3]     # bottom = centre + offset
    return np.stack([x1, y1, x2, y2], axis=-1)
""", "vision/scrfd.py")
    p(doc, "The same trick produces the landmarks: ten distances, decoded as five points. Because the "
            "detector predicts the box and the five landmark positions in one pass, the alignment step "
            "needs no second model. Two numbers are stored alongside every detection - the score (how "
            "confident the detector is) and the box area - and both are used later.")

    h3(doc, "5.3  Non-maximum suppression")
    p(doc, "A single face produces several overlapping detections, because two neighbouring anchors can "
            "both be right. Non-maximum suppression resolves this: sort by score, keep the best, delete "
            "everything that overlaps it too much, repeat. 'Too much' is measured by intersection over "
            "union - the area the two boxes share divided by the area they jointly cover - with a "
            "threshold of 0.4 here.")
    code(doc, """
def nms(boxes, scores, threshold=0.4):
    order = scores.argsort()[::-1]          # best score first
    keep = []
    while order.size > 0:
        best = int(order[0])
        keep.append(best)
        overlaps = iou(boxes[best], boxes[order[1:]])
        order = order[1:][overlaps <= threshold]   # drop the duplicates
    return keep
""")
    p(doc, "Finally the detections are sorted largest first. That ordering is a product decision, not a "
            "vision one: at a barrier the person in front of the lens is the subject, and the passer-by "
            "in the background is not. Section 14 shows what happens when two faces are the same size.")

    h3(doc, "5.4  Letterboxing, and the scale factor that must not be forgotten")
    p(doc, "The detector wants a square 480 x 480 input and the camera gives a 16:9 frame. Resizing "
            "without preserving aspect ratio would distort faces and change the very geometry the "
            "landmarks depend on, so the frame is scaled to fit and padded with black. That scaling means "
            "every coordinate coming out of the network is in the padded model's units, and has to be "
            "divided by `det_scale` to get back to original pixels. Forgetting this division is a subtle "
            "bug that only shows on non-square images.")
    why(doc, "The detector is the cheapest place to lose accuracy and the easiest place to notice it. If "
             "the five landmarks are a pixel or two off, the crop is slightly rotated or shifted, and the "
             "embedding degrades a little for every subsequent comparison - for that student, forever. "
             "That is why section 6 ends with a health check on the alignment itself rather than trusting "
             "the detector to have been right.")

    # ------------------------------------------------------------------ 6
    h2(doc, "6", "Step 2: alignment, the step everyone skips", new_page=True)
    p(doc, "Here is the single most common reason a model that scores 99% in a paper performs badly in a "
            "corridor. The recogniser expects the face in a specific position, at a specific scale, with a "
            "specific rotation. Getting that wrong is not a small error: the embedding is sensitive to "
            "translation and scale, and the reference points are part of the training recipe.")

    h3(doc, "6.1  The template")
    p(doc, "Five landmarks arrive from the detector in image coordinates. The model was trained on crops "
            "where those same five points sat at these fixed positions inside a 112 x 112 square:")
    table(
        doc,
        ["Landmark", "x", "y"],
        [("Left eye", "38.29", "51.70"),
         ("Right eye", "73.53", "51.50"),
         ("Nose tip", "56.03", "71.74"),
         ("Left mouth corner", "41.55", "92.37"),
         ("Right mouth corner", "70.73", "92.20")],
        [2.4, 1.4, 1.4],
        size=8.6,
        center=(1, 2),
    )
    p(doc, "These numbers are not arbitrary. They are the average face of the training set, and every "
            "crop the model ever learned from put its five landmarks in these positions. Reproducing them "
            "is what makes two photos from two different phones comparable.")

    h3(doc, "6.2  What the warp actually computes")
    p(doc, "Alignment finds the similarity transform that maps the five detected points onto the five "
            "template points. 'Similarity' is precise: the transform may rotate, scale uniformly and "
            "translate, but it may not stretch or shear. Four degrees of freedom in total - an angle, a "
            "scale, and an x and y offset - fitted to ten numbers, so the system is over-determined and a "
            "little noise is averaged out rather than believed.")
    p(doc, "The implementation tries OpenCV's partial affine estimator first, using LMEDS, a robust method "
            "that tolerates one badly placed landmark. If that fails - which happens when the five points "
            "are nearly collinear, as in a hard profile shot - it falls back to a hand-written Umeyama "
            "estimate, which is the closed-form solution to the same problem:")
    code(doc, """
def estimate_similarity(src, dst):
    # Robust first: one wrong landmark does not drag the whole crop.
    matrix, _ = cv2.estimateAffinePartial2D(src, dst, method=cv2.LMEDS)
    if matrix is None or not np.all(np.isfinite(matrix)):
        matrix = umeyama(src, dst)     # closed form, cannot fail, less robust
    return matrix
""", "vision/align.py")
    p(doc, "Umeyama is worth understanding because it is the same computation used all over computer "
            "vision. Centre both point sets on their own mean, so translation disappears from the problem. "
            "Compute the covariance between them. A singular value decomposition of that covariance gives "
            "the best rotation - the U and V matrices are the frames in which the two clouds line up - and "
            "the ratio of the singular values gives the scale. The sign correction on the last singular "
            "value is what prevents a reflection, because a mirrored face must never be produced.")
    p(doc, "The result is a 2 x 3 matrix, applied by `cv2.warpAffine` to produce the 112 x 112 crop. "
            "Border pixels that fall outside the original frame are filled black, which is what the "
            "training crops looked like too.")

    h3(doc, "6.3  The health check")
    p(doc, "After the warp, the five landmarks should land back on the template positions. The mean "
            "distance between where they land and where they should be is reported as "
            "`landmark_error_px` on every analysis. A value over a couple of pixels means the crop is not "
            "the frame the model was trained on: the face was too close to the border, the detector found "
            "the wrong five points, or the image was distorted on the way in.")
    measured(doc, "On the test frame, the aligned crop lands its landmarks within a fraction of a pixel of "
                  "the template. On a deliberately rotated and twice-recompressed copy of the same face, the "
                  "embedding still matches the original at cosine 0.984 - that is alignment doing its job, "
                  "because the re-shot had different pixels but the same geometry.")
    why(doc, "A recogniser cannot tell you that its input was wrong. It has no notion of 'a face'; it has a "
             "function from pixels to numbers, and it applies that function to whatever it is given, "
             "including a misaligned crop. Every quality signal in this system exists because the model "
             "cannot report its own bad inputs.")

    # ------------------------------------------------------------------ 7
    h2(doc, "7", "Step 3: the embedding", new_page=True)
    p(doc, "This is the idea the whole system rests on, and it is genuinely elegant. The recogniser takes "
            "a 112 x 112 crop and returns 512 numbers. Nothing in those numbers has a name. There is no "
            "column for 'nose width'. What makes them useful is a property that was engineered during "
            "training, not a property of any individual number: two crops of the same person produce "
            "vectors pointing in almost the same direction, and two crops of different people do not.")

    h3(doc, "7.1  A point on a sphere")
    p(doc, "512 numbers is a coordinate in 512-dimensional space. That is impossible to picture, but the "
            "geometry works exactly as it does in two or three dimensions, so start there.")
    p(doc, "The length of the vector is its norm. This system divides every embedding by its norm, so "
            "every stored vector has length exactly 1. Geometrically that means every embedding sits on the "
            "surface of a sphere of radius 1 in 512 dimensions - the unit hypersphere. Position on that "
            "sphere is identity; distance along the surface is dissimilarity.")
    formula(doc, "cos(a, b) = (a . b) / (|a| |b|)",
            "With both vectors normalised the denominator is 1, so the cosine is just the dot product.")
    p(doc, "The cosine of the angle between two vectors is 1 when they point the same way, 0 when they are "
            "perpendicular, and -1 when they are opposite. Because the ARCFACE head is trained on exactly "
            "this quantity, it is the natural measure of identity, and it is what the threshold is applied "
            "to.")

    h3(doc, "7.2  Worked by hand")
    p(doc, "Two dimensions, to fix the arithmetic. Let a = (1, 0) and b = (0.6, 0.8). The dot product is "
            "1 x 0.6 + 0 x 0.8 = 0.6. Both vectors have length 1 (because 0.6^2 + 0.8^2 = 1), so the cosine "
            "is 0.6 and the angle is arccos(0.6), about 53 degrees.")
    p(doc, "Three dimensions, with b = (0.6, 0.8, 0): the cosine against (1, 0, 0) is still 0.6, because "
            "the third coordinate is zero and contributes nothing. Now add a third vector c = (0, 1, 0), "
            "perpendicular to a: the cosine of a and c is 0, the angle is 90 degrees, and they are as "
            "different as two unit vectors can be without being opposites.")
    p(doc, "In 512 dimensions the arithmetic is identical - 512 multiplications added up, divided by two "
            "lengths. What changes is the geometry of the population: random vectors in high dimensions are "
            "almost always nearly perpendicular, so a cosine of 0.05 is what a stranger looks like, not a "
            "cosine of 0.5. That single fact is why the numbers in the next table look small.")

    h3(doc, "7.3  Why normalise, and why cosine rather than distance")
    p(doc, "For unit vectors there is an exact relationship between cosine and Euclidean distance:")
    formula(doc, "|a - b|^2 = 2 - 2 cos(a, b)",
            "So ranking by cosine and ranking by straight-line distance give identical answers, and only the "
            "scale of the numbers differs.")
    p(doc, "Normalising matters for a different reason: without it, a vector's length is an uninterpreted "
            "extra degree of freedom that the model may use for something (brightness, contrast, image "
            "quality) that has nothing to do with identity. Fixing the length to 1 removes that freedom and "
            "makes the comparison purely about direction. It also makes the database index simpler: "
            "pgvector's cosine operator is only guaranteed to mean 'cosine' on normalised vectors, and the "
            "stored template is compared with the `<=>` operator in section 25.")

    h3(doc, "7.4  What the numbers mean in practice")
    table(
        doc,
        ["Cosine", "Angle", "What it usually means"],
        [("1.000", "0 degrees", "The same image twice. Two people's batches matching at 1.00 means the same photograph was uploaded twice."),
         ("0.99", "8 degrees", "The same face re-shot: rotated, recompressed, relit. Measured here at 0.984."),
         ("0.9-0.98", "8-25 degrees", "Same person, different session, good conditions. Typical of a working gallery."),
         ("0.6-0.9", "25-53 degrees", "Same person in hard conditions (side light, years apart) - or a sibling, or a lookalike."),
         ("0.4-0.6", "53-66 degrees", "The decision boundary. Here 0.42 is the threshold and 0.50 flags a batch for review."),
         ("0.0-0.3", "66-90 degrees", "Different people. Random pairs of faces sit around 0 in 512 dimensions.")],
        [0.85, 0.95, 5.1],
        size=8.4,
        center=(0, 1),
    )
    p(doc, "These bands are what the measurements in this repository support, not a law of nature. They "
            "shift with the model, the population and the camera. A campus with many siblings will produce "
            "a tail of genuine scores in the 0.5s and a tail of impostor scores near 0.6 - which is exactly "
            "the reason for the margin rule in section 15 and the review queue in section 31.")

    h3(doc, "7.5  The 0.707 trap")
    p(doc, "This is the reason `robust_template()` compares photos to a medoid instead of to their average, "
            "and it is worth doing the arithmetic once because the result is surprising.")
    p(doc, "Suppose a batch contains two different people, and to keep the algebra clean suppose their "
            "embeddings are perpendicular unit vectors a and b, so the cosine between them is 0. The "
            "centroid is (a + b) / 2. Its length is the square root of ((1/2)^2 + (1/2)^2) = 1/root-2, so "
            "normalising gives (a + b)/root-2. Now compare that centroid to a:")
    formula(doc, "cos(centroid, a) = 1 / root-2 = 0.707",
            "The centroid of two strangers is 0.707 similar to each of them - far above the 0.42 decision threshold.")
    p(doc, "So a template built from the average of two people would pass every threshold check and match "
            "neither of them reliably, because at the gate one of the two contributes only half of the "
            "vector. Worse, a check that says 'all photos agree with the template at above 0.5' would pass "
            "for a batch containing two people. Measuring against the medoid - one real photo, the one most "
            "similar to all the others - makes the imposter group score near 0 against it, which is what "
            "makes the outlier test in section 16 work at all.")
    why(doc, "Averages are only meaningful inside a cluster. Averaging across clusters produces a point that "
             "belongs to none of them, and the arithmetic above is why that failure is invisible: the "
             "average looks like a good match to everybody.")

    h3(doc, "7.6  What one embedding costs to keep")
    p(doc, "A float32 is four bytes, so one embedding is 2,048 bytes, and one student's record is that "
            "plus a few hundred bytes of identifiers and status. Twenty thousand students therefore hold "
            "about 41 MB of vectors in total - less than a single photograph from a modern phone camera. The "
            "storage arithmetic in section 28 is the reason the design spends its care on images and consent "
            "records rather than on the templates.")


    # ------------------------------------------------------------------ 8
    h2(doc, "8", "How the model learned to make those numbers mean identity", new_page=True)
    p(doc, "Nobody designed the 512 numbers to encode a face. They are the by-product of a training "
            "procedure that rewards the network for one specific thing: telling apart the identities in "
            "its training set. Understanding that procedure is what makes the rest of the system "
            "understandable, including why the threshold exists and why fine-tuning is even possible.")

    h3(doc, "8.1  The trick: train a classifier, throw the classifier away")
    p(doc, "ArcFace is trained as a classification problem. Take a dataset of faces labelled with "
            "identities - WebFace600K, the dataset behind this model, has around six hundred thousand of "
            "them. Build a network that maps a 112 x 112 crop to 512 numbers, and put a final layer on top "
            "that maps those 512 numbers to one score per identity. Train the pair of them with "
            "cross-entropy, which penalises the network when the correct identity does not get the highest "
            "score.")
    p(doc, "Then throw the final layer away. What remains is the 512-number function, and the claim - "
            "which is the empirical heart of deep metric learning - is that in getting good at "
            "classification, the network was forced to build an internal representation in which "
            "identities are separable. That representation is the embedding.")

    h3(doc, "8.2  Why plain softmax is not enough")
    p(doc, "Ordinary softmax has a weakness that matters here. It only requires the correct class to be "
            "marginally ahead of the others; it does not require any particular separation. A network can "
            "score 99% on a hundred thousand identities while leaving the class clusters close together, "
            "because a slightly-larger dot product is enough to win. Close clusters are exactly what a "
            "1:N search cannot tolerate: with twenty thousand templates, the runner-up being nearly as "
            "good as the winner is the normal failure, not the exception.")

    h3(doc, "8.3  The additive angular margin")
    p(doc, "ArcFace changes the logit. With normalised weights and normalised features, the score for "
            "class y is s times the cosine of the angle between the feature and the class centre. ArcFace "
            "adds a constant to that angle, but only for the correct class:")
    formula(doc, "L = -log( e^(s cos(&theta;_y + m)) / ( e^(s cos(&theta;_y + m)) + &Sigma;_(j&ne;y) e^(s cos &theta;_j) ) )",
            "One class gets its angle increased by m before the exponential; the others are untouched.")
    p(doc, "The consequence is geometric. To achieve the same probability as before, the network must "
            "make the true class' angle smaller by m - it must push the feature further towards its own "
            "class centre. Since the penalty scales with angle, the result is a geodesic margin between "
            "every pair of classes on the sphere. Training with m = 0.5 radians asks for a gap of about "
            "28.6 degrees, which is precisely the separation the cosine table in 7.4 reflects.")
    table(
        doc,
        ["Symbol", "Value here", "What it does"],
        [("s", "64.0", "Scale on the logits. Large s makes the softmax sharp, so the margin actually bites; too large and training diverges."),
         ("m", "0.50 rad", "The angular penalty on the correct class, about 28.6 degrees. Larger m gives tighter clusters and slower, less stable training."),
         ("512", "embedding width", "The size of the vector. Wider holds more identities apart; narrower is cheaper to store and search.")],
        [0.7, 1.15, 5.05],
        size=8.6,
        center=(0, 1),
    )
    why(doc, "This is the sentence to remember: the model was not trained to output a description of a "
             "face, it was trained to output a coordinate whose geometry - specifically its angle to other "
             "coordinates - encodes identity. Every threshold and every distance in this system is "
             "meaningful only because of that training objective.")

    h3(doc, "8.4  The network itself")
    p(doc, "The backbone is a ResNet-50: fifty layers of convolutions with residual connections, ending "
            "in a global pooling layer and a 512-unit embedding projection. The file is 174,383,860 bytes, "
            "and because these weights are float32, that is about 43.6 million parameters - divide by four "
            "to get the count, which is a useful habit when reading model sizes.")
    table(
        doc,
        ["Artefact", "File", "Size", "Role"],
        [("Detector", "det_10g.onnx", "16.9 MB", "SCRFD 10GF; boxes, five landmarks, confidence"),
         ("Recogniser", "w600k_r50.onnx", "174.4 MB", "ArcFace ResNet-50, 512-d output, trained on WebFace600K"),
         ("Pack", "buffalo_l.zip", "288 MB", "The InsightFace bundle both files come from, plus optional extras")],
        [1.15, 1.45, 0.9, 3.4],
        size=8.6,
        center=(1, 2),
    )
    p(doc, "The licence matters and is recorded rather than assumed: the InsightFace model pack is "
            "released for non-commercial research. A university deploying this commercially - or selling "
            "it - would need a different licence or a model trained in-house, and the `model_version` table "
            "has a `licence` column precisely so that fact cannot be lost. Section 40 picks this up.")

    h3(doc, "8.5  What was trained here, and what was reused")
    p(doc, "An honest division, because it is easy to read this document and imagine a model was trained "
            "for this project. It was not.")
    table(
        doc,
        ["Component", "Origin", "Status in this repository"],
        [("Detector (SCRFD)", "InsightFace, pretrained", "Used as published; verified on real weights"),
         ("Recogniser (ArcFace)", "InsightFace, pretrained on WebFace600K", "Used as published; verified on real weights"),
         ("Quality gate", "Written here", "Unit tested; thresholds not yet calibrated on a real dataset"),
         ("Decision policy", "Written here", "Fully unit tested"),
         ("Adaptation (adapter / fine-tune)", "Written here, as a notebook", "Code compiles; not yet run on a GPU or on campus data")],
        [1.7, 2.25, 2.95],
        size=8.4,
    )
    p(doc, "The asterisks are the two places where the project is design plus code rather than measured "
            "result. Section 34 gathers them in one list.")

    # ------------------------------------------------------------------ 9
    h2(doc, "9", "The learning curve", new_page=True)
    p(doc, "'Learning' in a neural network is a loop of arithmetic that changes numbers until a number "
            "called the loss gets small. The curve of that loss against time is the learning curve, and "
            "reading it correctly is the difference between knowing whether a training run worked and "
            "hoping it did.")

    h3(doc, "9.1  What one step of training is")
    p(doc, "The network has millions of parameters - the weights in `w600k_r50.onnx` are exactly that. "
            "Training computes, for a batch of images, how wrong the current parameters are (the loss), and "
            "then nudges every parameter in the direction that reduces it (the gradient). The size of the "
            "nudge is the learning rate.")
    formula(doc, "&theta;  <-  &theta;  -  &eta;  &nabla;L(&theta;)",
            "Parameters move opposite to the gradient. That is the whole algorithm; everything else is bookkeeping.")
    p(doc, "A one-dimensional example to make it concrete. Take f(x) = x squared, and start at x = 3. The "
            "derivative is 2x, so at x = 3 the gradient is 6, and the function is rising steeply. With a "
            "learning rate of 0.1 the update is x = 3 - 0.1 x 6 = 2.4. Repeat: 2.4 minus 0.48 is 1.92, then "
            "1.536, and the sequence walks towards the minimum at 0, taking smaller and smaller steps "
            "because the gradient shrinks. Set the learning rate to 1.0 instead and the first step lands on "
            "-3, then +3 again: the loss oscillates and never converges. That failure mode - too large a "
            "step - is exactly what a spiky loss curve means in a real run.")
    table(
        doc,
        ["Word", "Meaning"],
        [("Batch", "The number of samples averaged into one gradient step. Here 256."),
         ("Epoch", "One pass over the whole training set. Here 40."),
         ("Learning rate", "Step size. Here AdamW at 1e-3, decayed on a cosine schedule to zero."),
         ("Weight decay", "A small pull towards small weights, which discourages memorising. Here 5e-4."),
         ("Schedule", "Cosine annealing: the learning rate follows half a cosine from 1e-3 down to 0, so late epochs fine-tune rather than jump."),
         ("Overfitting", "The training loss keeps falling while the validation metric stops improving: the model is memorising."),
         ("Convergence", "The loss has flattened and further epochs buy nothing measurable.")],
        [1.1, 5.8],
        size=8.4,
    )

    h3(doc, "9.2  Reading a loss curve")
    p(doc, "The shape of the curve diagnoses the run. These are the four cases worth recognising, and what "
            "each one tells you to change:")
    table(
        doc,
        ["What the curve does", "Diagnosis", "What to change"],
        [("Falls fast for a few epochs, then slowly, with validation tracking it", "Healthy", "Nothing. Stop when validation flattens"),
         ("Training loss keeps falling, validation flattens or rises", "Overfitting", "More data per identity, stronger weight decay, or fewer parameters"),
         ("Both stay high and flat", "Underfitting or a bug", "More capacity, higher learning rate, or check the labels and preprocessing"),
         ("Spikes, oscillates, or becomes NaN", "Learning rate too high", "Lower it by 10x, or add gradient clipping"),
         ("Falls extremely slowly from the very first epoch", "Learning rate too low", "Raise it; the first epoch should lose visibly"),
         ("Starts at ln(number of classes) and barely moves", "The classifier is learning nothing", "Check the input normalisation and the label pipeline first")],
        [2.35, 1.55, 3.0],
        size=8.2,
    )
    p(doc, "That last row is worth explaining, because it is the most common silent failure. At "
            "initialisation the network knows nothing, so it spreads its probability evenly over the C "
            "classes and the cross-entropy is ln(C). For 500 identities that is 6.21. If the first printed "
            "loss is 6.21 and the fortieth is 6.15, the model has learned almost nothing no matter how good "
            "the accuracy number at the end looks - which usually means the preprocessing or the labels are "
            "wrong, not that the model is too small.")

    h3(doc, "9.3  The run this project specifies")
    p(doc, "`training/build_notebook.py` generates a Colab notebook that adapts the pretrained recogniser "
            "to a campus dataset. Its configuration is the training recipe in full:")
    table(
        doc,
        ["Setting", "Value", "Reason"],
        [("Identities", "100 minimum", "Below this the classifier has too few classes to force a useful embedding geometry"),
         ("Images per identity", "8 maximum", "Diminishing returns past about eight; five is the practical minimum"),
         ("Val / test split", "20% / 20%, by identity", "A person in both train and test inflates every number"),
         ("Epochs", "40", "The adapter converges in tens of epochs on frozen features"),
         ("Batch size", "256", "Large enough for a stable gradient on 512-d features"),
         ("Optimiser", "AdamW, lr 1e-3, wd 5e-4", "Standard for small adapters; decay stops late-epoch drift"),
         ("ArcFace head", "s = 64, m = 0.5", "The published operating point for this family"),
         ("Seed", "7", "Reproducibility")],
        [1.2, 1.5, 4.2],
        size=8.4,
    )
    why(doc, "The identity split is not a detail. If the same person appears in training and in the test "
             "set, the model has seen that face and the reported accuracy measures memorisation. The "
             "notebook asserts on the overlap explicitly, and the assert is the most valuable line in it.")
    code(doc, """
overlap = (train_ids & val_ids) | (train_ids & test_ids) | (val_ids & test_ids)
assert not overlap, f"identity leakage between splits: {overlap}"
print("no identity appears in more than one split")
""", "notebooks/finetune_arcface_colab.ipynb - the leakage guard")

    h3(doc, "9.4  Two adaptation tracks, and their curves")
    p(doc, "There are two ways to make a pretrained model better at your population, and they differ by an "
            "order of magnitude in cost.")
    table(
        doc,
        ["", "Track A: adapter", "Track B: unfreeze layer4"],
        [("What trains", "A 512 -> 512 residual block plus a new ArcFace head", "The last ResNet stage plus the head"),
         ("Parameters", "About 528,000", "Several million"),
         ("Input", "Precomputed embeddings (frozen backbone)", "Aligned images, re-encoded each step"),
         ("Epoch time", "Seconds - an epoch is matrix multiplication over cached vectors", "Minutes on a T4"),
         ("Data needed", "100+ identities", "500+ identities"),
         ("Risk", "Low: the backbone cannot be damaged", "Real: a small dataset can wreck the general features"),
         ("Use when", "You want a modest gain and a fast iteration loop", "You own a large campus dataset and a GPU budget")],
        [1.05, 2.85, 3.0],
        size=8.2,
    )
    p(doc, "Track A works because the embeddings are computed once. After step 3 of the notebook every "
            "aligned crop has been turned into 512 numbers, so training an adapter is a small linear-algebra "
            "problem that a laptop could solve; the curve typically rises steeply for five epochs and "
            "flattens by twenty. Track B changes the features themselves, so the notebook's guidance is to "
            "freeze everything for two epochs, then unfreeze the last stage at a learning rate ten times "
            "smaller - a curve that rises more slowly but can end higher.")
    p(doc, "The notebook exports the adapter to ONNX with a PyTorch-versus-ONNX parity check, because an "
            "export that changes the numbers is worse than no export: the evaluation was done in PyTorch and "
            "the production numbers would come from ONNX, and the two must agree before either is trusted.")

    h3(doc, "9.5  The other learning curve: accuracy against data")
    p(doc, "People often mean a different curve when they say 'learning curve' - how accuracy improves as "
            "you give the system more identities and more photographs per identity. The shape is the same "
            "every time: steep, then a long flat tail.")
    table(
        doc,
        ["Identities enrolled", "What changes", "Where the gain goes"],
        [("1-100", "Every extra person buys a lot", "The classifier has to build separable clusters from very few examples"),
         ("100-1,000", "Still improving, more slowly", "Coverage of the population's variation - ages, faces, lighting"),
         ("1,000-20,000", "Almost flat for the model", "Nothing for accuracy; everything for usability, because more of the population is enrolled"),
         ("20,000+", "Flat", "The limit is no longer the model but the cameras, the lighting and the quality gate")],
        [1.35, 2.25, 3.3],
        size=8.4,
    )
    p(doc, "The practical reading for this project: the gain from a campus-trained adapter over the "
            "pretrained model is real but modest, and it is smaller than the gain from a better capture "
            "gate. That is why section 13 exists and why the quality thresholds, not the model, are the "
            "first thing to calibrate in week 4.")

    h3(doc, "9.6  The operating-point curve: where the threshold comes from")
    p(doc, "The second curve that matters is not about training at all. For every possible threshold, a "
            "verification system has some false accept rate and some false reject rate. Sweeping the "
            "threshold traces both, and the pair of curves is the ROC. The DET curve plots the same data "
            "with both axes on a probit scale, which makes the interesting region visible.")
    table(
        doc,
        ["Metric", "Definition", "Why it is the one to quote"],
        [("TAR@FAR = 1e-3", "The fraction of genuine attempts accepted when at most one impostor in a thousand is", "A single operating point, at a security level you chose deliberately"),
         ("EER", "Where FAR equals FRR", "Convenient, and misleading: the crossing point is rarely where a gate should run"),
         ("Top-1, closed set", "Rank-1 accuracy with every probe guaranteed to be enrolled", "Always flattering; says nothing about strangers"),
         ("Cohort gap", "Largest difference in TAR between demographic groups", "The fairness number, and the one to publish beside the headline")],
        [1.35, 2.7, 2.85],
        size=8.4,
    )
    p(doc, "Why EER misleads: a gate's cost is wildly asymmetric between the two errors, so the operating "
            "point that balances them is the wrong one to choose. A system with a 2% EER might run happily "
            "at a threshold where the false accept rate is 1e-4 and the false reject rate is 8%, because "
            "eight refusals in a hundred crossings is a queue and one acceptance in ten thousand is a "
            "security incident. Section 36 does this arithmetic for a real gate.")

    h3(doc, "9.7  What has not been measured")
    callout(doc, "Open item", "The notebook has never been run: there is no GPU and no consented campus dataset "
                              "on this machine. Its metric functions are unit tested locally "
                              "(training/tests/test_metrics.py, 8 tests) and every code cell compiles when the "
                              "notebook is generated, but no learning curve in this document is a "
                              "measurement of this project's training run. The curves above describe what to "
                              "expect and how to read what you get.", fill=WARN_FILL, color="C58B1B")

    # ------------------------------------------------------------------ 10
    h2(doc, "10", "What one decision costs", new_page=True)
    p(doc, "A gate has a queue behind it. Two to three hundred milliseconds is invisible; a second and a "
            "half is a bad experience four times a minute. These are the measured stage costs on a 12-core "
            "CPU with no GPU, which is the honest worst case for this design.")
    table(
        doc,
        ["Stage", "Time", "What dominates"],
        [("Decode + downscale to 1600 px", "~40 ms", "JPEG decompression and a bicubic resize"),
         (("SCRFD detect at 480"), "~70 ms", "The 480 x 480 forward pass and the decode of 9,450 anchors"),
         (("Align + ArcFace embed"), "~100 ms", "The 112 x 112 ResNet-50 forward pass"),
         ("Cosine search over the gallery", "< 5 ms", "In PostgreSQL, the HNSW index over 20,000 templates"),
         ("Decision + audit + response", "< 5 ms", "Serialisation")],
        [1.9, 0.8, 4.2],
        size=8.6,
        center=(1,),
    )
    measured(doc, "The whole HTTP round trip for `/v1/verify/frame` measured 267-330 ms, and a later run of "
                  "the batch flow matched a held-out capture in 289 ms including upload. Detection runs 1.5x "
                  "faster at 480 than at 640 with the same box quality on the sample set, which is why 480 "
                  "is the default.")
    h3(doc, "10.1  Three decisions that buy the latency")
    bullets(doc, [
        "Downscale before analysis. A gate camera puts a large face in frame; a 24 MP phone upload buys "
        "nothing but decode time. Capping the long side at 1600 px cut decode-plus-detect roughly "
        "fourfold on phone photos in testing.",
        "Detect at 480, not 640. Fewer anchors, fewer FLOPs, and the box quality on this sample set was "
        "indistinguishable. Below 320 the landmarks start to degrade, which is where it stops being free.",
        "Warm up at startup. The first inference of the day pays for session initialisation; `warmup()` runs "
        "a dummy frame at boot so the first student does not, and the readiness probe fails until it has run.",
    ])
    h3(doc, "10.2  Batching, and when it helps")
    p(doc, "`ArcFaceEmbedder.embed_batch` accepts a list of crops and stacks them into one N x 3 x 112 x 112 "
            "blob. Batch enrolment uses it: a folder of 31 photos becomes one detection pass per image but "
            "one embedding pass in groups. On CPU the gain is modest compared with a GPU, but it is real "
            "because the per-call overhead is amortised and the matrix shapes are friendlier to the BLAS "
            "library. The kiosk path never batches - there is one person at the barrier, and a queue of one "
            "does not benefit from batch size.")
    h3(doc, "10.3  What makes it slow on a bad day")
    p(doc, "Three things, in order of how often they will actually happen: a phone photo at 24 MP that "
            "has to be decoded and resized before anything else; a frame with several faces, where the "
            "detector finds them all and the ambiguity check then refuses the frame; and a cold process, "
            "where the first request pays for ONNX session creation. The first is handled by the size cap, "
            "the second by the ambiguity rule in 14.2, and the third by the startup warmup.")


def part_three(doc):
    h1(doc, "III", "The code")
    lead(doc, "Nine modules matter. Each one is small on purpose, and each one exists because a "
              "specific thing went wrong or could go wrong. Read the excerpts to see the shape; read the "
              "file when you have to change it.")

    # ------------------------------------------------------------------ 11
    h2(doc, "11", "The repository map")
    p(doc, "Four top-level packages, three document builders, and a schema. Nothing is generated except "
            "the documents, the diagrams and the notebook, and each generator is committed beside its "
            "output so a reviewer can see the diff.")
    table(
        doc,
        ["Path", "What it is", "Size"],
        [("`vision/`", "The recogniser: decode, detect, align, measure quality, embed. No web, no database", "8 modules, 1,100 lines"),
         ("`backend/app/domain/`", "Pure logic: the decision, the quality report, the audit hash, batch rules", "4 modules, 580 lines"),
         ("`backend/app/api/`", "HTTP endpoints: enrolment, batch enrolment, verification, overrides, admin", "6 routers"),
         ("`backend/app/store/`", "Two repositories behind one interface: memory and PostgreSQL", "5 modules"),
         ("`backend/app/services/`", "The pipeline singleton and the enrolment session service", "2 modules"),
         ("`backend/app/web/`", "The registrar console: one HTML file, one stylesheet, one script", "3 files"),
         ("`training/`", "Biometric metrics and the Colab notebook generator", "2 modules"),
         ("`db/schema.sql`", "PostgreSQL 16 schema: 37 tables, pgvector, RLS, hash-chained audit", "693 lines"),
         ("`db/schema_check.py`", "Parser and guard rail: keys, foreign keys, normal form, SQL grammar", "468 lines"),
         ("`backend/tests/`", "The API suite, including the console and review queue", "11 files"),
         ("`vision/tests/`", "Unit tests for every geometric decoder, plus the real-weight tests", "6 files")],
        [1.6, 4.1, 1.2],
        size=8.4,
    )
    p(doc, "The dependency rule is one-directional and enforced by review: `domain` knows nothing about "
            "HTTP or SQL, `store` knows nothing about HTTP, `api` composes the three. That is what makes "
            "the decision function testable in microseconds and the batch rules testable without a camera.")

    # ------------------------------------------------------------------ 12
    h2(doc, "12", "vision/imageops.py - the trust boundary", new_page=True)
    p(doc, "Every frame arrives from a client that may be a student's phone, a compromised kiosk or a "
            "fuzzer. This module is where hostile input stops, and it is deliberately narrow: it accepts a "
            "byte string, and it returns a decoded array or a rejection with a reason a human can read.")
    code(doc, """
MAX_BYTES  = 10 * 1024 * 1024    # 10 MB, matching the API body cap
MAX_PIXELS = 24_000_000         # 24 MP, above any phone camera
MIN_SIDE   = 64                 # smaller than this, no face can be found
MAX_SIDE   = 1600               # a gate face is large; more resolution is decode time
""", "vision/imageops.py")
    h3(doc, "12.1  The decompression bomb")
    p(doc, "A 2 MB JPEG can legitimately declare dimensions of 60,000 x 60,000. Decoded, that is 10.8 "
            "billion pixels, and at three bytes per pixel it is 32 GB of memory - from a file smaller than "
            "a song. This is why the pixel budget is checked *before* the decode: the header is read, the "
            "declared size is compared against 24 megapixels, and the file is rejected before a single "
            "pixel is allocated. A byte limit alone does not stop it, which is the mistake this code "
            "exists to avoid.")
    h3(doc, "12.2  Three details that are easy to miss")
    numbered(doc, [
        "The format is decided by the decoder, never by the file extension or the Content-Type header. "
        "A `.png` that is really a JPEG decodes as a JPEG; a file that is neither is rejected.",
        "EXIF orientation is applied before anything reads the dimensions. A portrait photo from a phone "
        "stores landscape pixels plus a 'rotate 90' flag. Read the size without rotating and every "
        "bounding box downstream is in the wrong coordinate system - a bug that only appears on some "
        "phones, which is the worst kind.",
        "Re-encoding strips metadata. When a crop is stored, it is written as a fresh JPEG with no EXIF, "
        "which is how GPS coordinates from a student's phone stop travelling into an enrolment record. "
        "Data minimisation implemented as a code path rather than a promise.",
    ])
    why(doc, "This module is cited by two security controls in the design document - input validation and "
             "data minimisation - because both of them land exactly here. It is also the module that most "
             "often gets refactored away by someone who thinks 'just call imread'. That refactor "
             "reintroduces the bomb, the orientation bug and the metadata leak in one commit.")

    # ------------------------------------------------------------------ 13
    h2(doc, "13", "The quality gate, in two layers", new_page=True)
    p(doc, "There are two functions with confusingly similar names and completely different jobs. "
            "`vision/quality.measure()` measures a frame; `backend/app/domain/quality.assess()` judges "
            "the measurements. The split keeps the judging unit-testable without OpenCV.")
    h3(doc, "13.1  Measuring")
    table(
        doc,
        ["Measurement", "How it is computed", "What it catches"],
        [("face_pixels", "The shorter side of the detected box, in pixels", "A face too far from the lens to have detail"),
         ("blur_variance", "Variance of the Laplacian of the grey face crop", "Motion blur, defocus, a smeared lens"),
         ("brightness", "Mean grey level of the crop", "A face in shadow, or backlit by a window"),
         ("yaw_deg / pitch_deg", "Landmark geometry, scaled by fixed gains", "A head turned away from the camera"),
         ("occlusion", "Not measured; always `None` in this build", "A mask, a hand, sunglasses - the check is skipped and recorded")],
        [1.2, 2.9, 2.8],
        size=8.4,
    )
    p(doc, "Blur is the variance of the Laplacian, which is a standard trick: the Laplacian is a second "
            "derivative, so it responds to edges, and a sharp image has strong edges. Take the variance of "
            "that response and a crisp face scores in the hundreds while a blurred one scores in the tens. "
            "It is cheap, it needs no model, and it correlates well with what a human would call 'out of "
            "focus'.")
    p(doc, "The pose numbers are the most honest part of this module, and the docstring says so plainly. "
            "`yaw_deg` and `pitch_deg` are proxies derived from where the nose sits between the eyes, "
            "scaled by a fixed gain. They are monotonic in the real angle, which is all a quality gate "
            "needs - if the head turns further, the number grows - but they are not measured 3D angles, "
            "and the raw ratios are returned alongside so the gains can be calibrated against a set with "
            "known angles. Anything claiming a true angle from five 2D points is guessing.")
    code(doc, """
def pose_proxy(kps):
    left_eye, right_eye, nose, left_mouth, right_mouth = kps
    iod = norm(right_eye - left_eye)                       # inter-ocular distance

    # How far the nose sits towards one eye, as a fraction of the eye spacing.
    yaw_ratio = ((nose[0] - left_eye[0]) - (right_eye[0] - nose[0])) / iod

    # Nose height below the eye line, relative to the training template's value.
    pitch_ratio = ((nose[1] - eye_mid_y) / iod) - REFERENCE_PITCH_RATIO

    return {"yaw_ratio": yaw_ratio, "pitch_ratio": pitch_ratio,
            "yaw_deg": clip(yaw_ratio * 90.0, -90, 90),
            "pitch_deg": clip(pitch_ratio * 100.0, -90, 90)}
""", "vision/quality.py - simplified")
    h3(doc, "13.2  Judging")
    table(
        doc,
        ["Check", "Threshold", "Failure reason"],
        [("Exactly one face", "face_count == 1", "`face_count`"),
         ("Face size", ">= 80 px on the short side", "`face_too_small`"),
         ("Sharpness", "blur variance >= 120", "`blur`"),
         ("Yaw", "|yaw| <= 25 degrees", "`yaw`"),
         ("Pitch", "|pitch| <= 20 degrees", "`pitch`"),
         ("Brightness", "45 <= mean <= 215", "`too_dark` / `too_bright`"),
         ("Occlusion", "> 0.35 if measured", "`occlusion`")],
        [1.3, 2.5, 3.1],
        size=8.4,
    )
    p(doc, "Two design choices in `assess()` are worth more than the numbers. First, it returns *every* "
            "failed reason, not just the first, so the console can say 'blurred and turned' rather than "
            "making the student guess. Second, a check that could not run is recorded in `skipped` rather "
            "than silently passing - an unmeasured occlusion is not an absent occlusion, and the same "
            "principle appears in the liveness rule in section 15.")
    code(doc, """
if occlusion is None:
    skipped.append("occlusion")        # not measured, not passed
elif occlusion > t.max_occlusion:
    reasons.append("occlusion")
""", "backend/app/domain/quality.py")
    trap(doc, "The score is kept even when the frame is rejected, and the gate deliberately does not use it. "
              "A frame that fails three of seven checks scores 0.57, and 0.57 is above `min_quality`; using the "
              "fractional score in the decision would let a blurred, turned, dark face average its way past the "
              "gate. `/v1/verify/frame` therefore passes zero when the report is not accepted, and keeps the "
              "fraction only for the dashboard.")
    why(doc, "This is the cheapest accuracy improvement in the system. Rejecting a bad frame costs a few "
             "microseconds and removes most of the false rejects that students actually experience; letting "
             "it through to the recogniser costs 100 ms and produces a confident wrong answer. Every "
             "biometric deployment that people hate has skipped this step.")

    # ------------------------------------------------------------------ 14
    h2(doc, "14", "vision/pipeline.py - one object everything consumes", new_page=True)
    p(doc, "The pipeline composes the four steps and returns a single `Analysis` object. Everything "
            "downstream - the decision, the audit record, the batch template - reads that object and "
            "nothing else, so there is exactly one place where 'what the system saw' is defined.")
    h3(doc, "14.1  Injection, because 288 MB of weights make bad tests")
    code(doc, """
class Detector(Protocol):
    def detect(self, bgr: np.ndarray) -> list[Detection]: ...

class Embedder(Protocol):
    def embed(self, aligned_bgr: np.ndarray) -> np.ndarray: ...

class FacePipeline:
    def __init__(self, detector, embedder, marker="unknown", ambiguity_ratio=0.75):
        ...
""", "vision/pipeline.py")
    p(doc, "Passing the detector and the embedder in as objects is what lets the geometry be tested with "
            "a fake that returns fixed detections, and what lets a fine-tuned model be dropped in without "
            "touching any caller. `from_models()` is the only place that knows about ONNX files, and it "
            "raises `ModelMissing` with the exact command to run when they are absent - which is what the "
            "readiness probe reports.")
    h3(doc, "14.2  Choosing the subject, and refusing to guess")
    p(doc, "At a barrier the person in front of the camera is the largest face in the frame, so the "
            "pipeline sorts by area and takes the first. But if a second face is at least 75% of the area "
            "of the first, the frame is ambiguous and the pipeline raises rather than picking. The "
            "alternative - silently picking the marginally larger face - is how a system verifies the "
            "wrong person, and there is no recovery from that later in the flow.")
    code(doc, """
def pick_subject(self, detections):
    if not detections:
        raise NoFaceDetected("no face in frame")
    largest = detections[0]
    if len(detections) > 1 and detections[1].area >= largest.area * 0.75:
        raise AmbiguousFrame("two faces of similar size; ask the student to step forward")
    return largest
""", "vision/pipeline.py - condensed")
    h3(doc, "14.3  What an Analysis carries")
    table(
        doc,
        ["Field", "Why it is kept"],
        [("`detection`", "Box, landmarks and detector confidence, for the quality measurements and the audit"),
         ("`aligned`", "The 112 x 112 crop, so the same pixels can be stored or re-embedded"),
         ("`embedding`", "512 float32, normalised - the only thing matching needs"),
         ("`quality`", "The measurements, so a decision can be explained from the record alone"),
         ("`landmark_error`", "The alignment health check from 6.3"),
         ("`alignment_matrix`", "The 2 x 3 warp, which makes it possible to map any pixel back"),
         ("`also_detected`", "The faces that were not the subject - the evidence for an ambiguity refusal")],
        [1.7, 5.2],
        size=8.4,
    )
    p(doc, "`as_event_fields()` extracts the subset that belongs in a verification event, and the image "
            "is deliberately not in it. A decision record should be explainable without holding the "
            "photograph, both because retention is shorter for images and because an audit log full of "
            "faces is a second biometric database nobody asked for.")

    # ------------------------------------------------------------------ 15
    h2(doc, "15", "backend/app/domain/policy.py - the decision", new_page=True)
    p(doc, "This file is about a hundred lines and it is the most important code in the project, because "
            "it is where a measurement becomes permission. It is a pure function: no database, no clock, "
            "no network, no randomness. Give it the same inputs and it returns the same decision, which "
            "is what makes it fully testable and what makes an appeal possible.")
    h3(doc, "15.1  The six rules, in order")
    table(
        doc,
        ["#", "Rule", "Decision if it fails", "Reason code"],
        [("1", "Quality score at least `min_quality`", "review", "`poor_quality`"),
         ("2", "Liveness was measured at all", "review", "`liveness_unavailable`"),
         ("3", "Liveness at least `pad_threshold`", "deny", "`liveness_failed`"),
         ("4", "Active challenge passed, if required", "deny", "`challenge_failed`"),
         ("5", "There is a candidate above `threshold`", "deny", "`below_threshold` / `no_match`"),
         ("6", "The candidate beats the runner-up by `margin`", "review", "`ambiguous_match`"),
         ("-", "Everything above held", "allow", "`ok`")],
        [0.35, 2.75, 1.6, 2.2],
        size=8.4,
        center=(0, 2),
    )
    p(doc, "The order is deliberate, and it is cheapest-first: a bad frame is refused without consulting "
            "the gallery, and a spoof is denied before any identity is considered. Rule 6 is the subtle "
            "one - it is what stops the system from confidently choosing between two near-identical "
            "people - and section 16 of the design explains the sibling case that motivates it.")
    h3(doc, "15.2  The rule that looks odd until it doesn't")
    code(doc, """
if liveness_score is None:
    # Not measured is not the same as measured live.
    return Outcome(Decision.REVIEW, Reason.LIVENESS_UNAVAILABLE, None, None, None, None)
""", "backend/app/domain/policy.py")
    p(doc, "This build has no presentation-attack model, so the liveness score is `null`. The tempting "
            "shortcut is to treat `None` as 'fine' and let frames through; the honest rule is that an "
            "unmeasured liveness is a reason for a human to look, not a reason to open the door. A "
            "development bypass exists (`FACEGATE_LIVENESS_MODE=dev`), it refuses to load when "
            "`FACEGATE_ENV` is not `dev`, and every decision it affects is recorded with "
            "`liveness_source: dev_bypass` so a demo can never be mistaken for a measurement.")
    h3(doc, "15.3  Trace it with numbers")
    p(doc, "Policy: threshold 0.42, margin 0.05, min quality 0.50, liveness 0.93, challenge passed. The "
            "gallery returns three candidates at 0.981, 0.310 and 0.204. Best is 0.981, which clears "
            "0.42; the gap to the runner-up is 0.671, which clears 0.05. The decision is allow, and "
            "the record keeps all three scores plus the gap, so the reasoning survives the image.")
    p(doc, "Now the sibling case. Candidates 0.612 and 0.590. Best clears the threshold, but the gap is "
            "0.022, below 0.05, so the decision is review. The system has not failed; it has correctly "
            "reported that two enrolled people look this much alike, which is a fact about the population "
            "that a guard, not a threshold, should resolve.")
    why(doc, "The margin rule is the difference between a system that is wrong occasionally and one that "
             "is wrong confidently. A single threshold always admits the closest match, however close the "
             "second is. Requiring a gap converts the pathological cases into a human question, and in a "
             "university of twenty thousand people those cases are not rare.")

    # ------------------------------------------------------------------ 16
    h2(doc, "16", "backend/app/domain/batch.py - the batch rules", new_page=True)
    p(doc, "Twenty to thirty photographs of one person, deliberately varied, is a different problem from "
            "three live frames at a kiosk. The count matters less than the spread, so the useful feedback "
            "is which angles are missing, and the useful protection is against a folder that quietly "
            "contains two people. Everything in this module is pure arithmetic over lists.")
    h3(doc, "16.1  Coverage: bins, not a percentage")
    p(doc, "Each accepted photo is labelled into three bins from its own quality measurements - yaw "
            "left/centre/right, pitch down/level/up, light dark/even/bright - and the requirements are "
            "expressed over those labels: both sides plus a frontal shot, and at least two of the three "
            "lighting conditions.")
    table(
        doc,
        ["Threshold", "Value", "Why that value"],
        [("Yaw split", "8 degrees", "Deliberately tight: three photos at -9, 0 and +9 are still basically frontal and buy nothing"),
         ("Pitch split", "6 degrees", "Pitch is reported but not required; the quality gate already rejects extremes"),
         ("Dark below", "brightness 90", "Below this the crop carries little texture"),
         ("Bright above", "brightness 180", "Above this highlights clip and landmarks drift"),
         (("Near duplicate"), "cosine 0.995", "Above the same-person range we measured (0.984 for a rotated re-shot), so a genuine re-shoot is never called a duplicate"),
         ("Outlier floor", "cosine 0.50", "Above the 0.42 decision threshold, because we compare a photo to its own centroid, which is always higher"),
         ("Maximum dropped", "40% of the batch", "Past this, the batch is not one person")],
        [1.15, 1.05, 4.7],
        size=8.2,
    )
    h3(doc, "16.2  The robust template")
    p(doc, "The template is the normalised centroid of the photos that agree with the medoid. Three "
            "guards run before it is returned, and each has a different failure in mind:")
    numbered(doc, [
        "Fewer than three concurring photos: there is not enough signal to build a template at all.",
        "More than 40% of the batch disagrees with the medoid: this is a mixed-up upload, not a noisy one.",
        "The agreeing group is small in absolute terms: covered by the first rule.",
    ])
    code(doc, """
medoid_index, similarities = similarities_to_medoid(vectors)
kept    = [i for i, s in enumerate(similarities) if s >= 0.50]
dropped = [i for i, s in enumerate(similarities) if s <  0.50]

if len(kept) < 3:
    raise BatchInconsistent("only N of M photos look like the same person", ...)
if len(dropped) > 0.4 * len(vectors):
    raise BatchInconsistent("this batch looks like more than one person", ...)

template = normalise(mean(vectors[i] for i in kept))
""", "backend/app/domain/batch.py - condensed")
    p(doc, "The exception deliberately carries evidence: the medoid index, every photo's cosine to it, "
            "which photos agreed and which did not. That is not debugging output. It is the case file for "
            "the registrar who has to rule on the batch months later, when the photographs themselves "
            "have been purged - section 31 shows where it is stored.")
    measured(doc, "On 31 synthetic variations of one face, the pipeline accepted 19, refused 4 for yaw, 2 "
                  "for blur and 6 as near-duplicates, reported coverage as complete, and built a template "
                  "from all 19. A held-out capture then matched it at 0.992. The duplicates were real: "
                  "identical and re-encoded copies score above 0.995 and were correctly set aside.")
    trap(doc, "In-plane rotation of a photograph is read as yaw by the landmark proxy, and pure translation "
              "leaves the embedding almost unchanged. A synthetic batch therefore exercises the bins but "
              "cannot substitute for a real 30-photo set with actual head turns and actual lighting. That "
              "calibration is week-4 work, and section 34 says so.")

    # ------------------------------------------------------------------ 17
    h2(doc, "17", "backend/app/domain/audit.py - the hash chain", new_page=True)
    p(doc, "An audit log that can be edited is a suggestion. This one is append-only in the database and "
            "hash-chained in both the database and the application, so removing or altering any historical "
            "row breaks a chain that a nightly job verifies.")
    h3(doc, "17.1  The canonical payload")
    p(doc, "Each record stores the hash of the previous record and its own hash, computed over a fixed "
            "string built from its fields:")
    formula(doc, "prev_hash | event_type | entity_id | occurred_at | detail")
    p(doc, "The exact separators, the exact timestamp format and the exact treatment of nulls all matter, "
            "because the database trigger and the Python code must produce identical bytes for identical "
            "input. PostgreSQL renders a timestamptz as `2026-10-18 09:15:00.123456+00`; the Python helper "
            "formats the same way, and a test pins the format so the two cannot drift apart.")
    code(doc, """
def record_hash(prev_hash, event_type, entity_id, occurred_at, detail_json):
    payload = "|".join([prev_hash, event_type, entity_id or "",
                        _iso(occurred_at), detail_json or ""])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
""", "backend/app/domain/audit.py")
    h3(doc, "17.2  A real hash, so the arithmetic is not abstract")
    p(doc, "Take the first record in a chain, so the previous hash is sixty-four zeros. The event is an "
            "enrolment submission for person a3f1c0de-0000-4000-8000-000000000001, at "
            "2026-10-18 09:15:00.123456+00, with detail `{\"photos_used\":19}`. The canonical payload is "
            "that string with vertical bars between the five parts, and its SHA-256 is:")
    code(doc, """
2a87dc5b045e81597df479836fad16539fd98c141eb48a672a62828254198a48
""", "the record_hash of that first entry")
    p(doc, "Change one character anywhere - the photo count, a millisecond, the entity id - and the hash "
            "is completely different. That is why the chain works: an edit to row three invalidates row "
            "three's hash, and because row three's hash is inside the payload of row four, it invalidates "
            "four, and so on to the head. `verify()` walks the chain and returns the sequence number of "
            "the first record that does not match, which is what an incident report needs.")
    h3(doc, "17.3  Two implementations of one rule")
    p(doc, "In the in-memory store the chain is computed in Python. In PostgreSQL it is a BEFORE INSERT "
            "trigger that reads the previous record's hash and computes the new one with `digest()`. A "
            "second trigger rejects UPDATE and DELETE on the table outright, so even a database "
            "administrator with a psql prompt cannot quietly rewrite history - they can only break the "
            "chain in a way the verifier reports.")
    why(doc, "Two implementations of one rule is a real risk: if they disagree, the application and the "
             "database sign different strings and every verification fails. That is why the format is "
             "pinned by a test rather than left to convention, and why the SQL function's concatenation "
             "is written beside the Python one in the same style.")

    # ------------------------------------------------------------------ 18
    h2(doc, "18", "The HTTP surface", new_page=True)
    p(doc, "Six routers, one prefix, and a deliberate separation between the paths a person uses and the "
            "paths an officer uses. The distinction is not cosmetic: an enrolment officer can capture a "
            "batch, and cannot rule on one.")
    table(
        doc,
        ["Endpoint", "Who", "What it does"],
        [("`POST /v1/enrolments`", "subject", "Opens a session, recording consent first"),
         (("`POST /v1/enrolments/{id}/samples`"), "subject", "Adds one sample with pre-computed quality and embedding"),
         (("`POST /v1/enrolments/{id}/samples/frame`"), "subject", "Adds one sample from a JPEG; the server analyses it"),
         ("`POST /v1/enrolments/{id}/submit`", "subject", "Averages the accepted samples into a template"),
         ("`POST /v1/verify`", "device", "Verifies a pre-computed embedding (the edge path)"),
         ("`POST /v1/verify/frame`", "device", "Verifies a JPEG and returns the decision, quality and latency"),
         ("`POST /v1/overrides`", "gatekeeper", "Records a human decision against an event, with a reason code"),
         ("`GET /v1/me/biometrics`", "subject", "What is stored about me, under which consent, until when"),
         ("`DELETE /v1/me/biometrics`", "subject", "Withdraws consent and revokes templates immediately"),
         ("`POST /v1/admin/people`", "registrar", "Creates a person, with student number as a natural key"),
         ("`POST /v1/admin/enrolments`", "registrar", "Opens a batch session for a named student"),
         ("`POST /v1/admin/enrolments/{id}/photos`", "registrar", "Uploads up to 40 photos; per-photo verdicts"),
         ("`POST /v1/admin/enrolments/{id}/submit`", "registrar", "Builds the robust template, or parks a review"),
         ("`GET /v1/admin/reviews`", "registrar", "The queue, newest first, with open counts"),
         ("`POST /v1/admin/reviews/{id}/approve`", "registrar", "Rules the batch is one person and enrols it"),
         ("`POST /v1/admin/reviews/{id}/reject`", "registrar", "Discards the batch; the session closes as rejected"),
         ("`GET /readyz`", "anyone", "Whether the models are present and their hashes match")],
        [2.55, 0.95, 3.4],
        size=8.0,
    )
    h3(doc, "18.1  Authentication, in dev and in production")
    p(doc, "`current_principal` is a FastAPI dependency that returns a `Principal` with a person id and "
            "a tuple of roles. In development it accepts `X-Person-Id` and `X-Roles` headers so the API can "
            "be exercised from curl without an identity provider. Otherwise it requires a signed bearer "
            "token and rejects anything without `exp` and `sub` claims. In production the verifier becomes "
            "the campus OIDC issuer's RS256 key; the dependency signature does not change, so every route "
            "inherits MFA and short token life from the identity provider rather than reimplementing them.")
    h3(doc, "18.2  The frame path is one function, used twice")
    p(doc, "`/v1/verify/frame` and the batch photo upload both need to decode, analyse and map the vision "
            "layer's refusals onto HTTP. Rather than duplicate that, the module exposes `read_frame`, "
            "`analyse_frame` and `raise_rejected` and the batch router imports them. The vision layer's "
            "exceptions become a small, fixed set of error codes:")
    table(
        doc,
        ["Vision exception", "HTTP", "Error code", "What the caller should do"],
        [("undecodable bytes", "400", "`undecodable_image`", "Send a real JPEG or PNG"),
         ("no face", "422", "`no_face`", "Ask the person to face the camera"),
         ("two faces of similar size", "409", "`ambiguous_frame`", "Ask them to step forward; do not retry blindly"),
         ("model files absent", "503", "`vision_unavailable`", "Fix the deployment; the readiness probe already says so"),
         ("image too large", "413", "`frame_too_large`", "Downscale before sending")],
        [1.6, 0.55, 1.65, 3.1],
        size=8.2,
        center=(1,),
    )

    # ------------------------------------------------------------------ 19
    h2(doc, "19", "backend/app/store - two repositories, one interface", new_page=True)
    p(doc, "There is an in-memory store and a PostgreSQL store, and they are interchangeable at runtime "
            "(`FACEGATE_STORE=memory|postgres`). The memory store exists so the API, the console and every "
            "test run with nothing installed; the PostgreSQL store is the real one. Both return the same "
            "record types from `records.py`, and that file is the contract.")
    why(doc, "Two implementations are a liability unless the boundary is enforced. The rule here is that "
             "both return dataclasses from `records.py`, never dicts, because a dict lets each side invent "
             "its own key names and the API layer starts guessing what it was handed. That is not a "
             "theoretical concern - it caused one of the three bugs below.")
    h3(doc, "19.1  What running against a real database found")
    p(doc, "The suite passed against the in-memory store for weeks. The first run against a live "
            "PostgreSQL 16.15 with pgvector found three faults that a stub could not, and they are "
            "instructive enough to keep in the documentation:")
    table(
        doc,
        ["#", "Symptom", "Cause", "Fix"],
        [("1", "The second test in any run failed on a foreign key", "`reset()` emptied `decision_policy` while `verification_event` still referenced it; the table was missing from `OPERATIONAL_TABLES`", "Added it, and ordered the deletes so children go first"),
         ("2", "`AttributeError: 'Sample' object has no attribute 'embedding'`", "Two endpoints passed a `type(...)` stand-in; only the memory store tolerated it", "Pass the real `Sample` record from `records.py`"),
         ("3", "psycopg refused before the query ran", "A nullable filter written as `(:state IS NULL OR state = :state)` had no inferable type", "Cast the parameter explicitly so the planner knows its type")],
        [0.3, 2.0, 2.9, 1.7],
        size=8.0,
    )
    p(doc, "The general lesson is worth stating plainly, because it will happen again on the next "
            "feature: a fake that accepts everything tests your code's happy path and none of its "
            "assumptions. The in-memory store is a convenience, not a specification, and the only "
            "specification is the schema.")

    # ------------------------------------------------------------------ 20
    h2(doc, "20", "backend/app/web - the console", new_page=True)
    p(doc, "The registrar's screen is one HTML file, one stylesheet and one script, served by the API "
            "itself at `/console`. No build step, no framework, no npm - which for a five-person project "
            "is not minimalism for its own sake but a way to keep the whole surface reviewable in an "
            "afternoon.")
    bullets(doc, [
        "Uploads go in chunks of eight. The route's limit is 64 MB, but a chunk shows progress and "
        "returns verdicts as it goes instead of one long stall with no feedback.",
        "Coverage renders as bins with counts - left, centre, right; down, level, up; dark, even, bright - "
        "so the officer sees 'three of your left turns landed' rather than a percentage.",
        "A refused submit shows the ticket, not an error. The session body carries `open_review`, so "
        "reloading the page still says the batch is waiting for a registrar.",
    ])
    h3(doc, "20.1  The content security policy is the interesting part")
    p(doc, "The page is served with `script-src`, `style-src` and `img-src` restricted to the origin, "
            "plus `blob:` for the thumbnail object URLs and `data:` for inline icons. There is no "
            "`unsafe-inline`, which means inline event handlers and inline style attributes are silently "
            "dropped by the browser - so the page contains none, and a test asserts that it contains "
            "none. That test exists because the failure mode is invisible: an `onclick=` attribute simply "
            "stops working, with no error anywhere.")
    callout(doc, "Not yet verified", "The console is served, its assets resolve, the script parses and its "
                              "CSP is asserted by a test - but no browser has opened it on this machine. "
                              "The API calls behind it are exercised end to end; the layout is not. "
                              "Expect rough edges in spacing and focus order, not in the data flow.",
            fill=WARN_FILL, color="C58B1B")

    # ------------------------------------------------------------------ 21
    h2(doc, "21", "The tests, and what they pin", new_page=True)
    p(doc, "177 tests: 111 for the backend, 58 for the vision package, 8 for the training metrics. They "
            "are not there to raise a coverage number; each group pins a decision that would otherwise be "
            "free to drift.")
    table(
        doc,
        ["Suite", "What it holds still"],
        [("`test_policy.py`", "Every branch of the decision, including that an unmeasured liveness never allows"),
         ("`test_quality.py`", "Each threshold boundary, and that a skipped check is reported as skipped"),
         ("`test_audit.py`", "The canonical payload format, so Python and SQL cannot sign different strings"),
         ("`test_batch.py`", "Coverage bins, near-duplicate detection, the medoid, and both refusal guards"),
         ("`test_api.py`", "Enrol, verify, spoof, withdraw and override, as one flow"),
         ("`test_admin_enrolment.py`", "The batch path and the review queue, including who may decide"),
         ("`test_console.py`", "The page is served, its assets resolve, and it contains no inline script or style"),
         ("`test_scrfd.py`", "Anchor generation, box decoding, IoU and NMS - all without a model file"),
         ("`test_align.py`", "Umeyama against a known transform, and the landmark landing error"),
         ("`test_imageops.py`", "The decompression bomb, EXIF rotation, and the size caps"),
         ("`test_metrics.py`", "ROC, TAR@FAR, EER and APCER/BPCER against hand-computed values"),
         ("`test_real_models.py`", "The actual ONNX files: a known face embeds, a rotated copy matches at > 0.9, a blank frame is refused")],
        [2.15, 4.75],
        size=8.4,
    )
    h3(doc, "21.1  A test that taught us something about tests")
    p(doc, "`test_real_models.py` contains a wall-clock assertion: a single verification must complete in "
            "under 800 ms. During development it failed twice, both times while two other test servers "
            "were saturating the CPU - it passes in isolation and in a clean run. The assertion is "
            "deliberately generous (800 ms against a 267-330 ms measurement) because its job is to catch "
            "an order-of-magnitude regression, such as a model silently falling back to a slow execution "
            "provider, not to police a few milliseconds.")
    p(doc, "The lesson is the general one: a timing assertion measures the machine as much as the code, "
            "so it should be loose enough to be stable and paired with a recorded measurement that a human "
            "reviews. A tight timing test that is skipped whenever it is inconvenient is worse than no "
            "test, because it teaches the team to ignore red.")


def part_four(doc):
    h1(doc, "IV", "The database")
    lead(doc, "Thirty-seven tables, and the reason there are thirty-seven rather than six is that "
              "every fact the institution is accountable for has to be representable, and the shape of "
              "the accountability determines the shape of the schema.")

    # ------------------------------------------------------------------ 22
    h2(doc, "22", "Why a database, and why this shape")
    p(doc, "Four things have to survive a restart: who is enrolled, what their template is, what "
            "policy was in force, and what was decided at each gate. Three of those are records a "
            "student can ask to see and an auditor can demand, which rules out anything that can be "
            "edited without a trace. That is the requirement driving the design, and it is why this is "
            "not a table of embeddings with a few joins around it.")
    table(
        doc,
        ["Requirement", "Where it lands in the schema"],
        [("A decision can be explained years later", "`verification_event` keeps the score, the runner-up and the gap, plus the policy row that was used"),
         ("Consent is checkable, not assertable", "`enrolment_session.consent_id` is NOT NULL and points at a versioned `consent` row"),
         ("History cannot be rewritten", "`audit_record` is append-only by trigger, hash-chained, and verified nightly"),
         ("A person can be forgotten", "`fn_withdraw_consent()` revokes templates in the same transaction; images purge on a timer"),
         ("A model can be replaced safely", "`face_template.model_version_id` is RESTRICT, and `model_deployment` says which version is live where"),
         ("The truth is one row", "A device's gate comes from the open `device_assignment`; a threshold comes from `decision_policy`; nothing is stored twice")],
        [2.35, 4.55],
        size=8.4,
    )
    why(doc, "The vectors are the least interesting data in this schema. Twenty thousand of them fit in 41 "
             "MB. What is hard, and what the institution will be audited on, is proving that each vector "
             "was created with consent, by a named officer, from photos that were deleted on schedule, "
             "under a policy that was in force at the time.")

    # ------------------------------------------------------------------ 23
    h2(doc, "23", "The tables, in nine domains", new_page=True)
    p(doc, "The grouping matters more than the count: a table lives with the thing it describes, and "
            "the dependencies run in one direction from reference data down to events.")
    table(
        doc,
        ["Domain", "Tables", "What it holds"],
        [("Reference", "`faculty`, `department`, `site`, `gate`", "The institution's physical and academic shape"),
         ("People and access", "`person`, `person_identifier`, `person_contact`, `user_account`, `role`, `user_role`, `refresh_token`", "Who exists, how they prove it, what they may do"),
         ("Consent", "`consent_policy`, `consent`", "The lawful basis, versioned, with the text hash"),
         ("Media and keys", "`crypto_key`, `image_asset`", "Encrypted assets and the keys protecting them"),
         ("Models", "`model_version`, `metric_definition`, `model_metric`, `model_deployment`", "Which model, how good it is, where it is live"),
         ("Devices", "`device`, `device_assignment`", "Gate hardware and where it is installed"),
         ("Enrolment", "`enrolment_session`, `enrolment_sample`, `enrolment_review`, `face_template`, `edge_gallery`", "Capture, evidence, review, templates, edge copies"),
         ("Policy and decisions", "`decision_policy`, `sync_batch`, `verification_event`, `override_reason`, `gate_override`", "The operating point and every decision taken with it"),
         ("Assurance", "`audit_record`, `notification_template`, `notification`, `data_subject_request`, `incident`, `incident_event`", "Audit, messaging, data-subject rights, incidents")],
        [1.35, 3.2, 2.35],
        size=8.0,
    )
    fig(doc, "13-database-map.png", 2, "Every table and relationship in one picture", PAGE_W, 3.4)

    # ------------------------------------------------------------------ 24
    h2(doc, "24", "Normalisation, taught from this schema", new_page=True)
    p(doc, "Normalisation is usually taught with small abstract examples that make it look like a "
            "ritual. It is not: each normal form rules out a specific class of bug, and this schema "
            "contains a concrete instance of every case.")

    h3(doc, "24.1  First normal form: one value per cell")
    p(doc, "A relation is in 1NF when every attribute holds a single atomic value and there are no "
            "repeating groups - no `sample_1`, `sample_2`, `sample_3` columns. The temptations in this"
            "system, and what the schema does instead:")
    table(
        doc,
        ["Would-be repeating group", "Instead"],
        [("`person.student_no`, `.staff_no`, `.national_id`", "`person_identifier`: one row per identifier, with a type and a CHECK"),
         ("`enrolment_sample_1` ... `_5`", "`enrolment_sample`: one row per capture, unique on (session, index)"),
         ("`model.tar_at_far`, `.eer`, `.apcer`", "`model_metric` keyed by `metric_definition`, so a new metric is data"),
         ("`person.phone_1`, `.phone_2`", "`person_contact`: one row per channel"),
         ("`device.gate_1`, `.gate_2`", "`device_assignment` with a time range, one row per posting"),
         ("Notification subject and body copied per message", "`notification_template` holds the text once")],
        [2.4, 4.5],
        size=8.4,
    )
    p(doc, "The repeating-group version is not merely inelegant. With five sample columns, adding a "
            "sixth is a migration, 'how many samples does this session have' is a CASE expression, and "
            "the quality evidence for one capture has to be spread across five sets of columns that can "
            "silently disagree. A row per sample makes the count a COUNT and the evidence a row.")

    h3(doc, "24.2  Second normal form: no partial dependencies")
    p(doc, "2NF only bites where the key is composite. Six tables have composite candidate keys, and "
            "in each one every non-key attribute depends on the whole key:")
    table(
        doc,
        ["Table", "Composite key", "Why the whole key is needed"],
        [("`enrolment_sample`", "(session_id, sample_index)", "Quality metrics describe one capture in one session, not the session"),
         ("`model_metric`", "(model_version_id, metric_definition_id, dataset, measured_at)", "A metric on a dataset at a time is the measurement"),
         ("`edge_gallery`", "(device_id, face_template_id, model_version_id)", "The push state belongs to the device-template-model pair"),
         ("`incident_event`", "(incident_id, event_id)", "A pure link; the only other attribute is the timestamp"),
         ("`user_role`", "(user_account_id, role_id, scope_site_id)", "A grant is per account, per role, per scope"),
         ("`device_assignment`", "(device_id, gate_id, assigned_from)", "An overlap exclusion constraint makes the posting unique in time")],
        [1.35, 2.55, 3.0],
        size=8.2,
    )
    h3(doc, "24.3  Third normal form: no transitive dependencies")
    p(doc, "3NF forbids a non-key attribute that depends on another non-key attribute. Each removed "
            "dependency below was in an early draft, and each would have allowed the two copies to "
            "disagree:")
    table(
        doc,
        ["Table", "Removed dependency", "Where the attribute lives now"],
        [("`verification_event`", "gate_code -> gate_name, site_id", "Joins `device` and `gate`"),
         ("`enrolment_session`", "consent_policy_code -> consent text", "Joins `consent` and `consent_policy`"),
         ("`face_template`", "model_name -> embedding_dim, licence", "Joins `model_version`"),
         ("`device`", "current_gate_id -> gate name, site", "Open row in `device_assignment`"),
         ("`user_role`", "role_name -> permissions", "Joins `role`"),
         ("`person`", "department_name -> faculty_name", "Joins `department` and `faculty`")],
        [1.35, 2.55, 3.0],
        size=8.2,
    )
    p(doc, "The device case is the one worth dwelling on, because it is the one that is not a simple "
            "split. A device is moved between gates; if `device.gate_id` were a column, moving a device "
            "would erase the fact that it had been somewhere else, and every past decision would appear "
            "to have been taken at the new gate. The fix is a time-ranged assignment table with an "
            "exclusion constraint, and a view `v_device_current_gate` that resolves the open row. The "
            "current state is derived, the history is preserved, and the two cannot disagree.")

    h3(doc, "24.4  Boyce-Codd normal form, and the one deliberate exception")
    p(doc, "BCNF requires every determinant to be a candidate key. No table here has two overlapping "
            "candidate keys and every declared natural key is enforced by a UNIQUE constraint, so BCNF "
            "holds on the same evidence as 3NF. The one exception is `device_assignment`: its rule is "
            "'no two overlapping postings for one device', which is a constraint across rows rather than "
            "a key, so it is enforced with a GiST exclusion constraint instead:")
    code(doc, """
EXCLUDE USING gist (
    device_id WITH =,
    tstzrange(assigned_from, assigned_to) WITH &&
)
""", "db/schema.sql - device_assignment")
    p(doc, "This is the right kind of exception: the invariant is stated in the schema, enforced by the "
            "database, and impossible to violate through the application. A check in Python would have "
            "been a suggestion.")

    h3(doc, "24.5  The deliberate exception, stated rather than hidden")
    p(doc, "Two columns are `jsonb`: `audit_record.detail` and `enrolment_review.detail`. Neither is "
            "business data about the system. Each is a frozen record of what a model reported at a "
            "moment that has passed - the per-photo cosine scores behind a refused batch, the payload "
            "of an audited action.")
    p(doc, "A table per kind of evidence would be rewritten every time a new kind appeared, and the "
            "rows have to stay self-contained years later, when the photographs they describe have been "
            "purged. The evidence is therefore stored whole, on purpose, and every attribute the system "
            "actually queries lives in a real column with an index. If a reviewer ever needs to query "
            "inside the snapshot, PostgreSQL can index a jsonb path - that is an option, not a "
            "prerequisite.")

    # ------------------------------------------------------------------ 25
    h2(doc, "25", "Keys, constraints and the vector index", new_page=True)
    p(doc, "The schema is 37 tables, 290 columns, 60 foreign keys, 28 unique constraints, 23 indexes, 3 "
            "views, 6 functions and 4 row-level security policies. `db/schema_check.py` parses it and "
            "refuses to pass if a foreign key points at a column that is not a key, if a declared natural "
            "key has no UNIQUE constraint, or if the SQL does not parse with the real PostgreSQL grammar.")
    h3(doc, "25.1  Every table has both a surrogate key and an enforced natural key")
    p(doc, "The primary key is a UUID, because foreign keys should not change when a student number is "
            "corrected. But a surrogate key alone means the database does not know what makes a student "
            "unique, so every business key is also enforced: student number, gate code, consent code plus "
            "version, model name plus version. The surrogate key is for joining; the natural key is for "
            "being right.")
    h3(doc, "25.2  How a 1:N search actually works")
    p(doc, "At verification the system has one probe vector and needs the closest few rows in "
            "`face_template`. The column is `vector(512)` and the query is expressed with pgvector's "
            "cosine distance operator:")
    code(doc, """
SELECT id, person_id, 1 - (embedding <=> $1) AS cosine
FROM face_template
WHERE status = 'active'
ORDER BY embedding <=> $1
LIMIT 5;
""", "the shape of the query the repository runs (the operator is cosine distance)")
    p(doc, "`<=>` returns distance, so similarity is one minus distance. Ranking by distance ascending is "
            "therefore ranking by similarity descending - the same order, expressed the way the operator "
            "wants it. A full scan of twenty thousand vectors would take a few milliseconds, so why "
            "bother with an index? Because the same table grows to every campus in the institution and "
            "because a verification is on the critical path of a queue.")
    code(doc, """
CREATE INDEX face_template_embedding_hnsw
    ON face_template USING hnsw (embedding vector_cosine_ops);
""", "db/schema.sql")
    p(doc, "HNSW builds a multi-layer navigable graph: the top layer is sparse and lets a search jump "
            "across the space in big steps, lower layers get denser, and a search descends greedily while "
            "keeping a list of the best candidates found so far. `m` (default 16) controls how many "
            "neighbours each node keeps; `ef_construction` (default 64) controls how hard the builder "
            "works; `ef_search` (default 40) controls how many candidates the query explores.")
    p(doc, "The important honesty about HNSW is that it is approximate. It usually finds the true nearest "
            "neighbour and occasionally misses it, and the miss rate falls as `ef_search` rises, at the "
            "cost of latency. For this system that trade is not symmetric: a missed match means a "
            "student is refused, which is visible and annoying, while the second and third nearest "
            "candidates are also fetched so the margin rule still has something to compare. A "
            "deployment with a very large gallery should raise `ef_search` and measure recall against a "
            "brute-force query - which is a five-line test, and should be part of the acceptance suite.")
    h3(doc, "25.3  Integrity constraints that do real work")
    table(
        doc,
        ["Constraint", "What it prevents"],
        [("`consent_person_policy_key` UNIQUE (person, policy)", "Two active consents for the same text, one of which is quietly stale"),
         ("`consent_window` CHECK", "A withdrawal timestamp before the grant"),
         ("`template_sha256` UNIQUE", "The same vector stored twice, which would make the margin rule fire on every crossing"),
         ("`verification_event.event_uuid` UNIQUE", "A device retrying an upload and counting one crossing twice"),
         ("`face_template.model_version_id` ON DELETE RESTRICT", "Deleting a model whose vectors are still live"),
         ("`enrolment_session.consent_id` NOT NULL", "An enrolment that cannot name its lawful basis"),
         ("`enrolment_review` reason and state CHECK", "A review row in a state the API does not understand")],
        [2.8, 4.1],
        size=8.4,
    )

    # ------------------------------------------------------------------ 26
    h2(doc, "26", "The audit chain in SQL", new_page=True)
    p(doc, "Section 17 explained the payload. The database implements the same rule twice more, so that "
            "the guarantee does not depend on the application behaving.")
    code(doc, """
CREATE OR REPLACE FUNCTION fn_audit_chain() RETURNS trigger AS $$
DECLARE
    last_hash text;
BEGIN
    SELECT record_hash INTO last_hash
    FROM audit_record ORDER BY sequence_no DESC LIMIT 1;

    NEW.prev_hash := COALESCE(last_hash, repeat('0', 64));
    NEW.record_hash := encode(digest(
        NEW.prev_hash || '|' || NEW.event_type || '|' ||
        COALESCE(NEW.entity_id::text, '') || '|' || NEW.occurred_at::text || '|' ||
        COALESCE(NEW.detail::text, ''), 'sha256'), 'hex');
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
""", "db/schema.sql - the chain trigger")
    p(doc, "A second trigger, `fn_audit_append_only()`, raises on UPDATE and DELETE. Together they mean "
            "the table is append-only and self-linking: an administrator with a psql prompt can drop the "
            "triggers and rewrite history, but they cannot do it without breaking a chain that the "
            "application verifies, and the verification result is itself logged.")
    why(doc, "A log that only the application writes is only as trustworthy as the application. A log the "
             "database refuses to edit is a different class of evidence, and it is what makes the "
             "incident response in section 39.3 possible: you can bound what an attacker could have "
             "touched by finding the first broken link.")

    # ------------------------------------------------------------------ 27
    h2(doc, "27", "Consent, row-level security and retention", new_page=True)
    h3(doc, "27.1  Consent is a row, not a checkbox")
    p(doc, "`consent_policy` holds a versioned text with a SHA-256 of exactly what the person read. "
            "`consent` holds one person's grant of one policy, with how it was obtained (`portal`, "
            "`in_person`, `paper`), who recorded it, and an evidence reference - `FORM-9001` for the "
            "sheet in the registrar's file. `enrolment_session.consent_id` is NOT NULL, so there is no "
            "code path that creates a template without a consent behind it.")
    p(doc, "Withdrawal is a timestamp, not a delete: `withdrawn_at` is set, and `fn_withdraw_consent()` "
            "revokes the person's active templates in the same transaction. That order matters. Revoking "
            "first and recording second would leave a window in which the consent says active and the "
            "template is gone; recording first and revoking second would leave a window in which a "
            "withdrawn person can still be admitted. One transaction removes both windows.")
    h3(doc, "27.2  Row-level security")
    p(doc, "Four tables carry policies: `person`, `consent`, `face_template` and `verification_event`. "
            "They are deliberately the four tables where a leaked row is a privacy incident, and the "
            "policies use two session-variable readers, `current_person_id()` and `current_app_role()`, "
            "so a connection carrying a student's identity can read that student's own rows and nothing "
            "else. A registrar and an auditor have wider policies; an enrolment officer does not.")
    p(doc, "This is defence in depth, not the primary control. The API already scopes every query. The "
            "policies exist because the API is not the only possible client: a reporting job, an "
            "administrator's psql session or a future service will connect to the same database, and the "
            "guarantee should not depend on each of them remembering the rule.")
    h3(doc, "27.3  Retention")
    p(doc, "Three clocks run in parallel. Templates live until withdrawal or graduation plus thirty "
            "days. Raw images live thirty days from enrolment, then `fn_purge_due_images()` marks them "
            "and the object is deleted from storage. Verification events live twelve months, audit "
            "records twenty-four, and the audit records go to write-once storage as a mirror.")
    p(doc, "The thirty-day rule is the reason `enrolment_review.detail` has to be self-contained. A "
            "registrar ruling on a refused batch might be doing it six weeks later, at which point the "
            "photographs that made the model hesitate are gone. The cosine scores and photo numbers are "
            "all that remains, and they are enough to answer an appeal.")

    # ------------------------------------------------------------------ 28
    h2(doc, "28", "Volume arithmetic")
    p(doc, "Sizing this system is mostly a matter of not being surprised. At twenty thousand students "
            "and forty thousand crossings a day:")
    table(
        doc,
        ["Table", "Growth", "Steady state", "Retention"],
        [("`verification_event`", "~40,000/day", "~15 M/year", "12 months, then archive"),
         ("`audit_record`", "1 per decision, override, enrolment, consent change", "~16 M/year", "24 months, WORM mirror"),
         ("`face_template`", "1 active per person per model version", "~20,000 rows, 41 MB of vectors", "until withdrawal + 30 d"),
         ("`enrolment_sample`", "3-5 per enrolment", "~100,000 rows per round", "with the image asset"),
         (("`image_asset`"), "3-5 images per enrolment, opt-in", "~25 GB per round", "30-day purge"),
         ("`edge_gallery`", "1 per template per edge device", "~10,000 per gate", "rebuilt on model release")],
        [1.45, 2.6, 1.5, 1.35],
        size=8.2,
    )
    p(doc, "The conclusion is worth stating because it inverts the usual intuition: the biometric data is "
            "tiny and the operational data is large. Twenty thousand 512-d vectors are 41 MB - less than "
            "a single phone photograph. A year of events and audit rows is a few gigabytes. The only real "
            "storage cost is the opt-in raw images, which is exactly why they are opt-in, encrypted, and "
            "on a thirty-day timer.")

    # ------------------------------------------------------------------ 29
    h2(doc, "29", "A guided tour of the six tables that matter", new_page=True)
    p(doc, "If you learn six tables you can reason about the whole system. The rest is reference data, "
            "supporting detail, or the assurance tables in section 39.")
    table(
        doc,
        ["Table", "Column", "Why it exists"],
        [("`person`", "`id`", "UUID primary key; stable when a student number is corrected"),
         ("", "`full_name`, `person_type`, `status`", "Who they are and whether they may pass; `status` is CHECKed to four values"),
         ("", "`department_id` ON DELETE SET NULL", "A person outlives their department; deleting a department must not delete students"),
         ("`consent`", "`consent_policy_id` RESTRICT", "The text they agreed to, versioned and hashed; cannot be deleted while anyone relies on it"),
         ("", "`granted_at`, `withdrawn_at`", "The valid window; a CHECK forbids a negative one"),
         ("", "`method`, `granted_by`, `evidence_ref`", "An officer asserting a paper consent has to be attributable"),
         ("`enrolment_session`", "`consent_id` NOT NULL", "The lawful basis, structurally unavoidable"),
         ("", "`officer_id` SET NULL", "The actor, kept after they leave the institution"),
         ("", "`state`", "`open`, `submitted`, `approved`, `rejected`, `expired` - the batch state machine"),
         ("`enrolment_review`", "`reason`", "`inconsistent_batch` or `possible_duplicate` - the two things a machine refuses to decide"),
         ("", "`detail` jsonb", "The evidence snapshot that outlives the photos"),
         ("", "`reviewer_id`, `decision_note`", "Who ruled, and in one sentence why"),
         ("`face_template`", "`embedding vector(512)`", "The identity itself, as a point on a sphere"),
         ("", "`template_sha256` UNIQUE", "Integrity of the stored vector, and a guard against accidental duplicates"),
         ("", "`model_version_id` RESTRICT", "A vector is only meaningful with the model that made it"),
         ("", "`status`", "`active`, `retired`, `revoked` - revocation is immediate, deletion is not"),
         ("`verification_event`", "`event_uuid` UNIQUE", "Idempotency: a device retrying an upload must not double-count a crossing"),
         ("", "`score`, `runner_up_score`, `margin`", "The decision and its justification, readable without the image"),
         ("", "`policy_id` RESTRICT", "Exactly which threshold was in force - the column that makes an appeal answerable"),
         ("", "`decision`, `reason`", "`allow`/`deny`/`review` plus the specific code that produced it"),
         ("", "`offline`, `latency_ms`", "Whether the decision was made on the device, and how slow the gate was")],
        [1.45, 2.25, 3.2],
        size=8.0,
    )
    p(doc, "Two of these columns are the ones people skip and then regret. `policy_id` means an appeal can "
            "be answered with the threshold that was actually in force, not the one in force today. "
            "`event_uuid` means a flaky network at a gate cannot turn one crossing into three, which "
            "would otherwise show up as a student apparently entering the building three times in a "
            "second during an incident review.")

def part_five(doc):
    h1(doc, "V", "The three paths through the system")
    lead(doc, "Three ways a person becomes or proves an identity. Each is traced here as a sequence "
              "of requests, so the document can be read beside a terminal.")

    # ------------------------------------------------------------------ 30
    h2(doc, "30", "Path 1: kiosk enrolment (three to five live frames)")
    p(doc, "A student stands in front of a kiosk, signs the consent on screen, and is guided through "
            "captures until enough good frames exist. The server holds the accepted embeddings for the "
            "session in memory, averages them, and writes one template.")
    numbered(doc, [
        "`POST /v1/enrolments` with the consent policy code. The server records a `consent` row and "
        "opens an `enrolment_session` that points at it. There is no way to start without one.",
        "`POST /v1/enrolments/{id}/samples/frame` once per capture. Each frame is analysed: quality "
        "measured, embedding computed. A rejected frame is recorded with its reasons and does not "
        "enter the average.",
        "Repeat until three to five samples are accepted. A sixth is refused with `enough_samples` rather "
        "than silently averaged in.",
        "`POST /v1/enrolments/{id}/submit`. The server averages the accepted embeddings, re-normalises, "
        "runs a duplicate check and writes the template.",
        "The session service forgets the embeddings. They exist in memory for the length of the flow and "
        "nowhere else.",
    ])
    p(doc, "The response to a capture is where the product lives, because it is the only moment the "
            "student is still standing there:")
    code(doc, """
{
  "accepted": false,
  "score": 0.5714,
  "reasons": ["blur", "yaw"],
  "skipped": ["occlusion"],
  "accepted_total": 2,
  "guidance": "Hold still and keep the camera steady"
}
""", "POST /v1/enrolments/{id}/samples/frame - a rejected capture")
    p(doc, "Every failed reason is returned, not just the first, so the guidance can address the most "
            "actionable one and the console can show the rest. `skipped` is not noise: it says the "
            "occlusion check never ran, which is different from it passing, and is the same principle as "
            "the liveness rule in section 15.")
    h3(doc, "30.1  Why three, and why not six")
    p(doc, "Three accepted frames is the minimum at which a single bad capture can be outvoted - the "
            "centroid of two vectors that disagree is exactly the 0.707 trap from section 7.5. Five is "
            "where the marginal gain flattens: additional frames from the same pose and lighting add "
            "little, and asking a student for more attempts in a busy corridor is a usability cost with "
            "no accuracy return. Variety beats count, which is why the batch path (section 31) exists "
            "for the case where variety can actually be arranged.")

    # ------------------------------------------------------------------ 31
    h2(doc, "31", "Path 2: batch enrolment and the review queue", new_page=True)
    p(doc, "An enrolment officer photographs a student on a proper camera, twenty to thirty deliberately "
            "varied shots, and uploads the folder. The officer is not the subject: every request names "
            "both, and a registrar role is required.")
    numbered(doc, [
        "`POST /v1/admin/people` - a student number resolves to one identity, with a natural key so it "
        "cannot be created twice.",
        "`POST /v1/admin/enrolments` - opens a session for that person, with the consent the officer "
        "recorded and an `evidence_ref` for the paper form.",
        "`POST /v1/admin/enrolments/{id}/photos` - up to 40 photos per request, in chunks of eight from "
        "the console. Each photo gets a verdict; one bad photo never fails the batch.",
        "`POST /v1/admin/enrolments/{id}/submit` - coverage is reported, the robust template is built, "
        "and either a template is written or the batch is parked for review.",
    ])
    h3(doc, "31.1  Per-photo verdicts, and why the count is not the metric")
    code(doc, """
{
  "photos": [
    {"name": "front.jpg",  "accepted": true,  "duplicate_of": null, "reasons": []},
    {"name": "left.jpg",   "accepted": true,  "duplicate_of": null, "reasons": []},
    {"name": "left2.jpg",  "accepted": false, "duplicate_of": 1,    "reasons": ["near_duplicate"]},
    {"name": "door.jpg",   "accepted": false, "duplicate_of": null, "reasons": ["yaw"]}
  ],
  "accepted_this_batch": 2,
  "duplicates_this_batch": 1,
  "coverage": {"have": ["light:even", "pitch:level", "yaw:centre", "yaw:left"],
               "missing": ["yaw:right", "2 of light:dark, light:even, light:bright"],
               "complete": false}
}
""", "POST /v1/admin/enrolments/{id}/photos - the verdicts that drive the console")
    p(doc, "`duplicate_of: 1` means photo index 1, not row 1 - the operator needs to know which frame to "
            "delete, and the console highlights it. A near-duplicate is not an error: it is a wasted slot "
            "that inflates the accepted count without adding coverage, which is why it is dropped rather "
            "than accepted.")
    h3(doc, "31.2  The two things a machine refuses to decide")
    table(
        doc,
        ["Trigger", "What the submit returns", "What the registrar sees"],
        [("Photos disagree about who the person is (more than 40% fall below 0.50 cosine to the medoid)",
          "`409 inconsistent_batch` with a review id and per-photo evidence",
          "Each photo numbered, with its cosine to the anchor photo, and which ones agreed"),
         (("The template matches someone already enrolled at 0.50 or above"),
          "`409 possible_duplicate` with names and scores",
          "The matching people, their scores, and a note that no template was created")],
        [2.3, 2.2, 2.4],
        size=8.2,
    )
    p(doc, "The second row changed during development, and the change is worth recording. The original "
            "behaviour created the new template and warned; a registrar rejecting the batch afterwards "
            "would have left the student with no working template at all, because submit retires the "
            "previous one. Now nothing is written until a human rules, so rejection is clean and "
            "approval is the only path that creates a template.")
    h3(doc, "31.3  The review state machine")
    table(
        doc,
        ["From", "Event", "To", "What changes"],
        [("session `open`, review none", "submit is refused by a rule", "session `open`, review `open`", "A review row with an evidence snapshot"),
         ("review `open`", "approve by registrar", "review `approved`, session `submitted`", "Template created; for a duplicate, both templates stay live with a warning"),
         ("review `open`", "reject by registrar", "review `rejected`, session `rejected`", "No template; further photo uploads are refused"),
         ("review `open`", "further photos uploaded", "unchanged", "Allowed - the operator may fix the batch and submit again"),
         ("review `approved` or `rejected`", "any decision again", "409 `review_closed`", "Decisions are not reversible in place")],
        [1.9, 1.7, 1.9, 2.4],
        size=8.2,
    )
    p(doc, "A note is required on both decisions, at least three characters, because the person answering "
            "the appeal months later was not in the room. Only `registrar` and `security_admin` may decide; "
            "an enrolment officer can capture a batch and cannot rule on one. That separation is the "
            "control that stops a single member of staff from enrolling whoever they like.")
    measured(doc, "Exercised live against the running API with real weights: a second person's batch of "
                  "the same face produced `409 possible_duplicate` naming the match at cosine 1.00, the "
                  "row appeared in the queue, approval created the template, and both templates then "
                  "stayed live with the margin warning. A third session was rejected: the session closed "
                  "as `rejected` and further uploads were refused with `409 session_not_open`.")

    # ------------------------------------------------------------------ 32
    h2(doc, "32", "Path 3: verification at the gate", new_page=True)
    p(doc, "The path with a queue behind it. One frame, one decision, everything recorded.")
    numbered(doc, [
        "The device posts the frame (or, in the edge design, the embedding) with an idempotency uuid.",
        "The frame is decoded under the limits from section 12, then analysed: detect, align, measure, "
        "embed.",
        "Quality is judged. If it is not accepted, the gate score is forced to zero, so a blurred frame "
        "cannot average its way past `min_quality`.",
        "The gallery is searched, top five by cosine.",
        "The policy is applied in order: quality, liveness availability, liveness, challenge, threshold, "
        "margin.",
        "The event is recorded with the score, the runner-up, the gap, the policy id, the latency and "
        "whether it was offline.",
        "The response carries the decision, the reason, the person (only when allowed) and the measured "
        "quality, so the gate can show a message the student can act on.",
    ])
    code(doc, """
{
  "decision": "allow",
  "reason": "ok",
  "person_id": "11111111-1111-4111-8111-111111111111",
  "score": 0.9841,
  "runner_up": 0.3112,
  "margin": 0.6729,
  "event_id": "...",
  "latency_ms": 289,
  "quality": {"accepted": true, "score": 0.8571, "reasons": [], "skipped": ["occlusion"],
              "measured": {"blur_variance": 211.4, "yaw_deg": 3.1, "brightness": 128.7}},
  "liveness": {"score": null, "source": "pad_not_configured"},
  "model": "4c06341c33c2"
}
""", "POST /v1/verify/frame with the default policy")
    p(doc, "Read the response carefully: the decision is `allow` even though liveness is null, because "
            "the default policy in this build has no PAD model and the frame path reports "
            "`review` for an unmeasured score. This shape is from a run with the development liveness "
            "bypass enabled, which is why the audit record for such a decision carries "
            "`liveness_source: dev_bypass`. In the default configuration the same response would read "
            "`\"decision\": \"review\", \"reason\": \"liveness_unavailable\"`, and a guard would look at "
            "the person rather than the model.")
    h3(doc, "32.1  Offline")
    p(doc, "A gate with no network still has to open. The design has the device hold a cached gallery "
            "(`edge_gallery`), decide locally, and upload the events when connectivity returns with "
            "`offline=true`. The idempotency uuid is what makes the retry safe: the same crossing "
            "uploaded three times is one row, because `event_uuid` is UNIQUE. This path is designed and "
            "partly implemented (the flag, the sync batch table, the unique key); the device application "
            "that would use it is not built.")

    # ------------------------------------------------------------------ 33
    h2(doc, "33", "What a person sees when it fails", new_page=True)
    p(doc, "Error design is not decoration. At a barrier, a message that does not tell the student what "
            "to do differently turns into a queue, and a queue turns into an override, and an override "
            "habit turns into a gate that is not really a gate.")
    table(
        doc,
        ["Reason", "What happened", "Message to show"],
        [("`no_face`", "Nothing resembling a face was found", "Stand in front of the camera and look up"),
         ("`ambiguous_frame`", "Two faces of similar size", "One person at a time, please"),
         ("`poor_quality`", "The frame failed a capture check", "Hold still / move closer / avoid the window glare"),
         ("`below_threshold`", "The best match was below policy", "Card required - or visit the office to re-enrol"),
         ("`no_match`", "The gallery returned nothing", "Card required"),
         ("`ambiguous_match`", "Two enrolled people look this alike", "Card required; the guard has been notified"),
         ("`liveness_unavailable`", "No PAD score was produced", "Card required - nothing is wrong with you"),
         ("`liveness_failed`", "A presentation attack was detected", "Card required"),
         ("`challenge_failed`", "The blink or turn did not complete", "Try again and follow the prompt")],
        [1.55, 2.35, 3.0],
        size=8.2,
    )
    why(doc, "A false reject costs the institution a queue and costs the student a little dignity, and it "
             "happens most often to exactly the people whose faces the model has seen least: new students, "
             "visitors, and anyone whose appearance differs from the training population. The message is "
             "part of the fairness story, not a UX detail.")

def part_six(doc):
    h1(doc, "VI", "What we know, and what we do not")
    lead(doc, "A guide that only lists successes is a sales document. This part separates measurements "
              "from expectations, and then does the one calculation a deployment rests on.")

    # ------------------------------------------------------------------ 34
    h2(doc, "34", "The measurements")
    p(doc, "Every number below was produced on the machine that generated this document - twelve cores, "
            "no GPU, ONNX Runtime 1.24 - and the right-hand column says how to reproduce or doubt it.")
    table(
        doc,
        ["Measurement", "Value", "How it was obtained"],
        [("Same face, rotated and recompressed twice", "cosine 0.984", "`python -m vision.smoke samples/face.jpg`, real weights"),
         ("Held-out capture against a 19-photo batch template", "cosine 0.992", "Live HTTP run of the batch flow"),
         ("Verification round trip, CPU", "267-330 ms", "`/v1/verify/frame` over HTTP, repeated"),
         (("Verification latency (single run)"), "289 ms", "Batch-flow verification including upload"),
         ("Batch of 31 synthetic variations", "19 accepted, 4 yaw, 2 blur, 6 duplicate", "Real weights, chunked upload"),
         ("Same batch: coverage", "complete", "`domain/batch.coverage()` on the stored quality"),
         ("Duplicate that was caught", "cosine >= 0.995", "Identical and re-encoded copies in the batch"),
         ("Backend suite against PostgreSQL 16.15 + pgvector", "111 passed", "`FACEGATE_STORE=postgres python -m pytest backend/tests`"),
         ("Vision suite, including real-weight tests", "58 passed", "`python -m pytest vision/tests`"),
         ("Training metric functions", "8 passed", "`python -m pytest training/tests`"),
         ("Schema check", "37 tables, 290 columns, 0 errors", "`python db/schema_check.py`"),
         ("Model pack", "174.4 MB recogniser, 16.9 MB detector", "`models/manifest.json`, SHA-256 pinned")],
        [2.55, 1.95, 2.4],
        size=8.2,
    )
    h3(doc, "34.1  What the batch run actually means")
    p(doc, "The 31-photo experiment is a real end-to-end run, and the numbers are real, but it must be "
            "read for what it is: synthetic variations of a single face. Synthetic rotation in the image "
            "plane is read as yaw by the landmark proxy, so the four `yaw` refusals say the gate works, "
            "not that real head turns distribute the way the bins assume. The six near-duplicates are a "
            "genuinely useful result - they prove the duplicate rule fires on re-encodes - and they also "
            "mean the batch has fewer *independent* photos than its count suggests, which is exactly the "
            "failure the rule exists to prevent.")
    p(doc, "The honest summary: the pipeline runs end to end on real weights, the guard rails fire, "
            "and the coverage and duplicate rules behave as designed. The thresholds inside those rules "
            "have not seen a real campus dataset, and section 36 is about what that costs.")

    # ------------------------------------------------------------------ 35
    h2(doc, "35", "What is not verified", new_page=True)
    p(doc, "In the order a reviewer should care about them:")
    numbered(doc, [
        "No browser has opened the console. It is served, its assets resolve, `node --check` passes "
        "and its content security policy is asserted by a test, but nobody has clicked through it. "
        "Expect layout and focus-order roughness, not API faults.",
        "No presentation attack detection. The buffalo_l pack has no PAD model, so liveness is `null` "
        "and decisions on frames are `review` by default. This is a product gap, not a stub: the policy "
        "already routes an unmeasured score to a human.",
        "The training notebook has never been run. No GPU and no consented campus dataset here. Its "
        "metric functions are unit tested and its code cells compile, but no learning curve in this "
        "document is a measurement of this project's training run.",
        "The quality thresholds are uncalibrated. Blur at 120, yaw at 25 degrees, brightness 45-215 are "
        "defensible starting points and nothing more. They were deliberately not tuned to the one sample "
        "image in the repository, because tuning to it would be fitting to a face, not to a population.",
        "The mixed-identity branch was proven by tests, not live. One face image exists on this machine, "
        "so a genuinely two-person batch could not be built without fabricating one.",
        "The Android application and the PWA are designed, not scaffolded. Nothing on a real gate "
        "device has run offline.",
        "The `enrolment_review` table is absent from an existing `facegate` database volume. It is in "
        "`db/schema.sql` and in the scratch database the suite ran on; an older volume needs the schema "
        "applied again, or its own database.",
    ])
    callout(doc, "One broken fixture", "`samples/astronaut.png` is 14 bytes of the text '404: Not Found' "
                              "- a failed download committed by accident. Nothing references it. It is "
                              "listed here rather than quietly deleted because the fix is the owner's "
                              "call: remove it, or replace it with a real test image.", fill=WARN_FILL,
            color="C58B1B")

    # ------------------------------------------------------------------ 36
    h2(doc, "36", "Choosing the threshold: the calculation that decides the deployment", new_page=True)
    p(doc, "The default in this repository is a threshold of 0.42, a margin of 0.05 and a PAD threshold of "
            "0.60. Those are starting values. The number a real gate uses has to come from three things: "
            "a distribution of genuine and impostor scores measured at that gate, a target false accept "
            "rate chosen by the institution, and an honest estimate of the traffic.")
    h3(doc, "36.1  The false accepts are the ones that get counted")
    p(doc, "A false accept rate is per comparison, so the daily count is the rate multiplied by the "
            "number of crossings. At forty thousand crossings a day on one campus:")
    table(
        doc,
        ["FAR", "False accepts per day", "Verdict"],
        [("1 in 100", "400", "The gate is decoration"),
         ("1 in 1,000", "40", "Unusable; the security office will notice within a week"),
         ("1 in 10,000", "4", "Still a lot of people entering who should not"),
         ("1 in 100,000", "0.4", "One every few days - the realistic target for a campus"),
         ("1 in 1,000,000", "0.04", "One a month; usually bought with a painful false reject rate")],
        [1.3, 2.0, 3.6],
        size=8.4,
        center=(0, 1),
    )
    p(doc, "This table is the reason '99% accurate' is a meaningless claim for a gate. Ninety-nine "
            "percent sounds excellent and corresponds, depending on what is being counted, to forty or "
            "four hundred people a day walking through a door they should not. Accuracy figures have to "
            "be stated as a false accept rate at a stated operating point, and a false reject rate beside "
            "it.")
    h3(doc, "36.2  The trade you are actually making")
    p(doc, "Moving the threshold up lowers false accepts and raises false rejects. At some point the "
            "queue becomes long enough that the guard starts waving people through, and the effective "
            "false accept rate of the *system* - model plus human - rises above what the measurement "
            "suggested. This is the single most under-modelled effect in deployed biometrics, and it is "
            "why the false reject rate has to be kept inside a range the guards can actually absorb.")
    p(doc, "A defensible procedure, in order:")
    numbered(doc, [
        "Run in shadow mode at the real gate for at least two weeks and record every score.",
        "Label a sample of the crossings - the enrolled person's own attempts are genuine; deliberately "
        "run staff against the gate to collect impostor scores.",
        "Compute the ROC with `training/metrics.py` and pick the threshold that gives the FAR the "
        "institution asked for, then read off the FRR at that point.",
        "Check that the FRR is inside the queue budget. If it is not, the fix is capture quality, not "
        "a different threshold.",
        "Set the margin so that the residual ambiguous cases route to review rather than to a guess.",
        "Write both numbers into `decision_policy`, with the model version, so the record says what was "
        "in force.",
        "Re-measure after any model change, camera change or lighting change at that gate.",
    ])
    why(doc, "The threshold is a policy decision, not a tuning parameter. It belongs in a table with an "
             "effective date and an owner, not in an environment variable that someone changes on a Friday "
             "afternoon. That is why `decision_policy` exists and why every verification event points at "
             "the policy row it used.")


def part_seven(doc):
    h1(doc, "VII", "People")
    lead(doc, "Three sections about the parts of this system that are not technical, and that decide "
              "whether it is acceptable.")

    # ------------------------------------------------------------------ 37
    h2(doc, "37", "Privacy and consent, as engineering rather than policy")
    p(doc, "A privacy policy that says 'we store your face template securely for as long as necessary' is "
            "unenforceable. What makes this system defensible is that four statements are represented in "
            "structures that cannot be bypassed.")
    table(
        doc,
        ["Statement", "Structural guarantee"],
        [("We only enrol people who consented", "`enrolment_session.consent_id` is NOT NULL; consent is a row pointing at a versioned text with its hash"),
         ("You can withdraw at any time", "`DELETE /v1/me/biometrics` calls `fn_withdraw_consent()`, which revokes templates in the same transaction"),
         ("We keep raw images for thirty days", "`fn_purge_due_images()` marks and deletes on schedule; the review snapshot is designed to survive the purge"),
         ("We do not store photographs of every crossing", "`verification_event.image_asset_id` is nullable and set only when retention was separately consented"),
         ("Staff cannot browse faces", "RLS on `face_template`: the subject sees metadata, never the vector; registrars see what enrolment requires")],
        [2.15, 4.75],
        size=8.4,
    )
    p(doc, "Two deliberate omissions are worth naming. The system does not store inferred attributes - no "
            "age, no gender, no emotion - because the model does not produce them and the schema has no "
            "column for them. And the raw images are opt-in separately from the template, so a student "
            "can be enrolled and matched without any photograph of them being retained beyond the thirty "
            "days it takes to prove the enrolment was valid.")
    why(doc, "Biometric data is special-category data in most privacy regimes, and the consequences of a "
             "breach are not reversible the way a password reset is: a template that leaks identifies "
             "someone permanently. The encryption key, the retention timer and the withdrawal path are "
             "the three controls that make the risk proportionate, and all three are code paths, not "
             "promises.")

    # ------------------------------------------------------------------ 38
    h2(doc, "38", "Fairness: the number that does not appear in a headline", new_page=True)
    p(doc, "Recognition models are less accurate for some faces than for others, for the simple reason "
            "that training data is unevenly distributed across populations. The academic literature has "
            "documented this for years across gender, age and skin tone. The engineering response is not "
            "to assert fairness but to measure it.")
    p(doc, "`training/metrics.py` includes the measurement: `cohort_gap()` takes per-cohort operating "
            "points and returns the largest difference in true accept rate between any two groups. That "
            "is the number to publish beside the headline accuracy, because it answers the question "
            "people actually ask - 'does this work as well for me as for the person in front of me in "
            "the queue'.")
    h3(doc, "38.1  What the system already does about it")
    bullets(doc, [
        "Thresholds are per decision policy, not per person, so there is no path for a group-specific "
        "threshold to be introduced quietly.",
        "The margin rule routes the ambiguous cases to a human rather than to a coin flip, and "
        "lookalike pairs are exactly where cohort differences concentrate.",
        "Shadow mode collects the real distribution at that gate, including the people the model "
        "handles worst, without refusing any of them.",
        "The override path records the reason and the people involved, so a fairness audit can start "
        "from the incidents rather than from a survey.",
    ])
    p(doc, "What it does not do yet: there is no cohort tag anywhere in the schema, by design - "
            "collecting ethnicity in order to measure fairness is itself a risk, and the decision belongs "
            "to the institution with its ethics review, not to the schema. The practical compromise is "
            "to measure the gap on the data the institution already holds (faculty, year, gender if "
            "recorded for other purposes) and to treat a large gap as a blocker for enforcement, not a "
            "line in the appendix.")

    # ------------------------------------------------------------------ 39
    h2(doc, "39", "The human in the loop", new_page=True)
    h3(doc, "39.1  Overrides are a feature, and a measurement")
    p(doc, "`gate_override` attaches a human decision to one verification event, with a reason code from "
            "a closed set and a required note for the two reasons that need justifying. The override is "
            "recorded as data, not as an exception: a gate where a particular guard overrides at a high "
            "rate is a gate with a calibration problem, and the override table is the instrument that "
            "reveals it.")
    h3(doc, "39.2  What the registrar does, and why a machine does not")
    p(doc, "The review queue exists because two questions have no defensible automatic answer: are "
            "these photos of one person, and are these two people genuinely different. Both are "
            "questions about the world that a human can answer from evidence and a model cannot answer "
            "from geometry. Automating them would produce confident errors that are discovered months "
            "later, at a gate, in front of a queue.")
    h3(doc, "39.3  When something goes wrong")
    p(doc, "Three failure classes, each with a different first move. A false accept is a security "
            "incident: pull the event, the policy and the template, verify the audit chain from the last "
            "known-good record, and check whether the matched template was enrolled from a suspicious "
            "batch. A false reject pattern is a calibration problem: sample the events for one gate and "
            "one lighting condition, and look at the measured quality before touching the threshold. A "
            "mass refusal is an infrastructure problem: check the model hashes in `/readyz` before "
            "anything else, because a half-downloaded model produces plausible scores that are simply "
            "wrong.")
    p(doc, "The audit chain matters most in the first case. Because it is append-only and linked, the "
            "first broken record bounds what an attacker could have touched - everything before it is "
            "provably what it claims to be. Without that, an incident review is a conversation about "
            "what people remember.")


def part_eight(doc):
    h1(doc, "VIII", "Where to go next")
    h2(doc, "40", "The order of work")
    p(doc, "In the order the work should actually happen, with the reason each item is where it is.")
    table(
        doc,
        ["#", "Work", "Why it comes here"],
        [("1", "Run the console in a browser against a real batch", "Cheapest way to find the rough edges; everything behind it already works"),
         ("2", "Collect 30 real photos of a consenting volunteer, 5 people if possible", "The batch thresholds are the only rules that have never seen real data"),
         ("3", "Run the notebook on Colab with that data", "Turns the learning-curve section from expectation into measurement"),
         ("4", "Calibrate the quality gate at a real gate in shadow mode for two weeks", "Produces the genuine/impostor distribution the threshold needs"),
         ("5", "Set `decision_policy` from the measured ROC", "The step that turns a default into a policy"),
         ("6", "Add a PAD model, or accept that the gate is card-plus-face indefinitely", "Without it, a photograph passes whenever a human is not watching"),
         ("7", "Measure the cohort gap on data the institution already holds", "Fairness is a blocker for enforcement, not an appendix"),
         ("8", "Build the offline device path and the sync batch", "The designed answer exists; the device application does not"),
         ("9", "Replace the non-commercial model licence before any commercial use", "A licence problem discovered at scale is expensive"),
         ("10", "Add migrations (Alembic) once the schema settles", "`schema.sql` is the source of truth until then, and the check script is the guard")],
        [0.35, 3.1, 3.45],
        size=8.2,
        center=(0,),
    )
    p(doc, "The ordering is deliberate: the first five items are all about turning assumptions into "
            "measurements, and none of them needs new architecture. The sixth is the only one that "
            "changes what the product can claim, and it should be decided before enforcement, not "
            "after.")

def appendix_a(doc):
    h1(doc, "A", "Mathematics you need", eyebrow="APPENDIX A")
    p(doc, "Six ideas, each in a page, each with the arithmetic written out. If you can follow these "
            "you can follow every quantitative claim in this guide.")

    h2(doc, "A.1", "Vectors and the dot product")
    p(doc, "A vector is an ordered list of numbers. [1, 0] is a vector with two components; [0.12, "
            "-0.03, ..., 0.88] with 512 components is the kind of vector this system compares. The dot "
            "product multiplies component by component and adds:")
    formula(doc, "a . b = a1*b1 + a2*b2 + ... + an*bn")
    p(doc, "For a = [1, 2, 3] and b = [4, 5, 6], the dot product is 4 + 10 + 18 = 32. That single number "
            "is large when the two vectors point the same way and small or negative when they do not, "
            "which is what makes it useful for comparing things.")

    h2(doc, "A.2", "Norms and normalisation")
    p(doc, "The norm of a vector is its length, the square root of the sum of the squares of its "
            "components. For [3, 4] that is 5, because 9 + 16 = 25. Normalising divides every component "
            "by the norm, giving a vector of length exactly 1: [0.6, 0.8]. Every embedding in this "
            "system is normalised before it is stored, so every one of them lies on the surface of a "
            "unit sphere.")

    h2(doc, "A.3", "Cosine similarity")
    p(doc, "Divide the dot product by both norms and you have the cosine of the angle between the "
            "vectors. For unit vectors the division is by 1, so the cosine is just the dot product - "
            "which is why the code can call `np.dot` and mean 'cosine'.")
    formula(doc, "|a - b|^2 = (a - b) . (a - b) = |a|^2 + |b|^2 - 2(a . b) = 2 - 2cos(a, b)")
    p(doc, "The last line is the identity quoted in section 7.3: for unit vectors, Euclidean distance "
            "is a monotone function of cosine, so ranking by one is ranking by the other. Cosine is "
            "preferred because it is bounded and interpretable: -1 to 1, with a clear meaning at each end.")

    h2(doc, "A.4", "Softmax")
    p(doc, "Softmax turns arbitrary scores into a probability distribution: exponentiate each score, "
            "then divide by the total. For scores [2, 1, 0] the exponentials are [7.39, 2.72, 1.00], the "
            "total is 11.11, and the probabilities are [0.665, 0.245, 0.090]. The largest score keeps the "
            "largest probability, and the scale factor s in ArcFace controls how sharply it does so: "
            "multiplying the scores by 64 makes the distribution almost a one-hot vector.")

    h2(doc, "A.5", "Cross-entropy and the number ln(C)")
    formula(doc, "L = -log( p(correct class) )")
    p(doc, "Cross-entropy penalises the probability the model assigned to the right answer. If it says "
            "0.9 and the answer is right, the loss is 0.105. If it says 0.5, the loss is 0.693. If it "
            "spreads its probability evenly over C classes, every class gets 1/C and the loss is "
            "-log(1/C) = ln(C). For 500 identities that is 6.21, and it is the value a loss curve starts "
            "at before the network has learned anything - which is exactly what section 9.2 means by "
            "'starts at ln(C) and barely moves'.")

    h2(doc, "A.6", "Gradient descent")
    p(doc, "The derivative of a function tells you which way it is going and how steeply. Gradient "
            "descent takes a step in the opposite direction, because that is downhill. Section 9.1 walks "
            "through x^2 in four steps; the same rule, applied to millions of parameters at once, is all "
            "that training a neural network is. Everything else - momentum, Adam, weight decay, cosine "
            "schedules - is a refinement of how the step size is chosen.")

    h2(doc, "A.7", "Singular value decomposition, in words")
    p(doc, "An SVD factorises a matrix into three parts: a rotation, a scaling along axes, and another "
            "rotation. In section 6.2 it is used to find the best rotation between two point clouds: the "
            "two rotations from the decomposition tell you how the clouds are oriented relative to each "
            "other, and the scaling values tell you how the scale differs. The sign correction is there "
            "because a rotation and its mirror image are otherwise indistinguishable from the numbers, "
            "and a mirrored face is not a face.")


def appendix_b(doc):
    h1(doc, "B", "Exercises", eyebrow="APPENDIX B")
    p(doc, "Ten questions that check whether the ideas landed. Answers follow, with the reasoning, "
            "because the reasoning is the point.")
    numbered(doc, [
        "A colour image is 112 x 112. How many byte values does it contain?",
        "At a detection size of 480 with three strides and two anchors per cell, how many candidate "
        "positions does the detector evaluate?",
        "Compute the cosine of a = [0.6, 0.8, 0] and b = [0, 0, 1].",
        "Three embeddings are mutually perpendicular unit vectors. What is the cosine between their "
        "normalised centroid and any one of them?",
        "A model file is 174,383,860 bytes of float32 weights. Roughly how many parameters is that?",
        "A campus sees 40,000 crossings a day. How many false accepts per day at FAR 1e-4?",
        "A batch has 10 photos; 5 of them fall below 0.50 cosine to the medoid. What does submit do?",
        "Policy: threshold 0.42, margin 0.05. Candidates score 0.55 and 0.52. What is the decision?",
        "A classifier over 500 identities is freshly initialised. What loss should its first epoch "
        "report, and what does a much higher value suggest?",
        "Why does editing row 3 of the audit table invalidate every row after it?",
    ])

    h2(doc, "B.1", "Answers", new_page=True)
    rows = [
        ("1", "37,632", "112 x 112 x 3 channels. Each pixel has one byte per channel, 0-255."),
        ("2", "9,450", "60x60x2 = 7,200 at stride 8, 30x30x2 = 1,800 at 16, 15x15x2 = 450 at 32."),
        ("3", "0", "The dot product is 0.6x0 + 0.8x0 + 0x1 = 0, so the angle is 90 degrees - perpendicular, as different as two unit vectors get without being opposites."),
        ("4", "0.577", "1/root-3, because the centroid normalises to (a+b+c)/root-3 and its dot with a is 1/root-3. Still above the 0.42 threshold - which is why the medoid rule exists."),
        ("5", "About 43.6 million", "Divide by 4: four bytes per float32 weight."),
        ("6", "Four", "40,000 x 0.0001. This is why the target is nearer 1e-5."),
        ("7", "It raises `inconsistent_batch` and parks the batch for review", "Half the photos disagree, which exceeds the 40% ceiling, even though five photos would be enough to keep. The reviewer decides."),
        ("8", "Review, reason `ambiguous_match`", "Best 0.55 clears 0.42, but the gap to 0.52 is 0.03 and the margin requires 0.05."),
        ("9", "About ln(500) = 6.21", "A higher value suggests a bug: probabilities cannot average worse than uniform while being a valid distribution, so a loss above ln(C) usually means the inputs or labels are wrong."),
        ("10", "Because its hash is inside the next row's payload", "The chain is prev_hash-linked: row 4 signs row 3's hash, so changing row 3 changes row 4's expected payload, and so on to the head. `verify()` reports the sequence number of the first mismatch."),
    ]
    table(doc, ["#", "Answer", "Why"], rows, [0.35, 2.1, 4.45], size=8.2, center=(0,))


def appendix_c(doc):
    h1(doc, "C", "Command reference", eyebrow="APPENDIX C")
    p(doc, "Everything needed to run, test and rebuild the project, in the order you will need it.")
    h3(doc, "C.1  Run the API with no database")
    code(doc, """
pip install -r backend/requirements.txt
cd backend
uvicorn app.main:app --reload          # http://127.0.0.1:8000/docs  and  /console
""")
    h3(doc, "C.2  Fetch the models and prove the recogniser works")
    code(doc, """
python -m vision.models --fetch        # 288 MB pack into models/, SHA-256 pinned
python -m vision.smoke samples/face.jpg
""")
    h3(doc, "C.3  Run the tests")
    code(doc, """
python -m pytest                       # 177 tests
python -m pytest vision/tests          # vision only, including real weights
FACEGATE_STORE=postgres \\
  DATABASE_URL='postgresql+psycopg://facegate:facegate@localhost:5432/facegate' \\
  python -m pytest backend/tests       # the same suite against PostgreSQL
""")
    p(doc, "If a Docker volume already holds an older schema, point the run at its own database "
            "rather than dropping anything:")
    code(doc, """
MSYS_NO_PATHCONV=1 docker compose exec db psql -U facegate -d facegate \\
  -c 'CREATE DATABASE facegate_verify OWNER facegate;'
MSYS_NO_PATHCONV=1 docker compose exec db psql -U facegate -d facegate_verify \\
  -v ON_ERROR_STOP=1 -f /schema/schema.sql
MSYS_NO_PATHCONV=1 docker compose exec db psql -U facegate -d facegate_verify \\
  -v ON_ERROR_STOP=1 -f /schema/seed.sql
""")
    h3(doc, "C.4  Rebuild the generated artefacts")
    code(doc, """
python db/schema_check.py              # schema integrity, normal form, SQL grammar
python build_design_docx.py            # FaceGate-System-Design.docx
python build_db_docx.py                # FaceGate-Database-Design.docx
python build_guide_docx.py             # FaceGate-Complete-Guide.docx (this document)
python training/build_notebook.py      # notebooks/finetune_arcface_colab.ipynb
bash diagrams/render.sh                # every diagram from its .mmd source
""")
    h3(doc, "C.5  The flows, in one screen each")
    code(doc, """
# batch enrolment (dev auth: headers instead of a token)
curl -X POST localhost:8000/v1/admin/people -H 'X-Roles: registrar' \\
  -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222' \\
  -H 'Content-Type: application/json' \\
  -d '{"full_name": "Semira Bekele", "student_no": "S-9001"}'

curl -X POST localhost:8000/v1/admin/enrolments -H 'X-Roles: registrar' \\
  -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222' \\
  -H 'Content-Type: application/json' \\
  -d '{"person_id": "<id>", "evidence_ref": "FORM-9001"}'

curl -X POST localhost:8000/v1/admin/enrolments/{id}/photos -H 'X-Roles: registrar' \\
  -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222' \\
  -F files=@front.jpg -F files=@left.jpg -F files=@right.jpg

curl -X POST localhost:8000/v1/admin/enrolments/{id}/submit -H 'X-Roles: registrar' \\
  -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222'
""")


def appendix_d(doc):
    h1(doc, "D", "Glossary", eyebrow="APPENDIX D")
    p(doc, "Alphabetical, and broader than the vocabulary in section 3: this one includes the database, "
            "HTTP and operations terms the other parts use.")
    rows = [
        ("Alignment", "Warping a detected face so its five landmarks land on fixed positions, producing the 112 x 112 crop."),
        ("Anchor", "A reference box at a known grid position that a detector adjusts rather than predicting a box from nothing."),
        ("APCER", "Attack presentation classification error rate: the fraction of attacks accepted as genuine."),
        ("ArcFace", "A training loss that adds an angular margin to the correct class, producing embeddings whose angles encode identity."),
        ("Audit chain", "An append-only log where each record stores the previous record's hash, so any edit breaks every later record."),
        ("BCNF", "Boyce-Codd normal form: every determinant must be a candidate key."),
        ("BPCER", "Bona fide presentation classification error rate: the fraction of genuine attempts rejected."),
        ("Buffer over-read", "A class of bug where code reads past the end of an allocation. `distance2bbox` and the NMS loop are written to be index-safe."),
        ("CASCADE", "A foreign-key rule: deleting the parent deletes the children. Used where the child is meaningless alone."),
        ("Closed set", "An evaluation where every probe is assumed to be enrolled. Always flattering; never what a gate faces."),
        ("Cosine similarity", "The dot product of two normalised vectors; 1 means identical direction, 0 perpendicular."),
        ("Decompression bomb", "A small file that decodes into an enormous bitmap. Blocked by a pixel budget checked before decoding."),
        ("DET curve", "A detection error tradeoff plot: false reject rate against false accept rate, both on a probit scale."),
        ("Embedding", "The 512-d vector a recogniser outputs for one aligned face."),
        ("EER", "Equal error rate: the threshold where false accept and false reject rates are equal."),
        ("Enrolment", "Creating a template for a person, with consent, quality evidence and an audit trail."),
        ("EXIF orientation", "A flag in a photo saying 'display me rotated'. Must be applied before any geometry is computed."),
        ("FAR", "False accept rate: the fraction of impostor comparisons scoring above the threshold."),
        ("FRR", "False reject rate: the fraction of genuine comparisons scoring below the threshold."),
        ("Gallery", "The set of enrolled templates a probe is compared against."),
        ("HNSW", "Hierarchical navigable small world: an approximate nearest-neighbour graph index. Fast, and occasionally misses the true nearest neighbour."),
        ("Idempotency", "Sending the same request twice has the same effect as sending it once. Implemented here by a UNIQUE `event_uuid`."),
        ("Impostor", "A comparison between two different people, used to measure the false accept rate."),
        ("IoU", "Intersection over union: shared area divided by combined area, used to decide whether two boxes are the same face."),
        ("JSONB", "PostgreSQL's binary JSON type. Used here only for frozen evidence snapshots, never for queryable business data."),
        ("Landmark", "A point on a face. Five are used: two eyes, nose tip, two mouth corners."),
        ("Liveness", "A presentation-attack score. `null` in this build, which the policy treats as 'not measured', never as 'live'."),
        ("Margin", "Best score minus runner-up score. Below the policy margin, the answer is review rather than a guess."),
        ("Medoid", "The member of a set most similar to all the others. Used instead of a centroid when testing whether a batch is one person."),
        ("Normalisation", "Dividing a vector by its length so it has length 1. Done to every embedding before storage."),
        ("NMS", "Non-maximum suppression: keep the best detection, discard heavily overlapping ones, repeat."),
        ("ONNX", "An open format for neural network graphs, executed here by ONNX Runtime on CPU."),
        ("Open set", "An evaluation where probes may belong to nobody enrolled. The honest setting for a gate."),
        ("PAD", "Presentation attack detection: spotting photos, screens and masks. Not implemented in this build."),
        ("pgvector", "A PostgreSQL extension providing vector columns, distance operators and HNSW indexes."),
        ("Policy", "The decision rule set in force at a site: threshold, margin, PAD threshold, challenge requirement, minimum quality."),
        ("Probe", "The template of the person being verified right now."),
        ("Rank-1", "The fraction of probes whose nearest gallery item is the right identity. A closed-set metric unless stated otherwise."),
        ("RESTRICT", "A foreign-key rule: refuse to delete the parent while children exist. Used where the parent is evidence."),
        ("RLS", "Row-level security: policies inside PostgreSQL that restrict which rows a connection may read, independent of the application."),
        ("ROC", "Receiver operating characteristic: true accept rate plotted against false accept rate across thresholds."),
        ("SCRFD", "The face detector used here: single-stage, anchor-based, three strides, predicts boxes and five landmarks."),
        ("Shadow mode", "A gate that records decisions and does not act on them, used to gather real scores before enforcement."),
        ("Softmax", "Turns scores into probabilities by exponentiating and dividing by the total."),
        ("Template", "An embedding as stored, with an id, a model version and a status."),
        ("TAR@FAR", "True accept rate at a stated false accept rate. The standard accuracy claim for a security system."),
        ("3NF", "Third normal form: no repeating groups, no partial dependencies, no transitive dependencies."),
        ("Umeyama", "A closed-form solution for the rotation, scale and translation between two point sets, via an SVD."),
        ("Vector index", "A data structure that makes nearest-neighbour search sub-linear. HNSW here, over `vector(512)`."),
        ("WORM", "Write once, read many: storage that cannot be altered after writing. The audit mirror target."),
    ]
    table(doc, ["Term", "Meaning"], rows, [1.45, 5.45], size=8.0)


def appendix_e(doc):
    h1(doc, "E", "Reading, and where each idea came from", eyebrow="APPENDIX E")
    p(doc, "The techniques in this system are published work, and a reader who wants the primary sources "
            "should have them named rather than implied.")
    table(
        doc,
        ["Topic", "Where to read it"],
        [("ArcFace and the angular margin", "Deng et al., 'ArcFace: Additive Angular Margin Loss for Deep Face Recognition', CVPR 2019"),
         ("SCRFD detector", "Guo et al., 'Sample and Computation Redistribution for Efficient Face Detection', 2021"),
         ("The model pack used here", "InsightFace `buffalo_l` release; `models/manifest.json` pins the exact files and hashes"),
         ("Presentation attack detection", "ISO/IEC 30107-3, which defines APCER and BPCER as used in `training/metrics.py`"),
         ("Biometric performance testing", "ISO/IEC 19795, and the NIST FRVT reports for how TAR@FAR is actually quoted"),
         ("Approximate nearest neighbour search", "Malkov and Yashunin, 'Efficient and robust approximate nearest neighbor search using HNSW graphs', 2018"),
         ("Hash-chained logs", "Any treatment of tamper-evident logging; the construction here is the simple previous-hash chain"),
         ("The database style used here", "Third normal form as in any standard text on relational design; the specific rules are in section 24")],
        [1.9, 5.0],
        size=8.2,
    )
    p(doc, "Two practical notes. The model licence is non-commercial research, so a commercial deployment "
            "needs a different model or a licence - that is recorded in `model_version.licence` rather than "
            "left in someone's memory. And the accuracy figures quoted in the papers above are not the "
            "accuracy of this system at your gate: the population, the cameras, the lighting and the "
            "quality gate all intervene, which is the whole argument of section 36.")


def build():
    stats = summary(parse_schema())

    doc = Document()
    base = doc.styles["Normal"]
    base.font.name = "Calibri"
    base.font.size = Pt(9.8)

    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = Inches(0.8)
    sec.top_margin = sec.bottom_margin = Inches(0.75)

    part_cover(doc, stats)
    part_contents(doc)
    part_one(doc)
    part_two_a(doc)
    part_three(doc)
    part_four(doc)
    part_five(doc)
    part_six(doc)
    part_seven(doc)
    part_eight(doc)
    appendix_a(doc)
    appendix_b(doc)
    appendix_c(doc)
    appendix_d(doc)
    appendix_e(doc)

    # No footer on the cover: the title page should not read 'page 1 of 62'.
    doc.sections[0].different_first_page_header_footer = True

    footer = doc.sections[0].footer
    par = footer.paragraphs[0]
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = par.add_run("FaceGate  -  complete engineering guide  -  page ")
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
    props.title = "FaceGate - The Complete Engineering Guide"
    props.subject = "Face recognition, the ArcFace model, the code, the database and the measurements"
    props.author = "FaceGate project team (5 students)"
    props.category = "Technical guide"

    doc.save(OUT)
    return OUT


if __name__ == "__main__":
    path = build()
    print("wrote", path, os.path.getsize(path), "bytes")


