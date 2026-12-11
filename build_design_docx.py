"""Build FaceGate-System-Design.docx - architecture document with embedded diagrams.

Diagrams come from diagrams/src/*.mmd (rendered to diagrams/png by diagrams/render.sh).
Run: python build_design_docx.py
Output: FaceGate-System-Design.docx (same folder)
"""

import os

from PIL import Image

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from build_plan_docx import (
    ACCENT,
    MUTED,
    NAVY,
    add_table,
    caption,
    field,
    heading,
    landscape_section,
    portrait_section,
    spacer,
    write_cell,
)

HERE = os.path.dirname(os.path.abspath(__file__))
FIG = os.path.join(HERE, "diagrams", "png")
OUT = os.path.join(HERE, "FaceGate-System-Design.docx")

PORT_W = 6.9
LAND_W = 9.3


def fig(doc, name, number, text, max_w, max_h):
    """Insert a diagram scaled to fit the printable box, with a caption."""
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


def para(doc, text, size=9.5, bold=False, color=None):
    par = doc.add_paragraph()
    par.paragraph_format.space_before = Pt(2)
    par.paragraph_format.space_after = Pt(6)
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


# --------------------------------------------------------------------------- #
# 1 - decision summary
# --------------------------------------------------------------------------- #
DECISIONS = [
    ("Client strategy",
     "One React / Next.js codebase, shipped twice: as an installable PWA and as an Android APK "
     "wrapped by Capacitor with native plugins.",
     "Students and staff open a URL on any device - no install, no app store. The gate needs "
     "camera control, on-device TFLite and offline storage, which the APK shell provides without "
     "a second UI codebase."),
    ("Tiering",
     "Three tiers: presentation, application, data. The application tier is stateless.",
     "The presentation tier never holds database credentials. The data tier has no route to the "
     "internet. Only the stateless middle tier scales out, so a gate rush costs cheap app replicas."),
    ("Offline gates",
     "Optional edge node in the gate LAN: encrypted local gallery plus EdgeFace TFLite.",
     "A fire, fibre cut or core outage must not stop students entering. The gate keeps verifying "
     "for at least 24 h and replays its queue when the link returns."),
    ("Load balancing",
     "L4 HAProxy pair with a keepalived VRRP VIP, then L7 Envoy / NGINX for TLS and routing.",
     "Sub-second failover, TLS termination in one place, per-route algorithms, and weighted "
     "canary releases - all with free software."),
    ("Recognition model",
     "Server: ArcFace w600k_r50 (InsightFace buffalo_l). Device: EdgeFace-s / EdgeFace-xs int8.",
     "Best free accuracy per unit of compute on the server; a 1.8-3.7 M-parameter model runs in "
     "tens of milliseconds on a mid-range phone."),
    ("Liveness",
     "Passive MiniFASNet PAD on every capture, plus a random active challenge at the gate.",
     "Blocks printed photos, screen replay and most virtual-camera injection, which is the "
     "attack that actually matters for a gate."),
    ("Data",
     "PostgreSQL 16 + pgvector, MinIO object store, Redis, hash-chained audit ledger, KMS / Vault.",
     "Similarity search lives in the same database as consent and policy, so a decision is one "
     "transaction; the audit chain makes every allow, deny and override tamper-evident."),
    ("Privacy default",
     "Store 512-d embeddings only. Raw images are opt-in, encrypted and purged after 30 days.",
     "Data minimisation: a stolen template is a vector, not a photograph, and it can be revoked "
     "and re-issued per person."),
]

# --------------------------------------------------------------------------- #
# 2 - requirements
# --------------------------------------------------------------------------- #
REQUIREMENTS = [
    ("R1", "Any-device access",
     "Responsive PWA on Chrome, Safari and Edge (Android, iOS, Windows, macOS); installable; "
     "no app-store step for students."),
    ("R2", "Android gate client",
     "APK on Android 10+; capture under 150 ms; on-device embedding under 150 ms on a mid-range "
     "phone; works with the front or a USB camera."),
    ("R3", "Latency",
     "Server-side p95 <= 800 ms and p99 <= 1.5 s for a full verify call at 20,000 identities."),
    ("R4", "Offline autonomy",
     "24 h of autonomous verification at a gate with 10,000 local templates; queued events "
     "replayed without loss."),
    ("R5", "Throughput",
     "50 requests per second sustained, which is more than 10x the measured peak."),
    ("R6", "Accuracy",
     "TAR >= 99% at FAR = 1e-3 on a held-out test set; FRR <= 1% at the operating threshold."),
    ("R7", "Presentation-attack resistance",
     "APCER <= 1% at BPCER 5% following ISO/IEC 30107-3 testing."),
    ("R8", "Privacy and consent",
     "Per-purpose consent, machine-readable withdrawal honoured within 72 h, biometric data "
     "deleted within 30 days of withdrawal or graduation."),
    ("R9", "Auditability",
     "Every decision, override and enrolment is immutable, timestamped and queryable by an "
     "auditor who cannot alter it."),
    ("R10", "Availability and recovery",
     "99.9% during 06:00-22:00; RTO 1 h; RPO 15 min."),
    ("R11", "Cost",
     "Zero per-verification fees. On-premises hardware only; no paid cloud face API."),
    ("R12", "Reuse beyond the gate",
     "The same core serves offices, the cafeteria and the library: a location is a policy scope, "
     "not a code fork."),
]

