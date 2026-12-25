import * as THREE from "three";
import { STLLoader } from "three/addons/loaders/STLLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

// ---- URL / token -----------------------------------------------------
const pathParts = window.location.pathname.split("/").filter(Boolean);
const slug = pathParts[1] || "";
const token = new URLSearchParams(window.location.search).get("t") || "";

function apiUrl(suffix) {
  return `/api/m/${slug}${suffix}`;
}

async function apiGet(suffix) {
  const res = await fetch(apiUrl(suffix), { headers: { "X-PrintForge-Token": token } });
  return res;
}

async function apiPostJSON(suffix, body) {
  const res = await fetch(apiUrl(suffix), {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-PrintForge-Token": token },
    body: JSON.stringify(body),
  });
  return res;
}

// ---- DOM refs ----------------------------------------------------------
const modelNameEl = document.getElementById("model-name");
const modelSizeEl = document.getElementById("model-size");
const toastEl = document.getElementById("toast");
const spinnerEl = document.getElementById("spinner");
const errorsEl = document.getElementById("errors");
const errorsListEl = document.getElementById("errors-list");
const paramsFormEl = document.getElementById("params-form");
const noParamsEl = document.getElementById("no-params");
const resetBtn = document.getElementById("reset-btn");
const feedbackNoteEl = document.getElementById("feedback-note");
const feedbackBtn = document.getElementById("feedback-btn");
const feedbackStatusEl = document.getElementById("feedback-status");
const statusEl = document.getElementById("status");
const statusTextEl = document.getElementById("status-text");

function setStatus(state, text) {
  statusEl.dataset.state = state;
  statusTextEl.textContent = text;
}

// ---- three.js scene ------------------------------------------------
const container = document.getElementById("viewer-container");

function cssVar(name, fallback) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}

function bgColor() {
  return cssVar("--viewer-bg", "#fafafa");
}

const scene = new THREE.Scene();
scene.background = new THREE.Color(bgColor());

const camera = new THREE.PerspectiveCamera(45, container.clientWidth / Math.max(container.clientHeight, 1), 0.1, 5000);
camera.position.set(140, 120, 160);

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setSize(container.clientWidth, container.clientHeight);
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
container.insertBefore(renderer.domElement, container.firstChild);

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.target.set(0, 0, 0);

scene.add(new THREE.HemisphereLight(0xffffff, 0x444450, 2.2));
const keyLight = new THREE.DirectionalLight(0xffffff, 1.4);
keyLight.position.set(1, 1.6, 1);
scene.add(keyLight);
const fillLight = new THREE.DirectionalLight(0xffffff, 0.5);
fillLight.position.set(-1, 0.6, -1);
scene.add(fillLight);

// OpenSCAD is Z-up; three.js's grid/ground convention is Y-up. Rotate the
// whole model group so the OpenSCAD bed (z=0) lies on three's ground plane,
// rather than fighting the camera/grid conventions everywhere else.
const modelGroup = new THREE.Group();
modelGroup.rotation.x = -Math.PI / 2;
scene.add(modelGroup);

let grid = null;
function makeGrid() {
  if (grid) {
    scene.remove(grid);
    grid.geometry.dispose();
    grid.material.dispose();
  }
  const c = new THREE.Color(cssVar("--grid", "#d9d9d9"));
  grid = new THREE.GridHelper(400, 40, c, c);
  scene.add(grid);
}
makeGrid();

// Draw only when something changed. A constant 60 fps loop drains batteries and
// makes the page crawl on computers without a graphics card.
let frameQueued = false;
function requestRender() {
  if (frameQueued) return;
  frameQueued = true;
  requestAnimationFrame(() => {
    frameQueued = false;
    controls.update(); // still gliding after a drag? fires "change", which queues the next frame
    renderer.render(scene, camera);
  });
}
controls.addEventListener("change", requestRender);
renderer.domElement.addEventListener("webglcontextrestored", requestRender);
requestRender();

window.addEventListener("resize", () => {
  camera.aspect = container.clientWidth / Math.max(container.clientHeight, 1);
  camera.updateProjectionMatrix();
  renderer.setSize(container.clientWidth, container.clientHeight);
  requestRender();
});

const matchDark = window.matchMedia("(prefers-color-scheme: dark)");
function syncThemeColors() {
  scene.background = new THREE.Color(bgColor());
  makeGrid();
  if (currentMesh) currentMesh.material.color.set(cssVar("--model", "#8fb4ff"));
  requestRender();
}
matchDark.addEventListener("change", syncThemeColors);

