from datetime import datetime, timedelta
from functools import wraps
import hashlib
import json
import os
import random
import string
from flask import (
    Flask,
    jsonify,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
)
import requests

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "yoyo-gatya-secret-key-2026")
app.permanent_session_lifetime = timedelta(days=180)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "miwa-admin")
SYNC_TOKEN = os.environ.get("SYNC_TOKEN", "yoyo-sync-secret-2026")

DEFAULT_SLIDES = [
    {
        "id": 1,
        "tab_label": "PU 1",
        "period": "12/13 〜 12/20",
        "image_url": "/static/pickup1.png",
        "caption": "ピックアップ1 画像",
    },
    {
        "id": 2,
        "tab_label": "PU 2",
        "period": "12/21 〜 12/28",
        "image_url": "/static/pickup2.png",
        "caption": "ピックアップ2 画像",
    },
]

DEFAULT_PRIZES = [
    {"id": 1, "name": "SSR 限定アクスタ", "rarity": "SSR", "tier": "hit", "weight": 8, "image_url": ""},
    {"id": 2, "name": "SR ブロマイド", "rarity": "SR", "tier": "normal", "weight": 22, "image_url": ""},
    {"id": 3, "name": "R 缶バッジ", "rarity": "R", "tier": "normal", "weight": 35, "image_url": ""},
    {"id": 4, "name": "N ステッカー", "rarity": "N", "tier": "miss", "weight": 35, "image_url": ""},
]

DEFAULT_TICKET_ITEMS = [
    {"id": 1, "title": "限定ボイス", "desc": "チケットで交換できる特典ボイスです。", "cost": 3, "need_chat": False},
    {"id": 2, "title": "個別メッセージ枠", "desc": "交換後に管理者とチャットでやり取りできます。", "cost": 10, "need_chat": True},
]

DEFAULT_ANNOUNCEMENTS = [
    {
        "id": 1,
        "title": "初配信日決定!",
        "date": "2026年12月20日",
        "body": "初配信の日程が決定しました！当日はガチャ企画も予定しています。",
        "target": "all",
    },
    {
        "id": 2,
        "title": "枠回り開始!",
        "date": "2026年12月15日",
        "body": "配信枠回りを開始しました。参加ポイントはログインコードで反映されます。",
        "target": "all",
    },
    {
        "id": 3,
        "title": "ヨヨの開発に苦戦する...",
        "date": "2026年12月10日",
        "body": "スマホでも見やすく遊べるように調整を進めています。",
        "target": "all",
    },
]


def hash_pw(raw_pw: str) -> str:
    return hashlib.sha256((raw_pw or "").encode("utf-8")).hexdigest()


def sb_headers():
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def sb_configured():
    return bool(SUPABASE_URL and SUPABASE_KEY)


def sb_get(table, params=None):
    if not sb_configured():
        return None
    try:
        url = f"{SUPABASE_URL}/rest/v1/{table}"
        res = requests.get(url, headers=sb_headers(), params=params or {}, timeout=10)
        if res.status_code == 200:
            return res.json()
    except requests.RequestException:
        pass
    return None


def sb_patch(table, match_col, match_val, payload):
    if not sb_configured():
        return None
    try:
        url = f"{SUPABASE_URL}/rest/v1/{table}"
        params = {match_col: f"eq.{match_val}"}
        res = requests.patch(url, headers=sb_headers(), params=params, json=payload, timeout=10)
        if res.status_code in (200, 204):
            return res.json() if res.text else []
    except requests.RequestException:
        pass
    return None


def sb_post(table, payload):
    if not sb_configured():
        return None
    try:
        url = f"{SUPABASE_URL}/rest/v1/{table}"
        res = requests.post(url, headers=sb_headers(), json=payload, timeout=10)
        if res.status_code in (200, 201):
            return res.json() if res.text else []
    except requests.RequestException:
        pass
    return None


def get_app_settings():
    settings = {
        "loading_gif_url": session.get("loading_gif_url", ""),
        "pickup1_period": session.get("pickup1_period", "12/13 〜 12/20"),
        "pickup2_period": session.get("pickup2_period", "12/21 〜 12/28"),
    }
    rows = sb_get("app_settings", {"select": "*"})
    if rows:
        for r in rows:
            k = r.get("key")
            v = r.get("value", "")
            if k in settings and v:
                settings[k] = v
    return settings


def save_app_setting(key: str, value: str):
    session[key] = value
    if not sb_configured():
        return
    existing = sb_get("app_settings", {"key": f"eq.{key}", "select": "*"})
    if existing:
        sb_patch("app_settings", "key", key, {"value": value})
    else:
        sb_post("app_settings", {"key": key, "value": value})


def get_synced_yoyo_state():
    if sb_configured():
        rows = sb_get("app_settings", {"key": "eq.yoyo_synced_state", "select": "*"})
        if rows and rows[0].get("value"):
            try:
                return json.loads(rows[0]["value"])
            except Exception:
                pass
    return session.get(
        "yoyo_synced_state",
        {
            "known_users": [],
            "user_points": {},
            "user_registered_dates": {},
            "recent_memories": [],
            "synced_at": "",
        },
    )


def save_synced_yoyo_state(state_obj: dict):
    session["yoyo_synced_state"] = state_obj
    if sb_configured():
        serialized = json.dumps(state_obj, ensure_ascii=False)
        existing = sb_get("app_settings", {"key": "eq.yoyo_synced_state", "select": "*"})
        if existing:
            sb_patch("app_settings", "key", "yoyo_synced_state", {"value": serialized})
        else:
            sb_post("app_settings", {"key": "yoyo_synced_state", "value": serialized})


def get_issued_codes():
    if sb_configured():
        rows = sb_get("app_settings", {"key": "eq.issued_login_codes", "select": "*"})
        if rows and rows[0].get("value"):
            try:
                parsed = json.loads(rows[0]["value"])
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    local_codes = session.get("issued_login_codes")
    if isinstance(local_codes, dict):
        return local_codes
    return {}


def save_issued_codes(codes_map: dict):
    session["issued_login_codes"] = codes_map
    if sb_configured():
        serialized = json.dumps(codes_map, ensure_ascii=False)
        existing = sb_get("app_settings", {"key": "eq.issued_login_codes", "select": "*"})
        if existing:
            sb_patch("app_settings", "key", "issued_login_codes", {"value": serialized})
        else:
            sb_post("app_settings", {"key": "issued_login_codes", "value": serialized})


def generate_unique_code(existing_codes: dict) -> str:
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(100):
        suffix = "".join(random.choices(alphabet, k=6))
        cand = f"YOYO-{suffix}"
        if cand not in existing_codes:
            return cand
    return f"YOYO-{random.randint(100000, 999999)}"


