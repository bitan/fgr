# FaceGate — 13-Week Development Timetable

**Project:** Face-based identity verification at university gates (replacing "forgot my ID" arguments with gatekeepers), reusable later in offices/café/library desks.
**Window:** Mon 19 Oct 2026 → Sun 17 Jan 2027 (13 weeks, exactly 3 months).
**Plan date:** 18 Oct 2026

---

## 0. Assumptions (change these and the plan shifts)

| Item | Assumed |
|---|---|
| Team | 5 students: **Raeey** (technical lead) · **Mohamed** (infrastructure) · **Bitaniya** (data & enrolment) · **Awel** (operations & stakeholders) · **Hamdi** (measurement & analysis) · advisor for phase gates |
| Effort | ~25 h/week each (adjust if full-time: you gain ~2 weeks of slack) |
| Pilot scale | 150–300 consented students, 1 gate, then 2 gates |
| Decision model | **Gatekeeper stays the decision-maker.** System verifies + shows a photo/name card; it does not auto-open a turnstile in v1 |
| Data | Self-hosted only. No cloud face API (biometrics of students should not leave campus) |
| Buy vs build | Build. No vendor in the catalog offers offline face+liveness; open-source models cover it |
| Academic use | If this is a final-year project, weeks below also produce the report chapters (mapped in §7) |

### 0.1 Team, roles and assignments

The rendered, table-first version of this plan lives in **`FaceGate-Timetable.docx`** (sections 2, 12 and 13 hold the assignment tables). Task owners are listed in **`facegate-tasks.csv`** — that CSV is the single source of truth: edit it and rerun `python build_plan_docx.py`.

| Student | Role | Owns | Lead tasks | Total tasks |
|---|---|---|---|---|
| Raeey | Technical lead | Vision pipeline & models (C), backend/security (E), test automation (F), technical docs (I), coordination (J) | 21 | 29 |
| Mohamed | Infrastructure & integration | Gate hardware & deployment (D), offline sync, load/robustness, gate 2 | 6 | 13 |
| Bitaniya | Data, ethics & enrolment | Consent & dataset (B), enrolment tooling, usability test | 7 | 13 |
| Awel | Operations & stakeholders | Requirements & liaison (A), pilot operations (H), SOP & training | 6 | 18 |
| Hamdi | Measurement & analysis | Evaluation metrics (G), dashboards, fairness, cost-benefit, report | 9 | 15 |

**Workstream leads** (L = lead and accountable, S = support and reviewer):

| Workstream | Raeey | Mohamed | Bitaniya | Awel | Hamdi |
|---|---|---|---|---|---|
| A. Requirements and stakeholders | S | – | S | **L** | – |
| B. Data, consent and enrolment | S | – | **L** | S | – |
| C. Vision pipeline and models | **L** | S | – | – | – |
| D. Gate hardware and infrastructure | S | **L** | – | – | – |
| E. Backend, security and data store | **L** | – | – | – | S |
| F. Test automation and load | **L** | S | – | – | S |
| G. Measurement and analysis | S | – | S | – | **L** |
| H. Pilot operations, SOP and training | – | S | – | **L** | – |
| I. Documentation and reporting | **L** | – | S | – | **L** |
| J. Coordination and schedule | **L** | – | – | S | – |

Raeey carries the heaviest technical load by design (21 of 49 tasks led, involved in 29). That is a single point of failure — mitigation: Mohamed is backup on the edge app and deployment, Hamdi backs up test automation, and every technical artifact gets a named reviewer (see the risk register in the docx).

---

## 1. Timeline at a glance

```
Week  1  2  3  4  5  6  7  8  9 10 11 12 13
      |--Requirements--|
            |------Prototype (models + hardware)------|
                                    |--Test--|
                                          |Pilot|
                                             |Eval|
                                                |Iter.2|Hardening|Buffer|
```

| Phase | Weeks | Goal | Exit gate |
|---|---|---|---|
| **1. Requirements analysis** | 1–2 | Know exactly what the gate problem is, who signs off, what "correct" means | Signed requirements + consent/privacy pack + pilot cohort booked |
| **2. Prototyping** | 3–6 | Working pipeline on real gate hardware | One gate runs end-to-end, < 1.5 s verify, on-device demo |
| **3. Testing** | 7–8 (+9 shadow) | Numbers, not opinions | Full metric sheet on held-out gate data + spoof + load results |
| **4. Evaluation** | 10 | Decide: ship, fix, or stop | Evaluation report + go/no-go |
| **5. Run back (iterate)** | 11–12 | Fix the top failures, re-measure | v1.1 hits thresholds; second gate shadowed |
| Buffer / handover | 13 | Demo, docs, training | Gatekeepers trained, SOP signed, final report |

