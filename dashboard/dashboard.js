/**
 * ADAGDS Dashboard — dashboard.js
 * Handles tabs, SSE live logs, resource display, config management, app gallery.
 */

const Dashboard = (() => {
  let _evtSource = null;
  let _generating = false;

  // ── Tab switching ──────────────────────────────────────────────────────
  function switchTab(name) {
    document.querySelectorAll(".tab-content").forEach(el => el.classList.remove("active"));
    document.querySelectorAll(".nav-item").forEach(el => el.classList.remove("active"));
    const tab = document.getElementById(`tab-${name}`);
    const nav = document.querySelector(`[data-tab="${name}"]`);
    if (tab) tab.classList.add("active");
    if (nav) nav.classList.add("active");

    const titles = {
      dashboard: ["Dashboard",       "System overview & controls"],
      configs:   ["Config Files",    "Manage your JSON configurations"],
      apps:      ["Generated Apps",  "Browse & launch deployed applications"],
      logs:      ["Live Logs",       "Real-time build pipeline output"],
    };
    document.getElementById("pageTitle").textContent = titles[name][0];
    document.getElementById("pageSub").textContent   = titles[name][1];

    if (name === "configs") loadConfigs();
    if (name === "apps")    loadApps();
  }

  // ── Resource display ───────────────────────────────────────────────────
  async function refreshResources() {
    try {
      const r   = await fetch("/api/resources");
      const res = await r.json();

      document.getElementById("cpu-val").textContent   = res.cpu_cores;
      document.getElementById("cpu-pct").textContent   = `${res.cpu_pct}% load`;
      document.getElementById("ram-val").textContent   = `${res.free_ram_gb}G`;
      document.getElementById("ram-total").textContent = `of ${res.total_ram_gb} GB total`;
      document.getElementById("d-cpu").textContent     = `${res.cpu_cores} cores`;
      document.getElementById("d-ram").textContent     = `${res.free_ram_gb} GB free`;
      document.getElementById("d-cpupct").textContent  = `${res.cpu_pct}%`;
      document.getElementById("d-gpu").textContent     = res.gpu_info === "none" ? "Not detected" : res.gpu_info;

      // predict workers (mirrors server logic)
      let w;
      if      (res.free_ram_gb < 0.5) w = 1;
      else if (res.free_ram_gb < 1.0) w = Math.min(2, res.cpu_cores);
      else if (res.free_ram_gb < 2.0) w = Math.min(4, res.cpu_cores);
      else if (res.cpu_pct > 80)      w = Math.max(1, Math.floor(res.cpu_cores / 2));
      else                            w = res.cpu_cores;
      document.getElementById("d-workers").textContent = `${w} parallel worker(s)`;

    } catch (e) {
      console.error("Resource fetch failed", e);
    }

    // config + app counts
    try {
      const cfgR = await fetch("/api/configs");
      const cfgD = await cfgR.json();
      document.getElementById("cfg-val").textContent = cfgD.configs.length;
    } catch {}
    try {
      const appR = await fetch("/api/apps");
      const appD = await appR.json();
      document.getElementById("apps-val").textContent = appD.apps.length;
    } catch {}
  }

  // ── SSE Live Logs ──────────────────────────────────────────────────────
  function initSSE() {
    if (_evtSource) { _evtSource.close(); }
    _evtSource = new EventSource("/api/logs/stream");

    _evtSource.onmessage = (e) => {
      const line = e.data;
      appendLog(line, document.getElementById("logWindow"));
      appendLog(line, document.getElementById("logPreview"), true);
    };

    _evtSource.onerror = () => {
      setTimeout(initSSE, 3000);
    };
  }

  function appendLog(line, container, trimOld = false) {
    if (!container) return;
    const div = document.createElement("div");
    div.className = "log-line " + classifyLog(line);
    div.textContent = line;
    container.appendChild(div);

    if (trimOld && container.children.length > 80) {
      container.removeChild(container.firstChild);
    }

    const autoScroll = document.getElementById("autoScroll");
    if (!autoScroll || autoScroll.checked) {
      container.scrollTop = container.scrollHeight;
    }
  }

  function classifyLog(line) {
    if (line.includes("✔") || line.includes("complete") || line.includes("success"))  return "success";
    if (line.includes("✘") || line.includes("ERROR") || line.includes("fail"))        return "error";
    if (line.includes("Decision") || line.includes("Adaptive") || line.includes("deciding")) return "decision";
    if (line.includes("→") || line.includes("Deployed") || line.includes("http"))    return "info";
    return "";
  }

  // ── Generate ───────────────────────────────────────────────────────────
  async function generate() {
    if (_generating) return;
    _generating = true;

    const btn     = document.getElementById("generateBtn");
    const btnIcon = document.getElementById("generateBtnIcon");
    const btnText = document.getElementById("generateBtnText");
    const dot     = document.getElementById("statusDot");
    const statusT = document.getElementById("statusText");

    btn.disabled      = true;
    btnIcon.textContent = "⏳";
    btnText.textContent = "Running…";
    dot.className     = "status-dot running";
    statusT.textContent = "Running";

    switchTab("logs");

    try {
      await fetch("/api/generate", { method: "POST" });
    } catch (e) {
      appendLog(`[ERROR] Failed to start generation: ${e}`, document.getElementById("logWindow"));
    }

    // poll until idle
    const poll = setInterval(async () => {
      try {
        const r = await fetch("/api/apps");
        const d = await r.json();
        document.getElementById("apps-val").textContent = d.apps.length;
      } catch {}
    }, 2000);

    // re-enable after reasonable max time
    setTimeout(() => {
      _generating          = false;
      btn.disabled         = false;
      btnIcon.textContent  = "▶";
      btnText.textContent  = "Generate Apps";
      dot.className        = "status-dot";
      statusT.textContent  = "Idle";
      clearInterval(poll);
      refreshResources();
    }, 60000);
  }

  // ── Config management ──────────────────────────────────────────────────
  async function loadConfigs() {
    const list = document.getElementById("configList");
    list.innerHTML = '<div class="empty-state">Loading…</div>';
    try {
      const r = await fetch("/api/configs");
      const d = await r.json();
      if (!d.configs.length) {
        list.innerHTML = '<div class="empty-state">No config files yet. Upload JSON files above.</div>';
        return;
      }
      list.innerHTML = "";
      for (const f of d.configs) {
        const row = document.createElement("div");
        row.className = "config-row";
        row.innerHTML = `
          <div>
            <div class="config-name">📄 ${f}</div>
            <div class="config-meta">JSON Configuration</div>
          </div>
          <button class="config-del" title="Delete" onclick="Dashboard.deleteConfig('${f}', this)">🗑</button>`;
        list.appendChild(row);
      }
    } catch {
      list.innerHTML = '<div class="empty-state">Failed to load configs.</div>';
    }
  }

  async function deleteConfig(filename, btn) {
    btn.textContent = "…";
    await fetch(`/api/configs/delete/${filename}`, { method: "DELETE" });
    loadConfigs();
    refreshResources();
  }

  async function handleFileUpload(files) {
    const status = document.getElementById("uploadStatus");
    if (!files.length) return;
    const fd = new FormData();
    for (const f of files) fd.append("configs", f);
    status.textContent = `Uploading ${files.length} file(s)…`;
    try {
      const r = await fetch("/api/configs/upload", { method: "POST", body: fd });
      const d = await r.json();
      status.textContent = `✔ Uploaded: ${d.saved.join(", ")}`;
      loadConfigs();
      refreshResources();
    } catch {
      status.textContent = "Upload failed.";
    }
  }

  // ── Apps gallery ───────────────────────────────────────────────────────
  async function loadApps() {
    const grid = document.getElementById("appsGrid");
    grid.innerHTML = '<div class="empty-state">Loading…</div>';
    try {
      const r = await fetch("/api/apps");
      const d = await r.json();
      if (!d.apps.length) {
        grid.innerHTML = '<div class="empty-state">No apps generated yet. Run the pipeline first.</div>';
        return;
      }
      grid.innerHTML = "";
      for (const app of d.apps) {
        const card = document.createElement("div");
        card.className = "app-card";
        card.innerHTML = `
          <div class="app-card-header" style="background:${app.theme}22">
            <span style="filter:drop-shadow(0 2px 8px ${app.theme}66)">${getEmoji(app.name)}</span>
          </div>
          <div class="app-card-body">
            <div class="app-card-name">${app.name}</div>
            <div class="app-card-title">${app.title || app.name}</div>
          </div>
          <div class="app-card-footer">
            <a class="app-link" href="${app.url}" target="_blank">Open App →</a>
          </div>`;
        grid.appendChild(card);
      }
    } catch {
      grid.innerHTML = '<div class="empty-state">Failed to load apps.</div>';
    }
  }

  const EMOJI_MAP = {
    QuranApp:'📖', SkyTracker:'✈️', MediSync:'🏥', CodeNest:'💻', EduLeap:'🎓',
    FinFlow:'💰', TravelMate:'🌍', FitPulse:'🏋️', ChefStudio:'👨‍🍳', SmartHome:'🏠',
    MusicBox:'🎵', EcoTrack:'🌱', TaskFlow:'📋', SnapLearn:'🗣️', ShopSmart:'🛍️',
  };
  function getEmoji(name) { return EMOJI_MAP[name] || "🚀"; }

  // ── Clear helpers ──────────────────────────────────────────────────────
  async function clearLogs() {
    await fetch("/api/logs/clear", { method: "POST" });
    document.getElementById("logWindow").innerHTML  = "";
    document.getElementById("logPreview").innerHTML = "";
  }

  async function clearOutput() {
    if (!confirm("Delete all generated apps?")) return;
    await fetch("/api/output/clear", { method: "POST" });
    loadApps();
    refreshResources();
  }

  // ── Drag-and-drop ──────────────────────────────────────────────────────
  function initDragDrop() {
    const zone = document.getElementById("uploadZone");
    if (!zone) return;
    zone.addEventListener("dragover", e => { e.preventDefault(); zone.classList.add("drag-over"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("drag-over"));
    zone.addEventListener("drop", e => {
      e.preventDefault();
      zone.classList.remove("drag-over");
      handleFileUpload(e.dataTransfer.files);
    });
    zone.addEventListener("click", () => document.getElementById("fileInput").click());

    // Quran upload zone drag-drop
    const qzone = document.getElementById("quranUploadZone");
    if (qzone) {
      qzone.addEventListener("dragover", e => { e.preventDefault(); qzone.classList.add("drag-over"); });
      qzone.addEventListener("dragleave", () => qzone.classList.remove("drag-over"));
      qzone.addEventListener("drop", e => {
        e.preventDefault(); qzone.classList.remove("drag-over");
        handleQuranUpload(e.dataTransfer.files);
      });
    }
  }

  // ── Nav clicks ─────────────────────────────────────────────────────────
  function initNav() {
    document.querySelectorAll(".nav-item").forEach(el => {
      el.addEventListener("click", e => {
        e.preventDefault();
        switchTab(el.dataset.tab);
      });
    });
  }

  // ── Init ───────────────────────────────────────────────────────────────
  function init() {
    initNav();
    initDragDrop();
    initSSE();
    refreshResources();
    setInterval(refreshResources, 10000);
  }

  document.addEventListener("DOMContentLoaded", init);


  // ── Quran JSON upload ──────────────────────────────────────────────────
  async function handleQuranUpload(files) {
    const status = document.getElementById("quranUploadStatus");
    if (!files || !files.length) return;
    const file = files[0];
    const sizeMB = (file.size / (1024 * 1024)).toFixed(1);
    status.style.color = "var(--accent)";
    status.textContent = `⟳ Uploading ${file.name} (${sizeMB} MB)…`;

    const fd = new FormData();
    fd.append("quran_json", file);
    try {
      const r = await fetch("/api/quran/upload", { method: "POST", body: fd });
      const d = await r.json();
      if (d.status === "ok") {
        status.style.color = "#4ade80";
        status.innerHTML =
          `✔ QuranReader generated (${d.size_mb} MB loaded) — ` +
          `<a href="${d.url}" target="_blank" style="color:#c9a84c">Open QuranReader →</a>`;
        loadApps();
      } else {
        status.style.color = "#f87171";
        status.textContent = "✘ Error: " + (d.error || "Unknown");
      }
    } catch(e) {
      status.style.color = "#f87171";
      status.textContent = "✘ Upload failed: " + e.message;
    }
  }

  return { switchTab, generate, loadConfigs, loadApps, deleteConfig, handleFileUpload, handleQuranUpload, clearLogs, clearOutput, refreshResources };
})();
