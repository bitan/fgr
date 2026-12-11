"use strict";

/* Gatekeeper phone app.
 *
 * One flow: camera -> capture (and the head turn when policy asks for it) ->
 * POST /v1/gate/scan -> show the identity and the reason -> Allow / Refuse ->
 * POST the human decision. The server owns every threshold; this file only
 * draws what it is told and never computes a match itself.
 */

const $ = (id) => document.getElementById(id);
const STORAGE = "facegate.gate";

const state = {
  officer: null,        // { personId, roles, device }
  info: null,           // /v1/gate/info
  stream: null,
  facing: "environment",
  busy: false,
  scan: null,           // last scan response
  snapshotUrl: null,
};

/* ------------------------------------------------------------------ utils */

function show(node) { node.classList.remove("hidden"); }
function hide(node) { node.classList.add("hidden"); }

function wait(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

function uuid() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") {
    return window.crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  if (window.crypto && window.crypto.getRandomValues) window.crypto.getRandomValues(bytes);
  else for (let i = 0; i < 16; i += 1) bytes[i] = Math.floor(Math.random() * 256);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return hex.slice(0, 8) + "-" + hex.slice(8, 12) + "-" + hex.slice(12, 16) + "-" +
    hex.slice(16, 20) + "-" + hex.slice(20);
}

function describeError(body, status) {
  const detail = body && body.detail !== undefined ? body.detail : body;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") {
    if (typeof detail.guidance === "string") return detail.guidance;
    if (typeof detail.detail === "string") return detail.detail;
    if (typeof detail.error === "string") return detail.error;
  }
  return "request failed (HTTP " + status + ")";
}

async function api(path, options) {
  options = options || {};
  const headers = {
    "X-Person-Id": state.officer.personId,
    "X-Roles": state.officer.roles,
  };
  const init = { method: options.method || "GET", headers };
  if (options.form) init.body = options.form;
  else if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.json);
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
    throw error;
  }
  return body;
}

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  show(node);
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => hide(node), 2400);
}

function showStatus(message, tone) {
  const node = $("status");
  node.textContent = message;
  node.className = "status" + (tone ? " " + tone : "");
}

function hideStatus() { hide($("status")); }

function flash() {
  const node = $("flash");
  node.classList.add("on");
  setTimeout(() => node.classList.remove("on"), 110);
}

/* ------------------------------------------------------------------ auth */

function saveSession() {
  localStorage.setItem(STORAGE, JSON.stringify(state.officer));
}

function restoreSession() {
  const raw = localStorage.getItem(STORAGE);
  if (!raw) return false;
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || !parsed.personId) return false;
    state.officer = parsed;
    return true;
  } catch (err) {
    return false;
  }
}

function signIn() {
  const personId = $("signin-id").value.trim();
  const roles = $("signin-role").value;
  const device = $("signin-device").value.trim() || "gate-1";
  if (!personId) {
    $("signin-error").textContent = "A person id is required.";
    show($("signin-error"));
    return;
  }
  hide($("signin-error"));
  state.officer = { personId, roles, device };
  saveSession();
  enterGate();
}

function signOut() {
  stopCamera();
  localStorage.removeItem(STORAGE);
  state.officer = null;
  state.info = null;
  state.scan = null;
  $("who").textContent = "not signed in";
  hide($("view-scan"));
  hide($("view-result"));
  show($("view-signin"));
}

/* ------------------------------------------------------------------ views */

function showView(name) {
  ["signin", "scan", "result"].forEach((view) => {
    const node = $("view-" + view);
    if (view === name) show(node); else hide(node);
  });
}

