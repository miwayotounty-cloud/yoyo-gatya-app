import datetime
import json
import os
import random
import smtplib
from email.mime.text import MIMEText
from functools import wraps

import requests
from flask import Flask, jsonify, redirect, render_template_string, request, session, url_for

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "yoyo-gatya-secret-key-change-in-prod")

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "miwa-admin")
SYNC_TOKEN = os.environ.get("SYNC_TOKEN", "yoyo-sync-secret-2026")

GMAIL_SENDER = os.environ.get("GMAIL_SENDER", "")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")

MEMORY_DB = {
    "users": [],
    "gift_logs": [],
    "point_ticket_logs": [],
    "gacha_items": [
        {"id": 1, "pickup": 1, "name": "限定アクリルスタンド", "rarity": "SSR", "tier": "hit", "weight": 8, "description": "当たり景品", "exchange_cost": 3},
        {"id": 2, "pickup": 1, "name": "缶バッジ", "rarity": "SR", "tier": "normal", "weight": 32, "description": "通常景品", "exchange_cost": 2},
        {"id": 3, "pickup": 1, "name": "応援ステッカー", "rarity": "R", "tier": "miss", "weight": 60, "description": "参加賞", "exchange_cost": 1},
    ],
    "user_inventory": [],
    "announcements": [],
    "app_settings": [
        {"key": "admin_gmail", "value": ""},
        {"key": "schedule_image_url", "value": ""},
        {
            "key": "pickups_config",
            "value": json.dumps(
                {
                    "1": {"title": "Pick UP 1", "period": "開催期間を設定中", "image": ""},
                    "2": {"title": "Pick UP 2", "period": "開催期間を設定中", "image": ""},
                    "3": {"title": "Pick UP 3", "period": "開催期間を設定中", "image": ""},
                },
                ensure_ascii=False,
            ),
        },
        {
            "key": "event_button",
            "value": json.dumps(
                {"label": "", "url": "", "start_at": "", "end_at": ""},
                ensure_ascii=False,
            ),
        },
    ],
    "ticket_products": [
        {
            "id": 1,
            "title": "限定ボイス＆メッセージ",
            "description": "交換後に専用チャットが開始されます。",
            "cost": 3,
            "image": "",
            "requires_chat": True,
        }
    ],
    "chats": [],
    "chat_messages": [],
    "questions": [],
    "inquiries": [],
}


def has_supabase():
    return bool(SUPABASE_URL and SUPABASE_KEY)


def sb_headers(prefer="return=representation"):
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": prefer,
    }


def sb_get(table, params=None):
    if not has_supabase():
        rows = list(MEMORY_DB.get(table, []))
        if params:
            for k, v in params.items():
                if k in ("order", "limit", "select"):
                    continue
                if isinstance(v, str) and v.startswith("eq."):
                    target = v[3:]
                    rows = [r for r in rows if str(r.get(k)) == target]
        return rows
    url = f"{SUPABASE_URL}/rest/v1/{table}"
    try:
        resp = requests.get(url, headers=sb_headers(), params=params or {}, timeout=15)
        if resp.status_code >= 400:
            return list(MEMORY_DB.get(table, []))
        return resp.json()
    except Exception:
        return list(MEMORY_DB.get(table, []))


def sb_insert(table, payload):
    rows = MEMORY_DB.setdefault(table, [])
    item = dict(payload)
    if "id" not in item:
        max_id = max([int(r.get("id", 0)) for r in rows if str(r.get("id", "")).isdigit()] or [0])
        item["id"] = max_id + 1
    if "created_at" not in item:
        item["created_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows.append(item)

    if not has_supabase():
        return [item]

    url = f"{SUPABASE_URL}/rest/v1/{table}"
    try:
        resp = requests.post(url, headers=sb_headers(), json=payload, timeout=15)
        if resp.status_code < 400:
            data = resp.json()
            if isinstance(data, list) and data:
                return data
    except Exception:
        pass
    return [item]


def sb_patch(table, filters, payload):
    rows = MEMORY_DB.setdefault(table, [])
    updated = []
    for r in rows:
        matched = True
        for k, v in filters.items():
            val = v[3:] if isinstance(v, str) and v.startswith("eq.") else str(v)
            if str(r.get(k)) != val:
                matched = False
                break
        if matched:
            r.update(payload)
            updated.append(dict(r))

    if not has_supabase():
        return updated

    url = f"{SUPABASE_URL}/rest/v1/{table}"
    try:
        resp = requests.patch(url, headers=sb_headers(), params=filters, json=payload, timeout=15)
        if resp.status_code < 400:
            data = resp.json()
            if isinstance(data, list) and data:
                return data
    except Exception:
        pass
    return updated


def sb_delete(table, filters):
    rows = MEMORY_DB.setdefault(table, [])
    kept = []
    for r in rows:
        matched = True
        for k, v in filters.items():
            val = v[3:] if isinstance(v, str) and v.startswith("eq.") else str(v)
            if str(r.get(k)) != val:
                matched = False
                break
        if not matched:
            kept.append(r)
    MEMORY_DB[table] = kept

    if not has_supabase():
        return True

    url = f"{SUPABASE_URL}/rest/v1/{table}"
    try:
        resp = requests.delete(url, headers=sb_headers(), params=filters, timeout=15)
        return resp.status_code < 400
    except Exception:
        return True


def get_setting(key, default=""):
    rows = sb_get("app_settings", {"key": f"eq.{key}", "limit": "1"})
    if rows:
        return rows[0].get("value", default)
    return default


def set_setting(key, value):
    rows = sb_get("app_settings", {"key": f"eq.{key}", "limit": "1"})
    if rows:
        sb_patch("app_settings", {"key": f"eq.{key}"}, {"value": str(value)})
    else:
        sb_insert("app_settings", {"key": key, "value": str(value)})


def get_synced_yoyo_state():
    raw = get_setting("yoyo_synced_state", "")
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return {
                    "known_users": list(data.get("known_users") or []),
                    "user_points": dict(data.get("user_points") or {}),
                    "user_registered_dates": dict(data.get("user_registered_dates") or {}),
                    "recent_memories": list(data.get("recent_memories") or []),
                    "synced_at": str(data.get("synced_at") or ""),
                }
        except Exception:
            pass
    return {
        "known_users": [],
        "user_points": {},
        "user_registered_dates": {},
        "recent_memories": [],
        "synced_at": "",
    }


def save_synced_yoyo_state(state_obj: dict):
    set_setting("yoyo_synced_state", json.dumps(state_obj, ensure_ascii=False))


def record_history(user_id, kind, action_type, amount_points=0, amount_tickets=0, detail=""):
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sb_insert(
        "point_ticket_logs",
        {
            "user_id": user_id,
            "kind": kind,  # "points" or "tickets" or "both"
            "action_type": action_type,  # "earn" or "use"
            "points_delta": int(amount_points),
            "tickets_delta": int(amount_tickets),
            "detail": detail,
            "created_at": now_str,
        },
    )


def get_pickups_config():
    raw = get_setting("pickups_config", "")
    default_cfg = {
        "1": {"title": "Pick UP 1", "period": "開催期間を設定中", "image": ""},
        "2": {"title": "Pick UP 2", "period": "開催期間を設定中", "image": ""},
        "3": {"title": "Pick UP 3", "period": "開催期間を設定中", "image": ""},
    }
    if not raw:
        return default_cfg
    try:
        parsed = json.loads(raw)
        for k in ("1", "2", "3"):
            if k not in parsed:
                parsed[k] = default_cfg[k]
        return parsed
    except Exception:
        return default_cfg


def get_active_event_button():
    raw = get_setting("event_button", "")
    if not raw:
        return None
    try:
        cfg = json.loads(raw)
    except Exception:
        return None
    label = (cfg.get("label") or "").strip()
    url = (cfg.get("url") or "").strip()
    if not label or not url:
        return None
    now = datetime.datetime.now()
    start_str = (cfg.get("start_at") or "").strip()
    end_str = (cfg.get("end_at") or "").strip()
    try:
        if start_str:
            start_dt = datetime.datetime.fromisoformat(start_str)
            if now < start_dt:
                return None
        if end_str:
            end_dt = datetime.datetime.fromisoformat(end_str)
            if now > end_dt:
                return None
    except Exception:
        pass
    return {"label": label, "url": url}


def build_cumulative_ranking():
    users = sb_get("users")
    logs = sb_get("point_ticket_logs")
    earned_by_user = {}
    for g in logs:
        if int(g.get("points_delta", 0)) > 0:
            uid = str(g.get("user_id"))
            earned_by_user[uid] = earned_by_user.get(uid, 0) + int(g.get("points_delta", 0))

    ranking = []
    for u in users:
        uid = u.get("id")
        pts = int(u.get("points", 0))
        cum = max(pts, pts + earned_by_user.get(str(uid), 0))
        ranking.append(
            {
                "id": uid,
                "name": u.get("name", "ユーザー"),
                "points": pts,
                "cumulative_points": cum,
            }
        )
    ranking.sort(key=lambda x: x["cumulative_points"], reverse=True)
    for idx, item in enumerate(ranking, start=1):
        item["rank"] = idx
    return ranking


def get_current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    rows = sb_get("users", {"id": f"eq.{uid}", "limit": "1"})
    if not rows:
        return None
    user = dict(rows[0])
    ranking = build_cumulative_ranking()
    rank_map = {str(r["id"]): r for r in ranking}
    info = rank_map.get(str(uid), {"rank": 0, "cumulative_points": int(user.get("points", 0))})
    user["rank"] = info["rank"]
    user["cumulative_points"] = info["cumulative_points"]
    user["points"] = int(user.get("points", 0))
    user["tickets"] = int(user.get("tickets", 0))
    return user


def send_gmail_notice(subject, body):
    admin_gmail = (get_setting("admin_gmail", "") or "").strip()
    recipient = admin_gmail or GMAIL_SENDER
    if not recipient or not GMAIL_SENDER or not GMAIL_APP_PASSWORD:
        return False
    try:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = GMAIL_SENDER
        msg["To"] = recipient
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as server:
            server.login(GMAIL_SENDER, GMAIL_APP_PASSWORD)
            server.sendmail(GMAIL_SENDER, [recipient], msg.as_string())
        return True
    except Exception:
        return False


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)

    return decorated


