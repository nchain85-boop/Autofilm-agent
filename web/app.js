// AutoFilm web UI: start a run, follow the crew live, browse every output.
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

let CONFIG = null;
let RUN = null;          // current run state
let RUN_ID = null;
let TAB = "film";
let LOG = [];
let source = null;
let clockTimer = null;
const cache = {};

// Static mode (GitHub Pages showcase): no server, files exported by `python -m autofilm export`.
const STATIC = !!window.AUTOFILM_STATIC;
const staticPath = (path) => path === "/api/config" ? "api/config.json" : path === "/api/runs" ? "api/runs.json"
  : path.startsWith("/api/runs/") ? `api/runs/${path.split("/")[3]}.json` : path.replace(/^\//, "");

async function api(path, opts) {
  if (STATIC && opts?.method === "POST") throw new Error("static showcase");
  const r = await fetch(STATIC ? staticPath(path) : path, opts);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}
const file = (p) => `${STATIC ? "" : "/"}runs/${RUN_ID}/${p}`;
async function data(name) {
  const key = `${RUN_ID}/${name}`;
  if (!cache[key]) cache[key] = await api(file(`data/${name}.json`)).catch(() => null);
  return cache[key];
}

// ------------------------------------------------------------------ setup
async function init() {
  CONFIG = await api("/api/config");
  renderCrew();
  renderPipeline();
  await refreshRuns();
  const f = $("#briefForm");
  const dur = f.elements.duration_s;
  const upd = () => ($("#durLabel").textContent = fmt(+dur.value));
  dur.addEventListener("input", upd); upd();
  f.addEventListener("submit", start);
  $("#tabs").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    TAB = b.dataset.tab;
    [...$("#tabs").children].forEach((x) => x.classList.toggle("on", x === b));
    renderPanel();
  });
  if (STATIC) {
    $("#goBtn").disabled = true;
    $("#goBtn").textContent = "Showcase of a finished run";
    f.querySelectorAll("input,select,textarea").forEach((x) => (x.disabled = true));
  }
  const hash = location.hash.slice(1) || (STATIC ? (await api("/api/runs"))[0]?.id : "");
  if (hash) open(hash);
}

function renderCrew() {
  const labels = { screenwriter: "Screenwriter", designer: "Casting & design", cinematographer: "Cinematographer",
    lighting: "Lighting", storyboard: "Storyboards", voice: "Voices", previs: "Previs", finisher: "Finisher", critic: "Critic" };
  $("#crew").innerHTML = Object.entries(CONFIG.roles).map(([r, m]) => {
    let p = m.provider, cls = p === "offline" ? "" : (p === "blender" ? "blender" : "real");
    if (r === "voice" && p === "offline") p = CONFIG.settings.tts_engine || "subtitles only";
    if (r === "previs" && p === "offline") p = "built-in renderer";
    return `<div class="crew-row"><span>${labels[r]}</span><span class="pill ${cls}">${esc(p)}</span></div>`;
  }).join("");
}

async function refreshRuns() {
  const runs = await api("/api/runs");
  $("#runs").innerHTML = runs.length ? runs.map((r) => `
    <button data-id="${r.id}" class="${r.id === RUN_ID ? "on" : ""}">${esc(r.idea)}
      <span class="meta">${r.status}${r.score != null ? ` · ${r.score}/100` : ""}${r.elapsed_s ? ` · ${fmt(r.elapsed_s)}` : ""}</span>
    </button>`).join("") : `<span class="hint">No runs yet.</span>`;
  $("#runs").onclick = (e) => { const b = e.target.closest("button"); if (b) open(b.dataset.id); };
}