async function enterGate() {
  $("who").textContent = state.officer.roles + " \u00b7 " + state.officer.personId.slice(0, 8) + "\u2026";
  showView("scan");
  hideStatus();

  try {
    state.info = await api("/v1/gate/info");
  } catch (err) {
    if (err.status === 401 || err.status === 403) {
      signOut();
      $("signin-error").textContent = err.message;
      show($("signin-error"));
      return;
    }
    showStatus(err.message, "bad");
  }

  $("hint").textContent = state.info && state.info.challenge.required
    ? "Hold at eye level \u00b7 tap, then turn your head slowly"
    : "Hold at eye level \u00b7 tap to scan";

  const liveness = state.info && state.info.liveness;
  if (liveness && liveness.pad && !liveness.pad.loaded) {
    showStatus("Liveness is not measured on this gate: every scan needs your decision.", "bad");
    setTimeout(hideStatus, 6000);
  }

  await startCamera();
}

/* ---------------------------------------------------------------- camera */

function cameraMessage(err) {
  const name = err && err.name ? err.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") {
    return "Camera permission was refused. Allow camera access for this site, then retry.";
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return "No camera was found on this device.";
  }
  if (name === "NotReadableError" || name === "TrackStartError") {
    return "The camera is busy in another app. Close it and retry.";
  }
  if (name === "OverconstrainedError") {
    return "This camera does not support the requested mode.";
  }
  return (err && err.message) || "The camera could not be opened.";
}

function cameraError(message) {
  $("camera-off-text").textContent = message;
  show($("camera-off"));
}

function stopCamera() {
  if (state.stream) {
    state.stream.getTracks().forEach((track) => track.stop());
    state.stream = null;
  }
  $("camera").srcObject = null;
}

async function startCamera() {
  stopCamera();
  hide($("camera-off"));

  if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
    cameraError(window.isSecureContext
      ? "This browser does not expose a camera to the page."
      : "The camera needs a secure page. Open this app over HTTPS (or localhost).");
    return false;
  }

  try {
    state.stream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: {
        facingMode: { ideal: state.facing },
        width: { ideal: 1280 },
        height: { ideal: 960 },
      },
    });
  } catch (err) {
    cameraError(cameraMessage(err));
    return false;
  }

  const video = $("camera");
  video.srcObject = state.stream;
  try { await video.play(); } catch (err) { /* autoplay policies; the stream is live */ }
  return true;
}

function captureFrame() {
  return new Promise((resolve, reject) => {
    const video = $("camera");
    const width = video.videoWidth;
    const height = video.videoHeight;
    if (!width || !height) {
      reject(new Error("The camera has not produced a frame yet."));
      return;
    }
    const scale = Math.min(1, 1280 / Math.max(width, height));
    const canvas = $("snapshot");
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob((blob) => {
      if (blob) resolve(blob);
      else reject(new Error("The frame could not be encoded."));
    }, "image/jpeg", 0.92);
  });
}

/* ------------------------------------------------------------------ scan */

function showPrompt(text) {
  const node = $("prompt");
  node.textContent = text;
  show(node);
}

function hidePrompt() { hide($("prompt")); }

async function runScan() {
  if (state.busy || !state.stream) return;
  state.busy = true;
  $("scan").disabled = true;
  hideStatus();

  try {
    const first = await captureFrame();
    flash();

    const form = new FormData();
    form.append("file", first, "frame.jpg");
    form.append("device_id", state.officer.device);
    form.append("event_uuid", uuid());

    if (state.info && state.info.challenge && state.info.challenge.required) {
      showPrompt("Turn your head slowly to one side");
      // Long enough for a person to read the prompt and actually turn. The
      // server measures the turn; a still frame here fails the challenge.
      await wait(1300);
      const second = await captureFrame();
      form.append("challenge_file", second, "challenge.jpg");
    }

    const body = await api("/v1/gate/scan", { method: "POST", form });
    renderResult(body, first);
  } catch (err) {
    showStatus(err.message, "bad");
  } finally {
    state.busy = false;
    $("scan").disabled = false;
    hidePrompt();
  }
}

/* ---------------------------------------------------------------- result */

const VERDICTS = {
  allow: { label: "IDENTITY CONFIRMED", tone: "ok" },
  review: { label: "CHECK REQUIRED", tone: "warn" },
  deny: { label: "NOT CLEARED", tone: "bad" },
};