def issue_or_update_code_for_listener(listener_name: str, force_new: bool = False):
    clean_name = (listener_name or "").strip()
    if not clean_name:
        return None
    synced = get_synced_yoyo_state()
    synced_pts = synced.get("user_points") or {}
    pt_val = max(0, int(synced_pts.get(clean_name, 0) or 0))

    codes_map = dict(get_issued_codes())
    existing_code = None
    for code_str, info in codes_map.items():
        if (info or {}).get("listener_name") == clean_name:
            existing_code = code_str
            break

    if existing_code and not force_new:
        code_to_use = existing_code
    else:
        if existing_code and force_new:
            del codes_map[existing_code]
        code_to_use = generate_unique_code(codes_map)

    codes_map[code_to_use] = {
        "code": code_to_use,
        "listener_name": clean_name,
        "points": pt_val,
        "tickets": 0,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    save_issued_codes(codes_map)
    return codes_map[code_to_use]


def get_slides():
    st = get_app_settings()
    return [
        {
            "id": 1,
            "tab_label": "PU 1",
            "period": st["pickup1_period"],
            "image_url": "/static/pickup1.png",
            "caption": "ピックアップ1 画像",
        },
        {
            "id": 2,
            "tab_label": "PU 2",
            "period": st["pickup2_period"],
            "image_url": "/static/pickup2.png",
            "caption": "ピックアップ2 画像",
        },
    ]


def lookup_login_code(code: str):
    clean = (code or "").strip().upper()
    if not clean:
        return None

    issued = get_issued_codes()
    if clean in issued:
        entry = dict(issued[clean])
        listener_name = entry.get("listener_name")
        if listener_name:
            synced_pts = get_synced_yoyo_state().get("user_points") or {}
            if listener_name in synced_pts:
                entry["points"] = max(0, int(synced_pts.get(listener_name, 0) or 0))
        return entry

    rows = sb_get("point_codes", {"code": f"eq.{clean}", "select": "*"})
    if rows and len(rows) > 0:
        return rows[0]
    local_codes = session.get("point_codes", {})
    if clean in local_codes:
        return local_codes[clean]
    return None


def record_gift_memory(
    target_username: str,
    login_code: str,
    gift_name: str,
    points_add: int,
    tickets_add: int,
    note: str = "",
):
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    memory_entry = {
        "username": target_username,
        "login_code": login_code,
        "gift_name": gift_name or "ギフト記録",
        "points": int(points_add),
        "tickets": int(tickets_add),
        "note": note,
        "recorded_at": now_str,
    }
    mem_list = list(session.get("gift_memories", []))
    mem_list.insert(0, memory_entry)
    session["gift_memories"] = mem_list[:100]

    if sb_configured():
        sb_post(
            "gift_logs",
            {
                "gift_name": memory_entry["gift_name"],
                "points": int(points_add),
            },
        )

    matched_username = target_username
    if not matched_username and login_code:
        code_row = lookup_login_code(login_code)
        if code_row and code_row.get("username"):
            matched_username = code_row.get("username")

    if matched_username:
        rows = sb_get("users", {"username": f"eq.{matched_username}", "select": "*"})
        if rows:
            cur = rows[0]
            new_p = int(cur.get("points", 0) or 0) + int(points_add)
            new_t = int(cur.get("tickets", 0) or 0) + int(tickets_add)
            new_m = int(cur.get("monthly_points", 0) or 0) + max(0, int(points_add))
            sb_patch(
                "users",
                "username",
                matched_username,
                {"points": new_p, "tickets": new_t, "monthly_points": new_m},
            )
        current_u = get_current_user()
        if current_u and current_u.get("username") == matched_username:
            current_u["points"] = int(current_u.get("points", 0) or 0) + int(points_add)
            current_u["tickets"] = int(current_u.get("tickets", 0) or 0) + int(tickets_add)
            current_u["total_points"] = int(current_u.get("total_points", 0) or 0) + max(0, int(points_add))
            gifts = list(current_u.get("gifts") or [])
            gifts.insert(0, memory_entry)
            current_u["gifts"] = gifts[:50]
            save_user_data(current_u)


def get_current_user():
    session.permanent = True
    uid = session.get("uid")
    username = session.get("user")
    if not username:
        return None

    rows = sb_get("users", {"username": f"eq.{username}", "select": "*"})
    if rows and len(rows) > 0:
        u = rows[0]
        u.setdefault("points", 0)
        u.setdefault("tickets", 0)
        u.setdefault("total_points", int(u.get("points", 0) or 0))
        u.setdefault("login_code", session.get("login_code", ""))
        u.setdefault("linked_listener", session.get("linked_listener", ""))
        u.setdefault("icon_url", session.get("icon_url", ""))
        u.setdefault("collection", [])
        u.setdefault("history", [])
        u.setdefault("gifts", session.get("fb_gifts", []))
        return u

    pts = int(session.get("fb_points", 0))
    return {
        "id": uid or username,
        "username": username,
        "login_code": session.get("login_code", ""),
        "linked_listener": session.get("linked_listener", ""),
        "points": pts,
        "tickets": int(session.get("fb_tickets", 0)),
        "total_points": int(session.get("fb_total_points", pts)),
        "icon_url": session.get("icon_url", ""),
        "collection": session.get("fb_collection", []),
        "history": session.get("fb_history", []),
        "gifts": session.get("fb_gifts", []),
    }


def save_user_data(user_obj: dict):
    session.permanent = True
    session["user"] = user_obj["username"]
    session["login_code"] = user_obj.get("login_code", "")
    session["linked_listener"] = user_obj.get("linked_listener", "")
    session["icon_url"] = user_obj.get("icon_url", "")
    session["fb_points"] = int(user_obj.get("points", 0))
    session["fb_tickets"] = int(user_obj.get("tickets", 0))
    session["fb_total_points"] = int(user_obj.get("total_points", 0))
    session["fb_collection"] = user_obj.get("collection", [])
    session["fb_history"] = user_obj.get("history", [])
    session["fb_gifts"] = user_obj.get("gifts", [])

    if sb_configured():
        sb_patch(
            "users",
            "username",
            user_obj["username"],
            {
                "points": int(user_obj.get("points", 0)),
                "tickets": int(user_obj.get("tickets", 0)),
                "monthly_points": int(user_obj.get("total_points", 0)),
                "collection": user_obj.get("collection", []),
            },
        )


def get_prizes():
    rows = sb_get("prizes", {"select": "*", "order": "id.asc"})
    if rows and len(rows) > 0:
        out = []
        for p in rows:
            out.append(
                {
                    "id": p.get("id"),
                    "name": p.get("name", "景品"),
                    "rarity": p.get("rarity", "N"),
                    "tier": p.get("tier", "normal"),
                    "weight": max(1, int(p.get("weight", 10) or 10)),
                    "image_url": p.get("image_url", ""),
                }
            )
        return out
    return DEFAULT_PRIZES


def draw_once(prizes):
    weights = [p["weight"] for p in prizes]
    return random.choices(prizes, weights=weights, k=1)[0]


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)

    return decorated


