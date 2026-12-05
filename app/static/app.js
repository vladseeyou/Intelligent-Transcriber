const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];

let STATUS = null;
let currentJob = null;
let currentResult = null;
let currentMode = "qa";
let currentEngine = "cpu";
let pollTimer = null;

const MODEL_LABELS = {
  tiny: "tiny · 39 МБ · черновик",
  base: "base · 74 МБ · черновик+",
  small: "small · 250 МБ · быстро",
  medium: "medium · 750 МБ · средне",
  "large-v3": "large-v3 · 1.5 ГБ · максимум",
  "large-v3-turbo": "large-v3-turbo · 1.5 ГБ · лучшее соотношение",
};

const GPU_MODEL_LABELS = {
  tiny: "tiny · 75 МБ · черновик",
  base: "base · 142 МБ · черновик+",
  small: "small · 466 МБ · быстро",
  medium: "medium · 1.5 ГБ · средне",
  "large-v3": "large-v3 · 3.1 ГБ · максимум",
  "large-v3-turbo": "large-v3-turbo · 1.6 ГБ · лучшее соотношение",
};

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

/* ------------------------------------------------------------------ status */

async function loadStatus() {
  STATUS = await api("/api/status");
  const v = STATUS.versions || {};
  const gpu = (STATUS.engines || {}).vulkan || {};
  const pills = [
    `Python ${STATUS.python}`,
    `ct2 ${v.ctranslate2 || "—"}`,
    `av ${v.av || "—"}`,
    `${STATUS.cpu_count} CPU`,
    `глоссарий: ${STATUS.glossary_size}`,
  ];
  if (gpu.available) pills.push(`GPU: ${gpu.device || "Vulkan"}`);
  $("#env").innerHTML = pills.map((t) => `<span class="pill">${t}</span>`).join("");

  const gpuBtn = $('.engine[data-engine="vulkan"]');
  gpuBtn.disabled = !gpu.available;
  $("#gpu-sub").textContent = gpu.available
    ? `whisper.cpp · ${gpu.device || "Vulkan"}`
    : "whisper.cpp · не найден";
  setEngine(currentEngine);
}

function renderModelOptions() {
  const info = (STATUS.engines || {})[currentEngine] || {};
  const cached = new Set(info.cached || []);
  const labels = currentEngine === "vulkan" ? GPU_MODEL_LABELS : MODEL_LABELS;
  const options = (STATUS.models || []).map((m) => {
    const mark = cached.has(m) ? " ✓ загружена" : "";
    return `<option value="${m}">${labels[m] || m}${mark}</option>`;
  }).join("");
  const previousModel = $("#model-select").value;
  const previousRun = $("#run-model").value;
  $("#model-select").innerHTML = options;
  $("#run-model").innerHTML = options;
  const def = STATUS.default_model || "large-v3-turbo";
  $("#model-select").value = labels[previousModel] ? previousModel : def;
  $("#run-model").value = labels[previousRun] ? previousRun : def;
}

function setEngine(engine) {
  currentEngine = engine;
  $$(".engine").forEach((b) => {
    const on = b.dataset.engine === engine;
    b.classList.toggle("active", on);
    b.setAttribute("aria-checked", on ? "true" : "false");
  });
  const info = (STATUS.engines || {})[engine] || {};
  $("#model-engine-hint").textContent = engine === "vulkan"
    ? "whisper.cpp · Vulkan"
    : "faster-whisper · CPU / int8";
  $("#model-hint").textContent = engine === "vulkan"
    ? (info.available
      ? "GGML-модель для whisper.cpp; первый запуск скачивает её с Hugging Face."
      : (info.hint || "Vulkan-сборка whisper.cpp не найдена."))
    : "Первый запуск скачивает веса с Hugging Face.";
  renderModelOptions();
}

/* ------------------------------------------------------------ model install */

