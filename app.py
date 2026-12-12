import os
import random
from functools import wraps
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

PICKUP_SLIDES = [
    {
        "id": 1,
        "tab_label": "PU 1",
        "period": "12/13 〜 12/20",
        "image_url": "/static/pickup1.png",
        "caption": "ピックアップガチャ 第1弾",
    },
    {
        "id": 2,
        "tab_label": "PU 2",
        "period": "12/21 〜 12/28",
        "image_url": "/static/pickup2.png",
        "caption": "ピックアップガチャ 第2弾",
    },
    {
        "id": 3,
        "tab_label": "SP",
        "period": "期間限定開催中",
        "image_url": "/static/pickup3.png",
        "caption": "スペシャルピックアップ",
    },
]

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
    font-size: 16px;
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
    width: 100%;
    max-width: 600px;
    margin: 0 auto;
    min-height: 100vh;
    padding: 14px 14px 108px;
  }

  .top-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 14px;
  }

  .hamburger-btn {
    width: 50px;
    height: 48px;
    background: transparent;
    border: none;
    color: var(--text-light);
    font-size: 30px;
    line-height: 1;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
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
    padding: 9px 15px;
    font-size: 13px;
    font-weight: 800;
    box-shadow: 0 2px 7px rgba(0, 0, 0, 0.18);
  }

  .drawer-backdrop {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.55);
    z-index: 40;
  }

  .drawer-backdrop.open {
    display: block;
  }

  .drawer-panel {
    position: fixed;
    top: 0;
    left: -320px;
    width: 300px;
    max-width: 86vw;
    height: 100vh;
    background: var(--surface-card);
    color: var(--text-dark);
    z-index: 50;
    padding: 20px 18px;
    overflow-y: auto;
    transition: left 0.25s ease;
    box-shadow: 4px 0 18px rgba(0, 0, 0, 0.3);
  }

  .drawer-panel.open {
    left: 0;
  }

  .drawer-title {
    font-size: 17px;
    font-weight: 800;
    margin: 0 0 14px;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  .drawer-section-label {
    font-size: 13px;
    font-weight: 800;
    opacity: 0.8;
    margin: 16px 0 10px;
  }

  .theme-grid {
    display: grid;
    grid-template-columns: 1fr;
    gap: 10px;
  }

  .theme-btn {
    width: 100%;
    text-align: left;
    padding: 13px 14px;
    border-radius: 12px;
    border: 2px solid transparent;
    background: var(--surface-sub);
    color: var(--text-dark);
    font-size: 15px;
    font-weight: 800;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  .theme-btn.active {
    border-color: #2563eb;
    box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.24);
  }

  .theme-swatch {
    width: 44px;
    height: 20px;
    border-radius: 999px;
    border: 1px solid rgba(0, 0, 0, 0.2);
    flex-shrink: 0;
  }

  .ranking-heading {
    text-align: center;
    font-size: 21px;
    font-weight: 800;
    margin: 6px 0 14px;
    letter-spacing: 0.03em;
    text-shadow: 0 2px 6px rgba(0, 0, 0, 0.28);
  }

  .ranking-row {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 10px;
  }

  .rank-star {
    width: 66px;
    height: 52px;
    background: var(--surface-card);
    color: var(--text-dark);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 14px;
    font-weight: 800;
    flex-shrink: 0;
    clip-path: polygon(50% 0%, 62% 38%, 100% 50%, 62% 62%, 50% 100%, 38% 62%, 0% 50%, 38% 38%);
  }

  .rank-bar {
    flex: 1;
    min-width: 0;
    background: var(--surface-card);
    color: var(--text-dark);
    border-radius: 999px;
    padding: 12px 18px;
    font-size: 15px;
    font-weight: 800;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    box-shadow: 0 2px 7px rgba(0, 0, 0, 0.16);
  }

  .rank-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .main-stage {
    display: flex;
    gap: 8px;
    align-items: flex-start;
    margin-top: 16px;
  }

  .left-tabs {
    display: flex;
    flex-direction: column;
    gap: 10px;
    width: 72px;
    flex-shrink: 0;
    margin-top: 22px;
  }

  .pickup-tab-btn {
    background: var(--surface-card);
    color: var(--text-dark);
    border: 2px solid transparent;
    border-radius: 999px;
    padding: 12px 6px;
    font-size: 13px;
    font-weight: 800;
    cursor: pointer;
    text-align: center;
    box-shadow: 0 2px 6px rgba(0, 0, 0, 0.18);
    transition: transform 0.15s ease, border-color 0.15s ease;
  }

  .pickup-tab-btn.active {
    border-color: #2563eb;
    transform: translateX(3px);
  }

  .slider-box {
    position: relative;
    flex: 1;
    min-width: 0;
    background: var(--surface-card);
    color: var(--text-dark);
    border-radius: 14px;
    overflow: hidden;
    min-height: 340px;
    box-shadow: 0 5px 16px rgba(0, 0, 0, 0.24);
  }

  .pickup-badge {
    position: absolute;
    top: 0;
    right: 20px;
    z-index: 4;
    background: var(--badge-grad);
    color: var(--badge-text);
    padding: 14px 12px 22px;
    font-size: 13px;
    font-weight: 800;
    line-height: 1.4;
    text-align: center;
    clip-path: polygon(0 0, 100% 0, 100% 82%, 50% 100%, 0 82%);
  }

  .slider-track {
    display: flex;
    width: 100%;
    height: 100%;
    min-height: 340px;
    transition: transform 0.32s ease;
  }

  .slide-item {
    min-width: 100%;
    min-height: 340px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 24px 48px;
    text-align: center;
    position: relative;
  }

  .slide-item img {
    width: 100%;
    height: 340px;
    object-fit: cover;
    display: block;
  }

  .slide-placeholder {
    font-size: 17px;
    font-weight: 800;
    line-height: 1.7;
  }

  .arrow-btn {
    position: absolute;
    top: 50%;
    transform: translateY(-50%);
    z-index: 4;
    width: 44px;
    height: 44px;
    background: rgba(255, 255, 255, 0.65);
    border: none;
    border-radius: 999px;
    color: #111827;
    font-size: 22px;
    font-weight: 900;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
    box-shadow: 0 2px 6px rgba(0, 0, 0, 0.2);
  }

  .arrow-prev {
    left: 6px;
  }

  .arrow-next {
    right: 6px;
  }

  .slider-dots {
    position: absolute;
    bottom: 12px;
    left: 50%;
    transform: translateX(-50%);
    z-index: 4;
    display: flex;
    gap: 10px;
  }

  .dot-btn {
    width: 12px;
    height: 12px;
    border-radius: 999px;
    border: none;
    padding: 0;
    cursor: pointer;
    background: rgba(17, 24, 39, 0.32);
  }

  .dot-btn.active {
    background: var(--text-dark);
    transform: scale(1.25);
  }

  .spin-actions {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
    margin-top: 18px;
  }

  .spin-btn {
    background: var(--surface-card);
    color: var(--text-dark);
    border: 1px solid var(--btn-border);
    border-radius: 999px;
    padding: 15px 12px;
    font-size: 16px;
    font-weight: 800;
    line-height: 1.4;
    text-align: center;
    cursor: pointer;
    box-shadow: 0 4px 10px rgba(0, 0, 0, 0.2);
  }

  .spin-btn:active {
    transform: scale(0.98);
  }

  .result-box {
    margin-top: 16px;
    background: var(--surface-card);
    color: var(--text-dark);
    border-radius: 16px;
    padding: 16px;
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.22);
  }

  .result-list {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 10px;
  }

  .result-chip {
    background: var(--surface-sub);
    color: var(--text-dark);
    border-radius: 10px;
    padding: 8px 12px;
    font-size: 14px;
    font-weight: 700;
  }

  .bottom-nav {
    position: fixed;
    left: 50%;
    bottom: 12px;
    transform: translateX(-50%);
    width: calc(100% - 28px);
    max-width: 572px;
    display: grid;
    grid-template-columns: 1fr 1fr 1fr;
    gap: 10px;
    z-index: 30;
  }

  .nav-item {
    background: var(--nav-bg);
    color: var(--nav-icon);
    text-decoration: none;
    border-radius: 16px;
    padding: 14px 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 24px;
    font-weight: 800;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.24);
  }

  .panel-card {
    background: var(--surface-card);
    color: var(--text-dark);
    border-radius: 16px;
    padding: 18px;
    margin-top: 12px;
    box-shadow: 0 4px 14px rgba(0, 0, 0, 0.2);
  }

  .field-input {
    width: 100%;
    padding: 13px 14px;
    border-radius: 10px;
    border: 1px solid rgba(0, 0, 0, 0.22);
    background: #ffffff;
    color: #111827;
    font-size: 16px;
    margin-bottom: 12px;
  }

  .primary-btn {
    width: 100%;
    background: var(--badge-grad);
    color: var(--badge-text);
    border: none;
    border-radius: 12px;
    padding: 14px 18px;
    font-size: 16px;
    font-weight: 800;
    cursor: pointer;
  }

  .flash-msg {
    background: #fef08a;
    color: #1f2937;
    border-radius: 12px;
    padding: 12px 14px;
    font-size: 15px;
    font-weight: 700;
    margin-bottom: 12px;
  }