const stlLoader = new STLLoader();
let currentMesh = null;
let framedOnce = false;

function frameCamera(geometry) {
  geometry.computeBoundingSphere();
  const sphere = geometry.boundingSphere;
  if (!sphere || !isFinite(sphere.radius) || sphere.radius <= 0) return;
  const radius = sphere.radius;
  // Fit the bounding sphere in whichever of the vertical or horizontal field
  // of view is narrower (a tall, thin window clips sideways first), with a
  // little margin.
  const vFov = (camera.fov * Math.PI) / 180;
  const hFov = 2 * Math.atan(Math.tan(vFov / 2) * camera.aspect);
  const dist = (radius / Math.sin(Math.min(vFov, hFov) / 2)) * 1.1;
  // The mesh sits on the bed (local z >= 0, world y after the group's
  // rotation), so aim at its middle height rather than the bed.
  const target = new THREE.Vector3(0, sphere.center.z, 0);
  const dir = new THREE.Vector3(0.6, 0.7, 1).normalize();
  camera.position.copy(target).add(dir.multiplyScalar(dist));
  camera.near = Math.max(radius / 100, 0.1);
  camera.far = radius * 50;
  camera.updateProjectionMatrix();
  controls.target.copy(target);
  controls.update();
}

function showMesh(arrayBuffer) {
  const geometry = stlLoader.parse(arrayBuffer);
  geometry.computeBoundingBox();
  const box = geometry.boundingBox;
  const size = {
    x: Math.round((box.max.x - box.min.x) * 10) / 10,
    y: Math.round((box.max.y - box.min.y) * 10) / 10,
    z: Math.round((box.max.z - box.min.z) * 10) / 10,
  };
  // Center the mesh over the origin in X/Y, keep Z (height) resting on the bed.
  geometry.translate(-(box.min.x + box.max.x) / 2, -(box.min.y + box.max.y) / 2, -box.min.z);

  if (currentMesh) {
    modelGroup.remove(currentMesh);
    currentMesh.geometry.dispose();
    currentMesh.material.dispose();
  }

  const material = new THREE.MeshStandardMaterial({ color: cssVar("--model", "#8fb4ff"), metalness: 0.05, roughness: 0.6 });
  currentMesh = new THREE.Mesh(geometry, material);
  modelGroup.add(currentMesh);

  modelSizeEl.textContent = `${size.x} × ${size.y} × ${size.z} mm`;
  modelSizeEl.hidden = false;

  if (!framedOnce) {
    frameCamera(geometry);
    framedOnce = true;
  }
  requestRender();
}

// ---- state -----------------------------------------------------------
let modelMeta = null; // {name, slug, version, source, parameters, values}
let currentValues = {};
let defaultValues = {};
let renderToken = 0;
let debounceTimer = null;
let latestBlob = null; // last-successful STL bytes, for download fallback

function setSpinner(on) {
  spinnerEl.hidden = !on;
  if (on) setStatus("building", "Building…");
}

function showErrors(problems) {
  setStatus("error", "Build failed");
  errorsListEl.innerHTML = "";
  for (const p of problems || []) {
    const li = document.createElement("li");
    li.textContent = p;
    errorsListEl.appendChild(li);
  }
  errorsEl.hidden = false;
}

function hideErrors() {
  errorsEl.hidden = true;
  setStatus("idle", "Ready");
}

function setFill(range) {
  const min = parseFloat(range.min);
  const max = parseFloat(range.max);
  const pct = max > min ? ((parseFloat(range.value) - min) / (max - min)) * 100 : 0;
  range.style.setProperty("--fill", `${Math.min(100, Math.max(0, pct))}%`);
}

