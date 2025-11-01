# ui.py
import json, pathlib, signal, os
from flask import Flask, request, redirect, url_for, render_template_string

CONFIG_FILE = pathlib.Path(".dealbot_config.json")
STATE_FILE  = pathlib.Path(".dealbot_state.json")

app = Flask(__name__)

HTML = """
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>DealBot</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  :root { --fg:#111; --muted:#666; --border:#ddd; --bg:#fafafa; --accent:#0a7; }
  body { font-family: system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif; background: var(--bg); color: var(--fg); margin: 0; }
  .wrap { max-width: 680px; margin: 40px auto; padding: 0 16px; }
  h1 { font-size: 22px; margin: 8px 0 16px; }
  form { background: #fff; border: 1px solid var(--border); border-radius: 12px; padding: 16px; }
  label { display: block; font-size: 12px; color: var(--muted); margin-top: 12px; }
  input[type=text], input[type=number], input[type=url], input[type=password] {
    width: 100%; padding: 10px 12px; border:1px solid var(--border); border-radius: 8px; font-size: 14px;
  }
  .row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .actions { margin-top: 16px; display:flex; gap: 8px; }
  button, .btn { appearance: none; border: 1px solid var(--accent); background: var(--accent); color: #fff; padding: 10px 14px; border-radius: 10px; font-weight: 600; cursor: pointer; }
  .muted { color: var(--muted); font-size: 12px; }
  .card { background:#fff; border:1px solid var(--border); border-radius:12px; padding:12px; margin-top:16px;}
  .switch { display:flex; align-items:center; gap:8px; margin-top:12px; }
  input[type=checkbox] { width: 18px; height: 18px; }
  .kv { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: #333; white-space: pre; background: #f5f5f5; padding:10px; border-radius:8px; }
</style>
</head>
<body>
<div class="wrap">
  <h1>DealBot · Minimal Controls</h1>

  <p style="color:#666; font-size:13px;">
    Currently tracking: <strong>{{ cfg.keyword or 'No product set yet' }}</strong>
    at ≤ ${{ cfg.threshold }}
  </p>

  <form method="post" action="{{ url_for('save') }}">
    <label>Product keyword</label>
    <input name="keyword" type="text" value="{{ cfg.keyword }}" placeholder="e.g. mechanical keyboard" required>

    <div class="row">
      <div>
        <label>Price threshold (USD)</label>
        <input name="threshold" type="number" step="0.01" value="{{ cfg.threshold }}" required>
      </div>
      <div>
        <label>Check interval (seconds)</label>
        <input name="check_interval" type="number" step="1" min="60" value="{{ cfg.check_interval }}" required>
      </div>
    </div>

    <label>Search site (base URL)</label>
    <input name="search_site" type="url" value="{{ cfg.search_site }}" placeholder="https://www.amazon.com/s?k=" required>

    <div class="switch">
      <input id="open_on_deal" name="open_on_deal" type="checkbox" {{ 'checked' if cfg.open_on_deal else '' }}>
      <label for="open_on_deal">Open product tab when deal found</label>
    </div>

    <div class="card">
      <div class="muted">AgentMail (optional)</div>
      <div class="row">
        <div><label>API key</label><input name="agentmail_api_key" type="password" placeholder="{{ '•••••••• (hidden)' if cfg.agentmail_api_key else '' }}" autocomplete="off"></div>
        <div><label>Send URL</label><input name="agentmail_send_url" type="url" value="{{ cfg.agentmail_send_url }}"></div>
      </div>
      <div class="row">
        <div><label>From</label><input name="agentmail_from" type="text" value="{{ cfg.agentmail_from }}"></div>
        <div><label>To</label><input name="agentmail_to" type="text" value="{{ cfg.agentmail_to }}"></div>
      </div>
    </div>

    <div class="card">
      <div class="muted">Hyperspell (optional)</div>
      <div class="row">
        <div><label>API key</label><input name="hyperspell_api_key" type="password" placeholder="{{ '•••••••• (hidden)' if cfg.hyperspell_api_key else '' }}" autocomplete="off"></div>
        <div><label>Collection</label><input name="hyperspell_collection" type="text" value="{{ cfg.hyperspell_collection }}"></div>
      </div>
      <label>API URL (usually default ok)</label>
      <input name="hyperspell_url" type="url" value="{{ cfg.hyperspell_url }}">
    </div>

    <div class="card">
      <div class="muted">Browser-Use (optional for cloud sessions)</div>
      <label>API key</label>
      <input name="browser_use_api_key" type="password" placeholder="{{ '•••••••• (hidden)' if cfg.browser_use_api_key else '' }}" autocomplete="off">
    </div>

    <div class="actions">
      <button type="submit">Save</button>
      <a class="btn" href="{{ url_for('index') }}">Refresh</a>
    </div>
  </form>

  <div class="card">
    <div class="muted">Status</div>
    <div class="kv">{{ status }}</div>
  </div>
</div>
</body>
</html>
"""

