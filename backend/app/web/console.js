"use strict";

/* Enrolment console.
 *
 * Four screens: who to enrol, the photo batch, the review queue, and the live
 * pane that tails the audit chain. The API is
 * the source of truth for every rule - which photos were accepted, what angles
 * the batch still misses, whether a submit has to wait for a registrar - so this
 * file only renders what the server says and never recomputes a threshold.
 */

const CHUNK = 8;              // photos per request: 20-30 in one body hits the 64 MB cap
const MAX_PHOTOS = 40;

const $ = (id) => document.getElementById(id);

const state = {
  officer: null,     // { personId, roles }
  person: null,      // { person_id, full_name, identifiers }
  sessionId: null,
  session: null,
  photos: [],        // { name, url, accepted, reasons, duplicate_of, quality }
  uploading: false,
  live: {            // the audit tail shown in the live pane
    entries: [],
    batches: [],       // enrolled sessions, with the actions that apply to them
    paused: false,
    timer: null,
    openSession: null, // a batch whose photos are expanded; polling holds the list
  },
};

const LIVE_POLL_MS = 5000;

function shortId(value) {
  return value ? value.slice(0, 8) + "\u2026" : "";
}

function canEditBatches() {
  if (!state.officer) return false;
  const roles = String(state.officer.roles || "").toLowerCase().split(/[\s,]+/);
  return roles.some((role) =>
    role === "registrar" || role === "security_admin" || role === "enrolment_officer");
}

/* ------------------------------------------------------------------ plumbing */

function authHeaders() {
  return { "X-Person-Id": state.officer.personId, "X-Roles": state.officer.roles };
}

function describeError(body, status) {
  let detail = body && body.detail !== undefined ? body.detail : body;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") {
    if (typeof detail.detail === "string") return detail.detail;
    if (detail.error) return String(detail.error);
  }
  return "request failed (HTTP " + status + ")";
}

async function api(path, options) {
  options = options || {};
  const init = { method: options.method || "GET", headers: authHeaders() };
  if (options.json !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.json);
  } else if (options.form) {
    init.body = options.form;
  }
  const response = await fetch(path, init);
  const text = await response.text();
  let body = null;
  if (text) {
    try { body = JSON.parse(text); } catch (err) { body = { detail: text }; }
  }
  if (!response.ok) {
    const error = new Error(describeError(body, response.status));
    error.status = response.status;
    error.body = body;
    error.detail = body && body.detail !== undefined ? body.detail : null;
    throw error;
  }
  return body;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

function ago(iso) {
  if (!iso) return "";
  const seconds = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (!isFinite(seconds)) return "";
  if (seconds < 5) return "just now";
  if (seconds < 60) return seconds + "s ago";
  if (seconds < 3600) return Math.floor(seconds / 60) + "m ago";
  if (seconds < 86400) return Math.floor(seconds / 3600) + "h ago";
  return Math.floor(seconds / 86400) + "d ago";
}