function paramRowFor(param) {
  const row = document.createElement("div");
  row.className = "param-row";
  const label = document.createElement("label");
  const labelText = document.createElement("span");
  labelText.textContent = param.label || param.name;
  label.appendChild(labelText);

  let input;

  if (param.kind === "slider") {
    row.appendChild(label);

    const sliderRow = document.createElement("div");
    sliderRow.className = "slider-row";

    const range = document.createElement("input");
    range.type = "range";
    range.min = param.min;
    range.max = param.max;
    range.step = param.step || 1;
    range.value = currentValues[param.name];

    const number = document.createElement("input");
    number.type = "number";
    number.min = param.min;
    number.max = param.max;
    number.step = param.step || 1;
    number.value = currentValues[param.name];

    const id = `p-${param.name}`;
    range.id = id;
    label.htmlFor = id;
    number.setAttribute("aria-label", `${param.label || param.name} value`);
    setFill(range);

    const commit = (value) => {
      currentValues[param.name] = value;
      setFill(range);
      scheduleRebuild();
    };
    range.addEventListener("input", () => {
      const v = parseFloat(range.value);
      number.value = v;
      commit(v);
    });
    number.addEventListener("input", () => {
      const v = parseFloat(number.value);
      if (!Number.isNaN(v)) {
        range.value = v;
        commit(v);
      }
    });

    sliderRow.appendChild(range);
    sliderRow.appendChild(number);
    row.appendChild(sliderRow);

    const limits = document.createElement("div");
    limits.className = "range-limits";
    const lo = document.createElement("span");
    lo.textContent = param.min;
    const hi = document.createElement("span");
    hi.textContent = param.max;
    limits.append(lo, hi);
    row.appendChild(limits);
    return row;
  }

  row.appendChild(label);

  if (param.kind === "number") {
    input = document.createElement("input");
    input.type = "number";
    input.className = "field";
    input.value = currentValues[param.name];
    input.addEventListener("input", () => {
      const v = parseFloat(input.value);
      if (!Number.isNaN(v)) {
        currentValues[param.name] = v;
        scheduleRebuild();
      }
    });
  } else if (param.kind === "choice") {
    input = document.createElement("select");
    input.className = "field";
    for (const opt of param.options || []) {
      const o = document.createElement("option");
      o.value = opt.value;
      o.textContent = opt.label;
      if (String(opt.value) === String(currentValues[param.name])) o.selected = true;
      input.appendChild(o);
    }
    input.addEventListener("change", () => {
      currentValues[param.name] = input.value;
      scheduleRebuild();
    });
  } else if (param.kind === "bool") {
    row.classList.add("bool-row");
    const sw = document.createElement("span");
    sw.className = "switch";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.setAttribute("role", "switch");
    box.checked = !!currentValues[param.name];
    box.addEventListener("change", () => {
      currentValues[param.name] = box.checked;
      scheduleRebuild();
    });
    const track = document.createElement("span");
    track.className = "track";
    sw.append(box, track);
    label.appendChild(sw);
    return row;
  } else if (param.kind === "vector") {
    input = document.createElement("input");
    input.type = "text";
    input.className = "field";
    input.value = (currentValues[param.name] || []).join(", ");
    input.addEventListener("input", () => {
      const parts = input.value.split(",").map((s) => parseFloat(s.trim())).filter((n) => !Number.isNaN(n));
      currentValues[param.name] = parts;
      scheduleRebuild();
    });
  } else {
    // text
    input = document.createElement("input");
    input.type = "text";
    input.className = "field";
    if (param.max_length) input.maxLength = param.max_length;
    input.value = currentValues[param.name] ?? "";
    input.addEventListener("input", () => {
      currentValues[param.name] = input.value;
      scheduleRebuild();
    });
  }

  row.appendChild(input);
  return row;
}

function renderParamsForm() {
  paramsFormEl.innerHTML = "";
  const visible = modelMeta.parameters || [];
  if (visible.length === 0) {
    noParamsEl.hidden = false;
    return;
  }
  noParamsEl.hidden = true;

  const groups = [];
  const byGroup = new Map();
  for (const p of visible) {
    const g = p.group || "Parameters";
    if (!byGroup.has(g)) {
      byGroup.set(g, []);
      groups.push(g);
    }
    byGroup.get(g).push(p);
  }

  for (const groupName of groups) {
    const section = document.createElement("div");
    section.className = "param-group";
    if (groups.length > 1 || groupName !== "Parameters") {
      const h = document.createElement("h3");
      h.textContent = groupName;
      section.appendChild(h);
    }
    for (const param of byGroup.get(groupName)) {
      section.appendChild(paramRowFor(param));
    }
    paramsFormEl.appendChild(section);
  }
}

function scheduleRebuild() {
  if (debounceTimer) clearTimeout(debounceTimer);
  debounceTimer = setTimeout(rebuild, 350);
}

async function rebuild() {
  const token_ = ++renderToken;
  setSpinner(true);
  try {
    const res = await apiPostJSON(`/render`, { values: currentValues });
    if (token_ !== renderToken) return; // stale
    if (res.status === 422) {
      const data = await res.json();
      showErrors(data.problems);
      return;
    }
    if (!res.ok) {
      const text = await res.text().catch(() => "");
      showErrors([`Server error (${res.status}). ${text}`.trim()]);
      return;
    }
    const buf = await res.arrayBuffer();
    if (token_ !== renderToken) return; // stale
    hideErrors();
    latestBlob = buf;
    showMesh(buf);
  } catch (err) {
    if (token_ === renderToken) showErrors([`Could not reach the viewer server: ${err.message}`]);
  } finally {
    if (token_ === renderToken) setSpinner(false);
  }
}

