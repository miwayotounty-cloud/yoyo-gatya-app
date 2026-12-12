import os
import json
import random
from functools import wraps
from urllib.parse import quote
import requests
from flask import (
    Flask,
    request,
    redirect,
    url_for,
    session,
    render_template_string,
    jsonify,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "yoyo-gatya-secret-key-2026")

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "miwa-admin")

# ピックアップガチャのスライドショーデータ（必要に応じて画像URLや期間を変更可能）
PICKUP_SLIDES = [
    {
        "id": 1,
        "tab_label": "ピックアップ1",
        "period": "12/13 〜 12/20",
        "image_url": "/static/pickup1.png",
        "caption": "ピックアップガチャ 第1弾",
    },
    {
        "id": 2,
        "tab_label": "ピックアップ2",
        "period": "12/21 〜 12/28",
        "image_url": "/static/pickup2.png",
        "caption": "ピックアップガチャ 第2弾",
    },
    {
        "id": 3,
        "tab_label": "スペシャル",
        "period": "期間限定開催中",
        "image_url": "/static/pickup3.png",
        "caption": "スペシャルピックアップ",
    },
]

# デフォルトの景品データ（Supabaseテーブルが空または未設定時のフォールバック用）
DEFAULT_PRIZES = [
    {"id": 1, "name": "SSR 限定アクスタ", "rarity": "SSR", "weight": 8, "points_value": 500},
    {"id": 2, "name": "SR ブロマイド", "rarity": "SR", "weight": 22, "points_value": 200},
    {"id": 3, "name": "R 缶バッジ", "rarity": "R", "weight": 35, "points_value": 80},
    {"id": 4, "name": "N ステッカー", "rarity": "N", "weight": 35, "points_value": 30},
]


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


def get_current_user():
    username = session.get("user")
    if not username:
        return None
    rows = sb_get("users", {"username": f"eq.{username}", "select": "*"})
    if rows and len(rows) > 0:
        return rows[0]
    return {
        "username": username,
        "points": int(session.get("fallback_points", 1000)),
        "tickets": int(session.get("fallback_tickets", 1)),
        "monthly_points": int(session.get("fallback_monthly_points", 1000)),
        "collection": session.get("fallback_collection", []),
    }


def update_user_state(username, points, tickets, monthly_points, collection):
    session["fallback_points"] = points
    session["fallback_tickets"] = tickets
    session["fallback_monthly_points"] = monthly_points
    session["fallback_collection"] = collection
    sb_patch(
        "users",
        "username",
        username,
        {
            "points": points,
            "tickets": tickets,
            "monthly_points": monthly_points,
            "collection": collection,
        },
    )


def get_ranking():
    rows = sb_get(
        "users",
        {"select": "username,monthly_points,points", "order": "monthly_points.desc", "limit": 3},
    )
    if rows and len(rows) > 0:
        result = []
        for r in rows[:3]:
            pts = r.get("monthly_points")
            if pts is None:
                pts = r.get("points", 0)
            result.append({"username": r.get("username", "---"), "points": int(pts or 0)})
        while len(result) < 3:
            result.append({"username": "---", "points": 0})
        return result

    current = session.get("user") or "(登録ユーザー名)"
    cur_pts = int(session.get("fallback_monthly_points", 1000))
    return [
        {"username": current, "points": cur_pts},
        {"username": "---", "points": 0},
        {"username": "---", "points": 0},
    ]


def get_prizes():
    rows = sb_get("prizes", {"select": "*", "order": "id.asc"})
    if rows and len(rows) > 0:
        cleaned = []
        for p in rows:
            cleaned.append(
                {
                    "id": p.get("id"),
                    "name": p.get("name", "景品"),
                    "rarity": p.get("rarity", "N"),
                    "weight": max(1, int(p.get("weight", 10) or 10)),
                    "points_value": int(p.get("points_value", 50) or 50),
                }
            )
        return cleaned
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