// ------------------------------------------------------------------ runs
async function start(e) {
  e.preventDefault();
  const f = e.target;
  const brief = Object.fromEntries(new FormData(f));
  brief.duration_s = +brief.duration_s; brief.seed = +brief.seed;
  if (!brief.title) delete brief.title;
  $("#goBtn").disabled = true;
  const { id } = await api("/api/runs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(brief) });
  open(id);
}

async function open(id) {
  RUN_ID = id; location.hash = id; LOG = [];
  RUN = await api(`/api/runs/${id}`);
  const f = $("#briefForm");
  for (const [k, v] of Object.entries(RUN.brief || {})) if (f.elements[k] && v != null) f.elements[k].value = v;
  $("#durLabel").textContent = fmt(+f.elements.duration_s.value);
  renderPipeline(); renderPanel(); refreshRuns(); tickClock();
  if (source) source.close();
  if (STATIC) return;
  source = new EventSource(`/api/runs/${id}/events`);
  source.onmessage = (m) => onEvent(JSON.parse(m.data));
  source.addEventListener("end", () => { source.close(); $("#goBtn").disabled = false; tickClock(); refreshRuns(); });
}

let refreshPending = false;
async function onEvent(ev) {
  if (ev.type === "log") LOG.push(ev);
  if (ev.type === "progress" && RUN?.stages[ev.agent]) {
    RUN.stages[ev.agent].progress = ev.frac;
    const bar = $(`#st-${ev.agent} .bar`); if (bar) bar.style.width = `${ev.frac * 100}%`;
    return;
  }
  if (ev.type === "stage" || ev.type === "run" || ev.type === "review") {
    if (refreshPending) return;
    refreshPending = true;
    setTimeout(async () => {
      refreshPending = false;
      RUN = await api(`/api/runs/${RUN_ID}`);
      Object.keys(cache).forEach((k) => k.startsWith(RUN_ID) && k.includes("review") && delete cache[k]);
      renderPipeline();
      if (ev.type !== "stage" || ev.status === "done" || ev.status === "skipped") renderPanel();
      if (ev.type === "run") { tickClock(); refreshRuns(); }
    }, 250);
  }
  if (TAB === "log") renderPanel();
}

function tickClock() {
  clearInterval(clockTimer);
  const draw = () => {
    if (!RUN) return;
    const end = RUN.finished || Date.now() / 1000;
    const el = end - RUN.started;
    $("#clock").textContent = fmt(el);
    $("#budgetFill").style.width = `${Math.min(100, (el / CONFIG.budget_s) * 100)}%`;
    $("#budget").classList.toggle("over", el > CONFIG.budget_s);
  };
  draw();
  if (RUN && !RUN.finished && RUN.status !== "failed") clockTimer = setInterval(draw, 500);
}

function renderPipeline() {
  $("#pipeline").innerHTML = CONFIG.stages.map((s, i) => {
    const st = RUN?.stages?.[s.key] || { status: "pending" };
    if (s.key === "previs" && st.provider === "offline") st.provider = "built-in";
    const prov = st.provider ? `<span class="pill ${st.provider === "offline" ? "" : st.provider === "blender" ? "blender" : "real"} prov">${esc(st.provider)}</span>` : "";
    const time = st.elapsed_s != null ? `<span class="time">${st.elapsed_s.toFixed(1)}s</span>` : "";
    return `<div class="stage ${st.status}" id="st-${s.key}">
      <div class="num">${i + 1}</div>
      <div class="name">${esc(s.title)}</div>
      <div class="desc">${esc(s.desc)}</div>
      <div class="sum">${esc(st.summary || (st.status === "running" ? "working…" : ""))} ${time}</div>
      ${prov}<div class="bar" style="width:${st.status === "running" ? (st.progress || 0.05) * 100 : 0}%"></div>
    </div>`;
  }).join("");
}

// ------------------------------------------------------------------ panels
async function renderPanel() {
  const p = $("#panel");
  if (!RUN) return;
  const fn = PANELS[TAB];
  try { p.innerHTML = await fn(p) || ""; } catch (e) { p.innerHTML = `<div class="empty">Not ready yet.</div>`; console.warn(e); }
  if (TAB === "previs") mountViewer();
}

const waiting = (what) => `<div class="empty">${RUN.status === "failed" ? "The run failed: " + esc(RUN.error) : `Waiting for the ${what}…`}</div>`;

const PANELS = {
  async film() {
    const film = RUN.outputs.film_latest;
    if (!film) return waiting("finisher");
    const versions = Object.keys(RUN.outputs).filter((k) => /^film(_v\d+)?$/.test(k));
    return `<div class="film-wrap">
      ${versions.length > 1 ? `<div class="versions">${versions.map((k) => `<button onclick="document.querySelector('#film').src='${file(RUN.outputs[k].video)}'">${k === "film" ? "Version 1" : "Version " + k.split("_v")[1]}</button>`).join("")}</div>` : ""}
      <video id="film" controls preload="metadata" src="${file(film.video)}"></video>
      <p class="downloads"><a href="${file(film.video)}" download>Download film (v${film.version})</a>
      <a href="${file(film.srt)}" download>Subtitles (.srt)</a>
      ${RUN.outputs.previs ? `<a href="${file(RUN.outputs.previs.video)}" download>White-model previs</a>` : ""}
      <span class="hint">${film.duration_s}s · ${film.voice_lines} voiced lines · loudness ${film.audio?.rms_db} dBFS · made in ${RUN.elapsed_s ? fmt(RUN.elapsed_s) : "…"}</span></p>
    </div>`;
  },

  async review() {
    if (!RUN.reviews?.length) return waiting("critic");
    const vs = RUN.reviews;
    const sel = window.__rv ?? vs.length - 1;
    const r = vs[Math.min(sel, vs.length - 1)];
    const cls = r.overall >= 85 ? "good" : r.overall >= 70 ? "mid" : "low";
    const off = RUN.outputs.film_latest?.title_s || 0;
    window.__seek = (tc) => { const [m, s] = tc.split(":").map(Number); TAB = "film"; [...$("#tabs").children].forEach((x) => x.classList.toggle("on", x.dataset.tab === "film")); renderPanel().then(() => { const v = $("#film"); v.currentTime = m * 60 + s; v.play(); }); };
    window.__pickReview = (i) => { window.__rv = i; renderPanel(); };
    return `
      ${vs.length > 1 ? `<div class="versions">${vs.map((v, i) => `<button class="${i === sel ? "on" : ""}" onclick="__pickReview(${i})">Version ${v.version}: ${v.overall}</button>`).join("")}
        <span class="hint">The Director routed v1's notes back to the responsible agents and re-cut the film.</span></div>` : ""}
      <div class="review-top">
        <div class="score ${cls}">${r.overall}<small>/100</small></div>
        <div><p>${esc(r.summary)}</p>
          <div class="bars">${Object.entries(r.scores).map(([k, v]) => `<div class="b"><span>${k}</span><div class="track"><div class="fill" style="width:${v * 10}%"></div></div><span>${v}</span></div>`).join("")}</div>
          <p class="hint">Reviewer: ${esc(r.provider)}</p></div>
      </div>
      <h2>Notes (${r.notes.length})</h2>
      <div class="notes">${r.notes.map((n) => `<div class="note ${n.severity}">
        ${n.fix ? `<span class="pill fix">auto-fix: ${esc(n.fix)}</span>` : ""}
        ${n.timecode ? `<span class="tc" onclick="__seek('${n.timecode}')">${n.timecode}</span>` : ""}
        <b>${esc(n.category)}</b> · ${esc(n.note)}</div>`).join("") || "<p class='hint'>No notes.</p>"}</div>`;
  },

  async previs() {
    const pv = RUN.outputs.previs_v2 || RUN.outputs.previs;
    if (!pv) return waiting("previs");
    return `<div class="previs-grid">
      <div><h2>Rendered white model (${esc(pv.engine)})</h2><video controls preload="metadata" src="${file(pv.video)}"></video>
        <p class="hint">${pv.engine === "blender" ? "Rendered by Blender (Workbench). Editable .blend files are in previs/blender/." : "Rendered by the built-in white-model renderer. Install Blender and the same scenes render in Blender."}</p></div>
      <div><h2>Live 3D white model</h2><div id="viewer"></div>
        <p class="hint">Drag to orbit. Pick a shot and press play to fly its camera move.</p></div>
    </div>`;
  },

  async boards() {
    const b = await data("storyboards");
    if (!b) return waiting("storyboard artist");
    return `<div class="grid">${b.map((f) => `<div class="board"><a href="${file(f.image)}" target="_blank"><img loading="lazy" src="${file(f.image)}"></a>
      <div class="cap">${f.shot} · ${esc(f.provider)}</div></div>`).join("")}</div>`;
  },

  async shots() {
    const s = await data("shots");
    if (!s) return waiting("cinematographer");
    let last = "";
    return `<p class="hint">${esc(s.notes.join(" · "))}</p><table><tr><th>Shot</th><th>Time</th><th>Type</th><th>Lens</th><th>Move</th><th>Dur</th><th>Subject</th><th>Description</th></tr>
      ${s.shots.map((x) => { const row = (x.scene !== last ? `<tr class="scene-row"><td colspan="8">${x.scene}</td></tr>` : "") +
        `<tr><td>${x.id}</td><td>${fmt(x.start_s)}</td><td>${x.type}</td><td>${Math.round(x.lens_mm)}mm</td><td>${x.move}</td><td>${x.duration_s.toFixed(1)}s</td><td>${esc(x.subject.join(", "))}</td><td>${esc(x.description)}</td></tr>`;
        last = x.scene; return row; }).join("")}</table>`;
  },

  async script() {
    const s = await data("script");
    if (!s) return waiting("screenwriter");
    const d = await data("design");
    const names = Object.fromEntries((d?.characters || []).map((c) => [c.id, c.name]));
    return `<div class="screenplay"><h1>${esc(s.title)}</h1><p class="logline">${esc(s.logline)}</p>
      ${s.scenes.map((sc) => `<div class="heading">${sc.id}. ${esc(sc.heading)}</div>
        ${sc.action.map((a) => `<div class="action">${esc(a)}</div>`).join("")}
        ${sc.lines.map((l) => `<div class="who">${esc((names[l.character] || l.character).toUpperCase())}</div>
          <div class="paren">(${esc(l.emotion)})</div><div class="line">${esc(l.text)}</div>`).join("")}`).join("")}</div>`;
  },

  async design() {
    const d = await data("design");
    if (!d) return waiting("designer");
    return `<h2>Cast</h2><div class="chars">${d.characters.map((c) => `<div class="char">
        <h3><span class="swatch" style="background:${c.color}"></span>${esc(c.name)} <span class="pill">${c.role}</span></h3>
        <p>${esc(c.description)}</p><p class="hint">Wardrobe: ${esc(c.wardrobe)} · ${c.height} m · age ${c.age} · voice ${esc(c.voice)}</p></div>`).join("")}</div>
      <h2>Sets</h2><div class="chars">${d.locations.map((l) => `<div class="char"><h3>${esc(l.name)}</h3><p>${esc(l.description)}</p>
        <p class="hint">${l.props.length} props · <span class="swatch" style="background:${l.wall_color}"></span>walls <span class="swatch" style="background:${l.floor_color}"></span>floor</p></div>`).join("")}</div>
      <h2>Blocking</h2><table><tr><th>Scene</th><th>Set</th><th>Marks</th><th>180° line</th></tr>
      ${d.layouts.map((x) => `<tr><td>${x.scene}</td><td>${x.location}</td><td>${x.marks.map((m) => `${m.character} ${m.end ? "walks in" : "at mark"} (faces ${Math.round(m.facing)}°)`).join("<br>")}</td><td>${x.axis ? x.axis.join(" ↔ ") : "—"}</td></tr>`).join("")}</table>`;
  },

  async lighting() {
    const l = await data("lighting");
    if (!l) return waiting("lighting designer");
    return l.scenes.map((s) => `<div class="light">
      <div class="sky" style="background:linear-gradient(${s.sky_top},${s.sky_bottom})"><div class="key" style="background:${s.key_color};color:${s.key_color}"></div></div>
      <div><h3>${s.scene} · ${s.color_temp_k}K</h3><p>${esc(s.rationale)}</p>
      <p class="hint">key ${s.key_intensity} · fill ratio ${s.fill_ratio} · fog ${s.fog.toFixed(2)} · grade ${esc(JSON.stringify(s.grade))}</p></div></div>`).join("");
  },

  async prompts() {
    const p = await data("prompts");
    if (!p) return waiting("storyboard artist");
    return Object.entries(p).map(([id, x]) => `<div class="prompt"><b>${id} image</b> ${esc(x.image)}<br><b>${id} video</b> ${esc(x.video)}</div>`).join("");
  },

  async log() {
    const evs = LOG.length ? LOG : [];
    return `<div class="log">${evs.map((e) => `<div class="${e.level}">[${new Date(e.t * 1000).toLocaleTimeString()}] ${esc(e.agent)}: ${esc(e.msg)}</div>`).join("") || "No log messages yet."}</div>`;
  },
};

async function mountViewer() {
  const stage = await data("stage");
  if (!stage || !$("#viewer")) return;
  try {
    const { mountStage } = await import("./viewer.js");
    mountStage($("#viewer"), stage);
  } catch (e) {
    $("#viewer").innerHTML = `<div class="empty">The 3D viewer could not start (WebGL unavailable?).</div>`;
    console.warn(e);
  }
}

init();