COMMON_CSS = """
<style>
  :root {
    --bg-main: linear-gradient(160deg, #0b2469 0%, #1d4ed8 52%, #60a5fa 100%);
    --card-bg: #c7dcff;
    --card-border: #67e8f9;
    --card-shadow: #4f77d4;
    --pill-bg: #9db4d8;
    --pill-text: #111827;
    --banner-bg: #c9defc;
    --banner-text: #090d16;
    --btn-bg: #c9defc;
    --btn-shadow: #fde68a;
    --nav-bg: #c4f7f9;
    --nav-text: #111827;
    --text-on-bg: #ffffff;
    --text-on-card: #090d16;
  }

  body[data-theme="candy"] {
    --bg-main: linear-gradient(160deg, #ff6fa5 0%, #ff9b71 52%, #ffd166 100%);
    --card-bg: #fff5eb;
    --card-border: #ff85b3;
    --card-shadow: #f59e0b;
    --pill-bg: #fde68a;
    --pill-text: #29151c;
    --banner-bg: #fff1d6;
    --banner-text: #29151c;
    --btn-bg: #ffe4ec;
    --btn-shadow: #fde68a;
    --nav-bg: #fef08a;
    --nav-text: #29151c;
    --text-on-bg: #ffffff;
    --text-on-card: #29151c;
  }

  body[data-theme="neon"] {
    --bg-main: linear-gradient(160deg, #090c1c 0%, #171336 52%, #2b124c 100%);
    --card-bg: #1c2340;
    --card-border: #00f5d4;
    --card-shadow: #9b5de5;
    --pill-bg: #2a335c;
    --pill-text: #f8fafc;
    --banner-bg: #26214d;
    --banner-text: #00f5d4;
    --btn-bg: #232c52;
    --btn-shadow: #00f5d4;
    --nav-bg: #312e81;
    --nav-text: #f8fafc;
    --text-on-bg: #f8fafc;
    --text-on-card: #f8fafc;
  }

  body[data-theme="pastel"] {
    --bg-main: linear-gradient(160deg, #d6d2f8 0%, #ead8f4 52%, #d4f0ea 100%);
    --card-bg: #ffffff;
    --card-border: #a5f3fc;
    --card-shadow: #c4b5fd;
    --pill-bg: #ede9fe;
    --pill-text: #231f36;
    --banner-bg: #f5f3ff;
    --banner-text: #231f36;
    --btn-bg: #ecfeff;
    --btn-shadow: #fbcfe8;
    --nav-bg: #dcfce7;
    --nav-text: #231f36;
    --text-on-bg: #231f36;
    --text-on-card: #231f36;
  }

  body[data-theme="gold"] {
    --bg-main: linear-gradient(160deg, #111524 0%, #1f2740 52%, #3b301b 100%);
    --card-bg: #faf5e6;
    --card-border: #f5c451;
    --card-shadow: #b47b1e;
    --pill-bg: #f3dfb0;
    --pill-text: #1f1b14;
    --banner-bg: #fff8e1;
    --banner-text: #1f1b14;
    --btn-bg: #fef3c7;
    --btn-shadow: #d97706;
    --nav-bg: #f3dfb0;
    --nav-text: #1f1b14;
    --text-on-bg: #fff8e7;
    --text-on-card: #1f1b14;
  }

  * {
    box-sizing: border-box;
    -webkit-tap-highlight-color: transparent;
  }

  body {
    margin: 0;
    min-height: 100vh;
    font-family: "Hiragino Kaku Gothic ProN", "Yu Gothic", "Meiryo", sans-serif;
    background: var(--bg-main);
    color: var(--text-on-bg);
    overflow-x: hidden;
    position: relative;
  }

  body::before {
    content: "";
    position: fixed;
    inset: 0;
    pointer-events: none;
    background-image:
      linear-gradient(45deg, rgba(125, 211, 252, 0.14) 2px, transparent 2px),
      linear-gradient(-45deg, rgba(125, 211, 252, 0.14) 2px, transparent 2px);
    background-size: 92px 92px;
    z-index: 0;
  }

  #customBgLayer {
    position: fixed;
    inset: 0;
    background-size: cover;
    background-position: center;
    opacity: 0.35;
    pointer-events: none;
    z-index: 0;
    display: none;
  }

  #loadingOverlay {
    position: fixed;
    inset: 0;
    z-index: 90;
    background: var(--bg-main);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 14px;
    transition: opacity 0.25s ease;
  }

  #loadingOverlay.hidden {
    opacity: 0;
    pointer-events: none;
  }

  .page-wrap {
    position: relative;
    z-index: 1;
    max-width: 540px;
    margin: 0 auto;
    min-height: 100vh;
    padding: 0 14px 128px;
  }

  .header-row {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 12px;
  }

  .arrow-banner {
    background: var(--banner-bg);
    color: var(--banner-text);
    font-size: 24px;
    font-weight: 900;
    padding: 14px 36px 14px 20px;
    clip-path: polygon(0 0, calc(100% - 28px) 0, 100% 50%, calc(100% - 28px) 100%, 0 100%);
    box-shadow: 0 4px 10px rgba(0, 0, 0, 0.22);
  }

  .stat-stack {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding-top: 8px;
  }

  .stat-pill {
    background: var(--pill-bg);
    color: var(--pill-text);
    border-radius: 999px;
    padding: 8px 16px;
    font-size: 13px;
    font-weight: 800;
    text-align: center;
    box-shadow: 0 3px 7px rgba(0, 0, 0, 0.2);
  }

  .menu-trigger-wrap {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 12px;
  }

  .hamburger-lines {
    width: 48px;
    height: 44px;
    background: transparent;
    border: none;
    cursor: pointer;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 6px 4px;
  }

  .hamburger-lines span {
    display: block;
    height: 5px;
    width: 100%;
    background: #ffffff;
    border-radius: 999px;
    box-shadow: 0 2px 4px rgba(0, 0, 0, 0.3);
  }

  .bell-badge {
    background: #ef4444;
    color: #ffffff;
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 13px;
    font-weight: 900;
    display: none;
  }

  .bell-badge.show {
    display: inline-block;
  }

  .side-backdrop {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.45);
    z-index: 60;
  }

  .side-backdrop.open {
    display: block;
  }

  .side-menu {
    position: fixed;
    top: 0;
    left: -340px;
    width: 310px;
    max-width: 85vw;
    height: 100vh;
    background: #f8fafc;
    color: #090d16;
    z-index: 70;
    padding: 20px 18px;
    overflow-y: auto;
    transition: left 0.25s ease;
    box-shadow: 4px 0 18px rgba(0, 0, 0, 0.35);
  }

  .side-menu.open {
    left: 0;
  }

  .side-close {
    background: transparent;
    border: none;
    font-size: 38px;
    line-height: 1;
    color: #60a5fa;
    cursor: pointer;
    display: block;
    margin-left: auto;
  }

  .side-item-btn {
    width: 100%;
    background: #ffffff;
    color: #090d16;
    border: 1px solid #cbd5e1;
    border-radius: 12px;
    padding: 14px 14px;
    margin-bottom: 10px;
    font-size: 17px;
    font-weight: 900;
    text-align: center;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    text-decoration: none;
  }

  .red-dot {
    width: 10px;
    height: 10px;
    border-radius: 999px;
    background: #ef4444;
    display: inline-block;
  }

  .blue-frame {
    background: var(--card-bg);
    color: var(--text-on-card);
    border: 3px solid var(--card-border);
    border-radius: 26px;
    padding: 20px 18px;
    box-shadow: 7px 9px 0 var(--card-shadow);
  }

  .gacha-stage {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    margin-top: 8px;
  }

  .slant-tabs {
    display: flex;
    flex-direction: column;
    gap: 12px;
    width: 72px;
    flex-shrink: 0;
    padding-top: 24px;
  }

  .slant-tab {
    background: #f9c5d8;
    color: #090d16;
    border: none;
    padding: 16px 6px;
    font-size: 13px;
    font-weight: 900;
    line-height: 1.35;
    cursor: pointer;
    transform: skewY(14deg);
    box-shadow: 3px 4px 0 rgba(0, 0, 0, 0.22);
  }

  .slant-tab.alt {
    background: #d8c8f5;
  }

  .slant-tab.active {
    outline: 3px solid #ffffff;
  }

  .pickup-card {
    position: relative;
    flex: 1;
    min-height: 360px;
    background: var(--card-bg);
    color: #be123c;
    border: 3px solid var(--card-border);
    border-radius: 24px;
    box-shadow: 7px 9px 0 var(--card-shadow);
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 24px;
    text-align: center;
  }

  .period-ribbon {
    position: absolute;
    top: -2px;
    right: 22px;
    background: linear-gradient(180deg, #818cf8 0%, #67e8f9 100%);
    color: #090d16;
    font-size: 13px;
    font-weight: 900;
    line-height: 1.35;
    padding: 14px 12px 22px;
    clip-path: polygon(0 0, 100% 0, 100% 80%, 50% 100%, 0 80%);
  }

  .spin-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 14px;
    margin-top: 22px;
  }

  .spin-pill {
    background: var(--btn-bg);
    color: var(--banner-text);
    border: none;
    border-radius: 999px;
    padding: 16px 10px;
    font-size: 16px;
    font-weight: 900;
    line-height: 1.4;
    cursor: pointer;
    box-shadow: 5px 6px 0 var(--btn-shadow);
  }

  .bottom-bar {
    position: fixed;
    left: 50%;
    bottom: 12px;
    transform: translateX(-50%);
    width: calc(100% - 24px);
    max-width: 516px;
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 10px;
    z-index: 40;
  }

  .bottom-btn {
    background: var(--nav-bg);
    color: var(--nav-text);
    text-decoration: none;
    border-radius: 20px;
    padding: 16px 6px;
    font-size: 14px;
    font-weight: 900;
    text-align: center;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.28);
  }

  .bottom-btn.active-tab {
    border: 3px solid transparent;
    background-image: linear-gradient(var(--nav-bg), var(--nav-bg)), linear-gradient(90deg, #fde047, #f472b6);
    background-origin: border-box;
    background-clip: padding-box, border-box;
  }

  .input-box {
    width: 100%;
    background: #ffffff;
    color: #090d16;
    border: none;
    border-radius: 14px;
    padding: 14px 16px;
    font-size: 16px;
    margin-bottom: 14px;
    box-shadow: 0 2px 6px rgba(0, 0, 0, 0.12);
  }

  .sub-panel {
    display: none;
    margin-top: 14px;
  }

  .sub-panel.open {
    display: block;
  }
</style>
"""


