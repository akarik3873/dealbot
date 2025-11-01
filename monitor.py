# monitor.py
import os, re, json, time, asyncio, pathlib, signal, webbrowser
from dataclasses import dataclass
from typing import List, Optional

# deps: uv add browser-use python-dotenv httpx
from dotenv import load_dotenv
import httpx
from browser_use import Agent, Browser, ChatBrowserUse

load_dotenv()

CONFIG_FILE = pathlib.Path(".dealbot_config.json")
STATE_FILE  = pathlib.Path(".dealbot_state.json")

DEFAULTS = {
  "keyword": "",
  "threshold": 70.0,
  "search_site": "https://www.amazon.com/s?k=",
  "check_interval": 900,
  "alert_cooldown_min": 30,
  "open_on_deal": True,

  "agentmail_api_key": os.getenv("AGENTMAIL_API_KEY", ""),
  "agentmail_send_url": os.getenv("AGENTMAIL_SEND_URL", ""),
  "agentmail_from": os.getenv("AGENTMAIL_FROM", ""),
  "agentmail_to": os.getenv("AGENTMAIL_TO", ""),

  "hyperspell_api_key": os.getenv("HYPERSPELL_API_KEY", ""),
  "hyperspell_collection": os.getenv("HYPERSPELL_COLLECTION", "deals"),
  "hyperspell_url": os.getenv("HYPERSPELL_URL", "https://api.hyperspell.com/v1/memories"),

  "browser_use_api_key": os.getenv("BROWSER_USE_API_KEY", "")
}

def load_config() -> dict:
  if CONFIG_FILE.exists():
    try:
      data = json.loads(CONFIG_FILE.read_text())
      return {**DEFAULTS, **data}
    except Exception:
      pass
  return DEFAULTS.copy()

def save_config(cfg: dict):
  CONFIG_FILE.write_text(json.dumps(cfg, indent=2))

if not CONFIG_FILE.exists():
  save_config(DEFAULTS)

@dataclass
class Item:
  title: str
  price: Optional[float]
  url: str

def price_from_text(text: str) -> Optional[float]:
  text = text.replace(",", "")
  m = re.search(r"\$?\s*([0-9]+(?:\.[0-9]{2})?)", text)
  return float(m.group(1)) if m else None

def coerce_json(blob) -> dict:
  if isinstance(blob, dict): return blob
  s = str(blob)
  try: return json.loads(s)
  except Exception:
    m = re.search(r"\{[\s\S]*\}", s)
    return json.loads(m.group(0)) if m else {}

def load_state() -> dict:
  try: return json.loads(STATE_FILE.read_text())
  except Exception: return {"last_alert_ts": 0, "last_alert_price": 10**9}

def save_state(d: dict):
  try: STATE_FILE.write_text(json.dumps(d))
  except Exception: pass

def should_alert(best_price: Optional[float], threshold: float, cooldown_min: int, now_ts: float) -> bool:
  if best_price is None or best_price > threshold:
    return False
  st = load_state()
  recent = now_ts - st.get("last_alert_ts", 0) < cooldown_min * 60
  not_cheaper = best_price >= st.get("last_alert_price", 10**9)
  if recent and not_cheaper:
    return False
  return True

def record_alert(best_price: float):
  st = load_state()
  st["last_alert_ts"] = time.time()
  st["last_alert_price"] = best_price
  save_state(st)

async def browser_find_items(keyword: str, site: str, max_items: int = 5, api_key: str = "") -> List[Item]:
  browser = Browser(api_key=api_key or None)  # local if empty
  llm = ChatBrowserUse()
  task = f"""
You are a shopping assistant operating a real browser.

1) Open {site}{keyword.replace(' ', '+')}
2) Extract the top {max_items} non-sponsored results.
   For each result, capture: title, price (as seen text), and canonical product link.
3) Respond STRICTLY as JSON:
   {{"items":[{{"title":"...","price_text":"...","url":"..."}}]}}
No extra commentary.
"""
  agent = Agent(task=task, browser=browser, llm=llm)
  result = await agent.run()
  data = coerce_json(result)
  out: List[Item] = []
  for r in data.get("items", [])[:max_items]:
    title = (r.get("title") or "").strip()
    url = (r.get("url") or "").strip()
    price = price_from_text((r.get("price_text") or ""))
    if title and url:
      out.append(Item(title=title, price=price, url=url))
  return out

def pick_deals(items: List[Item], threshold: float) -> List[Item]:
  return [i for i in items if i.price is not None and i.price <= threshold]