function showToast(message) {
  toastEl.textContent = message;
  toastEl.hidden = false;
  setTimeout(() => {
    toastEl.hidden = true;
  }, 6000);
}

// ---- load model --------------------------------------------------------
async function loadModel() {
  const res = await apiGet("");
  if (!res.ok) {
    modelNameEl.textContent = "Model not found";
    return;
  }
  modelMeta = await res.json();
  defaultValues = { ...modelMeta.values };
  currentValues = { ...modelMeta.values };
  modelNameEl.textContent = modelMeta.name || modelMeta.slug;
  document.title = `${modelMeta.name || modelMeta.slug} – PrintForge`;
  renderParamsForm();
  await rebuild();
}

resetBtn.addEventListener("click", () => {
  currentValues = { ...defaultValues };
  renderParamsForm();
  rebuild();
});

function triggerDownload(url) {
  const a = document.createElement("a");
  a.href = url;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function downloadUrl(format) {
  const values = encodeURIComponent(JSON.stringify(currentValues));
  return apiUrl(`/download?format=${format}&values=${values}&t=${encodeURIComponent(token)}`);
}

document.getElementById("dl-scad").addEventListener("click", () => triggerDownload(downloadUrl("scad")));
document.getElementById("dl-stl").addEventListener("click", () => triggerDownload(downloadUrl("stl")));
document.getElementById("dl-3mf").addEventListener("click", () => triggerDownload(downloadUrl("3mf")));

const feedbackFallbackEl = document.getElementById("feedback-fallback");

function formatValue(v) {
  if (Array.isArray(v)) return `[${v.join(", ")}]`;
  if (typeof v === "string") return `"${v}"`;
  return String(v);
}

// The message the user pastes into their chat. It carries everything the AI
// needs (their note and every slider they moved), so the AI can act on it at once.
function buildFeedbackMessage() {
  const name = modelMeta?.name || modelMeta?.slug || "the model";
  const note = feedbackNoteEl.value.trim();
  const labels = Object.fromEntries((modelMeta?.parameters || []).map((p) => [p.name, p.label || p.name]));
  const changed = Object.keys(currentValues).filter(
    (k) => JSON.stringify(currentValues[k]) !== JSON.stringify(defaultValues[k])
  );
  const lines = [`PrintForge - changes for "${name}":`];
  lines.push(note ? note : "(No note - just apply my slider settings.)");
  lines.push("");
  if (changed.length) {
    lines.push("Slider settings I changed:");
    for (const k of changed) lines.push(`- ${labels[k] || k} (${k}): ${formatValue(currentValues[k])}`);
  } else {
    lines.push("Slider settings: unchanged.");
  }
  return lines.join("\n");
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

feedbackBtn.addEventListener("click", async () => {
  const message = buildFeedbackMessage();
  // Copy first, while the click still counts as a user gesture (Safari is strict).
  const copied = await copyText(message);
  feedbackFallbackEl.hidden = true;
  const paste = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘V" : "Ctrl+V";
  if (copied) {
    feedbackStatusEl.textContent = `Copied. Now paste it into your chat (${paste}) and press Enter.`;
    feedbackStatusEl.className = "note ok";
  } else {
    feedbackStatusEl.textContent = "Couldn't copy automatically. Select the text below, copy it, and paste it into your chat.";
    feedbackStatusEl.className = "note err";
    feedbackFallbackEl.value = message;
    feedbackFallbackEl.hidden = false;
    feedbackFallbackEl.focus();
    feedbackFallbackEl.select();
  }
  feedbackStatusEl.hidden = false;
});

// ---- poll for a new version (AI called open_viewer again) --------------
async function pollVersion() {
  try {
    const res = await apiGet("/version");
    if (res.ok) {
      const data = await res.json();
      if (modelMeta && data.version && data.version !== modelMeta.version) {
        showToast("Updated by AI – reloading…");
        setTimeout(() => window.location.reload(), 1200);
      }
    }
  } catch {
    // network hiccup; try again next tick
  }
  setTimeout(pollVersion, 2000);
}

// The download link needs the token in the query string since it's a plain
// navigation, not a fetch with a header.
if (!token) {
  modelNameEl.textContent = "Missing viewer token";
} else {
  loadModel();
  setTimeout(pollVersion, 2000);
}