BASE_STYLE = """
<style>
  :root {
    --bg-main: linear-gradient(160deg, #162a6d 0%, #2b59c3 55%, #5c8df6 100%);
    --bg-pattern: rgba(255, 255, 255, 0.08);
    --surface-card: #d9dce2;
    --surface-sub: #c7cdd8;
    --text-dark: #111827;
    --text-light: #ffffff;
    --badge-grad: linear-gradient(180deg, #7c6cf0 0%, #6be0d4 100%);
    --badge-text: #111827;
    --nav-bg: #b8e8dc;
    --nav-icon: #111827;
    --btn-border: rgba(255, 255, 255, 0.25);
  }

  body[data-theme="candy"] {
    --bg-main: linear-gradient(160deg, #ff7eb3 0%, #ff9a76 55%, #ffd166 100%);
    --bg-pattern: rgba(255, 255, 255, 0.14);
    --surface-card: #fff7ed;
    --surface-sub: #ffedd5;
    --text-dark: #29151c;
    --text-light: #ffffff;
    --badge-grad: linear-gradient(180deg, #ff5e99 0%, #ffbe55 100%);
    --badge-text: #1f1016;
    --nav-bg: #fde68a;
    --nav-icon: #29151c;
    --btn-border: rgba(255, 255, 255, 0.45);
  }

  body[data-theme="neon"] {
    --bg-main: linear-gradient(160deg, #0b0f24 0%, #191638 55%, #28144a 100%);
    --bg-pattern: rgba(0, 245, 212, 0.07);
    --surface-card: #1e243b;
    --surface-sub: #2a3252;
    --text-dark: #f8fafc;
    --text-light: #f8fafc;
    --badge-grad: linear-gradient(180deg, #00f5d4 0%, #9b5de5 100%);
    --badge-text: #0b0f24;
    --nav-bg: #312e81;
    --nav-icon: #f8fafc;
    --btn-border: rgba(0, 245, 212, 0.35);
  }

  body[data-theme="pastel"] {
    --bg-main: linear-gradient(160deg, #d8d4f2 0%, #e7d9f0 55%, #d6ece8 100%);
    --bg-pattern: rgba(255, 255, 255, 0.28);
    --surface-card: #faf8ff;
    --surface-sub: #efeafd;
    --text-dark: #2d2a3e;
    --text-light: #2d2a3e;
    --badge-grad: linear-gradient(180deg, #b8a9f5 0%, #9de3d8 100%);
    --badge-text: #231f36;
    --nav-bg: #d8f3dc;
    --nav-icon: #231f36;
    --btn-border: rgba(45, 42, 62, 0.14);
  }

  body[data-theme="gold"] {
    --bg-main: linear-gradient(160deg, #141726 0%, #232942 55%, #3a3222 100%);
    --bg-pattern: rgba(245, 196, 81, 0.08);
    --surface-card: #f4efe2;
    --surface-sub: #e6dec8;
    --text-dark: #1f1b14;
    --text-light: #fff8e7;
    --badge-grad: linear-gradient(180deg, #f5c451 0%, #d4942a 100%);
    --badge-text: #1f1b14;
    --nav-bg: #f3dfb0;
    --nav-icon: #1f1b14;
    --btn-border: rgba(245, 196, 81, 0.45);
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
    color: var(--text-light);
    transition: background 0.25s ease, color 0.25s ease;
    position: relative;
    overflow-x: hidden;
  }

  body::before {
    content: "";
    position: fixed;
    inset: 0;
    pointer-events: none;
    background-image:
      linear-gradient(45deg, var(--bg-pattern) 25%, transparent 25%),
      linear-gradient(-45deg, var(--bg-pattern) 25%, transparent 25%),
      linear-gradient(45deg, transparent 75%, var(--bg-pattern) 75%),
      linear-gradient(-45deg, transparent 75%, var(--bg-pattern) 75%);
    background-size: 56px 56px;
    background-position: 0 0, 0 28px, 28px -28px, -28px 0;
    z-index: 0;
  }

  .app-shell {
    position: relative;
    z-index: 1;
    max-width: 520px;
    margin: 0 auto;
    min-height: 100vh;
    padding: 12px 12px 92px;
  }

  .top-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 10px;
  }

  .hamburger-btn {
    width: 44px;
    height: 40px;
    background: transparent;
    border: none;
    color: var(--text-light);
    font-size: 26px;
    line-height: 1;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
  }

  .status-pills {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    justify-content: flex-end;
  }

  .status-pill {
    background: var(--surface-card);
    color: var(--text-dark);
    border-radius: 999px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 700;
    box-shadow: 0 2px 6px rgba(0, 0, 0, 0.16);
  }

  .drawer-backdrop {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.52);
    z-index: 40;
  }

  .drawer-backdrop.open {
    display: block;
  }

  .drawer-panel {
    position: fixed;
    top: 0;
    left: -300px;
    width: 280px;
    max-width: 85vw;
    height: 100vh;
    background: var(--surface-card);
    color: var(--text-dark);
    z-index: 50;
    padding: 18px 16px;
    overflow-y: auto;
    transition: left 0.25s ease;
    box-shadow: 4px 0 18px rgba(0, 0, 0, 0.28);
  }

  .drawer-panel.open {
    left: 0;
  }

  .drawer-title {
    font-size: 15px;
    font-weight: 800;
    margin: 0 0 12px;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  .drawer-section-label {
    font-size: 12px;
    font-weight: 700;
    opacity: 0.75;
    margin: 14px 0 8px;
  }

  .theme-grid {
    display: grid;
    grid-template-columns: 1fr;
    gap: 8px;
  }

  .theme-btn {
    width: 100%;
    text-align: left;
    padding: 10px 12px;
    border-radius: 10px;
    border: 2px solid transparent;
    background: var(--surface-sub);
    color: var(--text-dark);
    font-size: 13px;
    font-weight: 700;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  .theme-btn.active {
    border-color: #2563eb;
    box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.22);
  }

  .theme-swatch {
    width: 38px;
    height: 16px;
    border-radius: 999px;
    border: 1px solid rgba(0, 0, 0, 0.2);
    flex-shrink: 0;
  }

  .ranking-heading {
    text-align: center;
    font-size: 18px;
    font-weight: 800;
    margin: 4px 0 12px;
    letter-spacing: 0.04em;
    text-shadow: 0 2px 6px rgba(0, 0, 0, 0.25);
  }

  .ranking-row {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 8px;
  }

  .rank-star {
    width: 58px;
    height: 44px;
    background: var(--surface-card);
    color: var(--text-dark);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 12px;
    font-weight: 800;
    flex-shrink: 0;
    clip-path: polygon(50% 0%, 62% 38%, 100% 50%, 62% 62%, 50% 100%, 38% 62%, 0% 50%, 38% 38%);
  }

  .rank-bar {
    flex: 1;
    background: var(--surface-card);
    color: var(--text-dark);
    border-radius: 999px;
    padding: 9px 16px;
    font-size: 13px;
    font-weight: 700;
    display: flex;
    align-items: center;
    justify-content: space-between;
    box-shadow: 0 2px 6px rgba(0, 0, 0, 0.14);
  }

  .main-stage {
    display: flex;
    gap: 8px;
    align-items: flex-start;
    margin-top: 12px;
  }

  .left-tabs {
    display: flex;
    flex-direction: column;
    gap: 8px;
    width: 82px;
    flex-shrink: 0;
    margin-top: 18px;
  }

  .pickup-tab-btn {
    background: var(--surface-card);
    color: var(--text-dark);
    border: 2px solid transparent;
    border-radius: 999px;
    padding: 9px 6px;
    font-size: 11px;
    font-weight: 800;
    cursor: pointer;
    text-align: center;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    box-shadow: 0 2px 5px rgba(0, 0, 0, 0.16);
    transition: transform 0.15s ease, border-color 0.15s ease;
  }

  .pickup-tab-btn.active {
    border-color: #3b82f6;
    transform: translateX(3px);
  }

  .slider-box {
    position: relative;
    flex: 1;
    background: var(--surface-card);
    color: var(--text-dark);
    border-radius: 10px;
    overflow: hidden;
    min-height: 290px;
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.2);
  }

  .pickup-badge {
    position: absolute;
    top: 0;
    right: 18px;
    z-index: 4;
    background: var(--badge-grad);
    color: var(--badge-text);
    padding: 12px 10px 18px;
    font-size: 11px;
    font-weight: 800;
    line-height: 1.35;
    text-align: center;
    clip-path: polygon(0 0, 100% 0, 100% 82%, 50% 100%, 0 82%);
  }

  .slider-track {
    display: flex;
    width: 100%;
    height: 100%;
    min-height: 290px;
    transition: transform 0.32s ease;
  }

  .slide-item {
    min-width: 100%;
    min-height: 290px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 20px 44px;
    text-align: center;
    position: relative;
  }

  .slide-item img {
    width: 100%;
    height: 290px;
    object-fit: cover;
    display: block;
  }

  .slide-placeholder {
    font-size: 14px;
    font-weight: 700;
    line-height: 1.6;
  }

  .arrow-btn {
    position: absolute;
    top: 50%;
    transform: translateY(-50%);
    z-index: 4;
    background: transparent;
    border: none;
    color: var(--text-dark);
    font-size: 28px;
    font-weight: 900;
    cursor: pointer;
    padding: 6px;
    line-height: 1;
    text-shadow: 0 0 8px rgba(255, 255, 255, 0.85);
  }

  .arrow-prev {
    left: 4px;
  }

  .arrow-next {
    right: 4px;
  }

  .slider-dots {
    position: absolute;
    bottom: 8px;
    left: 50%;
    transform: translateX(-50%);
    z-index: 4;
    display: flex;
    gap: 7px;
  }

  .dot-btn {
    width: 9px;
    height: 9px;
    border-radius: 999px;
    border: none;
    padding: 0;
    cursor: pointer;
    background: rgba(17, 24, 39, 0.3);
  }

  .dot-btn.active {
    background: var(--text-dark);
    transform: scale(1.2);
  }

  .spin-actions {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
    margin-top: 16px;
  }

  .spin-btn {
    background: var(--surface-card);
    color: var(--text-dark);
    border: 1px solid var(--btn-border);
    border-radius: 999px;
    padding: 12px 10px;
    font-size: 13px;
    font-weight: 800;
    line-height: 1.35;
    text-align: center;
    cursor: pointer;
    box-shadow: 0 3px 8px rgba(0, 0, 0, 0.18);
  }

  .spin-btn:active {
    transform: scale(0.98);
  }

  .result-box {
    margin-top: 14px;
    background: var(--surface-card);
    color: var(--text-dark);
    border-radius: 14px;
    padding: 14px;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.2);
  }

  .result-list {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 8px;
  }

  .result-chip {
    background: var(--surface-sub);
    color: var(--text-dark);
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12px;
    font-weight: 700;
  }

  .bottom-nav {
    position: fixed;
    left: 50%;
    bottom: 10px;
    transform: translateX(-50%);
    width: calc(100% - 24px);
    max-width: 496px;
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 10px;
    z-index: 30;
  }

  .nav-item {
    background: var(--nav-bg);
    color: var(--nav-icon);
    text-decoration: none;
    border-radius: 14px;
    padding: 10px 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 20px;
    font-weight: 800;
    box-shadow: 0 4px 10px rgba(0, 0, 0, 0.22);
  }

  .panel-card {
    background: var(--surface-card);
    color: var(--text-dark);
    border-radius: 14px;
    padding: 16px;
    margin-top: 10px;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.18);
  }

  .field-input {
    width: 100%;
    padding: 10px 12px;
    border-radius: 8px;
    border: 1px solid rgba(0, 0, 0, 0.2);
    background: #ffffff;
    color: #111827;
    font-size: 14px;
    margin-bottom: 10px;
  }

  .primary-btn {
    background: var(--badge-grad);
    color: var(--badge-text);
    border: none;
    border-radius: 10px;
    padding: 10px 16px;
    font-size: 13px;
    font-weight: 800;
    cursor: pointer;
  }

  .flash-msg {
    background: #fef08a;
    color: #1f2937;
    border-radius: 10px;
    padding: 10px 12px;
    font-size: 13px;
    font-weight: 700;
    margin-bottom: 10px;
  }
</style>
"""