function chip(text, tone) {
  const node = document.createElement("span");
  node.className = "chip" + (tone ? " " + tone : "");
  node.textContent = text;
  return node;
}

const QUALITY_REASONS = {
  face_count: "face count",
  face_too_small: "face too small",
  blur: "blur",
  yaw: "head turned",
  pitch: "head tilted",
  too_dark: "too dark",
  too_bright: "too bright",
  occlusion: "face covered",
};

function qualityText(quality) {
  const reasons = (quality && quality.reasons) || [];
  return reasons.length
    ? reasons.map((reason) => QUALITY_REASONS[reason] || reason).join(", ")
    : "not usable";
}

function referenceLabel(type) {
  if (type === "student_no") return "Student no";
  if (type === "staff_no") return "Staff no";
  return type ? type.replace(/_/g, " ") : "Ref";
}

function renderResult(body, firstBlob) {
  state.scan = body;

  if (state.snapshotUrl) URL.revokeObjectURL(state.snapshotUrl);
  state.snapshotUrl = URL.createObjectURL(firstBlob);
  $("snap").src = state.snapshotUrl;

  const verdict = VERDICTS[body.decision] || VERDICTS.review;
  const box = $("verdict");
  box.className = "verdict " + verdict.tone;
  $("verdict-label").textContent = verdict.label;
  $("verdict-guidance").textContent = body.guidance || "";

  const person = body.person;
  $("person-name").textContent = person ? person.full_name : "No identity match";
  if (person && person.reference) {
    // The number is on the student card, so the gatekeeper can compare it at a
    // glance; the department and year come from the registrar's register.
    const bits = [referenceLabel(person.reference_type) + " " + person.reference];
    if (person.department) bits.push(person.department);
    if (person.year_of_study) bits.push("Year " + person.year_of_study);
    $("person-meta").textContent = bits.join(" \u00b7 ");
  } else if (person) {
    $("person-meta").textContent = person.person_type || "";
  } else if (body.reason === "poor_quality") {
    $("person-meta").textContent = "Capture rejected: " + qualityText(body.quality);
  } else if (body.reason === "liveness_failed") {
    $("person-meta").textContent = "Presentation attack suspected";
  } else if (body.reason === "challenge_failed") {
    $("person-meta").textContent = "Head-turn check failed - try again";
  } else if (body.reason === "no_match") {
    $("person-meta").textContent = "This face is not enrolled";
  } else if (body.reason === "below_threshold") {
    $("person-meta").textContent = "No close match found";
  } else if (body.reason === "ambiguous_match") {
    $("person-meta").textContent = "Two enrolled people are this close - check ID";
  } else {
    $("person-meta").textContent = "Identity not confirmed";
  }

  const chips = $("chips");
  chips.replaceChildren();

  const quality = body.quality;
  if (quality) {
    chips.appendChild(chip(
      quality.accepted ? "quality ok" : "quality: " + qualityText(quality),
      quality.accepted ? "ok" : "bad"));
  }

  const live = body.liveness || {};
  if (live.score === null || live.score === undefined) {
    chips.appendChild(chip("liveness: not measured", "warn"));
  } else {
    const pass = live.score >= (live.pad_threshold || 0);
    chips.appendChild(chip("liveness " + live.score.toFixed(2), pass ? "ok" : "bad"));
  }

  if (body.challenge) {
    const turn = body.challenge;
    chips.appendChild(chip(
      "turn " + (turn.passed ? "\u2713" : "\u2717") + " " + turn.yaw_delta_deg.toFixed(1) + "\u00b0",
      turn.passed ? "ok" : "bad"));
  }

  if (typeof body.score === "number") {
    chips.appendChild(chip("match " + body.score.toFixed(3)));
  }
  if (typeof body.margin === "number") {
    const tight = body.margin < 0.05;
    chips.appendChild(chip("margin " + body.margin.toFixed(3), tight ? "warn" : ""));
  }
  chips.appendChild(chip(body.latency_ms + " ms"));

  const allowButton = $("allow");
  allowButton.textContent = body.decision === "allow" ? "Confirm entry" : "Allow anyway";
  allowButton.disabled = false;
  $("reject").disabled = false;
  hide($("result-error"));

  showView("result");
}