---

## 2. Phase 1 — Requirements analysis (Weeks 1–2)

**Week 1 (19–25 Oct) — Problem + stakeholders**
- Shadow the gate for 2 peak mornings; count "no ID" cases per day, average argument duration, who is involved, what gatekeepers actually accept as proof today.
- Interview: head gatekeeper, 2–3 gatekeepers, registrar/student affairs, campus security, IT/network, 1–2 students who were stopped.
- Write the current-process map (today's flow, including the informal workarounds — those are your real requirements).
- Draft functional requirements: verify student without ID, show match card, log decision, handle no-match, offline mode, override with reason code, search by name/ID fallback.
- Draft non-functional: latency, accuracy targets (§4), privacy, cost ceiling, hardware footprint at gate, power/network reality.

**Week 2 (26 Oct–1 Nov) — Sign-off + data groundwork**
- Requirements review with advisor + security office → **v1.0 signed** (freeze scope; new ideas go to `parking-lot.md`).
- Ethics/privacy pack: consent form + privacy notice **in local language**, retention policy (raw photos deleted after enrolment; embeddings encrypted), access roles, opt-out path (ID card always remains valid).
- Capture protocol: 3–5 images per student (frontal, ±20° yaw, neutral + smile, with/without glasses), 1.2–1.5 m distance, backdrop, quality check (blur, face size ≥ 180 px).
- **Order hardware this week** (lead time is your biggest schedule risk): see §5.
- Recruit pilot cohort with registrar; book 1 gate + 1 backup gate.

**Exit gate:** requirements signed; consent pack approved; hardware ordered; 150+ students scheduled for enrolment.

---

## 3. Phase 2 — Prototyping: models and the things needed (Weeks 3–6)

**Week 3 — Bench baseline (laptop, no gate yet)**
- Build pipeline: detect → align (5-point) → embed → match → threshold.
- Models to start with (all ONNX, CPU-friendly): detection **SCRFD** (or RetinaFace), embedding **ArcFace `w600k_r50`** (InsightFace `buffalo_l`) as accuracy reference, plus **MobileFaceNet / `buffalo_s`** as the fast option. Compare both on your own data — do not trust published numbers.
- Enrolment run #1: 40–60 students, build the first gallery.
- Test set: hold out 30 identities; add gate-condition captures (morning backlight, evening, glasses).

**Week 4 — Thresholds, liveness, failure taxonomy**
- Score distributions: same-person vs impostor. Set operating point by **TAR @ FAR = 1e-3**, plus a **margin rule** (reject if top-1 and top-2 are close) and a min-quality gate.
- Liveness v1: passive anti-spoof (MiniFASNet / Silent-Face). Attack set: printed photo, phone screen, replayed video, printed photo held at an angle.
- Log every failure with a reason code (`low_light`, `blur`, `occluded`, `ambiguous`, `spoof_suspect`, `not_enrolled`) — this taxonomy drives week 11.
- Decide edge model: if `buffalo_s` is within ~2 pp of `w600k_r50`, ship the small model for latency.

**Week 5 — Gate station v0 + backend**
- Edge app (Python + OpenCV): camera capture UI, 3-frame consensus, result card with photo + name + student ID + confidence band, gatekeeper buttons `Verified / Reject / Override`.
- Backend: FastAPI + SQLite (WAL) local store, encrypted embeddings (Fernet/AES-GCM with key in OS keystore), sync queue to campus server, append-only audit log.
- Enrolment tool v1: capture, quality check, dedupe against existing gallery.
- Dashboard skeleton: today's verifications, override reasons, failures by reason code.

**Week 6 — Integrate at the gate**
- Mount camera + lighting at target gate; measure real exposure, face size, queue geometry, network/UPS behaviour.
- End-to-end run: capture → decision in < 1.5 s p95; offline test (pull the cable for 1 h, confirm zero data loss and clean resync).
- **Milestone M2 demo** to advisor + 2 gatekeepers. Collect their complaints in writing.

**Exit gate:** one gate runs the full flow; latency and offline behaviour measured; demo done.

---

## 4. Phase 3 — Testing (Weeks 7–8, then 9 in shadow mode)

**Week 7 — Accuracy + spoof + robustness (lab/controlled)**
- Accuracy: TAR/FRR at fixed FAR; ROC + DET curves; EER; per-condition breakdown (day/night, glasses, headwear/veil, mask, distance).
- Fairness: same metrics split by gender, skin tone (Monk scale buckets), glasses/no-glasses; report max spread.
- Spoof: APCER (attacks accepted) and BPCER (genuine users rejected) on the attack set from W4; add 2 new attack types you did not tune on.
- Robustness: motion blur, crowd in frame, two people in frame, backlight, partial face.

**Week 8 — System, load, security, usability**
- Load: 2/5/10 concurrent verifications; queue-length simulation for a 15-min class-change rush; DB growth rate.
- Security: auth on API, encryption at rest verified with a hex dump check, secrets not in git, log redaction, tamper test on the audit log.
- Usability: 5 gatekeepers + 10 students run the flow unaided; time per person; count of mis-taps; System Usability Scale score.
- Regression suite in `pytest` so every W11 change is re-measured automatically.

**Week 9 (14–20 Dec) — Shadow pilot, gate 1, 1 week**
- System runs in *shadow mode*: every no-ID case goes through it, but the gatekeeper's normal process decides. No student is refused because of the software.
- Target ≥ 500 real attempts. Log false accepts (gatekeeper caught it), false rejects, overrides, and time saved.
- **This week is the only source of truth for real-world FAR/FRR.** Do not skip it, even if it feels slow.

**Exit gate:** metric sheet complete, shadow data collected, no unresolved P0 bug.

---

## 5. Phase 4 — Evaluation (Week 10, 21–27 Dec — holiday week, keep it light)

- Compare measured numbers against the targets in the table below. Report **failures honestly** — an honest 93% with a clear plan beats a fudged 97%.
- Cost-benefit: minutes saved per 100 no-ID cases, gatekeeper workload, hardware cost per gate, break-even.
- Compliance review with the data-protection/legal contact: consent coverage, retention actually enforced, access log reviewed.
- **Go/no-go meeting.** Three possible outcomes: (a) ship to enforcement at gate 1, (b) one more iteration on the top failure, (c) restrict to "gatekeeper aid only" permanently.

### Targets to evaluate against

| Metric | Minimum | Target |
|---|---|---|
| TAR @ FAR = 0.1% (gate conditions) | 90% | ≥ 95% |
| EER | ≤ 5% | ≤ 3% |
| Latency, capture→decision (p95) | ≤ 3 s | ≤ 1.5 s |
| APCER (print/screen attacks) | ≤ 10% | ≤ 5% |
| BPCER (genuine rejected) | ≤ 15% | ≤ 10% |
| Enrolment success, first attempt | 95% | ≥ 98% |
| Fairness spread across groups | ≤ 6 pp | ≤ 3 pp |
| Offline data loss during 1 h outage | 0 | 0 |
| Gatekeeper override rate (real cases) | ≤ 20% | ≤ 10% |
| Time saved per no-ID case | 1 min | 2 min |

---

## 6. Phase 5 — Run back: iterate and harden (Weeks 11–13)

**Week 11 (28 Dec–3 Jan) — Iteration 2 ("run back")**
- Take the top 3 failure modes from the reason-code histogram (usually lighting, pose, threshold) and fix only those. Re-run the full regression suite and re-plot DET.
- Retrain/expand enrolment if the gap is data (more evening captures, more glasses cases); re-enrol students whose templates were low quality.
- Re-test spiking: confirm the fix did not break anti-spoof.
- Policy update: tuned threshold per gate, clearer "ambiguous → ask for ID" path.

**Week 12 (4–10 Jan) — Second gate + hardening + handover**
- Deploy shadow at gate 2 (different lighting/geometry) to prove it generalises; 2–3 days is enough.
- Write the gatekeeper SOP (1 page, with pictures): what the screen means, when to override, what to do when the camera fails.
- Train gatekeepers (30 min, hands-on). Hand over: runbook, backup/restore drill, key rotation procedure, incident log template.
- Docs: architecture, model card (training data, known limits, bias findings), API reference.

**Week 13 (11–17 Jan) — Buffer + demo**
- Reserved for slippage (there will be some: hardware delays, exam weeks, a lighting surprise).
- Final demo + defense/report submission. Keep one gate running in shadow through the demo so the numbers are live.

---

## 7. If this is an academic project — chapter mapping

| Week | Report chapter |
|---|---|
| 1–2 | Introduction, problem statement, requirements, literature review |
| 3–6 | Methodology (pipeline, model choice, dataset, ethics) |
| 7–9 | Implementation + testing setup |
| 10 | Results, evaluation, discussion, limitations |
| 11–13 | Conclusions, future work, appendices (consent forms, metric tables, code) |

---

## 8. Build list ("the things needed")

**Hardware (per gate)**
- Edge compute: Raspberry Pi 5 (8 GB) **or** Intel N100 mini-PC (recommended — more stable, same price, better CPU inference). ~$80–200.
- Camera: 1080p USB cam or Pi Camera 3, fixed focus, mounted ~2 m high, 1.2–1.5 m capture distance.
- Lighting: IR illuminator **or** small LED panel for the evening gate. Non-negotiable — lighting is the #1 accuracy factor.
- Enclosure/mount, UPS or 12 V backup, cable/conduit. ~$60.
- Enrolment station: laptop + webcam + backdrop. ~$0 (borrow).

**Software (all open source, no per-verification cost)**
- Python 3.11, OpenCV, NumPy, ONNX Runtime (CPU; CUDA optional), InsightFace model zoo (SCRFD + ArcFace `w600k_r50` / `buffalo_s`), MiniFASNet for passive liveness.
- FastAPI + SQLite (WAL) at the gate, Postgres on the server, React or HTML+HTMX dashboard, Docker, pytest.
- Git + GitHub (private), task board (import `facegate-tasks.csv`), weekly metrics CSV committed to the repo so numbers are traceable.

---

## 9. Risk register

| # | Risk | Impact | Mitigation | When |
|---|---|---|---|---|
| 1 | Hardware arrives late | Kills W6 milestone | Order in W1; prototype on laptop/webcam meanwhile | W1 |
| 2 | Gate lighting ruins accuracy | High FAR at night | Lighting kit + quality gate + per-gate threshold; measure in W3 not W12 | W3 |
| 3 | Not enough consented students | No test set | Start consent W1; 150 target by W4; over-recruit 20% | W1–W4 |
| 4 | Spoofing with a friend's photo | Security failure | Passive liveness + gatekeeper photo review + audit log; report APCER honestly | W4, W7 |
| 5 | Scope creep (café, offices, attendance grading) | Misses 3-month deadline | Freeze v1 scope W2; these become Phase 2 in `parking-lot.md` | W2 |
| 6 | Team capacity (exams, holidays) | Slippage | W10 light, W13 buffer; prioritize shadow mode over enforcement | Always |
| 7 | Privacy/legal objection | Project blocked at pilot | Consent + retention policy signed before first capture | W2 |
| 8 | Model bias across groups | Reputational/ethical harm | Report per-group metrics; never hide a large spread | W7 |

---

## 10. Operating rhythm (this is what actually keeps a 3-month plan alive)

- **Mon 09:00 — 30 min plan:** pick the week's 3 outcomes, check the gate for that phase.
- **Wed — build check:** is it running on the actual gate hardware, or only on your laptop? (Laptop-only prototypes are the classic failure.)
- **Fri — demo + log:** 15 min demo to helper/advisor, write 5 lines in `log.md`, commit the week's metrics CSV.
- **Every phase gate:** one page, signed by advisor, with "met / not met / deferred + why".
- **Rule:** a metric you did not measure is a metric you do not have. No verbal estimates in the evaluation week.

---

## 11. Definition of done for v1

1. Gate 1 + gate 2 run verification in < 1.5 s p95, offline-tolerant, all biometric data encrypted.
2. TAR ≥ 95% @ FAR ≤ 0.1% on gate-condition data, with per-group numbers reported.
3. APCER ≤ 5% on the attack set; gatekeeper can always fall back to ID.
4. Audit log complete, consent on file for every enrolled student, retention job tested.
5. Gatekeepers trained, SOP signed, runbook + model card delivered.
6. Evaluation report with go/no-go decision and a documented list of what to fix next.
