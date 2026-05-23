# -*- coding: utf-8 -*-
"""
ADAGDS - Master Server (Coordinator Node)
Handles resource analysis, job distribution, and live SSE logging.
"""
import os
import sys

# ── Force UTF-8 on Windows before ANY file I/O ──────────────────────────────
os.environ["PYTHONUTF8"] = "1"
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
import json
import time
import shutil
import logging
import threading
import queue
from datetime import datetime
from concurrent.futures import ProcessPoolExecutor, as_completed

import psutil
from flask import Flask, request, jsonify, send_from_directory, Response, stream_with_context

# ── path setup ──────────────────────────────────────────────────────────────
BASE_DIR   = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIGS    = os.path.join(BASE_DIR, "configs")
OUTPUT     = os.path.join(BASE_DIR, "output")
TEMPLATE   = os.path.join(BASE_DIR, "template")
DASHBOARD  = os.path.join(BASE_DIR, "dashboard")
LOGS_DIR   = os.path.join(BASE_DIR, "logs")
LOG_FILE   = os.path.join(LOGS_DIR, "build.log")

os.makedirs(CONFIGS,  exist_ok=True)
os.makedirs(OUTPUT,   exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)

# ── logging setup ───────────────────────────────────────────────────────────
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="%(message)s"
)

app = Flask(__name__, static_folder=None)

# SSE event queue (one per connected client stored in a list)
_sse_clients: list[queue.Queue] = []
_sse_lock = threading.Lock()

def log(msg: str):
    """Write to log file and push to all SSE clients."""
    ts  = datetime.now().strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    logging.info(line)
    print(line)
    with _sse_lock:
        for q in _sse_clients:
            try:
                q.put_nowait(line)
            except queue.Full:
                pass

# ── resource analysis ────────────────────────────────────────────────────────
def analyze_resources() -> dict:
    cpu_cores   = os.cpu_count() or 1
    vm          = psutil.virtual_memory()
    free_ram_gb = vm.available / (1024 ** 3)
    total_ram_gb= vm.total     / (1024 ** 3)
    cpu_pct     = psutil.cpu_percent(interval=0.5)

    # GPU detection (optional — graceful if not available)
    gpu_info = "none"
    try:
        import subprocess
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.free", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=3
        )
        if result.returncode == 0 and result.stdout.strip():
            gpu_info = result.stdout.strip().split("\n")[0]
    except Exception:
        pass

    return {
        "cpu_cores":    cpu_cores,
        "cpu_pct":      cpu_pct,
        "free_ram_gb":  round(free_ram_gb, 2),
        "total_ram_gb": round(total_ram_gb, 2),
        "gpu_info":     gpu_info,
    }