</style>
"""

THEME_DRAWER_AND_SCRIPT = """
<div id="drawerBackdrop" class="drawer-backdrop" onclick="toggleDrawer(false)"></div>
<aside id="drawerPanel" class="drawer-panel" aria-label="メニューとカラー設定">
  <div class="drawer-title">
    <span>メニュー・テーマ</span>
    <button type="button" onclick="toggleDrawer(false)" style="border:none;background:transparent;font-size:22px;cursor:pointer;color:inherit;padding:4px 8px;">✕</button>
  </div>

  <div style="font-size:15px;font-weight:800;margin-bottom:10px;">
    ログイン中: {{ user.username if user else 'ゲスト' }}
  </div>
  <div style="display:flex;gap:12px;flex-wrap:wrap;margin-bottom:12px;">
    <a href="{{ url_for('login') }}" style="font-size:14px;font-weight:800;color:inherit;">ログイン切替</a>
    <a href="{{ url_for('admin_login') }}" style="font-size:14px;font-weight:800;color:inherit;">管理者画面</a>
    {% if user %}
    <a href="{{ url_for('logout') }}" style="font-size:14px;font-weight:800;color:inherit;">ログアウト</a>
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
        <div class="status-pill" id="ticketsPill">チケット : {{ user.tickets if user else 0 }}</div>
        <div class="status-pill" id="pointsPill">ポイント : {{ user.points if user else 0 }}p</div>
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
        <span class="rank-name">{{ item.username }}</span>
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
              ピックアップガチャの画像<br><span style="font-size:14px;opacity:0.85;">{{ s.caption }} ({{ s.period }})</span>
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
      <div id="resultTitle" style="font-size:16px;font-weight:800;"></div>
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

      document.querySelectorAll("[data-slide-tab]").forEach((btn, idx) => {
        btn.classList.toggle("active", idx === currentSlide);
      });

      const dots = document.querySelectorAll("#sliderDots .dot-btn");
      dots.forEach((dot, idx) => {
        dot.classList.toggle("active", idx === currentSlide);
      });
    }

    function goToSlide(idx) {
      currentSlide = idx;
      updateSliderUI();
    }

    function prevSlide() {
      currentSlide -= 1;
      updateSliderUI();
    }

    function nextSlide() {
      currentSlide += 1;
      updateSliderUI();
    }

    async function spinGacha(count) {
      const box = document.getElementById("resultBox");
      const title = document.getElementById("resultTitle");
      const list = document.getElementById("resultList");

      try {
        const res = await fetch("/api/spin", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ count: count, pickup_id: SLIDES_DATA[currentSlide]?.id || 1 }),
        });
        const data = await res.json();
        box.style.display = "block";
        if (!res.ok) {
          title.textContent = data.error || "ガチャを引けませんでした";
          list.innerHTML = "";
          return;
        }

        document.getElementById("pointsPill").textContent = `ポイント : ${data.points}p`;
        document.getElementById("ticketsPill").textContent = `チケット : ${data.tickets}`;

        title.textContent = `${SLIDES_DATA[currentSlide]?.tab_label || "ピックアップ"} ${count}回結果`;
        list.innerHTML = (data.results || [])
          .map((item) => `<div class="result-chip">[${item.rarity}] ${item.name}</div>`)
          .join("");
      } catch (err) {
        box.style.display = "block";
        title.textContent = "通信エラーが発生しました";
        list.innerHTML = "";
      }
    }

    updateSliderUI();
  </script>