def render_shell(user, page_title, content_html, active_bottom="", extra_script=""):
    st = get_app_settings()
    unread_count = len(session.get("unread_notices", [1]))
    return render_template_string(
        """
<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{{ page_title }}</title>
  """ + COMMON_CSS + """
</head>
<body>
  <div id="customBgLayer"></div>
  <div id="loadingOverlay">
    {% if gif_url %}
    <img src="{{ gif_url }}" alt="ローディング" style="max-width:200px;max-height:200px;border-radius:16px;" />
    {% endif %}
    <div style="font-size:26px;font-weight:900;letter-spacing:0.08em;">LOWDING...</div>
  </div>

  <div id="sideBackdrop" class="side-backdrop" onclick="closeSideMenu()"></div>
  <aside id="sideMenu" class="side-menu">
    <button type="button" class="side-close" onclick="closeSideMenu()">×</button>
    <button type="button" class="side-item-btn" onclick="openSubPanel('customize')">画面のカスタマイズ</button>
    <a class="side-item-btn" href="{{ url_for('contact_page') }}">お問い合わせ</a>
    <a class="side-item-btn" href="{{ url_for('question_page') }}">質問箱</a>
    <a class="side-item-btn" href="{{ url_for('notices_page') }}" onclick="clearNoticeBadge()">
      <span>お知らせ</span>
      <span id="menuRedDot" class="red-dot" style="{{ '' if unread_count > 0 else 'display:none;' }}"></span>
    </a>

    <div id="panel-customize" class="sub-panel">
      <div style="font-size:15px;font-weight:900;margin-bottom:8px;">カラーテンプレート</div>
      <div style="display:grid;gap:6px;margin-bottom:14px;">
        <button type="button" class="side-item-btn" style="padding:10px;font-size:14px;" onclick="setTheme('royal')">ロイヤルブルー</button>
        <button type="button" class="side-item-btn" style="padding:10px;font-size:14px;" onclick="setTheme('candy')">ポップ＆キャンディ</button>
        <button type="button" class="side-item-btn" style="padding:10px;font-size:14px;" onclick="setTheme('neon')">ダーク＆ネオン</button>
        <button type="button" class="side-item-btn" style="padding:10px;font-size:14px;" onclick="setTheme('pastel')">パステル</button>
        <button type="button" class="side-item-btn" style="padding:10px;font-size:14px;" onclick="setTheme('gold')">ゴールド</button>
      </div>
      <div style="font-size:14px;font-weight:900;margin-bottom:6px;">画面に設定する画像（一番下）</div>
      <input type="file" id="bgFileInput" accept="image/*" style="width:100%;font-size:13px;margin-bottom:8px;" onchange="applyCustomBg(this)" />
      <button type="button" class="side-item-btn" style="padding:8px;font-size:13px;" onclick="clearCustomBg()">背景画像をリセット</button>
    </div>

    <div style="margin-top:16px;padding-top:12px;border-top:1px solid #cbd5e1;font-size:13px;">
      <a href="{{ url_for('admin_dashboard') }}" style="color:#1d4ed8;font-weight:800;text-decoration:none;">管理者画面へ</a>
    </div>
  </aside>

  <div class="page-wrap">
    <div class="header-row">
      <div class="arrow-banner">{{ page_title }}</div>
      <div class="stat-stack">
        <div class="stat-pill" id="uiPoints">所持ポイント数: {{ user.points if user else 0 }}p</div>
        <div class="stat-pill" id="uiTickets">所持チケット数: {{ user.tickets if user else 0 }}枚</div>
      </div>
    </div>

    <div class="menu-trigger-wrap">
      <button type="button" class="hamburger-lines" aria-label="メニュー" onclick="openSideMenu()">
        <span></span><span></span><span></span>
      </button>
      <span id="topBellBadge" class="bell-badge {{ 'show' if unread_count > 0 else '' }}">🔔 新着</span>
    </div>

    """ + content_html + """
  </div>

  <nav class="bottom-bar">
    <a class="bottom-btn {{ 'active-tab' if active_bottom == 'ticket' else '' }}" href="{{ url_for('ticket_page') }}">チケット交換</a>
    <a class="bottom-btn {{ 'active-tab' if active_bottom == 'book' else '' }}" href="{{ url_for('book_page') }}">図鑑</a>
    <a class="bottom-btn {{ 'active-tab' if active_bottom == 'home' else '' }}" href="{{ url_for('home_page') }}">ホーム</a>
  </nav>

  <script>
    const THEME_KEY = "yoyo_theme_v2";
    const BG_KEY = "yoyo_custom_bg_v2";

    function setTheme(name) {
      document.body.setAttribute("data-theme", name);
      try { localStorage.setItem(THEME_KEY, name); } catch (e) {}
    }

    function applyCustomBg(input) {
      const file = input.files && input.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = function(ev) {
        const dataUrl = ev.target.result;
        const layer = document.getElementById("customBgLayer");
        layer.style.backgroundImage = `url(${dataUrl})`;
        layer.style.display = "block";
        try { localStorage.setItem(BG_KEY, dataUrl); } catch (e) {}
      };
      reader.readAsDataURL(file);
    }

    function clearCustomBg() {
      const layer = document.getElementById("customBgLayer");
      layer.style.display = "none";
      layer.style.backgroundImage = "";
      try { localStorage.removeItem(BG_KEY); } catch (e) {}
    }

    function openSideMenu() {
      document.getElementById("sideBackdrop").classList.add("open");
      document.getElementById("sideMenu").classList.add("open");
    }

    function closeSideMenu() {
      document.getElementById("sideBackdrop").classList.remove("open");
      document.getElementById("sideMenu").classList.remove("open");
    }

    function openSubPanel(id) {
      document.querySelectorAll(".sub-panel").forEach(p => p.classList.remove("open"));
      const el = document.getElementById("panel-" + id);
      if (el) el.classList.add("open");
    }

    function clearNoticeBadge() {
      const bell = document.getElementById("topBellBadge");
      const dot = document.getElementById("menuRedDot");
      if (bell) bell.classList.remove("show");
      if (dot) dot.style.display = "none";
    }

    (function initAppearance() {
      try {
        const savedTheme = localStorage.getItem(THEME_KEY) || "royal";
        setTheme(savedTheme);
        const savedBg = localStorage.getItem(BG_KEY);
        if (savedBg) {
          const layer = document.getElementById("customBgLayer");
          layer.style.backgroundImage = `url(${savedBg})`;
          layer.style.display = "block";
        }
      } catch (e) {}
      setTimeout(() => {
        const ov = document.getElementById("loadingOverlay");
        if (ov) ov.classList.add("hidden");
      }, 350);
    })();
  </script>
  """ + extra_script + """
</body>
</html>
""",
        user=user,
        page_title=page_title,
        active_bottom=active_bottom,
        gif_url=st.get("loading_gif_url", ""),
        unread_count=unread_count,
    )