function when(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  return date.toLocaleString(undefined, {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

/* ------------------------------------------------------------------ views */

function showView(name) {
  ["signin", "enrol", "queue", "live"].forEach((view) => {
    $("view-" + view).classList.toggle("hidden", view !== name);
  });
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.classList.toggle("is-active", tab.dataset.view === name);
  });
  // Only the visible pane should be polling for anything.
  pollLive(name === "live" && !state.live.paused);
}

function signIn() {
  const personId = $("signin-person").value.trim();
  const roles = $("signin-roles").value.trim() || "student";
  if (!personId) {
    $("signin-error").textContent = "A person id is required.";
    $("signin-error").classList.remove("hidden");
    return;
  }
  $("signin-error").classList.add("hidden");
  state.officer = { personId: personId, roles: roles };
  sessionStorage.setItem("facegate.officer", JSON.stringify(state.officer));
  $("who-label").textContent = roles + " \u00b7 " + personId.slice(0, 8) + "\u2026";
  $("sign-out").classList.remove("hidden");
  showView("enrol");
  refreshQueueCount();
}

function restoreSession() {
  const saved = sessionStorage.getItem("facegate.officer");
  if (!saved) { showView("signin"); return; }
  try { state.officer = JSON.parse(saved); } catch (err) { showView("signin"); return; }
  $("signin-person").value = state.officer.personId;
  $("signin-roles").value = state.officer.roles;
  $("who-label").textContent = state.officer.roles + " \u00b7 " + state.officer.personId.slice(0, 8) + "\u2026";
  $("sign-out").classList.remove("hidden");
  showView("enrol");
  refreshQueueCount();
}

/* ------------------------------------------------------------------ students */

async function searchStudents() {
  const query = $("search-q").value.trim();
  const list = $("search-results");
  clear(list);
  if (!query) return;
  try {
    const [register, people] = await Promise.all([
      rosterSearch(query),
      api("/v1/admin/people?q=" + encodeURIComponent(query))
        .then((body) => body.people).catch(() => []),
    ]);
    if (!register.length && !people.length) {
      list.appendChild(el("li", "muted", "Nobody matches that. Add the student below."));
      return;
    }
    // One row per student: somebody already enrolled is in both lists, and the
    // register row carries the number, department and year the desk needs.
    const onRegister = new Set(register.map((student) => student.student_no.toLowerCase()));
    for (const student of register) list.appendChild(registerItem(student));
    for (const person of people) {
      const known = (person.identifiers || []).some(
        (identifier) => onRegister.has(String(identifier.value).toLowerCase()));
      if (known) continue;
      list.appendChild(personItem(person));
    }
  } catch (err) {
    list.appendChild(el("li", "error", err.message));
  }
}

async function rosterSearch(query) {
  const body = await api("/v1/admin/roster?q=" + encodeURIComponent(query));
  return body.students || [];
}

function registerItem(student) {
  const item = el("li");
  item.appendChild(el("div", null, student.full_name));
  item.appendChild(el("div", "sub", [student.student_no, student.department,
    "Year " + student.year_of_study].join(" \u00b7 ")));
  if (student.enrolled) item.appendChild(el("div", "sub", "already enrolled"));
  item.addEventListener("click", () => enrolFromRegister(student));
  return item;
}

function personItem(person) {
  const item = el("li");
  item.appendChild(el("div", null, person.full_name));
  const ids = (person.identifiers || []).map((i) => i.type + " " + i.value).join(" \u00b7 ");
  item.appendChild(el("div", "sub", ids || person.person_type));
  item.addEventListener("click", () => choosePerson(person));
  return item;
}

async function enrolFromRegister(student) {
  try {
    const person = await api("/v1/admin/people", {
      method: "POST",
      json: { full_name: student.full_name, student_no: student.student_no },
    });
    choosePerson(person);
  } catch (err) {
    if (err.status === 409 && err.detail && err.detail.person_id) {
      // Already enrolled once: open that person instead of a second record.
      try {
        const found = await api("/v1/admin/people?student_no=" + encodeURIComponent(student.student_no));
        if (found.people.length) { choosePerson(found.people[0]); return; }
      } catch (ignored) { /* fall through to the message below */ }
    }
    alert(err.message);
  }
}

let rosterTimer = null;
function suggestFromRegister() {
  clearTimeout(rosterTimer);
  const query = $("new-name").value.trim();
  const list = $("roster-results");
  if (query.length < 2) { clear(list); return; }
  rosterTimer = setTimeout(async () => {
    let students = [];
    try { students = await rosterSearch(query); } catch (err) { clear(list); return; }
    clear(list);
    for (const student of students) {
      const item = el("li");
      item.appendChild(el("div", null, student.full_name));
      item.appendChild(el("div", "sub", [student.student_no, student.department,
        "Year " + student.year_of_study].join(" \u00b7 ")));
      item.addEventListener("click", () => {
        $("new-name").value = student.full_name;
        $("new-no").value = student.student_no;
        clear(list);
      });
      list.appendChild(item);
    }
  }, 220);
}

let numberTimer = null;
function fillNameFromNumber() {
  clearTimeout(numberTimer);
  const value = $("new-no").value.trim();
  if (!value) return;
  numberTimer = setTimeout(async () => {
    let student = null;
    try {
      const body = await api("/v1/admin/roster?student_no=" + encodeURIComponent(value));
      student = (body.students || [])[0] || null;
    } catch (err) {
      // Not the complete number yet - a prefix that resolves to one student
      // is enough to fill the name in.
      const matches = await rosterSearch(value).catch(() => []);
      student = matches.find((row) =>
        row.student_no.toLowerCase().startsWith(value.toLowerCase())) || null;
    }
    if (student) $("new-name").value = student.full_name;
  }, 260);
}

async function createStudent() {
  const name = $("new-name").value.trim();
  const number = $("new-no").value.trim();
  if (!name) { $("new-name").focus(); return; }
  try {
    const person = await api("/v1/admin/people", {
      method: "POST",
      json: { full_name: name, student_no: number || null },
    });
    $("new-name").value = "";
    $("new-no").value = "";
    clear($("roster-results"));
    choosePerson(person);
  } catch (err) {
    if (err.status === 409 && err.detail && err.detail.person_id && number) {
      // The number already belongs to someone: open that person rather than
      // creating a second record that would split their template in two.
      try {
        const found = await api("/v1/admin/people?student_no=" + encodeURIComponent(number));
        if (found.people.length) { choosePerson(found.people[0]); return; }
      } catch (ignored) { /* fall through to the message below */ }
    }
    alert(err.message);
  }
}

function choosePerson(person) {
  state.person = person;
  state.sessionId = null;
  state.session = null;
  state.photos.forEach((photo) => { if (photo.url) URL.revokeObjectURL(photo.url); });
  state.photos = [];

  $("person-box").classList.remove("hidden");
  $("person-name").textContent = person.full_name;
  const ids = (person.identifiers || []).map((i) => i.type + " " + i.value).join(" \u00b7 ");
  $("person-meta").textContent = ids || person.person_id;
  $("capture-empty").textContent = "Press Start enrolment, then drop the photos.";
  $("capture-live").classList.add("hidden");
  $("result").classList.add("hidden");
  $("review-note").classList.add("hidden");
}

/* ------------------------------------------------------------------ session */

async function startSession() {
  if (!state.person) return;
  $("start-session").disabled = true;
  try {
    const body = await api("/v1/admin/enrolments", {
      method: "POST",
      json: {
        person_id: state.person.person_id,
        method: $("consent-method").value,
        evidence_ref: $("consent-ref").value.trim() || null,
      },
    });
    state.sessionId = body.session_id;
    state.photos = [];
    $("capture-empty").classList.add("hidden");
    $("capture-live").classList.remove("hidden");
    $("result").classList.add("hidden");
    $("review-note").classList.add("hidden");

    const guidance = $("guidance");
    clear(guidance);
    guidance.classList.remove("hidden");
    guidance.appendChild(el("strong", null, "What a good batch looks like"));
    const list = el("ul");
    for (const line of body.guidance || []) list.appendChild(el("li", null, line));
    guidance.appendChild(list);

    applySession(body);
    renderPhotos();
  } catch (err) {
    alert(err.message);
  } finally {
    $("start-session").disabled = false;
  }
}

function applySession(body) {
  state.session = body;
  if (body.session_id) state.sessionId = body.session_id;
  renderCounters();
  renderCoverage();
  renderSubmitState();
}

function renderCounters() {
  const session = state.session;
  const box = $("counters");
  clear(box);
  if (!session) return;
  const rejected = (session.stored_photos || 0) - (session.accepted_photos || 0);
  const duplicates = state.photos.filter((p) => p.duplicate_of).length;
  const items = [
    ["accepted", session.accepted_photos, session.accepted_photos >= session.min_accepted ? "ok" : "warn"],
    ["rejected", rejected, rejected ? "bad" : ""],
    ["duplicates", duplicates, duplicates ? "warn" : ""],
    ["slots left", session.remaining_slots, ""],
  ];
  for (const [label, value, tone] of items) {
    const counter = el("div", "counter" + (tone ? " " + tone : ""));
    counter.appendChild(el("b", null, value));
    counter.appendChild(document.createTextNode(label));
    box.appendChild(counter);
  }
}

function renderCoverage() {
  const box = $("coverage");
  clear(box);
  const coverage = state.session && state.session.coverage;
  if (!coverage) return;

  const groups = [
    ["Head angle", "yaw", ["left", "centre", "right"]],
    ["Pitch", "pitch", ["down", "level", "up"]],
    ["Light", "light", ["dark", "even", "bright"]],
  ];
  for (const [title, key, bins] of groups) {
    const group = el("div", "coverage-group");
    group.appendChild(el("div", "label", title));
    const row = el("div", "bins");
    for (const bin of bins) {
      const count = (coverage.counts && coverage.counts[key] && coverage.counts[key][bin]) || 0;
      const cell = el("div", "bin" + (count ? " hit" : ""));
      cell.appendChild(el("span", null, bin));
      cell.appendChild(el("b", null, count));
      row.appendChild(cell);
    }
    group.appendChild(row);
    box.appendChild(group);
  }

  const missing = coverage.missing || [];
  if (missing.length) {
    box.appendChild(el("div", "missing", "Still missing: " + missing.join(", ")));
  } else {
    box.appendChild(el("div", "missing", "Every angle and light condition is covered."));
  }
}

function renderSubmitState() {
  const session = state.session;
  const button = $("submit");
  const note = $("submit-note");
  if (!session) { button.disabled = true; return; }

  if (session.open_review) {
    button.disabled = true;
    note.textContent = "Waiting on a registrar: " + session.open_review.reason.replace("_", " ");
    return;
  }
  if (session.state !== "open") {
    button.disabled = true;
    note.textContent = "This session is " + session.state + ".";
    return;
  }
  button.disabled = state.uploading || !session.ready_to_submit;
  note.textContent = session.ready_to_submit
    ? session.accepted_photos + " photos will be used; minimum is " + session.min_accepted
    : "At least " + session.min_accepted + " accepted photos are needed.";
}

/* ------------------------------------------------------------------ upload */

async function addFiles(fileList) {
  if (!state.sessionId || state.uploading) return;
  const files = Array.from(fileList).filter((file) =>
    file.type.startsWith("image/") || /\.(jpe?g|png|webp)$/i.test(file.name));
  if (!files.length) return;

  const room = Math.max(0, MAX_PHOTOS - (state.session.stored_photos || 0));
  if (files.length > room) {
    $("upload-status").textContent =
      "Only " + room + " slot(s) left, so the first " + room + " of " + files.length + " were sent.";
  }
  const queue = files.slice(0, room);
  state.uploading = true;
  renderSubmitState();

  let sent = 0;
  for (let i = 0; i < queue.length; i += CHUNK) {
    const chunk = queue.slice(i, i + CHUNK);
    const form = new FormData();
    for (const file of chunk) form.append("files", file, file.name);
    $("upload-status").textContent = "Uploading " + sent + "/" + queue.length + "\u2026";
    try {
      const body = await api("/v1/admin/enrolments/" + state.sessionId + "/photos", {
        method: "POST", form: form,
      });
      applySession(body);
      (body.photos || []).forEach((photo, index) => {
        const file = chunk[index];
        state.photos.push(Object.assign({ url: file ? URL.createObjectURL(file) : null }, photo));
      });
      renderPhotos();
      renderCounters();
    } catch (err) {
      $("upload-status").textContent = "Stopped: " + err.message;
      state.uploading = false;
      renderSubmitState();
      return;
    }
    sent += chunk.length;
  }

  state.uploading = false;
  $("upload-status").textContent = "Uploaded " + sent + " photo(s).";
  renderSubmitState();
}

function renderPhotos() {
  const grid = $("photos");
  clear(grid);
  state.photos.forEach((photo, index) => {
    const card = el("div", "thumb " + (photo.accepted ? "ok" : "bad"));
    if (photo.url) {
      const img = el("img");
      img.src = photo.url;
      img.alt = photo.name;
      img.loading = "lazy";
      card.appendChild(img);
    }
    const meta = el("div", "meta");
    const verdict = photo.accepted
      ? "accepted"
      : (photo.reasons || []).join(", ").replace(/_/g, " ");
    meta.appendChild(el("div", "verdict", verdict || "rejected"));
    meta.appendChild(el("div", "name", photo.name || "photo " + (index + 1)));
    if (photo.duplicate_of) meta.appendChild(el("div", "name", "same shot as " + photo.duplicate_of));
    card.appendChild(meta);
    card.title = photo.quality
      ? "yaw " + photo.quality.yaw_deg + "\u00b0 \u00b7 pitch " + photo.quality.pitch_deg +
        "\u00b0 \u00b7 brightness " + photo.quality.brightness +
        "\u00b7 blur " + photo.quality.blur_variance
      : "";
    grid.appendChild(card);
  });
}

/* ------------------------------------------------------------------ submit */

async function submitBatch() {
  if (!state.sessionId) return;
  $("submit").disabled = true;
  $("result").classList.add("hidden");
  $("review-note").classList.add("hidden");
  try {
    const body = await api("/v1/admin/enrolments/" + state.sessionId + "/submit",
                           { method: "POST" });
    const result = $("result");
    clear(result);
    result.className = "notice ok";
    result.appendChild(el("strong", null, "Enrolled"));
    const list = el("ul");
    list.appendChild(el("li", null, "template " + body.template_id));
    list.appendChild(el("li", null, body.photos_used + " photos used"));
    if ((body.dropped_photo_indices || []).length) {
      list.appendChild(el("li", null, "excluded: photo(s) " +
        body.dropped_photo_indices.join(", ") + " - not this person"));
    }
    for (const warning of body.warnings || []) list.appendChild(el("li", null, warning));
    result.appendChild(list);
    result.classList.remove("hidden");
    applySession(await api("/v1/admin/enrolments/" + state.sessionId));
  } catch (err) {
    const detail = err.detail || {};
    if (detail.review_id) {
      showReviewNotice(detail);
      state.session.open_review = { review_id: detail.review_id, reason: detail.error };
      renderSubmitState();
      refreshQueueCount();
    } else {
      const result = $("result");
      clear(result);
      result.className = "notice bad";
      result.appendChild(el("strong", null, err.message));
      if (detail.error === "not_enough_photos") {
        result.appendChild(el("div", null,
          "Accepted " + state.session.accepted_photos + " of the required " +
          state.session.min_accepted + "."));
      }
      result.classList.remove("hidden");
    }
  } finally {
    renderSubmitState();
  }
}

function showReviewNotice(detail) {
  const box = $("review-note");
  clear(box);
  box.className = "notice warn";
  box.appendChild(el("strong", null,
    detail.error === "possible_duplicate"
      ? "Waiting on a registrar: this batch matches someone already enrolled"
      : "Waiting on a registrar: the photos disagree about who this is"));
  box.appendChild(el("div", null, detail.detail));
  box.appendChild(el("div", "muted", "ticket " + detail.review_id +
    " - decide it in the review queue"));
  box.classList.remove("hidden");
}

/* ------------------------------------------------------------------ queue */

async function refreshQueueCount() {
  if (!state.officer) return;
  try {
    const body = await api("/v1/admin/reviews?state=open&limit=1");
    const count = (body.counts && body.counts.open) || 0;
    const badge = $("queue-count");
    badge.textContent = count;
    badge.classList.toggle("hidden", count === 0);
  } catch (err) { /* the queue is advisory; a failure here must not block capture */ }
}

async function loadQueue() {
  const box = $("queue");
  clear(box);
  const showAll = $("queue-all").checked;
  try {
    const body = await api("/v1/admin/reviews?state=" + (showAll ? "all" : "open") + "&limit=50");
    if (!body.reviews.length) {
      box.appendChild(el("p", "muted", "Nothing waiting. Every batch has been decided."));
      return;
    }
    for (const review of body.reviews) box.appendChild(renderReview(review));
  } catch (err) {
    box.appendChild(el("p", "error", err.message));
  }
}

function renderReview(review) {
  const card = el("div", "review");

  const head = el("div", "review-head");
  head.appendChild(el("span", "who-name", review.full_name || review.person_id));
  const reason = review.reason === "possible_duplicate"
    ? "matches someone else" : "photos disagree";
  head.appendChild(el("span", "chip warn", reason));
  if (review.state !== "open") {
    head.appendChild(el("span", "chip " + (review.state === "approved" ? "ok" : "bad"), review.state));
  }
  head.appendChild(el("span", "muted", when(review.raised_at)));
  if (review.stored_photos) head.appendChild(el("span", "muted", review.stored_photos + " photos"));
  card.appendChild(head);

  const evidence = review.evidence || {};
  const table = el("table");
  if (review.reason === "possible_duplicate") {
    const row = el("tr");
    row.appendChild(el("th", null, "Already enrolled"));
    row.appendChild(el("th", null, "Similarity"));
    table.appendChild(row);
    for (const match of evidence.matches || []) {
      const tr = el("tr");
      tr.appendChild(el("td", null, match.full_name || match.person_id));
      // Any score here is a problem: it is high or the batch was not flagged.
      tr.appendChild(el("td", "cosine low", match.cosine.toFixed(3)));
      table.appendChild(tr);
    }
  } else {
    const row = el("tr");
    row.appendChild(el("th", null, "Photo"));
    row.appendChild(el("th", null, "Similarity to the anchor"));
    row.appendChild(el("th", null, "Verdict"));
    table.appendChild(row);
    for (const photo of evidence.photos || []) {
      const tr = el("tr");
      tr.appendChild(el("td", null, String(photo.photo)));
      const cell = el("td", "cosine " + (photo.cosine >= (evidence.threshold || 0.5) ? "high" : "low"),
                      photo.cosine.toFixed(3));
      tr.appendChild(cell);
      tr.appendChild(el("td", "muted",
        photo.photo === evidence.anchor_photo ? "anchor" :
        (evidence.agreeing || []).includes(photo.photo) ? "agrees" : "disagrees"));
      table.appendChild(tr);
    }
  }
  const wrap = el("div", "evidence");
  wrap.appendChild(table);
  card.appendChild(wrap);

  if (review.state === "open") {
    const decide = el("div", "decide");
    const note = el("input");
    note.placeholder = "Why - this is what answers an appeal";
    const approve = el("button", "primary", "Approve");
    const reject = el("button", "danger", "Reject");
    approve.type = "button";
    reject.type = "button";
    approve.addEventListener("click", () => decideReview(review, true, note, approve, reject));
    reject.addEventListener("click", () => decideReview(review, false, note, approve, reject));
    decide.appendChild(note);
    decide.appendChild(approve);
    decide.appendChild(reject);
    card.appendChild(decide);
  } else if (review.decision_note) {
    card.appendChild(el("p", "muted", "Ruling: " + review.decision_note));
  }
  return card;
}

async function decideReview(review, approve, noteInput, approveButton, rejectButton) {
  const note = noteInput.value.trim();
  if (note.length < 3) {
    noteInput.focus();
    noteInput.placeholder = "A note is required before this can be decided";
    return;
  }
  approveButton.disabled = true;
  rejectButton.disabled = true;
  const path = "/v1/admin/reviews/" + review.review_id + (approve ? "/approve" : "/reject");
  try {
    const body = await api(path, { method: "POST", json: { note: note } });
    if (!approve) {
      loadQueue();
      refreshQueueCount();
      return;
    }
    const card = approveButton.closest(".review");
    clear(card);
    card.appendChild(el("div", "review-head", review.full_name || review.person_id));
    const result = el("div", "notice ok");
    result.appendChild(el("strong", null, "Enrolled"));
    const list = el("ul");
    list.appendChild(el("li", null, "template " + body.template_id));
    list.appendChild(el("li", null, body.photos_used + " photos used"));
    for (const warning of body.warnings || []) list.appendChild(el("li", null, warning));
    result.appendChild(list);
    card.appendChild(result);
    refreshQueueCount();
  } catch (err) {
    approveButton.disabled = false;
    rejectButton.disabled = false;
    const card = approveButton.closest(".review");
    card.appendChild(el("p", "error", err.message));
  }
}

/* ------------------------------------------------------------------ live */

// What each audit event means to someone watching the pane, and how loudly it
// should read. Anything not listed falls back to its raw type.
const LIVE_EVENTS = {
  "person.created": { label: "Person created", tone: "" },
  "consent.granted": { label: "Consent granted", tone: "ok" },
  "consent.withdrawn": { label: "Consent withdrawn", tone: "bad" },
  "enrolment.opened": { label: "Enrolment opened", tone: "" },
  "enrolment.submitted": { label: "Batch enrolled", tone: "ok" },
  "enrolment.resubmitted": { label: "Template rebuilt", tone: "ok" },
  "enrolment.photo_removed": { label: "Photo removed", tone: "warn" },
  "enrolment.closed": { label: "Enrolment closed", tone: "" },
  "enrolment.review_raised": { label: "Sent to review", tone: "warn" },
  "enrolment.reviewed": { label: "Review decided", tone: "" },
  "template.revoked": { label: "Template revoked", tone: "bad" },
  "verification.decision": { label: "Gate scan", tone: "" },
  "gate.rejected": { label: "Gate refused", tone: "warn" },
  "gate.allowed": { label: "Gate allowed", tone: "ok" },
  "override.created": { label: "Override recorded", tone: "warn" },
};

async function loadBatches() {
  if (!state.officer) return;
  const box = $("live-batches");
  const status = $("batches-status");
  status.textContent = "loading\u2026";
  try {
    const body = await api("/v1/admin/enrolments?limit=100");
    state.live.batches = body.batches || [];
    renderBatches();
    status.textContent = "updated " + new Date().toLocaleTimeString();
  } catch (err) {
    clear(box);
    box.appendChild(el("p", "error", err.status === 403
      ? "This list needs the registrar, enrolment officer, security admin or auditor role."
      : err.message));
    status.textContent = "not updating";
  }
}

function renderBatches() {
  const box = $("live-batches");
  clear(box);
  if (!state.live.batches.length) {
    box.appendChild(el("p", "muted",
      "No batches yet. Capture an enrolment and it appears here."));
    return;
  }
  for (const batch of state.live.batches) box.appendChild(renderBatch(batch));
}

function renderBatch(batch) {
  const card = el("div", "batch");
  const head = el("div", "batch-head");

  const id = el("div", "batch-id");
  id.appendChild(el("span", "muted", "batch "));
  id.appendChild(el("code", null, shortId(batch.session_id)));
  id.title = batch.session_id;
  head.appendChild(id);

  head.appendChild(el("div", "batch-who", batch.full_name || batch.person_id));
  head.appendChild(el("span", "chip" + (batch.state === "submitted" ? " ok" : ""),
                       batch.state));
  head.appendChild(el("span", "muted",
    batch.accepted_photos + " accepted \u00b7 " + batch.stored_photos + " stored"));
  if (batch.template_status) {
    head.appendChild(el("span", "chip " + (batch.template_status === "active" ? "ok" : "bad"),
                         "template " + batch.template_status));
  }

  const actions = el("div", "batch-actions");
  if (canEditBatches()) {
    const view = el("button", "ghost", "Photos");
    view.type = "button";
    view.addEventListener("click", () => toggleBatchPanel(card, batch, view));
    actions.appendChild(view);

    const revoke = el("button", "ghost", "Revoke");
    revoke.type = "button";
    revoke.disabled = !batch.has_active_template;
    revoke.title = batch.has_active_template
      ? "Stop this batch's template matching at the gate"
      : "This batch has no active template";
    revoke.addEventListener("click", () => revokeBatch(batch, revoke));
    actions.appendChild(revoke);

    const retake = el("button", "ghost", "Retake");
    retake.type = "button";
    retake.title = "Capture a fresh batch for this person";
    retake.addEventListener("click", () => retakeBatch(batch, retake));
    actions.appendChild(retake);

    const remove = el("button", "danger", "Delete");
    remove.type = "button";
    remove.title = "Delete this batch and its photos";
    remove.addEventListener("click", () => deleteBatch(batch, remove));
    actions.appendChild(remove);
  }
  head.appendChild(actions);
  card.appendChild(head);

  card.appendChild(el("div", "batch-panel hidden"));
  return card;
}

function toggleBatchPanel(card, batch, button) {
  const panel = card.querySelector(".batch-panel");
  if (!panel.classList.contains("hidden")) {
    panel.classList.add("hidden");
    button.textContent = "Photos";
    return;
  }
  panel.classList.remove("hidden");
  button.textContent = "Hide photos";
  clear(panel);
  panel.appendChild(el("div", "muted", "Loading photos\u2026"));
  loadBatchPhotos(panel, batch.session_id, () => {
    panel.classList.add("hidden");
    button.textContent = "Photos";
  });
}

async function revokeBatch(batch, button) {
  if (!confirm("Revoke the template from batch " + shortId(batch.session_id) + "?\n\n" +
               "It stops matching at the next gate scan. The batch and its photos stay.")) {
    return;
  }
  button.disabled = true;
  try {
    await api("/v1/admin/enrolments/" + batch.session_id + "/revoke", { method: "POST" });
    await loadBatches();
    await loadLive();
  } catch (err) {
    button.disabled = false;
    alert(err.message);
  }
}

async function deleteBatch(batch, button) {
  if (!confirm("Delete batch " + shortId(batch.session_id) + " and its photos?\n\n" +
               "Any active template from this batch is revoked first. " +
               "The person record is not deleted.")) {
    return;
  }
  button.disabled = true;
  try {
    await api("/v1/admin/enrolments/" + batch.session_id, { method: "DELETE" });
    await loadBatches();
    await loadLive();
  } catch (err) {
    button.disabled = false;
    alert(err.message);
  }
}

async function retakeBatch(batch, button) {
  button.disabled = true;
  try {
    const body = await api("/v1/admin/enrolments/" + batch.session_id + "/retake",
                           { method: "POST" });
    beginRetake(body);
  } catch (err) {
    button.disabled = false;
    alert(err.message);
  }
}

function beginRetake(body) {
  state.person = { person_id: body.person_id, full_name: body.full_name, identifiers: [] };
  state.sessionId = body.session_id;
  state.session = null;
  state.photos.forEach((photo) => { if (photo.url) URL.revokeObjectURL(photo.url); });
  state.photos = [];

  $("person-box").classList.remove("hidden");
  $("person-name").textContent = body.full_name;
  $("person-meta").textContent = body.person_id;
  $("capture-empty").classList.add("hidden");
  $("capture-live").classList.remove("hidden");
  $("result").classList.add("hidden");
  $("review-note").classList.add("hidden");
  $("upload-status").textContent = "";

  const guidance = $("guidance");
  clear(guidance);
  guidance.classList.remove("hidden");
  guidance.appendChild(el("strong", null, "What a good batch looks like"));
  const list = el("ul");
  for (const line of body.guidance || []) list.appendChild(el("li", null, line));
  guidance.appendChild(list);

  applySession(body);
  renderPhotos();
  showView("enrol");
}

function pollLive(on) {
  if (state.live.timer) {
    clearInterval(state.live.timer);
    state.live.timer = null;
  }
  if (!on) return;
  state.live.timer = setInterval(loadLive, LIVE_POLL_MS);
}

async function loadLive() {
  if (!state.officer) return;
  const status = $("live-status");
  try {
    const body = await api("/v1/admin/live?limit=40");
    state.live.entries = body.entries || [];
    // Re-rendering while a batch is open would close it on the reader mid-click;
    // the entries are still refreshed, only the DOM waits.
    if (!state.live.openSession) renderLive();
    status.textContent = state.live.openSession
      ? "batch open - feed held"
      : "updated " + new Date().toLocaleTimeString();
  } catch (err) {
    // Polling a pane the officer may not read would only repeat the same 403.
    if (err.status === 403 || err.status === 401) {
      pollLive(false);
      state.live.paused = true;
      $("live-pause").textContent = "Resume";
      $("live-pause").setAttribute("aria-pressed", "true");
    }
    clear($("live-feed"));
    $("live-feed").appendChild(el("p", "error", err.status === 403
      ? "This pane needs the registrar, enrolment officer, security admin or auditor role."
      : err.message));
    clear($("live-counters"));
    clear($("live-revoked"));
    status.textContent = "not updating";
  }
}

function renderLive() {
  const feed = $("live-feed");
  clear(feed);
  if (!state.live.entries.length) {
    feed.appendChild(el("p", "muted", "Nothing on the chain yet."));
  }
  for (const entry of state.live.entries) feed.appendChild(renderLiveRow(entry));
  renderLiveCounters();
  renderRevoked();
}

function renderLiveRow(entry) {
  const info = LIVE_EVENTS[entry.event_type] || {
    label: entry.event_type.replace(/[._]/g, " "), tone: "",
  };
  const row = el("div", "feed-row");
  row.appendChild(el("span", "feed-when", ago(entry.occurred_at)));
  row.appendChild(el("span", "chip" + (info.tone ? " " + info.tone : ""), info.label));
  const body = el("div", "feed-body");
  body.appendChild(el("div", "feed-detail", describeDetail(entry.detail)));
  const meta = ["#" + entry.sequence_no,
                entry.entity_id ? entry.entity_id.slice(0, 8) + "\u2026" : entry.entity_table];
  body.appendChild(el("div", "feed-meta", meta.join(" \u00b7 ")));
  row.appendChild(body);

  // An enrolled batch expands into the photos it was built from, so a bad shot
  // can be removed and the template rebuilt without enrolling the person again.
  if (entry.entity_table === "enrolment_session" && entry.entity_id && EXPANDABLE.has(entry.event_type)) {
    row.classList.add("clickable");
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.setAttribute("aria-expanded", "false");
    row.appendChild(el("span", "feed-more", "\u203a"));
    const toggle = () => toggleBatch(row, entry);
    row.addEventListener("click", toggle);
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); toggle(); }
    });
  }

  row.title = entry.event_type + " \u00b7 " + when(entry.occurred_at);
  return row;
}