THEME_DRAWER_AND_SCRIPT = """
<div id="drawerBackdrop" class="drawer-backdrop" onclick="toggleDrawer(false)"></div>
<aside id="drawerPanel" class="drawer-panel" aria-label="メニューとカラー設定">
  <div class="drawer-title">
    <span>メニュー・テーマ</span>
    <button type="button" onclick="toggleDrawer(false)" style="border:none;background:transparent;font-size:18px;cursor:pointer;color:inherit;">✕</button>
  </div>

  <div style="font-size:13px;font-weight:700;margin-bottom:8px;">
    ログイン中: {{ user.username if user else 'ゲスト' }}
  </div>
  <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
    <a href="{{ url_for('login') }}" style="font-size:12px;font-weight:700;color:inherit;">ログイン切替</a>
    <a href="{{ url_for('admin_login') }}" style="font-size:12px;font-weight:700;color:inherit;">管理者画面</a>
    {% if user %}
    <a href="{{ url_for('logout') }}" style="font-size:12px;font-weight:700;color:inherit;">ログアウト</a>
    {% endif %}
  </div>

  <div class="drawer-section-label">カラーテンプレートを選択</div>
  <div class="theme-grid">
    <button type="button" class="theme-btn" data-theme-choice="royal" onclick="setTheme('royal')">
      <span>ロイヤルブルー</span>
      <span class="theme-swatch" style="background:linear-gradient(90deg,#162a6d,#5c8df6);"></span>
    </button>
    <button type="button" class="theme-btn" data-theme-choice="candy" onclick="setTheme('candy')">
      <span>ポップ＆キャンディ</span>
      <span class="theme-swatch" style="background:linear-gradient(90deg,#ff7eb3,#ffd166);"></span>
    </button>
    <button type="button" class="theme-btn" data-theme-choice="neon" onclick="setTheme('neon')">
      <span>ダーク＆ネオン</span>
      <span class="theme-swatch" style="background:linear-gradient(90deg,#0b0f24,#00f5d4);"></span>
    </button>
    <button type="button" class="theme-btn" data-theme-choice="pastel" onclick="setTheme('pastel')">
      <span>パステル</span>
      <span class="theme-swatch" style="background:linear-gradient(90deg,#d8d4f2,#d6ece8);"></span>
    </button>
    <button type="button" class="theme-btn" data-theme-choice="gold" onclick="setTheme('gold')">
      <span>ゴールド</span>
      <span class="theme-swatch" style="background:linear-gradient(90deg,#141726,#f5c451);"></span>
    </button>
  </div>
</aside>

<script>
  const THEME_KEY = "yoyo_gatya_color_theme";
  const VALID_THEMES = ["royal", "candy", "neon", "pastel", "gold"];

  function toggleDrawer(open) {
    const backdrop = document.getElementById("drawerBackdrop");
    const panel = document.getElementById("drawerPanel");
    if (!backdrop || !panel) return;
    if (open) {
      backdrop.classList.add("open");
      panel.classList.add("open");
    } else {
      backdrop.classList.remove("open");
      panel.classList.remove("open");
    }
  }

  function refreshThemeButtons(activeTheme) {
    document.querySelectorAll("[data-theme-choice]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-theme-choice") === activeTheme);
    });
  }

  function setTheme(themeName) {
    const chosen = VALID_THEMES.includes(themeName) ? themeName : "royal";
    document.body.setAttribute("data-theme", chosen);
    try {
      localStorage.setItem(THEME_KEY, chosen);
    } catch (e) {}
    refreshThemeButtons(chosen);
  }

  (function initThemeOnLoad() {
    let saved = "royal";
    try {
      saved = localStorage.getItem(THEME_KEY) || "royal";
    } catch (e) {}
    setTheme(saved);
  })();
</script>
"""

