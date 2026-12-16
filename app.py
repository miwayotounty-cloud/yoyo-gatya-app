import base64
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

DEFAULT_PICKUPS = [
    {
        "slot": 1,
        "title": "ピックアップ1",
        "period": "12/13 〜 12/20",
        "image_data": "",
        "prizes": [
            {"id": "p1-1", "name": "SSR 限定アクスタ", "rarity": "SSR", "tier": "hit", "weight": 10},
            {"id": "p1-2", "name": "SR ブロマイド", "rarity": "SR", "tier": "normal", "weight": 25},
            {"id": "p1-3", "name": "N ステッカー", "rarity": "N", "tier": "miss", "weight": 65},
        ],
    },
    {
        "slot": 2,
        "title": "ピックアップ2",
        "period": "12/21 〜 12/28",
        "image_data": "",
        "prizes": [
            {"id": "p2-1", "name": "SSR 特別ボイス", "rarity": "SSR", "tier": "hit", "weight": 12},
            {"id": "p2-2", "name": "R 缶バッジ", "rarity": "R", "tier": "normal", "weight": 38},
            {"id": "p2-3", "name": "N チケット片", "rarity": "N", "tier": "miss", "weight": 50},
        ],
    },
    {
        "slot": 3,
        "title": "ピックアップ3",
        "period": "12/29 〜 01/05",
        "image_data": "",
        "prizes": [
            {"id": "p3-1", "name": "SSR 記念壁紙", "rarity": "SSR", "tier": "hit", "weight": 15},
            {"id": "p3-2", "name": "SR ポストカード", "rarity": "SR", "tier": "normal", "weight": 35},
            {"id": "p3-3", "name": "N スタンプ", "rarity": "N", "tier": "miss", "weight": 50},
        ],
    },
]

DEFAULT_TICKET_ITEMS = [
    {
        "id": "t-1",
        "title": "限定ボイス",
        "desc": "チケットで交換できる特典ボイスです。",
        "cost": 3,
        "need_chat": False,
        "image_data": "",
    },
    {
        "id": "t-2",
        "title": "個別メッセージ枠",
        "desc": "交換後に管理者とチャットでやり取りできます。",
        "cost": 10,
        "need_chat": True,
        "image_data": "",
    },
]