# --------------------------------------------------------------------------- #
# 4 - component catalogue
# --------------------------------------------------------------------------- #
COMPONENTS = [
    ("Student / staff PWA", "Enrolment, self-service, appeals, DSR requests", "Next.js + React, service worker", "Static, CDN-cached"),
    ("Android APK", "Gate capture, on-device embedding, offline queue", "Capacitor + CameraX + TFLite", "Per device"),
    ("Gate kiosk", "Fixed gate station with USB camera", "Chromium kiosk + local agent", "One per lane"),
    ("Gatekeeper console", "Manual override with mandatory reason", "Same PWA, role-scoped", "Sticky WebSocket"),
    ("Admin console", "Policy, thresholds, devices, review queue, audit", "Same PWA, staff SSO + MFA", "Static"),
    ("DNS / anycast", "Name resolution, health-checked records", "Campus DNS, TTL 30 s", "Active / active"),
    ("L4 load balancer", "Connection distribution, VIP", "HAProxy + keepalived VRRP", "Pair, sub-second failover"),
    ("L7 load balancer", "TLS 1.3 termination, routing, canary weights", "Envoy (or NGINX)", "Pair, active / active"),
    ("WAF + DDoS", "Request filtering, bot defence, size caps", "ModSecurity CRS + edge scrubbing", "Inline, fail-closed"),
    ("API gateway", "AuthN, scopes, rate limits, schema validation, request id", "Kong / Envoy ext_authz", "3 replicas"),
    ("Identity & consent", "Accounts, roles, consent versions, withdrawal", "FastAPI / NestJS + OPA policy", "3 replicas"),
    ("Enrolment", "Session, quality gating, duplicate check, approval", "FastAPI worker", "3 replicas + workers"),
    ("Verification orchestrator", "Sequences liveness, embedding, match, decision", "FastAPI", "3+ replicas, HPA on RPS"),
    ("Liveness / PAD", "Passive anti-spoof score, active challenge", "MiniFASNet v2 (ONNX)", "2 replicas, GPU optional"),
    ("Inference", "Detect, align, embed 512-d", "ONNX Runtime / Triton, ArcFace R50", "GPU node + CPU fallback"),
    ("Decision & policy", "Threshold, margin, site rules, override policy", "OPA / Rego + service", "3 replicas"),
    ("Sync & device registry", "Device identity, offline batch ingest, conflict rules", "FastAPI + queue", "3 replicas"),
    ("Admin, audit & reporting", "Event search, exports, fairness dashboards", "FastAPI + Metabase", "2 replicas, read-only DB role"),
    ("Event bus + workers", "Async jobs: quality, export, purge, metrics", "Redis Streams + Celery / RQ", "Scale by queue depth"),
    ("PostgreSQL 16 + pgvector", "People, consent, templates, events, RLS", "PostgreSQL 16, HNSW index", "Primary + standby, WAL archiving"),
    ("Object store", "Raw images (opt-in), exports, backups", "MinIO / S3, SSE-KMS", "4 nodes, erasure coding"),
    ("Redis", "Sessions, rate counters, cache, streams", "Redis 7 + Sentinel", "3 nodes, sentinel failover"),
    ("Audit ledger", "Append-only, hash-chained decisions", "Postgres table + WORM bucket mirror", "Primary + standby + object lock"),
    ("KMS / Vault", "Key custody, envelope keys, secrets", "HashiCorp Vault + HSM or KMS", "HA pair, 90-day rotation"),
    ("Observability", "Metrics, logs, traces, alerts", "Prometheus, Grafana, Loki, OpenTelemetry", "Sidecar + central store"),
]

# --------------------------------------------------------------------------- #
# 5 - zones
# --------------------------------------------------------------------------- #
ZONES = [
    ("Internet / campus Wi-Fi", "n/a",
     "Student and staff devices, admin laptops", "HTTPS 443 only, rate limited at the edge"),
    ("DMZ", "10.20.10.0/24",
     "Edge firewall, WAF, lb-01, lb-02, VIP", "443 in from internet; 8443 only out to the app VLAN"),
    ("Application", "10.20.20.0/24",
     "app-01..03, workers, gpu-infer-01, redis-01", "From DMZ: 8443 to app nodes only; no inbound to Redis"),
    ("Data", "10.20.30.0/24",
     "pg-primary, pg-standby, minio-01..04, audit WORM", "From application VLAN only: 5432 / 9000 / 6379; no internet route"),
    ("Gate LAN (per site)", "10.20.40.0/24",
     "Kiosk, edge node, camera, UPS, tamper sensor", "Outbound WireGuard + mTLS to app-01 only; no inbound"),
    ("DR / offsite", "provider-defined",
     "Encrypted backups, WAL archive, restore host", "Append-only writes from the data VLAN; restore path tested quarterly"),
]

# --------------------------------------------------------------------------- #
# 6 - load balancer
# --------------------------------------------------------------------------- #
LB_POLICY = [
    ("DNS", "Campus DNS / anycast", "Health-checked A records, TTL 30 s",
     "Resolve the VIP; withdraw a site on failure", "Failover to DR VIP; clients retry with backoff"),
    ("L4", "HAProxy 2.9 + keepalived", "leastconn across L7 nodes",
     "TCP connect + HTTP /healthz every 2 s", "VRRP moves the VIP to the surviving node in under 1 s"),
    ("L7", "Envoy / NGINX", "least_conn for API; least_response_time for inference; ip_hash only for WebSocket",
     "Active /healthz (3 s) + passive outlier ejection", "Eject upstream for 30 s, retry next node"),
    ("Routing", "Path and header based", "/api/v1/* app pool; /ws/* sticky; /internal/infer inference pool; /static/* cache 1 h",
     "Per-pool readiness", "Static keeps serving from cache during an outage"),
    ("Limits", "Per IP, device, student", "20 rps per IP, burst 40; 10 MB body cap; 10 s header timeout; 200 conns per IP",
     "429 with Retry-After; counters in Redis", "Shed load before the app tier saturates"),
    ("Release", "Weighted upstreams", "Canary 5% -> 50% -> 100%; blue / green switch",
     "/readyz must pass before a node takes traffic", "Connection draining 30 s; retries only on idempotent calls"),
]

LB_SIZING = [
    ("Identities enrolled", "20,000 assumed", "50,000", "2.5x"),
    ("Verifications per day", "40,000 (2 per student)", "200,000", "5x"),
    ("Peak request rate", "~2.2 rps (8,000 in 07:00-09:00)", "50 rps", "22x"),
    ("App tier", "3 x 4 vCPU, ~50 rps each", "3 nodes running, 1 spare on standby", "3x"),
    ("Inference", "1 GPU ~150 embeddings/s", "GPU + CPU fallback ~20/s", "7x"),
    ("Template search", "20k x 512-d HNSW, under 10 ms", "200k templates", "10x"),
]