function toggleBatch(row, entry) {
  const panel = row.nextElementSibling;
  if (panel && panel.classList.contains("feed-panel")) {
    closePanels();
    renderLive();
    return;
  }
  closePanels();
  row.classList.add("expanded");
  row.setAttribute("aria-expanded", "true");
  state.live.openSession = entry.entity_id;
  const box = el("div", "feed-panel");
  box.appendChild(el("div", "muted", "Loading photos\u2026"));
  row.after(box);
  loadBatchPhotos(box, entry.entity_id, () => {
    closePanels();
    renderLive();
  });
}

function closePanels() {
  document.querySelectorAll(".feed-panel").forEach((panel) => panel.remove());
  document.querySelectorAll(".feed-row.expanded").forEach((row) => {
    row.classList.remove("expanded");
    row.setAttribute("aria-expanded", "false");
  });
  state.live.openSession = null;
}

async function loadBatchPhotos(panel, sessionId, onBack) {
  try {
    const body = await api("/v1/admin/enrolments/" + sessionId + "/photos");
    renderBatchPhotos(panel, body, onBack);
  } catch (err) {
    clear(panel);
    panel.appendChild(el("p", "error", err.message));
  }
}

function renderBatchPhotos(panel, body, onBack) {
  clear(panel);

  const head = el("div", "panel-head");
  if (onBack) {
    const back = el("button", "ghost panel-back", "\u2039 Back");
    back.type = "button";
    back.addEventListener("click", onBack);
    head.appendChild(back);
  }
  head.appendChild(el("span", "panel-who", body.full_name || body.person_id));
  head.appendChild(el("span", "muted",
    body.accepted_photos + " accepted of " + body.min_accepted + " needed \u00b7 batch " +
    body.state));
  panel.appendChild(head);

  const grid = el("div", "panel-grid");
  for (const photo of body.photos) grid.appendChild(renderPhotoTile(photo, body, panel, onBack));
  if (!body.photos.length) grid.appendChild(el("p", "muted", "This batch has no photos left."));
  panel.appendChild(grid);

  const foot = el("div", "panel-foot");
  const resubmit = el("button", "primary resubmit", "Resubmit");
  resubmit.type = "button";
  const enough = body.accepted_photos >= body.min_accepted;
  if (body.state !== "submitted") {
    resubmit.disabled = true;
    foot.appendChild(el("span", "muted", "This batch is " + body.state + ", so there is nothing to rebuild."));
  } else if (!enough) {
    resubmit.disabled = true;
    foot.appendChild(el("span", "muted",
      "A template needs " + body.min_accepted + " accepted photos; this batch is below that " +
      "after the removals, so start a new enrolment instead."));
  } else {
    resubmit.addEventListener("click", () => resubmitBatch(resubmit, body, panel));
    foot.appendChild(resubmit);
    foot.appendChild(el("span", "muted",
      "Rebuilding revokes the template this batch produced and makes a new one from what is left."));
  }
  panel.appendChild(foot);
}

