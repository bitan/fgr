# FaceGate

Face recognition for university gates: a student who left their ID in the room can walk back in,
and the same platform serves the office, the cafeteria and the library. Built by five students
over 13 weeks - see `FaceGate-Timetable.docx` for who does what and when.

This repository holds the **design, the database, a running backend and a working recogniser**
(SCRFD detector + ArcFace embedder, real weights, exercised on this machine). The timetable
lives in the schedule documents; this file is the engineering entry point.

## What is here

| Path | What it is | State |
|---|---|---|
| `FaceGate-System-Design.docx` / `.pdf` | Architecture: 3 tiers, load balancing, 30 security controls, model choice, flows | complete, 30 pages |
| `FaceGate-Database-Design.docx` / `.pdf` | All 37 tables in 3NF with the functional-dependency analysis | complete |
| `FaceGate-Timetable.docx` / `.pdf` | 13-week plan, owners, milestones | complete |
| `FaceGate-Complete-Guide.docx` / `.pdf` | Teaching guide: pixels to embeddings, how the model was trained, the learning curve, the code, the database, the measurements | complete, 62 pages |
| `db/schema.sql` | PostgreSQL 16 schema (pgvector, RLS, hash-chained audit, triggers) | parsed, and executed on PostgreSQL 16.15 |
| `db/schema_check.py` | Key/FK integrity, normal-form catalogue, libpg_query syntax check | passing, 0 errors |
| `backend/` | FastAPI service: enrolment, batch enrolment, review queue, verification, gate scan/decision, overrides, audit, frame endpoints | running, full suite passes on both stores |
| `backend/app/web/` | Enrolment console at `/console`; gatekeeper phone app at `/gate` (installable PWA, camera) | running |
| `vision/` | Decode -> SCRFD detect -> align -> quality -> ArcFace embedding; PAD + head-turn challenge | running on real weights; PAD contract tested, 1 skip without weights |
| `training/` | Metric library + the Colab fine-tuning notebook generator | metrics tested; notebook not yet run on GPU |
| `notebooks/finetune_arcface_colab.ipynb` | Fine-tune on a free Colab T4 | generated, code cells compile |
| `notebooks/pgvector_3d.ipynb` | The 512-d gallery projected to 3D: reads `face_template.embedding` from pgvector, or embeds the samples locally | generated, runs end to end |
| `diagrams/src/*.mmd` | 16 Mermaid sources for every figure | rendered to PNG + SVG |

## The recogniser

```bash
python -m vision.models --fetch        # 288 MB of buffalo_l ONNX into models/
python -m vision.smoke samples/face.jpg
```

Measured on this machine (12-core CPU, no GPU, `onnxruntime` 1.24, det_size 480):

| Stage | Time |
|---|---|
| decode + downscale to 1600 px | ~40 ms |
| SCRFD detect (480x480) | ~70 ms |
| align + 512-d ArcFace embedding | ~100 ms |
| **HTTP round trip `/v1/verify/frame`** | **267-330 ms** |

A rotated (-7 deg), twice-recompressed copy of an enrolled face verifies with cosine **0.984**,
and a frame with no face returns `422 no_face` rather than a decision. `models/manifest.json`
pins each file's SHA-256; `/readyz` reports whether they are present and whether the hashes match.

**Liveness is not faked.** Two independent checks guard the frame path:

- **Passive PAD** (`vision/pad.py`) - a MiniFASNet ONNX classifier over the face crop scores
  print, screen and replay attacks. Point `FACEGATE_PAD_MODEL` at the export;
  `FACEGATE_PAD_INPUT` and `FACEGATE_PAD_REAL_INDEX` describe its input size and which logit
  means "live". The weights are not committed and no public export was reachable from this
  machine, so with no model configured the frame path reports
  `liveness: {score: null, source: "pad_not_configured"}` and the decision is `review` - it will
  not auto-admit a photograph of a photograph. A model that is configured but fails to load
  reports `pad_error:...` and still routes to review. `FACEGATE_LIVENESS_MODE=dev` bypasses this
  for demos, refuses to load outside `FACEGATE_ENV=dev`, and records `liveness_source:
  dev_bypass` in the audit detail.
- **Active challenge** (`vision/challenge.py`) - the gate app captures a second frame after asking
  for a head turn, and the server measures the yaw change and that both frames are the same
  face. A held-up photo cannot produce movement. It feeds `challenge_passed`, not the PAD score;
  the policy checks them separately, so one cannot launder the other.

## Quickstart (no database needed)

