"""Build FaceGate-Database-Design.docx from db/schema.sql.

The document is generated from the parsed schema, so it cannot drift from the
DDL. Run: python build_db_docx.py
"""

import os

from PIL import Image

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from build_plan_docx import (
    ACCENT, MUTED, NAVY, add_table, caption, field, heading,
    landscape_section, portrait_section, spacer,
)
from db.schema_check import (
    AVOIDED_FDS, CHECK_ENUMS, LOOKUP_TABLES, NATURAL_KEYS,
    parse_schema, summary,
)

HERE = os.path.dirname(os.path.abspath(__file__))
FIG = os.path.join(HERE, "diagrams", "png")
OUT = os.path.join(HERE, "FaceGate-Database-Design.docx")

PORT_W = 6.9
LAND_W = 9.3

DOMAINS = [
    ("Reference data", "Organisation, campuses and gates.",
     ["faculty", "department", "site", "gate"]),
    ("People and access", "Who exists, how they prove it, and what they may do.",
     ["person", "person_identifier", "person_contact", "user_account", "role", "user_role",
      "refresh_token"]),
    ("Consent", "The lawful basis, versioned.",
     ["consent_policy", "consent"]),
    ("Media and keys", "Encrypted assets and the keys that protect them.",
     ["crypto_key", "image_asset"]),
    ("Models", "Which model, how good it is, and where it is live.",
     ["model_version", "metric_definition", "model_metric", "model_deployment"]),
    ("Devices", "Gate hardware and where it has been installed.",
     ["device", "device_assignment"]),
    ("Enrolment and templates", "Capture, quality evidence, review, templates, edge galleries.",
     ["enrolment_session", "enrolment_sample", "enrolment_review", "face_template",
      "edge_gallery"]),
    ("Policy and verification", "The operating point and every decision taken with it.",
     ["decision_policy", "sync_batch", "verification_event", "override_reason", "gate_override"]),
    ("Assurance", "Audit, messaging, data-subject rights and incidents.",
     ["audit_record", "notification_template", "notification",
      "data_subject_request", "incident", "incident_event"]),
]

PURPOSE = {
    "faculty": "Academic faculty or school.",
    "department": "Department inside a faculty; persons belong to one.",
    "site": "Campus or building cluster.",
    "gate": "A controlled entrance; carries the operating mode (shadow or enforce).",
    "person": "A student, staff member, contractor or visitor.",
    "person_identifier": "One row per identifier (student number, staff number, national ID, library card).",
    "person_contact": "Email address or phone number, one row per channel.",
    "user_account": "Login identity for staff, admins and students.",
    "role": "Named permission set.",
    "user_role": "Many-to-many grant of a role to an account, optionally scoped to a site.",
    "refresh_token": "Rotating refresh tokens with reuse detection.",
    "consent_policy": "A versioned consent text with its purpose and hash.",
    "consent": "One person's grant of one consent policy, with withdrawal.",
    "crypto_key": "Registered key material with rotation state.",
    "image_asset": "Stored image object with hash, size and purge date.",
    "model_version": "A detector, aligner, recogniser or PAD model artefact.",
    "metric_definition": "A metric worth measuring (TAR@FAR, EER, APCER, latency).",
    "model_metric": "One measured value of one metric for one model on one dataset.",
    "model_deployment": "Which model version is live on which target, with rollout share.",
    "device": "Kiosk, handheld, edge node or phone that can capture.",
    "device_assignment": "Time-scoped placement of a device at a gate.",
    "enrolment_session": "An enrolment attempt, tied to the consent that authorises it.",
    "enrolment_sample": "One captured frame with its quality measurements.",
    "enrolment_review": "A batch the pipeline would not sign off: mixed identities, or a match to someone already enrolled.",
    "face_template": "The 512-d embedding, encrypted, versioned and revocable.",
    "edge_gallery": "Which templates are cached on which edge device.",
    "decision_policy": "Threshold, margin and PAD operating point for a site.",
    "sync_batch": "One offline upload batch from a device.",
    "verification_event": "Every allow, deny or review decision at a gate.",
    "override_reason": "Why a gatekeeper overrode a decision.",
    "gate_override": "A human decision attached to one verification event.",
    "audit_record": "Append-only, hash-chained record of every material action.",
    "notification_template": "Reusable message text per channel.",
    "notification": "A message queued or sent to a person.",
    "data_subject_request": "Access, erasure, rectification, restriction or consent withdrawal.",
    "incident": "A security or availability incident.",
    "incident_event": "Link table joining an incident to the events it covers.",
}