# --------------------------------------------------------------------------- #
# 9 - models
# --------------------------------------------------------------------------- #
MODELS = [
    ("ArcFace w600k_r50\n(InsightFace buffalo_l)", "R50 (~44M)", "~99.8%", "Code MIT; weights free for non-commercial / research use", "Server default: best free accuracy per compute; the pack also ships the SCRFD detector and 106-point landmarks"),
    ("ArcFace R100\n(glint360k)", "R100 (~65M)", "~99.8%", "Research use", "Only if a GPU is available and accuracy matters more than latency"),
    ("AuraFace-v1", "R50-class", "n/a", "Commercially usable open weights", "License-clean drop-in if the project is commercialised; inference-only, no training code"),
    ("EdgeFace-s", "3.65M", "99.78%", "Open (verify LICENSE before commercial use)", "On-device default: 99.78% LFW at 306 MFLOPs"),
    ("EdgeFace-xs", "1.77M", "99.73%", "Open (verify LICENSE)", "Low-end phones and Raspberry Pi: 154 MFLOPs, int8 friendly"),
    ("MobileFaceNet", "~1M", "~99.4%", "Permissive", "Fallback if the EdgeFace conversion misbehaves on a specific device"),
]

RECIPE = [
    ("Data", "500+ identities x 5 images is the comfortable minimum; 105 identities (one per student cohort) is the floor. "
             "3-5 images per person: straight, left, right, glasses on/off. Consent recorded per image."),
    ("Split", "Identity-disjoint train / val / test. Never let the same person appear in train and test - that is how projects "
              "report 99.9% and fail at the gate."),
    ("Preprocess", "SCRFD detect, 5-point similarity transform to 112x112 RGB, x/127.5-1 normalisation. Identical code path in "
                   "training, server inference and the device export."),
    ("Augmentation", "Yaw +-30 deg, pitch +-20 deg, brightness / contrast jitter, motion blur, JPEG 60-95, random occlusion. Simulate "
                     "gate lighting, not studio lighting."),
    ("Loss", "ArcFace additive angular margin (s = 64, m = 0.5) with sub-centre K = 3. Hard-negative mining per batch."),
    ("Schedule", "Freeze the backbone for 2 epochs (head only), then unfreeze layer4 with LR 1e-4, 10-15 epochs, cosine decay. "
                 "Batch 64 identities x 4 images with a balanced sampler."),
    ("Calibrate", "Set the threshold and the top-1 vs top-2 margin on the validation set only. Re-check per site: gate lighting "
                  "shifts the optimum."),
    ("Export", "ONNX opset 17 for the server; TFLite int8 (representative dataset of 500 campus faces) for the device. Fail the build "
               "if server and device embeddings differ by more than 1e-4 cosine."),
    ("Ship gate", "Promote only if TAR@FAR 1e-3 improves on the pretrained baseline and no demographic group drops more than 2 "
                  "percentage points."),
]

METRICS = [
    ("TAR at FAR = 1e-3", ">= 99.0%", "Held-out identities, 3 lighting conditions, phone + kiosk cameras"),
    ("FRR at operating point", "<= 1.0%", "Same as above; this is the number students feel"),
    ("EER", "<= 1.0%", "From the ROC curve"),
    ("PAD APCER at BPCER 5%", "<= 1.0%", "Printed photo, screen replay, paper mask, video replay, virtual camera"),
    ("Per-group TAR gap", "<= 2 pp", "Skin tone, glasses, head covering, age band, gender"),
    ("Latency p95", "<= 800 ms", "Server round trip, 20k templates, warmed model"),
    ("Model size on device", "<= 5 MB", "TFLite int8, must load in under 300 ms"),
]

# --------------------------------------------------------------------------- #
# 10 - security
# --------------------------------------------------------------------------- #
THREATS = [
    ("Printed photo or phone screen held to the camera", "High", "C20 passive PAD with texture / depth cues; C4 gate camera has a fixed housing and no screen in frame"),
    ("Deepfake or virtual-camera injection from a rooted phone", "High", "C20 active challenge (random blink / turn), C1 Play Integrity, C2 pinning, C5 signed models"),
    ("Stolen or unlocked phone used to verify", "Medium", "C3 device-bound keys, C13 10-minute tokens, C14 session timeout and revocation, C15 nonce"),
    ("Insider marks a student present without a face", "High", "C12 no silent override, C26 every override in the hash chain, C11 MFA, weekly exception report to the registrar"),
    ("Database dump or template inversion", "High", "C21 AES-256 + KMS, C22 embeddings only and revocable, C25 RLS + encrypted backups, C8 data VLAN has no internet route"),
    ("Mass enumeration of the API to find who is enrolled", "Medium", "C19 per-device and per-student rate limits, C16 schema validation, C15 single-use nonces, C26 alerting on bursts"),
    ("Offline edge node stolen from a gate", "Medium", "C3 SQLCipher with a device-bound key, C4 tamper switch plus locked enclosure, C5 model signing, C21 encrypted gallery"),
    ("Volumetric DDoS at 07:00 gate opening", "Medium", "C7 edge scrubbing, C8 segmentation, offline mode (Figure 7) so the gate keeps working without the core"),
    ("Lawful-basis or consent failure", "High", "C23 versioned per-purpose consent, DPIA before the pilot, C24 30-day purge, C30 breach runbook"),
]

