import base64
import datetime
import html
import json
import os
import random
import re
import secrets
import smtplib
import urllib.parse
from email.mime.text import MIMEText
from functools import wraps

import requests
from flask import Flask, Response, jsonify, redirect, request, session, url_for

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "yoyo-gatya-v2-secret-key")

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "miwa-admin")
SYNC_TOKEN = os.environ.get("SYNC_TOKEN", "yoyo-sync-secret-2026")

GMAIL_SENDER = os.environ.get("GMAIL_SENDER", "")
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")
GAS_NOTIFY_URL = os.environ.get("GAS_NOTIFY_URL", "").strip()
GAS_NOTIFY_TOKEN = os.environ.get("GAS_NOTIFY_TOKEN", "yoyo-gas-notify-2026").strip()

DEFAULT_AFTER_REDEEM_MESSAGE = "HPのお知らせ、またはチャットでご連絡します！少々お待ちください…"

DUP_RARITIES = ("R", "S", "SR", "UR")
DEFAULT_DUP_RATES = {"R": 0, "S": 1, "SR": 2, "UR": 3}

DB = {
    "users": [],
    "pickups": {
        "perm_1": {"key": "perm_1", "kind": "permanent", "title": "恒常 Pick UP 1", "start_at": "", "end_at": "", "image": ""},
        "perm_2": {"key": "perm_2", "kind": "permanent", "title": "恒常 Pick UP 2", "start_at": "", "end_at": "", "image": ""},
        "limited": {"key": "limited", "kind": "limited", "title": "期間限定 Pick UP", "start_at": "", "end_at": "", "image": ""},
    },
    "items": [
        {"id": 1, "pickup_key": "perm_1", "name": "交換チケット ×1", "rarity": "SR", "weight": 25.0, "ticket_grant": 1, "image": ""},
        {"id": 2, "pickup_key": "perm_1", "name": "限定アクリルスタンド", "rarity": "UR", "weight": 10.0, "ticket_grant": 0, "image": ""},
        {"id": 3, "pickup_key": "perm_1", "name": "応援ステッカー", "rarity": "R", "weight": 65.0, "ticket_grant": 0, "image": ""},
        {"id": 4, "pickup_key": "perm_2", "name": "交換チケット ×2", "rarity": "SR", "weight": 15.0, "ticket_grant": 2, "image": ""},
        {"id": 5, "pickup_key": "perm_2", "name": "缶バッジ", "rarity": "R", "weight": 85.0, "ticket_grant": 0, "image": ""},
        {"id": 6, "pickup_key": "limited", "name": "イベント限定タペストリー", "rarity": "UR", "weight": 20.0, "ticket_grant": 1, "image": ""},
        {"id": 7, "pickup_key": "limited", "name": "ミニカード", "rarity": "S", "weight": 80.0, "ticket_grant": 0, "image": ""},
    ],
    "inventory": [],
    "ticket_products": [
        {
            "id": 1,
            "title": "直筆サイン入りチェキ風カード",
            "cost": 3,
            "description": "ご希望の媒体でご案内します。",
            "image": "",
            "downloadable_after_redeem": False,
            "after_redeem_message": "",
        },
    ],
    "redemptions": [],
    "present_box": [],
    "yoyo_sync": {
        "known_users": [],
        "user_points": {},
        "synced_at": "",
        "pending_deductions": [],
    },
    "settings": {
        "admin_gmail": "",
        "dup_ticket_rates": dict(DEFAULT_DUP_RATES),
    },
}

LAST_SB_ERROR = ""


def has_supabase():
    return bool(SUPABASE_URL and SUPABASE_KEY)


def sb_headers():
    headers = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }
    if not SUPABASE_KEY.startswith(("sb_secret_", "sb_publishable_")):
        headers["Authorization"] = f"Bearer {SUPABASE_KEY}"
    return headers


def normalize_user(u):
    row = dict(u or {})
    row.setdefault("name", "")
    row.setdefault("token", "")
    row["points"] = int(row.get("points") or 0)
    row["tickets"] = int(row.get("tickets") or 0)
    return row


def merge_users(remote_rows, local_rows):
    merged = {}
    for u in local_rows or []:
        nu = normalize_user(u)
        key = nu.get("token") or f"local_{nu.get('id')}"
        merged[key] = nu
    for u in remote_rows or []:
        nu = normalize_user(u)
        key = nu.get("token") or f"remote_{nu.get('id')}"
        if key in merged:
            local_u = merged[key]
            nu["points"] = local_u.get("points", nu["points"])
            nu["tickets"] = local_u.get("tickets", nu["tickets"])
        merged[key] = nu
    return list(merged.values())


def sb_get(table, params=None):
    local_rows = list(DB.get(table, []))
    if not has_supabase():
        return [normalize_user(u) for u in local_rows] if table == "users" else local_rows
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/{table}",
            headers=sb_headers(),
            params=params or {},
            timeout=12,
        )
        if r.status_code < 400:
            data = r.json()
            if isinstance(data, list):
                if table == "users":
                    return merge_users(data, local_rows)
                return data
        else:
            print(f"[sb_getエラー] table={table} status={r.status_code} body={r.text[:200]}")
    except Exception as e:
        print(f"[sb_get例外] table={table} err={e}")
    return [normalize_user(u) for u in local_rows] if table == "users" else local_rows