```bash
pip install -r backend/requirements.txt
cd backend
uvicorn app.main:app --reload          # http://127.0.0.1:8000/docs
```

The API defaults to `FACEGATE_STORE=memory`, so enrolment and verification work end to end with
nothing installed. Try it:

```bash
# enrol (dev auth: headers instead of a token)
curl -X POST localhost:8000/v1/enrolments \
  -H 'X-Person-Id: 11111111-1111-4111-8111-111111111111' -H 'Content-Type: application/json' \
  -d '{"consent_policy_code": "enrolment-v1"}'
# -> {"session_id": "...", "consent_id": "...", "guidance": [...]}

# ... post 3 accepted samples to /v1/enrolments/{id}/samples, then
curl -X POST localhost:8000/v1/enrolments/{id}/submit \
  -H 'X-Person-Id: 11111111-1111-4111-8111-111111111111'
```

With the model files present, the same two flows accept a **frame** instead of a pre-computed
embedding - the kiosk sends 512 floats, but the demo, the benchmark and the thin-client design
send the image:

```bash
curl -X POST localhost:8000/v1/enrolments/{id}/samples/frame \
  -H 'X-Person-Id: 11111111-1111-4111-8111-111111111111' -F 'file=@frame.jpg'

curl -X POST localhost:8000/v1/verify/frame \
  -H 'X-Person-Id: 11111111-1111-4111-8111-111111111111' \
  -F 'file=@frame.jpg' -F 'challenge_passed=true' -F 'device_id=gate-1'
# -> decision allow|review|deny, the measured quality, the liveness source, latency_ms
```

`backend/tests/test_api.py` does exactly this flow (enrol, verify, spoof, withdraw, override),
which is the fastest way to see the intended behaviour.

## Batch enrolment (registrar console)

A student capturing three live frames at a kiosk is one way in. The other is an officer
photographing 20-30 deliberately varied shots and uploading the folder. That path is
`/v1/admin/*`, and it separates the **subject** (the student) from the **actor** (the officer):

```bash
# 1. the person, once - a student number resolves to one identity
curl -X POST localhost:8000/v1/admin/people -H 'X-Roles: registrar' \
  -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222' \
  -H 'Content-Type: application/json' \
  -d '{"full_name": "Semira Bekele", "student_no": "S-9001"}'

# 2. the session - consent names the student, granted_by names the officer
curl -X POST localhost:8000/v1/admin/enrolments -H 'X-Roles: registrar' \
  -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222' \
  -H 'Content-Type: application/json' \
  -d '{"person_id": "<id>", "evidence_ref": "FORM-9001"}'

# 3. the batch - one request, per-photo verdicts, no all-or-nothing failure
curl -X POST localhost:8000/v1/admin/enrolments/{id}/photos -H 'X-Roles: registrar' \
  -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222' \
  -F files=@front.jpg -F files=@left.jpg -F files=@right.jpg  # ...up to 40

# 4. submit - centroid of the photos that agree, outliers reported
curl -X POST localhost:8000/v1/admin/enrolments/{id}/submit -H 'X-Roles: registrar' \
  -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222'
```

The batch response is the interesting part: every photo gets `accepted` plus its `reasons`,
near-duplicates are dropped (`near_duplicate`, with the photo it repeats), and `coverage`
reports which angles and lighting conditions are still missing - so the console can ask for a
left turn rather than a 31st frontal shot. `domain/batch.py` holds those rules and is unit
tested; submit uses a medoid-guarded centroid, so a batch that is mostly one person plus a
stranger keeps the majority and names the photo it dropped, while a 50/50 mixed upload is
refused outright (`inconsistent_batch`) and sent to a human - see the review queue below.

A whole batch needs a bigger body cap than one frame: `FACEGATE_MAX_BATCH_BODY` (64 MB)
applies to the `/photos` route only, and every other endpoint keeps `FACEGATE_MAX_BODY`.

On a real run of 31 synthetic variations of `samples/face.jpg` uploaded in chunks of 8 (the
way the console does it), the pipeline accepted 19, refused 4 for `yaw`, 2 for `blur` and 6 as
`near_duplicate`, reported coverage as complete, and built a template from all 19; a held-out
capture matched at cosine **0.992** in 289 ms. Rotating a photograph in-plane is read as `yaw`
by the quality gate and pure translation leaves the embedding almost unchanged, so a real
30-photo batch (actual head turns, actual lighting) is still the week-4 calibration job.

## The console