@app.route("/api/sync_points", methods=["POST"])
def api_sync_points():
    data = request.get_json(silent=True) or {}
    if data.get("token") != SYNC_TOKEN:
        return jsonify({"error": "invalid token"}), 403

    clean_pts = {}
    for uname, pt in (data.get("user_points") or {}).items():
        try:
            clean_pts[str(uname)] = max(0, int(pt))
        except Exception:
            clean_pts[str(uname)] = 0

    state_obj = {
        "known_users": list(data.get("known_users") or []),
        "user_points": clean_pts,
        "user_registered_dates": dict(data.get("user_registered_dates") or {}),
        "recent_memories": list(data.get("recent_memories") or [])[-30:],
        "synced_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    save_synced_yoyo_state(state_obj)

    codes_map = dict(get_issued_codes())
    codes_changed = False
    for code_str, info in codes_map.items():
        lname = (info or {}).get("listener_name")
        if lname and lname in clean_pts:
            if info.get("points") != clean_pts[lname]:
                info["points"] = clean_pts[lname]
                info["updated_at"] = state_obj["synced_at"]
                codes_changed = True
    if codes_changed:
        save_issued_codes(codes_map)

    current_u = get_current_user()
    if current_u:
        target_name = current_u.get("linked_listener") or current_u.get("username")
        if target_name in clean_pts:
            current_u["points"] = clean_pts[target_name]
            current_u["total_points"] = max(int(current_u.get("total_points", 0) or 0), clean_pts[target_name])
            save_user_data(current_u)

    return jsonify({"status": "ok", "user_count": len(clean_pts), "synced_at": state_obj["synced_at"]})


@app.route("/")
def index():
    user = get_current_user()
    if not user:
        return redirect(url_for("setup_user"))
    slides = get_slides()
    content = """
    <div class="gacha-stage">
      <div class="slant-tabs">
        <button type="button" class="slant-tab active" id="tab0" onclick="selectSlide(0)">ピックアップ1<br>画像</button>
        <button type="button" class="slant-tab alt" id="tab1" onclick="selectSlide(1)">ピックアップ2<br>画像</button>
      </div>
      <div class="pickup-card">
        <div class="period-ribbon" id="periodBadge">ピックアップ期間<br>表示</div>
        <button type="button" onclick="prevSlide()" style="position:absolute;left:8px;top:50%;transform:translateY(-50%);background:rgba(255,255,255,0.7);border:none;border-radius:999px;width:36px;height:36px;font-weight:900;cursor:pointer;">‹</button>
        <div id="slideDisplay" style="font-size:20px;font-weight:900;">ガチャの内容画像</div>
        <button type="button" onclick="nextSlide()" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);background:rgba(255,255,255,0.7);border:none;border-radius:999px;width:36px;height:36px;font-weight:900;cursor:pointer;">›</button>
      </div>
    </div>

    <div class="spin-row">
      <button type="button" class="spin-pill" onclick="runSpin(1)">1回まわす<br>100p</button>
      <button type="button" class="spin-pill" onclick="runSpin(11)">11回まわす<br>1000p</button>
    </div>

    <div id="spinResultCard" class="blue-frame" style="display:none;margin-top:18px;">
      <div id="spinResultTitle" style="font-size:17px;font-weight:900;margin-bottom:8px;"></div>
      <div id="spinResultList" style="display:flex;flex-wrap:wrap;gap:8px;"></div>
    </div>
    """
    extra_js = """
    <script>
      const SLIDES = """ + json.dumps(slides, ensure_ascii=False) + """;
      let slideIdx = 0;

      function renderSlide() {
        if (!SLIDES.length) return;
        slideIdx = ((slideIdx % SLIDES.length) + SLIDES.length) % SLIDES.length;
        const cur = SLIDES[slideIdx];
        document.getElementById("periodBadge").innerHTML = "ピックアップ期間<br>" + cur.period;
        document.getElementById("slideDisplay").innerHTML = cur.caption + "<br><span style='font-size:14px;color:#334155;'>(" + cur.period + ")</span>";
        document.getElementById("tab0").classList.toggle("active", slideIdx === 0);
        document.getElementById("tab1").classList.toggle("active", slideIdx === 1);
      }

      function selectSlide(i) { slideIdx = i; renderSlide(); }
      function prevSlide() { slideIdx -= 1; renderSlide(); }
      function nextSlide() { slideIdx += 1; renderSlide(); }

      async function runSpin(cnt) {
        const res = await fetch("/api/spin", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({count: cnt})
        });
        const data = await res.json();
        const card = document.getElementById("spinResultCard");
        card.style.display = "block";
        if (!res.ok) {
          document.getElementById("spinResultTitle").textContent = data.error || "エラーが発生しました";
          document.getElementById("spinResultList").innerHTML = "";
          return;
        }
        document.getElementById("uiPoints").textContent = "所持ポイント数: " + data.points + "p";
        document.getElementById("uiTickets").textContent = "所持チケット数: " + data.tickets + "枚";
        document.getElementById("spinResultTitle").textContent = cnt + "連 結果";
        document.getElementById("spinResultList").innerHTML = (data.results || [])
          .map(r => `<span style="background:#ffffff;color:#090d16;padding:6px 10px;border-radius:8px;font-weight:800;font-size:13px;">[${r.rarity}] ${r.name}</span>`)
          .join("");
      }

      renderSlide();
    </script>
    """
    return render_shell(user, "汀のガチャ部屋", content, active_bottom="", extra_script=extra_js)


@app.route("/setup", methods=["GET", "POST"])
def setup_user():
    msg = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = (request.form.get("password") or "").strip()
        login_code = (request.form.get("login_code") or "").strip().upper()

        if not username or not password:
            msg = "ユーザー名とパスワードを入力してください。"
        else:
            code_row = lookup_login_code(login_code)
            linked_points = int(code_row.get("points", 0)) if code_row else 0
            linked_tickets = int(code_row.get("tickets", 0)) if code_row else 0
            linked_listener = (code_row or {}).get("listener_name", "")

            session.permanent = True
            session["user"] = username
            session["pw_plain_hint"] = password
            session["login_code"] = login_code
            session["linked_listener"] = linked_listener
            session["fb_points"] = linked_points
            session["fb_tickets"] = linked_tickets
            session["fb_total_points"] = linked_points

            if sb_configured():
                existing = sb_get("users", {"username": f"eq.{username}", "select": "*"})
                if existing:
                    sb_patch(
                        "users",
                        "username",
                        username,
                        {
                            "points": linked_points if linked_listener else int(existing[0].get("points", 0)) + linked_points,
                            "tickets": int(existing[0].get("tickets", 0)) + linked_tickets,
                        },
                    )
                else:
                    sb_post(
                        "users",
                        {
                            "username": username,
                            "points": linked_points,
                            "tickets": linked_tickets,
                            "monthly_points": linked_points,
                            "collection": [],
                        },
                    )
            return redirect(url_for("index"))

    form_html = f"""
    <div style="text-align:center;font-weight:900;font-size:20px;margin-bottom:6px;text-shadow:0 2px 6px rgba(0,0,0,0.35);">
      汀のガチャ部屋へようこそ
    </div>
    <div style="text-align:center;font-weight:800;font-size:15px;line-height:1.5;margin-bottom:14px;text-shadow:0 2px 6px rgba(0,0,0,0.35);">
      1度ログインすると2度目からログインの<br>必要はありません！
    </div>
    {"<div style='background:#fef08a;color:#090d16;padding:10px;border-radius:10px;font-weight:800;margin-bottom:12px;'>" + msg + "</div>" if msg else ""}
    <form method="post" class="blue-frame">
      <div style="font-size:20px;font-weight:900;margin-bottom:6px;">ユーザー名</div>
      <input type="text" name="username" class="input-box" placeholder="好きな名前を入力してください！" required />

      <div style="font-size:20px;font-weight:900;margin-bottom:6px;">パスワード</div>
      <input type="password" name="password" class="input-box" placeholder="好きなパスワードを入力してください！" required />

      <div style="font-size:18px;font-weight:900;line-height:1.25;margin-bottom:4px;">汀からのログインコード</div>
      <div style="font-size:12px;font-weight:800;line-height:1.4;margin-bottom:8px;">
        これがないとポイントの反映ができません。<br>わからない人は汀にきいてね！
      </div>
      <input type="text" name="login_code" class="input-box" placeholder="例: YOYO-A1B2C3" />

      <div style="text-align:center;font-size:12px;font-weight:800;margin-top:8px;">↓よくわからないときはこちらから↓</div>
      <a href="{url_for('contact_page')}" style="display:block;width:70%;margin:6px auto 0;background:#ffffff;color:#2563eb;text-align:center;padding:10px;border-radius:12px;font-weight:900;text-decoration:none;">
        お問い合わせ
      </a>

      <button type="submit" style="width:100%;margin-top:16px;background:#93c5fd;color:#090d16;border:none;border-radius:12px;padding:12px;font-size:16px;font-weight:900;cursor:pointer;">
        登録してはじめる
      </button>
    </form>
    """
    return render_shell(None, "ユーザー設定画面", form_html)


@app.route("/api/spin", methods=["POST"])
def api_spin():
    user = get_current_user()
    if not user:
        return jsonify({"error": "先にユーザー設定を完了してください"}), 401
    payload = request.get_json(silent=True) or {}
    cnt = int(payload.get("count", 1) or 1)
    if cnt not in (1, 11):
        return jsonify({"error": "1回または11回を指定してください"}), 400

    cost = 100 if cnt == 1 else 1000
    pts = int(user.get("points", 0) or 0)
    if pts < cost:
        return jsonify({"error": f"ポイントが足りません（必要: {cost}p / 所持: {pts}p）"}), 400

    prizes = get_prizes()
    results = [draw_once(prizes) for _ in range(cnt)]
    earned_tickets = sum(1 for r in results if r.get("tier") == "miss")

    user["points"] = pts - cost
    user["tickets"] = int(user.get("tickets", 0) or 0) + earned_tickets
    user["total_points"] = max(int(user.get("total_points", 0) or 0), pts)
    col = list(user.get("collection") or [])
    hist = list(user.get("history") or [])
    now_str = datetime.now().strftime("%Y年%m月%d日 %H:%M")

    for r in results:
        col.append(r["name"])
        hist.insert(0, {"name": r["name"], "rarity": r["rarity"], "date": now_str})

    user["collection"] = col
    user["history"] = hist[:50]
    save_user_data(user)

    return jsonify(
        {
            "points": user["points"],
            "tickets": user["tickets"],
            "results": results,
        }
    )


@app.route("/home", methods=["GET", "POST"])
def home_page():
    user = get_current_user()
    if not user:
        return redirect(url_for("setup_user"))

    msg = ""
    if request.method == "POST":
        new_name = (request.form.get("username") or "").strip()
        new_pw = (request.form.get("password") or "").strip()
        new_icon = (request.form.get("icon_url") or "").strip()
        if new_name:
            user["username"] = new_name
            session["user"] = new_name
        if new_pw:
            user["pw_hash"] = hash_pw(new_pw)
            session["pw_plain_hint"] = new_pw
        if new_icon:
            user["icon_url"] = new_icon
            session["icon_url"] = new_icon
        save_user_data(user)
        user = get_current_user()
        msg = "ユーザー情報を更新しました（ポイント紐づけは維持されています）。"

    html = f"""
    {"<div style='background:#fef08a;color:#090d16;padding:10px;border-radius:10px;font-weight:800;margin-bottom:12px;'>" + msg + "</div>" if msg else ""}
    <div class="blue-frame">
      <div style="text-align:center;margin-bottom:12px;">
        <div style="width:96px;height:96px;border-radius:999px;background:#cbd5e1;color:#090d16;margin:0 auto 10px;display:flex;align-items:center;justify-content:center;font-size:13px;font-weight:800;overflow:hidden;">
          {f"<img src='{user.get('icon_url')}' style='width:100%;height:100%;object-fit:cover;' />" if user.get("icon_url") else "アイコン"}
        </div>
        <div style="font-size:20px;font-weight:900;">{user.get("username")}</div>
        <div style="font-size:15px;font-weight:800;margin-top:4px;">
          累計所持ポイント: {user.get("total_points", 0)}p
        </div>
        <div style="font-size:12px;font-weight:700;opacity:0.8;margin-top:2px;">
          ログインコード: {user.get("login_code") or "未設定"}
        </div>
      </div>

      <form method="post">
        <div style="font-size:14px;font-weight:900;margin-bottom:4px;">ユーザー名</div>
        <input type="text" name="username" class="input-box" value="{user.get("username", "")}" />

        <div style="font-size:14px;font-weight:900;margin-bottom:4px;">パスワード</div>
        <input type="text" name="password" class="input-box" value="{session.get("pw_plain_hint", "")}" />

        <div style="font-size:14px;font-weight:900;margin-bottom:4px;">アイコン画像URL</div>
        <input type="text" name="icon_url" class="input-box" value="{user.get("icon_url", "")}" placeholder="https://..." />

        <button type="submit" style="width:100%;background:#1d4ed8;color:#ffffff;border:none;border-radius:12px;padding:12px;font-size:15px;font-weight:900;cursor:pointer;">
          変更を保存する
        </button>
      </form>
    </div>
    """
    return render_shell(user, "ホーム", html, active_bottom="home")


@app.route("/book")
def book_page():
    user = get_current_user()
    if not user:
        return redirect(url_for("setup_user"))
    hist = list(user.get("history") or [])
    col = list(user.get("collection") or [])

    hist_rows = "".join(
        [f"<div style='font-size:13px;font-weight:800;padding:4px 0;border-bottom:1px solid rgba(0,0,0,0.08);'>{h['date']} : [{h['rarity']}] {h['name']}</div>" for h in hist]
    ) or "<div style='font-size:13px;opacity:0.75;'>まだガチャ履歴はありません。</div>"

    cards_html = "".join(
        [
            f"""
            <div style="background:#cbd5e1;border-radius:12px;padding:12px;text-align:center;">
              <div style="height:110px;display:flex;align-items:center;justify-content:center;font-weight:900;font-size:14px;">{name}</div>
              <div style="font-size:12px;font-weight:800;margin-top:6px;">獲得済み</div>
            </div>
            """
            for name in col
        ]
    ) or "<div style='grid-column:span 2;text-align:center;font-size:14px;font-weight:800;padding:16px;'>まだ獲得アイテムはありません。</div>"

    html = f"""
    <div style="text-align:center;font-size:22px;font-weight:900;margin-bottom:10px;text-shadow:0 2px 6px rgba(0,0,0,0.35);">ガチャ履歴</div>
    <div style="background:#ffffff;color:#090d16;border-radius:20px;padding:14px;max-height:140px;overflow-y:auto;margin-bottom:14px;box-shadow:0 3px 8px rgba(0,0,0,0.2);">
      {hist_rows}
    </div>
    <div style="height:2px;background:#ffffff;margin:12px 0 16px;"></div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;color:#090d16;">
      {cards_html}
    </div>
    """
    return render_shell(user, "図鑑", html, active_bottom="book")


@app.route("/tickets", methods=["GET", "POST"])
def ticket_page():
    user = get_current_user()
    if not user:
        return redirect(url_for("setup_user"))
    msg = ""
    chat_popup = False
    if request.method == "POST":
        item_id = int(request.form.get("item_id", 0) or 0)
        target = next((x for x in DEFAULT_TICKET_ITEMS if x["id"] == item_id), None)
        cur_tix = int(user.get("tickets", 0) or 0)
        if target and cur_tix >= target["cost"]:
            user["tickets"] = cur_tix - target["cost"]
            col = list(user.get("collection") or [])
            col.append(target["title"])
            user["collection"] = col
            save_user_data(user)
            user = get_current_user()
            msg = f"「{target['title']}」を交換しました！"
            if target.get("need_chat"):
                chat_popup = True
        else:
            msg = "チケットが足りません。"

    popup_html = ""
    if chat_popup:
        popup_html = """
        <div style="background:#fef08a;color:#090d16;border:2px solid #090d16;border-radius:14px;padding:14px;margin-bottom:14px;font-weight:900;">
          管理者とのチャットが必須の景品です！<br>
          <a href="/contact" style="display:inline-block;margin-top:8px;background:#2563eb;color:#ffffff;padding:8px 14px;border-radius:10px;text-decoration:none;">管理者チャットを開く</a>
        </div>
        """

    cards = "".join(
        [
            f"""
            <form method="post" style="display:grid;grid-template-columns:110px 1fr;gap:12px;align-items:center;margin-bottom:18px;">
              <input type="hidden" name="item_id" value="{it['id']}" />
              <div style="width:110px;height:110px;background:#cbd5e1;color:#090d16;border-radius:8px;display:flex;align-items:center;justify-content:center;font-weight:900;">画像</div>
              <div>
                <div style="font-size:20px;font-weight:900;">{it['title']}</div>
                <div style="font-size:13px;font-weight:800;margin:4px 0 10px;">{it['desc']}</div>
                <button type="submit" style="background:#c9defc;color:#090d16;border:none;border-radius:999px;padding:10px 18px;font-weight:900;box-shadow:3px 4px 0 #fde68a;cursor:pointer;">
                  交換する！ {it['cost']}枚
                </button>
              </div>
            </form>
            """
            for it in DEFAULT_TICKET_ITEMS
        ]
    )

    msg_banner = f"<div style='background:#fef08a;color:#090d16;padding:10px;border-radius:10px;font-weight:800;margin-bottom:12px;'>{msg}</div>" if msg else ""
    html = f"{msg_banner}{popup_html}{cards}"
    return render_shell(user, "チケット交換", html, active_bottom="ticket")


@app.route("/contact", methods=["GET", "POST"])
def contact_page():
    user = get_current_user()
    if request.method == "POST":
        sender = (request.form.get("username") or "").strip()
        body = (request.form.get("message") or "").strip()
        logs = list(session.get("inquiries", []))
        logs.append({"user": sender, "message": body, "time": datetime.now().strftime("%Y-%m-%d %H:%M")})
        session["inquiries"] = logs

        done_html = """
        <div style="text-align:center;font-size:22px;font-weight:900;margin-bottom:12px;text-shadow:0 2px 6px rgba(0,0,0,0.35);">
          お問い合わせ完了!
        </div>
        <div class="blue-frame" style="text-align:center;">
          <div style="font-size:22px;font-weight:900;line-height:1.5;margin-bottom:12px;">
            お問い合わせ<br>ありがとうございます!
          </div>
          <div style="font-size:18px;font-weight:900;line-height:1.45;">
            返信をお待ちください...<br>
            <span style="font-size:15px;">返信はお知らせに届きます</span>
          </div>
        </div>
        """
        return render_shell(user, "お問い合わせ", done_html)

    default_name = user.get("username", "") if user else ""
    form_html = f"""
    <div style="text-align:center;font-weight:900;margin-bottom:12px;line-height:1.45;text-shadow:0 2px 6px rgba(0,0,0,0.35);">
      <div style="font-size:19px;">汀へのお問い合わせはこちら</div>
      <div style="font-size:13px;">
        3日以内に返信をこころがけておりますが<br>
        返信がない場合お手数ですが<br>
        再度お送りするか<br>
        直接汀までおねがいします。
      </div>
    </div>
    <form method="post" class="blue-frame">
      <div style="font-size:20px;font-weight:900;margin-bottom:6px;">ユーザー名</div>
      <input type="text" name="username" class="input-box" value="{default_name}" placeholder="ユーザー名を入力してください。" required />

      <div style="font-size:20px;font-weight:900;margin-bottom:6px;">お問い合わせ内容</div>
      <textarea name="message" rows="6" class="input-box" placeholder="文字数制限なし" required></textarea>

      <div style="text-align:center;font-size:11px;font-weight:800;line-height:1.4;margin-bottom:6px;">
        汀が迷惑メッセージと判断した場合は返信いたしかねますので<br>ご了承ください
      </div>
      <div style="text-align:center;font-size:13px;font-weight:900;margin-bottom:10px;">
        返信はお知らせに届きます
      </div>
      <button type="submit" style="display:block;width:65%;margin:0 auto;background:#c9defc;color:#090d16;border:none;border-radius:999px;padding:12px;font-size:16px;font-weight:900;box-shadow:3px 4px 0 #fde68a;cursor:pointer;">
        送信
      </button>
    </form>
    """
    return render_shell(user, "お問い合わせ", form_html)


@app.route("/question", methods=["GET", "POST"])
def question_page():
    user = get_current_user()
    msg = ""
    if request.method == "POST":
        q_text = (request.form.get("question") or "").strip()
        reply_mode = request.form.get("reply_mode", "yes")
        qs = list(session.get("questions", []))
        qs.append({"q": q_text, "reply_mode": reply_mode})
        session["questions"] = qs
        msg = "質問を送りました！"

    html = f"""
    {"<div style='background:#fef08a;color:#090d16;padding:10px;border-radius:10px;font-weight:800;margin-bottom:12px;'>" + msg + "</div>" if msg else ""}
    <form method="post" class="blue-frame">
      <div style="font-size:19px;font-weight:900;margin-bottom:8px;">質問内容</div>
      <textarea name="question" rows="5" class="input-box" placeholder="質問を書いてね！" required></textarea>

      <div style="font-size:15px;font-weight:900;margin-bottom:6px;">返信を個人宛に希望しますか？</div>
      <select name="reply_mode" class="input-box">
        <option value="yes">はい（お知らせに届きます）</option>
        <option value="no">いいえ（配信や動画で公開します）</option>
      </select>

      <button type="submit" style="width:100%;background:#1d4ed8;color:#ffffff;border:none;border-radius:12px;padding:12px;font-size:16px;font-weight:900;cursor:pointer;">
        質問を送信する
      </button>
    </form>
    """
    return render_shell(user, "質問箱", html)


@app.route("/notices")
def notices_page():
    user = get_current_user()
    session["unread_notices"] = []
    cards = "".join(
        [
            f"""
            <div style="background:#c9defc;color:#090d16;border-radius:16px;padding:18px;margin-bottom:18px;box-shadow:5px 7px 0 #4f77d4;">
              <div style="text-align:center;font-size:21px;font-weight:900;">{n['title']}</div>
              <div style="text-align:center;font-size:16px;font-weight:800;margin:4px 0 14px;">{n['date']}</div>
              <div style="font-size:13px;font-weight:700;min-height:48px;">{n['body']}</div>
              <div style="text-align:right;font-size:17px;font-weight:900;margin-top:8px;">続きを見る</div>
            </div>
            """
            for n in DEFAULT_ANNOUNCEMENTS
        ]
    )
    return render_shell(user, "お知らせ", cards)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    user = get_current_user()
    msg = ""
    if request.method == "POST":
        if (request.form.get("password") or "") == ADMIN_PASS:
            session["is_admin"] = True
            return redirect(url_for("admin_dashboard"))
        msg = "管理者パスワードが違います。"

    html = f"""
    {"<div style='background:#fef08a;color:#090d16;padding:10px;border-radius:10px;font-weight:800;margin-bottom:12px;'>" + msg + "</div>" if msg else ""}
    <form method="post" class="blue-frame">
      <div style="font-size:18px;font-weight:900;margin-bottom:8px;">管理者パスワード</div>
      <input type="password" name="password" class="input-box" required />
      <button type="submit" style="width:100%;background:#1d4ed8;color:#ffffff;border:none;border-radius:12px;padding:12px;font-size:16px;font-weight:900;cursor:pointer;">
        ログイン
      </button>
    </form>
    """
    return render_shell(user, "管理者ログイン", html)


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin_dashboard():
    user = get_current_user()
    msg = ""
    st = get_app_settings()
    synced = get_synced_yoyo_state()

    if request.method == "POST":
        action = request.form.get("action", "")
        if action == "generate_code":
            chosen = (request.form.get("listener_name") or request.form.get("custom_listener") or "").strip()
            regen = request.form.get("regen_flag") == "1"
            rec = issue_or_update_code_for_listener(chosen, force_new=regen)
            if rec:
                msg = f"「{rec['listener_name']}」にログインコード {rec['code']}（{rec['points']}pt）を紐づけました！"
            else:
                msg = "リスナー名を選択または入力してください。"

        elif action == "grant_points":
            target = (request.form.get("target_user") or "").strip()
            login_code = (request.form.get("login_code") or "").strip().upper()
            gift_name = (request.form.get("gift_name") or "ギフト記録").strip()
            note = (request.form.get("note") or "").strip()
            pts = int(request.form.get("add_points") or 0)
            tix = int(request.form.get("add_tickets") or 0)
            if target or login_code:
                record_gift_memory(target, login_code, gift_name, pts, tix, note)
                user = get_current_user()
                msg = f"ギフト記憶「{gift_name}」を保存し、{target or login_code} に {pts}p / {tix}枚 を紐づけ反映しました。"

        elif action == "save_settings":
            save_app_setting("loading_gif_url", (request.form.get("loading_gif_url") or "").strip())
            save_app_setting("pickup1_period", (request.form.get("pickup1_period") or "").strip() or "12/13 〜 12/20")
            save_app_setting("pickup2_period", (request.form.get("pickup2_period") or "").strip() or "12/21 〜 12/28")
            st = get_app_settings()
            msg = "ローディングGIFとピックアップ期間を保存しました。"

    synced_pts = synced.get("user_points") or {}
    listener_candidates = sorted(set(list(synced.get("known_users") or []) + list(synced_pts.keys())))
    options_html = "".join(
        [f"<option value='{name}'>{name}（同期: {synced_pts.get(name, 0)}pt）</option>" for name in listener_candidates]
    )

    issued_codes = get_issued_codes()
    codes_rows = "".join(
        [
            f"<div style='font-size:12px;font-weight:800;padding:6px 0;border-bottom:1px solid rgba(0,0,0,0.1);'>"
            f"<b>{info.get('code')}</b> ← {info.get('listener_name')}（同期pt: {synced_pts.get(info.get('listener_name'), info.get('points', 0))}pt / 更新: {info.get('updated_at', '-')}）"
            f"</div>"
            for _, info in issued_codes.items()
        ]
    ) or "<div style='font-size:12px;opacity:0.75;'>まだ発行されたログインコードはありません。</div>"

    recent_memories = list(session.get("gift_memories", []))[:10]
    mem_html = "".join(
        [
            f"<div style='font-size:12px;font-weight:800;padding:6px 0;border-bottom:1px solid rgba(0,0,0,0.1);'>"
            f"[{m['recorded_at']}] 宛先: {m['username'] or '-'} / コード: {m['login_code'] or '-'} / {m['gift_name']} (+{m['points']}p, +{m['tickets']}枚)"
            f"</div>"
            for m in recent_memories
        ]
    ) or "<div style='font-size:12px;opacity:0.75;'>まだギフト記憶はありません。</div>"

    synced_rows = "".join(
        [f"<div style='font-size:12px;font-weight:800;padding:3px 0;'>{u}: {pt}pt</div>" for u, pt in synced_pts.items()]
    ) or "<div style='font-size:12px;opacity:0.75;'>まだ同期データはありません。</div>"

    html = f"""
    {"<div style='background:#fef08a;color:#090d16;padding:10px;border-radius:10px;font-weight:800;margin-bottom:12px;'>" + msg + "</div>" if msg else ""}

    <form method="post" class="blue-frame" style="margin-bottom:16px;">
      <input type="hidden" name="action" value="generate_code" />
      <div style="font-size:18px;font-weight:900;margin-bottom:8px;">ログインコード自動生成＆紐づけ</div>
      <div style="font-size:12px;font-weight:800;margin-bottom:6px;">同期済みリスナーから選択</div>
      <select name="listener_name" class="input-box">
        <option value="">-- 同期リスナーを選択 --</option>
        {options_html}
      </select>
      <div style="font-size:12px;font-weight:800;margin-bottom:6px;">またはリスナー名を直接入力</div>
      <input type="text" name="custom_listener" class="input-box" placeholder="例: しらす" />
      <label style="display:flex;align-items:center;gap:6px;font-size:13px;font-weight:800;margin-bottom:10px;">
        <input type="checkbox" name="regen_flag" value="1" />
        すでに発行済みの場合は新しいコードを再生成する
      </label>
      <button type="submit" style="width:100%;background:#1d4ed8;color:#ffffff;border:none;border-radius:12px;padding:12px;font-size:15px;font-weight:900;cursor:pointer;">
        ログインコードを生成・紐づけ
      </button>
      <div style="margin-top:12px;padding-top:10px;border-top:1px solid rgba(0,0,0,0.12);">
        <div style="font-size:14px;font-weight:900;margin-bottom:4px;">発行済みログインコード一覧</div>
        {codes_rows}
      </div>
    </form>

    <div class="blue-frame" style="margin-bottom:16px;">
      <div style="font-size:16px;font-weight:900;margin-bottom:4px;">ヨヨ同期ポイント状態</div>
      <div style="font-size:12px;font-weight:800;margin-bottom:6px;">最終同期: {synced.get("synced_at") or "未同期"}</div>
      {synced_rows}
    </div>

    <form method="post" class="blue-frame" style="margin-bottom:16px;">
      <input type="hidden" name="action" value="grant_points" />
      <div style="font-size:18px;font-weight:900;margin-bottom:8px;">ヨヨのギフト記憶・ポイント紐づけ反映</div>
      <input type="text" name="target_user" class="input-box" placeholder="対象ユーザー名（例: yoyo_fan）" />
      <input type="text" name="login_code" class="input-box" placeholder="紐づけるログインコード（任意）" />
      <input type="text" name="gift_name" class="input-box" placeholder="ギフト名・記録メモ（例: 配信ギフトA）" />
      <input type="text" name="note" class="input-box" placeholder="備考メモ（任意）" />
      <input type="number" name="add_points" class="input-box" value="1000" />
      <input type="number" name="add_tickets" class="input-box" value="1" />
      <button type="submit" style="width:100%;background:#1d4ed8;color:#ffffff;border:none;border-radius:12px;padding:12px;font-size:15px;font-weight:900;cursor:pointer;">
        ギフト記憶を保存して紐づけ反映
      </button>
    </form>

    <div class="blue-frame" style="margin-bottom:16px;">
      <div style="font-size:16px;font-weight:900;margin-bottom:6px;">直近のギフト記憶ログ</div>
      {mem_html}
    </div>

    <form method="post" class="blue-frame">
      <input type="hidden" name="action" value="save_settings" />
      <div style="font-size:18px;font-weight:900;margin-bottom:8px;">ローディングGIF＆ピックアップ期間設定</div>
      <div style="font-size:13px;font-weight:800;margin-bottom:4px;">ローディングGIF URL</div>
      <input type="text" name="loading_gif_url" class="input-box" value="{st.get("loading_gif_url", "")}" placeholder="https://.../loading.gif" />
      <div style="font-size:13px;font-weight:800;margin-bottom:4px;">ピックアップ1 期間</div>
      <input type="text" name="pickup1_period" class="input-box" value="{st.get("pickup1_period", "")}" />
      <div style="font-size:13px;font-weight:800;margin-bottom:4px;">ピックアップ2 期間</div>
      <input type="text" name="pickup2_period" class="input-box" value="{st.get("pickup2_period", "")}" />
      <button type="submit" style="width:100%;background:#1d4ed8;color:#ffffff;border:none;border-radius:12px;padding:12px;font-size:15px;font-weight:900;cursor:pointer;">
        設定を保存する
      </button>
    </form>
    """
    return render_shell(user, "管理者画面", html)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