async function installModel() {
  const model = $("#model-select").value;
  $("#btn-install").disabled = true;
  $("#model-progress").hidden = false;
  try {
    const job = await api("/api/models/install", {
      method: "POST",
      body: JSON.stringify({ model, engine: currentEngine }),
    });
    await followJob(job.id, (j) => {
      $("#model-fill").style.width = `${Math.round(j.progress * 100)}%`;
      $("#model-label").textContent = j.message;
    });
    $("#model-fill").style.width = "100%";
    $("#model-label").textContent = "Готово";
    await loadStatus();
  } catch (err) {
    $("#model-label").textContent = `Ошибка: ${err.message}`;
  } finally {
    $("#btn-install").disabled = false;
  }
}

/* --------------------------------------------------------------- file picker */

let browsePath = "";

async function openBrowser(path = browsePath) {
  const data = await api(`/api/files?path=${encodeURIComponent(path)}`);
  $("#modal").hidden = false;
  if (data.error) {
    $("#modal-path").value = path;
    $("#modal-list").innerHTML = `<div class="item">${data.error}</div>`;
    return;
  }
  browsePath = data.path;
  $("#modal-path").value = data.path || "Этот компьютер";
  $("#modal-list").innerHTML = "";
  if (data.parent) {
    const up = document.createElement("div");
    up.className = "item dir";
    up.innerHTML = `<span>↑ Наверх</span>`;
    up.onclick = () => openBrowser(data.parent);
    $("#modal-list").appendChild(up);
  }
  for (const entry of data.entries) {
    const row = document.createElement("div");
    row.className = `item ${entry.type === "dir" ? "dir" : ""}`;
    const size = entry.size ? `${(entry.size / 1e6).toFixed(1)} МБ` : "";
    row.innerHTML = `<span>${entry.type === "dir" ? "📁" : "🎧"} ${entry.name}</span><span class="meta">${size}</span>`;
    row.onclick = () => {
      if (entry.type === "dir") openBrowser(entry.path);
      else {
        $("#file-path").value = entry.path;
        $("#modal").hidden = true;
      }
    };
    $("#modal-list").appendChild(row);
  }
}

/* --------------------------------------------------------------------- jobs */

function followJob(jobId, onUpdate) {
  return new Promise((resolve, reject) => {
    const tick = async () => {
      let job;
      try {
        job = await api(`/api/jobs/${jobId}`);
      } catch (err) {
        reject(err);
        return;
      }
      onUpdate(job);
      if (job.status === "done") resolve(job);
      else if (job.status === "error") reject(new Error(job.message));
      else setTimeout(tick, 900);
    };
    tick();
  });
}

function renderLog(el, logs) {
  el.textContent = (logs || []).join("\n");
  el.scrollTop = el.scrollHeight;
}

async function startTranscription() {
  const file = $("#file-path").value.trim();
  if (!file) return;
  const payload = {
    file,
    model: $("#run-model").value,
    language: $("#lang-select").value,
    mode: currentMode,
    engine: currentEngine,
  };
  $("#card-run").hidden = false;
  $("#run-fill").style.width = "0%";
  $("#run-log").textContent = "";
  $("#run-status").textContent = "запуск";
  $("#run-status").className = "pill run";
  $("#btn-start").disabled = true;
  setStep(3);
  try {
    const job = await api("/api/jobs", { method: "POST", body: JSON.stringify(payload) });
    currentJob = job.id;
    await followJob(job.id, (j) => {
      $("#run-fill").style.width = `${Math.round(j.progress * 100)}%`;
      $("#run-label").textContent = j.message;
      $("#run-status").textContent = j.status === "running" ? "в работе" : j.status;
      renderLog($("#run-log"), j.logs);
    });
    $("#run-status").textContent = "готово";
    $("#run-status").className = "pill ok";
    currentResult = await api(`/api/jobs/${job.id}`);
    showResult(currentResult, true);
  } catch (err) {
    $("#run-status").textContent = "ошибка";
    $("#run-status").className = "pill err";
    $("#run-label").textContent = err.message;
    setStep(3);
  } finally {
    $("#btn-start").disabled = false;
  }
}

/* ----------------------------------------------------------------- results */