CONTROLS = [
    ("C1", "Device attestation", "Play Integrity API on every gate request; unattested devices may read their own data but cannot enrol or verify; kiosk devices hold a provisioned client certificate."),
    ("C2", "Certificate pinning and mTLS", "The APK pins the API certificate; the edge node and all services authenticate with mTLS; pinning failure is fatal, not a warning."),
    ("C3", "Keystore and encrypted storage", "Keys live in the Android Keystore (hardware-backed where available); the offline queue and gallery live in SQLCipher, never in plain files."),
    ("C4", "Kiosk lockdown and tamper detection", "Android LockTask / Chromium kiosk, USB mass-storage disabled, sealed enclosure with a tamper switch that raises an alert and blanks the local gallery."),
    ("C5", "Signed model updates", "Model files are Ed25519-signed and hash-pinned; the device refuses unsigned or downgraded models and reports the loaded version every heartbeat."),
    ("C6", "TLS 1.3 and HSTS", "TLS 1.3 only with modern ciphers, HSTS with preload, OCSP stapling, port 80 closed, no mixed content in the PWA."),
    ("C7", "WAF and DDoS protection", "ModSecurity CRS at the L7 layer, anomaly threshold 5, bot scoring, geo / ASN rules, 10 MB body cap, volumetric scrubbing upstream."),
    ("C8", "Segmentation", "Four VLANs plus DR (Table 6). Default-deny east-west; the data VLAN accepts traffic only from the application VLAN and has no internet route."),
    ("C9", "IDS / IPS and egress filtering", "Suricata on a mirror port with alerting into the SIEM; egress allowlist limited to the SIS, SMS gateway, NTP and the update mirror."),
    ("C10", "Service-to-service mTLS", "Envoy / Linkerd mTLS with SPIFFE identities between gateway, services and database proxies; no plaintext internal traffic, no long-lived shared secrets."),
    ("C11", "SSO and MFA for staff", "Staff and admins authenticate against the campus IdP over OIDC with MFA (TOTP or WebAuthn); students use SSO or a one-time link, never a shared password."),
    ("C12", "RBAC and ABAC, least privilege", "Roles: student, gatekeeper, registrar, security admin, auditor. Location scope and time window are attributes; deny by default; no silent override - a reason code is mandatory."),
    ("C13", "Short-lived tokens", "10-minute EdDSA access tokens with audience and scope claims; 30-day refresh tokens rotate on use with reuse detection."),
    ("C14", "Session management", "15-minute idle timeout for admin sessions, 8 h for students; server-side revocation list; forced logout on role change or consent withdrawal."),
    ("C15", "Anti-replay", "Per-request nonce plus timestamp window of 60 s and a server-side request id; verify calls are single-use; mutating APIs require an idempotency key."),
    ("C16", "Input and schema validation", "OpenAPI / JSON Schema validation at the gateway, strict image MIME sniffing, maximum dimensions and pixel budget, unknown fields rejected."),
    ("C17", "Parameterised queries", "SQLAlchemy / psycopg parameter binding only, no string-built SQL; separate least-privilege database users per service; migrations reviewed and versioned."),
    ("C18", "Security headers and CSP", "CSP default-src 'self', frame-ancestors 'none', X-Content-Type-Options nosniff, Referrer-Policy strict-origin-when-cross-origin, Permissions-Policy camera=(self)."),
    ("C19", "Rate limiting and bot defence", "20 rps per IP (burst 40) at the load balancer, tighter per-student limits, exponential lockout after five failures, CAPTCHA only on web enrolment."),
    ("C20", "Liveness and injection detection", "Passive MiniFASNet on every frame plus a random active challenge at the gate; reject virtual cameras, screen capture streams and replayed video; log APCER / BPCER."),
    ("C21", "Encryption at rest", "AES-256-GCM with KMS envelope keys, per-object data keys, 90-day rotation, encrypted database volumes and TDE-class protection on backups."),
    ("C22", "Template protection", "Store 512-d embeddings by default, never raw faces; templates are per-person salted and revocable (ISO/IEC 24745 style); a leaked template is not a photograph."),
    ("C23", "Consent and purpose limitation", "Versioned per-purpose consent (enrolment, gate, analytics), DPIA before the pilot, no secondary use, withdrawal propagates to every template within 72 h."),
    ("C24", "Retention and data-subject rights", "Automated purge jobs per the retention table (Table 12); export and deletion requests handled through the self-service portal with an audit trail."),
    ("C25", "Row-level security and backups", "RLS restricts rows by role and scope; backups are encrypted, access is audited, and restore is exercised quarterly."),
    ("C26", "Audit chain and SIEM", "Every decision, override and enrolment appended with prev_hash; mirrored to a WORM bucket; SIEM correlates mass failures, impossible travel and after-hours overrides."),
    ("C27", "Secure pipeline", "CI gates: Semgrep (SAST), OWASP ZAP baseline (DAST), Trivy (images), dependency audit, cosign signatures, SBOM published per release."),
    ("C28", "Secrets management", "Vault or a managed secret store, no secrets in the repository or images, short-lived database credentials, pre-commit secret scanning, documented rotation."),
    ("C29", "Hardening and patching", "Minimal base images, non-root containers, read-only filesystems, CIS benchmark host hardening, monthly patch window with a 72-hour SLA for criticals."),
    ("C30", "Assurance and response", "External penetration test before the pilot, red-team PAD session, tabletop incident response, restore drill, and a written breach-notification runbook."),
]

# --------------------------------------------------------------------------- #
# 11 - data
# --------------------------------------------------------------------------- #
RETENTION = [
    ("Raw enrolment images", "Enrolment, manual review, re-modelling", "30 days, then automatic purge (opt-in only)", "Registrar + enrolment officer"),
    ("Face templates (embeddings)", "Verification", "Until withdrawal or graduation + 30 days", "Verification service, read-only"),
    ("Verification events", "Gate operations, appeals", "12 months", "Gatekeeper (own site), security admin"),
    ("Audit ledger", "Accountability, disputes", "24 months, WORM mirror", "Auditor (read-only), never updatable"),
    ("Consent records", "Proof of lawful basis", "6 years after withdrawal or as local law requires", "Data protection officer"),
    ("Application logs (no biometrics)", "Operations, security", "90 days", "Platform team"),
    ("Backups", "Recovery", "35-day rolling, encrypted, offsite", "Platform team with audited access"),
]

# --------------------------------------------------------------------------- #
# 12 - SLOs
# --------------------------------------------------------------------------- #
SLOS = [
    ("Gate availability", "99.9% during 06:00-22:00", "Under 30 minutes of downtime per month in gate hours"),
    ("Verify latency", "p95 <= 800 ms, p99 <= 1.5 s", "Server-side, warmed model, 20k templates"),
    ("On-device latency", "p95 <= 400 ms", "Capture to local decision on a mid-range Android phone"),
    ("Error rate", "< 0.5% of 5xx responses", "Measured at the load balancer per route"),
    ("Offline autonomy", "24 h at 10,000 local templates", "Local gallery and queue survive a full shift without a link"),
    ("Recovery", "RTO 1 h, RPO 15 min", "Standby promotion plus WAL archive replay"),
    ("Fairness", "No group TAR gap over 2 pp", "Measured every release on the held-out set"),
    ("Audit completeness", "100% of decisions chained", "An unchained decision fails the nightly integrity job"),
]

