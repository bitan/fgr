"""Parse db/schema.sql, verify integrity and the declared normal-form rules.

Run:  python db/schema_check.py
Exit: 0 if no errors (warnings allowed), 1 otherwise.

The same parsed model feeds build_db_docx.py, so the database document can
never drift from the SQL.
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA = os.path.join(HERE, "schema.sql")

CONSTRAINT_KEYWORDS = {
    "NOT", "NULL", "DEFAULT", "PRIMARY", "UNIQUE", "REFERENCES", "CHECK",
    "CONSTRAINT", "GENERATED", "COLLATE", "DEFERRABLE",
}

# --------------------------------------------------------------------------- #
# Normal-form catalogue
# --------------------------------------------------------------------------- #

# Natural (business) keys. Each one must be enforced by a PRIMARY KEY or a
# UNIQUE constraint, otherwise the functional dependency does not actually
# hold in the database.
NATURAL_KEYS = {
    "faculty": [("id",), ("code",)],
    "department": [("id",), ("code",)],
    "site": [("id",), ("code",)],
    "gate": [("id",), ("code",)],
    "person": [("id",)],
    "person_identifier": [("id",), ("id_type", "id_value")],
    "person_contact": [("id",), ("channel", "value")],
    "user_account": [("id",), ("email",)],
    "role": [("id",), ("code",)],
    "refresh_token": [("id",), ("token_hash",)],
    "consent_policy": [("id",), ("code", "version")],
    "consent": [("id",), ("person_id", "consent_policy_id")],
    "crypto_key": [("id",), ("key_ref",)],
    "image_asset": [("id",), ("object_key",)],
    "model_version": [("id",), ("sha256",), ("name", "version")],
    "metric_definition": [("id",), ("code",)],
    "enrolment_session": [("id",)],
    "enrolment_sample": [("id",), ("session_id", "sample_index")],
    "enrolment_review": [("id",)],
    "face_template": [("id",), ("template_sha256",)],
    "edge_gallery": [("device_id", "face_template_id", "model_version_id")],
    "device": [("id",), ("serial",)],
    "device_assignment": [("id",)],
    "decision_policy": [("id",)],
    "sync_batch": [("id",)],
    "verification_event": [("id",), ("event_uuid",)],
    "override_reason": [("id",), ("code",)],
    "gate_override": [("id",), ("event_id",)],
    "audit_record": [("sequence_no",), ("record_hash",)],
    "notification_template": [("id",), ("code",)],
    "notification": [("id",)],
    "data_subject_request": [("id",)],
    "incident": [("id",)],
    "incident_event": [("incident_id", "event_id")],
    "model_metric": [("id",)],
}

# Functional dependencies that were deliberately removed by splitting a table.
# (table, determinant, dependent, where the dependent now lives)
AVOIDED_FDS = [
    ("person", "department_id", "department_name",
     "department.name is a fact about the department, so it lives in department"),
    ("department", "faculty_id", "faculty_name",
     "faculty.name lives in faculty"),
    ("person", "person_id", "student_no/staff_no/national_id",
     "one row per identifier in person_identifier instead of four nullable columns"),
    ("person", "person_id", "phone_number, email_address",
     "contact points live in person_contact, one row per channel"),
    ("enrolment_sample", "image_asset_id", "object_key, sha256, byte_size",
     "asset attributes live in image_asset; the sample stores only the asset id"),
    ("enrolment_sample", "session_id", "blur_score-1",
     "each sample is a row, so quality metrics are never duplicated as columns"),
    ("face_template", "model_version_id", "tar_at_far, eer, apcer",
     "measurements are rows in model_metric, keyed by metric_definition"),
    ("verification_event", "policy_id", "threshold, margin, pad_threshold",
     "the operating point is an attribute of decision_policy, recorded once per policy"),
    ("verification_event", "device_id", "gate_id",
     "gate is time-scoped in device_assignment, so the event does not repeat it"),
    ("notification", "template_id", "subject, body",
     "message text lives in notification_template and is versioned there"),
    ("gate_override", "reason_id", "reason_label, requires_note",
     "reason attributes live in override_reason"),
    ("face_template", "key_id", "key_ref, algorithm",
     "key attributes live in crypto_key so rotation is a data change, not a schema change"),
    ("model_deployment", "model_version_id", "model_name, model_version",
     "descriptive attributes of the model live in model_version"),
    ("user_role", "role_id", "role_name",
     "role.name lives in role"),
    ("verification_event", "sync_batch_id", "event_count, byte_size",
     "batch totals are attributes of sync_batch"),
]

# Values that are closed sets and therefore use CHECK constraints rather than
# a lookup table. A lookup table is only used when the set carries attributes.
CHECK_ENUMS = {
    "gate": "mode",
    "person": "person_type, status",
    "user_account": "status",
    "person_contact": "channel",
    "consent_policy": "purpose",
    "consent": "method",
    "device": "kind, attestation_state, status",
    "model_version": "kind",
    "model_deployment": "target",
    "enrolment_session": "state",
    "enrolment_review": "reason, state",
    "face_template": "status",
    "edge_gallery": "state",
    "sync_batch": "state",
    "verification_event": "decision",
    "notification_template": "channel",
    "notification": "state",
    "data_subject_request": "kind, state",
    "incident": "severity, state",
    "image_asset": "(no enum: asset is identified by its object key)",
}

LOOKUP_TABLES = {
    "role": "roles carry a description and are referenced by user_role",
    "override_reason": "reasons carry requires_note and are audited per override",
    "metric_definition": "metric codes carry a unit and direction, reused across models",
    "notification_template": "message text is versioned and reused by many notifications",
}

# --------------------------------------------------------------------------- #
# Parser
# --------------------------------------------------------------------------- #


def strip_comments(sql):
    out = []
    for line in sql.splitlines():
        out.append(re.sub(r"--.*$", "", line))
    return "\n".join(out)


def split_statements(sql):
    """Split on ';' but keep $$-quoted function bodies intact."""
    statements = []
    buf = []
    in_dollar = False
    i = 0
    while i < len(sql):
        if sql.startswith("$$", i):
            in_dollar = not in_dollar
            buf.append("$$")
            i += 2
            continue
        ch = sql[i]
        if ch == ";" and not in_dollar:
            statements.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return [s for s in statements if s]


def tokenize_definition(text):
    """Split a table body or column definition on commas at depth 0."""
    parts = []
    depth = 0
    buf = []
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if "".join(buf).strip():
        parts.append("".join(buf).strip())
    return parts


def split_ws(text):
    """Whitespace split that keeps parenthesised groups together."""
    tokens = []
    depth = 0
    buf = []
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch.isspace() and depth == 0:
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens


def parse_schema(path=SCHEMA):
    sql = strip_comments(open(path, encoding="utf-8").read())
    model = {"tables": {}, "indexes": [], "views": [], "functions": [], "policies": []}

    for stmt in split_statements(sql):
        head = re.match(r"CREATE\s+(TABLE|INDEX|UNIQUE\s+INDEX|VIEW|OR\s+REPLACE\s+FUNCTION|FUNCTION|POLICY|EXTENSION|TRIGGER)",
                        stmt, re.I)
        if not head:
            continue
        kind = re.sub(r"\s+", " ", head.group(1).upper())

        if kind == "TABLE":
            m = re.match(r"CREATE\s+TABLE\s+(\w+)\s*\(", stmt, re.I)
            name = m.group(1)
            body = stmt[m.end():stmt.rstrip().rfind(")")]
            table = {"name": name, "columns": [], "pk": [], "uniques": [], "fks": [],
                     "checks": [], "raw": stmt}
            for item in tokenize_definition(body):
                up = item.upper()
                # Table-level constraints only: a column definition may also
                # contain the word UNIQUE (e.g. 'uuid NOT NULL UNIQUE REFERENCES
                # t(id)'), so match on the leading keyword, not on containment.
                if re.match(r"^(CONSTRAINT\s+\w+\s+)?PRIMARY\s+KEY\b", up):
                    table["pk"] = [c.strip() for c in item[item.index("(") + 1:item.rindex(")")].split(",")]
                elif re.match(r"^(CONSTRAINT\s+\w+\s+)?UNIQUE\b", up) and "(" in item:
                    cols = item[item.index("(") + 1:item.rindex(")")]
                    table["uniques"].append([c.strip() for c in cols.split(",")])
                elif up.startswith("FOREIGN KEY"):
                    cols = item[item.index("(") + 1:item.index(")")]
                    ref = re.search(r"REFERENCES\s+(\w+)\s*\(([^)]*)\)", item, re.I)
                    table["fks"].append({
                        "cols": [c.strip() for c in cols.split(",")],
                        "ref_table": ref.group(1),
                        "ref_cols": [c.strip() for c in ref.group(2).split(",")],
                    })
                elif up.startswith("CHECK") or up.startswith("CONSTRAINT") and "CHECK" in up:
                    table["checks"].append(item)
                else:
                    toks = split_ws(item)
                    if len(toks) < 2:
                        continue
                    col = toks[0]
                    type_tok = toks[1]
                    rest = " ".join(toks[2:])
                    col_up = rest.upper()
                    if "PRIMARY KEY" in col_up:
                        table["pk"] = [col]
                    if re.search(r"\bUNIQUE\b", col_up):
                        table["uniques"].append([col])
                    ref = re.search(r"REFERENCES\s+(\w+)\s*\(([^)]*)\)", rest, re.I)
                    if ref:
                        table["fks"].append({
                            "cols": [col],
                            "ref_table": ref.group(1),
                            "ref_cols": [c.strip() for c in ref.group(2).split(",")],
                        })
                    table["columns"].append({
                        "name": col,
                        "type": type_tok,
                        "not_null": "NOT NULL" in col_up or "PRIMARY KEY" in col_up,
                        "default": "DEFAULT" in col_up,
                        "def": rest,
                    })
            model["tables"][name] = table

        elif kind in ("INDEX", "UNIQUE INDEX"):
            m = re.match(r"CREATE\s+(UNIQUE\s+)?INDEX\s+(\w+)\s+ON\s+(\w+)", stmt, re.I)
            if m:
                model["indexes"].append({"name": m.group(2), "table": m.group(3),
                                         "unique": bool(m.group(1)), "raw": stmt})

        elif kind == "VIEW":
            m = re.match(r"CREATE\s+VIEW\s+(\w+)", stmt, re.I)
            if m:
                refs = set(re.findall(r"\b(?:FROM|JOIN)\s+(\w+)", stmt, re.I))
                model["views"].append({"name": m.group(1), "refs": refs, "raw": stmt})

        elif kind in ("FUNCTION", "OR REPLACE FUNCTION"):
            m = re.search(r"FUNCTION\s+(\w+)", stmt, re.I)
            if m:
                model["functions"].append(m.group(1))

        elif kind == "POLICY":
            m = re.match(r"CREATE\s+POLICY\s+(\w+)\s+ON\s+(\w+)", stmt, re.I)
            if m:
                model["policies"].append({"name": m.group(1), "table": m.group(2)})

    return model


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #

def check(model):
    errors, warnings = [], []
    tables = model["tables"]

    if not tables:
        errors.append("no tables parsed - is schema.sql readable?")

    for name, t in tables.items():
        # 1. every table needs a key
        if not t["pk"]:
            errors.append(f"{name}: no PRIMARY KEY")

        # 2. duplicate column names
        cols = [c["name"] for c in t["columns"]]
        for c in set(cols):
            if cols.count(c) > 1:
                errors.append(f"{name}: duplicate column {c}")

        # 3. repeating-group smell (value1, phone2, ...)
        for c in cols:
            if re.search(r"[a-z_]\d$", c) and not c.endswith(("_id", "_no", "_1e3")):
                warnings.append(f"{name}.{c}: numbered column - check for a repeating group")

        # 4. foreign keys must point at a key (PK or UNIQUE) of the target
        for fk in t["fks"]:
            if fk["ref_table"] not in tables:
                errors.append(f"{name}: FK -> unknown table {fk['ref_table']}")
                continue
            target = tables[fk["ref_table"]]
            candidates = [tuple(target["pk"])] + [tuple(u) for u in target["uniques"]]
            if tuple(fk["ref_cols"]) not in candidates:
                errors.append(
                    f"{name}: FK {tuple(fk['cols'])} -> {fk['ref_table']}{tuple(fk['ref_cols'])} "
                    f"does not reference a candidate key (PK {target['pk']}, UNIQUE {target['uniques']})"
                )
            for col in fk["cols"]:
                if col not in cols:
                    errors.append(f"{name}: FK column {col} is not declared in the table")

        # 5. columns referenced in table-level PRIMARY KEY / UNIQUE must exist
        for key in [t["pk"]] + t["uniques"]:
            for col in key:
                if col not in cols:
                    errors.append(f"{name}: key column {col} is not declared")

    # 6. every declared natural key must be enforced in the DDL
    for name, keys in NATURAL_KEYS.items():
        if name not in tables:
            errors.append(f"normal-form catalogue references missing table {name}")
            continue
        t = tables[name]
        declared = [tuple(t["pk"])] + [tuple(u) for u in t["uniques"]]
        declared += [tuple(cols) for idx in model["indexes"] if idx["table"] == name
                     and re.search(r"\(", idx["raw"]) and idx["unique"]
                     for cols in [tuple(re.findall(r"\(([^)]*)\)", idx["raw"])[0].split(","))]]
        for key in keys:
            if key not in declared:
                errors.append(f"{name}: natural key {key} is not enforced by PK/UNIQUE")

    # 7. the transitive dependencies we claim to have removed must really be gone
    for table, determinant, dependent, why in AVOIDED_FDS:
        if table not in tables:
            errors.append(f"FD catalogue references missing table {table}")
            continue
        cols = {c["name"] for c in tables[table]["columns"]}
        if dependent in cols:
            errors.append(f"{table}.{dependent} exists: {determinant} -> {dependent} is not 3NF ({why})")

    # 8. enum columns must carry a CHECK (or be a lookup FK, which is fine)
    for table, spec in CHECK_ENUMS.items():
        if table not in tables or spec.startswith("("):
            continue
        for col in [c.strip() for c in spec.split(",")]:
            col_def = next((c for c in tables[table]["columns"] if c["name"] == col), None)
            if col_def is None:
                errors.append(f"{table}: enum column {col} declared in the catalogue is missing")
            elif "CHECK" not in col_def["def"].upper():
                errors.append(f"{table}.{col}: closed value set without a CHECK constraint")

    # 9. views must only read tables that exist
    for v in model["views"]:
        for ref in v["refs"]:
            low = ref.lower()
            if low in ("select", "where", "join", "from"):
                continue
            if ref not in tables:
                warnings.append(f"view {v['name']}: reads unknown table {ref}")

    # 10. tables that nothing references and that reference nothing
    referenced = {fk["ref_table"] for t in tables.values() for fk in t["fks"]}
    for name, t in tables.items():
        if not t["fks"] and name not in referenced:
            warnings.append(f"{name}: isolated table (no FK in or out)")

    return errors, warnings


def summary(model):
    tables = model["tables"]
    fks = sum(len(t["fks"]) for t in tables.values())
    uniques = sum(len(t["uniques"]) for t in tables.values())
    cols = sum(len(t["columns"]) for t in tables.values())
    return {
        "tables": len(tables),
        "columns": cols,
        "foreign_keys": fks,
        "unique_constraints": uniques,
        "indexes": len(model["indexes"]),
        "views": len(model["views"]),
        "functions": len(model["functions"]),
        "policies": len(model["policies"]),
    }


def check_sql_syntax(sql_text):
    """Parse the DDL with the real PostgreSQL grammar (pglast / libpg_query).

    This is a syntax check, not a semantic one, but it catches the class of
    mistake that only shows up when psql runs the file.
    """
    try:
        import pglast
    except ImportError:
        return None, "pglast not installed - SQL syntax not verified"
    try:
        stmts = pglast.parse_sql(sql_text)
    except Exception as exc:  # pglast raises its own error type
        return False, str(exc).splitlines()[0]
    kinds = {}
    for s in stmts:
        kind = type(s.stmt).__name__
        kinds[kind] = kinds.get(kind, 0) + 1
    return True, kinds


def main():
    model = parse_schema()
    errors, warnings = check(model)

    syntax_ok, syntax_detail = check_sql_syntax(
        open(SCHEMA, encoding="utf-8").read()
    )
    if syntax_ok is False:
        errors.append(f"PostgreSQL syntax error: {syntax_detail}")
    elif syntax_ok is None:
        warnings.append(syntax_detail)
    s = summary(model)
    print("FaceGate schema check")
    print(f"  tables={s['tables']} columns={s['columns']} fks={s['foreign_keys']} "
          f"uniques={s['unique_constraints']} indexes={s['indexes']} views={s['views']} "
          f"functions={s['functions']} policies={s['policies']}")
    for w in warnings:
        print("  WARN ", w)
    for e in errors:
        print("  ERROR", e)
    if syntax_ok:
        print("  SQL syntax: parsed by libpg_query ->",
              ", ".join(f"{k} x{v}" for k, v in sorted(syntax_detail.items())))
    print(f"  {len(errors)} error(s), {len(warnings)} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