DEFAULT_ANNOUNCEMENTS = [
    {
        "id": 1,
        "title": "初配信日決定!",
        "date": "2026年12月20日",
        "body": "初配信の日程が決定しました！当日はガチャ企画も予定しています。",
    },
    {
        "id": 2,
        "title": "枠回り開始!",
        "date": "2026年12月15日",
        "body": "配信枠回りを開始しました。参加ポイントはログインコードで反映されます。",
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


def get_setting_json(key: str, default_val):
    if sb_configured():
        rows = sb_get("app_settings", {"key": f"eq.{key}", "select": "*"})
        if rows and rows[0].get("value"):
            try:
                return json.loads(rows[0]["value"])
            except Exception:
                pass
    if key in session:
        return session[key]
    return default_val


def save_setting_json(key: str, val):
    session[key] = val
    if sb_configured():
        serialized = json.dumps(val, ensure_ascii=False)
        existing = sb_get("app_settings", {"key": f"eq.{key}", "select": "*"})
        if existing:
            sb_patch("app_settings", "key", key, {"value": serialized})
        else:
            sb_post("app_settings", {"key": key, "value": serialized})


def file_to_data_url(file_storage, max_bytes=1_500_000):
    if not file_storage or not file_storage.filename:
        return None, None
    raw = file_storage.read()
    if len(raw) > max_bytes:
        return None, "画像サイズが大きすぎます（1.5MB以下にしてください）。"
    mime = file_storage.mimetype or "image/png"
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}", None


def get_pickups():
    raw = get_setting_json("pickup_gacha_slots", None)
    if not isinstance(raw, list) or len(raw) < 3:
        return [json.loads(json.dumps(x)) for x in DEFAULT_PICKUPS]
    out = []
    for idx in range(3):
        base = DEFAULT_PICKUPS[idx]
        item = raw[idx] if idx < len(raw) and isinstance(raw[idx], dict) else {}
        prizes = item.get("prizes") if isinstance(item.get("prizes"), list) else base["prizes"]
        clean_prizes = []
        for p in prizes:
            clean_prizes.append(
                {
                    "id": str(p.get("id") or f"p{idx+1}-{random.randint(1000,9999)}"),
                    "name": str(p.get("name") or "景品"),
                    "rarity": str(p.get("rarity") or "N"),
                    "tier": str(p.get("tier") or "normal"),
                    "weight": max(1, int(p.get("weight") or 10)),
                }
            )
        out.append(
            {
                "slot": idx + 1,
                "title": str(item.get("title") or base["title"]),
                "period": str(item.get("period") or base["period"]),
                "image_data": str(item.get("image_data") or ""),
                "prizes": clean_prizes,
            }
        )
    return out


def save_pickups(pickups_list):
    save_setting_json("pickup_gacha_slots", pickups_list)


def get_ticket_items():
    raw = get_setting_json("ticket_exchange_items", None)
    if isinstance(raw, list) and raw:
        return raw
    return [json.loads(json.dumps(x)) for x in DEFAULT_TICKET_ITEMS]


def save_ticket_items(items_list):
    save_setting_json("ticket_exchange_items", items_list)


def get_chat_state():
    """
    active_messages: ユーザー画面と管理画面の両方（または残っている分）に表示されるチャット
    archived_records: 管理者がユーザー画面から消去したあとも管理側記録として残すログ
    """
    default_chat = {"active_messages": [], "archived_records": []}
    raw = get_setting_json("chat_system_state", default_chat)
    if isinstance(raw, dict):
        return {
            "active_messages": list(raw.get("active_messages") or []),
            "archived_records": list(raw.get("archived_records") or []),
        }
    return default_chat


def save_chat_state(state_obj: dict):
    save_setting_json("chat_system_state", state_obj)


def append_chat_message(username: str, sender_role: str, text: str, system_auto: bool = False):
    st = get_chat_state()
    msg_item = {
        "id": f"msg-{datetime.now().strftime('%Y%m%d%H%M%S')}-{random.randint(100,999)}",
        "username": username or "ゲスト",
        "sender": sender_role,  # "user" / "admin" / "system"
        "text": text,
        "system_auto": system_auto,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    st["active_messages"].append(msg_item)
    save_chat_state(st)


def get_announcements():
    raw = get_setting_json("announcements_list", None)
    if isinstance(raw, list) and raw:
        return raw
    return list(DEFAULT_ANNOUNCEMENTS)


def save_announcements(ann_list):
    save_setting_json("announcements_list", ann_list)


def get_event_button_config():
    default_cfg = {
        "enabled": False,
        "label": "期間限定イベントへ",
        "url": "",
        "start_at": "",
        "end_at": "",
    }
    raw = get_setting_json("event_button_cfg", default_cfg)
    if isinstance(raw, dict):
        merged = dict(default_cfg)
        merged.update(raw)
        return merged
    return default_cfg


def save_event_button_config(cfg: dict):
    save_setting_json("event_button_cfg", cfg)


def is_event_button_active(cfg: dict) -> bool:
    if not cfg.get("enabled") or not (cfg.get("url") or "").strip():
        return False
    now = datetime.now()
    start_str = (cfg.get("start_at") or "").strip()
    end_str = (cfg.get("end_at") or "").strip()

    def _parse_dt(s):
        for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue
        return None

    if start_str:
        dt_s = _parse_dt(start_str)
        if dt_s and now < dt_s:
            return False
    if end_str:
        dt_e = _parse_dt(end_str)
        if dt_e and now > dt_e:
            return False
    return True


def get_synced_yoyo_state():
    default_state = {
        "known_users": [],
        "user_points": {},
        "user_registered_dates": {},
        "recent_memories": [],
        "synced_at": "",
    }
    raw = get_setting_json("yoyo_synced_state", default_state)
    return raw if isinstance(raw, dict) else default_state


def save_synced_yoyo_state(state_obj: dict):
    save_setting_json("yoyo_synced_state", state_obj)


def get_issued_codes():
    raw = get_setting_json("issued_login_codes", {})
    return raw if isinstance(raw, dict) else {}


def save_issued_codes(codes_map: dict):
    save_setting_json("issued_login_codes", codes_map)


def generate_unique_code(existing_codes: dict) -> str:
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(100):
        cand = f"YOYO-{''.join(random.choices(alphabet, k=6))}"
        if cand not in existing_codes:
            return cand
    return f"YOYO-{random.randint(100000, 999999)}"


def issue_or_update_code_for_listener(listener_name: str, force_new: bool = False):
    clean_name = (listener_name or "").strip()
    if not clean_name:
        return None
    synced_pts = get_synced_yoyo_state().get("user_points") or {}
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


def lookup_login_code(code: str):
    clean = (code or "").strip().upper()
    if not clean:
        return None
    issued = get_issued_codes()
    if clean in issued:
        entry = dict(issued[clean])
        lname = entry.get("listener_name")
        if lname:
            synced_pts = get_synced_yoyo_state().get("user_points") or {}
            if lname in synced_pts:
                entry["points"] = max(0, int(synced_pts.get(lname, 0) or 0))
        return entry
    return None


def get_current_user():
    session.permanent = True
    username = session.get("user")
    if not username:
        return None

    rows = sb_get("users", {"username": f"eq.{username}", "select": "*"})
    if rows and len(rows) > 0:
        u = rows[0]
        u.setdefault("points", 0)
        u.setdefault("tickets", 0)
        u.setdefault("total_points", int(u.get("monthly_points") or u.get("points") or 0))
        u.setdefault("login_code", session.get("login_code", ""))
        u.setdefault("linked_listener", session.get("linked_listener", ""))
        u.setdefault("icon_url", session.get("icon_url", ""))
        u.setdefault("collection", [])
        return u

    pts = int(session.get("fb_points", 0))
    return {
        "id": username,
        "username": username,
        "login_code": session.get("login_code", ""),
        "linked_listener": session.get("linked_listener", ""),
        "points": pts,
        "tickets": int(session.get("fb_tickets", 0)),
        "total_points": int(session.get("fb_total_points", pts)),
        "icon_url": session.get("icon_url", ""),
        "collection": session.get("fb_collection", []),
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


def build_cumulative_ranking(current_user: dict):
    """累計ポイント（今まで獲得・投げたポイントの総数）ランキングを作成"""
    scores = {}
    synced_pts = get_synced_yoyo_state().get("user_points") or {}
    for uname, pt in synced_pts.items():
        scores[str(uname)] = max(scores.get(str(uname), 0), int(pt or 0))

    sb_users = sb_get("users", {"select": "username,points,monthly_points"})
    if sb_users:
        for r in sb_users:
            uname = str(r.get("username") or "").strip()
            if uname:
                val = max(int(r.get("monthly_points") or 0), int(r.get("points") or 0))
                scores[uname] = max(scores.get(uname, 0), val)

    if current_user and current_user.get("username"):
        cur_name = str(current_user["username"])
        cur_cum = max(
            int(current_user.get("total_points") or 0),
            int(current_user.get("points") or 0),
        )
        scores[cur_name] = max(scores.get(cur_name, 0), cur_cum)

    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return ranked[:10]


def draw_once(prizes):
    weights = [max(1, int(p.get("weight") or 1)) for p in prizes]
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
    --card-bg: #fff5eb; --card-border: #ff85b3; --card-shadow: #f59e0b;
    --pill-bg: #fde68a; --pill-text: #29151c; --banner-bg: #fff1d6; --banner-text: #29151c;
    --btn-bg: #ffe4ec; --btn-shadow: #fde68a; --nav-bg: #fef08a; --nav-text: #29151c;
    --text-on-bg: #ffffff; --text-on-card: #29151c;
  }
  body[data-theme="neon"] {
    --bg-main: linear-gradient(160deg, #090c1c 0%, #171336 52%, #2b124c 100%);
    --card-bg: #1c2340; --card-border: #00f5d4; --card-shadow: #9b5de5;
    --pill-bg: #2a335c; --pill-text: #f8fafc; --banner-bg: #26214d; --banner-text: #00f5d4;
    --btn-bg: #232c52; --btn-shadow: #00f5d4; --nav-bg: #312e81; --nav-text: #f8fafc;
    --text-on-bg: #f8fafc; --text-on-card: #f8fafc;
  }
  body[data-theme="pastel"] {
    --bg-main: linear-gradient(160deg, #d6d2f8 0%, #ead8f4 52%, #d4f0ea 100%);
    --card-bg: #ffffff; --card-border: #a5f3fc; --card-shadow: #c4b5fd;
    --pill-bg: #ede9fe; --pill-text: #231f36; --banner-bg: #f5f3ff; --banner-text: #231f36;
    --btn-bg: #ecfeff; --btn-shadow: #fbcfe8; --nav-bg: #dcfce7; --nav-text: #231f36;
    --text-on-bg: #231f36; --text-on-card: #231f36;
  }
  body[data-theme="gold"] {
    --bg-main: linear-gradient(160deg, #111524 0%, #1f2740 52%, #3b301b 100%);
    --card-bg: #faf5e6; --card-border: #f5c451; --card-shadow: #b47b1e;
    --pill-bg: #f3dfb0; --pill-text: #1f1b14; --banner-bg: #fff8e1; --banner-text: #1f1b14;
    --btn-bg: #fef3c7; --btn-shadow: #d97706; --nav-bg: #f3dfb0; --nav-text: #1f1b14;
    --text-on-bg: #fff8e7; --text-on-card: #1f1b14;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body {
    margin: 0; min-height: 100vh;
    font-family: "Hiragino Kaku Gothic ProN", "Yu Gothic", "Meiryo", sans-serif;
    background: var(--bg-main); color: var(--text-on-bg); overflow-x: hidden; position: relative;
    line-height: 1.5;
  }
  #customBgLayer {
    position: fixed; inset: 0; background-size: cover; background-position: center;
    opacity: 0.35; pointer-events: none; z-index: 0; display: none;
  }
  .page-wrap { position: relative; z-index: 1; max-width: 560px; margin: 0 auto; min-height: 100vh; padding: 0 14px 128px; }
  .header-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 12px; }
  .arrow-banner {
    background: var(--banner-bg); color: var(--banner-text); font-size: 20px; font-weight: 900;
    padding: 13px 32px 13px 16px;
    clip-path: polygon(0 0, calc(100% - 24px) 0, 100% 50%, calc(100% - 24px) 100%, 0 100%);
    box-shadow: 0 4px 10px rgba(0, 0, 0, 0.22); white-space: nowrap;
  }
  .stat-stack { display: flex; flex-direction: column; gap: 8px; padding-top: 8px; min-width: 120px; }
  .stat-pill {
    background: var(--pill-bg); color: var(--pill-text); border-radius: 999px;
    padding: 7px 14px; font-size: 12px; font-weight: 800; text-align: center; white-space: nowrap;
  }
  .menu-trigger-wrap { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 12px; }
  .hamburger-lines {
    width: 44px; height: 40px; background: transparent; border: none; cursor: pointer;
    display: flex; flex-direction: column; justify-content: space-between; padding: 5px 4px;
  }
  .hamburger-lines span { display: block; height: 5px; width: 100%; background: #ffffff; border-radius: 999px; }
  .top-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .back-gacha-btn {
    background: #ffffff; color: #090d16; text-decoration: none; border-radius: 999px;
    padding: 7px 13px; font-size: 12px; font-weight: 900; box-shadow: 0 3px 8px rgba(0, 0, 0, 0.2);
    white-space: nowrap;
  }
  .event-jump-btn {
    background: #fef08a; color: #090d16; text-decoration: none; border-radius: 999px;
    padding: 7px 13px; font-size: 12px; font-weight: 900; box-shadow: 0 3px 8px rgba(0, 0, 0, 0.25);
    white-space: nowrap;
  }
  .side-backdrop { display: none; position: fixed; inset: 0; background: rgba(0, 0, 0, 0.45); z-index: 60; }
  .side-backdrop.open { display: block; }
  .side-menu {
    position: fixed; top: 0; left: -340px; width: 310px; max-width: 85vw; height: 100vh;
    background: #f8fafc; color: #090d16; z-index: 70; padding: 20px 18px; overflow-y: auto;
    transition: left 0.25s ease; box-shadow: 4px 0 18px rgba(0, 0, 0, 0.35);
  }
  .side-menu.open { left: 0; }
  .side-close { background: transparent; border: none; font-size: 36px; line-height: 1; color: #60a5fa; cursor: pointer; display: block; margin-left: auto; }
  .side-item-btn {
    width: 100%; background: #ffffff; color: #090d16; border: 1px solid #cbd5e1; border-radius: 12px;
    padding: 12px; margin-bottom: 10px; font-size: 15px; font-weight: 900; text-align: center;
    cursor: pointer; display: block; text-decoration: none; white-space: nowrap;
  }
  .blue-frame {
    background: var(--card-bg); color: var(--text-on-card); border: 3px solid var(--card-border);
    border-radius: 24px; padding: 18px 16px; box-shadow: 6px 8px 0 var(--card-shadow);
  }
  .gacha-stage { display: flex; align-items: flex-start; gap: 10px; margin-top: 8px; }
  .slant-tabs { display: flex; flex-direction: column; gap: 10px; width: 76px; flex-shrink: 0; padding-top: 20px; }
  .slant-tab {
    background: #f9c5d8; color: #090d16; border: none; padding: 14px 6px;
    font-size: 12px; font-weight: 900; line-height: 1.3; cursor: pointer;
    transform: skewY(12deg); box-shadow: 3px 4px 0 rgba(0, 0, 0, 0.22);
  }
  .slant-tab.alt { background: #d8c8f5; }
  .slant-tab.third { background: #fde68a; }
  .slant-tab.active { outline: 3px solid #ffffff; }
  .pickup-card {
    position: relative; flex: 1; min-height: 340px; background: var(--card-bg); color: #be123c;
    border: 3px solid var(--card-border); border-radius: 24px; box-shadow: 6px 8px 0 var(--card-shadow);
    overflow: hidden; display: flex; flex-direction: column; align-items: center; justify-content: center;
    padding: 20px; text-align: center;
  }
  .period-ribbon {
    position: absolute; top: -2px; right: 18px;
    background: linear-gradient(180deg, #818cf8 0%, #67e8f9 100%); color: #090d16;
    font-size: 12px; font-weight: 900; line-height: 1.35; padding: 12px 10px 18px;
    clip-path: polygon(0 0, 100% 0, 100% 80%, 50% 100%, 0 80%);
  }
  .spin-row { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 20px; }
  .spin-pill {
    background: var(--btn-bg); color: var(--banner-text); border: none; border-radius: 999px;
    padding: 14px 10px; font-size: 15px; font-weight: 900; line-height: 1.35; cursor: pointer;
    box-shadow: 4px 5px 0 var(--btn-shadow);
  }
  .bottom-bar {
    position: fixed; left: 50%; bottom: 12px; transform: translateX(-50%);
    width: calc(100% - 24px); max-width: 536px; display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; z-index: 40;
  }
  .bottom-btn {
    background: var(--nav-bg); color: var(--nav-text); text-decoration: none; border-radius: 18px;
    padding: 15px 6px; font-size: 14px; font-weight: 900; text-align: center; white-space: nowrap;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.28);
  }
  .input-box {
    width: 100%; background: #ffffff; color: #090d16; border: none; border-radius: 12px;
    padding: 11px 14px; font-size: 15px; margin-bottom: 10px;
  }
  .sub-panel { display: none; margin-top: 10px; }
  .sub-panel.open { display: block; }
</style>
"""


def render_shell(user, page_title, content_html, extra_script="", is_admin_screen=False, show_back_gacha=True):
    ev_cfg = get_event_button_config()
    ev_active = is_event_button_active(ev_cfg)
    ev_html = ""
    if ev_active and not is_admin_screen:
        ev_html = f'<a class="event-jump-btn" href="{ev_cfg.get("url")}" target="_blank" rel="noopener noreferrer">{ev_cfg.get("label") or "イベントへ"}</a>'

    back_html = ""
    if show_back_gacha and not is_admin_screen:
        back_html = '<a class="back-gacha-btn" href="{{ url_for(\'index\') }}">ガチャ画面へ戻る</a>'

    if is_admin_screen:
        stat_html = '<div class="stat-stack"></div>'
    else:
        stat_html = """
        <div class="stat-stack">
          <div class="stat-pill" id="uiPoints">所持ポイント: {{ user.points if user else 0 }}p</div>
          <div class="stat-pill" id="uiTickets">所持チケット: {{ user.tickets if user else 0 }}枚</div>
        </div>
        """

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
  <div id="sideBackdrop" class="side-backdrop" onclick="closeSideMenu()"></div>
  <aside id="sideMenu" class="side-menu">
    <button type="button" class="side-close" onclick="closeSideMenu()">×</button>
    <a class="side-item-btn" href="{{ url_for('index') }}">ガチャ画面へ戻る</a>
    <a class="side-item-btn" href="{{ url_for('chat_page') }}">チャット欄</a>
    <a class="side-item-btn" href="{{ url_for('notices_page') }}">お知らせ</a>
    <button type="button" class="side-item-btn" onclick="openSubPanel('customize')">画面のカスタマイズ</button>
    <div id="panel-customize" class="sub-panel">
      <div style="font-size:14px;font-weight:900;margin-bottom:6px;">カラーテンプレート</div>
      <div style="display:grid;gap:6px;margin-bottom:12px;">
        <button type="button" class="side-item-btn" style="padding:8px;font-size:13px;" onclick="setTheme('royal')">ロイヤルブルー</button>
        <button type="button" class="side-item-btn" style="padding:8px;font-size:13px;" onclick="setTheme('candy')">ポップ＆キャンディ</button>
        <button type="button" class="side-item-btn" style="padding:8px;font-size:13px;" onclick="setTheme('neon')">ダーク＆ネオン</button>
        <button type="button" class="side-item-btn" style="padding:8px;font-size:13px;" onclick="setTheme('pastel')">パステル</button>
        <button type="button" class="side-item-btn" style="padding:8px;font-size:13px;" onclick="setTheme('gold')">ゴールド</button>
      </div>
      <div style="font-size:13px;font-weight:900;margin-bottom:4px;">背景画像設定</div>
      <input type="file" accept="image/*" style="width:100%;font-size:12px;margin-bottom:6px;" onchange="applyCustomBg(this)" />
      <button type="button" class="side-item-btn" style="padding:8px;font-size:12px;" onclick="clearCustomBg()">背景画像をリセット</button>
    </div>
    <div style="margin-top:14px;padding-top:10px;border-top:1px solid #cbd5e1;font-size:13px;">
      <a href="{{ url_for('admin_dashboard') }}" style="color:#1d4ed8;font-weight:800;text-decoration:none;">管理者画面へ</a>
    </div>
  </aside>

  <div class="page-wrap">
    <div class="header-row">
      <div class="arrow-banner">{{ page_title }}</div>
      """ + stat_html + """
    </div>

    <div class="menu-trigger-wrap">
      <button type="button" class="hamburger-lines" aria-label="メニュー" onclick="openSideMenu()">
        <span></span><span></span><span></span>
      </button>
      <div class="top-actions">
        """ + back_html + """
        """ + ev_html + """
      </div>
    </div>

    """ + content_html + """
  </div>

  <nav class="bottom-bar">
    <a class="bottom-btn" href="{{ url_for('ticket_page') }}">チケット交換</a>
    <a class="bottom-btn" href="{{ url_for('index') }}">ガチャ画面</a>
    <a class="bottom-btn" href="{{ url_for('home_page') }}">ホーム</a>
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
        const layer = document.getElementById("customBgLayer");
        layer.style.backgroundImage = `url(${ev.target.result})`;
        layer.style.display = "block";
        try { localStorage.setItem(BG_KEY, ev.target.result); } catch (e) {}
      };
      reader.readAsDataURL(file);
    }
    function clearCustomBg() {
      const layer = document.getElementById("customBgLayer");
      layer.style.display = "none"; layer.style.backgroundImage = "";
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
    (function initAppearance() {
      try {
        setTheme(localStorage.getItem(THEME_KEY) || "royal");
        const savedBg = localStorage.getItem(BG_KEY);
        if (savedBg) {
          const layer = document.getElementById("customBgLayer");
          layer.style.backgroundImage = `url(${savedBg})`;
          layer.style.display = "block";
        }
      } catch (e) {}
    })();
  </script>
  """ + extra_script + """
</body>
</html>
""",
        user=user,
        page_title=page_title,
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
    changed = False
    for _, info in codes_map.items():
        lname = (info or {}).get("listener_name")
        if lname and lname in clean_pts:
            if info.get("points") != clean_pts[lname]:
                info["points"] = clean_pts[lname]
                info["updated_at"] = state_obj["synced_at"]
                changed = True
    if changed:
        save_issued_codes(codes_map)

    current_u = get_current_user()
    if current_u:
        target = current_u.get("linked_listener") or current_u.get("username")
        if target in clean_pts:
            current_u["points"] = clean_pts[target]
            current_u["total_points"] = max(int(current_u.get("total_points", 0) or 0), clean_pts[target])
            save_user_data(current_u)

    return jsonify({"status": "ok", "user_count": len(clean_pts), "synced_at": state_obj["synced_at"]})


@app.route("/")
def index():
    user = get_current_user()
    if not user:
        return redirect(url_for("setup_user"))
    pickups = get_pickups()
    content = """
    <div class="gacha-stage">
      <div class="slant-tabs">
        <button type="button" class="slant-tab active" id="tab0" onclick="selectSlot(0)">PU 1</button>
        <button type="button" class="slant-tab alt" id="tab1" onclick="selectSlot(1)">PU 2</button>
        <button type="button" class="slant-tab third" id="tab2" onclick="selectSlot(2)">PU 3</button>
      </div>
      <div class="pickup-card">
        <div class="period-ribbon" id="periodBadge">期間</div>
        <div id="slideDisplay" style="width:100%;"></div>
      </div>
    </div>

    <div class="spin-row">
      <button type="button" class="spin-pill" onclick="runSpin(1)">1回まわす 100p</button>
      <button type="button" class="spin-pill" onclick="runSpin(11)">11回まわす 1000p</button>
    </div>

    <div id="spinResultCard" class="blue-frame" style="display:none;margin-top:16px;">
      <div id="spinResultTitle" style="font-size:16px;font-weight:900;margin-bottom:8px;"></div>
      <div id="spinResultList" style="display:flex;flex-wrap:wrap;gap:8px;"></div>
    </div>
    """
    extra_js = """
    <script>
      const PICKUPS = """ + json.dumps(pickups, ensure_ascii=False) + """;
      let curSlot = 0;

      function renderSlot() {
        curSlot = ((curSlot % PICKUPS.length) + PICKUPS.length) % PICKUPS.length;
        const p = PICKUPS[curSlot];
        document.getElementById("periodBadge").innerHTML = "期間 " + p.period;
        let bodyHtml = `<div style="font-size:18px;font-weight:900;margin-bottom:8px;">${p.title}</div>`;
        if (p.image_data) {
          bodyHtml += `<img src="${p.image_data}" alt="${p.title}" style="max-width:100%;max-height:220px;border-radius:14px;object-fit:contain;" />`;
        } else {
          bodyHtml += `<div style="padding:36px 12px;background:rgba(255,255,255,0.65);border-radius:14px;font-weight:800;">画像未設定（管理画面から追加可能）</div>`;
        }
        document.getElementById("slideDisplay").innerHTML = bodyHtml;
        [0, 1, 2].forEach(i => document.getElementById("tab" + i).classList.toggle("active", i === curSlot));
      }

      function selectSlot(i) { curSlot = i; renderSlot(); }

      async function runSpin(cnt) {
        const res = await fetch("/api/spin", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({count: cnt, slot: curSlot + 1})
        });
        const data = await res.json();
        const card = document.getElementById("spinResultCard");
        card.style.display = "block";
        if (!res.ok) {
          document.getElementById("spinResultTitle").textContent = data.error || "エラーが発生しました";
          document.getElementById("spinResultList").innerHTML = "";
          return;
        }
        document.getElementById("uiPoints").textContent = "所持ポイント: " + data.points + "p";
        document.getElementById("uiTickets").textContent = "所持チケット: " + data.tickets + "枚";
        document.getElementById("spinResultTitle").textContent = data.slot_title + " / " + cnt + "連 結果";
        document.getElementById("spinResultList").innerHTML = (data.results || [])
          .map(r => `<span style="background:#ffffff;color:#090d16;padding:6px 10px;border-radius:8px;font-weight:800;font-size:13px;">[${r.rarity}] ${r.name}</span>`)
          .join("");
      }

      renderSlot();
    </script>
    """
    return render_shell(user, "汀のガチャ部屋", content, extra_script=extra_js, show_back_gacha=False)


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
            linked_listener = (code_row or {}).get("listener_name", "")
            session.permanent = True
            session["user"] = username
            session["pw_plain_hint"] = password
            session["login_code"] = login_code
            session["linked_listener"] = linked_listener
            session["fb_points"] = linked_points
            session["fb_tickets"] = 0
            session["fb_total_points"] = linked_points
            if sb_configured():
                existing = sb_get("users", {"username": f"eq.{username}", "select": "*"})
                if existing:
                    sb_patch("users", "username", username, {"points": linked_points, "monthly_points": linked_points})
                else:
                    sb_post("users", {"username": username, "points": linked_points, "tickets": 0, "monthly_points": linked_points, "collection": []})
            return redirect(url_for("index"))

    form_html = f"""
    {"<div style='background:#fef08a;color:#090d16;padding:10px;border-radius:10px;font-weight:800;margin-bottom:12px;'>" + msg + "</div>" if msg else ""}
    <form method="post" class="blue-frame">
      <div style="font-size:17px;font-weight:900;margin-bottom:6px;">ユーザー名</div>
      <input type="text" name="username" class="input-box" required />
      <div style="font-size:17px;font-weight:900;margin-bottom:6px;">パスワード</div>
      <input type="password" name="password" class="input-box" required />
      <div style="font-size:17px;font-weight:900;margin-bottom:6px;">ログインコード</div>
      <input type="text" name="login_code" class="input-box" placeholder="例: YOYO-A1B2C3" />
      <button type="submit" style="width:100%;background:#93c5fd;color:#090d16;border:none;border-radius:12px;padding:12px;font-size:16px;font-weight:900;cursor:pointer;">
        登録してはじめる
      </button>
    </form>
    """
    return render_shell(None, "ユーザー設定画面", form_html)


@app.route("/api/spin", methods=["POST"])
def api_spin():
    user = get_current_user()
    if not user:
        return jsonify({"error": "ユーザー設定を完了してください"}), 401
    payload = request.get_json(silent=True) or {}
    cnt = int(payload.get("count", 1) or 1)
    slot_num = int(payload.get("slot", 1) or 1)
    if cnt not in (1, 11):
        return jsonify({"error": "1回または11回を指定してください"}), 400

    cost = 100 if cnt == 1 else 1000
    pts = int(user.get("points", 0) or 0)
    if pts < cost:
        return jsonify({"error": f"ポイントが足りません（必要: {cost}p / 所持: {pts}p）"}), 400

    pickups = get_pickups()
    target_pk = pickups[max(0, min(2, slot_num - 1))]
    prizes = target_pk.get("prizes") or DEFAULT_PICKUPS[0]["prizes"]
    results = [draw_once(prizes) for _ in range(cnt)]
    earned_tickets = sum(1 for r in results if r.get("tier") == "miss")

    user["points"] = pts - cost
    user["tickets"] = int(user.get("tickets", 0) or 0) + earned_tickets
    user["total_points"] = max(int(user.get("total_points", 0) or 0), pts)
    col = list(user.get("collection") or []) + [r["name"] for r in results]
    user["collection"] = col
    save_user_data(user)

    return jsonify(
        {
            "slot_title": target_pk.get("title"),
            "points": user["points"],
            "tickets": user["tickets"],
            "results": results,
        }
    )


@app.route("/tickets", methods=["GET", "POST"])
def ticket_page():
    user = get_current_user()
    if not user:
        return redirect(url_for("setup_user"))
    msg = ""
    auto_chat_notice = False
    items = get_ticket_items()

    if request.method == "POST":
        item_id = (request.form.get("item_id") or "").strip()
        target = next((x for x in items if str(x.get("id")) == item_id), None)
        cur_tix = int(user.get("tickets", 0) or 0)
        cost = int(target.get("cost") or 0) if target else 0
        if target and cur_tix >= cost:
            user["tickets"] = cur_tix - cost
            col = list(user.get("collection") or [])
            col.append(target.get("title") or "交換景品")
            user["collection"] = col
            save_user_data(user)
            user = get_current_user()
            msg = f"「{target.get('title')}」を交換しました。"
            if target.get("need_chat"):
                append_chat_message(
                    user.get("username") or "ゲスト",
                    "system",
                    f"【自動チャット開始】{user.get('username')} さんが「{target.get('title')}」を交換しました。",
                    system_auto=True,
                )
                auto_chat_notice = True
        else:
            msg = "チケットが足りません。"

    chat_banner = ""
    if auto_chat_notice:
        chat_banner = """
        <div style="background:#fef08a;color:#090d16;border:2px solid #090d16;border-radius:14px;padding:12px;margin-bottom:12px;font-weight:900;">
          チャット必須の景品です。チャットが自動で開始されました。
          <div style="margin-top:8px;">
            <a href="/chat" style="display:inline-block;background:#1d4ed8;color:#fff;padding:8px 14px;border-radius:10px;text-decoration:none;font-size:13px;">チャット欄へ進む</a>
          </div>
        </div>
        """

    cards = "".join(
        [
            f"""
            <form method="post" class="blue-frame" style="margin-bottom:14px;">
              <input type="hidden" name="item_id" value="{it.get('id')}" />
              {f"<img src='{it.get('image_data')}' alt='{it.get('title')}' style='max-width:100%;max-height:160px;border-radius:12px;margin-bottom:10px;object-fit:contain;' />" if it.get("image_data") else ""}
              <div style="font-size:18px;font-weight:900;">{it.get('title')}</div>
              <div style="font-size:13px;font-weight:700;margin:6px 0 8px;">{it.get('desc')}</div>
              <div style="font-size:12px;font-weight:800;margin-bottom:10px;">
                必要チケット: {it.get('cost')}枚 {"/ チャット必須" if it.get("need_chat") else ""}
              </div>
              <button type="submit" style="background:#c9defc;color:#090d16;border:none;border-radius:999px;padding:10px 18px;font-weight:900;box-shadow:3px 4px 0 #fde68a;cursor:pointer;">
                交換する {it.get('cost')}枚
              </button>
            </form>
            """
            for it in items
        ]
    )
    msg_banner = f"<div style='background:#fef08a;color:#090d16;padding:10px;border-radius:10px;font-weight:800;margin-bottom:12px;'>{msg}</div>" if msg else ""
    return render_shell(user, "チケット交換", f"{msg_banner}{chat_banner}{cards}")


@app.route("/chat", methods=["GET", "POST"])
def chat_page():
    user = get_current_user()
    if not user:
        return redirect(url_for("setup_user"))

    st = get_chat_state()
    if request.method == "POST":
        body = (request.form.get("chat_text") or "").strip()
        if body:
            append_chat_message(user.get("username") or "ゲスト", "user", body, system_auto=False)
            st = get_chat_state()

    msgs_html = "".join(
        [
            f"""
            <div style="background:#ffffff;color:#090d16;border-radius:12px;padding:10px 12px;margin-bottom:8px;">
              <div style="font-size:11px;font-weight:800;color:#475569;">
                {m.get('time')} / {m.get('username')}（{m.get('sender')}）
              </div>
              <div style="font-size:14px;font-weight:800;margin-top:3px;white-space:pre-line;">{m.get('text')}</div>
            </div>
            """
            for m in st.get("active_messages") or []
        ]
    ) or '<div style="font-size:13px;font-weight:800;opacity:0.75;">現在表示中のチャットはありません。</div>'

    html = f"""
    <div class="blue-frame" style="margin-bottom:14px;">
      <div style="font-size:17px;font-weight:900;margin-bottom:10px;">チャット欄</div>
      <div style="max-height:300px;overflow-y:auto;margin-bottom:12px;">
        {msgs_html}
      </div>
      <form method="post">
        <textarea name="chat_text" rows="3" class="input-box" placeholder="メッセージを入力してください" required></textarea>
        <button type="submit" style="width:100%;background:#1d4ed8;color:#fff;border:none;border-radius:12px;padding:11px;font-size:15px;font-weight:900;cursor:pointer;">
          送信する
        </button>
      </form>
    </div>
    """
    return render_shell(user, "チャット欄", html)


@app.route("/home", methods=["GET", "POST"])
def home_page():
    user = get_current_user()
    if not user:
        return redirect(url_for("setup_user"))
    msg = ""
    if request.method == "POST":
        new_name = (request.form.get("username") or "").strip()
        new_pw = (request.form.get("password") or "").strip()
        icon_data, err = file_to_data_url(request.files.get("icon_file"))
        if new_name:
            user["username"] = new_name
            session["user"] = new_name
        if new_pw:
            session["pw_plain_hint"] = new_pw
        if err:
            msg = err
        elif icon_data:
            user["icon_url"] = icon_data
            session["icon_url"] = icon_data
        save_user_data(user)
        user = get_current_user()
        if not msg:
            msg = "ユーザー情報を更新しました。"

    ranking = build_cumulative_ranking(user)
    rank_rows = "".join(
        [
            f"<div style='display:flex;justify-content:space-between;align-items:center;padding:7px 10px;background:#ffffff;color:#090d16;border-radius:10px;margin-bottom:6px;font-size:13px;font-weight:900;'>"
            f"<span>{idx + 1}位 {uname}</span><span>累計 {cum_pt}p</span>"
            f"</div>"
            for idx, (uname, cum_pt) in enumerate(ranking)
        ]
    ) or '<div style="font-size:13px;font-weight:800;">ランキング集計中です。</div>'

    html = f"""
    {"<div style='background:#fef08a;color:#090d16;padding:10px;border-radius:10px;font-weight:800;margin-bottom:12px;'>" + msg + "</div>" if msg else ""}
    <div class="blue-frame" style="margin-bottom:14px;">
      <div style="text-align:center;margin-bottom:12px;">
        <div style="width:92px;height:92px;border-radius:999px;background:#cbd5e1;color:#090d16;margin:0 auto 10px;display:flex;align-items:center;justify-content:center;overflow:hidden;font-weight:800;">
          {f"<img src='{user.get('icon_url')}' style='width:100%;height:100%;object-fit:cover;' />" if user.get("icon_url") else "アイコン"}
        </div>
        <div style="font-size:18px;font-weight:900;">{user.get("username")}</div>
        <div style="font-size:13px;font-weight:800;margin-top:4px;">累計ポイント: {user.get("total_points", 0)}p</div>
        <div style="font-size:12px;font-weight:800;margin-top:2px;">ログインコード: {user.get("login_code") or "未設定"}</div>
      </div>
      <form method="post" enctype="multipart/form-data">
        <div style="font-size:14px;font-weight:900;margin-bottom:4px;">ユーザー名</div>
        <input type="text" name="username" class="input-box" value="{user.get("username", "")}" />
        <div style="font-size:14px;font-weight:900;margin-bottom:4px;">パスワード</div>
        <input type="text" name="password" class="input-box" value="{session.get("pw_plain_hint", "")}" />
        <div style="font-size:14px;font-weight:900;margin-bottom:4px;">アイコン画像（スマホ写真・ファイル選択）</div>
        <input type="file" name="icon_file" accept="image/*" class="input-box" style="padding:8px;" />
        <button type="submit" style="width:100%;background:#1d4ed8;color:#ffffff;border:none;border-radius:12px;padding:12px;font-size:15px;font-weight:900;cursor:pointer;">
          変更を保存する
        </button>
      </form>
    </div>

    <div class="blue-frame">
      <div style="font-size:17px;font-weight:900;margin-bottom:8px;">累計ポイントランキング</div>
      {rank_rows}
    </div>
    """
    return render_shell(user, "ホーム", html)


@app.route("/notices")
def notices_page():
    user = get_current_user()
    anns = get_announcements()
    cards = "".join(
        [
            f"""
            <div class="blue-frame" style="margin-bottom:14px;">
              <div style="font-size:18px;font-weight:900;">{a.get("title")}</div>
              <div style="font-size:12px;font-weight:800;margin:4px 0 8px;">{a.get("date")}</div>
              <div style="font-size:14px;font-weight:700;white-space:pre-line;">{a.get("body")}</div>
            </div>
            """
            for a in anns
        ]
    ) or '<div class="blue-frame" style="text-align:center;font-weight:800;">現在お知らせはありません。</div>'
    return render_shell(user, "お知らせ", cards)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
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
    return render_shell(None, "管理者ログイン", html, is_admin_screen=True)


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin_dashboard():
    msg = ""
    synced = get_synced_yoyo_state()
    pickups = get_pickups()
    ticket_items = get_ticket_items()
    chat_st = get_chat_state()
    anns = get_announcements()
    ev_cfg = get_event_button_config()

    if request.method == "POST":
        action = request.form.get("action", "")

        if action == "generate_code":
            chosen = (request.form.get("listener_name") or request.form.get("custom_listener") or "").strip()
            regen = request.form.get("regen_flag") == "1"
            rec = issue_or_update_code_for_listener(chosen, force_new=regen)
            if rec:
                msg = f"「{rec['listener_name']}」のコード {rec['code']}（{rec['points']}pt）を登録しました。"
            else:
                msg = "リスナー名を指定してください。"

        elif action == "save_pickup_slot":
            slot_idx = max(0, min(2, int(request.form.get("slot", 1) or 1) - 1))
            pickups[slot_idx]["title"] = (request.form.get("title") or f"ピックアップ{slot_idx+1}").strip()
            pickups[slot_idx]["period"] = (request.form.get("period") or "").strip()
            img_data, err = file_to_data_url(request.files.get("pickup_image"))
            if err:
                msg = err
            elif img_data:
                pickups[slot_idx]["image_data"] = img_data
            save_pickups(pickups)
            if not msg:
                msg = f"{pickups[slot_idx]['title']} の設定を保存しました。"

        elif action == "add_prize":
            slot_idx = max(0, min(2, int(request.form.get("slot", 1) or 1) - 1))
            pname = (request.form.get("prize_name") or "").strip()
            rarity = (request.form.get("rarity") or "R").strip()
            tier = (request.form.get("tier") or "normal").strip()
            weight = max(1, int(request.form.get("weight") or 10))
            if pname:
                pickups[slot_idx]["prizes"].append(
                    {
                        "id": f"p{slot_idx+1}-{random.randint(10000, 99999)}",
                        "name": pname,
                        "rarity": rarity,
                        "tier": tier,
                        "weight": weight,
                    }
                )
                save_pickups(pickups)
                msg = f"{pickups[slot_idx]['title']} に景品「{pname}」を追加しました。"

        elif action == "delete_prize":
            slot_idx = max(0, min(2, int(request.form.get("slot", 1) or 1) - 1))
            pid = (request.form.get("prize_id") or "").strip()
            pickups[slot_idx]["prizes"] = [p for p in pickups[slot_idx]["prizes"] if p.get("id") != pid]
            save_pickups(pickups)
            msg = "景品を削除しました。"

        elif action == "add_ticket_item":
            t_title = (request.form.get("t_title") or "").strip()
            t_desc = (request.form.get("t_desc") or "").strip()
            t_cost = max(1, int(request.form.get("t_cost") or 1))
            t_need_chat = request.form.get("t_need_chat") == "1"
            t_img, err = file_to_data_url(request.files.get("t_image"))
            if err:
                msg = err
            elif t_title:
                ticket_items.append(
                    {
                        "id": f"t-{random.randint(10000, 99999)}",
                        "title": t_title,
                        "desc": t_desc,
                        "cost": t_cost,
                        "need_chat": t_need_chat,
                        "image_data": t_img or "",
                    }
                )
                save_ticket_items(ticket_items)
                msg = f"チケット交換商品「{t_title}」を追加しました。"

        elif action == "delete_ticket_item":
            tid = (request.form.get("ticket_item_id") or "").strip()
            ticket_items = [x for x in ticket_items if str(x.get("id")) != tid]
            save_ticket_items(ticket_items)
            msg = "チケット交換商品を削除しました。"

        elif action == "admin_reply_chat":
            reply_txt = (request.form.get("admin_chat_text") or "").strip()
            if reply_txt:
                append_chat_message("管理者", "admin", reply_txt, system_auto=False)
                chat_st = get_chat_state()
                msg = "チャットメッセージを送信しました。"

        elif action == "hide_user_chat_keep_record":
            """ユーザー画面からは消去するが、管理側の記録には残す"""
            moved = list(chat_st.get("active_messages") or [])
            if moved:
                chat_st["archived_records"].extend(moved)
                chat_st["active_messages"] = []
                save_chat_state(chat_st)
                msg = "ユーザー画面のチャットを消去しました（管理側の記録には保存されています）。"

        elif action == "add_announcement":
            title = (request.form.get("ann_title") or "").strip()
            body = (request.form.get("ann_body") or "").strip()
            date_str = (request.form.get("ann_date") or datetime.now().strftime("%Y年%m月%d日")).strip()
            if title and body:
                new_id = max([int(a.get("id") or 0) for a in anns] + [0]) + 1
                anns.insert(0, {"id": new_id, "title": title, "date": date_str, "body": body})
                save_announcements(anns)
                msg = "お知らせを追加しました。"

        elif action == "delete_announcement":
            aid = int(request.form.get("ann_id") or 0)
            anns = [a for a in anns if int(a.get("id") or 0) != aid]
            save_announcements(anns)
            msg = "お知らせを削除しました。"

        elif action == "save_event_button":
            ev_cfg = {
                "enabled": request.form.get("ev_enabled") == "1",
                "label": (request.form.get("ev_label") or "イベントへ").strip(),
                "url": (request.form.get("ev_url") or "").strip(),
                "start_at": (request.form.get("ev_start") or "").strip(),
                "end_at": (request.form.get("ev_end") or "").strip(),
            }
            save_event_button_config(ev_cfg)
            msg = "イベントボタン設定を保存しました。"

    synced_pts = synced.get("user_points") or {}
    listeners = sorted(set(list(synced.get("known_users") or []) + list(synced_pts.keys())))
    listener_opts = "".join([f"<option value='{n}'>{n}（{synced_pts.get(n, 0)}pt）</option>" for n in listeners])

    issued_codes = get_issued_codes()
    codes_list_html = "".join(
        [
            f"<div style='font-size:12px;font-weight:800;padding:6px 0;border-bottom:1px solid rgba(0,0,0,0.1);'>"
            f"<b>{info.get('code')}</b> → ユーザー: <b>{info.get('listener_name')}</b>（同期pt: {synced_pts.get(info.get('listener_name'), info.get('points', 0))}pt）"
            f"</div>"
            for _, info in issued_codes.items()
        ]
    ) or "<div style='font-size:12px;opacity:0.75;'>まだログインコードはありません。</div>"

    pickup_sections = ""
    for pk in pickups:
        prizes_rows = "".join(
            [
                f"<div style='padding:8px 0;border-bottom:1px solid rgba(0,0,0,0.12);'>"
                f"<div style='font-size:13px;font-weight:800;margin-bottom:6px;'>"
                f"[{p.get('rarity')}] {p.get('name')}（確率重み: {p.get('weight')} / {p.get('tier')}）"
                f"</div>"
                f"<form method='post' style='margin:0;'>"
                f"<input type='hidden' name='action' value='delete_prize' />"
                f"<input type='hidden' name='slot' value='{pk['slot']}' />"
                f"<input type='hidden' name='prize_id' value='{p.get('id')}' />"
                f"<button type='submit' style='background:#ef4444;color:#fff;border:none;border-radius:8px;padding:8px 16px;min-height:36px;font-size:13px;font-weight:900;cursor:pointer;'>この景品を削除</button>"
                f"</form></div>"
                for p in pk["prizes"]
            ]
        )

        pickup_sections += f"""
        <div class="blue-frame" style="margin-bottom:14px;">
          <div style="font-size:17px;font-weight:900;margin-bottom:8px;">{pk['title']} 設定</div>
          <form method="post" enctype="multipart/form-data" style="margin-bottom:10px;">
            <input type="hidden" name="action" value="save_pickup_slot" />
            <input type="hidden" name="slot" value="{pk['slot']}" />
            <div style="font-size:12px;font-weight:800;">枠名</div>
            <input type="text" name="title" class="input-box" value="{pk['title']}" />
            <div style="font-size:12px;font-weight:800;">開催期間</div>
            <input type="text" name="period" class="input-box" value="{pk['period']}" />
            <div style="font-size:12px;font-weight:800;">ピックアップ画像（ファイル選択）</div>
            <input type="file" name="pickup_image" accept="image/*" class="input-box" style="padding:8px;" />
            <button type="submit" style="width:100%;background:#1d4ed8;color:#fff;border:none;border-radius:10px;padding:9px;font-weight:900;cursor:pointer;">
              {pk['title']} の画像・期間を保存
            </button>
          </form>

          <div style="font-size:13px;font-weight:900;margin-top:10px;">景品一覧（追加・削除）</div>
          {prizes_rows}
          <form method="post" style="margin-top:10px;display:grid;gap:6px;">
            <input type="hidden" name="action" value="add_prize" />
            <input type="hidden" name="slot" value="{pk['slot']}" />
            <input type="text" name="prize_name" class="input-box" style="margin-bottom:2px;" placeholder="景品名" required />
            <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px;">
              <input type="text" name="rarity" class="input-box" style="margin-bottom:2px;" placeholder="レア度" value="R" />
              <input type="number" name="weight" class="input-box" style="margin-bottom:2px;" placeholder="確率重み" value="20" min="1" />
              <select name="tier" class="input-box" style="margin-bottom:2px;">
                <option value="normal">通常</option>
                <option value="hit">当たり</option>
                <option value="miss">チケット枠</option>
              </select>
            </div>
            <button type="submit" style="background:#0f766e;color:#fff;border:none;border-radius:10px;padding:9px;font-weight:900;cursor:pointer;">
              景品を追加
            </button>
          </form>
        </div>
        """

    ticket_list_html = "".join(
        [
            f"<div style='padding:8px 0;border-bottom:1px solid rgba(0,0,0,0.12);'>"
            f"<div style='font-size:13px;font-weight:800;margin-bottom:6px;'>"
            f"<b>{it.get('title')}</b>（{it.get('cost')}枚 / {'チャット必須' if it.get('need_chat') else 'チャット不要'}）"
            f"</div>"
            f"<form method='post' style='margin:0;'>"
            f"<input type='hidden' name='action' value='delete_ticket_item' />"
            f"<input type='hidden' name='ticket_item_id' value='{it.get('id')}' />"
            f"<button type='submit' style='background:#ef4444;color:#fff;border:none;border-radius:8px;padding:8px 16px;min-height:36px;font-size:13px;font-weight:900;cursor:pointer;'>この商品を削除</button>"
            f"</form></div>"
            for it in ticket_items
        ]
    )

    active_chat_html = "".join(
        [
            f"<div style='background:#ffffff;border-radius:8px;padding:8px;margin-bottom:6px;font-size:12px;font-weight:800;'>"
            f"[{m.get('time')}] {m.get('username')}（{m.get('sender')}）: {m.get('text')}"
            f"</div>"
            for m in chat_st.get("active_messages") or []
        ]
    ) or '<div style="font-size:12px;opacity:0.75;">現在表示中のチャットはありません。</div>'

    archived_chat_html = "".join(
        [
            f"<div style='background:rgba(255,255,255,0.75);border-radius:8px;padding:7px;margin-bottom:5px;font-size:11px;font-weight:800;'>"
            f"[記録] [{m.get('time')}] {m.get('username')}（{m.get('sender')}）: {m.get('text')}"
            f"</div>"
            for m in chat_st.get("archived_records") or []
        ]
    ) or '<div style="font-size:12px;opacity:0.75;">保存済みのチャット記録はありません。</div>'

    ann_list_html = "".join(
        [
            f"<div style='padding:10px 0;border-bottom:1px solid rgba(0,0,0,0.12);'>"
            f"<div style='font-size:13px;font-weight:800;margin-bottom:8px;'>"
            f"<b>{a.get('title')}</b>（{a.get('date')}）"
            f"</div>"
            f"<form method='post' style='margin:0;'>"
            f"<input type='hidden' name='action' value='delete_announcement' />"
            f"<input type='hidden' name='ann_id' value='{a.get('id')}' />"
            f"<button type='submit' style='background:#ef4444;color:#fff;border:none;border-radius:8px;padding:10px 18px;min-height:40px;font-size:13px;font-weight:900;cursor:pointer;'>このお知らせを削除</button>"
            f"</form></div>"
            for a in anns
        ]
    ) or "<div style='font-size:12px;opacity:0.75;padding:8px 0;'>登録済みのお知らせはありません。</div>"

    html = f"""
    {"<div style='background:#fef08a;color:#090d16;padding:10px;border-radius:10px;font-weight:800;margin-bottom:12px;'>" + msg + "</div>" if msg else ""}

    <form method="post" class="blue-frame" style="margin-bottom:14px;">
      <input type="hidden" name="action" value="generate_code" />
      <div style="font-size:17px;font-weight:900;margin-bottom:6px;">ログインコード生成＆紐づけ一覧</div>
      <select name="listener_name" class="input-box">
        <option value="">-- 同期リスナーを選択 --</option>
        {listener_opts}
      </select>
      <input type="text" name="custom_listener" class="input-box" placeholder="またはリスナー名を入力" />
      <label style="display:flex;align-items:center;gap:6px;font-size:12px;font-weight:800;margin-bottom:8px;">
        <input type="checkbox" name="regen_flag" value="1" /> 既存コードを再生成する
      </label>
      <button type="submit" style="width:100%;background:#1d4ed8;color:#fff;border:none;border-radius:10px;padding:10px;font-weight:900;cursor:pointer;">
        ログインコードを生成
      </button>
      <div style="margin-top:10px;padding-top:8px;border-top:1px solid rgba(0,0,0,0.12);">
        {codes_list_html}
      </div>
    </form>

    {pickup_sections}

    <div class="blue-frame" style="margin-bottom:14px;">
      <form method="post" enctype="multipart/form-data">
        <input type="hidden" name="action" value="add_ticket_item" />
        <div style="font-size:17px;font-weight:900;margin-bottom:6px;">チケット交換所 商品登録</div>
        <div style="font-size:12px;font-weight:800;">商品画像（ファイル選択）</div>
        <input type="file" name="t_image" accept="image/*" class="input-box" style="padding:8px;" />
        <input type="text" name="t_title" class="input-box" placeholder="商品名" required />
        <textarea name="t_desc" rows="2" class="input-box" placeholder="商品説明"></textarea>
        <input type="number" name="t_cost" class="input-box" value="3" min="1" placeholder="必要チケット数" required />
        <label style="display:flex;align-items:center;gap:6px;font-size:13px;font-weight:900;margin-bottom:10px;">
          <input type="checkbox" name="t_need_chat" value="1" /> チャットが必要（交換時に自動チャット開始）
        </label>
        <button type="submit" style="width:100%;background:#1d4ed8;color:#fff;border:none;border-radius:10px;padding:10px;font-weight:900;cursor:pointer;">
          商品を登録する
        </button>
      </form>
      <div style="margin-top:14px;padding-top:10px;border-top:1px solid rgba(0,0,0,0.12);">
        <div style="font-size:14px;font-weight:900;margin-bottom:6px;">登録済み交換商品</div>
        {ticket_list_html}
      </div>
    </div>

    <div class="blue-frame" style="margin-bottom:14px;">
      <div style="font-size:17px;font-weight:900;margin-bottom:6px;">チャット管理・記録</div>
      <div style="font-size:13px;font-weight:900;margin-bottom:6px;">現在のチャット</div>
      {active_chat_html}
      <form method="post" style="margin-top:8px;margin-bottom:10px;">
        <input type="hidden" name="action" value="admin_reply_chat" />
        <input type="text" name="admin_chat_text" class="input-box" placeholder="管理者から返信メッセージを入力" />
        <button type="submit" style="width:100%;background:#1d4ed8;color:#fff;border:none;border-radius:10px;padding:9px;font-weight:900;cursor:pointer;">
          チャット送信
        </button>
      </form>
      <form method="post" style="margin-bottom:14px;">
        <input type="hidden" name="action" value="hide_user_chat_keep_record" />
        <button type="submit" style="width:100%;background:#ef4444;color:#fff;border:none;border-radius:10px;padding:9px;min-height:40px;font-weight:900;cursor:pointer;">
          ユーザー画面からチャットを消す（記録は残す）
        </button>
      </form>
      <div style="font-size:13px;font-weight:900;margin-bottom:6px;padding-top:10px;border-top:1px solid rgba(0,0,0,0.12);">保存済みチャット記録</div>
      {archived_chat_html}
    </div>

    <div class="blue-frame" style="margin-bottom:14px;">
      <form method="post">
        <input type="hidden" name="action" value="add_announcement" />
        <div style="font-size:17px;font-weight:900;margin-bottom:6px;">お知らせの追加</div>
        <input type="text" name="ann_title" class="input-box" placeholder="お知らせタイトル" required />
        <input type="text" name="ann_date" class="input-box" placeholder="日付" value="{datetime.now().strftime('%Y年%m月%d日')}" />
        <textarea name="ann_body" rows="3" class="input-box" placeholder="お知らせ本文" required></textarea>
        <button type="submit" style="width:100%;background:#1d4ed8;color:#fff;border:none;border-radius:10px;padding:10px;font-weight:900;cursor:pointer;">
          お知らせを追加
        </button>
      </form>
      <div style="margin-top:16px;padding-top:12px;border-top:2px solid rgba(0,0,0,0.12);">
        <div style="font-size:14px;font-weight:900;margin-bottom:6px;">登録済みお知らせ一覧（削除）</div>
        {ann_list_html}
      </div>
    </div>

    <form method="post" class="blue-frame">
      <input type="hidden" name="action" value="save_event_button" />
      <div style="font-size:17px;font-weight:900;margin-bottom:6px;">期間限定イベントボタン設定</div>
      <label style="display:flex;align-items:center;gap:6px;font-size:13px;font-weight:800;margin-bottom:8px;">
        <input type="checkbox" name="ev_enabled" value="1" {"checked" if ev_cfg.get("enabled") else ""} /> イベントボタンを有効にする
      </label>
      <div style="font-size:12px;font-weight:800;">ボタン表示名</div>
      <input type="text" name="ev_label" class="input-box" value="{ev_cfg.get('label', '')}" />
      <div style="font-size:12px;font-weight:800;">飛び先URL</div>
      <input type="url" name="ev_url" class="input-box" value="{ev_cfg.get('url', '')}" placeholder="https://..." />
      <div style="font-size:12px;font-weight:800;">表示開始日時（任意: YYYY-MM-DDTHH:MM）</div>
      <input type="text" name="ev_start" class="input-box" value="{ev_cfg.get('start_at', '')}" placeholder="2026-12-20T00:00" />
      <div style="font-size:12px;font-weight:800;">表示終了日時（任意: YYYY-MM-DDTHH:MM）</div>
      <input type="text" name="ev_end" class="input-box" value="{ev_cfg.get('end_at', '')}" placeholder="2026-12-25T23:59" />
      <button type="submit" style="width:100%;background:#1d4ed8;color:#fff;border:none;border-radius:10px;padding:10px;font-weight:900;cursor:pointer;">
        イベントボタン設定を保存
      </button>
    </form>
    """
    return render_shell(None, "管理者画面", html, is_admin_screen=True)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