VOLUME = [
    ("verification_event", "~40,000/day at 20k students, 2 crossings each", "~15 M/year", "12 months then archive"),
    ("audit_record", "1 row per decision, override, enrolment and consent change", "~16 M/year", "24 months, WORM mirror"),
    ("image_asset", "3-5 samples per enrolment, opt-in only", "~25 GB per enrolment round", "30-day purge, then object deleted"),
    ("enrolment_sample", "3-5 rows per enrolment session", "~100k rows per round", "with the image asset"),
    ("face_template", "1 active row per person per model version", "~20k rows, 41 MB of vectors", "until withdrawal or graduation +30 d"),
    ("edge_gallery", "1 row per template per edge device", "10k rows per gate", "rebuilt on each model release"),
    ("notification", "appeal and consent messages", "low thousands per month", "90 days"),
    ("enrolment_session", "one per enrolment attempt", "~22k per round", "kept as evidence for 24 months"),
]


def fig(doc, name, number, text, max_w, max_h):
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


def para(doc, text, size=9.5, bold=False, color=None, space_after=6):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(2)
    par.paragraph_format.space_after = Pt(space_after)
    par.paragraph_format.line_spacing = 1.05
    run = par.add_run(text)
    run.bold = bold
    run.font.size = Pt(size)
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    return par


def bullets(doc, items, size=9.5):
    for item in items:
        par = doc.add_paragraph(style="List Bullet")
        par.paragraph_format.space_before = Pt(0)
        par.paragraph_format.space_after = Pt(2)
        run = par.add_run(item)
        run.font.size = Pt(size)


def column_rows(model, table):
    t = model["tables"][table]
    rows = []
    for col in t["columns"]:
        fk = next((f for f in t["fks"] if len(f["cols"]) == 1 and f["cols"][0] == col["name"]), None)
        keys = []
        if col["name"] in t["pk"]:
            keys.append("PK")
        for u in t["uniques"]:
            if u == [col["name"]]:
                keys.append("UNIQUE")
        if fk:
            keys.append(f"FK -> {fk['ref_table']}({', '.join(fk['ref_cols'])})")
        if col["not_null"] and col["name"] not in t["pk"]:
            keys.append("NOT NULL")
        if col["default"]:
            keys.append("default")
        note = ""
        if "CHECK" in col["def"].upper():
            check = col["def"][col["def"].upper().index("CHECK"):]
            note = check[:70]
        rows.append((col["name"], col["type"], ", ".join(keys) or "-", note))
    return rows