# --------------------------------------------------------------------------- #
# 13 - build order
# --------------------------------------------------------------------------- #
BUILD_ORDER = [
    ("Week 3", "Postgres + pgvector, API gateway, identity and consent, L4 / L7 skeleton at one host",
     "A token-protected /healthz through the load balancer; consent rows written"),
    ("Week 4", "Enrolment service, SCRFD + ArcFace inference, template storage, quality gates",
     "Enrol 10 test identities; a 1:N search returns the right person"),
    ("Week 5", "Verification orchestrator, liveness, decision policy, audit chain, admin console",
     "End-to-end verify with a real photo and a real spoof, both logged and chained"),
    ("Week 6", "Android APK (Capacitor + EdgeFace), offline queue, edge node, WAF, hardening",
     "Gate 1 runs from the APK; pull the network cable and it keeps verifying"),
    ("Weeks 7-9", "Load test, PAD battery, fairness evaluation, shadow pilot at gate 1",
     "TAR / FAR / FRR numbers from real traffic; no enforcement yet"),
    ("Weeks 10-13", "Fix top failure modes, second gate, SOP and training, final report",
     "Gate 2 live in shadow, then assisted enforcement with a human in the loop"),
]

# --------------------------------------------------------------------------- #
# 14 - risks
# --------------------------------------------------------------------------- #
RISKS = [
    ("Model licence blocks commercial use later", "High",
     "Keep inference behind an interface and the model version in the database, so AuraFace or a licensed model swaps in without touching the app.", ""),
    ("No GPU available", "Medium",
     "Ship CPU ONNX (ArcFace R50 runs ~20 embeddings/s on 8 vCPU) and push capture-side work to the device; latency budget still holds at gate volume.", ""),
    ("Fewer than 100 enrolled identities", "High",
     "Do not fine-tune the backbone: freeze it, calibrate threshold and margin, and invest in capture quality and augmentation instead.", ""),
    ("Android fragmentation", "Medium",
     "PWA fallback for any device where the TFLite delegate fails; server inference stays the reference path.", ""),
    ("Consent or DPIA delays", "High",
     "Start the DPIA in week 3 and run gates in shadow mode only; no enforcement before sign-off.", ""),
    ("Single campus site fails", "Medium",
     "Standby database plus offline edge nodes; DR host documented and restore-tested quarterly.", ""),
    ("Bias or false rejects anger students", "High",
     "Per-group evaluation every release, margin rule to cut lookalike false accepts, gatekeeper override, appeal route.", ""),
    ("Deepfake injection at scale", "Medium",
     "Random active challenge at the gate, device attestation, and never accept a verification that did not come from an attested device with a live camera path.", ""),
]

# --------------------------------------------------------------------------- #
# appendix A - figures
# --------------------------------------------------------------------------- #
FIGURES = [
    ("1", "01-context", "System context: people, platform, existing systems", "Section 1"),
    ("2", "02-three-tier", "Three-tier architecture: clients, application services, data", "Section 3"),
    ("3", "03-deployment", "Network deployment: DMZ, VLANs, gate LAN, DR", "Section 5"),
    ("4", "12-load-balancer", "Load balancing: VIP, LB pair, routing, pools, policy", "Section 6"),
    ("5", "04-verify-sequence", "Verification flow: liveness, embedding, match, audit", "Section 7.1"),
    ("6", "05-enrolment-sequence", "Enrolment flow: consent, quality, duplicate check, approval", "Section 7.2"),
    ("7", "06-offline-states", "Offline gate state machine and resynchronisation", "Section 7.3"),
    ("8", "09-mobile-app", "Android / PWA client internals", "Section 8"),
    ("9", "10-ml-pipeline", "Model fine-tune, evaluation and release pipeline", "Section 9"),
    ("10", "07-security-layers", "30 security controls in six defence-in-depth layers", "Section 10"),
    ("11", "08-data-model", "Data model: people, consent, templates, events, audit", "Section 11"),
    ("12", "11-trust-boundaries", "Data flow across trust boundaries", "Section 11"),
]

API = [
    ("POST /v1/enrolments", "-", "Open an enrolment session for the authenticated person (consent required)", "Student"),
    ("POST /v1/enrolments/{id}/samples", "-", "Upload one captured sample with quality metadata", "Student"),
    ("POST /v1/enrolments/{id}/submit", "-", "Run duplicate check and send to the registrar queue", "Student"),
    ("POST /v1/verify", "-", "Verify one frame or embedding; returns decision, score, margin, audit id", "Student / kiosk"),
    ("POST /v1/verify/batch", "-", "Replay queued offline events (idempotent, per event UUID)", "Edge node"),
    ("GET /v1/me/biometrics", "-", "Show what is stored and under which consent version", "Student"),
    ("DELETE /v1/me/biometrics", "-", "Withdraw consent and queue template deletion", "Student"),
    ("POST /v1/admin/overrides", "-", "Manual gate decision with a mandatory reason code", "Gatekeeper"),
    ("GET /v1/admin/events", "-", "Search events, export, inspect the audit chain", "Security admin / auditor"),
    ("POST /v1/admin/devices", "-", "Register a gate device and issue its certificate", "Security admin"),
    ("GET /healthz, /readyz", "-", "Liveness and readiness probes used by the load balancer", "Infrastructure"),
]