async def send_agentmail(cfg: dict, subject: str, body: str):
  key  = cfg.get("agentmail_api_key", "").strip()
  url  = cfg.get("agentmail_send_url", "").strip()
  from_ = cfg.get("agentmail_from", "").strip()
  to   = cfg.get("agentmail_to", "").strip()
  
  if not key:
    print("⚠️  AgentMail API key not configured; skipping email.")
    return
  if not url:
    print("⚠️  AgentMail send URL not configured; skipping email.")
    return
  if not from_:
    print("⚠️  AgentMail 'from' address not configured; skipping email.")
    return
  if not to:
    print("⚠️  AgentMail 'to' address not configured; skipping email.")
    return
  
  async with httpx.AsyncClient(timeout=20) as client:
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = {"from": from_, "to": [to], "subject": subject, "text": body}
    try:
      r = await client.post(url, headers=headers, json=payload)
      if r.status_code >= 300:
        error_msg = f"AgentMail send failed: HTTP {r.status_code}"
        try:
          error_detail = r.json()
          error_msg += f" - {error_detail}"
        except:
          error_msg += f" - {r.text[:200]}"
        raise RuntimeError(error_msg)
      print(f"📧 Email sent successfully to {to}")
    except httpx.TimeoutException:
      raise RuntimeError("AgentMail request timed out")
    except httpx.RequestError as e:
      raise RuntimeError(f"AgentMail request error: {e}")

async def remember_hyperspell(cfg: dict, text: str, metadata: dict):
  key = cfg["hyperspell_api_key"]
  if not key:
    print("ℹ️  Hyperspell not configured; skipping memory.")
    return
  async with httpx.AsyncClient(timeout=20) as client:
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = {"collection": cfg["hyperspell_collection"], "text": text, "metadata": metadata}
    r = await client.post(cfg["hyperspell_url"], headers=headers, json=payload)
    if r.status_code >= 300:
      raise RuntimeError(f"Hyperspell memory failed: {r.status_code} {r.text}")

def format_email(keyword: str, threshold: float, items: List[Item], deals: List[Item]) -> str:
  lines = [f"Keyword: {keyword}", f"Threshold: ${threshold:.2f}", ""]
  lines.append("Top results:")
  for i, it in enumerate(items, 1):
    p = f"${it.price:.2f}" if it.price is not None else "N/A"
    lines.append(f"{i}. {it.title} — {p}\n   {it.url}")
  lines.append("")
  if deals:
    lines.append(f"🎯 Deals under ${threshold:.2f}:")
    for d in deals:
      lines.append(f"- {d.title} — ${d.price:.2f}\n  {d.url}")
  else:
    lines.append("No deals under your threshold.")
  return "\n".join(lines)

async def single_check(cfg: dict):
  keyword   = (cfg.get("keyword") or "").strip()
  if not keyword:
    print("⚠️  No keyword set — open the UI and save one.")
    return

  threshold = float(cfg["threshold"])
  site      = cfg["search_site"]
  cooldown  = int(cfg["alert_cooldown_min"])
  api_key   = cfg["browser_use_api_key"]
  open_tab  = bool(cfg["open_on_deal"])

  print(f"\n🔎 Checking '{keyword}' (threshold ${threshold:.2f}) on {site} …")
  items = await browser_find_items(keyword, site, max_items=5, api_key=api_key)
  if not items:
    print("No items parsed this run.")
    return

  deals = pick_deals(items, threshold)
  cheapest = sorted([d for d in deals if d.price is not None], key=lambda x: x.price)[:1] or []
  best = cheapest[0] if cheapest else None
  now = time.time()

  if best and should_alert(best.price, threshold, cooldown, now):
    subject = f"[DealBot] {keyword}: ${best.price:.2f}"
    body = format_email(keyword, threshold, items, deals)
    try:
      await send_agentmail(cfg, subject, body)
      print("📧 AgentMail sent.")
    except Exception as e:
      print("AgentMail error:", e)

    if open_tab:
      print(f"🟢 Opening {best.url}")
      webbrowser.open(best.url)

    try:
      await remember_hyperspell(
        cfg,
        text=f"Deal found for {keyword} at ${best.price:.2f}",
        metadata={
          "keyword": keyword,
          "threshold": threshold,
          "best": best.__dict__,
          "deals": [d.__dict__ for d in deals],
          "site": site
        }
      )
      print("🧠 Hyperspell memory recorded.")
    except Exception as e:
      print("Hyperspell error:", e)

    record_alert(best.price)
  else:
    print("No alert this run (no deal or cooldown).")

async def run_forever():
  stop = asyncio.Event()
  def _handle_sig(*_):
    print("\nReceived stop signal. Exiting gracefully…")
    stop.set()
  for s in (signal.SIGINT, signal.SIGTERM):
    try: signal.signal(s, _handle_sig)
    except Exception: pass

  while not stop.is_set():
    cfg = load_config()  # re-read each cycle
    try:
      await single_check(cfg)
    except Exception as e:
      print("Check error:", e)
    await asyncio.wait_for(stop.wait(), timeout=int(cfg["check_interval"]))

if __name__ == "__main__":
  asyncio.run(run_forever())