function renderPhotoTile(photo, body, panel, onBack) {
  const tile = el("div", "photo-tile " + (photo.accepted ? "ok" : "bad"));

  if (photo.image_url) {
    loadPhotoThumb(tile, photo);
  } else {
    // Stored before photos were retained, or purged since: the verdict is still
    // the evidence, so say that rather than leaving an empty frame.
    tile.appendChild(el("div", "photo-missing", photo.retained ? "loading" : "not retained"));
  }

  const meta = el("div", "photo-meta");
  meta.appendChild(el("div", null, "photo " + photo.index));
  const verdict = photo.accepted
    ? "accepted"
    : (photo.reasons || []).join(", ").replace(/_/g, " ");
  meta.appendChild(el("div", "photo-verdict", verdict || "rejected"));
  meta.appendChild(el("div", "feed-meta",
    "yaw " + photo.yaw_deg + "\u00b0 \u00b7 brightness " + photo.brightness));
  tile.appendChild(meta);

  if (photo.sample_id) {
    const remove = el("button", "photo-x", "\u00d7");
    remove.type = "button";
    remove.title = "Remove photo " + photo.index + " from this batch";
    remove.setAttribute("aria-label", remove.title);
    remove.addEventListener("click", () => removePhoto(remove, photo, body, panel, onBack));
    tile.appendChild(remove);
  }
  return tile;
}