# --------------------------------------------------------------------------- #
def build():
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
    run = title.add_run("FaceGate - System Architecture")
    run.bold = True
    run.font.size = Pt(24)
    run.font.color.rgb = RGBColor.from_string(NAVY)

    sub = doc.add_paragraph()
    sub.paragraph_format.space_after = Pt(10)
    run = sub.add_run(
        "Web-first PWA plus an Android edge client, a three-tier core, load balancing, "
        "30 security controls, and a face-recognition model you can fine-tune with your own images."
    )
    run.font.size = Pt(11)
    run.font.color.rgb = RGBColor.from_string(MUTED)

    add_table(
        doc,
        ["Item", "Detail"],
        [("Document", "System architecture and design decisions (companion to the 13-week timetable)"),
         ("Version", "1.0 - 18 October 2026"),
         ("Scope", "Gates, offices, cafeteria and library on one platform; pilot at gate 1 then gate 2"),
         ("Team", "Raeey (technical lead), Mohamed (infrastructure), Bitaniya (data and ethics), Awel (operations), Hamdi (measurement)"),
         ("Diagrams", "12 Mermaid sources in diagrams/src, rendered to PNG and SVG in diagrams/png and diagrams/svg"),
         ("Related", "FaceGate-Timetable.docx (schedule and owners), facegate-tasks.csv (task list)")],
        [1.3, 5.6],
    )

    spacer(doc, 6)
    para(doc, "How to read this document", bold=True, size=11, color=NAVY)
    para(doc,
         "Sections 1 to 3 give the decisions and the three-tier picture. Sections 4 to 8 cover the runtime: "
         "components, network zones, load balancing and the three critical flows. Section 9 is the model and the "
         "fine-tuning recipe. Section 10 is the security architecture with all 30 controls. Sections 11 to 14 cover "
         "data and privacy, service levels, the build order inside your three months, and the risks. "
         "Full-resolution diagrams live in the diagrams folder; each figure is regenerated from its .mmd source.")

    # ---------------- 1 decisions + context ----------------
    heading(doc, "1. Decision summary", new_page=True)
    para(doc, "Eight decisions define the system. Everything later in this document follows from them.")
    add_table(doc, ["Decision", "Choice", "Why"], DECISIONS, [1.25, 2.35, 3.3], size=8.5)
    spacer(doc, 4)
    fig(doc, "01-context.png", 1, "System context - who and what the platform talks to", PORT_W, 4.6)

    # ---------------- 2 requirements ----------------
    heading(doc, "2. Requirements the architecture must satisfy", new_page=True)
    para(doc, "These are the acceptance criteria for the design. Each one is verifiable in testing week.")
    add_table(doc, ["ID", "Requirement", "Acceptance criterion"], REQUIREMENTS, [0.55, 2.05, 4.3], size=8.5)

    # ---------------- 3 tiers ----------------
    heading(doc, "3. The three-tier architecture", new_page=True)
    para(doc,
         "Presentation, application and data are separated so that a compromise or a crash in one tier does not "
         "reach the others. The client tier is dumb on purpose: it captures, shows a decision and holds no policy. "
         "The application tier holds every rule and is stateless, so replicas can be added or killed freely. "
         "The data tier is reachable only from the application tier and has no route to the internet.")
    fig(doc, "02-three-tier.png", 2, "Three-tier architecture with the edge node and the cross-cutting toolchain", PORT_W, 6.6)
    spacer(doc, 4)
    add_table(
        doc,
        ["Tier", "What runs there", "Scaling", "If it fails"],
        [("1 - Presentation",
          "PWA, Android APK, gate kiosk, admin and gatekeeper consoles",
          "Static assets on a CDN; nothing stateful; one build serves every device",
          "Students switch to a browser; the gate falls back to the offline path or to a gatekeeper"),
         ("2 - Application",
          "Load balancers, WAF, API gateway, eight domain services, inference, workers, edge sync",
          "Stateless containers, 3+ replicas, autoscaled on CPU and request rate",
          "The load balancer ejects an unhealthy node; the gate buffers and replays; core features stay up"),
         ("3 - Data",
          "PostgreSQL 16 + pgvector, MinIO object store, Redis, audit ledger, KMS, backups",
          "Primary with streaming standby; erasure-coded object store; sentinel-managed Redis",
          "Standby is promoted (RPO 15 min); losing Redis only costs cache warmth")],
        [1.15, 2.35, 1.8, 1.6],
        size=8.5,
    )

    # ---------------- 4 components ----------------
    heading(doc, "4. Component catalogue", new_page=True)
    para(doc,
         "This is the shopping list: what each component does, what to build it with, and how it survives a failure. "
         "Anything not in this table is not part of v1.")
    add_table(doc, ["Component", "Responsibility", "Technology", "Failure / scaling"], COMPONENTS, [1.35, 2.35, 1.65, 1.55], size=8)

    # ---------------- 5 deployment (landscape) ----------------
    landscape_section(doc)
    heading(doc, "5. Network deployment")
    para(doc,
         "Six zones, default-deny between them. Addresses are an example plan - keep the shape, use your campus ranges. "
         "The database subnet has no internet route at all, which is what makes a dump require an active intrusion "
         "rather than a leaked password.")
    fig(doc, "03-deployment.png", 3, "Deployment topology: DMZ, application VLAN, data VLAN, gate LAN and DR", LAND_W, 4.6)
    spacer(doc, 2)
    add_table(doc, ["Zone", "Example range", "Contains", "Allowed traffic"], ZONES, [1.35, 1.5, 3.0, 3.45], size=8.5)

    # ---------------- 6 load balancing (landscape) ----------------
    landscape_section(doc)
    heading(doc, "6. Load balancing and capacity")
    para(doc,
         "Two layers, because they fail differently. L4 keeps connections flowing and owns the VIP; L7 terminates TLS, "
         "routes by path and applies policy. Both nodes are active, so failover is a VIP move, not a restart.")
    fig(doc, "12-load-balancer.png", 4, "Load balancer: VIP, node pair, routing rules, upstream pools and release policy", LAND_W, 4.5)
    spacer(doc, 2)
    add_table(doc, ["Layer", "Product", "Algorithm", "Health check", "On failure"], LB_POLICY, [1.0, 1.55, 2.6, 2.05, 2.1], size=8)
    spacer(doc, 4)
    para(doc, "No sticky sessions for API traffic. Tokens are stateless, so any node can serve any request; only the "
              "WebSocket console is pinned, and only because a socket cannot be re-balanced mid-stream. Retries are "
              "restricted to idempotent calls, which is why verify calls carry an idempotency key.")
    add_table(doc, ["Dimension", "Measured / assumed", "Design capacity", "Headroom"], LB_SIZING, [2.3, 2.6, 3.0, 1.4], size=8.5)

    # ---------------- 7 flows ----------------
    landscape_section(doc)
    heading(doc, "7.1 Verification flow")
    para(doc,
         "One verify call: liveness, then a single embedding, then a nearest-neighbour search in pgvector. The decision "
         "uses a threshold and a margin - the best match must beat the runner-up by a margin, which is what stops "
         "lookalike false accepts. Scores are logged; images are not, unless retention was consented.")
    fig(doc, "04-verify-sequence.png", 5, "Verification sequence from client to audit ledger", LAND_W, 4.4)
    bullets(doc, [
        "Failures return a generic reason and a code the student can quote at the gate; the detailed cause stays in the audit record.",
        "The whole path is idempotent: a retried request cannot create two gate events.",
        "If liveness or quality fails, no embedding is computed, so a spoof attempt never touches the template store.",
    ], size=9)

    landscape_section(doc)
    heading(doc, "7.2 Enrolment flow")
    para(doc,
         "Enrolment is where data protection is won or lost: consent is captured first and versioned, quality is enforced "
         "during capture rather than after, and a duplicate check runs against the whole gallery before a human approves.")
    fig(doc, "05-enrolment-sequence.png", 6, "Enrolment sequence: consent, capture, quality, duplicate check, approval", LAND_W, 4.4)
    bullets(doc, [
        "3-5 accepted samples are averaged into one template so a single bad photo cannot poison the gallery.",
        "A duplicate above the review threshold goes to the registrar, not to an automatic reject - siblings and twins exist.",
        "Raw images are encrypted, tagged with a purge date, and deleted by a scheduled job, not by hand.",
    ], size=9)

    portrait_section(doc)
    heading(doc, "7.3 Offline gate behaviour")
    para(doc,
         "Gates must work when the network does not. The edge node holds an encrypted gallery pinned to a signed model "
         "version and keeps verifying; events queue locally and replay idempotently when the link returns.")
    fig(doc, "06-offline-states.png", 7, "Offline state machine and resynchronisation rules", 5.4, 5.4)
    bullets(doc, [
        "Offline decisions are tagged, so evaluation can separate them from online traffic.",
        "Server wins on template changes; events are never dropped, only replayed - a duplicate is cheaper than a missing entry.",
        "Clock skew over two minutes goes to human review instead of silently mis-ordering the day's events.",
    ], size=9)

    # ---------------- 8 client ----------------
    heading(doc, "8. Client strategy: one codebase, two shells", new_page=True)
    para(doc,
         "The request was 'runs on Android, optimised, or web-based and reachable from any device'. Doing both is cheaper "
         "than choosing: the same Next.js application is served as a PWA to every browser and wrapped by Capacitor into an "
         "APK for gate duty, where native camera access, on-device inference and encrypted local storage matter.")
    fig(doc, "09-mobile-app.png", 8, "Client internals: PWA shell, on-device ML, encrypted queue, sync engine", 5.2, 6.2)
    spacer(doc, 2)
    add_table(
        doc,
        ["Capability", "PWA (any device)", "Android APK"],
        [("Access", "URL, installable, no store", "Side-loaded or managed-play APK"),
         ("Capture", "getUserMedia, rear / front camera", "CameraX, USB camera, kiosk camera"),
         ("Inference", "Server-side ArcFace by default", "EdgeFace int8 on device, server as fallback"),
         ("Offline", "Service worker shell only", "Encrypted gallery + queue, full offline verify"),
         ("Device trust", "Attestation not available", "Play Integrity + certificate pinning"),
         ("Best for", "Students, staff, admin, appeals", "Gates, gatekeeper handhelds, kiosk")],
        [1.5, 2.7, 2.7],
        size=8.5,
    )
    spacer(doc, 4)
    para(doc, "Android optimisation checklist", bold=True, size=10.5, color=NAVY)
    add_table(
        doc,
        ["Technique", "Effect"],
        [("CameraX ImageAnalysis at 640x480, keep-screen-on, front camera mirrored", "~30 fps preview and a stable frame for capture in under 150 ms"),
         ("ML Kit (or BlazeFace) detection before recognition", "5-10 ms per frame, so the expensive model runs only on a clean, upright face"),
         ("EdgeFace-xs int8 TFLite with the NNAPI delegate, GPU delegate as fallback", "15-40 ms embedding on a mid-range phone; 1.8 MB model loads in under 300 ms"),
         ("Send the embedding, not the frame, when policy allows", "2 KB instead of ~200 KB: faster on weak Wi-Fi and far better for privacy"),
         ("WorkManager batch sync with exponential backoff", "Survives Doze and poor signal; under 3% battery per shift"),
         ("SQLCipher queue with a Keystore-wrapped key", "Queue and gallery are unreadable if the device is stolen"),
         ("LockTask kiosk mode, pinning, Play Integrity", "Tamper resistance and no accidental navigation at the gate")],
        [4.0, 2.9],
        size=8.5,
    )

    # ---------------- 9 model ----------------
    heading(doc, "9. Recognition model and fine-tuning", new_page=True)
    para(doc,
         "Server default is the InsightFace buffalo_l pack: SCRFD-10GF for detection and alignment, ArcFace w600k_r50 for "
         "the 512-dimensional embedding. It is the strongest free checkpoint that still runs comfortably on one modest GPU. "
         "On the phone, EdgeFace-s or EdgeFace-xs is the best accuracy per milliwatt in the open literature, and it exports "
         "cleanly to int8 TFLite. The buffalo_l weights are free for research and non-commercial use - fine for a university "
         "project; if this is ever commercialised, switch the recogniser to AuraFace (commercially usable open weights) "
         "behind the same interface.")
    add_table(doc, ["Model", "Params", "LFW", "Licence", "Role in FaceGate"], MODELS, [1.6, 0.85, 0.7, 1.65, 2.1], size=8)
    spacer(doc, 4)
    fig(doc, "10-ml-pipeline.png", 9, "Fine-tuning, evaluation and release pipeline", PORT_W, 5.6)

    heading(doc, "9.1 Fine-tuning recipe", size=11.5)
    para(doc,
         "Fine-tune to close the domain gap: campus lighting, gate angles, phone cameras and the skin-tone mix of your own "
         "population. Do not fine-tune with fewer than about 100 identities - below that you are memorising, not learning.")
    add_table(doc, ["Step", "Setting"], RECIPE, [1.4, 5.5], size=8.5)

    heading(doc, "9.2 Evaluation targets", size=11.5)
    para(doc, "Measure on identities the model has never seen. These are the numbers that decide whether the pilot enforces "
              "or only advises.")
    add_table(doc, ["Metric", "Target", "How it is measured"], METRICS, [2.1, 1.5, 3.3], size=8.5)

    # ---------------- 10 security ----------------
    portrait_section(doc)
    heading(doc, "10. Security architecture - 30 controls in six layers")
    para(doc,
         "Defence in depth: each layer assumes the one before it has already been breached. The 30 controls below map onto "
         "ISO/IEC 27001 Annex A themes, OWASP ASVS level 2, and ISO/IEC 30107-3 for the presentation-attack testing.")
    fig(doc, "07-security-layers.png", 10, "Thirty controls across device, network, identity, application, data and operations", 5.9, 6.3)
    spacer(doc, 2)
    para(doc, "10.1 Threat model - what each control is actually for", bold=True, size=10.5, color=NAVY)
    add_table(doc, ["Threat", "Severity", "Primary controls"], THREATS, [2.4, 0.6, 3.9], size=8.5)

    landscape_section(doc)
    heading(doc, "10.2 The 30 controls")
    add_table(doc, ["#", "Control", "How it is implemented in FaceGate"], CONTROLS, [0.45, 1.75, 7.1], size=8)

    # ---------------- 11 data ----------------
    portrait_section(doc)
    heading(doc, "11. Data model and privacy")
    para(doc,
         "Consent is a first-class row, not a checkbox in a form. Templates are separate from people so they can be revoked "
         "and re-issued per model version, and the audit ledger chains every decision so a dispute can be settled without "
         "trusting the operator.")
    fig(doc, "08-data-model.png", 11, "Core data model", PORT_W, 6.3)
    spacer(doc, 2)
    add_table(doc, ["Data", "Purpose", "Retention", "Who can read it"], RETENTION, [1.7, 1.9, 1.8, 1.5], size=8)

    heading(doc, "11.1 Where data crosses a trust boundary", size=11.5)
    para(doc,
         "Four zones and one rule: biometric data is minimised at capture time and encrypted at rest at every hop. "
         "The device is treated as hostile, the DMZ as disposable, the application tier as the only place policy runs, "
         "and the data tier as a vault with no outbound path.")
    fig(doc, "11-trust-boundaries.png", 12, "Data flow and trust boundaries", 4.6, 5.2)

    # ---------------- 12 SLOs ----------------
    heading(doc, "12. Service levels and capacity", new_page=True)
    add_table(doc, ["Measure", "Target", "Notes"], SLOS, [2.1, 2.2, 2.6], size=8.5)
    spacer(doc, 4)
    para(doc,
         "Storage at 20,000 identities: about 25 GB of raw images if every enrolment keeps five samples (much less once the "
         "30-day purge runs), 41 MB of templates (20,000 x 512 x 4 bytes), roughly 40 MB per day of verification events, and "
         "around 15 GB per year of events plus their audit records. One modest server with a single GPU covers this with room "
         "to spare - the design is bounded by gates, not by compute.")

    # ---------------- 13 build order ----------------
    heading(doc, "13. Build order inside the 13 weeks", new_page=True)
    para(doc, "The architecture lands in this order. Each row ends with a check you can run, not a feeling.")
    add_table(doc, ["When", "What gets built", "Exit check"], BUILD_ORDER, [0.85, 4.15, 1.9], size=8.5)

    # ---------------- 14 risks ----------------
    heading(doc, "14. Risks and open decisions", new_page=True)
    add_table(doc, ["Risk", "Impact", "Mitigation"], [(r[0], r[1], r[2]) for r in RISKS], [2.3, 0.8, 3.8], size=8.5)
    spacer(doc, 4)
    para(doc, "Open decisions for the team: on-premises or cloud hosting for the core (this design assumes on-premises because "
              "biometric data residency favours it), the exact consent wording and DPIA timeline, and whether the first pilot "
              "enforces or only advises - the architecture supports either, but the plan should assume shadow mode first.")

    # ---------------- appendices ----------------
    heading(doc, "Appendix A - Diagram index", new_page=True)
    para(doc, "Every figure is generated from a Mermaid source file, so a change to the design is a change to text, not a "
              "redraw by hand.")
    add_table(doc, ["Fig", "Source file", "What it shows", "Used in"], FIGURES, [0.5, 1.7, 3.6, 1.1], size=8.5)

    heading(doc, "Appendix B - API surface (v1)", new_page=True)
    add_table(doc, ["Endpoint", "Auth", "Purpose", "Caller"], API, [2.35, 0.55, 2.9, 1.1], size=8.5)

    heading(doc, "Appendix C - Regenerating the diagrams", new_page=True)
    para(doc, "Mermaid CLI is already installed on this machine. From the project folder:")
    code = doc.add_paragraph()
    code.paragraph_format.space_before = Pt(2)
    code.paragraph_format.space_after = Pt(6)
    run = code.add_run("bash diagrams/render.sh")
    run.font.name = "Consolas"
    run.font.size = Pt(10)
    para(doc, "That renders every .mmd source to diagrams/svg (vector, for slides) and diagrams/png (2x, for this document). "
              "To change a diagram, edit diagrams/src/<name>.mmd and re-run the script; the sources are plain text and can be "
              "reviewed in a pull request like code. Theme colours and fonts live in diagrams/mermaid-config.json, and the "
              "browser used for rendering is pinned in diagrams/puppeteer.json.")

    # ---------------- footer ----------------
    footer = doc.sections[0].footer
    par = footer.paragraphs[0]
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = par.add_run("FaceGate \u00b7 system architecture \u00b7 page ")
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
    props.title = "FaceGate - System Architecture"
    props.subject = "Three-tier architecture, load balancing, 30 security controls, model and fine-tuning"
    props.author = "FaceGate project team (5 students)"
    props.category = "System design"

    doc.save(OUT)
    return OUT


if __name__ == "__main__":
    path = build()
    print("wrote", path, os.path.getsize(path), "bytes")