BASE_CSS = """
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: "Hiragino Kaku Gothic ProN", "Yu Gothic", "Meiryo", sans-serif;
    background: linear-gradient(180deg, #0b266b 0%, #1d49ad 52%, #4a78e0 100%);
    background-attachment: fixed;
    color: #0e1b3d;
    min-height: 100vh;
    padding-bottom: 108px;
    line-height: 1.65;
    white-space: pre-line;
  }
  .app-shell {
    max-width: 560px;
    margin: 0 auto;
    min-height: 100vh;
    position: relative;
  }
  .top-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 12px 14px;
    gap: 10px;
  }
  .title-banner {
    background: #c8dcff;
    color: #060b1c;
    font-weight: 900;
    font-size: 20px;
    padding: 10px 24px 10px 18px;
    clip-path: polygon(0 0, 88% 0, 100% 50%, 88% 100%, 0 100%);
    min-width: 190px;
  }
  .status-pills {
    display: flex;
    flex-direction: column;
    gap: 6px;
    align-items: flex-end;
  }
  .status-pill {
    background: rgba(140, 155, 185, 0.9);
    color: #111827;
    font-weight: 700;
    font-size: 13px;
    padding: 6px 14px;
    border-radius: 999px;
    white-space: nowrap;
  }
  .menu-trigger-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 16px 12px;
  }
  .hamburger-btn {
    background: transparent;
    border: none;
    color: #ffffff;
    font-size: 30px;
    font-weight: 900;
    cursor: pointer;
    padding: 4px 10px;
    line-height: 1;
  }
  .back-gacha-btn {
    background: rgba(255, 255, 255, 0.92);
    color: #0b266b;
    border: 2px solid #67e8f9;
    border-radius: 999px;
    padding: 8px 16px;
    font-weight: 800;
    font-size: 13px;
    text-decoration: none;
    display: inline-block;
  }
  .panel-card {
    background: #bfd7ff;
    border: 3px solid #5eead4;
    border-radius: 22px;
    box-shadow: 0 8px 0 #3b6ce0;
    padding: 18px;
    margin: 0 14px 18px;
  }
  .panel-title {
    text-align: center;
    font-size: 22px;
    font-weight: 900;
    color: #050a18;
    margin: 4px 0 14px;
    line-height: 1.35;
  }
  .hero-white-text {
    color: #ffffff;
    text-align: center;
    font-weight: 900;
    text-shadow: 0 2px 6px rgba(0,0,0,0.45);
    padding: 0 16px;
  }
  .field-label {
    display: block;
    font-size: 16px;
    font-weight: 900;
    color: #050a18;
    margin: 12px 0 6px;
  }
  .field-sub {
    font-size: 13px;
    font-weight: 800;
    color: #050a18;
    margin-bottom: 6px;
  }
  input[type="text"],
  input[type="password"],
  input[type="number"],
  input[type="file"],
  input[type="datetime-local"],
  select,
  textarea {
    width: 100%;
    padding: 11px 14px;
    border-radius: 14px;
    border: 2px solid #93c5fd;
    background: #ffffff;
    font-size: 15px;
    font-family: inherit;
    color: #0f172a;
  }
  textarea {
    min-height: 110px;
    resize: vertical;
  }
  .btn-primary {
    display: block;
    width: 100%;
    padding: 13px 18px;
    border: none;
    border-radius: 999px;
    background: linear-gradient(90deg, #7c5cff 0%, #48c6ef 100%);
    box-shadow: 0 5px 0 #fde68a;
    color: #050a18;
    font-weight: 900;
    font-size: 16px;
    text-align: center;
    text-decoration: none;
    cursor: pointer;
    margin-top: 14px;
  }
  .btn-blue {
    display: block;
    width: 100%;
    padding: 12px 16px;
    border: none;
    border-radius: 14px;
    background: #4b74ff;
    color: #ffffff;
    font-weight: 800;
    font-size: 15px;
    text-align: center;
    text-decoration: none;
    cursor: pointer;
    margin-top: 10px;
  }
  .btn-danger {
    background: #dc2626;
    color: #ffffff;
    border: none;
    border-radius: 10px;
    padding: 7px 12px;
    font-weight: 800;
    font-size: 13px;
    cursor: pointer;
  }
  .bottom-nav {
    position: fixed;
    bottom: 0;
    left: 50%;
    transform: translateX(-50%);
    width: 100%;
    max-width: 560px;
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 8px;
    padding: 8px 10px 10px;
    background: rgba(11, 38, 107, 0.94);
    z-index: 40;
  }
  .nav-tile {
    background: #c4f8ff;
    color: #060b1c;
    font-weight: 900;
    font-size: 14px;
    text-align: center;
    text-decoration: none;
    padding: 14px 6px;
    border-radius: 20px;
    border: 3px solid transparent;
  }
  .nav-tile.active {
    border-image: linear-gradient(90deg, #fde047, #f472b6) 1;
    border-radius: 18px;
  }
  .drawer-backdrop {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.45);
    z-index: 60;
  }
  .drawer-backdrop.open {
    display: flex;
  }
  .drawer-panel {
    width: 76%;
    max-width: 340px;
    background: #f8fafc;
    height: 100%;
    padding: 20px 16px;
    overflow-y: auto;
  }
  .drawer-link {
    display: block;
    padding: 13px 10px;
    font-size: 17px;
    font-weight: 900;
    color: #050a18;
    text-decoration: none;
    border-bottom: 1px solid #e2e8f0;
  }
  .flash-box {
    background: #fef08a;
    color: #050a18;
    border: 2px solid #eab308;
    border-radius: 14px;
    padding: 10px 14px;
    margin: 0 14px 14px;
    font-weight: 800;
    font-size: 14px;
  }
  .rank-star {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 54px;
    height: 54px;
    background: #fde047;
    clip-path: polygon(50% 0%, 64% 36%, 100% 50%, 64% 64%, 50% 100%, 36% 64%, 0% 50%, 36% 36%);
    font-weight: 900;
    font-size: 14px;
    flex-shrink: 0;
    color: #050a18;
  }
  .list-item-box {
    background: #ffffff;
    border-radius: 16px;
    padding: 12px 14px;
    margin-bottom: 10px;
    border: 1px solid #cbd5e1;
  }
  .line-bubble-in {
    background: #ffffff;
    color: #0f172a;
    border-radius: 18px 18px 18px 4px;
    padding: 10px 14px;
    max-width: 78%;
    font-weight: 700;
    box-shadow: 0 2px 6px rgba(0,0,0,0.12);
  }
  .line-bubble-out {
    background: #86efac;
    color: #052e16;
    border-radius: 18px 18px 4px 18px;
    padding: 10px 14px;
    max-width: 78%;
    font-weight: 700;
    box-shadow: 0 2px 6px rgba(0,0,0,0.12);
  }
</style>
"""


def render_shell(title, body_html, user=None, active_nav="", show_pills=True, msg=""):
    pills_html = ""
    if show_pills:
        pts_text = f"所持ポイント：{user['points']}p" if user else "所持ポイント：0p"
        tkt_text = f"所持チケット：{user['tickets']}枚" if user else "所持チケット：0枚"
        pills_html = f"""
        <div class="status-pills">
          <div class="status-pill">{pts_text}</div>
          <div class="status-pill">{tkt_text}</div>
        </div>
        """

    event_btn = get_active_event_button()
    event_drawer_html = ""
    if event_btn:
        event_drawer_html = (
            f'<a class="drawer-link" href="{event_btn["url"]}" target="_blank" rel="noopener">'
            f'{event_btn["label"]}</a>'
        )

    flash_html = f'<div class="flash-box">{msg}</div>' if msg else ""

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title}</title>
  {BASE_CSS}