def read_config():
  if CONFIG_FILE.exists():
    return json.loads(CONFIG_FILE.read_text())
  return {}

def read_state():
  if STATE_FILE.exists():
    try:
      st = json.loads(STATE_FILE.read_text())
    except Exception:
      st = {}
  else:
    st = {}
  return st

@app.get("/")
def index():
  cfg = read_config()
  st = read_state()
  cfg_obj = type("Cfg", (), cfg)
  status = json.dumps({"last_alert": st}, indent=2)
  return render_template_string(HTML, cfg=cfg_obj, status=status)

@app.post("/save")
def save():
  form = request.form.to_dict()
  cfg = read_config()

  cfg["keyword"] = form.get("keyword", cfg.get("keyword", "")).strip()
  cfg["threshold"] = float(form.get("threshold", cfg.get("threshold", 70)))
  cfg["check_interval"] = int(form.get("check_interval", cfg.get("check_interval", 900)))
  cfg["search_site"] = form.get("search_site", cfg.get("search_site", "https://www.amazon.com/s?k=")).strip()
  cfg["open_on_deal"] = ("open_on_deal" in form)

  # Only update API keys if a new value is provided (not empty)
  agentmail_key = form.get("agentmail_api_key", "").strip()
  if agentmail_key:
    cfg["agentmail_api_key"] = agentmail_key
  cfg["agentmail_send_url"] = form.get("agentmail_send_url", cfg.get("agentmail_send_url", "")).strip()
  cfg["agentmail_from"] = form.get("agentmail_from", cfg.get("agentmail_from", "")).strip()
  cfg["agentmail_to"] = form.get("agentmail_to", cfg.get("agentmail_to", "")).strip()

  hyperspell_key = form.get("hyperspell_api_key", "").strip()
  if hyperspell_key:
    cfg["hyperspell_api_key"] = hyperspell_key
  cfg["hyperspell_collection"] = form.get("hyperspell_collection", cfg.get("hyperspell_collection", "deals")).strip()
  cfg["hyperspell_url"] = form.get("hyperspell_url", cfg.get("hyperspell_url", "https://api.hyperspell.com/v1/memories")).strip()

  browser_use_key = form.get("browser_use_api_key", "").strip()
  if browser_use_key:
    cfg["browser_use_api_key"] = browser_use_key

  CONFIG_FILE.write_text(json.dumps(cfg, indent=2))
  return redirect(url_for("index"))

if __name__ == "__main__":
  def signal_handler(sig, frame):
    print("\nShutting down gracefully...")
    os._exit(0)
  
  # Register signal handlers for clean shutdown
  signal.signal(signal.SIGINT, signal_handler)
  signal.signal(signal.SIGTERM, signal_handler)
  
  # Disable reloader and use single thread for clean shutdown
  app.run(host="127.0.0.1", port=5000, debug=True, use_reloader=False, threaded=False)
