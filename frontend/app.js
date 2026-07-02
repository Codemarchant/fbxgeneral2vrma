// Upload / convert / download orchestration for the FBX -> VRMA app.

import { VrmaPreview } from "./preview.js";

const els = {
  apiStatus: document.getElementById("apiStatus"),
  dropZone: document.getElementById("dropZone"),
  fileInput: document.getElementById("fileInput"),
  inPlace: document.getElementById("optInPlace"),
  restFirst: document.getElementById("optRestFirst"),
  ground: document.getElementById("optGround"),
  convertBtn: document.getElementById("convertBtn"),
  fileList: document.getElementById("fileList"),
  resultsHeading: document.getElementById("resultsHeading"),
  viewer: document.getElementById("viewer"),
  viewerOverlay: document.getElementById("viewerOverlay"),
  vrmInput: document.getElementById("vrmInput"),
  playBtn: document.getElementById("playBtn"),
  resetBtn: document.getElementById("resetBtn"),
  clipInfo: document.getElementById("clipInfo"),
};

const state = {
  files: [], // { id, file, li, statusEl, results: [{name, blob, url, info}] }
  converting: false,
};

const preview = new VrmaPreview(els.viewer, els.viewerOverlay);
preview.loadDefaultVrm();

// ---------------- health ----------------
(async () => {
  try {
    const r = await fetch("/api/health");
    const h = await r.json();
    if (h.fbx_sdk) {
      els.apiStatus.textContent = "backend ready";
      els.apiStatus.classList.add("ok");
    } else {
      els.apiStatus.textContent = "FBX SDK missing";
      els.apiStatus.classList.add("err");
    }
  } catch {
    els.apiStatus.textContent = "backend offline";
    els.apiStatus.classList.add("err");
  }
})();

// ---------------- file selection ----------------
function addFiles(fileList) {
  for (const file of fileList) {
    if (!file.name.toLowerCase().endsWith(".fbx")) continue;
    const id = crypto.randomUUID();
    const li = document.createElement("li");
    li.className = "file-item";
    li.innerHTML = `
      <span class="name" title="${file.name}">${file.name}</span>
      <button class="ghost-btn small orig-btn" title="Play the source FBX as-is (skeleton view) to judge its authored facing">View original</button>
      <span class="status">ready</span>
      <button class="remove" title="Remove">&times;</button>`;
    li.querySelector(".remove").addEventListener("click", () => {
      state.files = state.files.filter((f) => f.id !== id);
      li.remove();
      refreshConvertBtn();
    });
    li.querySelector(".orig-btn").addEventListener("click", async () => {
      const url = URL.createObjectURL(file);
      try {
        els.clipInfo.textContent = `loading original ${file.name}…`;
        await preview.loadFbx(url);
        els.playBtn.disabled = false;
        els.resetBtn.disabled = false;
        els.playBtn.innerHTML = "&#10074;&#10074; Pause";
        els.clipInfo.textContent =
          `${file.name} · ${preview.clipDuration.toFixed(2)}s · ORIGINAL (as authored)`;
      } catch (err) {
        els.clipInfo.textContent = `original preview failed: ${err.message}`;
      } finally {
        setTimeout(() => URL.revokeObjectURL(url), 60000);
      }
    });
    els.fileList.appendChild(li);
    state.files.push({
      id,
      file,
      li,
      statusEl: li.querySelector(".status"),
      results: [],
    });
  }
  els.resultsHeading.hidden = state.files.length === 0;
  refreshConvertBtn();
}

els.dropZone.addEventListener("click", () => els.fileInput.click());
els.fileInput.addEventListener("change", () => {
  addFiles(els.fileInput.files);
  els.fileInput.value = "";
});
["dragenter", "dragover"].forEach((ev) =>
  els.dropZone.addEventListener(ev, (e) => {
    e.preventDefault();
    els.dropZone.classList.add("dragover");
  })
);
["dragleave", "drop"].forEach((ev) =>
  els.dropZone.addEventListener(ev, (e) => {
    e.preventDefault();
    els.dropZone.classList.remove("dragover");
  })
);
els.dropZone.addEventListener("drop", (e) => addFiles(e.dataTransfer.files));