function showResult(job, preferReview = false) {
  const dialog = job.mode === "dialog";
  $("#card-result").hidden = false;
  $("#result-dir").textContent = job.result.dir || "";
  $("#tabs").hidden = false;
  $("#step5-label").textContent = dialog ? "Темы" : "Разбор";
  $("#tab-review").hidden = dialog;
  $("#tab-topics").hidden = !dialog;
  $("#btn-review").hidden = dialog;
  setStep(job.result.review || job.result.topics ? 5 : 4);
  loadArtifact(job.result.transcript, "raw");
  if (job.result.corrected) {
    loadArtifact(job.result.corrected, "fixed");
    renderCorrections(job.corrections || []);
  }
  if (dialog && job.topics) {
    renderTopics($("#view-topics"), job.topics);
  } else if (job.result.review) {
    loadArtifact(job.result.review, "review");
  }
  switchTab(preferReview ? (dialog ? "topics" : "review") : "raw");
}

async function loadArtifact(path, key) {
  const el = $(`#view-${key}`);
  el.textContent = "Загрузка…";
  try {
    const data = await api(`/api/artifacts?path=${encodeURIComponent(path)}`);
    if (key === "review" && currentResult && currentResult.review) {
      renderReview(el, currentResult.review);
    } else {
      el.textContent = data.content;
    }
  } catch (err) {
    el.textContent = `Ошибка: ${err.message}`;
  }
}

function renderCorrections(items) {
  const box = $("#corrections");
  if (!items.length) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.innerHTML = items
    .map((c) => `<span class="chip"><b>${escapeHtml(c.term)}</b> ← ${escapeHtml(c.variant)} ×${c.count}</span>`)
    .join("");
}

function verdictClass(v) {
  return v === "сильный" ? "v-strong" : v === "слабый" ? "v-weak" : "v-mid";
}

function renderReview(el, review) {
  const c = review.counts || {};
  const parts = [
    `<div class="chips" style="margin-bottom:14px">
      <span class="chip">вопросов: <b>${(review.questions || []).length}</b></span>
      <span class="chip v-strong">сильных: <b>${c["сильный"] || 0}</b></span>
      <span class="chip v-mid">средних: <b>${c["средний"] || 0}</b></span>
      <span class="chip v-weak">слабых: <b>${c["слабый"] || 0}</b></span>
    </div>`,
  ];
  for (const [i, q] of (review.questions || []).entries()) {
    const why = (q.reasons || []).join("; ") || "нейтральный ответ";
    parts.push(`
      <div class="qa">
        <div class="qa-head">
          <div class="qa-q">${i + 1}. ${escapeHtml(q.question)}</div>
          <div class="qa-meta"><span class="badge ${verdictClass(q.verdict)}">${q.verdict} · ${q.score}</span></div>
        </div>
        <div class="qa-why">${escapeHtml(why)}${q.topics && q.topics.length ? " · " + escapeHtml(q.topics.join(", ")) : ""}</div>
        <div class="qa-a">${escapeHtml(q.answer)}</div>
      </div>`);
  }
  el.innerHTML = parts.join("");
}

function renderTopics(el, data) {
  const topics = data.topics || [];
  const highlights = data.highlights || [];
  const parts = [];
  if (topics.length) {
    parts.push(`<div class="topic-grid">${topics.map((t) => `
      <span class="topic" title="первое упоминание ${ts(t.first)}">
        <b>${escapeHtml(t.term)}</b>
        <span class="n">×${t.mentions}</span>
        <span class="t">${ts(t.first)}</span>
      </span>`).join("")}</div>`);
  } else {
    parts.push(`<div class="muted">Устойчивых тем не нашлось — слишком короткий фрагмент.</div>`);
  }
  parts.push(`<div class="topic-head">Ключевые фрагменты</div>`);
  if (highlights.length) {
    for (const h of highlights) {
      parts.push(`
        <div class="qa">
          <div class="qa-head">
            <div class="qa-q">${ts(h.start)}</div>
            <div class="qa-meta">${escapeHtml((h.topics || []).join(", "))}</div>
          </div>
          <div class="qa-a">${escapeHtml(h.text)}</div>
        </div>`);
    }
  } else {
    parts.push(`<div class="muted">Фрагменты не выделены.</div>`);
  }
  el.innerHTML = parts.join("");
}