async function loadPhotoThumb(tile, photo) {
  // <img src> cannot carry the identity headers, so the bytes are fetched with
  // them and handed to the tag as a blob URL that is released after decode.
  try {
    const response = await fetch(photo.image_url, { headers: authHeaders() });
    if (!response.ok) throw new Error("HTTP " + response.status);
    const url = URL.createObjectURL(await response.blob());
    const img = el("img");
    img.alt = "photo " + photo.index;
    img.loading = "lazy";
    img.addEventListener("load", () => URL.revokeObjectURL(url));
    img.src = url;
    tile.insertBefore(img, tile.firstChild);
  } catch (err) {
    tile.appendChild(el("div", "photo-missing", "not retained"));
  }
}

async function removePhoto(button, photo, body, panel, onBack) {
  button.disabled = true;
  try {
    await api("/v1/admin/samples/" + photo.sample_id, { method: "DELETE" });
    const refreshed = await api("/v1/admin/enrolments/" + body.session_id + "/photos");
    renderBatchPhotos(panel, refreshed, onBack);
  } catch (err) {
    button.disabled = false;
    alert(err.message);
  }
}

async function resubmitBatch(button, body, panel) {
  button.disabled = true;
  try {
    const result = await api("/v1/admin/enrolments/" + body.session_id + "/resubmit",
                             { method: "POST" });
    const notice = el("div", "notice ok");
    notice.appendChild(el("strong", null, "Template rebuilt"));
    notice.appendChild(el("div", null,
      result.photos_used + " photos used \u00b7 template " + result.template_id));
    for (const warning of result.warnings || []) {
      notice.appendChild(el("div", "muted", warning));
    }
    panel.appendChild(notice);
    closePanels();
    loadLive();
    loadBatches();
  } catch (err) {
    button.disabled = false;
    const notice = el("div", "notice bad");
    notice.appendChild(el("strong", null, err.message));
    panel.appendChild(notice);
  }
}