function resetToScan() {
  state.scan = null;
  if (state.snapshotUrl) {
    URL.revokeObjectURL(state.snapshotUrl);
    state.snapshotUrl = null;
  }
  $("snap").removeAttribute("src");
  showView("scan");
  hideStatus();
  // A phone that backgrounded the app may have lost its tracks.
  if (!state.stream) startCamera();
}

/* --------------------------------------------------------------- decision */

async function decide(action, reasonCode, note) {
  if (!state.scan) return;
  $("allow").disabled = true;
  $("reject").disabled = true;
  hide($("result-error"));

  try {
    const result = await api("/v1/gate/scans/" + state.scan.event_id + "/decision", {
      method: "POST",
      json: { action, reason_code: reasonCode || null, note: note || null },
    });
    closeSheet();
    const message = action === "reject"
      ? "Refusal recorded"
      : result.override ? "Override recorded \u00b7 entry allowed" : "Entry recorded";
    toast(message);
    await wait(1200);
    resetToScan();
  } catch (err) {
    $("allow").disabled = false;
    $("reject").disabled = false;
    if (!$("sheet").classList.contains("hidden")) {
      $("sheet-error").textContent = err.message;
      show($("sheet-error"));
    } else {
      $("result-error").textContent = err.message;
      show($("result-error"));
    }
  }
}

function openSheet() {
  const select = $("reason-code");
  select.replaceChildren();
  const reasons = (state.info && state.info.reasons) || {};
  Object.keys(reasons).forEach((code) => {
    const option = document.createElement("option");
    option.value = code;
    option.textContent = reasons[code].label || code;
    if (code === "forgot_id") option.selected = true;
    select.appendChild(option);
  });
  $("reason-note").value = "";
  hide($("sheet-error"));
  show($("sheet"));
  const first = select.options[0];
  if (first) select.value = first.value;
}

function closeSheet() { hide($("sheet")); }

/* ---------------------------------------------------------------- wiring */

$("signin-go").addEventListener("click", signIn);
$("signin-id").addEventListener("keydown", (event) => {
  if (event.key === "Enter") signIn();
});
$("settings").addEventListener("click", () => {
  if (!state.officer) return;
  $("signin-id").value = state.officer.personId;
  $("signin-role").value = state.officer.roles;
  $("signin-device").value = state.officer.device;
  stopCamera();
  showView("signin");
});
$("camera-retry").addEventListener("click", startCamera);
$("flip").addEventListener("click", async () => {
  state.facing = state.facing === "environment" ? "user" : "environment";
  await startCamera();
});
$("scan").addEventListener("click", runScan);

$("allow").addEventListener("click", () => {
  if (!state.scan) return;
  if (state.scan.decision === "allow") decide("allow");
  else openSheet();
});
$("reject").addEventListener("click", () => decide("reject"));
$("rescan").addEventListener("click", resetToScan);
$("reason-confirm").addEventListener("click", () => {
  const code = $("reason-code").value;
  const note = $("reason-note").value.trim();
  const reasons = (state.info && state.info.reasons) || {};
  if (reasons[code] && reasons[code].requires_note && !note) {
    $("sheet-error").textContent = "This reason needs a note.";
    show($("sheet-error"));
    $("reason-note").focus();
    return;
  }
  decide("allow", code, note);
});
$("reason-cancel").addEventListener("click", closeSheet);

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible") return;
  if (!state.officer || !$("view-result").classList.contains("hidden")) return;
  if (!state.stream) startCamera();
});

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/gate/sw.js", { scope: "/gate/" }).catch(() => {});
  });
}

/* ------------------------------------------------------------------ boot */

if (restoreSession()) {
  $("signin-id").value = state.officer.personId;
  $("signin-role").value = state.officer.roles;
  $("signin-device").value = state.officer.device;
  enterGate();
} else {
  showView("signin");
}