`http://127.0.0.1:8000/console` is the registrar's screen: search or create the student, record
the consent reference, drop 20-30 photos, watch the coverage meter fill in, submit. It is plain
HTML, CSS and JavaScript served from the API itself - one origin, no build step, no framework -
and the CSP it is served with has no `unsafe-inline`, so everything it loads is a real file.

Signing in on that screen means pasting a person id in dev, because that is how the dev auth
header works. Behind the campus IdP it becomes the normal SSO redirect and nothing else changes:
the token carries the same two claims.

## The gate app (phone)

`/gate/` is the gatekeeper's screen: the phone camera, one scan, the person's name and student
number, then **Allow entry** or **Refuse**. The API serves it, so there is no CORS hop and the
page's own `Permissions-Policy` allows the camera. It installs to the home screen as a PWA
(Chrome menu -> Add to Home screen, Safari Share -> Add to Home Screen); the same page is what
an APK wrapper would load, so no Android build step is needed for the pilot.

```bash
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8000     # then /gate/ on the laptop
```

A phone must reach it over **HTTPS**: `getUserMedia` is refused on a plain `http://` LAN
address. Put the API behind TLS (mkcert with its CA trusted on the phone, Caddy, or the campus
certificate) before the pilot. The page says that instead of failing silently.

One scan is one multipart request. The second frame is the head turn the policy asks for:

```bash
curl -X POST localhost:8000/v1/gate/scan \
  -H 'X-Roles: gatekeeper' -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222' \
  -F file=@frame.jpg -F challenge_file=@turned.jpg -F device_id=gate-1
# -> decision, reason, person {full_name, reference}, liveness, challenge, quality, event_id
```

When the policy requires the challenge, a scan without that frame is refused with
`422 challenge_required` and no event is recorded - an incomplete capture is not a decision.
The final human decision is recorded against the event:

```bash
curl -X POST localhost:8000/v1/gate/scans/{event_id}/decision \
  -H 'X-Roles: gatekeeper' -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222' \
  -H 'Content-Type: application/json' \
  -d '{"action": "allow", "reason_code": "liveness_false_reject", "note": "photo ID checked"}'
```

Confirming the model is an audit entry (`gate.confirmed`); allowing someone the model did not
clear is an override (`gate.overridden` plus `gate_override`) and needs one of the registered
reason codes. Refusing is always allowed, always recorded. The scan response names the closest
enrolled match when liveness was not measured so the gatekeeper can compare faces - the event
itself still keeps `person_id` null, as the policy intends.

## The review queue

Two batches are never decided by a machine: one where the photos disagree about who the person
is, and one where the person already matches someone enrolled. Both become a row in
`enrolment_review` with an evidence snapshot, and no template is created until a registrar rules
on it - enrolling a person from a batch that contains two people, or leaving two near-identical
templates live, is not something to discover at a gate weeks later.

The snapshot matters as much as the flag: the photos purge after 30 days, so the per-photo
cosine scores that made the model hesitate are what the appeal is answered from.

```bash
curl localhost:8000/v1/admin/reviews -H 'X-Roles: registrar' \
  -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222'
curl -X POST localhost:8000/v1/admin/reviews/{id}/approve -H 'X-Roles: registrar' \
  -H 'X-Person-Id: 22222222-2222-4222-8222-222222222222' \
  -H 'Content-Type: application/json' -d '{"note": "twins - student cards seen at the desk"}'
```

A note is required on both approve and reject, and only a `registrar` or `security_admin` may
decide: an enrolment officer can capture a batch, not rule on one.

```bash
python -m pytest                 # 177 tests: backend 111, vision 58, training metrics 8
python db/schema_check.py        # schema integrity + normal form + SQL grammar
bash diagrams/render.sh          # rebuild every diagram from its .mmd source
python build_design_docx.py      # rebuild the architecture document
python build_db_docx.py          # rebuild the database document from schema.sql
python build_guide_docx.py       # rebuild the complete guide
python training/build_notebook.py  # rebuild the Colab notebook
python notebooks/build_pgvector_3d.py  # rebuild the 3D gallery notebook
```

## With PostgreSQL