function ts(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = String(Math.floor(total / 3600)).padStart(2, "0");
  const m = String(Math.floor((total % 3600) / 60)).padStart(2, "0");
  const s = String(total % 60).padStart(2, "0");
  return `${h}:${m}:${s}`;
}

function escapeHtml(str) {
  return String(str).replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}

async function correct() {
  if (!currentJob) return;
  $("#btn-correct").disabled = true;
  try {
    await api(`/api/jobs/${currentJob}/correct`, { method: "POST", body: "{}" });
    currentResult = await followJob(currentJob, (j) => {
      $("#run-label").textContent = j.message;
      $("#run-fill").style.width = `${Math.round(j.progress * 100)}%`;
    });
    showResult(currentResult);
  } catch (err) {
    alert(`Коррекция не удалась: ${err.message}`);
  } finally {
    $("#btn-correct").disabled = false;
  }
}

async function reviewAnswers() {
  if (!currentJob || currentMode === "dialog") return;
  $("#btn-review").disabled = true;
  try {
    await api(`/api/jobs/${currentJob}/analyze`, { method: "POST", body: "{}" });
    currentResult = await followJob(currentJob, (j) => {
      $("#run-label").textContent = j.message;
      $("#run-fill").style.width = `${Math.round(j.progress * 100)}%`;
    });
    showResult(currentResult);
    $("#tabs").hidden = false;
    switchTab("review");
    setStep(5);
  } catch (err) {
    alert(`Разбор не удался: ${err.message}`);
  } finally {
    $("#btn-review").disabled = false;
  }
}

/* -------------------------------------------------------------------- misc */

function setStep(n) {
  $$(".step").forEach((b) => {
    const k = Number(b.dataset.step);
    b.classList.toggle("active", k === n);
    b.classList.toggle("done", k < n);
  });
}

function switchTab(name) {
  $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  ["raw", "fixed", "review", "topics"].forEach((k) => ($(`#view-${k}`).hidden = k !== name));
}

function setMode(mode) {
  currentMode = mode;
  $$(".mode").forEach((b) => {
    const on = b.dataset.mode === mode;
    b.classList.toggle("active", on);
    b.setAttribute("aria-checked", on ? "true" : "false");
  });
  $("#step5-label").textContent = mode === "dialog" ? "Темы" : "Разбор";
  $("#btn-review").hidden = mode === "dialog";
}

function bind() {
  $("#btn-install").onclick = installModel;
  $("#btn-start").onclick = startTranscription;
  $("#btn-browse").onclick = () => openBrowser($("#file-path").value.trim() || browsePath);
  $("#modal-close").onclick = () => ($("#modal").hidden = true);
  $("#modal-go").onclick = () => openBrowser($("#modal-path").value.trim());
  $("#btn-correct").onclick = correct;
  $("#btn-review").onclick = reviewAnswers;
  $("#btn-open").onclick = async () => {
    if (!currentJob) return;
    try { await api(`/api/jobs/${currentJob}/open`, { method: "POST", body: "{}" }); }
    catch (err) { alert(err.message); }
  };
  $$(".mode").forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));
  $$(".engine").forEach((b) => (b.onclick = () => {
    if (!b.disabled) setEngine(b.dataset.engine);
  }));
  $$("#tabs button").forEach((b) => (b.onclick = () => switchTab(b.dataset.tab)));
  $$(".step").forEach((b) => (b.onclick = () => {
    const map = { 1: "#card-model", 2: "#card-audio", 3: "#card-run", 4: "#card-result", 5: "#card-result" };
    const el = $(map[b.dataset.step]);
    if (el && !el.hidden) el.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") $("#modal").hidden = true;
  });
}

bind();
loadStatus().catch((err) => {
  $("#env").innerHTML = `<span class="pill err">${escapeHtml(err.message)}</span>`;
});