def sb_insert(table, payload):
    global LAST_SB_ERROR
    LAST_SB_ERROR = ""
    rows = DB.setdefault(table, [])
    rec = dict(payload)
    if "id" not in rec:
        max_id = max([int(x.get("id", 0)) for x in rows if str(x.get("id", "")).isdigit()] or [0])
        rec["id"] = max_id + 1
    if "created_at" not in rec:
        rec["created_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows.append(rec)

    if has_supabase():
        try:
            r = requests.post(
                f"{SUPABASE_URL}/rest/v1/{table}",
                headers=sb_headers(),
                json=payload,
                timeout=12,
            )
            if r.status_code < 400 and isinstance(r.json(), list) and r.json():
                inserted = dict(r.json()[0])
                inserted.setdefault("token", payload.get("token", ""))
                inserted.setdefault("tickets", int(payload.get("tickets", 0)))
                inserted.setdefault("points", int(payload.get("points", 0)))
                rows[-1] = inserted
                return normalize_user(inserted) if table == "users" else inserted
            LAST_SB_ERROR = f"Supabase {r.status_code}: {r.text[:200]}"
            print(f"[sb_insertエラー] {LAST_SB_ERROR}")
        except Exception as e:
            LAST_SB_ERROR = f"Supabase接続エラー: {e}"
            print(f"[sb_insert例外] {LAST_SB_ERROR}")
    return normalize_user(rec) if table == "users" else rec


def sb_patch(table, filters, payload):
    rows = DB.get(table, [])
    for r in rows:
        ok = all(
            str(r.get(k)) == str(v[3:] if str(v).startswith("eq.") else v)
            for k, v in filters.items()
        )
        if ok:
            r.update(payload)

    if has_supabase():
        try:
            r = requests.patch(
                f"{SUPABASE_URL}/rest/v1/{table}",
                headers=sb_headers(),
                params=filters,
                json=payload,
                timeout=12,
            )
            if r.status_code >= 400 and "tickets" in payload:
                fallback = {k: v for k, v in payload.items() if k != "tickets"}
                if fallback:
                    requests.patch(
                        f"{SUPABASE_URL}/rest/v1/{table}",
                        headers=sb_headers(),
                        params=filters,
                        json=fallback,
                        timeout=12,
                    )
        except Exception as e:
            print(f"[sb_patch例外] table={table} err={e}")


def sb_delete(table, filters):
    rows = DB.get(table, [])
    kept = []
    for r in rows:
        matched = all(
            str(r.get(k)) == str(v[3:] if str(v).startswith("eq.") else v)
            for k, v in filters.items()
        )
        if not matched:
            kept.append(r)
    DB[table] = kept

    if has_supabase():
        try:
            requests.delete(
                f"{SUPABASE_URL}/rest/v1/{table}",
                headers=sb_headers(),
                params=filters,
                timeout=12,
            )
        except Exception as e:
            print(f"[sb_delete例外] table={table} err={e}")


def persist_state_snapshot():
    if not has_supabase():
        return
    snap = {
        "users": DB["users"],
        "pickups": DB["pickups"],
        "items": DB["items"],
        "inventory": DB["inventory"],
        "ticket_products": DB["ticket_products"],
        "present_box": DB["present_box"],
        "redemptions": DB["redemptions"],
        "yoyo_sync": DB["yoyo_sync"],
        "settings": DB["settings"],
    }
    serialized = json.dumps(snap, ensure_ascii=False)
    try:
        resp = requests.get(
            f"{SUPABASE_URL}/rest/v1/app_settings",
            headers=sb_headers(),
            params={"key": "eq.yoyo_gatya_v2_state", "limit": "1"},
            timeout=12,
        )
        if resp.status_code >= 400:
            print(f"[persist_state_snapshot GETエラー] status={resp.status_code} body={resp.text[:200]}")
            return
        existing = resp.json()
        if existing:
            r = requests.patch(
                f"{SUPABASE_URL}/rest/v1/app_settings",
                headers=sb_headers(),
                params={"key": "eq.yoyo_gatya_v2_state"},
                json={"value": serialized},
                timeout=15,
            )
            if r.status_code >= 400:
                print(f"[persist_state_snapshot PATCHエラー] status={r.status_code} body={r.text[:200]}")
        else:
            r = requests.post(
                f"{SUPABASE_URL}/rest/v1/app_settings",
                headers=sb_headers(),
                json={"key": "yoyo_gatya_v2_state", "value": serialized},
                timeout=15,
            )
            if r.status_code >= 400:
                print(f"[persist_state_snapshot POSTエラー] status={r.status_code} body={r.text[:200]}")
    except Exception as e:
        print(f"[persist_state_snapshot例外] {e}")


def load_state_snapshot():
    if not has_supabase():
        print("[load_state_snapshot] Supabase未設定")
        return
    try:
        resp = requests.get(
            f"{SUPABASE_URL}/rest/v1/app_settings",
            headers=sb_headers(),
            params={"key": "eq.yoyo_gatya_v2_state", "limit": "1"},
            timeout=12,
        )
        if resp.status_code >= 400:
            print(f"[load_state_snapshotエラー] status={resp.status_code} body={resp.text[:200]}")
            return
        rows = resp.json()
        if rows and rows[0].get("value"):
            snap = json.loads(rows[0]["value"])
            for k in ("users", "pickups", "items", "inventory", "ticket_products", "present_box", "redemptions", "yoyo_sync", "settings"):
                if k in snap:
                    DB[k] = snap[k]
            DB["yoyo_sync"].setdefault("known_users", [])
            DB["settings"].setdefault("admin_gmail", "")
            DB["settings"].setdefault("dup_ticket_rates", dict(DEFAULT_DUP_RATES))
            for p in DB.get("ticket_products", []):
                p.setdefault("downloadable_after_redeem", False)
                p.setdefault("after_redeem_message", "")
            print(f"[load_state_snapshot成功] users={len(DB.get('users', []))} items={len(DB.get('items', []))} products={len(DB.get('ticket_products', []))}")
        else:
            print("[load_state_snapshot] スナップショット行なし")
    except Exception as e:
        print(f"[load_state_snapshot例外] {e}")


load_state_snapshot()


def parse_dt(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        return datetime.datetime.fromisoformat(s)
    except Exception:
        return None


def is_pickup_active(p):
    if p.get("kind") != "limited":
        return True
    now = datetime.datetime.now()
    st = parse_dt(p.get("start_at"))
    en = parse_dt(p.get("end_at"))
    if st and now < st:
        return False
    if en and now > en:
        return False
    return True


def find_user_by_token(token):
    for u in sb_get("users"):
        if u.get("token") == token:
            return normalize_user(u)
    return None


def has_user_redeemed_product(user_obj, product_obj) -> bool:
    if not user_obj or not product_obj:
        return False
    uid = user_obj.get("id")
    ptitle = product_obj.get("title")
    pid = product_obj.get("id")
    for r in DB.get("redemptions", []):
        if str(r.get("user_id")) == str(uid):
            if r.get("product_id") is not None and str(r.get("product_id")) == str(pid):
                return True
            if r.get("product_title") == ptitle:
                return True
    return False


def get_dup_ticket_rates() -> dict:
    saved = (DB.get("settings") or {}).get("dup_ticket_rates") or {}
    out = dict(DEFAULT_DUP_RATES)
    for k, v in saved.items():
        key = str(k).strip().upper()
        if key:
            try:
                out[key] = max(0, int(v))
            except Exception:
                pass
    return out


def dup_ticket_value(rarity: str) -> int:
    r = (rarity or "R").strip().upper()
    rates = get_dup_ticket_rates()
    return int(rates.get(r, 0))


def decode_image_source(src: str):
    src = (src or "").strip()
    if not src:
        return None, None
    m = re.match(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.+)$", src, re.DOTALL)
    if m:
        mime = m.group(1).lower()
        try:
            raw = base64.b64decode(m.group(2), validate=False)
            return mime, raw
        except Exception:
            return None, None
    if src.startswith("http://") or src.startswith("https://"):
        try:
            r = requests.get(src, timeout=10)
            if r.status_code < 400:
                mime = (r.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip().lower()
                return mime, r.content
        except Exception:
            return None, None
    return None, None


def mime_to_ext(mime: str) -> str:
    return {
        "image/png": "png",
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        "image/webp": "webp",
        "image/gif": "gif",
    }.get((mime or "").lower(), "png")


def send_gmail_redemption(user_obj, product):
    admin_gmail = (DB["settings"].get("admin_gmail") or "").strip()
    recipient = admin_gmail or GMAIL_SENDER

    if GAS_NOTIFY_URL:
        payload = {
            "token": GAS_NOTIFY_TOKEN,
            "recipient": recipient,
            "user_name": user_obj.get("name", ""),
            "user_token": user_obj.get("token", ""),
            "product_title": product.get("title", ""),
            "cost": int(product.get("cost", 0)),
        }
        try:
            r = requests.post(GAS_NOTIFY_URL, json=payload, timeout=15)
            data = r.json() if r.content else {}
            if r.status_code < 400 and data.get("ok"):
                print(f"[GAS通知成功] to={recipient} / product={product.get('title')}")
                return True
            print(f"[GAS通知エラー] status={r.status_code} body={data}")
            return False
        except Exception as e:
            print(f"[GAS通知例外] {e}")
            return False

    if not recipient or not GMAIL_SENDER or not GMAIL_APP_PASSWORD:
        print(
            f"[Gmail通知スキップ] GAS_NOTIFY_URL未設定 / "
            f"recipient={bool(recipient)}, sender={bool(GMAIL_SENDER)}, app_pass={bool(GMAIL_APP_PASSWORD)}"
        )
        return False

    body = (
        f"チケット交換が発生しました。\n\n"
        f"ユーザー名: {user_obj.get('name')}\n"
        f"専用URLトークン: {user_obj.get('token')}\n"
        f"交換グッズ: {product.get('title')}（必要チケット: {product.get('cost')}枚）\n"
    )
    try:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = f"【ガチャ交換通知】{user_obj.get('name')}さんが「{product.get('title')}」を交換"
        msg["From"] = GMAIL_SENDER
        msg["To"] = recipient
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as srv:
            srv.login(GMAIL_SENDER, GMAIL_APP_PASSWORD)
            srv.sendmail(GMAIL_SENDER, [recipient], msg.as_string())
        print(f"[Gmail通知成功] to={recipient} / product={product.get('title')}")
        return True
    except Exception as e:
        print(f"[Gmail通知エラー] {e}")
        return False


def admin_required(f):
    @wraps(f)
    def wrap(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrap


CSS = """
<style>
  :root {
    --bg-top: #0b1736;
    --surface: rgba(255, 255, 255, 0.96);
    --surface-soft: #f1f5ff;
    --ink: #0f172a;
    --border: rgba(148, 163, 184, 0.28);
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Hiragino Kaku Gothic ProN", "Yu Gothic", sans-serif;
    background: radial-gradient(circle at 50% -10%, #3b82f6 0%, var(--bg-top) 55%, #070d1f 100%);
    min-height: 100vh;
    color: var(--ink);
    padding: 0 0 88px;
  }
  .sticky-head {
    position: sticky; top: 0; z-index: 30;
    backdrop-filter: blur(14px);
    background: rgba(11, 23, 54, 0.82);
    border-bottom: 1px solid rgba(255, 255, 255, 0.14);
    padding: 12px 16px;
  }
  .head-inner {
    max-width: 540px; margin: 0 auto;
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
  }
  .brand-title { color: #fff; font-weight: 800; font-size: 15px; letter-spacing: 0.02em; }
  .wallet { display: flex; gap: 6px; flex-shrink: 0; }
  .chip {
    background: rgba(255, 255, 255, 0.14); color: #e0f2fe;
    border: 1px solid rgba(125, 211, 252, 0.35);
    padding: 5px 10px; border-radius: 999px; font-size: 12px; font-weight: 700;
  }
  .wrap { max-width: 540px; margin: 0 auto; padding: 14px 14px 24px; }
  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 24px;
    padding: 18px;
    margin-bottom: 14px;
    box-shadow: 0 14px 32px rgba(2, 6, 23, 0.26);
  }
  .banner {
    position: relative; overflow: hidden;
    border-radius: 18px; background: linear-gradient(135deg, #1d4ed8, #7c3aed);
    color: #fff; padding: 16px; margin-bottom: 12px;
  }
  .banner img {
    width: 100%; max-height: 240px; object-fit: contain; background: rgba(15, 23, 42, 0.35);
    border-radius: 14px; display: block; margin-top: 10px;
  }
  .media-thumb {
    width: 100%; max-height: 200px; object-fit: contain; background: #e2e8f0;
    border-radius: 12px; display: block; margin-bottom: 8px;
  }
  .pickup-tabs {
    display: flex; gap: 8px; overflow-x: auto; padding-bottom: 4px; margin-bottom: 12px;
    scrollbar-width: none;
  }
  .pickup-tabs::-webkit-scrollbar { display: none; }
  .ptab {
    flex: 0 0 auto; text-decoration: none; font-size: 12px; font-weight: 800;
    padding: 8px 13px; border-radius: 999px;
    background: #e2e8f0; color: #334155;
  }
  .ptab.active {
    background: linear-gradient(135deg, #0284c7, #4f46e5); color: #fff;
    box-shadow: 0 4px 12px rgba(79, 70, 229, 0.35);
  }
  .rate-list { display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0 14px; }
  .rate-pill {
    font-size: 11px; font-weight: 700; padding: 5px 9px; border-radius: 999px;
    background: var(--surface-soft); color: #1e3a8a; border: 1px solid #bfdbfe;
  }
  .spin-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .spin-btn {
    width: 100%; border: none; border-radius: 18px; padding: 14px 12px;
    font-size: 14px; font-weight: 900; cursor: pointer;
    box-shadow: 0 6px 16px rgba(15, 23, 42, 0.2);
  }
  .spin-1 { background: linear-gradient(135deg, #38bdf8, #0284c7); color: #fff; }
  .spin-11 { background: linear-gradient(135deg, #f59e0b, #ec4899); color: #fff; }
  .box {
    background: var(--surface-soft); border: 1px solid #dbeafe;
    border-radius: 16px; padding: 13px; margin-bottom: 10px;
  }
  label { display: block; font-weight: 700; margin: 10px 0 5px; font-size: 13px; color: #334155; }
  input[type="text"], input[type="number"], input[type="password"], input[type="datetime-local"], select, textarea {
    width: 100%; padding: 12px 13px; border-radius: 14px;
    border: 1.5px solid #cbd5e1; background: #fff; font-size: 15px;
  }
  .check-row {
    display: flex; align-items: center; gap: 8px;
    margin: 12px 0 4px; font-size: 13px; font-weight: 700; color: #334155;
  }
  .check-row input[type="checkbox"] { width: 18px; height: 18px; margin: 0; }
  button, .btn {
    background: linear-gradient(135deg, #0284c7, #4f46e5);
    color: #fff; border: none; border-radius: 14px; padding: 12px 16px;
    font-weight: 800; font-size: 14px; cursor: pointer; text-decoration: none;
    display: inline-flex; align-items: center; justify-content: center; gap: 6px; margin-top: 8px;
  }
  .btn-sm { padding: 7px 11px; font-size: 12px; border-radius: 10px; margin-top: 0; }
  .btn-dl {
    background: #0f172a; color: #fff; text-decoration: none;
    padding: 6px 10px; border-radius: 10px; font-size: 11px; font-weight: 800;
    display: inline-flex; align-items: center; gap: 4px;
  }
  .btn-danger {
    background: #ef4444; color: #fff; border: none; border-radius: 10px;
    padding: 7px 11px; font-size: 12px; font-weight: 800; cursor: pointer; margin-top: 0;
  }
  .toast {
    background: #fffbeb; color: #78350f; border: 1.5px solid #f59e0b;
    border-radius: 18px; padding: 12px 14px; font-size: 13px; font-weight: 700;
    margin-bottom: 12px; box-shadow: 0 8px 20px rgba(0, 0, 0, 0.16);
  }
  .modal-backdrop {
    position: fixed; inset: 0; z-index: 80;
    background: rgba(2, 6, 23, 0.72); backdrop-filter: blur(6px);
    display: flex; align-items: center; justify-content: center; padding: 18px;
  }
  .modal-card {
    width: 100%; max-width: 420px; background: #fff; border-radius: 24px;
    padding: 24px 20px; text-align: center; box-shadow: 0 24px 48px rgba(0, 0, 0, 0.4);
  }
  .bottom-nav {
    position: fixed; left: 0; right: 0; bottom: 0; z-index: 40;
    background: rgba(11, 23, 54, 0.94); backdrop-filter: blur(16px);
    border-top: 1px solid rgba(255, 255, 255, 0.14);
    padding: 8px 10px calc(8px + env(safe-area-inset-bottom));
  }
  .bottom-inner {
    max-width: 540px; margin: 0 auto;
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px;
  }
  .bnav-item {
    text-decoration: none; color: #94a3b8; text-align: center;
    font-size: 11px; font-weight: 800; padding: 7px 4px; border-radius: 12px;
  }
  .bnav-item.active { background: rgba(56, 189, 248, 0.22); color: #fff; }
  .badge-new {
    background: #f43f5e; color: #fff; font-size: 10px; font-weight: 900;
    padding: 2px 7px; border-radius: 999px; margin-left: 6px;
  }
</style>
<script>
function bindFileToHidden(fileId, hiddenId, previewId) {
  const f = document.getElementById(fileId);
  const h = document.getElementById(hiddenId);
  const p = previewId ? document.getElementById(previewId) : null;
  if (!f || !h) return;
  f.addEventListener("change", () => {
    const file = f.files && f.files[0];
    if (!file) return;
    const r = new FileReader();
    r.onload = (e) => {
      const val = e.target.result || "";
      h.value = val;
      if (p && val) { p.src = val; p.style.display = "block"; }
    };
    r.readAsDataURL(file);
  });
}
function copyText(txt) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(() => alert("専用URLをコピーしました！"));
  }
}
document.addEventListener("DOMContentLoaded", () => {
  ["perm_1", "perm_2", "limited"].forEach(k => bindFileToHidden("img_file_" + k, "img_hidden_" + k, "img_prev_" + k));
  bindFileToHidden("item_img_file", "item_img_hidden", "item_img_prev");
  bindFileToHidden("prod_img_file", "prod_img_hidden", "prod_img_prev");
});
</script>
"""


def page_shell(title, body, msg="", header_html="", modal_html=""):
    msg_html = f'<div class="toast">{msg}</div>' if msg else ""
    return (
        f"<!doctype html><html lang='ja'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>"
        f"<title>{title}</title>{CSS}</head><body>"
        f"{header_html}<div class='wrap'>{msg_html}{body}</div>{modal_html}</body></html>"
    )


def get_pickup_weight_totals():
    totals = {}
    for it in DB["items"]:
        k = it.get("pickup_key", "perm_1")
        totals[k] = totals.get(k, 0.0) + max(0.0, float(it.get("weight") or 0.0))
    return totals


@app.route("/media/<kind>/<obj_id>")
def serve_media(kind, obj_id):
    try:
        src = ""
        filename = f"{kind}_{obj_id}"
        is_download = request.args.get("download") == "1"

        if kind == "pickup" and obj_id in DB["pickups"]:
            p = DB["pickups"][obj_id]
            src = p.get("image") or ""
            filename = p.get("title") or filename
        elif kind == "item":
            it = next((x for x in DB["items"] if str(x.get("id")) == str(obj_id)), None)
            if it:
                src = it.get("image") or ""
                filename = it.get("name") or filename
        elif kind == "product":
            product_obj = next((x for x in DB["ticket_products"] if str(x.get("id")) == str(obj_id)), None)
            if product_obj:
                src = product_obj.get("image") or ""
                filename = product_obj.get("title") or filename
                if is_download:
                    if not product_obj.get("downloadable_after_redeem"):
                        return Response("Download is disabled for this product.", status=403)
                    u_token = (request.args.get("u") or "").strip()
                    user_obj = find_user_by_token(u_token) if u_token else None
                    if not session.get("is_admin") and not has_user_redeemed_product(user_obj, product_obj):
                        return Response("Redemption required to download.", status=403)

        mime, raw = decode_image_source(src)
        if not raw:
            return Response(status=404)

        ext = mime_to_ext(mime or "image/png")
        safe_name = re.sub(r'[\\/:*?"<>|]+', "_", str(filename)).strip() or f"{kind}_{obj_id}"
        ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", safe_name).strip("_") or f"{kind}_{obj_id}"
        quoted_utf8 = urllib.parse.quote(f"{safe_name}.{ext}")

        headers = {}
        if is_download:
            headers["Content-Disposition"] = (
                f'attachment; filename="{ascii_name}.{ext}"; filename*=UTF-8\'\'{quoted_utf8}'
            )
        return Response(raw, mimetype=mime or "image/png", headers=headers)
    except Exception as e:
        print(f"[serve_mediaエラー] kind={kind} id={obj_id} err={e}")
        return Response("Media error", status=500)


@app.route("/")
def root():
    return page_shell(
        "ガチャ部屋（専用URL案内）",
        """
        <div class="card" style="text-align:center;margin-top:24px;">
          <h2 style="margin:0 0 8px;">専用URLガチャ</h2>
          <p style="color:#475569;font-size:14px;line-height:1.6;">
            ログイン不要です。管理者から発行された<strong>あなた専用URL</strong>（<code>/u/xxxxx</code>）から開くと、専用のガチャ・交換所・プレゼントBOXが使えます。
          </p>
          <a class="btn" href="/admin">管理者画面へ</a>
        </div>
        """,
    )


@app.route("/api/sync_points", methods=["POST"])
def api_sync_points():
    data = request.get_json(silent=True) or {}
    if data.get("token") != SYNC_TOKEN:
        return jsonify({"error": "invalid token"}), 403
    pts_map = data.get("user_points") or {}
    clean = {}
    for name, val in pts_map.items():
        try:
            clean[str(name)] = max(0, int(val))
        except Exception:
            clean[str(name)] = 0
    known = list(dict.fromkeys([str(x) for x in (data.get("known_users") or []) if str(x).strip()] + list(clean.keys())))
    DB["yoyo_sync"]["known_users"] = known
    DB["yoyo_sync"]["user_points"] = clean
    DB["yoyo_sync"]["synced_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for u in sb_get("users"):
        uname = (u.get("name") or "").strip()
        if uname in clean:
            sb_patch("users", {"token": f"eq.{u.get('token')}"}, {"points": clean[uname]})
    persist_state_snapshot()
    return jsonify({"status": "ok", "count": len(clean), "known_users_count": len(known), "synced_at": DB["yoyo_sync"]["synced_at"]})


@app.route("/api/yoyo/pending_deductions", methods=["GET"])
def api_yoyo_pending_deductions():
    if request.args.get("token") != SYNC_TOKEN:
        return jsonify({"error": "invalid token"}), 403
    pending = [d for d in DB["yoyo_sync"]["pending_deductions"] if not d.get("acked")]
    return jsonify({"deductions": pending})


@app.route("/api/yoyo/ack_deductions", methods=["POST"])
def api_yoyo_ack_deductions():
    data = request.get_json(silent=True) or {}
    if data.get("token") != SYNC_TOKEN:
        return jsonify({"error": "invalid token"}), 403
    ids = set(str(x) for x in (data.get("ids") or []))
    for d in DB["yoyo_sync"]["pending_deductions"]:
        if str(d.get("id")) in ids:
            d["acked"] = True
    persist_state_snapshot()
    return jsonify({"status": "ok"})


@app.route("/u/<token>", methods=["GET", "POST"])
def user_home(token):
    user = find_user_by_token(token)
    if not user:
        return page_shell("URL無効", "<div class='card'><h3>この専用URLは無効か削除されています。</h3></div>")

    msg = ""
    tab = request.args.get("tab") or request.form.get("tab") or "gacha"
    active_pickup = request.args.get("pickup") or request.form.get("pickup") or "perm_1"
    modal_html = ""

    if request.method == "POST":
        action = request.form.get("action")
        if action == "close_redeem_modal":
            session.pop(f"redeem_done_{token}", None)
            return redirect(url_for("user_home", token=token, tab="gacha"))

        elif action == "spin":
            p_key = request.form.get("pickup_key", "perm_1")
            p_cfg = DB["pickups"].get(p_key)
            if not p_cfg or not is_pickup_active(p_cfg):
                msg = "このピックアップは開催期間外のため利用できません。"
            else:
                count = 11 if request.form.get("count") == "11" else 1
                cost = 1000 if count == 11 else 100
                cur_pts = int(user.get("points", 0))
                if cur_pts < cost:
                    msg = f"ポイントが足りません（必要: {cost}p / 所持: {cur_pts}p）。"
                else:
                    pool = [it for it in DB["items"] if it.get("pickup_key") == p_key]
                    if not pool:
                        msg = "このピックアップには景品が登録されていません。"
                    else:
                        new_pts = cur_pts - cost
                        sb_patch("users", {"token": f"eq.{token}"}, {"points": new_pts})
                        user["points"] = new_pts
                        DB["yoyo_sync"]["pending_deductions"].append(
                            {
                                "id": secrets.token_hex(6),
                                "username": user.get("name"),
                                "points_used": cost,
                                "reason": f"ガチャ{count}回({p_cfg.get('title')})",
                                "acked": False,
                                "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            }
                        )
                        weights = [max(0.0001, float(it.get("weight") or 0.0001)) for it in pool]
                        results = []
                        granted_tickets = 0
                        for _ in range(count):
                            chosen = random.choices(pool, weights=weights, k=1)[0]
                            results.append(chosen["name"])
                            granted_tickets += int(chosen.get("ticket_grant", 0))
                            inv = next(
                                (x for x in DB["inventory"] if x["user_id"] == user["id"] and x["item_id"] == chosen["id"]),
                                None,
                            )
                            if inv:
                                inv["count"] = int(inv["count"]) + 1
                            else:
                                DB["inventory"].append(
                                    {
                                        "id": len(DB["inventory"]) + 1,
                                        "user_id": user["id"],
                                        "item_id": chosen["id"],
                                        "count": 1,
                                        "obtained_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                                    }
                                )
                        if granted_tickets:
                            user["tickets"] = int(user.get("tickets", 0)) + granted_tickets
                            sb_patch("users", {"token": f"eq.{token}"}, {"tickets": user["tickets"]})
                        persist_state_snapshot()
                        msg = f"{count}回ガチャ結果: " + "、".join(results)

        elif action == "convert_dup_to_ticket":
            tab = "inv"
            inv_id = int(request.form.get("inv_id", "0"))
            inv = next((x for x in DB["inventory"] if int(x["id"]) == inv_id and x["user_id"] == user["id"]), None)
            it = next((x for x in DB["items"] if x["id"] == inv["item_id"]), None) if inv else None
            rarity = (it.get("rarity") or "R").strip().upper() if it else "R"
            conv = dup_ticket_value(rarity)
            if inv and it and int(inv.get("count", 0)) >= 2 and conv > 0:
                inv["count"] = int(inv["count"]) - 1
                user["tickets"] = int(user.get("tickets", 0)) + conv
                sb_patch("users", {"token": f"eq.{token}"}, {"tickets": user["tickets"]})
                persist_state_snapshot()
                msg = f"「{it['name']}」({rarity})のダブり1個をチケット {conv}枚 に交換しました。"
            else:
                msg = "ダブり（2個以上所持）がないか、交換対象外のレアリティです。"

        elif action == "redeem":
            tab = "shop"
            prod_id = int(request.form.get("product_id", "0"))
            prod = next((p for p in DB["ticket_products"] if int(p["id"]) == prod_id), None)
            if prod:
                cost = int(prod.get("cost", 1))
                if int(user.get("tickets", 0)) < cost:
                    msg = f"チケットが足りません（必要: {cost}枚 / 所持: {user.get('tickets', 0)}枚）。"
                else:
                    user["tickets"] = int(user.get("tickets", 0)) - cost
                    sb_patch("users", {"token": f"eq.{token}"}, {"tickets": user["tickets"]})
                    DB["redemptions"].append(
                        {
                            "id": len(DB["redemptions"]) + 1,
                            "user_id": user["id"],
                            "user_name": user["name"],
                            "product_id": prod["id"],
                            "product_title": prod["title"],
                            "cost": cost,
                            "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        }
                    )
                    persist_state_snapshot()
                    sent = send_gmail_redemption(user, prod)
                    if not sent:
                        msg = "交換は完了しましたが、メール通知の送信に失敗しました（RenderのLogsを確認してください）。"
                    after_msg = (prod.get("after_redeem_message") or "").strip() or DEFAULT_AFTER_REDEEM_MESSAGE
                    session[f"redeem_done_{token}"] = {
                        "title": prod["title"],
                        "product_id": prod["id"],
                        "message": after_msg,
                        "downloadable": bool(prod.get("downloadable_after_redeem") and prod.get("image")),
                    }

        elif action == "claim_present":
            tab = "box"
            box_id = int(request.form.get("box_id", "0"))
            gift = next((g for g in DB["present_box"] if int(g["id"]) == box_id and g["user_id"] == user["id"]), None)
            if gift and not gift.get("claimed"):
                gift["claimed"] = True
                user["points"] = int(user.get("points", 0)) + int(gift.get("points", 0))
                user["tickets"] = int(user.get("tickets", 0)) + int(gift.get("tickets", 0))
                sb_patch("users", {"token": f"eq.{token}"}, {"points": user["points"], "tickets": user["tickets"]})
                persist_state_snapshot()
                msg = f"プレゼントを受け取りました（+{gift.get('points',0)}p / +{gift.get('tickets',0)}枚）。"

    redeem_info = session.get(f"redeem_done_{token}")
    if redeem_info:
        if isinstance(redeem_info, dict):
            redeem_title = redeem_info.get("title", "")
            redeem_msg = redeem_info.get("message") or DEFAULT_AFTER_REDEEM_MESSAGE
            can_dl = bool(redeem_info.get("downloadable"))
            prod_id_for_dl = redeem_info.get("product_id")
        else:
            redeem_title = str(redeem_info)
            redeem_msg = DEFAULT_AFTER_REDEEM_MESSAGE
            can_dl = False
            prod_id_for_dl = None

        dl_btn = ""
        if can_dl and prod_id_for_dl is not None:
            dl_btn = (
                f"<div style='margin-bottom:12px;'>"
                f"<a class='btn-dl' href='/media/product/{prod_id_for_dl}?download=1&u={token}'>交換済み画像をダウンロード</a>"
                f"</div>"
            )
        safe_title = html.escape(str(redeem_title))
        safe_msg = html.escape(str(redeem_msg)).replace("\n", "<br>")
        modal_html = f"""
        <div class="modal-backdrop">
          <div class="modal-card">
            <div style="font-size:16px;font-weight:900;color:#0f172a;margin-bottom:8px;">「{safe_title}」の交換を受け付けました</div>
            <p style="font-size:14px;color:#334155;line-height:1.7;margin:0 0 16px;">
              {safe_msg}
            </p>
            {dl_btn}
            <form method="post" style="margin:0;">
              <input type="hidden" name="action" value="close_redeem_modal">
              <button type="submit" style="width:100%;">閉じる</button>
            </form>
          </div>
        </div>
        """

    unread_gifts = sum(1 for g in DB["present_box"] if g["user_id"] == user["id"] and not g.get("claimed"))
    gift_badge = f"<span class='badge-new'>{unread_gifts}</span>" if unread_gifts else ""

    header_html = f"""
    <div class="sticky-head">
      <div class="head-inner">
        <div class="brand-title">{user.get('name','')} さん</div>
        <div class="wallet">
          <span class="chip">{user.get('points',0)}p</span>
          <span class="chip">🎫 {user.get('tickets',0)}</span>
        </div>
      </div>
    </div>
    """

    bottom_nav = f"""
    <nav class="bottom-nav">
      <div class="bottom-inner">
        <a class="bnav-item {'active' if tab=='gacha' else ''}" href="/u/{token}?tab=gacha">✨ ガチャ</a>
        <a class="bnav-item {'active' if tab=='shop' else ''}" href="/u/{token}?tab=shop">🎁 交換所</a>
        <a class="bnav-item {'active' if tab=='box' else ''}" href="/u/{token}?tab=box">📩 BOX{gift_badge}</a>
        <a class="bnav-item {'active' if tab=='inv' else ''}" href="/u/{token}?tab=inv">📦 所持</a>
      </div>
    </nav>
    """

    visible_pickups = [DB["pickups"][k] for k in ("perm_1", "perm_2", "limited") if is_pickup_active(DB["pickups"][k])]
    if not any(p["key"] == active_pickup for p in visible_pickups) and visible_pickups:
        active_pickup = visible_pickups[0]["key"]

    if tab == "shop":
        shop_cards = ""
        for p in DB["ticket_products"]:
            img_block = ""
            if p.get("image"):
                img_block = f"<img class='media-thumb' src='/media/product/{p['id']}' alt='{p['title']}'>"
            shop_cards += f"""
            <form method="post" class="box">
              {img_block}
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                <strong style="font-size:15px;">{p['title']}</strong>
                <span class="rate-pill">🎫 {p['cost']}枚</span>
              </div>
              <div style="font-size:13px;color:#475569;margin-top:6px;line-height:1.5;">{p.get('description','')}</div>
              <input type="hidden" name="action" value="redeem">
              <input type="hidden" name="tab" value="shop">
              <input type="hidden" name="product_id" value="{p['id']}">
              <button type="submit" style="width:100%;">交換する</button>
            </form>
            """
        prod_map = {str(p["id"]): p for p in DB["ticket_products"]}
        prod_by_title = {p["title"]: p for p in DB["ticket_products"]}
        my_reds = [r for r in DB["redemptions"] if str(r.get("user_id")) == str(user["id"])]
        dl_items = []
        seen_dl = set()
        for r in reversed(my_reds):
            p = prod_map.get(str(r.get("product_id"))) or prod_by_title.get(r.get("product_title"))
            if p and p.get("image") and p.get("downloadable_after_redeem") and p["id"] not in seen_dl:
                seen_dl.add(p["id"])
                dl_items.append(
                    f"<div class='box' style='display:flex;justify-content:space-between;align-items:center;gap:8px;'>"
                    f"<strong>{p['title']}</strong>"
                    f"<a class='btn-dl' href='/media/product/{p['id']}?download=1&u={token}'>ダウンロード</a></div>"
                )
        dl_section = (
            f"<div style='margin-top:16px;'><strong style='font-size:13px;'>交換済みダウンロード可能グッズ</strong>{''.join(dl_items)}</div>"
            if dl_items
            else ""
        )
        body = f"<div class='card'><h3 style='margin:0 0 12px;'>チケット交換所</h3>{shop_cards or '交換商品はありません。'}{dl_section}</div>" + bottom_nav

    elif tab == "box":
        my_gifts = [g for g in DB["present_box"] if g["user_id"] == user["id"]]
        box_html = ""
        for g in reversed(my_gifts):
            btn = (
                f"<form method='post' style='margin:0;'><input type='hidden' name='action' value='claim_present'>"
                f"<input type='hidden' name='tab' value='box'><input type='hidden' name='box_id' value='{g['id']}'>"
                f"<button class='btn-sm' type='submit'>受け取る</button></form>"
                if not g.get("claimed")
                else "<span class='rate-pill' style='background:#e2e8f0;color:#475569;border:none;'>受取済み</span>"
            )
            box_html += f"""
            <div class="box">
              <div style="font-size:11px;color:#64748b;">{g.get('created_at','')}</div>
              <div style="font-weight:800;font-size:14px;margin:4px 0;">{g.get('message','')}</div>
              <div style="font-size:13px;color:#1e3a8a;">+{g.get('points',0)}p / 🎫 +{g.get('tickets',0)}枚</div>
              <div style="margin-top:8px;">{btn}</div>
            </div>
            """
        body = f"<div class='card'><h3 style='margin:0 0 12px;'>プレゼントBOX</h3>{box_html or 'プレゼントはまだありません。'}</div>" + bottom_nav

    elif tab == "inv":
        item_map = {it["id"]: it for it in DB["items"]}
        rows = [x for x in DB["inventory"] if x["user_id"] == user["id"]]
        dup_rates = get_dup_ticket_rates()
        inv_blocks = []
        for x in rows:
            it = item_map.get(x["item_id"], {})
            it_id = it.get("id")
            rarity = (it.get("rarity") or "R").strip().upper()
            cnt = int(x.get("count", 0))
            img_part = ""
            if it.get("image") and it_id is not None:
                img_part = (
                    f"<img class='media-thumb' src='/media/item/{it_id}' alt='{it.get('name','景品')}'>"
                    f"<div style='text-align:right;margin-bottom:6px;'><a class='btn-dl' href='/media/item/{it_id}?download=1'>ダウンロード</a></div>"
                )
            dup_btn = ""
            conv = dup_ticket_value(rarity)
            if cnt >= 2 and conv > 0:
                dup_btn = (
                    f"<form method='post' style='margin:6px 0 0;'>"
                    f"<input type='hidden' name='action' value='convert_dup_to_ticket'>"
                    f"<input type='hidden' name='tab' value='inv'>"
                    f"<input type='hidden' name='inv_id' value='{x['id']}'>"
                    f"<button class='btn-sm' type='submit'>ダブり1個を🎫+{conv}枚に交換</button></form>"
                )
            inv_blocks.append(
                f"<div class='box'><div style='display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;'>"
                f"<strong>{it.get('name','景品')}</strong><span class='rate-pill'>{rarity} · × {cnt}</span></div>{img_part}{dup_btn}</div>"
            )
        inv_html = "".join(inv_blocks) or "<div class='box'>まだ獲得アイテムはありません。</div>"
        rate_note = " / ".join([f"{rk}:{dup_rates.get(rk, 0)}枚" for rk in ("UR", "SR", "S", "R")])
        body = (
            f"<div class='card'><h3 style='margin:0 0 8px;'>獲得一覧</h3>"
            f"<div style='font-size:12px;color:#475569;margin-bottom:10px;'>※所持2個以上のダブりは手動でチケットに交換できます（{rate_note}）。</div>"
            f"{inv_html}</div>" + bottom_nav
        )

    else:
        tabs_html = "".join(
            [
                f"<a class='ptab {'active' if p['key']==active_pickup else ''}' href='/u/{token}?tab=gacha&pickup={p['key']}'>{p['title']}</a>"
                for p in visible_pickups
            ]
        )
        cur_p = DB["pickups"].get(active_pickup) or (visible_pickups[0] if visible_pickups else None)
        if not cur_p:
            body = "<div class='card'>現在開催中のピックアップはありません。</div>" + bottom_nav
        else:
            img_html = ""
            if cur_p.get("image"):
                img_html = (
                    f"<img src='/media/pickup/{cur_p['key']}' alt='pickup'>"
                    f"<div style='text-align:right;margin-top:6px;'><a class='btn-dl' href='/media/pickup/{cur_p['key']}?download=1'>画像をダウンロード</a></div>"
                )
            pool = [it for it in DB["items"] if it.get("pickup_key") == cur_p["key"]]
            total_w = sum(max(0.0, float(it.get("weight") or 0.0)) for it in pool) or 1.0
            pool_html = "".join(
                [
                    f"<span class='rate-pill'>{it['name']} · {it['rarity']} ({float(it['weight'])/total_w*100:.2f}%)</span>"
                    for it in pool
                ]
            )
            body = f"""
            <div class="pickup-tabs">{tabs_html}</div>
            <div class="card">
              <div class="banner">
                <div style="font-size:11px;opacity:0.9;">{'LIMITED PICK UP' if cur_p.get('kind')=='limited' else 'PERMANENT PICK UP'}</div>
                <div style="font-size:18px;font-weight:900;margin-top:2px;">{cur_p['title']}</div>
                <div style="font-size:11px;opacity:0.85;margin-top:4px;">期間: {cur_p.get('start_at') or '常時'} 〜 {cur_p.get('end_at') or '未設定'}</div>
                {img_html}
              </div>
              <div style="font-size:12px;font-weight:800;color:#475569;">排出ラインナップ</div>
              <div class="rate-list">{pool_html}</div>
              <form method="post" class="spin-row">
                <input type="hidden" name="action" value="spin">
                <input type="hidden" name="pickup_key" value="{cur_p['key']}">
                <button class="spin-btn spin-1" type="submit" name="count" value="1">1回まわす<br><span style="font-size:11px;opacity:0.92;">100p</span></button>
                <button class="spin-btn spin-11" type="submit" name="count" value="11">11連まわす<br><span style="font-size:11px;opacity:0.92;">1000p</span></button>
              </form>
            </div>
            """ + bottom_nav

    return page_shell("ガチャ部屋", body, msg=msg, header_html=header_html, modal_html=modal_html)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    msg = ""
    if request.method == "POST":
        if request.form.get("password") == ADMIN_PASS:
            session["is_admin"] = True
            return redirect(url_for("admin_page"))
        msg = "パスワードが違います。"
    return page_shell(
        "管理者ログイン",
        """
        <div class="card" style="margin-top:24px;">
          <h3 style="margin:0 0 8px;">管理者ログイン</h3>
          <form method="post">
            <label>パスワード</label>
            <input type="password" name="password">
            <button type="submit" style="width:100%;">ログイン</button>
          </form>
        </div>
        """,
        msg=msg,
    )


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin_page():
    msg = ""
    base_url = request.host_url.rstrip("/")

    if request.method == "POST":
        sec = request.form.get("section")
        if sec == "create_user":
            name = (request.form.get("yoyo_user_select") or request.form.get("name") or "").strip()
            if name:
                yoyo_pts = int(DB["yoyo_sync"]["user_points"].get(name, request.form.get("points") or 0))
                tok = secrets.token_urlsafe(8)
                u = sb_insert("users", {"name": name, "token": tok, "points": yoyo_pts, "tickets": 0})
                persist_state_snapshot()
                full_url = f"{base_url}/u/{u.get('token', tok)}"
                err_note = f"（注意: {LAST_SB_ERROR}）" if LAST_SB_ERROR else ""
                msg = f"{name} さんの専用ガチャURLを発行しました: {full_url} {err_note}"
            else:
                msg = "ヨヨに登録された名前を選択してください。"

        elif sec == "delete_user":
            uid = request.form.get("user_id")
            tok = request.form.get("token")
            if uid or tok:
                target = next(
                    (u for u in sb_get("users") if (tok and u.get("token") == tok) or (uid and str(u.get("id")) == str(uid))),
                    None,
                )
                if tok:
                    sb_delete("users", {"token": f"eq.{tok}"})
                    DB["users"] = [u for u in DB["users"] if u.get("token") != tok]
                if uid:
                    sb_delete("users", {"id": f"eq.{uid}"})
                    DB["users"] = [u for u in DB["users"] if str(u.get("id")) != str(uid)]
                    DB["present_box"] = [g for g in DB["present_box"] if str(g.get("user_id")) != str(uid)]
                    DB["inventory"] = [x for x in DB["inventory"] if str(x.get("user_id")) != str(uid)]
                persist_state_snapshot()
                msg = f"「{target.get('name', 'ユーザー') if target else uid}」の専用URL・アカウントを削除しました。"

        elif sec == "save_pickup":
            k = request.form.get("pickup_key")
            if k in DB["pickups"]:
                p = DB["pickups"][k]
                p["title"] = (request.form.get("title") or p["title"]).strip()
                p["start_at"] = (request.form.get("start_at") or "").strip()
                p["end_at"] = (request.form.get("end_at") or "").strip()
                new_img = (request.form.get("image") or "").strip()
                if new_img:
                    p["image"] = new_img
                persist_state_snapshot()
                msg = f"{p['title']} の設定を保存しました。"

        elif sec == "add_item":
            k = request.form.get("pickup_key", "perm_1")
            name = (request.form.get("name") or "").strip()
            if name:
                try:
                    w_val = float(request.form.get("weight") or 10.0)
                except ValueError:
                    w_val = 10.0
                rarity = (request.form.get("rarity") or "R").strip().upper()
                if rarity not in DUP_RARITIES:
                    rarity = "R"
                max_id = max([int(x["id"]) for x in DB["items"]] or [0]) + 1
                DB["items"].append(
                    {
                        "id": max_id,
                        "pickup_key": k,
                        "name": name,
                        "rarity": rarity,
                        "weight": max(0.0001, w_val),
                        "ticket_grant": max(0, int(request.form.get("ticket_grant") or 0)),
                        "image": (request.form.get("image") or "").strip(),
                    }
                )
                persist_state_snapshot()
                msg = f"景品「{name}」を追加しました。"

        elif sec == "delete_item":
            item_id = request.form.get("item_id")
            if item_id:
                target = next((it for it in DB["items"] if str(it.get("id")) == str(item_id)), None)
                DB["items"] = [it for it in DB["items"] if str(it.get("id")) != str(item_id)]
                persist_state_snapshot()
                msg = f"景品「{target.get('name', '景品') if target else item_id}」を削除しました。"

        elif sec == "update_weights":
            for it in DB["items"]:
                raw = request.form.get(f"weight_{it['id']}")
                if raw is not None and raw != "":
                    try:
                        w_val = float(raw)
                        if w_val > 0:
                            it["weight"] = w_val
                    except ValueError:
                        pass
            persist_state_snapshot()
            msg = "排出重み（確率）を更新しました。"

        elif sec == "save_dup_rates":
            rates = {}
            for rk in DUP_RARITIES:
                raw = request.form.get(f"dup_rate_{rk}", "0")
                try:
                    rates[rk] = max(0, int(raw))
                except ValueError:
                    rates[rk] = 0
            DB["settings"]["dup_ticket_rates"] = rates
            persist_state_snapshot()
            msg = f"レアリティ別ダブり交換チケット枚数を保存しました（{rates}）。"

        elif sec == "add_product":
            title = (request.form.get("title") or "").strip()
            if title:
                max_id = max([int(x["id"]) for x in DB["ticket_products"]] or [0]) + 1
                dl_after = request.form.get("downloadable_after_redeem") == "1"
                after_msg = (request.form.get("after_redeem_message") or "").strip()
                DB["ticket_products"].append(
                    {
                        "id": max_id,
                        "title": title,
                        "cost": max(1, int(request.form.get("cost") or 1)),
                        "description": (request.form.get("description") or "").strip(),
                        "image": (request.form.get("image") or "").strip(),
                        "downloadable_after_redeem": dl_after,
                        "after_redeem_message": after_msg,
                    }
                )
                persist_state_snapshot()
                msg = f"交換商品「{title}」を登録しました。"

        elif sec == "delete_product":
            prod_id = request.form.get("product_id")
            if prod_id:
                target = next((p for p in DB["ticket_products"] if str(p.get("id")) == str(prod_id)), None)
                DB["ticket_products"] = [p for p in DB["ticket_products"] if str(p.get("id")) != str(prod_id)]
                persist_state_snapshot()
                msg = f"交換商品「{target.get('title', '商品') if target else prod_id}」を削除しました。"

        elif sec == "send_present":
            uid = int(request.form.get("user_id", "0"))
            message = (request.form.get("message") or "").strip()
            pts = int(request.form.get("points") or 0)
            tkts = int(request.form.get("tickets") or 0)
            if uid and (message or pts or tkts):
                DB["present_box"].append(
                    {
                        "id": len(DB["present_box"]) + 1,
                        "user_id": uid,
                        "message": message or "運営からのプレゼントです",
                        "points": pts,
                        "tickets": tkts,
                        "claimed": False,
                        "created_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    }
                )
                persist_state_snapshot()
                msg = "プレゼントBOXへ送信しました。"

        elif sec == "save_gmail":
            DB["settings"]["admin_gmail"] = (request.form.get("admin_gmail") or "").strip()
            persist_state_snapshot()
            msg = "通知先Gmailを保存しました。"

    users = sb_get("users")
    yoyo_names = list(
        dict.fromkeys(
            list(DB["yoyo_sync"].get("known_users") or [])
            + list((DB["yoyo_sync"].get("user_points") or {}).keys())
        )
    )
    yoyo_opts = "".join(
        [
            f"<option value='{name}'>{name} ({int(DB['yoyo_sync'].get('user_points', {}).get(name, 0))}p)</option>"
            for name in yoyo_names
        ]
    )

    user_opts = "".join(
        [
            f"<option value='{u.get('id')}'>{u.get('name','')} ({u.get('points',0)}p / {u.get('tickets',0)}枚)</option>"
            for u in users
        ]
    )
    user_list = "".join(
        [
            f"""
            <div class='box'>
              <div style='display:flex;justify-content:space-between;align-items:center;gap:8px;'>
                <strong>{u.get('name','')}</strong>
                <span class='rate-pill'>{u.get('points',0)}p / 🎫 {u.get('tickets',0)}</span>
              </div>
              <div style='margin:6px 0;word-break:break-all;font-size:12px;'>
                <a href='/u/{u.get('token','')}' target='_blank'>{base_url}/u/{u.get('token','')}</a>
              </div>
              <div style='display:flex;gap:6px;'>
                <button type='button' class='btn-sm' onclick="copyText('{base_url}/u/{u.get('token','')}')">URLコピー</button>
                <form method='post' style='margin:0;' onsubmit="return confirm('この専用URLを削除しますか？');">
                  <input type='hidden' name='section' value='delete_user'>
                  <input type='hidden' name='user_id' value='{u.get('id')}'>
                  <input type='hidden' name='token' value='{u.get('token','')}'>
                  <button type='submit' class='btn-danger'>削除</button>
                </form>
              </div>
            </div>
            """
            for u in users
        ]
    ) or "<div class='box'>未発行</div>"

    pickup_forms = ""
    for k in ("perm_1", "perm_2", "limited"):
        p = DB["pickups"][k]
        prev_img = (
            f"<img id='img_prev_{k}' class='media-thumb' src='/media/pickup/{k}' alt='{p['title']}'>"
            f"<div style='text-align:right;margin-bottom:6px;'><a class='btn-dl' href='/media/pickup/{k}?download=1'>ダウンロード</a></div>"
            if p.get("image")
            else f"<img id='img_prev_{k}' class='media-thumb' style='display:none;' alt='preview'>"
        )
        pickup_forms += f"""
        <form method="post" class="box">
          <input type="hidden" name="section" value="save_pickup">
          <input type="hidden" name="pickup_key" value="{k}">
          <strong>{p['title']}</strong> <span class="rate-pill">{'期間限定' if p['kind']=='limited' else '恒常'}</span>
          <label>タイトル</label><input type="text" name="title" value="{p['title']}">
          <label>開始日時</label><input type="datetime-local" name="start_at" value="{p.get('start_at','')}">
          <label>終了日時</label><input type="datetime-local" name="end_at" value="{p.get('end_at','')}">
          <label>ピックアップ画像（ファイル選択）</label>
          <input id="img_file_{k}" type="file" accept="image/*">
          <input id="img_hidden_{k}" type="hidden" name="image" value="">
          <div style="margin-top:8px;">{prev_img}</div>
          <button type="submit" style="width:100%;">この枠を保存</button>
        </form>
        """

    totals = get_pickup_weight_totals()
    item_rows = "".join(
        [
            f"""
            <div class='box'>
              <div style='font-size:13px;'><strong>[{it['pickup_key']}] {it['name']}</strong> ({it['rarity']} / 🎫+{it.get('ticket_grant',0)} / 実効 {float(it['weight'])/max(0.0001, totals.get(it['pickup_key'], 1.0))*100:.2f}%)</div>
              {f"<img class='media-thumb' style='margin-top:6px;' src='/media/item/{it['id']}' alt='{it['name']}'><div style='text-align:right;margin-bottom:6px;'><a class='btn-dl' href='/media/item/{it['id']}?download=1'>ダウンロード</a></div>" if it.get("image") else ""}
              <div style='display:flex;align-items:center;gap:8px;margin-top:8px;'>
                <input type='number' step='0.01' min='0.01' name='weight_{it['id']}' value='{it['weight']}' style='max-width:120px;'>
                <button type='submit' form='del_item_{it['id']}' class='btn-danger' onclick="return confirm('この景品を削除しますか？');">削除</button>
              </div>
            </div>
            """
            for it in DB["items"]
        ]
    ) or "<div class='box'>登録済みの景品はありません。</div>"

    delete_item_forms = "".join(
        [
            f"<form id='del_item_{it['id']}' method='post' style='display:none;'><input type='hidden' name='section' value='delete_item'><input type='hidden' name='item_id' value='{it['id']}'></form>"
            for it in DB["items"]
        ]
    )

    product_rows = "".join(
        [
            f"""
            <div class='box'>
              <div style='display:flex;justify-content:space-between;align-items:center;gap:8px;'>
                <strong>{html.escape(str(p['title']))}</strong>
                <span class='rate-pill'>🎫 {p['cost']}枚</span>
              </div>
              <div style='font-size:12px;color:#475569;margin-top:4px;'>{html.escape(str(p.get('description','')))}</div>
              <div style='font-size:11px;color:#1e3a8a;margin-top:4px;'>交換後DL: {'許可' if p.get('downloadable_after_redeem') else '不可'}</div>
              <div style='font-size:11px;color:#334155;margin-top:4px;'>交換後メッセージ: {html.escape((p.get('after_redeem_message') or '').strip() or '（デフォルト案内文）')}</div>
              {f"<img class='media-thumb' style='margin-top:6px;' src='/media/product/{p['id']}' alt='{html.escape(str(p['title']))}'><div style='text-align:right;margin-bottom:6px;'><a class='btn-dl' href='/media/product/{p['id']}?download=1'>管理者DL</a></div>" if p.get("image") else ""}
              <div style='margin-top:8px;'>
                <button type='submit' form='del_prod_{p['id']}' class='btn-danger' onclick="return confirm('この交換商品を削除しますか？');">削除</button>
              </div>
            </div>
            """
            for p in DB["ticket_products"]
        ]
    ) or "<div class='box'>登録済みの交換商品はありません。</div>"

    delete_product_forms = "".join(
        [
            f"<form id='del_prod_{p['id']}' method='post' style='display:none;'><input type='hidden' name='section' value='delete_product'><input type='hidden' name='product_id' value='{p['id']}'></form>"
            for p in DB["ticket_products"]
        ]
    )

    dup_rates = get_dup_ticket_rates()

    pending_cnt = sum(1 for d in DB["yoyo_sync"]["pending_deductions"] if not d.get("acked"))
    pending_html = "".join(
        [
            f"<div class='box' style='font-size:12px;'>{d['username']}: -{d['points_used']}p ({d['reason']}) · <strong>{'反映済' if d.get('acked') else 'ヨヨ反映待ち'}</strong></div>"
            for d in reversed(DB["yoyo_sync"]["pending_deductions"][-10:])
        ]
    ) or "<div class='box'>未反映の消費ポイントはありません。</div>"

    red_html = "".join(
        [
            f"<div class='box' style='font-size:12px;'>{r['created_at']} / <strong>{r['user_name']}</strong> → {r['product_title']}（🎫 {r.get('cost',0)}枚）</div>"
            for r in reversed(DB["redemptions"][-10:])
        ]
    ) or "<div class='box'>交換履歴はありません。</div>"

    header_html = """
    <div class="sticky-head">
      <div class="head-inner">
        <div class="brand-title">管理者ダッシュボード</div>
        <span class="chip">ADMIN</span>
      </div>
    </div>
    """

    body = f"""
    <div class="card">
      <h3 style="margin:0 0 8px;">1. 専用ガチャURL発行</h3>
      <form method="post">
        <input type="hidden" name="section" value="create_user">
        <label>ヨヨに登録された名前から選択</label>
        <select name="yoyo_user_select">
          <option value="">選択してください</option>
          {yoyo_opts}
        </select>
        <label>手入力（ヨヨ未同期時の予備）</label>
        <input type="text" name="name" placeholder="選択しない場合のみ入力">
        <label>初期ポイント（ヨヨ未同期時のフォールバック）</label>
        <input type="number" name="points" value="1000">
        <button type="submit" style="width:100%;">専用URLを発行</button>
      </form>
      <div style="margin-top:12px;">{user_list}</div>
    </div>

    <div class="card">
      <h3 style="margin:0 0 6px;">2. ヨヨ消費ポイント反映キュー <span class="rate-pill">未反映 {pending_cnt}件</span></h3>
      <div style="font-size:12px;color:#64748b;margin-bottom:8px;">最終同期: {DB['yoyo_sync'].get('synced_at') or '未同期'}</div>
      {pending_html}
    </div>

    <div class="card">
      <h3 style="margin:0 0 8px;">3. ピックアップ設定（恒常2・期間限定1）</h3>
      {pickup_forms}
      <form method="post" class="box">
        <input type="hidden" name="section" value="add_item">
        <strong>景品追加</strong>
        <label>対象枠</label>
        <select name="pickup_key">
          <option value="perm_1">恒常 Pick UP 1</option>
          <option value="perm_2">恒常 Pick UP 2</option>
          <option value="limited">期間限定 Pick UP</option>
        </select>
        <label>景品名</label><input type="text" name="name">
        <label>レアリティ</label>
        <select name="rarity">
          <option value="R">R</option>
          <option value="S">S</option>
          <option value="SR">SR</option>
          <option value="UR">UR</option>
        </select>
        <label>排出重み（小数可・例: 0.33）</label><input type="number" step="0.01" min="0.01" name="weight" value="10">
        <label>獲得チケット数</label><input type="number" name="ticket_grant" value="0">
        <label>景品画像（ファイル選択）</label>
        <input id="item_img_file" type="file" accept="image/*">
        <input id="item_img_hidden" type="hidden" name="image" value="">
        <img id="item_img_prev" class="media-thumb" style="display:none;margin-top:8px;" alt="preview">
        <button type="submit" style="width:100%;">景品を追加</button>
      </form>
      <form method="post" class="box">
        <input type="hidden" name="section" value="update_weights">
        <strong>景品一覧・排出重み一括更新</strong>
        <div style="margin-top:8px;">{item_rows}</div>
        <button type="submit" style="width:100%;">確率を保存</button>
      </form>
      {delete_item_forms}
      <form method="post" class="box">
        <input type="hidden" name="section" value="save_dup_rates">
        <strong>レアリティ別ダブり手動交換チケット枚数</strong>
        <label>UR</label><input type="number" min="0" name="dup_rate_UR" value="{dup_rates.get('UR', 3)}">
        <label>SR</label><input type="number" min="0" name="dup_rate_SR" value="{dup_rates.get('SR', 2)}">
        <label>S</label><input type="number" min="0" name="dup_rate_S" value="{dup_rates.get('S', 1)}">
        <label>R（0で交換不可）</label><input type="number" min="0" name="dup_rate_R" value="{dup_rates.get('R', 0)}">
        <button type="submit" style="width:100%;">ダブり枚数を保存</button>
      </form>
    </div>

    <div class="card">
      <h3 style="margin:0 0 8px;">4. チケット交換所 & Gmail通知</h3>
      <form method="post" class="box">
        <input type="hidden" name="section" value="save_gmail">
        <label>通知先Gmailアドレス</label>
        <input type="text" name="admin_gmail" value="{DB['settings'].get('admin_gmail','')}">
        <button type="submit" style="width:100%;">通知先を保存</button>
      </form>
      <form method="post" class="box">
        <input type="hidden" name="section" value="add_product">
        <strong>商品登録</strong>
        <label>商品名</label><input type="text" name="title">
        <label>必要チケット枚数</label><input type="number" name="cost" value="3">
        <label>詳細説明</label><input type="text" name="description">
        <label>交換後メッセージ（任意・空欄ならデフォルト案内）</label>
        <textarea name="after_redeem_message" rows="2" placeholder="例: DMにて受け取り方法をご案内します！"></textarea>
        <label>商品画像（ファイル選択）</label>
        <input id="prod_img_file" type="file" accept="image/*">
        <input id="prod_img_hidden" type="hidden" name="image" value="">
        <img id="prod_img_prev" class="media-thumb" style="display:none;margin-top:8px;" alt="preview">
        <label class="check-row">
          <input type="checkbox" name="downloadable_after_redeem" value="1">
          <span>交換後に画像をダウンロードできるようにする</span>
        </label>
        <button type="submit" style="width:100%;">商品を登録</button>
      </form>
      <div style="margin-top:10px;"><strong style="font-size:13px;">登録済み交換商品</strong>{product_rows}</div>
      {delete_product_forms}
      <div style="margin-top:10px;"><strong style="font-size:13px;">最近の交換履歴</strong>{red_html}</div>
    </div>

    <div class="card">
      <h3 style="margin:0 0 8px;">5. プレゼントBOX送信</h3>
      <form method="post">
        <input type="hidden" name="section" value="send_present">
        <label>送信先ユーザー</label>
        <select name="user_id">{user_opts or '<option value="">ユーザーなし</option>'}</select>
        <label>メッセージ</label><input type="text" name="message" placeholder="いつも応援ありがとう！">
        <label>プレゼントポイント</label><input type="number" name="points" value="0">
        <label>プレゼントチケット枚数</label><input type="number" name="tickets" value="0">
        <button type="submit" style="width:100%;">プレゼントBOXへ送る</button>
      </form>
    </div>
    """
    return page_shell("管理者画面", body, msg=msg, header_html=header_html)


@app.route("/health")
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5050")), debug=False)