def decide_workers(res: dict, total_jobs: int) -> tuple[int, str]:
    """Adaptive workload decision: return (max_workers, reason)."""
    cores   = res["cpu_cores"]
    ram     = res["free_ram_gb"]
    cpu_pct = res["cpu_pct"]

    if ram < 0.5:
        workers = 1
        reason  = f"Critically low RAM ({ram:.2f} GB) — single worker mode"
    elif ram < 1.0:
        workers = min(2, cores)
        reason  = f"Low RAM ({ram:.2f} GB) — limiting to 2 workers"
    elif ram < 2.0:
        workers = min(4, cores)
        reason  = f"Moderate RAM ({ram:.2f} GB) — up to 4 workers"
    elif cpu_pct > 80:
        workers = max(1, cores // 2)
        reason  = f"High CPU usage ({cpu_pct:.0f}%) — halving worker count"
    else:
        workers = min(cores, total_jobs, 20)
        reason  = f"Resources healthy (RAM {ram:.2f} GB, CPU {cpu_pct:.0f}%) — full capacity"

    workers = max(1, workers)
    return workers, reason

# ── worker function (runs in separate process) ────────────────────────────
def generate_app(job: dict) -> dict:
    """
    Worker entry-point. Runs in an isolated OS process.
    Reads config, copies template, injects values, writes output.
    """
    import os, json, shutil, time, traceback, sys
    # Each subprocess on Windows needs its own UTF-8 override
    os.environ["PYTHONUTF8"] = "1"
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    config_path = job["config_path"]
    output_dir  = job["output_dir"]
    app_name    = job["app_name"]
    start       = time.time()

    try:
        # load config
        with open(config_path, encoding="utf-8") as f:
            cfg = json.load(f)

        # clean + create output dir
        if os.path.exists(output_dir):
            shutil.rmtree(output_dir)
        os.makedirs(output_dir)

        template_dir = job["template_dir"]

        # copy every template file, injecting placeholders
        replacements = {
            "{{APP_NAME}}":          cfg.get("app_name", app_name),
            "{{APP_TITLE}}":         cfg.get("title", app_name),
            "{{THEME_COLOR}}":       cfg.get("theme_color", "#4f46e5"),
            "{{BACKGROUND_COLOR}}":  cfg.get("background_color", "#ffffff"),
            "{{TEXT_COLOR}}":        cfg.get("text_color", "#111827"),
            "{{WELCOME_MESSAGE}}":   cfg.get("welcome_message", "Welcome!"),
            "{{AUTHOR}}":            cfg.get("author", "Unknown"),
            "{{DESCRIPTION}}":       cfg.get("description", "A generated application."),
            "{{FEATURES_JSON}}":     json.dumps(cfg.get("features", [])),
            "{{PRIMARY_FONT}}":      cfg.get("primary_font", "sans-serif"),
            "{{LOGO_EMOJI}}":        cfg.get("logo_emoji", "🚀"),
            "{{FOOTER_TEXT}}":       cfg.get("footer_text", f"© {cfg.get('author','ADAGDS')}"),
            "{{NAV_LINKS_JSON}}":    json.dumps(cfg.get("nav_links", [])),
            "{{ACCENT_COLOR}}":      cfg.get("accent_color", "#818cf8"),
        }

        for fname in ["index.html", "style.css", "app.js"]:
            src = os.path.join(template_dir, fname)
            dst = os.path.join(output_dir, fname)
            with open(src, "r", encoding="utf-8") as f:
                content = f.read()
            for k, v in replacements.items():
                content = content.replace(k, str(v))
            with open(dst, "w", encoding="utf-8") as f:
                f.write(content)

        # write standalone package-like meta file
        meta = {
            "app_name":  cfg.get("app_name", app_name),
            "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "config":    cfg,
            "entry":     "index.html",
        }
        with open(os.path.join(output_dir, "app.meta.json"), "w") as f:
            json.dump(meta, f, indent=2)

        elapsed = round(time.time() - start, 2)
        return {"status": "success", "app_name": app_name, "elapsed": elapsed}

    except Exception as e:
        return {
            "status":   "error",
            "app_name": app_name,
            "error":    str(e),
            "trace":    traceback.format_exc(),
        }

# ── Flask routes ─────────────────────────────────────────────────────────────

@app.route("/")
def dashboard():
    return send_from_directory(DASHBOARD, "index.html")

@app.route("/dashboard/<path:filename>")
def dashboard_static(filename):
    return send_from_directory(DASHBOARD, filename)

@app.route("/apps/<app_name>/")
@app.route("/apps/<app_name>/<path:filename>")
def serve_app(app_name, filename="index.html"):
    app_dir = os.path.join(OUTPUT, app_name)
    if not os.path.exists(app_dir):
        return f"App '{app_name}' not found", 404
    return send_from_directory(app_dir, filename)

@app.route("/api/resources")
def api_resources():
    return jsonify(analyze_resources())

@app.route("/api/configs", methods=["GET"])
def api_list_configs():
    files = [f for f in os.listdir(CONFIGS) if f.endswith(".json")]
    return jsonify({"configs": files})

@app.route("/api/configs/upload", methods=["POST"])
def api_upload_configs():
    saved = []
    for f in request.files.getlist("configs"):
        if f.filename.endswith(".json"):
            dest = os.path.join(CONFIGS, f.filename)
            f.save(dest)
            saved.append(f.filename)
    return jsonify({"saved": saved, "count": len(saved)})

@app.route("/api/configs/delete/<filename>", methods=["DELETE"])
def api_delete_config(filename):
    path = os.path.join(CONFIGS, filename)
    if os.path.exists(path):
        os.remove(path)
        return jsonify({"deleted": filename})
    return jsonify({"error": "not found"}), 404

@app.route("/api/apps", methods=["GET"])
def api_list_apps():
    apps = []
    for name in sorted(os.listdir(OUTPUT)):
        meta_path = os.path.join(OUTPUT, name, "app.meta.json")
        if os.path.isdir(os.path.join(OUTPUT, name)):
            meta = {}
            if os.path.exists(meta_path):
                with open(meta_path) as f:
                    meta = json.load(f)
            apps.append({
                "name":      name,
                "url":       f"/apps/{name}/",
                "generated": meta.get("generated", ""),
                "title":     meta.get("config", {}).get("title", name),
                "theme":     meta.get("config", {}).get("theme_color", "#4f46e5"),
            })
    return jsonify({"apps": apps})

@app.route("/api/generate", methods=["POST"])
def api_generate():
    """Main generation endpoint — runs in a background thread."""
    def run():
        log("=" * 55)
        log("ADAGDS Generation Pipeline Started")
        log("=" * 55)

        # 1. Resource analysis
        res = analyze_resources()
        log(f"System: {res['cpu_cores']} CPU cores | "
            f"{res['free_ram_gb']:.2f} GB RAM free / {res['total_ram_gb']:.1f} GB total | "
            f"CPU load: {res['cpu_pct']:.0f}%")
        if res["gpu_info"] != "none":
            log(f"GPU detected: {res['gpu_info']}")

        # 2. Discover configs
        config_files = sorted([f for f in os.listdir(CONFIGS) if f.endswith(".json")])
        if not config_files:
            log("ERROR: No JSON config files found in /configs. Upload some first.")
            return
        log(f"Config files found: {len(config_files)} — {', '.join(config_files)}")

        # 3. Adaptive decision
        max_workers, reason = decide_workers(res, len(config_files))
        log(f"Adaptive Decision Engine: {reason}")
        log(f"Decision: generating {len(config_files)} app(s) with {max_workers} parallel worker(s)")

        # 4. Build job list
        jobs = []
        for cf in config_files:
            app_name = cf.replace(".json", "")
            jobs.append({
                "config_path":  os.path.join(CONFIGS, cf),
                "output_dir":   os.path.join(OUTPUT, app_name),
                "template_dir": TEMPLATE,
                "app_name":     app_name,
            })

        # 5. Parallel execution with fault tolerance
        results   = []
        succeeded = 0
        failed    = 0
        t_start   = time.time()

        with ProcessPoolExecutor(max_workers=max_workers) as executor:
            future_map = {executor.submit(generate_app, job): job for job in jobs}
            for future in as_completed(future_map):
                job = future_map[future]
                try:
                    result = future.result()
                except Exception as exc:
                    result = {"status": "error", "app_name": job["app_name"], "error": str(exc)}

                if result["status"] == "success":
                    log(f"✔ Built: {result['app_name']} in {result['elapsed']}s  "
                        f"→ http://localhost:5000/apps/{result['app_name']}/")
                    succeeded += 1
                else:
                    log(f"✘ Failed: {result['app_name']} — {result.get('error','unknown error')}")
                    log(f"  Retrying {result['app_name']} …")
                    # retry once
                    retry_result = generate_app(job)
                    if retry_result["status"] == "success":
                        log(f"✔ Retry OK: {result['app_name']}")
                        succeeded += 1
                    else:
                        log(f"✘ Retry failed: {result['app_name']} — skipping")
                        failed += 1
                results.append(result)

        elapsed = round(time.time() - t_start, 2)
        log("-" * 55)
        log(f"Pipeline complete in {elapsed}s — "
            f"{succeeded} succeeded, {failed} failed")
        log("Deployed apps:")
        for r in results:
            if r["status"] == "success":
                log(f"  → http://localhost:5000/apps/{r['app_name']}/")
        log("=" * 55)

    threading.Thread(target=run, daemon=True).start()
    return jsonify({"status": "started"})

@app.route("/api/logs/stream")
def log_stream():
    """Server-Sent Events endpoint for live log streaming."""
    q: queue.Queue = queue.Queue(maxsize=200)
    with _sse_lock:
        _sse_clients.append(q)

    def gen():
        try:
            # send recent log lines from file first
            if os.path.exists(LOG_FILE):
                with open(LOG_FILE) as f:
                    lines = f.readlines()[-40:]
                for line in lines:
                    yield f"data: {line.rstrip()}\n\n"
            while True:
                try:
                    msg = q.get(timeout=25)
                    yield f"data: {msg}\n\n"
                except queue.Empty:
                    yield ": ping\n\n"
        finally:
            with _sse_lock:
                try:
                    _sse_clients.remove(q)
                except ValueError:
                    pass

    return Response(
        stream_with_context(gen()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control":  "no-cache",
            "X-Accel-Buffering": "no",
        }
    )

@app.route("/api/logs/clear", methods=["POST"])
def clear_logs():
    open(LOG_FILE, "w").close()
    return jsonify({"cleared": True})

@app.route("/api/output/clear", methods=["POST"])
def clear_output():
    if os.path.exists(OUTPUT):
        shutil.rmtree(OUTPUT)
    os.makedirs(OUTPUT)
    return jsonify({"cleared": True})

@app.route("/api/quran/upload", methods=["POST"])
def api_quran_upload():
    """
    Accept the teacher's 22MB Quran JSON file, save it into output/QuranReader/,
    and write the self-contained reader HTML that loads it locally.
    """
    f = request.files.get("quran_json")
    if not f:
        return jsonify({"error": "No file received"}), 400

    app_dir = os.path.join(OUTPUT, "QuranReader")
    os.makedirs(app_dir, exist_ok=True)

    # Save the raw JSON data file
    data_path = os.path.join(app_dir, "quran_data.json")
    f.save(data_path)
    size_mb = round(os.path.getsize(data_path) / (1024 * 1024), 1)
    log(f"Quran JSON saved: {size_mb} MB → output/QuranReader/quran_data.json")

    # Write the reader HTML (loads quran_data.json from same folder via fetch)
    reader_html = r"""<!DOCTYPE html>
<html lang="ur" dir="rtl">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>القرآن الكريم — Quran Reader</title>
<link href="https://fonts.googleapis.com/css2?family=Amiri+Quran&family=Amiri:wght@400;700&family=Noto+Nastaliq+Urdu:wght@400;600&family=Cinzel:wght@400;600&display=swap" rel="stylesheet">
<style>
:root{--bg:#0d1a0f;--bg2:#111f13;--bg3:#162019;--panel:#0a1a0c;--border:#2a4a2e;--gold:#c9a84c;--gold2:#e8c96a;--gold-dim:#7a6030;--green:#2d6a35;--green2:#3d8a46;--text:#e8dfc8;--text2:#b0a888;--text3:#7a7060;--arabic:#f0e6c8;--ayah-bg:#0f1e11;--ayah-brd:#1e3a22;--hover:#152019;--active:#1a2e1e;}
*{margin:0;padding:0;box-sizing:border-box;}
body{background:var(--bg);color:var(--text);font-family:'Amiri',serif;height:100vh;overflow:hidden;display:flex;flex-direction:column;}
#topbar{background:linear-gradient(135deg,#091209,#0f2012,#091209);border-bottom:1px solid var(--border);padding:0 20px;height:60px;display:flex;align-items:center;gap:16px;flex-shrink:0;position:relative;z-index:100;}
#topbar::after{content:'';position:absolute;bottom:0;left:0;right:0;height:1px;background:linear-gradient(90deg,transparent,var(--gold),transparent);}
.logo{font-family:'Cinzel',serif;color:var(--gold);font-size:18px;letter-spacing:2px;white-space:nowrap;direction:ltr;}
.logo span{color:var(--gold2);}
.back-link{font-family:'Cinzel',serif;font-size:12px;color:var(--text3);text-decoration:none;letter-spacing:1px;direction:ltr;border:1px solid var(--border);padding:6px 12px;border-radius:6px;transition:all .2s;}
.back-link:hover{color:var(--gold);border-color:var(--gold-dim);}
#searchBox{flex:1;max-width:400px;background:var(--bg3);border:1px solid var(--border);border-radius:24px;padding:8px 18px;color:var(--text);font-family:'Amiri',serif;font-size:15px;outline:none;direction:rtl;transition:border-color .2s;}
#searchBox::placeholder{color:var(--text3);}
#searchBox:focus{border-color:var(--gold-dim);}
#searchCount{color:var(--gold-dim);font-size:13px;white-space:nowrap;direction:ltr;}
.top-btn{background:var(--bg3);border:1px solid var(--border);color:var(--text2);padding:7px 14px;border-radius:6px;cursor:pointer;font-size:13px;direction:ltr;white-space:nowrap;transition:all .2s;}
.top-btn:hover{border-color:var(--gold-dim);color:var(--gold);}
.top-btn.active{background:var(--green);border-color:var(--green2);color:#fff;}
#loadingScreen{position:fixed;inset:0;background:var(--bg);display:flex;align-items:center;justify-content:center;z-index:9999;flex-direction:column;gap:20px;}
.load-box{background:var(--bg2);border:1px solid var(--border);border-radius:16px;padding:48px 56px;text-align:center;max-width:420px;position:relative;overflow:hidden;}
.load-box::before{content:'';position:absolute;top:0;left:0;right:0;height:2px;background:linear-gradient(90deg,transparent,var(--gold),transparent);}
.load-arabic{font-family:'Amiri Quran','Amiri',serif;font-size:36px;color:var(--gold);margin-bottom:8px;}
.load-title{font-family:'Cinzel',serif;font-size:18px;color:var(--text2);letter-spacing:3px;direction:ltr;margin-bottom:24px;}
.load-msg{color:var(--text3);font-size:14px;direction:ltr;margin-bottom:16px;}
#progBar{width:100%;height:4px;background:var(--border);border-radius:2px;overflow:hidden;}
#progFill{height:100%;background:linear-gradient(90deg,var(--green),var(--gold));width:0%;transition:width .4s;}
#main{display:none;flex:1;overflow:hidden;flex-direction:row-reverse;}
#sidebar{width:260px;flex-shrink:0;background:var(--panel);border-left:1px solid var(--border);display:flex;flex-direction:column;overflow:hidden;}
.sidebar-header{padding:14px 16px 10px;border-bottom:1px solid var(--border);display:flex;gap:6px;}
.tab-btn{flex:1;background:transparent;border:1px solid var(--border);color:var(--text2);padding:6px;border-radius:5px;cursor:pointer;font-size:12px;direction:ltr;transition:all .2s;}
.tab-btn.active{background:var(--green);border-color:var(--green2);color:#fff;}
#surahFilter{margin:10px 12px 8px;background:var(--bg3);border:1px solid var(--border);border-radius:6px;padding:7px 12px;color:var(--text);font-size:13px;direction:rtl;outline:none;font-family:'Amiri',serif;width:calc(100% - 24px);}
#surahFilter::placeholder{color:var(--text3);}
#navList{flex:1;overflow-y:auto;padding:4px 0;}
#navList::-webkit-scrollbar{width:4px;}
#navList::-webkit-scrollbar-thumb{background:var(--border);border-radius:2px;}
.nav-item{display:flex;align-items:center;padding:10px 16px;cursor:pointer;border-bottom:1px solid rgba(42,74,46,.3);transition:background .15s;gap:10px;direction:rtl;}
.nav-item:hover{background:var(--hover);}
.nav-item.active{background:var(--active);border-right:2px solid var(--gold);}
.nav-num{font-size:11px;color:var(--gold-dim);font-family:'Cinzel',serif;min-width:24px;text-align:center;direction:ltr;}
.nav-arabic{font-family:'Amiri',serif;font-size:17px;color:var(--arabic);flex:1;}
.nav-english{font-size:11px;color:var(--text3);direction:ltr;}
.nav-count{font-size:10px;color:var(--text3);direction:ltr;background:var(--bg3);padding:2px 6px;border-radius:10px;}
#content{flex:1;overflow:hidden;display:flex;flex-direction:column;}
#surahHeader{background:linear-gradient(135deg,#091209,#0f2012);border-bottom:1px solid var(--border);padding:16px 32px;text-align:center;flex-shrink:0;position:relative;}
#surahHeader::after{content:'';position:absolute;bottom:0;left:10%;right:10%;height:1px;background:linear-gradient(90deg,transparent,var(--gold-dim),transparent);}
#surahHeaderArabic{font-family:'Amiri Quran','Amiri',serif;font-size:28px;color:var(--gold);direction:rtl;}
#surahHeaderInfo{font-size:13px;color:var(--text3);direction:ltr;margin-top:4px;font-family:'Cinzel',serif;letter-spacing:1px;}
#bismillah{text-align:center;font-family:'Amiri Quran','Amiri',serif;font-size:32px;color:var(--gold2);padding:20px;direction:rtl;border-bottom:1px solid var(--ayah-brd);flex-shrink:0;}
#scrollContainer{flex:1;overflow-y:auto;padding:0;}
#scrollContainer::-webkit-scrollbar{width:6px;}
#scrollContainer::-webkit-scrollbar-thumb{background:var(--border);border-radius:3px;}
#virtualSpacer{position:relative;}
#virtualItems{position:absolute;left:0;right:0;}
.ayah-card{padding:22px 32px;border-bottom:1px solid var(--ayah-brd);background:var(--ayah-bg);transition:background .15s;direction:rtl;}
.ayah-card:hover{background:var(--hover);}
.ayah-num-badge{display:inline-flex;align-items:center;justify-content:center;width:36px;height:36px;border:1px solid var(--gold-dim);border-radius:50%;font-size:12px;color:var(--gold-dim);font-family:'Cinzel',serif;float:left;margin:6px 0 0 0;direction:ltr;}
.ayah-arabic{font-family:'Amiri Quran','Amiri',serif;font-size:26px;line-height:2;color:var(--arabic);text-align:right;margin-bottom:12px;padding-bottom:12px;border-bottom:1px solid rgba(42,74,46,.4);direction:rtl;}
.ayah-translation{font-family:'Noto Nastaliq Urdu','Amiri',serif;font-size:16px;line-height:2;color:var(--text2);direction:rtl;margin-bottom:8px;}
.ayah-meta{display:flex;gap:12px;margin-top:8px;flex-direction:row-reverse;}
.meta-tag{font-size:11px;color:var(--text3);background:var(--bg3);padding:3px 9px;border-radius:10px;direction:ltr;}
.expand-btn{background:none;border:1px solid var(--border);color:var(--text3);padding:4px 12px;border-radius:5px;cursor:pointer;font-size:11px;margin-top:8px;transition:all .2s;direction:ltr;}
.expand-btn:hover{border-color:var(--gold-dim);color:var(--gold-dim);}
.tafseer-block{display:none;margin-top:14px;padding:14px 16px;background:#0a150b;border-radius:6px;border-right:2px solid var(--green);direction:rtl;}
.tafseer-block.open{display:block;}
.tafseer-text{font-size:14px;line-height:2.1;color:var(--text2);font-family:'Noto Nastaliq Urdu','Amiri',serif;direction:rtl;}
.words-block{display:none;margin-top:10px;padding:10px 14px;background:#0a1a0b;border-radius:6px;direction:rtl;}
.words-block.open{display:block;}
.words-text{font-size:13px;color:var(--text3);line-height:2;direction:rtl;font-family:'Amiri',serif;}
#searchResults{display:none;flex:1;overflow-y:auto;padding:16px;}
#searchResults::-webkit-scrollbar{width:6px;}
#searchResults::-webkit-scrollbar-thumb{background:var(--border);border-radius:3px;}
.search-result-item{background:var(--ayah-bg);border:1px solid var(--ayah-brd);border-radius:8px;padding:16px 20px;margin-bottom:10px;cursor:pointer;transition:all .2s;direction:rtl;}
.search-result-item:hover{border-color:var(--green);background:var(--hover);}
.result-ref{font-size:12px;color:var(--gold-dim);margin-bottom:6px;direction:ltr;font-family:'Cinzel',serif;}
.result-arabic{font-family:'Amiri Quran','Amiri',serif;font-size:20px;color:var(--arabic);line-height:2;margin-bottom:6px;}
.result-translation{font-size:14px;color:var(--text2);line-height:1.8;font-family:'Noto Nastaliq Urdu','Amiri',serif;}
mark{background:rgba(201,168,76,.25);color:var(--gold2);border-radius:2px;padding:0 2px;}
#statsBar{background:var(--bg3);border-top:1px solid var(--border);padding:6px 24px;display:flex;gap:24px;font-size:12px;color:var(--text3);direction:ltr;flex-shrink:0;}
.stat{display:flex;gap:6px;}
.stat b{color:var(--gold-dim);}
*{scrollbar-width:thin;scrollbar-color:var(--border) transparent;}
</style>
</head>
<body>
<div id="loadingScreen">
  <div class="load-box">
    <div class="load-arabic">القرآن الكريم</div>
    <div class="load-title">QURAN READER</div>
    <div class="load-msg" id="loadMsg">Loading Quran data from server...</div>
    <div id="progBar"><div id="progFill"></div></div>
  </div>
</div>
<div id="topbar" style="display:none">
  <div class="logo">AL-<span>QURAN</span></div>
  <a class="back-link" href="/">← Dashboard</a>
  <input type="text" id="searchBox" placeholder="ابحث في القرآن — Arabic, Urdu, English...">
  <div id="searchCount"></div>
  <button class="top-btn" id="btnTafseer" onclick="toggleGlobal('tafseer')">📖 Tafseer</button>
  <button class="top-btn" id="btnWords"   onclick="toggleGlobal('words')">🔤 Words</button>
</div>
<div id="main">
  <div id="sidebar">
    <div class="sidebar-header">
      <button class="tab-btn active" id="tabSurah" onclick="switchTab('surah')">Surah</button>
      <button class="tab-btn"        id="tabParah" onclick="switchTab('parah')">Parah</button>
    </div>
    <input type="text" id="surahFilter" placeholder="ابحث عن سورة...">
    <div id="navList"></div>
  </div>
  <div id="content">
    <div id="surahHeader">
      <div id="surahHeaderArabic"></div>
      <div id="surahHeaderInfo"></div>
    </div>
    <div id="bismillah" style="display:none">بِسْمِ اللّٰهِ الرَّحْمٰنِ الرَّحِيْمِ</div>
    <div id="scrollContainer"><div id="virtualSpacer"><div id="virtualItems"></div></div></div>
    <div id="searchResults"></div>
    <div id="statsBar">
      <div class="stat">Surah: <b id="statSurah">—</b></div>
      <div class="stat">Parah: <b id="statParah">—</b></div>
      <div class="stat">Ayah: <b id="statAyah">—</b></div>
      <div class="stat">Total: <b id="statTotal">—</b></div>
    </div>
  </div>
</div>
<script>
let allAyahs=[],surahMap={},parahMap={},surahList=[],parahList=[];
let currentAyahs=[],currentTab='surah',currentSurah=1,currentParah=1;
let globalTafseer=false,globalWords=false,searchActive=false;
const ITEM_HEIGHT=200,BUFFER=5;
let itemHeights=[],itemOffsets=[],totalHeight=0,renderedStart=-1,renderedEnd=-1,renderTimeout=null;

async function boot(){
  const fill=document.getElementById('progFill');
  const msg=document.getElementById('loadMsg');
  try{
    msg.textContent='Fetching Quran data...';fill.style.width='20%';
    const r=await fetch('quran_data.json');
    if(!r.ok)throw new Error('quran_data.json not found');
    msg.textContent='Downloading...';fill.style.width='50%';
    const data=await r.json();
    msg.textContent='Building index...';fill.style.width='80%';
    buildIndex(data);
    fill.style.width='100%';
    setTimeout(()=>{
      document.getElementById('loadingScreen').style.display='none';
      document.getElementById('topbar').style.display='flex';
      document.getElementById('main').style.display='flex';
      buildNav();loadSurah(1);
    },300);
  }catch(e){
    msg.textContent='Error: '+e.message;
    msg.style.color='#f87171';
  }
}

function buildIndex(data){
  allAyahs=data;surahMap={};parahMap={};
  data.forEach(a=>{
    if(!surahMap[a.SurahNumber])surahMap[a.SurahNumber]=[];
    if(!parahMap[a.ParahNumber])parahMap[a.ParahNumber]=[];
    surahMap[a.SurahNumber].push(a);
    parahMap[a.ParahNumber].push(a);
  });
  surahList=Object.keys(surahMap).map(n=>({num:+n,name:surahMap[n][0].SurahName,english:surahMap[n][0].SurahNameEnglish,count:surahMap[n].length})).sort((a,b)=>a.num-b.num);
  parahList=Object.keys(parahMap).map(n=>({num:+n,count:parahMap[n].length})).sort((a,b)=>a.num-b.num);
  document.getElementById('statTotal').textContent=data.length.toLocaleString();
}

function buildNav(){switchTab(currentTab);}

function switchTab(tab){
  currentTab=tab;
  document.getElementById('tabSurah').classList.toggle('active',tab==='surah');
  document.getElementById('tabParah').classList.toggle('active',tab==='parah');
  renderNav('');
}

document.getElementById('surahFilter').addEventListener('input',function(){renderNav(this.value.trim());});

function renderNav(filter){
  const list=document.getElementById('navList');list.innerHTML='';
  const fl=filter.toLowerCase();
  if(currentTab==='surah'){
    surahList.filter(s=>!fl||s.english.toLowerCase().includes(fl)||s.name.includes(filter)||String(s.num).includes(fl)).forEach(s=>{
      const d=document.createElement('div');d.className='nav-item'+(s.num===currentSurah?' active':'');
      d.innerHTML=`<span class="nav-num">${s.num}</span><span class="nav-arabic">${s.name}</span><span class="nav-english">${s.english}</span><span class="nav-count">${s.count}</span>`;
      d.onclick=()=>loadSurah(s.num);list.appendChild(d);
    });
  }else{
    parahList.forEach(p=>{
      const d=document.createElement('div');d.className='nav-item'+(p.num===currentParah?' active':'');
      d.innerHTML=`<span class="nav-num">${p.num}</span><span class="nav-arabic">پارہ ${p.num}</span><span class="nav-english">Juz ${p.num}</span><span class="nav-count">${p.count}</span>`;
      d.onclick=()=>loadParah(p.num);list.appendChild(d);
    });
  }
}

function loadSurah(num){
  currentSurah=num;exitSearch();
  currentAyahs=surahMap[num]||[];
  const s=surahList.find(x=>x.num===num);
  document.getElementById('surahHeaderArabic').textContent=s?s.name:'';
  document.getElementById('surahHeaderInfo').textContent=s?`Surah ${s.num}  •  ${s.english}  •  ${s.count} Ayahs`:'';
  document.getElementById('bismillah').style.display=(num!==9)?'block':'none';
  document.getElementById('statSurah').textContent=s?`${s.num} — ${s.english}`:num;
  document.getElementById('statParah').textContent=currentAyahs[0]?.ParahNumber||'—';
  renderNav('');initVirtualScroll(currentAyahs);
}

function loadParah(num){
  currentParah=num;exitSearch();
  currentAyahs=parahMap[num]||[];
  document.getElementById('surahHeaderArabic').textContent=`پارہ ${num}`;
  document.getElementById('surahHeaderInfo').textContent=`Parah / Juz ${num}  •  ${currentAyahs.length} Ayahs`;
  document.getElementById('bismillah').style.display='none';
  document.getElementById('statParah').textContent=num;
  renderNav('');initVirtualScroll(currentAyahs);
}

function initVirtualScroll(ayahs){
  const sc=document.getElementById('scrollContainer');sc.scrollTop=0;
  itemHeights=new Array(ayahs.length).fill(ITEM_HEIGHT);
  rebuildOffsets();renderedStart=-1;renderedEnd=-1;renderVisible();
}

function rebuildOffsets(){
  itemOffsets=[];let o=0;
  for(let i=0;i<currentAyahs.length;i++){itemOffsets.push(o);o+=itemHeights[i];}
  totalHeight=o;document.getElementById('virtualSpacer').style.height=totalHeight+'px';
}

function renderVisible(){
  const sc=document.getElementById('scrollContainer');
  const top=sc.scrollTop,bottom=top+sc.clientHeight;
  let lo=0,hi=currentAyahs.length-1,start=0;
  while(lo<=hi){const mid=(lo+hi)>>1;if(itemOffsets[mid]<top){start=mid;lo=mid+1;}else hi=mid-1;}
  start=Math.max(0,start-BUFFER);
  let end=start;while(end<currentAyahs.length&&itemOffsets[end]<bottom)end++;
  end=Math.min(currentAyahs.length-1,end+BUFFER);
  if(start===renderedStart&&end===renderedEnd)return;
  renderedStart=start;renderedEnd=end;
  const c=document.getElementById('virtualItems');c.style.top=itemOffsets[start]+'px';c.innerHTML='';
  let vis=null;
  for(let i=start;i<=end;i++){c.appendChild(buildCard(currentAyahs[i],i));if(itemOffsets[i]<=top+sc.clientHeight/2)vis=currentAyahs[i];}
  if(vis){document.getElementById('statAyah').textContent=vis.AyahNumber;document.getElementById('statSurah').textContent=`${vis.SurahNumber} — ${vis.SurahNameEnglish}`;document.getElementById('statParah').textContent=vis.ParahNumber;}
  requestAnimationFrame(()=>{
    const cards=c.querySelectorAll('.ayah-card');let changed=false;
    cards.forEach((card,idx)=>{const ri=start+idx;const h=card.offsetHeight;if(Math.abs(itemHeights[ri]-h)>5){itemHeights[ri]=h;changed=true;}});
    if(changed)rebuildOffsets();
  });
}

document.getElementById('scrollContainer').addEventListener('scroll',()=>{
  if(renderTimeout)cancelAnimationFrame(renderTimeout);
  renderTimeout=requestAnimationFrame(renderVisible);
});

function buildCard(a,idx){
  const d=document.createElement('div');d.className='ayah-card';d.dataset.idx=idx;
  const hasTaf=a.Tafseer&&a.Tafseer.trim();const hasW=a.Words&&a.Words.trim();
  d.innerHTML=`<span class="ayah-num-badge">${a.AyahNumber}</span>
<div class="ayah-arabic">${a.AyahTextMuhammadi||a.AyahTextQalam||''}</div>
<div class="ayah-translation">${a.Translation||''}</div>
<div class="ayah-meta"><span class="meta-tag">S:${a.SurahNumber}</span><span class="meta-tag">A:${a.AyahNumber}</span><span class="meta-tag">P:${a.ParahNumber}</span>${a.Sajda?'<span class="meta-tag" style="color:var(--gold)">۩ Sajda</span>':''}</div>
<div style="display:flex;gap:8px;margin-top:10px;flex-direction:row-reverse">${hasTaf?`<button class="expand-btn" onclick="toggleBlock(this,'tf-${idx}')">📖 Tafseer</button>`:''}${hasW?`<button class="expand-btn" onclick="toggleBlock(this,'wd-${idx}')">🔤 Words</button>`:''}</div>
${hasTaf?`<div class="tafseer-block${globalTafseer?' open':''}" id="tf-${idx}"><div class="tafseer-text">${a.Tafseer}</div></div>`:''}
${hasW?`<div class="words-block${globalWords?' open':''}" id="wd-${idx}"><div class="words-text">${a.Words}</div></div>`:''}`;
  return d;
}

function toggleBlock(btn,id){
  const card=btn.closest('.ayah-card');const block=card.querySelector('#'+id);if(!block)return;
  block.classList.toggle('open');
  setTimeout(()=>{const ri=+card.dataset.idx;itemHeights[ri]=card.offsetHeight;rebuildOffsets();},50);
}

function toggleGlobal(type){
  if(type==='tafseer'){globalTafseer=!globalTafseer;document.getElementById('btnTafseer').classList.toggle('active',globalTafseer);}
  else{globalWords=!globalWords;document.getElementById('btnWords').classList.toggle('active',globalWords);}
  renderedStart=-1;renderedEnd=-1;renderVisible();
}

let searchDebounce=null;
document.getElementById('searchBox').addEventListener('input',function(){
  clearTimeout(searchDebounce);const q=this.value.trim();
  if(!q){exitSearch();return;}
  searchDebounce=setTimeout(()=>doSearch(q),350);
});

function doSearch(q){
  searchActive=true;
  document.getElementById('scrollContainer').style.display='none';
  document.getElementById('bismillah').style.display='none';
  document.getElementById('searchResults').style.display='block';
  const ql=q.toLowerCase();
  const results=allAyahs.filter(a=>(a.AyahTextMuhammadi&&a.AyahTextMuhammadi.includes(q))||(a.Translation&&a.Translation.includes(q))||(a.Tafseer&&a.Tafseer.includes(q))||(a.SurahNameEnglish&&a.SurahNameEnglish.toLowerCase().includes(ql))||(a.Words&&a.Words.includes(q))).slice(0,200);
  document.getElementById('searchCount').textContent=results.length?`${results.length} results`:'No results';
  const c=document.getElementById('searchResults');
  if(!results.length){c.innerHTML=`<div style="text-align:center;color:var(--text3);padding:40px;direction:ltr">No results for "${q}"</div>`;return;}
  c.innerHTML=results.map(a=>`<div class="search-result-item" onclick="jumpTo(${a.SurahNumber},${a.Id})"><div class="result-ref">Surah ${a.SurahNumber} — ${a.SurahNameEnglish} | Ayah ${a.AyahNumber}</div><div class="result-arabic">${hl(a.AyahTextMuhammadi||'',q)}</div><div class="result-translation">${hl(a.Translation||'',q)}</div></div>`).join('');
}

function hl(t,q){if(!q||!t)return t;const s=q.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');return t.replace(new RegExp(`(${s})`,'gi'),'<mark>$1</mark>');}

function exitSearch(){
  searchActive=false;
  document.getElementById('searchResults').style.display='none';
  document.getElementById('scrollContainer').style.display='block';
  document.getElementById('searchCount').textContent='';
}

function jumpTo(sNum,ayahId){
  document.getElementById('searchBox').value='';exitSearch();loadSurah(sNum);
  setTimeout(()=>{const idx=currentAyahs.findIndex(a=>a.Id===ayahId);if(idx>=0){document.getElementById('scrollContainer').scrollTop=itemOffsets[idx]||0;renderedStart=-1;renderedEnd=-1;renderVisible();}},100);
}

document.addEventListener('keydown',e=>{
  if(e.key==='/'&&document.activeElement.id!=='searchBox'){e.preventDefault();document.getElementById('searchBox').focus();}
  if(e.key==='Escape'){document.getElementById('searchBox').value='';exitSearch();}
});

boot();
</script>
</body>
</html>"""

    html_path = os.path.join(app_dir, "index.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(reader_html)

    log(f"QuranReader app generated → http://localhost:5000/apps/QuranReader/")
    return jsonify({
        "status": "ok",
        "size_mb": size_mb,
        "url": "/apps/QuranReader/"
    })


if __name__ == "__main__":
    log("ADAGDS Master Server starting on http://localhost:5000")
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