INDEX_TEMPLATE = (
    BASE_STYLE
    + """
<body>
  <div class="app-shell">
    <div class="top-bar">
      <button type="button" class="hamburger-btn" aria-label="メニューを開く" onclick="toggleDrawer(true)">&#9776;</button>
      <div class="status-pills">
        <div class="status-pill" id="ticketsPill">チケットの数 : {{ user.tickets if user else 0 }}</div>
        <div class="status-pill" id="pointsPill">持ちポイントの数 : {{ user.points if user else 0 }}p</div>
      </div>
    </div>

    {% if message %}
    <div class="flash-msg">{{ message }}</div>
    {% endif %}

    <h1 class="ranking-heading">今月の累計ポイントランキング</h1>
    {% for item in ranking %}
    <div class="ranking-row">
      <div class="rank-star">{{ loop.index }}位</div>
      <div class="rank-bar">
        <span>{{ item.username }}</span>
        <span>{{ item.points }}p</span>
      </div>
    </div>
    {% endfor %}

    <div class="main-stage">
      <div class="left-tabs" id="pickupTabs">
        {% for s in slides %}
        <button
          type="button"
          class="pickup-tab-btn {% if loop.index0 == 0 %}active{% endif %}"
          data-slide-tab="{{ loop.index0 }}"
          onclick="goToSlide({{ loop.index0 }})"
        >{{ s.tab_label }}</button>
        {% endfor %}
      </div>

      <div class="slider-box">
        <div class="pickup-badge" id="pickupPeriodBadge">
          ピックアップ期間<br>{{ slides[0].period if slides else '表示' }}
        </div>

        <button type="button" class="arrow-btn arrow-prev" aria-label="前の画像" onclick="prevSlide()">&#10094;</button>
        <button type="button" class="arrow-btn arrow-next" aria-label="次の画像" onclick="nextSlide()">&#10095;</button>

        <div class="slider-track" id="sliderTrack">
          {% for s in slides %}
          <div class="slide-item">
            <img
              src="{{ s.image_url }}"
              alt="{{ s.caption }}"
              onerror="this.style.display='none'; this.nextElementSibling.style.display='block';"
            />
            <div class="slide-placeholder" style="display:none;">
              ピックアップガチャの画像<br><span style="font-size:12px;opacity:0.8;">{{ s.caption }} ({{ s.period }})</span>
            </div>
          </div>
          {% endfor %}
        </div>

        <div class="slider-dots" id="sliderDots">
          {% for s in slides %}
          <button
            type="button"
            class="dot-btn {% if loop.index0 == 0 %}active{% endif %}"
            aria-label="スライド{{ loop.index }}"
            onclick="goToSlide({{ loop.index0 }})"
          ></button>
          {% endfor %}
        </div>
      </div>
    </div>

    <div class="spin-actions">
      <button type="button" class="spin-btn" onclick="spinGacha(1)">1回まわす<br>100p</button>
      <button type="button" class="spin-btn" onclick="spinGacha(11)">11回まわす<br>1000p</button>
    </div>

    <div class="result-box" id="resultBox" style="display:none;">
      <div id="resultTitle" style="font-size:14px;font-weight:800;"></div>
      <div class="result-list" id="resultList"></div>
    </div>
  </div>

  <nav class="bottom-nav" aria-label="下部ナビゲーション">
    <a class="nav-item" href="{{ url_for('ticket_page') }}" aria-label="チケット">&#127915;</a>
    <a class="nav-item" href="{{ url_for('collection_page') }}" aria-label="図鑑">&#128214;</a>
    <a class="nav-item" href="{{ url_for('index') }}" aria-label="ホーム">&#8962;</a>
  </nav>
"""
    + THEME_DRAWER_AND_SCRIPT
    + """
  <script>
    const SLIDES_DATA = {{ slides | tojson }};
    let currentSlide = 0;

    function updateSliderUI() {
      if (!SLIDES_DATA || SLIDES_DATA.length === 0) return;
      const total = SLIDES_DATA.length;
      currentSlide = ((currentSlide % total) + total) % total;

      const track = document.getElementById("sliderTrack");
      if (track) {
        track.style.transform = `translateX(-${currentSlide * 100}%)`;
      }

      const badge = document.getElementById("pickupPeriodBadge");
      if (badge) {
        badge.innerHTML = `ピックアップ期間<br>${SLIDES_DATA[currentSlide].period}`;
      }