function refreshConvertBtn() {
  els.convertBtn.disabled = state.converting || state.files.length === 0;
}

// ---------------- conversion ----------------
async function convertOne(entry) {
  const fd = new FormData();
  fd.append("file", entry.file);
  fd.append("in_place", els.inPlace.checked ? "true" : "false");
  fd.append("rest_from_first_frame", els.restFirst.checked ? "true" : "false");
  fd.append("ground", els.ground.checked ? "true" : "false");
  const resp = await fetch("/api/convert", { method: "POST", body: fd });
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    try {
      msg = (await resp.json()).detail || msg;
    } catch {}
    throw new Error(msg);
  }
  const cd = resp.headers.get("Content-Disposition") || "";
  const m = cd.match(/filename="([^"]+)"/);
  const name = (m && m[1]) || entry.file.name.replace(/\.fbx$/i, ".vrma");
  let info = null;
  try {
    info = JSON.parse(resp.headers.get("X-Conversion-Info") || "null");
  } catch {}
  const blob = await resp.blob();
  return { name, blob, url: URL.createObjectURL(blob), info };
}

function addResultRow(entry, result) {
  const li = document.createElement("li");
  li.className = "file-item";
  li.dataset.owner = entry.id;
  const rig = result.info?.rig ? ` <small style="color:var(--muted)">(${result.info.rig} rig)</small>` : "";
  li.innerHTML = `
    <span class="name" title="${result.name}">&#10551; ${result.name}${rig}</span>
    <button class="ghost-btn small preview-btn">Preview</button>
    <button class="ghost-btn small dl-btn">Download</button>`;
  li.querySelector(".dl-btn").addEventListener("click", () => {
    const a = document.createElement("a");
    a.href = result.url;
    a.download = result.name;
    a.click();
  });
  li.querySelector(".preview-btn").addEventListener("click", () =>
    showInPreview(result)
  );
  entry.li.after(li);
  entry.results.push(result);
}

async function showInPreview(result) {
  try {
    els.clipInfo.textContent = `loading ${result.name}…`;
    await preview.loadVrma(result.url);
    els.playBtn.disabled = false;
    els.resetBtn.disabled = false;
    els.playBtn.innerHTML = "&#10074;&#10074; Pause";
    const warn = result.info?.warnings?.length
      ? ` · ${result.info.warnings[0]}`
      : "";
    els.clipInfo.textContent = `${result.name} · ${preview.clipDuration.toFixed(2)}s${warn}`;
  } catch (err) {
    els.clipInfo.textContent = `preview failed: ${err.message}`;
  }
}

els.convertBtn.addEventListener("click", async () => {
  if (state.converting) return;
  state.converting = true;
  refreshConvertBtn();

  let first = null;
  for (const entry of state.files) {
    for (const r of entry.results) URL.revokeObjectURL(r.url);
    entry.results = [];
    entry.li.parentElement
      .querySelectorAll(`[data-owner="${entry.id}"]`)
      .forEach((n) => n.remove());

    entry.statusEl.textContent = "converting…";
    entry.statusEl.className = "status";
    try {
      const result = await convertOne(entry);
      addResultRow(entry, result);
      if (!first) first = result;
      const calibrated = result.info?.warnings?.some((w) =>
        /calibration|T-pose/i.test(w)
      );
      entry.statusEl.textContent = calibrated ? "done (calibrated)" : "done";
      entry.statusEl.className = "status ok";
    } catch (err) {
      entry.statusEl.textContent = err.message;
      entry.statusEl.className = "status err";
    }
  }

  if (first) showInPreview(first);
  state.converting = false;
  refreshConvertBtn();
});

// ---------------- preview transport ----------------
els.playBtn.addEventListener("click", () => {
  const playing = preview.togglePlay();
  els.playBtn.innerHTML = playing ? "&#10074;&#10074; Pause" : "&#9654; Play";
});
els.resetBtn.addEventListener("click", () => preview.reset());

els.vrmInput.addEventListener("change", async () => {
  const file = els.vrmInput.files[0];
  if (!file) return;
  const url = URL.createObjectURL(file);
  try {
    await preview.loadVrm(url);
  } catch (err) {
    els.clipInfo.textContent = `VRM load failed: ${err.message}`;
  }
});