const EXPANDABLE = new Set(["enrolment.submitted", "enrolment.resubmitted"]);

function describeDetail(detail) {
  if (!detail) return "";
  if (typeof detail === "string") return detail;
  return Object.keys(detail)
    .filter((key) => detail[key] !== null && detail[key] !== "")
    .map((key) => key.replace(/_/g, " ") + " " + String(detail[key]).replace(/_/g, " "))
    .join(" \u00b7 ");
}

function renderLiveCounters() {
  const box = $("live-counters");
  clear(box);
  const count = (type) => state.live.entries.filter((e) => e.event_type === type).length;
  const items = [
    ["opened", count("enrolment.opened"), ""],
    ["enrolled", count("enrolment.submitted"), "ok"],
    ["revoked", count("template.revoked"), count("template.revoked") ? "bad" : ""],
    ["scans", count("verification.decision") + count("gate.rejected") + count("gate.allowed"), ""],
  ];
  for (const [label, value, tone] of items) {
    const counter = el("div", "counter" + (tone ? " " + tone : ""));
    counter.appendChild(el("b", null, value));
    counter.appendChild(document.createTextNode(label));
    box.appendChild(counter);
  }
}

function renderRevoked() {
  const box = $("live-revoked");
  clear(box);
  const revoked = state.live.entries.filter((entry) => entry.event_type === "template.revoked");
  if (!revoked.length) {
    box.appendChild(el("li", "muted", "No template has been revoked."));
    return;
  }
  for (const entry of revoked) {
    const item = el("li");
    item.appendChild(el("span", "feed-meta", entry.entity_id
      ? "template " + entry.entity_id.slice(0, 8) + "\u2026"
      : entry.entity_table));
    item.appendChild(el("span", "muted", when(entry.occurred_at)));
    box.appendChild(item);
  }
}