</body>
</html>
"""
)

SUBPAGE_TEMPLATE = (
    BASE_STYLE
    + """
<body>
  <div class="app-shell">
    <div class="top-bar">
      <button type="button" class="hamburger-btn" aria-label="メニューを開く" onclick="toggleDrawer(true)">&#9776;</button>
      <div class="status-pills">
        <div class="status-pill">チケット : {{ user.tickets if user else 0 }}</div>
        <div class="status-pill">ポイント : {{ user.points if user else 0 }}p</div>
      </div>
    </div>

    <div class="panel-card">
      <h2 style="margin:0 0 12px;font-size:19px;">{{ page_title }}</h2>
      {% if message %}
      <div class="flash-msg">{{ message }}</div>
      {% endif %}
      {{ body_html | safe }}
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
</body>
</html>
"""
)


@app.route("/")
def index():
    user = get_current_user()
    if not user:
        return redirect(url_for("login"))
    ranking = get_ranking()
    msg = request.args.get("msg", "")
    return render_template_string(
        INDEX_TEMPLATE,
        user=user,
        ranking=ranking,
        slides=PICKUP_SLIDES,
        message=msg,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    user = get_current_user()
    msg = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        if username:
            session["user"] = username
            existing = sb_get("users", {"username": f"eq.{username}", "select": "*"})
            if not existing and sb_configured():
                sb_post(
                    "users",
                    {
                        "username": username,
                        "points": 1000,
                        "tickets": 1,
                        "monthly_points": 1000,
                        "collection": [],
                    },
                )
            return redirect(url_for("index"))
        msg = "ユーザー名を入力してください。"

    body_html = """
    <form method="post">
      <label style="display:block;font-size:15px;font-weight:800;margin-bottom:8px;">ユーザー名</label>
      <input type="text" name="username" class="field-input" placeholder="例: yoyo_fan" required />
      <button type="submit" class="primary-btn">ログインしてはじめる</button>
    </form>
    """
    return render_template_string(
        SUBPAGE_TEMPLATE,
        user=user,
        page_title="ログイン",
        message=msg,
        body_html=body_html,
    )


@app.route("/logout")
def logout():
    session.pop("user", None)
    return redirect(url_for("login"))


@app.route("/api/spin", methods=["POST"])
def api_spin():
    user = get_current_user()
    if not user:
        return jsonify({"error": "ログインしてください"}), 401

    payload = request.get_json(silent=True) or {}
    count = int(payload.get("count", 1) or 1)
    if count not in (1, 11):
        return jsonify({"error": "1回または11回を指定してください"}), 400

    cost = 100 if count == 1 else 1000
    current_points = int(user.get("points", 0) or 0)
    current_tickets = int(user.get("tickets", 0) or 0)
    current_monthly = int(user.get("monthly_points", current_points) or 0)
    collection = list(user.get("collection") or [])

    if current_points < cost:
        return jsonify({"error": f"ポイントが足りません（必要: {cost}p / 所持: {current_points}p）"}), 400

    prizes = get_prizes()
    results = [draw_once(prizes) for _ in range(count)]
    new_points = current_points - cost
    new_monthly = max(current_monthly, new_points)
    for item in results:
        collection.append(item["name"])

    update_user_state(
        user["username"],
        new_points,
        current_tickets,
        new_monthly,
        collection,
    )

    return jsonify(
        {
            "points": new_points,
            "tickets": current_tickets,
            "results": results,
        }
    )


@app.route("/tickets", methods=["GET", "POST"])
def ticket_page():
    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    msg = ""
    if request.method == "POST":
        tickets = int(user.get("tickets", 0) or 0)
        points = int(user.get("points", 0) or 0)
        monthly = int(user.get("monthly_points", points) or 0)
        collection = list(user.get("collection") or [])
        if tickets > 0:
            prize = draw_once(get_prizes())
            collection.append(prize["name"])
            update_user_state(user["username"], points, tickets - 1, monthly, collection)
            user = get_current_user()
            msg = f"チケットで「[{prize['rarity']}] {prize['name']}」を獲得しました！"
        else:
            msg = "チケットがありません。"

    body_html = f"""
    <p style="font-size:15px;margin:0 0 14px;">所持チケット: <strong>{user.get("tickets", 0)}枚</strong></p>
    <form method="post">
      <button type="submit" class="primary-btn">チケットを1枚使う</button>
    </form>
    """
    return render_template_string(
        SUBPAGE_TEMPLATE,
        user=user,
        page_title="チケット交換・使用",
        message=msg,
        body_html=body_html,
    )


@app.route("/collection")
def collection_page():
    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    items = list(user.get("collection") or [])
    if not items:
        list_html = "<p style='font-size:15px;opacity:0.85;'>まだ獲得した景品はありません。ガチャを引いてみよう！</p>"
    else:
        chips = "".join([f"<span class='result-chip'>{name}</span>" for name in items])
        list_html = f"<div class='result-list'>{chips}</div>"

    return render_template_string(
        SUBPAGE_TEMPLATE,
        user=user,
        page_title="獲得図鑑",
        message="",
        body_html=list_html,
    )


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    user = get_current_user()
    msg = ""
    if request.method == "POST":
        pw = request.form.get("password") or ""
        if pw == ADMIN_PASS:
            session["is_admin"] = True
            return redirect(url_for("admin_dashboard"))
        msg = "管理者パスワードが違います。"

    body_html = """
    <form method="post">
      <label style="display:block;font-size:15px;font-weight:800;margin-bottom:8px;">管理者パスワード</label>
      <input type="password" name="password" class="field-input" required />
      <button type="submit" class="primary-btn">管理者ログイン</button>
    </form>
    """
    return render_template_string(
        SUBPAGE_TEMPLATE,
        user=user,
        page_title="管理者ログイン",
        message=msg,
        body_html=body_html,
    )


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin_dashboard():
    user = get_current_user()
    msg = ""
    if request.method == "POST":
        target_user = (request.form.get("target_user") or "").strip()
        add_points = int(request.form.get("add_points") or 0)
        add_tickets = int(request.form.get("add_tickets") or 0)
        if target_user:
            rows = sb_get("users", {"username": f"eq.{target_user}", "select": "*"})
            if rows and len(rows) > 0:
                u = rows[0]
                new_pts = int(u.get("points", 0) or 0) + add_points
                new_tix = int(u.get("tickets", 0) or 0) + add_tickets
                new_mon = int(u.get("monthly_points", 0) or 0) + max(0, add_points)
                sb_patch(
                    "users",
                    "username",
                    target_user,
                    {"points": new_pts, "tickets": new_tix, "monthly_points": new_mon},
                )
                msg = f"{target_user} のポイント（+{add_points}p）・チケット（+{add_tickets}枚）を更新しました。"
            else:
                sb_post(
                    "users",
                    {
                        "username": target_user,
                        "points": max(0, add_points),
                        "tickets": max(0, add_tickets),
                        "monthly_points": max(0, add_points),
                        "collection": [],
                    },
                )
                msg = f"新規ユーザー {target_user} を作成しました。"

    body_html = """
    <form method="post">
      <label style="display:block;font-size:15px;font-weight:800;margin-bottom:6px;">対象ユーザー名</label>
      <input type="text" name="target_user" class="field-input" required />
      <label style="display:block;font-size:15px;font-weight:800;margin-bottom:6px;">追加ポイント</label>
      <input type="number" name="add_points" class="field-input" value="1000" />
      <label style="display:block;font-size:15px;font-weight:800;margin-bottom:6px;">追加チケット</label>
      <input type="number" name="add_tickets" class="field-input" value="1" />
      <button type="submit" class="primary-btn">反映する</button>
    </form>
    """
    return render_template_string(
        SUBPAGE_TEMPLATE,
        user=user,
        page_title="管理者ダッシュボード",
        message=msg,
        body_html=body_html,
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