```bash
docker compose up -d db cache storage
# MSYS_NO_PATHCONV only matters in Git Bash, which rewrites /schema/schema.sql
MSYS_NO_PATHCONV=1 docker compose exec db psql -U facegate -d facegate \
  -v ON_ERROR_STOP=1 -f /schema/schema.sql
MSYS_NO_PATHCONV=1 docker compose exec db psql -U facegate -d facegate \
  -v ON_ERROR_STOP=1 -f /schema/seed.sql
FACEGATE_STORE=postgres DATABASE_URL='postgresql+psycopg://facegate:facegate@localhost:5432/facegate' \
  uvicorn app.main:app --reload     # run from backend/
# the same switch runs the suite against the real database
FACEGATE_STORE=postgres DATABASE_URL='postgresql+psycopg://facegate:facegate@localhost:5432/facegate' \
  python -m pytest backend/tests
```

`db/schema.sql` is plain `CREATE TABLE` statements, so it applies to an empty database. If the
Docker volume already holds an older version of the schema, give the run its own database instead
of dropping anything: `CREATE DATABASE facegate_verify OWNER facegate;` and point `DATABASE_URL`
at it - which is what the numbers below were measured on.

The PostgreSQL repository mirrors the in-memory one method for method, and the whole backend
suite passes on both: **111 tests against a live PostgreSQL 16.15 + pgvector database**. Running
it for the first time found three faults that stubs could not:

- `reset()` emptied `decision_policy` while `verification_event` still pointed at it, so the
  second test in any run failed on a foreign key;
- two endpoints passed a stand-in object where the repository expects a `Sample`, which only
  the in-memory store tolerated;
- a nullable filter parameter had no type for the planner to infer (`$1 IS NULL`), which psycopg
  rejects before the query runs.

`/schema` is mounted read-only by `docker-compose.yml`, hence the paths above. The seed file
inserts reference data (consent policy, keys, model version, decision policy, override reasons,
gate 1); operational tables are emptied by `reset()` between tests.

## Training on Google's free GPU

Open `notebooks/finetune_arcface_colab.ipynb` in Colab, set the runtime to **T4 GPU**, and point
`CFG.dataset_zip` at a zip of `<person_id>/*.jpg`. The notebook aligns the images with SCRFD,
extracts frozen ArcFace embeddings, trains a small adapter plus an ArcFace head, reports
TAR@FAR / EER on identities the model never saw, and exports `adapter.onnx` with a
PyTorch-versus-ONNX parity check. Two tracks: the adapter (100+ identities, minutes) and a full
`layer4` fine-tune for 500+ identities.

## How the pieces fit

```
client (PWA / Android)  ->  load balancer  ->  API gateway  ->  services  ->  data
                                                              |
                             verification: liveness -> embedding -> pgvector -> decision -> audit
```

- The **decision** is a pure function (`backend/app/domain/policy.py`): quality, liveness,
  challenge, threshold, then a margin rule that rejects lookalike matches to review.
- **Quality** (`domain/quality.py`) rejects bad frames before inference - the cheapest accuracy
  win in the system, and the one students actually feel.
- The **audit chain** (`domain/audit.py`) mirrors `fn_audit_chain()` in SQL exactly; a test pins
  the canonical format so the two cannot drift.
- **Consent is a row**, not a checkbox: `enrolment_session.consent_id` is `NOT NULL`, and
  withdrawal revokes templates in the same transaction.

## Conventions

- Domain logic is pure and unit tested; I/O lives in the store layer.
- Two repositories, one interface (`app/store/`): `memory` for tests and demos, `postgres` for
  real data. They must return the same record types (`app/store/records.py`).
- Migrations, once the schema settles, are Alembic; until then `db/schema.sql` is the source of
  truth and `db/schema_check.py` is its guard rail.
- Committed artefacts (documents, diagrams, notebook) are generated from source and committed
  together with the generator, so a reviewer can see the diff.

## What did not run here

- A browser: the console is served, its assets resolve and its rules are tested, but no one has
  clicked through it in Chrome or Safari here. The first person to open `/console` should expect
  to find rough edges in the layout, not in the API calls.
- Presentation-attack detection: the inference path and the class-order contract are tested, but
  no MiniFASNet weights are committed and none could be downloaded here. Liveness is therefore
  `null` and decisions on frames are `review` by default (see above). This is a gap in the
  measurement, not a stub in the code path.
- The Colab notebook: no GPU and no consented campus dataset here. Its metric functions are
  tested locally in `training/tests/test_metrics.py`, and every code cell is compiled when the
  notebook is generated.
- The PWA on a real phone: the gate page, its assets, the manifest and the service worker are
  served and checked, but no phone or mobile browser was available here (Chrome is not installed
  on this machine). The camera, the head-turn timing and the safe-area layout need one pass on a
  physical handset. An Android APK wrapper (Capacitor or a WebView shell) is not built; the PWA
  is the working phone client.