/* ------------------------------------------------------------------ wiring */

$("signin-go").addEventListener("click", signIn);
$("signin-person").addEventListener("keydown", (event) => { if (event.key === "Enter") signIn(); });
$("sign-out").addEventListener("click", () => {
  sessionStorage.removeItem("facegate.officer");
  location.reload();
});
$("search-go").addEventListener("click", searchStudents);
$("search-q").addEventListener("keydown", (event) => { if (event.key === "Enter") searchStudents(); });
$("new-go").addEventListener("click", createStudent);
$("new-name").addEventListener("input", suggestFromRegister);
$("new-no").addEventListener("input", fillNameFromNumber);
$("start-session").addEventListener("click", startSession);
$("submit").addEventListener("click", submitBatch);
$("queue-refresh").addEventListener("click", loadQueue);
$("queue-all").addEventListener("change", loadQueue);
$("live-refresh").addEventListener("click", () => { loadLive(); loadBatches(); });
$("batches-refresh").addEventListener("click", loadBatches);
$("live-pause").addEventListener("click", () => {
  state.live.paused = !state.live.paused;
  const button = $("live-pause");
  button.textContent = state.live.paused ? "Resume" : "Pause";
  button.setAttribute("aria-pressed", String(state.live.paused));
  pollLive(!state.live.paused && !$("view-live").classList.contains("hidden"));
  if (!state.live.paused) loadLive();
});