</head>
<body>
  <div class="app-shell">
    <div class="top-header">
      <div class="title-banner">{title}</div>
      {pills_html}
    </div>
    <div class="menu-trigger-row">
      <button type="button" class="hamburger-btn" onclick="toggleDrawer(true)" aria-label="メニュー">☰</button>
      <a class="back-gacha-btn" href="{url_for('gacha_page')}">ガチャ画面へ戻る</a>
    </div>
    {flash_html}
    {body_html}
  </div>

  <div id="drawerBackdrop" class="drawer-backdrop" onclick="if(event.target===this)toggleDrawer(false)">
    <div class="drawer-panel">
      <div style="text-align:right;">
        <button type="button" onclick="toggleDrawer(false)" style="background:none;border:none;font-size:32px;color:#4f7cff;font-weight:900;cursor:pointer;">✕</button>
      </div>
      <a class="drawer-link" href="{url_for('gacha_page')}">ガチャ画面</a>
      <a class="drawer-link" href="{url_for('home_page')}">ホーム・ランキング</a>
      <a class="drawer-link" href="{url_for('profile_page')}">画面のカスタマイズ・情報変更</a>
      <a class="drawer-link" href="{url_for('collection_page')}">図鑑・ガチャ履歴</a>
      <a class="drawer-link" href="{url_for('tickets_page')}">チケット交換</a>
      <a class="drawer-link" href="{url_for('chat_list_page')}">チャット</a>
      <a class="drawer-link" href="{url_for('inquiry_page')}">お問い合わせ</a>
      <a class="drawer-link" href="{url_for('question_page')}">質問箱</a>
      <a class="drawer-link" href="{url_for('notices_page')}">お知らせ</a>
      {event_drawer_html}
      <a class="drawer-link" href="{url_for('admin_page')}">管理者画面</a>
    </div>
  </div>

  <nav class="bottom-nav">
    <a class="nav-tile {'active' if active_nav == 'tickets' else ''}" href="{url_for('tickets_page')}">チケット交換</a>
    <a class="nav-tile {'active' if active_nav == 'collection' else ''}" href="{url_for('collection_page')}">図鑑・履歴</a>
    <a class="nav-tile {'active' if active_nav == 'home' else ''}" href="{url_for('home_page')}">ホーム</a>
  </nav>

  <script>
    function toggleDrawer(open) {{
      const el = document.getElementById("drawerBackdrop");
      if (!el) return;
      if (open) el.classList.add("open");
      else el.classList.remove("open");
    }}
    function attachImageFileConverter(fileInputId, targetHiddenId) {{
      const fileEl = document.getElementById(fileInputId);
      const hiddenEl = document.getElementById(targetHiddenId);
      if (!fileEl || !hiddenEl) return;
      fileEl.addEventListener("change", function () {{
        const file = fileEl.files && fileEl.files[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = function (e) {{
          hiddenEl.value = e.target.result || "";
        }};
        reader.readAsDataURL(file);
      }});
    }}
    document.addEventListener("DOMContentLoaded", function () {{
      attachImageFileConverter("pickup_image_file", "pickup_image");
      attachImageFileConverter("prod_image_file", "prod_image");
      attachImageFileConverter("notice_image_file", "notice_image");
      attachImageFileConverter("avatar_image_file", "avatar_url");
      attachImageFileConverter("chat_image_file", "chat_image_data");
    }});
  </script>
</body>
</html>"""


@app.route("/api/sync_points", methods=["POST"])
def api_sync_points():
    data = request.get_json(silent=True) or {}
    if data.get("token") != SYNC_TOKEN:
        return jsonify({"error": "invalid token"}), 403

    raw_pts = data.get("user_points") or {}
    clean_pts = {}
    for uname, pt in raw_pts.items():
        try:
            clean_pts[str(uname)] = max(0, int(pt))
        except Exception:
            clean_pts[str(uname)] = 0

    known_users = list(data.get("known_users") or [])
    for uname in clean_pts.keys():
        if uname not in known_users:
            known_users.append(uname)

    state_obj = {
        "known_users": known_users,
        "user_points": clean_pts,
        "user_registered_dates": dict(data.get("user_registered_dates") or {}),
        "recent_memories": list(data.get("recent_memories") or [])[-30:],
        "synced_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    save_synced_yoyo_state(state_obj)

    for u in sb_get("users"):
        u_name = (u.get("name") or "").strip()
        if u_name in clean_pts:
            old_pts = int(u.get("points", 0))
            new_pts = clean_pts[u_name]
            if new_pts != old_pts:
                sb_patch("users", {"id": f"eq.{u['id']}"}, {"points": new_pts})
                record_history(
                    u["id"],
                    "points",
                    "earn" if new_pts > old_pts else "use",
                    amount_points=new_pts - old_pts,
                    detail="ヨヨ同期によるポイント反映",
                )

    return jsonify(
        {
            "status": "ok",
            "known_users_count": len(known_users),
            "user_count": len(clean_pts),
            "synced_at": state_obj["synced_at"],
        }
    )


@app.route("/loading")
def loading_page():
    next_url = request.args.get("next") or url_for("gacha_page")
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>LOWDING...</title>
  <meta http-equiv="refresh" content="1;url={next_url}">
  <style>
    body {{
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      background:
        repeating-linear-gradient(45deg, rgba(125,211,252,0.18) 0 2px, transparent 2px 54px),
        repeating-linear-gradient(-45deg, rgba(125,211,252,0.18) 0 2px, transparent 2px 54px),
        linear-gradient(180deg, #0b2a78 0%, #5b87e5 100%);
      color: #ffffff;
      font-family: "Hiragino Kaku Gothic ProN", sans-serif;
    }}
    .loading-text {{
      font-size: 30px;
      font-weight: 900;
      letter-spacing: 2px;
    }}
  </style>
</head>
<body>
  <div class="loading-text">LOWDING...</div>
</body>
</html>"""


@app.route("/", methods=["GET", "POST"])
def index():
    msg = ""
    yoyo_state = get_synced_yoyo_state()
    yoyo_pts_map = yoyo_state.get("user_points") or {}

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = (request.form.get("password") or "").strip()
        login_code = (request.form.get("login_code") or "").strip()

        if not username or not password:
            msg = "ユーザー名とパスワードを入力してください。"
        else:
            users = sb_get("users")
            matched = next(
                (u for u in users if (u.get("name") or "").strip() == username),
                None,
            )
            code_matched = next(
                (u for u in users if login_code and login_code in (str(u.get("pin", "")), str(u.get("token", "")))),
                None,
            )

            target_user = code_matched or matched
            if target_user:
                expected_code = str(target_user.get("pin") or target_user.get("token") or "").strip()
                if expected_code and login_code and login_code != expected_code:
                    msg = "ログインコードが一致しません。わからない人は汀にきいてね！"
                else:
                    synced_pt = yoyo_pts_map.get(username) or yoyo_pts_map.get(target_user.get("name", ""))
                    patch_payload = {"name": username, "pin": password}
                    if synced_pt is not None:
                        patch_payload["points"] = int(synced_pt)
                    sb_patch("users", {"id": f"eq.{target_user['id']}"}, patch_payload)
                    session["user_id"] = target_user["id"]
                    return redirect(url_for("loading_page", next=url_for("gacha_page")))
            else:
                if not login_code:
                    msg = "ログインコードを入力してください。わからない人は汀にきいてね！"
                else:
                    msg = "ログインコードが見つかりません。汀にログインコードを発行してもらってね！"

    user = get_current_user()
    if user and request.args.get("force_login") != "1":
        return redirect(url_for("gacha_page"))

    body = f"""
    <div class="hero-white-text">
      <div style="font-size:26px;margin-bottom:6px;">汀のガチャ部屋へようこそ</div>
      <div style="font-size:17px;line-height:1.5;margin-bottom:16px;">1度ログインすると2度目からログインの\n必要はありません！</div>
    </div>
    <div class="panel-card">
      <form method="post">
        <label class="field-label" for="username">ユーザー名</label>
        <input id="username" name="username" type="text" placeholder="好きな名前を入力してください！">

        <label class="field-label" for="password">パスワード</label>
        <input id="password" name="password" type="password" placeholder="好きなパスワードを入力してください！">

        <label class="field-label" for="login_code">汀からのログインコード</label>
        <div class="field-sub">これがないとポイントの反映ができません。\nわからない人は汀にきいてね！</div>
        <input id="login_code" name="login_code" type="text" placeholder="ログインコードを入力してください！">

        <button type="submit" class="btn-primary">ログイン・設定する！</button>
      </form>
      <div style="text-align:center;margin-top:18px;">
        <div class="field-sub">↓よくわからないときはこちらから↓</div>
        <a href="{url_for('inquiry_page')}" style="display:inline-block;background:#ffffff;color:#4f7cff;font-weight:900;text-decoration:none;padding:12px 26px;border-radius:14px;">お問い合わせ</a>
      </div>
    </div>
    """
    return render_shell("ユーザー設定画面", body, user=None, active_nav="", show_pills=False, msg=msg)


@app.route("/gacha", methods=["GET", "POST"])
def gacha_page():
    user = get_current_user()
    pickups = get_pickups_config()
    pickup_id = request.args.get("pickup") or request.form.get("pickup") or "1"
    if pickup_id not in ("1", "2", "3"):
        pickup_id = "1"

    all_items = sb_get("gacha_items")
    pool = [it for it in all_items if str(it.get("pickup", "1")) == pickup_id]
    if not pool:
        pool = all_items

    msg = ""
    drawn_items = []
    if request.method == "POST":
        if not user:
            return redirect(url_for("index"))
        spin_count = int(request.form.get("spin_count", "1"))
        cost = 1000 if spin_count == 11 else 100
        if int(user["points"]) < cost:
            msg = f"ポイントが足りません（必要：{cost}p / 所持：{user['points']}p）。"
        elif not pool:
            msg = "このピックアップ枠には景品が登録されていません。"
        else:
            new_pts = int(user["points"]) - cost
            sb_patch("users", {"id": f"eq.{user['id']}"}, {"points": new_pts})
            record_history(user["id"], "points", "use", amount_points=-cost, detail=f"ガチャ {spin_count}回（Pick UP {pickup_id}）")

            inv_rows = sb_get("user_inventory", {"user_id": f"eq.{user['id']}"})
            inv_map = {str(r.get("item_id")): r for r in inv_rows}
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

            weights = [max(1, int(it.get("weight", 10))) for it in pool]
            for _ in range(spin_count):
                chosen = random.choices(pool, weights=weights, k=1)[0]
                drawn_items.append(chosen)
                item_id = chosen["id"]
                existing = inv_map.get(str(item_id))
                if existing:
                    new_cnt = int(existing.get("count", 0)) + 1
                    sb_patch("user_inventory", {"id": f"eq.{existing['id']}"}, {"count": new_cnt, "obtained_at": now_str})
                    existing["count"] = new_cnt
                else:
                    created = sb_insert(
                        "user_inventory",
                        {"user_id": user["id"], "item_id": item_id, "count": 1, "obtained_at": now_str},
                    )
                    if created:
                        inv_map[str(item_id)] = created[0]
                if chosen.get("tier") == "hit":
                    send_gmail_notice(
                        f"【当たり報告】{user['name']}さんが {chosen['name']} を獲得！",
                        f"ユーザー：{user['name']}（ID:{user['id']}）\nピックアップ：Pick UP {pickup_id}\n景品：{chosen['name']}（{chosen.get('rarity', 'SSR')}）",
                    )
            user = get_current_user()
            names_str = "、".join([f"{d['name']}({d.get('rarity','R')})" for d in drawn_items])
            msg = f"{spin_count}回ガチャ結果：{names_str}"

    cur_pickup = pickups.get(pickup_id, {"title": f"Pick UP {pickup_id}", "period": "", "image": ""})
    img_html = (
        f'<img src="{cur_pickup["image"]}" alt="ピックアップ景品画像" style="max-width:100%;max-height:280px;border-radius:14px;">'
        if cur_pickup.get("image")
        else f'<div style="text-align:center;color:#1e3a8a;font-weight:900;font-size:18px;">{cur_pickup.get("title", f"Pick UP {pickup_id}")} 開催中<div style="font-size:13px;margin-top:6px;">下のボタンからガチャを回せます</div></div>'
    )
    event_btn = get_active_event_button()
    event_html = (
        f'<div style="margin:0 14px 16px;"><a class="btn-primary" href="{event_btn["url"]}" target="_blank" rel="noopener">{event_btn["label"]}</a></div>'
        if event_btn
        else ""
    )

    body = f"""
    <div style="display:flex;gap:10px;align-items:stretch;padding:0 12px 16px;">
      <div style="display:flex;flex-direction:column;gap:14px;width:92px;flex-shrink:0;">
        <a href="{url_for('gacha_page', pickup='1')}" style="background:#f9a8d4;color:#050a18;text-decoration:none;font-weight:900;padding:24px 6px;text-align:center;writing-mode:vertical-rl;border-radius:6px;{'outline:3px solid #fff;' if pickup_id=='1' else ''}">Pick UP 1</a>
        <a href="{url_for('gacha_page', pickup='2')}" style="background:#ddd6fe;color:#050a18;text-decoration:none;font-weight:900;padding:24px 6px;text-align:center;writing-mode:vertical-rl;border-radius:6px;{'outline:3px solid #fff;' if pickup_id=='2' else ''}">Pick UP 2</a>
        <a href="{url_for('gacha_page', pickup='3')}" style="background:#c7d2fe;color:#050a18;text-decoration:none;font-weight:900;padding:24px 6px;text-align:center;writing-mode:vertical-rl;border-radius:6px;{'outline:3px solid #fff;' if pickup_id=='3' else ''}">Pick UP 3</a>
      </div>

      <div class="panel-card" style="flex:1;margin:0;position:relative;min-height:330px;display:flex;align-items:center;justify-content:center;">
        <div style="position:absolute;top:-6px;right:14px;background:linear-gradient(180deg,#8b5cf6,#38bdf8);color:#050a18;font-weight:900;font-size:13px;padding:12px 12px 18px;clip-path:polygon(0 0,100% 0,100% 78%,50% 100%,0 78%);text-align:center;">
          開催期間\n{cur_pickup.get("period") or "開催中"}
        </div>
        {img_html}
      </div>
    </div>

    {event_html}

    <form method="post" style="display:grid;grid-template-columns:1fr 1fr;gap:12px;padding:0 14px 16px;">
      <input type="hidden" name="pickup" value="{pickup_id}">
      <button type="submit" name="spin_count" value="1" style="background:#bfd7ff;border:none;border-radius:999px;box-shadow:0 5px 0 #fde68a;padding:14px 8px;font-weight:900;font-size:16px;color:#050a18;cursor:pointer;">
        1回まわす\n100p
      </button>
      <button type="submit" name="spin_count" value="11" style="background:#bfd7ff;border:none;border-radius:999px;box-shadow:0 5px 0 #fde68a;padding:14px 8px;font-weight:900;font-size:16px;color:#050a18;cursor:pointer;">
        11回まわす\n1000p
      </button>
    </form>
    """
    return render_shell("汀のガチャ部屋", body, user=user, active_nav="", show_pills=True, msg=msg)


@app.route("/home")
def home_page():
    user = get_current_user()
    ranking = build_cumulative_ranking()
    rank_rows_html = ""
    for item in ranking[:10]:
        rank_rows_html += f"""
        <div style="display:flex;align-items:center;justify-content:space-between;padding:8px 4px;color:#ffffff;font-weight:900;font-size:20px;">
          <div style="display:flex;align-items:center;gap:14px;">
            <span class="rank-star">{item['rank']}位</span>
            <span>{item['name']}</span>
          </div>
          <span>{item['cumulative_points']}p</span>
        </div>
        """
    if not rank_rows_html:
        rank_rows_html = '<div style="color:#ffffff;text-align:center;font-weight:800;">ランキングデータはまだありません。</div>'

    uname = user["name"] if user else "ユーザー名"
    cur_rank_text = f"{user['rank']}位" if user and user.get("rank") else "0位"
    cur_cum_text = f"{user['cumulative_points']}p" if user else "0p"
    avatar_html = (
        f'<img src="{user["avatar_url"]}" alt="ユーザーアイコン" style="width:132px;height:132px;border-radius:50%;object-fit:cover;border:3px solid #ffffff;">'
        if user and user.get("avatar_url")
        else f'<div style="width:132px;height:132px;border-radius:50%;background:#dbeafe;border:3px solid #ffffff;display:flex;align-items:center;justify-content:center;font-size:28px;font-weight:900;color:#1e3a8a;">{uname[:1]}</div>'
    )

    body = f"""
    <div style="display:flex;flex-direction:column;align-items:center;padding:6px 16px 14px;">
      {avatar_html}
      <div style="color:#ffffff;font-size:28px;font-weight:900;margin-top:10px;">{uname}</div>
      <div style="display:flex;align-items:center;gap:16px;color:#ffffff;font-size:22px;font-weight:900;margin-top:8px;">
        <span>現在順位</span>
        <span>{cur_cum_text}</span>
        <span>{cur_rank_text}</span>
      </div>
      <a href="{url_for('profile_page')}" class="back-gacha-btn" style="margin-top:10px;">プロフィール・アイコン変更へ</a>
    </div>

    <div style="padding:8px 16px 20px;">
      <div style="color:#ffffff;font-size:26px;font-weight:900;text-align:center;margin-bottom:14px;">累計ギフトランキング</div>
      {rank_rows_html}
    </div>
    """
    return render_shell("ホーム", body, user=user, active_nav="home", show_pills=True)


@app.route("/profile", methods=["GET", "POST"])
def profile_page():
    user = get_current_user()
    msg = ""
    if request.method == "POST":
        if not user:
            return redirect(url_for("index"))
        new_name = (request.form.get("username") or "").strip() or user["name"]
        new_pass = (request.form.get("password") or "").strip()
        new_avatar = (request.form.get("avatar_url") or "").strip()
        patch = {"name": new_name}
        if new_pass:
            patch["pin"] = new_pass
        if new_avatar:
            patch["avatar_url"] = new_avatar
        sb_patch("users", {"id": f"eq.{user['id']}"}, patch)
        user = get_current_user()
        msg = "ユーザー情報を変更しました！"

    uname = user["name"] if user else "ユーザー名"
    avatar_html = (
        f'<img src="{user["avatar_url"]}" alt="ユーザーアイコン" style="width:132px;height:132px;border-radius:50%;object-fit:cover;border:3px solid #ffffff;">'
        if user and user.get("avatar_url")
        else f'<div style="width:132px;height:132px;border-radius:50%;background:#dbeafe;border:3px solid #ffffff;display:flex;align-items:center;justify-content:center;font-size:28px;font-weight:900;color:#1e3a8a;">{uname[:1]}</div>'
    )

    body = f"""
    <div style="display:flex;flex-direction:column;align-items:center;padding:4px 16px 12px;">
      {avatar_html}
      <div style="color:#ffffff;font-size:28px;font-weight:900;margin-top:10px;">{uname}</div>
    </div>

    <div class="panel-card">
      <div class="panel-title">情報変更</div>
      <form method="post">
        <label class="field-label" for="username">ユーザー名</label>
        <input id="username" name="username" type="text" value="{uname}" placeholder="好きな名前を入力してください！">

        <label class="field-label" for="password">パスワード</label>
        <input id="password" name="password" type="password" placeholder="好きなパスワードを入力してください！">

        <label class="field-label" for="avatar_image_file">アイコン画像（ファイル選択）</label>
        <input id="avatar_image_file" type="file" accept="image/*">
        <input id="avatar_url" name="avatar_url" type="hidden" value="{user.get('avatar_url','') if user else ''}">

        <button type="submit" class="btn-primary">変更する！</button>
      </form>
    </div>
    """
    return render_shell("ホーム", body, user=user, active_nav="home", show_pills=True, msg=msg)


@app.route("/collection")
def collection_page():
    user = get_current_user()
    show_all = request.args.get("all") == "1"
    items_map = {str(it["id"]): it for it in sb_get("gacha_items")}
    inv_rows = sb_get("user_inventory", {"user_id": f"eq.{user['id']}"}) if user else []
    display_rows = inv_rows if show_all else inv_rows[:4]

    cards_html = ""
    for r in display_rows:
        it = items_map.get(str(r.get("item_id")), {})
        name = it.get("name", "景品")
        rarity = it.get("rarity", "R")
        cnt = r.get("count", 1)
        obtained_at = r.get("obtained_at") or "獲得済み"
        cards_html += f"""
        <div style="background:#dbeafe;border:2px solid #93c5fd;border-radius:14px;padding:14px;text-align:center;min-height:140px;display:flex;flex-direction:column;justify-content:space-between;">
          <div style="font-weight:900;color:#0f172a;font-size:15px;">{name}\n({rarity} / ×{cnt})</div>
          <div style="color:#1e3a8a;font-weight:800;font-size:13px;">{obtained_at}</div>
        </div>
        """

    if not cards_html:
        cards_html = """
        <div style="grid-column:1 / -1;background:#dbeafe;border:2px solid #93c5fd;border-radius:14px;padding:20px;text-align:center;font-weight:800;color:#1e3a8a;">
          まだガチャ景品がありません。ガチャを回すとここに図鑑・履歴が並びます。
        </div>
        """

    all_link = url_for("collection_page", all="0" if show_all else "1")
    all_label = "一部表示に戻す" if show_all else "すべて表示"

    body = f"""
    <div style="color:#ffffff;font-size:26px;font-weight:900;text-align:center;margin-bottom:10px;">ガチャ履歴</div>
    <div style="margin:0 16px 14px;background:#ffffff;border-radius:18px;padding:14px 16px;display:flex;align-items:center;justify-content:space-between;">
      <span style="font-weight:800;font-size:14px;color:#0f172a;">獲得アイテム・履歴一覧</span>
      <a href="{all_link}" style="background:#4b74ff;color:#ffffff;font-size:13px;font-weight:800;text-decoration:none;padding:6px 12px;border-radius:999px;">{all_label}</a>
    </div>
    <div style="border-top:2px solid #ffffff;margin:0 16px 16px;position:relative;">
      <span style="position:absolute;left:0;top:-6px;width:10px;height:10px;border-radius:50%;background:#ffffff;"></span>
      <span style="position:absolute;right:0;top:-6px;width:10px;height:10px;border-radius:50%;background:#ffffff;"></span>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;padding:0 16px 20px;">
      {cards_html}
    </div>
    """
    return render_shell("図鑑", body, user=user, active_nav="collection", show_pills=True)


@app.route("/tickets", methods=["GET", "POST"])
def tickets_page():
    user = get_current_user()
    products = sb_get("ticket_products")
    msg = ""

    if request.method == "POST":
        if not user:
            return redirect(url_for("index"))
        prod_id = request.form.get("product_id")
        prod = next((p for p in products if str(p.get("id")) == str(prod_id)), None)
        if prod:
            cost = int(prod.get("cost", 1))
            if int(user["tickets"]) < cost:
                msg = f"チケットが足りません（必要：{cost}枚 / 所持：{user['tickets']}枚）。"
            else:
                new_tickets = max(0, int(user["tickets"]) - cost)
                sb_patch("users", {"id": f"eq.{user['id']}"}, {"tickets": new_tickets})
                record_history(
                    user["id"],
                    "tickets",
                    "use",
                    amount_tickets=-cost,
                    detail=f"チケット交換：{prod.get('title', '商品')}",
                )
                if prod.get("requires_chat"):
                    existing_chats = sb_get("chats", {"user_id": f"eq.{user['id']}"})
                    active_chat = next((c for c in existing_chats if not c.get("hidden_for_user")), None)
                    if active_chat:
                        chat_id = active_chat["id"]
                    else:
                        created = sb_insert(
                            "chats",
                            {
                                "user_id": user["id"],
                                "user_name": user["name"],
                                "product_title": prod.get("title", "交換商品"),
                                "hidden_for_user": False,
                            },
                        )
                        chat_id = created[0]["id"] if created else 1
                    sb_insert(
                        "chat_messages",
                        {
                            "chat_id": chat_id,
                            "sender": "system",
                            "text": f"「{prod.get('title')}」の交換によりチャットが開始されました。",
                        },
                    )
                    user = get_current_user()
                    return redirect(url_for("chat_room_page", chat_id=chat_id))
                user = get_current_user()
                msg = f"「{prod.get('title')}」を交換しました！"

    rows_html = ""
    for p in products:
        cost = int(p.get("cost", 1))
        img_box = (
            f'<img src="{p["image"]}" alt="{p.get("title","")}" style="width:140px;height:140px;object-fit:cover;border-radius:14px;background:#dbeafe;flex-shrink:0;">'
            if p.get("image")
            else '<div style="width:140px;height:140px;border-radius:14px;background:#dbeafe;display:flex;align-items:center;justify-content:center;font-weight:900;color:#1e3a8a;flex-shrink:0;">交換景品</div>'
        )
        rows_html += f"""
        <form method="post" style="display:flex;gap:14px;align-items:center;padding:0 16px 22px;">
          {img_box}
          <div style="flex:1;color:#ffffff;font-weight:900;">
            <div style="font-size:21px;">{p.get('title', '交換景品')}</div>
            <div style="font-size:16px;margin:6px 0 12px;">{p.get('description', '')}</div>
            <input type="hidden" name="product_id" value="{p.get('id')}">
            <button type="submit" style="background:#c4f8ff;border:none;border-radius:999px;box-shadow:0 5px 0 #fde68a;padding:12px 24px;font-weight:900;font-size:16px;color:#050a18;cursor:pointer;">
              交換する！\nチケット{cost}枚
            </button>
          </div>
        </form>
        """

    if not rows_html:
        rows_html = '<div style="color:#ffffff;text-align:center;font-weight:800;padding:24px;">現在登録されている交換商品はありません。</div>'

    return render_shell("チケット交換", rows_html, user=user, active_nav="tickets", show_pills=True, msg=msg)


@app.route("/chat")
def chat_list_page():
    user = get_current_user()
    is_admin = bool(session.get("is_admin"))
    all_chats = sb_get("chats")

    if is_admin:
        display_chats = all_chats
    elif user:
        display_chats = [c for c in all_chats if str(c.get("user_id")) == str(user["id"]) and not c.get("hidden_for_user")]
    else:
        display_chats = []

    if not display_chats and user and not is_admin:
        created = sb_insert(
            "chats",
            {
                "user_id": user["id"],
                "user_name": user["name"],
                "product_title": "チャットルーム",
                "hidden_for_user": False,
            },
        )
        display_chats = created

    cards_html = ""
    for c in reversed(display_chats):
        cid = c.get("id")
        cname = c.get("user_name", "ユーザー")
        ptitle = c.get("product_title", "チャット")
        hidden_badge = "（ユーザー画面非表示中・記録あり）" if (is_admin and c.get("hidden_for_user")) else ""
        cards_html += f"""
        <div class="list-item-box" style="display:flex;align-items:center;justify-content:space-between;gap:12px;">
          <div>
            <div style="font-weight:900;font-size:17px;color:#0f172a;">{cname} {hidden_badge}</div>
            <div style="font-size:13px;font-weight:700;color:#475569;">テーマ：{ptitle}</div>
          </div>
          <a href="{url_for('chat_room_page', chat_id=cid)}" class="btn-blue" style="width:auto;margin-top:0;padding:10px 18px;">トークを開く</a>
        </div>
        """

    if not cards_html:
        cards_html = '<div class="list-item-box" style="text-align:center;font-weight:800;">表示できるチャットルームはまだありません。</div>'

    body = f"""
    <div class="panel-card">
      <div class="panel-title">チャット一覧</div>
      {cards_html}
    </div>
    """
    return render_shell("チャット", body, user=user, active_nav="", show_pills=not is_admin)


@app.route("/chat/<int:chat_id>", methods=["GET", "POST"])
def chat_room_page(chat_id):
    user = get_current_user()
    is_admin = bool(session.get("is_admin"))
    all_chats = sb_get("chats")
    chat_obj = next((c for c in all_chats if int(c.get("id", 0)) == int(chat_id)), None)

    if not chat_obj:
        return redirect(url_for("chat_list_page"))

    if not is_admin and chat_obj.get("hidden_for_user"):
        return redirect(url_for("chat_list_page"))

    if request.method == "POST":
        action = request.form.get("action", "send")
        if action == "hide_user" and is_admin:
            sb_patch("chats", {"id": f"eq.{chat_id}"}, {"hidden_for_user": True})
            return redirect(url_for("chat_list_page"))
        if action == "restore_user" and is_admin:
            sb_patch("chats", {"id": f"eq.{chat_id}"}, {"hidden_for_user": False})
            return redirect(url_for("chat_room_page", chat_id=chat_id))

        text = (request.form.get("text") or "").strip()
        img_data = (request.form.get("chat_image_data") or "").strip()
        if text or img_data:
            sender_role = "admin" if is_admin else "user"
            sb_insert(
                "chat_messages",
                {
                    "chat_id": chat_id,
                    "sender": sender_role,
                    "text": text,
                    "image": img_data,
                    "created_at": datetime.datetime.now().strftime("%H:%M"),
                },
            )
            return redirect(url_for("chat_room_page", chat_id=chat_id))

    msgs = [m for m in sb_get("chat_messages") if str(m.get("chat_id")) == str(chat_id)]
    partner_name = chat_obj.get("user_name", "ユーザー")

    msgs_html = ""
    for m in msgs:
        sender = m.get("sender", "user")
        is_self = (is_admin and sender == "admin") or (not is_admin and sender == "user")
        if sender == "system":
            msgs_html += f'<div style="text-align:center;font-size:12px;font-weight:800;color:#ffffff;margin:8px 16px;">{m.get("text","")}</div>'
            continue
        align = "flex-end" if is_self else "flex-start"
        bubble_cls = "line-bubble-out" if is_self else "line-bubble-in"
        img_part = (
            f'<div style="margin-bottom:6px;"><img src="{m["image"]}" alt="送信画像" style="max-width:210px;border-radius:12px;display:block;"></div>'
            if m.get("image")
            else ""
        )
        txt_part = f'<div>{m.get("text","")}</div>' if m.get("text") else ""
        t_part = f'<div style="font-size:11px;opacity:0.75;text-align:right;margin-top:4px;">{m.get("created_at","")}</div>'
        msgs_html += f"""
        <div style="display:flex;justify-content:{align};padding:0 16px 12px;">
          <div class="{bubble_cls}">{img_part}{txt_part}{t_part}</div>
        </div>
        """

    if not msgs_html:
        msgs_html = '<div style="text-align:center;color:#ffffff;font-weight:800;padding:18px;">メッセージはまだありません。下の入力欄から送信できます。</div>'

    admin_bar = ""
    if is_admin:
        if chat_obj.get("hidden_for_user"):
            admin_bar = f"""
            <form method="post" style="padding:0 16px 12px;">
              <button type="submit" name="action" value="restore_user" class="btn-blue">ユーザー画面に再表示する（記録保持中）</button>
            </form>
            """
        else:
            admin_bar = f"""
            <form method="post" style="padding:0 16px 12px;">
              <button type="submit" name="action" value="hide_user" class="btn-danger">ユーザー画面から消す（管理者記録に残す）</button>
            </form>
            """

    body = f"""
    <div style="display:flex;align-items:center;justify-content:space-between;padding:0 16px 12px;">
      <div style="color:#ffffff;font-size:24px;font-weight:900;">{partner_name}</div>
      <a href="{url_for('chat_list_page')}" class="back-gacha-btn">チャット一覧へ</a>
    </div>
    {admin_bar}
    <div style="min-height:220px;">
      {msgs_html}
    </div>
    <form method="post" style="background:rgba(255,255,255,0.95);margin:12px 14px 20px;padding:12px;border-radius:20px;">
      <label class="field-label" for="chat_image_file" style="margin-top:0;">画像ファイルを選択（任意）</label>
      <input id="chat_image_file" type="file" accept="image/*">
      <input id="chat_image_data" name="chat_image_data" type="hidden" value="">

      <label class="field-label" for="chat_msg_input">メッセージ入力</label>
      <div style="display:flex;gap:8px;align-items:center;">
        <input id="chat_msg_input" type="text" name="text" placeholder="メッセージを入力..." style="flex:1;border-radius:999px;">
        <button type="submit" style="border:none;border-radius:999px;background:#22c55e;color:#ffffff;font-weight:900;padding:12px 20px;cursor:pointer;">送信</button>
      </div>
    </form>
    """
    return render_shell("チャット", body, user=user, active_nav="", show_pills=not is_admin)


@app.route("/notices")
def notices_page():
    user = get_current_user()
    notices = sb_get("announcements")
    cards = ""
    for n in reversed(notices):
        target_users = n.get("target_users") or []
        if target_users and (not user or str(user["id"]) not in [str(x) for x in target_users]):
            continue
        pts_add = int(n.get("points_grant") or 0)
        tkt_add = int(n.get("tickets_grant") or 0)
        grant_lines = []
        if pts_add > 0:
            grant_lines.append(f"+{pts_add}ポイント配布")
        if tkt_add > 0:
            grant_lines.append(f"+{tkt_add}チケット配布")
        grant_txt = "\n" + " / ".join(grant_lines) if grant_lines else ""
        img_txt = f'<div style="margin-top:8px;"><img src="{n["image"]}" alt="お知らせ画像" style="max-width:100%;border-radius:12px;"></div>' if n.get("image") else ""
        cards += f"""
        <div class="panel-card">
          <div style="font-size:18px;font-weight:900;">{n.get('title','お知らせ')}</div>
          <div style="font-size:12px;font-weight:700;margin-bottom:6px;">{n.get('date_label') or str(n.get('created_at',''))[:10]}</div>
          <div style="font-size:15px;font-weight:700;">{n.get('body','')}{grant_txt}</div>
          {img_txt}
        </div>
        """
    if not cards:
        cards = '<div class="panel-card" style="text-align:center;font-weight:800;">現在表示できるお知らせはありません。</div>'
    return render_shell("お知らせ", cards, user=user, active_nav="", show_pills=True)


@app.route("/question", methods=["GET", "POST"])
def question_page():
    user = get_current_user()
    sent = False
    msg = ""
    if request.method == "POST":
        private_reply = request.form.get("private_reply", "")
        q_text = (request.form.get("question_text") or "").strip()
        if not q_text:
            msg = "質問内容を入力してください。"
        else:
            sb_insert(
                "questions",
                {
                    "user_id": user["id"] if user else None,
                    "private_reply": private_reply,
                    "body": q_text,
                },
            )
            send_gmail_notice(
                "【質問箱】新しい匿名質問が届きました",
                f"個人宛返信希望：{private_reply or '未選択'}\n内容：\n{q_text}",
            )
            sent = True

    if sent:
        body = f"""
        <div class="hero-white-text" style="font-size:28px;margin-bottom:14px;">送信完了！</div>
        <div class="panel-card" style="text-align:center;">
          <div style="font-size:24px;font-weight:900;line-height:1.5;margin-bottom:18px;">
            質問\nありがとうございます！\nこれからも汀を\nよろしくお願いします！
          </div>
          <a href="{url_for('gacha_page')}" class="btn-primary">ガチャ画面へ戻る</a>
        </div>
        """
        return render_shell("質問箱", body, user=user, active_nav="", show_pills=True)

    body = """
    <div class="hero-white-text">
      <div style="font-size:26px;margin-bottom:6px;">汀の質問箱へようこそ</div>
      <div style="font-size:17px;line-height:1.5;margin-bottom:14px;">こちらは匿名での質問箱です！\n気軽に聞きたいことをかいてね\nお返事は動画や、配信で公開するよ</div>
    </div>
    <div class="panel-card">
      <form method="post">
        <label class="field-label" for="private_reply">返信を個人宛に希望しますか？</label>
        <select id="private_reply" name="private_reply">
          <option value="">プルダウンメニュー</option>
          <option value="希望する">希望する</option>
          <option value="希望しない（配信・動画で公開OK）">希望しない（配信・動画で公開OK）</option>
        </select>

        <label class="field-label" for="question_text">質問内容</label>
        <textarea id="question_text" name="question_text" placeholder="文字数制限なし"></textarea>

        <div class="field-sub" style="text-align:center;margin-top:12px;">汀が迷惑メッセージと判断した場合は返信いたしかねますので\nご了承ください</div>
        <button type="submit" class="btn-primary" style="width:170px;margin:14px auto 0;">送信</button>
      </form>
    </div>
    """
    return render_shell("質問箱", body, user=user, active_nav="", show_pills=True, msg=msg)


@app.route("/inquiry", methods=["GET", "POST"])
def inquiry_page():
    user = get_current_user()
    sent = False
    msg = ""
    if request.method == "POST":
        uname = (request.form.get("username") or (user["name"] if user else "")).strip()
        content = (request.form.get("content") or "").strip()
        if not content:
            msg = "お問い合わせ内容を入力してください。"
        else:
            sb_insert("inquiries", {"username": uname or "匿名", "content": content})
            send_gmail_notice(
                f"【お問い合わせ】{uname or '匿名'}さんより",
                f"ユーザー名：{uname or '匿名'}\n内容：\n{content}",
            )
            sent = True

    if sent:
        body = f"""
        <div class="hero-white-text" style="font-size:28px;margin-bottom:14px;">お問い合わせ完了！</div>
        <div class="panel-card" style="text-align:center;">
          <div style="font-size:24px;font-weight:900;line-height:1.5;margin-bottom:18px;">
            お問い合わせ\nありがとうございます！\n返信をお待ちください...\n<span style="font-size:18px;">返信はお知らせに届きます</span>
          </div>
          <a href="{url_for('notices_page')}" class="btn-primary">お知らせを確認する</a>
        </div>
        """
        return render_shell("お問い合わせ", body, user=user, active_nav="", show_pills=True)

    body = f"""
    <div class="hero-white-text">
      <div style="font-size:26px;margin-bottom:6px;">汀へのお問い合わせはこちら</div>
      <div style="font-size:16px;line-height:1.45;margin-bottom:14px;">3日以内に返信をこころがけておりますが\n返信がない場合お手数ですが\n再度お送りするか\n直接汀までおねがいします。</div>
    </div>
    <div class="panel-card">
      <form method="post">
        <label class="field-label" for="username">ユーザー名</label>
        <input id="username" name="username" type="text" value="{user['name'] if user else ''}" placeholder="ユーザー名を入力してください。">

        <label class="field-label" for="content">お問い合わせ内容</label>
        <textarea id="content" name="content" placeholder="文字数制限なし"></textarea>

        <div class="field-sub" style="text-align:center;margin-top:12px;">汀が迷惑メッセージと判断した場合は返信いたしかねますので\nご了承ください</div>
        <div class="field-sub" style="text-align:center;font-size:15px;">返信はお知らせに届きます</div>
        <button type="submit" class="btn-primary" style="width:170px;margin:12px auto 0;">送信</button>
      </form>
    </div>
    """
    return render_shell("お問い合わせ", body, user=user, active_nav="", show_pills=True, msg=msg)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    msg = ""
    if request.method == "POST":
        pw = request.form.get("password", "")
        if pw == ADMIN_PASS:
            session["is_admin"] = True
            return redirect(url_for("admin_page"))
        msg = "パスワードが正しくありません。"
    body = """
    <div class="panel-card">
      <div class="panel-title">管理者ログイン</div>
      <form method="post">
        <label class="field-label" for="password">管理者パスワード</label>
        <input id="password" name="password" type="password" placeholder="パスワードを入力">
        <button type="submit" class="btn-primary">ログイン</button>
      </form>
    </div>
    """
    return render_shell("管理者画面", body, user=None, active_nav="", show_pills=False, msg=msg)


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin_page():
    msg = ""
    users = sb_get("users")
    items = sb_get("gacha_items")
    products = sb_get("ticket_products")
    chats = sb_get("chats")
    logs = sb_get("point_ticket_logs")
    yoyo_state = get_synced_yoyo_state()
    yoyo_pts_map = yoyo_state.get("user_points") or {}
    pickups = get_pickups_config()
    event_cfg = json.loads(get_setting("event_button", '{"label":"","url":"","start_at":"","end_at":""}') or "{}")

    selected_user_id = request.form.get("managed_user_id") or request.args.get("managed_user_id") or (str(users[0]["id"]) if users else "")

    if request.method == "POST":
        section = request.form.get("section", "")

        if section == "login_code":
            listener_name = (request.form.get("listener_name") or "").strip()
            regen = request.form.get("regen") == "1"
            if listener_name:
                found = next((u for u in users if (u.get("name") or "").strip() == listener_name), None)
                synced_pt = int(yoyo_pts_map.get(listener_name, 1000))
                code = f"YOYO-{random.randint(1000, 9999)}"
                if found:
                    new_code = code if regen or not found.get("pin") else str(found.get("pin"))
                    sb_patch("users", {"id": f"eq.{found['id']}"}, {"pin": new_code, "token": new_code, "points": synced_pt})
                    msg = f"{listener_name} さんのログインコード：{new_code}（同期ポイント：{synced_pt}p）"
                else:
                    sb_insert(
                        "users",
                        {
                            "name": listener_name,
                            "pin": code,
                            "token": code,
                            "points": synced_pt,
                            "tickets": 0,
                        },
                    )
                    msg = f"{listener_name} さんを登録し、ログインコード {code}（{synced_pt}p）を発行しました。"
                users = sb_get("users")

        elif section == "delete_code_user":
            target_uid = request.form.get("user_id")
            if target_uid:
                target_u = next((u for u in users if str(u.get("id")) == str(target_uid)), None)
                sb_delete("users", {"id": f"eq.{target_uid}"})
                users = sb_get("users")
                msg = f"「{target_u.get('name', 'ユーザー')}」のログインコード・ユーザー情報を削除しました。"

        elif section == "pickup_save":
            p_slot = request.form.get("pickup_slot", "1")
            if p_slot not in ("1", "2", "3"):
                p_slot = "1"
            existing_img = pickups.get(p_slot, {}).get("image", "")
            new_img = (request.form.get("pickup_image") or "").strip() or existing_img
            pickups[p_slot] = {
                "title": (request.form.get("pickup_title") or f"Pick UP {p_slot}").strip(),
                "period": (request.form.get("pickup_period") or "").strip(),
                "image": new_img,
            }
            set_setting("pickups_config", json.dumps(pickups, ensure_ascii=False))
            for it in items:
                if str(it.get("pickup", "1")) == p_slot:
                    w_val = request.form.get(f"weight_{it['id']}")
                    if w_val is not None and str(w_val).isdigit():
                        sb_patch("gacha_items", {"id": f"eq.{it['id']}"}, {"weight": max(1, int(w_val))})
            items = sb_get("gacha_items")
            msg = f"Pick UP {p_slot} の設定を保存・反映しました。"

        elif section == "item_add":
            p_slot = int(request.form.get("pickup_slot", "1"))
            item_name = (request.form.get("item_name") or "").strip()
            rarity = (request.form.get("rarity") or "R").strip()
            weight = max(1, int(request.form.get("weight") or 10))
            tier = "hit" if rarity.upper() in ("SSR", "UR", "当たり") else ("normal" if rarity.upper() in ("SR", "通常") else "miss")
            if item_name:
                sb_insert(
                    "gacha_items",
                    {
                        "pickup": p_slot,
                        "name": item_name,
                        "rarity": rarity,
                        "tier": tier,
                        "weight": weight,
                        "description": rarity,
                        "exchange_cost": 1,
                    },
                )
                items = sb_get("gacha_items")
                msg = f"景品「{item_name}」を追加しました。"

        elif section == "ticket_product_add":
            title_p = (request.form.get("prod_title") or "").strip()
            desc_p = (request.form.get("prod_desc") or "").strip()
            cost_p = max(1, int(request.form.get("prod_cost") or 1))
            img_p = (request.form.get("prod_image") or "").strip()
            req_chat = request.form.get("requires_chat") == "1"
            if title_p:
                sb_insert(
                    "ticket_products",
                    {
                        "title": title_p,
                        "description": desc_p,
                        "cost": cost_p,
                        "image": img_p,
                        "requires_chat": req_chat,
                    },
                )
                products = sb_get("ticket_products")
                msg = f"交換商品「{title_p}」を登録しました。"

        elif section == "notice_add":
            n_title = (request.form.get("notice_title") or "").strip()
            n_date = (request.form.get("notice_date") or "").strip()
            n_body = (request.form.get("notice_body") or "").strip()
            n_img = (request.form.get("notice_image") or "").strip()
            n_users = request.form.getlist("target_users")
            grant_pts = int(request.form.get("grant_points") or 0)
            grant_tkts = int(request.form.get("grant_tickets") or 0)

            if n_title or n_body or grant_pts != 0 or grant_tkts != 0:
                sb_insert(
                    "announcements",
                    {
                        "title": n_title or "お知らせ",
                        "date_label": n_date,
                        "body": n_body,
                        "image": n_img,
                        "target_users": n_users,
                        "points_grant": grant_pts,
                        "tickets_grant": grant_tkts,
                    },
                )
                if n_users and (grant_pts != 0 or grant_tkts != 0):
                    for uid_str in n_users:
                        u_obj = next((u for u in users if str(u.get("id")) == str(uid_str)), None)
                        if u_obj:
                            new_p = max(0, int(u_obj.get("points", 0)) + grant_pts)
                            new_t = max(0, int(u_obj.get("tickets", 0)) + grant_tkts)
                            sb_patch("users", {"id": f"eq.{u_obj['id']}"}, {"points": new_p, "tickets": new_t})
                            record_history(
                                u_obj["id"],
                                "both",
                                "earn" if (grant_pts >= 0 and grant_tkts >= 0) else "use",
                                amount_points=grant_pts,
                                amount_tickets=grant_tkts,
                                detail=f"お知らせ配布：{n_title or 'お知らせ'}",
                            )
                    users = sb_get("users")
                    logs = sb_get("point_ticket_logs")
                msg = "お知らせを保存・反映しました。"

        elif section == "user_adjust":
            target_uid = request.form.get("managed_user_id")
            selected_user_id = str(target_uid or "")
            adj_pts = int(request.form.get("adj_points") or 0)
            adj_tkts = int(request.form.get("adj_tickets") or 0)
            reason = (request.form.get("adj_reason") or "管理者調整").strip()
            u_obj = next((u for u in users if str(u.get("id")) == str(target_uid)), None)
            if u_obj and (adj_pts != 0 or adj_tkts != 0):
                new_p = max(0, int(u_obj.get("points", 0)) + adj_pts)
                new_t = max(0, int(u_obj.get("tickets", 0)) + adj_tkts)
                sb_patch("users", {"id": f"eq.{u_obj['id']}"}, {"points": new_p, "tickets": new_t})
                record_history(
                    u_obj["id"],
                    "both",
                    "earn" if (adj_pts > 0 or adj_tkts > 0) else "use",
                    amount_points=adj_pts,
                    amount_tickets=adj_tkts,
                    detail=reason,
                )
                users = sb_get("users")
                logs = sb_get("point_ticket_logs")
                msg = f"{u_obj.get('name')} さんのポイント・チケットを更新し、履歴に記録しました。"

        elif section == "event_button_save":
            event_cfg = {
                "label": (request.form.get("event_label") or "").strip(),
                "url": (request.form.get("event_url") or "").strip(),
                "start_at": (request.form.get("event_start") or "").strip(),
                "end_at": (request.form.get("event_end") or "").strip(),
            }
            set_setting("event_button", json.dumps(event_cfg, ensure_ascii=False))
            msg = "期間限定イベントボタンの設定を反映しました。"

    listener_names = list(
        dict.fromkeys(
            list(yoyo_state.get("known_users") or [])
            + list(yoyo_pts_map.keys())
            + [u.get("name", "") for u in users if u.get("name")]
        )
    )
    listener_opts = "".join([f'<option value="{name}">{name}（{yoyo_pts_map.get(name, 0)}p）</option>' for name in listener_names])

    code_list_html = ""
    for u in users:
        uid_val = u.get("id")
        code_list_html += f"""
        <div class="list-item-box" style="display:flex;align-items:center;justify-content:space-between;gap:10px;">
          <div>
            <strong>{u.get('name','')}</strong> / コード: <code>{u.get('pin','')}</code>
            <div style="font-size:12px;color:#475569;">ポイント: {u.get('points',0)}p / チケット: {u.get('tickets',0)}枚</div>
          </div>
          <form method="post" style="margin:0;">
            <input type="hidden" name="section" value="delete_code_user">
            <input type="hidden" name="user_id" value="{uid_val}">
            <button type="submit" class="btn-danger">削除</button>
          </form>
        </div>
        """
    if not code_list_html:
        code_list_html = '<div class="list-item-box">ログインコード生成済みユーザーはまだありません。</div>'

    active_slot = request.form.get("pickup_slot") or request.args.get("pickup_slot") or "1"
    if active_slot not in ("1", "2", "3"):
        active_slot = "1"
    slot_cfg = pickups.get(active_slot, {})
    slot_items = [it for it in items if str(it.get("pickup", "1")) == active_slot]
    slot_items_html = "".join(
        [
            f"""
            <div class="list-item-box" style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
              <div><strong>{it.get('name','')}</strong> ({it.get('rarity','R')})</div>
              <div style="display:flex;align-items:center;gap:6px;">
                <input type="number" name="weight_{it['id']}" value="{it.get('weight',10)}" style="width:78px;padding:6px 8px;">
                <span>%</span>
              </div>
            </div>
            """
            for it in slot_items
        ]
    ) or '<div class="list-item-box">この枠の景品はまだありません。</div>'

    prod_list_html = "".join(
        [
            f'<div class="list-item-box"><strong>{p.get("title","")}</strong>（{p.get("cost",1)}枚 / チャット:{"あり" if p.get("requires_chat") else "なし"}）</div>'
            for p in products
        ]
    ) or '<div class="list-item-box">登録済み商品はありません。</div>'

    user_checks_html = "".join(
        [
            f'<label style="display:inline-block;margin-right:10px;font-weight:700;"><input type="checkbox" name="target_users" value="{u.get("id")}"> {u.get("name","")}</label>'
            for u in users
        ]
    ) or '<div style="font-size:13px;color:#475569;">対象ユーザーがまだいません。</div>'

    manage_opts = "".join(
        [
            f'<option value="{u.get("id")}" {"selected" if str(u.get("id"))==str(selected_user_id) else ""}>{u.get("name","")}（{u.get("points",0)}p / {u.get("tickets",0)}枚）</option>'
            for u in users
        ]
    )
    user_logs = [l for l in reversed(logs) if str(l.get("user_id")) == str(selected_user_id)]
    user_logs_html = "".join(
        [
            f"""
            <div class="list-item-box">
              <div style="font-size:12px;color:#475569;">{l.get('created_at','')}</div>
              <div style="font-weight:800;">{l.get('detail','')}</div>
              <div style="font-size:13px;">ポイント変動: {int(l.get('points_delta',0)):+d}p / チケット変動: {int(l.get('tickets_delta',0)):+d}枚</div>
            </div>
            """
            for l in user_logs
        ]
    ) or '<div class="list-item-box">このユーザーの履歴はまだありません。</div>'

    chat_links_html = "".join(
        [
            f'<div class="list-item-box" style="display:flex;justify-content:space-between;align-items:center;"><span>{c.get("user_name","ユーザー")}（{c.get("product_title","")}）{" [ユーザー非表示中]" if c.get("hidden_for_user") else ""}</span><a href="{url_for("chat_room_page", chat_id=c.get("id"))}">開く</a></div>'
            for c in reversed(chats)
        ]
    ) or '<div class="list-item-box">チャットルームはまだありません。</div>'

    body = f"""
    <div class="panel-card">
      <div class="panel-title">ログインコード生成\n&\n紐づけ一覧</div>
      <form method="post">
        <input type="hidden" name="section" value="login_code">
        <label class="field-label" for="listener_select">同期リスナーを選択（ヨヨ登録リスナー）</label>
        <select id="listener_select" name="listener_select" onchange="document.getElementById('listener_name').value=this.value;">
          <option value="">同期リスナーを選択</option>
          {listener_opts}
        </select>

        <label class="field-label" for="listener_name">またはリスナー名を入力</label>
        <input id="listener_name" name="listener_name" type="text" placeholder="リスナー名を入力">

        <label class="field-label" for="regen_check">再生成オプション</label>
        <label id="regen_check" style="display:flex;align-items:center;gap:8px;font-weight:800;">
          <input type="checkbox" name="regen" value="1"> 既存コードを再生成する
        </label>
        <button type="submit" class="btn-blue">ログインコードを生成</button>
      </form>

      <div style="margin-top:14px;">
        <div class="field-sub">ログインコード生成済みユーザー一覧</div>
        {code_list_html}
      </div>
    </div>

    <div class="panel-card">
      <div class="panel-title">ユーザー個別管理＆履歴</div>
      <form method="post">
        <input type="hidden" name="section" value="user_adjust">
        <label class="field-label" for="managed_user_select">対象ユーザーを選択</label>
        <select id="managed_user_select" name="managed_user_id" onchange="location.href='{url_for('admin_page')}?managed_user_id=' + this.value;">
          {manage_opts or '<option value="">ユーザーなし</option>'}
        </select>

        <label class="field-label" for="adj_points">ポイント増減（例: +500 または -100）</label>
        <input id="adj_points" name="adj_points" type="number" value="0">

        <label class="field-label" for="adj_tickets">チケット増減（例: +1 または -1）</label>
        <input id="adj_tickets" name="adj_tickets" type="number" value="0">

        <label class="field-label" for="adj_reason">増減理由・メモ</label>
        <input id="adj_reason" name="adj_reason" type="text" placeholder="例: 配信ギフト反映 / 景品交換">

        <button type="submit" class="btn-blue">ポイント・チケットを反映して履歴保存</button>
      </form>

      <div style="margin-top:14px;">
        <div class="field-sub">選択中ユーザーのポイント・チケット利用/獲得履歴</div>
        {user_logs_html}
      </div>
    </div>

    <div class="panel-card">
      <div class="panel-title">ピックアップガチャ設定</div>
      <form method="post">
        <input type="hidden" name="section" value="pickup_save">
        <label class="field-label" for="pickup_slot_select">対象ピックアップ枠</label>
        <select id="pickup_slot_select" name="pickup_slot" onchange="this.form.submit();">
          <option value="1" {"selected" if active_slot=="1" else ""}>Pick UP 1</option>
          <option value="2" {"selected" if active_slot=="2" else ""}>Pick UP 2</option>
          <option value="3" {"selected" if active_slot=="3" else ""}>Pick UP 3</option>
        </select>

        <label class="field-label" for="pickup_title">枠名</label>
        <input id="pickup_title" type="text" name="pickup_title" value="{slot_cfg.get('title','')}" placeholder="枠名">

        <label class="field-label" for="pickup_period">開催期間</label>
        <input id="pickup_period" type="text" name="pickup_period" value="{slot_cfg.get('period','')}" placeholder="開催期間">

        <label class="field-label" for="pickup_image_file">ピックアップ画像（ファイル選択）</label>
        <input id="pickup_image_file" type="file" accept="image/*">
        <input id="pickup_image" type="hidden" name="pickup_image" value="{slot_cfg.get('image','')}">

        <div class="panel-title" style="font-size:20px;">景品一覧・排出確率</div>
        {slot_items_html}
        <button type="submit" class="btn-blue">保存・反映</button>
      </form>

      <form method="post" style="margin-top:18px;border-top:2px solid #93c5fd;padding-top:12px;">
        <input type="hidden" name="section" value="item_add">
        <input type="hidden" name="pickup_slot" value="{active_slot}">
        <div class="panel-title" style="font-size:20px;">景品追加</div>

        <label class="field-label" for="new_item_name">景品名</label>
        <input id="new_item_name" type="text" name="item_name" placeholder="景品名">

        <label class="field-label" for="new_item_rarity">レアリティ</label>
        <input id="new_item_rarity" type="text" name="rarity" placeholder="例: SSR / SR / R">

        <label class="field-label" for="new_item_weight">排出確率</label>
        <input id="new_item_weight" type="number" name="weight" value="10" placeholder="排出確率">

        <button type="submit" class="btn-blue">景品を追加</button>
      </form>
    </div>

    <div class="panel-card">
      <div class="panel-title">チケット交換所\n商品登録</div>
      <form method="post">
        <input type="hidden" name="section" value="ticket_product_add">

        <label class="field-label" for="prod_image_file">商品画像（ファイル選択）</label>
        <input id="prod_image_file" type="file" accept="image/*">
        <input id="prod_image" type="hidden" name="prod_image" value="">

        <label class="field-label" for="prod_title">商品名</label>
        <input id="prod_title" type="text" name="prod_title" placeholder="商品名">

        <label class="field-label" for="prod_desc">商品説明</label>
        <input id="prod_desc" type="text" name="prod_desc" placeholder="商品説明">

        <label class="field-label" for="prod_cost">必要チケット数</label>
        <input id="prod_cost" type="number" name="prod_cost" value="1" placeholder="必要チケット数">

        <label class="field-label" for="prod_chat_check">チャット連動</label>
        <label id="prod_chat_check" style="display:flex;align-items:center;gap:8px;font-weight:800;">
          <input type="checkbox" name="requires_chat" value="1"> チャットが必要（景品交換時にチャット開始）
        </label>
        <button type="submit" class="btn-blue">保存・反映</button>
      </form>
      <div style="margin-top:14px;">
        <div class="panel-title" style="font-size:20px;">登録済み商品一覧</div>
        {prod_list_html}
      </div>
    </div>

    <div class="panel-card">
      <div class="panel-title">お知らせの追加</div>
      <form method="post">
        <input type="hidden" name="section" value="notice_add">

        <label class="field-label" for="notice_title">お知らせタイトル</label>
        <input id="notice_title" type="text" name="notice_title" placeholder="お知らせタイトル">

        <label class="field-label" for="notice_date">日付</label>
        <input id="notice_date" type="text" name="notice_date" placeholder="例: 2026-12-17">

        <label class="field-label" for="notice_body">お知らせ本文</label>
        <input id="notice_body" type="text" name="notice_body" placeholder="お知らせ本文">

        <label class="field-label" for="notice_image_file">お知らせ画像（ファイル選択）</label>
        <input id="notice_image_file" type="file" accept="image/*">
        <input id="notice_image" type="hidden" name="notice_image" value="">

        <label class="field-label">配布対象ユーザーを選択（個人へ配布する場合はチェック）</label>
        <div>{user_checks_html}</div>

        <label class="field-label" for="grant_points">ポイント入力欄（加算するポイント数）</label>
        <input id="grant_points" type="number" name="grant_points" value="0" placeholder="0">

        <label class="field-label" for="grant_tickets">チケット入力欄（加算するチケット数）</label>
        <input id="grant_tickets" type="number" name="grant_tickets" value="0" placeholder="0">

        <button type="submit" class="btn-blue">お知らせを送信・反映</button>
      </form>
    </div>

    <div class="panel-card">
      <div class="panel-title">期間限定イベント\nボタン設置</div>
      <form method="post">
        <input type="hidden" name="section" value="event_button_save">

        <label class="field-label" for="event_label">ボタン表示名</label>
        <input id="event_label" type="text" name="event_label" value="{event_cfg.get('label','')}" placeholder="ボタン表示名">

        <label class="field-label" for="event_url">とび先URL</label>
        <input id="event_url" type="text" name="event_url" value="{event_cfg.get('url','')}" placeholder="https://...">

        <label class="field-label" for="event_start">表示開始日時</label>
        <input id="event_start" type="datetime-local" name="event_start" value="{event_cfg.get('start_at','')}">

        <label class="field-label" for="event_end">表示終了日時</label>
        <input id="event_end" type="datetime-local" name="event_end" value="{event_cfg.get('end_at','')}">

        <button type="submit" class="btn-blue">反映</button>
      </form>
    </div>

    <div class="panel-card">
      <div class="panel-title">チャット</div>
      <a href="{url_for('chat_list_page')}" class="btn-blue">チャット一覧へ</a>
      <div style="margin-top:12px;">
        <div class="field-sub">チャットルーム一覧</div>
        {chat_links_html}
      </div>
    </div>
    """
    return render_shell("管理者画面", body, user=None, active_nav="", show_pills=False, msg=msg)


@app.route("/health")
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5050"))
    app.run(host="0.0.0.0", port=port, debug=False)