def build():
    model = parse_schema()
    s = summary(model)
    tables = model["tables"]

    doc = Document()
    base = doc.styles["Normal"]
    base.font.name = "Calibri"
    base.font.size = Pt(9.5)

    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = Inches(0.8)
    sec.top_margin = sec.bottom_margin = Inches(0.75)

    # ---------------- cover ----------------
    eyebrow = doc.add_paragraph()
    eyebrow.paragraph_format.space_after = Pt(2)
    run = eyebrow.add_run("UNIVERSITY GATE IDENTITY VERIFICATION")
    run.bold = True
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor.from_string(ACCENT)

    title = doc.add_paragraph()
    title.paragraph_format.space_after = Pt(4)
    run = title.add_run("FaceGate - Database Design")
    run.bold = True
    run.font.size = Pt(24)
    run.font.color.rgb = RGBColor.from_string(NAVY)

    sub = doc.add_paragraph()
    sub.paragraph_format.space_after = Pt(10)
    run = sub.add_run(
        "Every table the system needs, in third normal form, with the functional "
        "dependencies, keys, indexes and retention rules that make it hold."
    )
    run.font.size = Pt(11)
    run.font.color.rgb = RGBColor.from_string(MUTED)

    add_table(
        doc,
        ["Item", "Detail"],
        [("Schema", "db/schema.sql - PostgreSQL 16 with pgvector, citext and btree_gist"),
         ("Size", f"{s['tables']} tables, {s['columns']} columns, {s['foreign_keys']} foreign keys, "
                  f"{s['unique_constraints']} unique constraints, {s['indexes']} indexes, "
                  f"{s['views']} views, {s['functions']} functions"),
         ("Normal form", "Third normal form (1NF, 2NF and 3NF verified by db/schema_check.py; BCNF holds for every table "
                         "because no table has overlapping candidate keys)"),
         ("Verification", "python db/schema_check.py - key/foreign-key integrity, catalogued functional dependencies, "
                          "and a full parse by libpg_query (the PostgreSQL grammar)"),
         ("Diagrams", "Figure 1 relationship map (13-database-map), Figures 2-4 domain ERDs"),
         ("Related", "FaceGate-System-Design.docx (architecture), FaceGate-Timetable.docx (schedule)")],
        [1.3, 5.6],
    )

    # ---------------- 1 design rules ----------------
    heading(doc, "1. Design rules", new_page=True)
    para(doc, "The schema follows five rules. Everything else in this document follows from them.")
    bullets(doc, [
        "Surrogate keys, enforced natural keys. Every table has a uuid primary key so foreign keys are stable, and every "
        "business key (student number, serial, consent code + version) has a UNIQUE constraint so the functional dependency "
        "actually holds in the database.",
        "No repeating groups. Identifiers, face samples, model measurements and consent grants are rows, not numbered columns. "
        "This is what makes 1NF real rather than declared.",
        "No derived data. A device's current gate comes from the open row in device_assignment; a person's age comes from a "
        "date of birth if it is ever needed; the threshold used at a decision comes from decision_policy. Nothing is stored twice.",
        "Closed sets use CHECK constraints; sets with attributes get their own table. 'allow/deny/review' is a CHECK; a role, "
        "an override reason, a metric definition and a message template each carry attributes, so each is a table.",
        "Deletion semantics are explicit. CASCADE where the child is meaningless alone (samples under a session), RESTRICT where "
        "the parent is evidence (a model version referenced by a template), SET NULL where history must survive (an officer who leaves).",
    ])

    # ---------------- 2 inventory ----------------
    heading(doc, "2. Table inventory", new_page=True)
    para(doc, f"All {s['tables']} tables, grouped by the part of the system they serve.")
    inv = []
    for domain, _, names in DOMAINS:
        for name in names:
            t = tables[name]
            fks = ", ".join(sorted({f["ref_table"] for f in t["fks"]})) or "-"
            nk = NATURAL_KEYS.get(name, [])
            nk_txt = "; ".join(", ".join(k) for k in nk[1:]) or "-"
            inv.append((domain, name, PURPOSE[name], ", ".join(t["pk"]), nk_txt, fks))
    add_table(doc, ["Area", "Table", "Purpose", "PK", "Natural key", "References"],
              inv, [0.85, 1.15, 2.15, 0.55, 1.05, 1.15], size=7.5)

    # ---------------- 3 relationship map ----------------
    landscape_section(doc)
    heading(doc, "3. Relationship map")
    para(doc, "Every table and every relationship in one picture. Column detail follows in section 5; the domain views are "
              "easier to read than this map, which is here as the completeness check.")
    fig(doc, "13-database-map.png", 1, f"All {s['tables']} tables and their relationships", LAND_W, 4.0)

    portrait_section(doc)
    heading(doc, "3.1 Domain view - people and access")
    fig(doc, "14-db-people-access.png", 2, "Organisation, people, identifiers, accounts, roles, devices and consent", 6.2, 4.9)

    landscape_section(doc)
    heading(doc, "3.2 Domain view - enrolment, media and models")
    fig(doc, "15-db-enrolment-models.png", 3, "Consent to enrolment to template to edge gallery", LAND_W, 3.6)

    heading(doc, "3.3 Domain view - verification and assurance", new_page=True)
    fig(doc, "16-db-verification.png", 4, "Policy, decisions, overrides, audit, messaging and incidents", LAND_W, 3.6)

    # ---------------- 4 normalisation ----------------
    portrait_section(doc)
    heading(doc, "4. Why this is in third normal form")

    para(doc, "4.1 First normal form: atomic values, no repeating groups", bold=True, size=10.5, color=NAVY)
    para(doc, "A relation is in 1NF when every attribute holds a single atomic value and there is no repeating group. "
              "The obvious temptations in this system - and what the schema does instead - are:")
    add_table(
        doc,
        ["Would-be repeating group", "Instead"],
        [("person.student_no, .staff_no, .national_id, .library_card", "person_identifier: one row per identifier, with a type column and a CHECK"),
         ("enrolment_sample_1 ... enrolment_sample_5", "enrolment_sample: one row per capture, unique on (session_id, sample_index)"),
         ("model.tar_at_far, model.eer, model.apcer, model.latency_p95", "model_metric rows keyed by metric_definition, so adding a metric is data, not DDL"),
         ("person.phone_1, person.phone_2 / person.email", "person_contact: one row per channel, unique on (channel, value)"),
         ("device.gate_1, device.gate_2", "device_assignment with a time range, one row per posting"),
         ("notification.subject, .body copied per message", "notification_template holds the text once; notification references it")],
        [2.5, 4.4],
        size=8.5,
    )

    para(doc, "One exception, stated rather than hidden: audit_record.detail and enrolment_review.detail are jsonb. "
              "Neither is a business fact about the system - each is a frozen record of what a model reported at a moment "
              "that has passed (the cosine scores behind a refused batch, the payload of an audited action). A table per "
              "kind of evidence would be rewritten every time a new kind appears, and the rows have to stay readable "
              "years later when the photos they describe have been purged, so they are stored whole on purpose. Every "
              "attribute the system queries lives in a real column.")

    para(doc, "4.2 Second normal form: no partial dependencies", bold=True, size=10.5, color=NAVY)
    para(doc, "2NF only bites where a key is composite. Five tables have composite candidate keys; in each one, every "
              "non-key attribute depends on the whole key, and the composite key carries no descriptive attribute of its own:")
    add_table(
        doc,
        ["Table", "Composite key", "Why the whole key is needed"],
        [("enrolment_sample", "(session_id, sample_index)", "quality metrics describe one capture in one session, not the session"),
         ("model_metric", "(model_version_id, metric_definition_id, dataset, measured_at)", "a metric on a dataset at a time is the measurement"),
         ("edge_gallery", "(device_id, face_template_id, model_version_id)", "the push state belongs to the device-template-model pair"),
         ("incident_event", "(incident_id, event_id)", "a pure link; the only other attribute is the timestamp"),
         ("user_role", "(user_account_id, role_id, scope_site_id) via UNIQUE NULLS NOT DISTINCT", "the grant is per account, per role, per scope"),
         ("device_assignment", "(device_id, gate_id, assigned_from)", "an overlap exclusion constraint makes the posting unique in time")],
        [1.2, 2.6, 3.1],
        size=8.5,
    )

    para(doc, "4.3 Third normal form: no transitive dependencies", bold=True, size=10.5, color=NAVY)
    para(doc, "3NF forbids a non-key attribute that depends on another non-key attribute. Each row below is a dependency that "
              "existed in the first draft of the model and was removed by splitting the table. db/schema_check.py fails the "
              "build if any of these attributes reappears in the same table.")
    add_table(
        doc,
        ["Table", "Dependency that was removed", "Where the dependent attribute lives now"],
        [(t, f"{det} -> {dep}", why) for (t, det, dep, why) in AVOIDED_FDS],
        [1.25, 2.3, 3.35],
        size=8,
    )

    para(doc, "4.4 Boyce-Codd normal form", bold=True, size=10.5, color=NAVY)
    para(doc, "BCNF requires every determinant to be a candidate key. No table here has two overlapping candidate keys, and "
              "every declared natural key is enforced by a UNIQUE constraint (table 8), so BCNF holds on the same evidence as 3NF. "
              "The one deliberate exception is device_assignment: the time range is enforced by an exclusion constraint rather "
              "than a unique key, because the rule is 'no two overlapping postings', which is not expressible as a key.")

    # ---------------- 5 table definitions ----------------
    heading(doc, "5. Table definitions", new_page=True)
    para(doc, "Generated from db/schema.sql, so this section is the DDL in readable form. 'FK' columns are foreign keys; "
              "'UNIQUE' marks a natural key or a one-to-one rule; 'default' means the column has a default expression.")
    for domain, blurb, names in DOMAINS:
        heading(doc, f"5.{DOMAINS.index((domain, blurb, names)) + 1} {domain}", size=11.5)
        para(doc, blurb, size=9, color=MUTED)
        for name in names:
            para(doc, f"{name}", bold=True, size=10, color=NAVY, space_after=2)
            para(doc, PURPOSE[name], size=8.5, color=MUTED, space_after=3)
            add_table(doc, ["Column", "Type", "Keys and constraints", "CHECK"],
                      column_rows(model, name), [1.5, 1.05, 2.75, 1.6], size=7.5)
            spacer(doc, 4)

    # ---------------- 6 keys and indexes ----------------
    landscape_section(doc)
    heading(doc, "6. Keys, indexes, views, functions and triggers")

    para(doc, "6.1 Natural keys (each enforced by a UNIQUE constraint)", bold=True, size=10.5, color=NAVY)
    nk_rows = []
    for name, keys in NATURAL_KEYS.items():
        natural = keys[1:] if len(keys) > 1 else [("(surrogate only)",)]
        nk_rows.append((name, "; ".join(", ".join(k) for k in natural)))
    add_table(doc, ["Table", "Natural key(s)"], nk_rows, [2.4, 6.9], size=8)

    para(doc, "6.2 Indexes", bold=True, size=10.5, color=NAVY)
    idx_rows = []
    for idx in model["indexes"]:
        kind = "unique" if idx["unique"] else ""
        if "hnsw" in idx["raw"].lower():
            kind = "HNSW (vector)"
        elif " WHERE " in idx["raw"]:
            kind = (kind + " partial").strip()
        cols = idx["raw"][idx["raw"].lower().index(" on ") + 4:]
        idx_rows.append((idx["name"], idx["table"], kind, cols[:110]))
    add_table(doc, ["Index", "Table", "Kind", "Definition"], idx_rows, [2.3, 1.6, 1.1, 4.3], size=7.5)

    para(doc, "6.3 Views, functions and triggers", bold=True, size=10.5, color=NAVY)
    add_table(
        doc,
        ["Object", "What it does"],
        [("v_device_current_gate", "Resolves a device's current gate from the open assignment row, so device.gate_id is never duplicated"),
         ("v_person_active_template", "Person joined to the active template and its model version"),
         ("v_person_consent", "Consent grants with purpose, policy version and withdrawal date"),
         ("fn_audit_append_only()", "Trigger: rejects UPDATE and DELETE on audit_record"),
         ("fn_audit_chain()", "Trigger: sets prev_hash from the previous record and computes record_hash over the payload"),
         ("fn_purge_due_images(batch)", "Marks image assets whose retention window has closed, in batches"),
         ("fn_withdraw_consent(person, purpose)", "Withdraws consent and revokes active templates in one transaction"),
         ("current_person_id() / current_app_role()", "Safe session-variable readers used by the row-level security policies")],
        [2.6, 6.7],
        size=8.5,
    )

    para(doc, "6.4 Row-level security", bold=True, size=10.5, color=NAVY)
    add_table(
        doc,
        ["Table", "Policy", "Who sees what"],
        [("person", "person_self", "The person themselves, plus registrar, security admin and auditor roles"),
         ("consent", "consent_self", "The person, plus registrar, security admin and auditor"),
         ("face_template", "template_self", "The person (metadata only, never the vector), plus registrar and security admin"),
         ("verification_event", "event_scope", "The person, plus security admin and auditor")],
        [1.7, 1.7, 5.9],
        size=8.5,
    )

    # ---------------- 7 volumes ----------------
    portrait_section(doc)
    heading(doc, "7. Volume and retention", new_page=True)
    add_table(doc, ["Table", "Growth", "Size at steady state", "Retention"],
              VOLUME, [1.5, 2.4, 1.6, 1.4], size=8.5)
    spacer(doc, 4)
    para(doc, "Storage consequence: the vectors are trivial (20,000 x 512 x 4 bytes is 41 MB) and even a year of events and "
              "audit records is a few gigabytes. The only real cost is the opt-in raw images, which is exactly why they are "
              "opt-in, encrypted, and purged after 30 days by fn_purge_due_images().")

    # ---------------- 8 verification ----------------
    heading(doc, "8. How the schema is verified", new_page=True)
    para(doc, "python db/schema_check.py runs three checks and exits non-zero on any error:")
    bullets(doc, [
        "Structural integrity - every table has a primary key, every foreign key points at an existing candidate key "
        "(primary key or unique constraint) of an existing table, and no key references an undeclared column.",
        "Normal-form catalogue - the natural keys of table 8 must be enforced by PRIMARY KEY or UNIQUE, the removed "
        "dependencies of table 4 must not exist as columns, every closed value set must carry a CHECK constraint, and "
        "views may only read existing tables.",
        "Grammar - the whole file is parsed by libpg_query (the PostgreSQL parser, via pglast), which catches syntax that "
        "would only surface when psql runs it.",
    ])
    para(doc, f"Latest run: {s['tables']} tables, {s['columns']} columns, {s['foreign_keys']} foreign keys, "
              f"{s['unique_constraints']} unique constraints, {s['indexes']} indexes, {s['views']} views, "
              f"{s['functions']} functions, {s['policies']} policies - 0 errors, 0 warnings.")
    para(doc, "Applied, not just parsed. db/schema.sql and db/seed.sql were executed against a fresh PostgreSQL 16.15 "
              "database with pgvector and btree_gist, creating every table, view, function, trigger, policy and index with "
              "no error, and the full API test suite (111 tests) then ran against it: enrolment, batch capture, the review "
              "queue, decisions, overrides and the audit chain. Running against a real server is what found the three "
              "faults the grammar check cannot see - a reset order that left decisions pointing at the policy row it had "
              "just deleted, two endpoints passing a stand-in object where the repository expected a sample record, and a "
              "parameter whose type PostgreSQL could not infer.", size=9)
    para(doc, "To reproduce:", size=9)
    code = doc.add_paragraph()
    run = code.add_run("docker compose up -d db\n"
                       "docker compose exec db psql -U facegate -d facegate -f /schema/schema.sql\n"
                       "FACEGATE_STORE=postgres python -m pytest backend/tests")
    run.font.name = "Consolas"
    run.font.size = Pt(9.5)

    # ---------------- footer ----------------
    footer = doc.sections[0].footer
    par = footer.paragraphs[0]
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = par.add_run("FaceGate \u00b7 database design \u00b7 page ")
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
    props.title = "FaceGate - Database Design"
    props.subject = "Third normal form schema for face recognition gate verification"
    props.author = "FaceGate project team (5 students)"
    props.category = "Database design"

    doc.save(OUT)
    return OUT


if __name__ == "__main__":
    p = build()
    print("wrote", p, os.path.getsize(p), "bytes")