document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    if (!state.officer) { showView("signin"); return; }
    showView(tab.dataset.view);
    if (tab.dataset.view === "queue") loadQueue();
    if (tab.dataset.view === "live") { loadLive(); loadBatches(); }
  });
});

const dropzone = $("dropzone");
const fileInput = $("file-input");
const dirInput = $("dir-input");

dropzone.addEventListener("click", () => fileInput.click());
dropzone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") { event.preventDefault(); fileInput.click(); }
});
fileInput.addEventListener("change", () => { addFiles(fileInput.files); fileInput.value = ""; });
dirInput.addEventListener("change", () => { addFiles(dirInput.files); dirInput.value = ""; });
$("pick-folder").addEventListener("click", () => dirInput.click());

["dragenter", "dragover"].forEach((type) => {
  dropzone.addEventListener(type, (event) => {
    event.preventDefault();
    dropzone.classList.add("dragging");
  });
});
["dragleave", "drop"].forEach((type) => {
  dropzone.addEventListener(type, (event) => {
    event.preventDefault();
    dropzone.classList.remove("dragging");
  });
});
dropzone.addEventListener("drop", (event) => {
  if (event.dataTransfer && event.dataTransfer.files.length) addFiles(event.dataTransfer.files);
});

restoreSession();

(function () {
  const root = document.documentElement;
  const menu = $("menu-toggle");
  const backdrop = $("sidebar-backdrop");
  const sidebarClose = $("sidebar-close");
  const theme = $("theme-toggle");
  const themeColor = $("theme-color");
  const isOpen = () => root.classList.contains("sidebar-open");
  const setOpen = (open) => {
    root.classList.toggle("sidebar-open", open);
    root.classList.toggle("sidebar-collapsed", !open);
    menu.setAttribute("aria-expanded", String(open));
    menu.setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
  };
  const mq = window.matchMedia("(max-width: 900px)");
  setOpen(!mq.matches);
  menu.addEventListener("click", () => setOpen(!isOpen()));
  backdrop.addEventListener("click", () => setOpen(false));
  if (sidebarClose) sidebarClose.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && isOpen()) setOpen(false);
  });
  mq.addEventListener("change", (event) => setOpen(!event.matches));
  const applyTheme = (value) => {
    root.dataset.theme = value;
    theme.setAttribute("aria-pressed", String(value === "dark"));
    theme.setAttribute("aria-label", value === "dark" ? "Switch to light mode" : "Switch to dark mode");
    if (themeColor) themeColor.setAttribute("content", value === "dark" ? "#0a0a0b" : "#ffffff");
    try { localStorage.setItem("facegate.theme", value); } catch (err) {}
  };
  theme.addEventListener("click", () => {
    applyTheme(root.dataset.theme === "dark" ? "light" : "dark");
  });
  applyTheme(root.dataset.theme === "dark" ? "dark" : "light");
})();
