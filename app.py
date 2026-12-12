from datetime import datetime
import os
import random
import secrets
import smtplib
from email.mime.text import MIMEText
import json
import requests
from flask import Flask, request, redirect, url_for, render_template_string, make_response

app = Flask(__name__)

SUPABASE_URL = (os.getenv("SUPABASE_URL") or "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_KEY") or ""
YOYO_STATE_PATH = os.path.join(os.path.dirname(__file__), "yoyo_state_iriam.json")

# 管理者ログイン用（必要に応じて環境変数で変更してください）
ADMIN_PASS = os.getenv("ADMIN_PASS", "miwa-admin")

# Gmail送信設定（環境変数で設定してください）
GMAIL_SENDER = os.getenv("GMAIL_SENDER", "")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")


def sb_headers():
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }


def sb_select(table: str, params: dict | None = None) -> list[dict]:
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise RuntimeError("SUPABASE_URL と SUPABASE_KEY の環境変数を設定してください。")
    r = requests.get(f"{SUPABASE_URL}/rest/v1/{table}", headers=sb_headers(), params=params or {}, timeout=20)
    r.raise_for_status()
    return r.json()


def sb_insert(table: str, payload: dict | list[dict]) -> list[dict]:
    r = requests.post(f"{SUPABASE_URL}/rest/v1/{table}", headers=sb_headers(), json=payload, timeout=20)
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, list) else [data]


def sb_patch(table: str, params: dict, payload: dict) -> list[dict]:
    r = requests.patch(f"{SUPABASE_URL}/rest/v1/{table}", headers=sb_headers(), params=params, json=payload, timeout=20)
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, list) else [data]


def generate_unique_pin() -> str:
    while True:
        pin = f"{random.randint(100000, 999999)}"
        exists = sb_select("users", {"pin": f"eq.{pin}", "select": "id"})
        if not exists:
            return pin


def send_gmail(to_addr: str, subject: str, body: str) -> tuple[bool, str]:
    to_addr = (to_addr or "").strip()
    if not to_addr:
        return False, "宛先Gmail未設定"
    if not GMAIL_SENDER or not GMAIL_APP_PASSWORD:
        print(f"[Gmailシミュレーション] To: {to_addr} | Subject: {subject}\n{body}")
        return True, "送信元未設定のためコンソール出力のみ"
    try:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = GMAIL_SENDER
        msg["To"] = to_addr
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
            server.login(GMAIL_SENDER, GMAIL_APP_PASSWORD)
            server.send_message(msg)
        return True, "送信成功"
    except Exception as e:
        print(f"[Gmail送信エラー] {e}")
        return False, str(e)


def get_setting(key: str) -> str:
    rows = sb_select("app_settings", {"key": f"eq.{key}", "select": "value"})
    return rows[0]["value"] if rows else ""


def set_setting(key: str, value: str):
    existing = sb_select("app_settings", {"key": f"eq.{key}", "select": "key"})
    if existing:
        sb_patch("app_settings", {"key": f"eq.{key}"}, {"value": value})
    else:
        sb_insert("app_settings", {"key": key, "value": value})


def init_seed_data():
    for k, v in [("admin_gmail", ""), ("schedule_image_url", "")]:
        if not sb_select("app_settings", {"key": f"eq.{k}", "select": "key"}):
            sb_insert("app_settings", {"key": k, "value": v})

    if not sb_select("gacha_items", {"select": "id", "limit": 1}):
        sample_items = [
            {"name": "【あたり】特別ボイス＆名前呼び権", "tier": "hit", "weight": 5, "description": "管理者に自動通知されるあたり枠！", "exchange_cost": 99},
            {"name": "【あたり】限定アイコン枠", "tier": "hit", "weight": 10, "description": "レアなあたりアイテム。", "exchange_cost": 99},
            {"name": "ヨヨのひとことメモ", "tier": "normal", "weight": 35, "description": "通常景品。図鑑に登録されます。", "exchange_cost": 3},
            {"name": "おやつチケットのかけら", "tier": "normal", "weight": 25, "description": "交換素材としても使える通常景品。", "exchange_cost": 2},
            {"name": "ハズレ（空気）", "tier": "miss", "weight": 25, "description": "今回はハズレ。また挑戦しよう！", "exchange_cost": 1},
        ]
        sb_insert("gacha_items", sample_items)

    if not sb_select("announcements", {"select": "id", "limit": 1}):
        sb_insert(
            "announcements",
            {
                "title": "ガチャアプリ公開！",
                "body": "1回100p / 11連1000pで回せます。あたりが出ると管理者へ自動通知されます。",
                "created_at": datetime.now().isoformat(),
            },
        )

    if os.path.exists(YOYO_STATE_PATH):
        try:
            with open(YOYO_STATE_PATH, "r", encoding="utf-8") as f:
                yoyo_data = json.load(f)
            known = yoyo_data.get("known_users", [])
            reg_dates = yoyo_data.get("user_registered_dates", {})
            pts_map = yoyo_data.get("user_points", {})
            for uname in known:
                exists = sb_select("users", {"name": f"eq.{uname}", "select": "id"})
                if not exists:
                    pin = generate_unique_pin()
                    token = secrets.token_urlsafe(12)
                    reg_d = reg_dates.get(uname) or datetime.now().strftime("%Y-%m-%d %H:%M")
                    init_pt = max(1000, int(pts_map.get(uname, 1000)))
                    sb_insert(
                        "users",
                        {
                            "name": uname,
                            "pin": pin,
                            "token": token,
                            "points": init_pt,
                            "user_gmail": "",
                            "email_notify": True,
                            "memo": "ヨヨ記憶から取り込み",
                            "join_log": f"登録/入室記録: {reg_d}",
                        },
                    )
        except Exception as e:
            print(f"[yoyo_state取り込みエラー] {e}")

    if not sb_select("users", {"select": "id", "limit": 1}):
        pin = generate_unique_pin()
        token = secrets.token_urlsafe(12)
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
        created = sb_insert(
            "users",
            {
                "name": "テスト視聴者",
                "pin": pin,
                "token": token,
                "points": 1500,
                "user_gmail": "",
                "email_notify": True,
                "memo": "初期テストユーザー",
                "join_log": f"初回作成: {now_s}",
            },
        )
        if created:
            sb_insert(
                "gift_logs",
                {
                    "user_id": created[0]["id"],
                    "gift_name": "はろー！",
                    "points": 10,
                },
            )


def get_current_user():
    token = request.cookies.get("gacha_user_token", "")
    if not token:
        return None
    rows = sb_select("users", {"token": f"eq.{token}", "limit": 1})
    return rows[0] if rows else None


def add_inventory_count(user_id: int, item_id: int, delta: int):
    rows = sb_select("user_inventory", {"user_id": f"eq.{user_id}", "item_id": f"eq.{item_id}", "limit": 1})
    if rows:
        cur_cnt = int(rows[0]["count"])
        sb_patch("user_inventory", {"id": f"eq.{rows[0]['id']}"}, {"count": max(0, cur_cnt + delta)})
    else:
        sb_insert("user_inventory", {"user_id": user_id, "item_id": item_id, "count": max(0, delta)})


def run_gacha_draws(user: dict, times: int, cost: int):
    items = sb_select("gacha_items", {"weight": "gt.0", "order": "id.asc"})
    if not items:
        return [], "ガチャ景品が登録されていません。"

    weights = [max(1, int(it["weight"])) for it in items]
    drawn = random.choices(items, weights=weights, k=times)

    new_points = int(user["points"]) - cost
    sb_patch("users", {"id": f"eq.{user['id']}"}, {"points": new_points})

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    admin_gmail = get_setting("admin_gmail")

    for it in drawn:
        add_inventory_count(int(user["id"]), int(it["id"]), 1)
        if it["tier"] == "hit":
            if admin_gmail:
                send_gmail(
                    admin_gmail,
                    f"【ガチャあたり報告】{user['name']}さんが「{it['name']}」を当てました！",
                    f"日時: {now_str}\nユーザー名: {user['name']}（PIN: {user['pin']}）\n当選景品: {it['name']}\n",
                )
            if user.get("email_notify") and user.get("user_gmail"):
                send_gmail(
                    user["user_gmail"],
                    f"【あたりおめでとうございます！】「{it['name']}」に当選しました",
                    f"{user['name']}さん、おめでとうございます！\n{now_str} に「{it['name']}」を当てました。\n",
                )

    return drawn, ""


BASE_STYLE = """
<style>
  body { font-family: sans-serif; margin: 0; padding: 0 0 80px 0; background: #f5f6fa; color: #222; }
  .top-gift-bar { background: #1e272e; color: #fff; padding: 10px 14px; font-size: 13px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; }
  .container { max-width: 760px; margin: 14px auto; padding: 0 14px; }
  .card { background: #fff; border-radius: 10px; padding: 14px; margin-bottom: 14px; box-shadow: 0 2px 6px rgba(0,0,0,0.06); }
  .btn { display: inline-block; padding: 10px 16px; border-radius: 8px; border: none; background: #3742fa; color: #fff; font-weight: bold; text-decoration: none; cursor: pointer; }
  .btn-hit { background: #ff4757; }
  .bottom-nav { position: fixed; bottom: 0; left: 0; right: 0; background: #fff; border-top: 1px solid #ddd; display: flex; z-index: 100; }
  .bottom-nav a { flex: 1; text-align: center; padding: 12px 6px; text-decoration: none; color: #222; font-weight: bold; font-size: 14px; }
  .bottom-nav a.active { background: #eef2ff; color: #3742fa; }
  input, textarea, select { width: 100%; box-sizing: border-box; padding: 8px; margin: 4px 0 10px; border: 1px solid #ccc; border-radius: 6px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { border-bottom: 1px solid #eee; padding: 8px; text-align: left; }
</style>
"""


@app.route("/")
def index():
    q_token = (request.args.get("token") or "").strip()
    if q_token:
        target_u = sb_select("users", {"token": f"eq.{q_token}", "limit": 1})
        if target_u:
            resp = make_response(redirect(url_for("index")))
            resp.set_cookie("gacha_user_token", target_u[0]["token"], max_age=60 * 60 * 24 * 365)
            return resp

    user = get_current_user()
    announcements = sb_select("announcements", {"order": "id.desc", "limit": 5})
    sched_img = get_setting("schedule_image_url")

    if not user:
        users_list = sb_select("users", {"select": "id,name,token", "order": "id.asc"})
        return render_template_string(
            BASE_STYLE + """
            <div class="top-gift-bar"><span>未ログイン：PINまたは専用URLからログインしてください</span><a href="/admin" style="color:#70a1ff;">管理者画面へ</a></div>
            <div class="container">
              <div class="card">
                <h2>PIN番号でログイン</h2>
                <form method="post" action="/login_pin">
                  <label>あなたのPIN番号（6桁）</label>
                  <input type="text" name="pin" placeholder="例: 123456" required>
                  <button class="btn" type="submit">ログインしてガチャへ</button>
                </form>
              </div>
              <div class="card">
                <h3>クイック選択（テスト用）</h3>
                {% for u in users_list %}
                  <p><a href="/?token={{ u['token'] }}">{{ u['name'] }}（専用URLで開く）</a></p>
                {% endfor %}
              </div>
              {% if sched_img %}
              <div class="card"><h3>配信スケジュール</h3><img src="{{ sched_img }}" style="max-width:100%;border-radius:8px;"></div>
              {% endif %}
              <div class="card">
                <h3>お知らせ</h3>
                {% for a in announcements %}
                  <p><strong>{{ a['title'] }}</strong>（{{ a['created_at'] }}）<br>{{ a['body'] }}</p>
                {% endfor %}
              </div>
            </div>
            """,
            users_list=users_list,
            announcements=announcements,
            sched_img=sched_img,
        )

    gifts = sb_select("gift_logs", {"user_id": f"eq.{user['id']}", "order": "id.desc", "limit": 10})
    gift_summary = "、".join([f"{g['gift_name']}({g['points']}pt)" for g in gifts]) if gifts else "まだギフト履歴なし"

    return render_template_string(
        BASE_STYLE + """
        <div class="top-gift-bar">
          <div><strong>{{ user['name'] }}</strong> さんの投げたギフト: {{ gift_summary }}</div>
          <div>保有: <strong>{{ user['points'] }}p</strong> | <a href="/admin" style="color:#70a1ff;">管理</a></div>
        </div>
        <div class="container">
          <div class="card">
            <h2>ガチャを回す</h2>
            <p>1回：<strong>100p</strong> ／ 11連：<strong>1,000p</strong>（現在: <strong>{{ user['points'] }}p</strong>）</p>
            <form method="post" action="/draw" style="display:inline-block;margin-right:8px;">
              <input type="hidden" name="mode" value="1">
              <button class="btn" type="submit">1回回す（100p）</button>
            </form>
            <form method="post" action="/draw" style="display:inline-block;">
              <input type="hidden" name="mode" value="11">
              <button class="btn btn-hit" type="submit">11連回す（1,000p）</button>
            </form>
          </div>

          {% if sched_img %}
          <div class="card">
            <h3>配信スケジュール</h3>
            <img src="{{ sched_img }}" style="max-width:100%;border-radius:8px;">
          </div>
          {% endif %}

          <div class="card">
            <h3>お知らせ</h3>
            {% for a in announcements[:3] %}
              <p><strong>{{ a['title'] }}</strong>（{{ a['created_at'] }}）<br>{{ a['body'] }}</p>
            {% endfor %}
          </div>
        </div>
        <div class="bottom-nav">
          <a href="/" class="active">ユーザー画面</a>
          <a href="/zukan">図鑑</a>
          <a href="/exchange">交換</a>
        </div>
        """,
        user=user,
        gift_summary=gift_summary,
        sched_img=sched_img,
        announcements=announcements,
    )


@app.route("/login_pin", methods=["POST"])
def login_pin():
    pin = (request.form.get("pin") or "").strip()
    rows = sb_select("users", {"pin": f"eq.{pin}", "limit": 1})
    if not rows:
        return "PIN番号が見つかりません。<a href='/'>戻る</a>", 400
    resp = make_response(redirect(url_for("index")))
    resp.set_cookie("gacha_user_token", rows[0]["token"], max_age=60 * 60 * 24 * 365)
    return resp


@app.route("/draw", methods=["POST"])
def draw():
    mode = request.form.get("mode", "1")
    times, cost = (11, 1000) if mode == "11" else (1, 100)

    user = get_current_user()
    if not user:
        return redirect(url_for("index"))

    gifts = sb_select("gift_logs", {"user_id": f"eq.{user['id']}", "order": "id.desc", "limit": 10})
    gift_summary = "、".join([f"{g['gift_name']}({g['points']}pt)" for g in gifts]) if gifts else "まだギフト履歴なし"

    if int(user["points"]) < cost:
        return render_template_string(
            BASE_STYLE + """
            <div class="top-gift-bar"><div><strong>{{ user['name'] }}</strong> さんの投げたギフト: {{ gift_summary }}</div><div>保有: <strong>{{ user['points'] }}p</strong></div></div>
            <div class="container"><div class="card"><p style="color:#ff4757;font-weight:bold;">ポイントが足りません（必要: {{ cost }}p / 保有: {{ user['points'] }}p）</p><a class="btn" href="/">ガチャ画面へ戻る</a></div></div>
            <div class="bottom-nav"><a href="/" class="active">ユーザー画面</a><a href="/zukan">図鑑</a><a href="/exchange">交換</a></div>
            """,
            user=user,
            gift_summary=gift_summary,
            cost=cost,
        )

    results, err_msg = run_gacha_draws(user, times, cost)
    updated_user = sb_select("users", {"id": f"eq.{user['id']}", "limit": 1})[0]

    return render_template_string(
        BASE_STYLE + """
        <div class="top-gift-bar"><div><strong>{{ user['name'] }}</strong> さんの投げたギフト: {{ gift_summary }}</div><div>保有: <strong>{{ user['points'] }}p</strong></div></div>
        <div class="container">
          <div class="card">
            <h2>ガチャ結果（{{ times }}連）</h2>
            <p>残りポイント: <strong>{{ user['points'] }}p</strong></p>
            {% if err_msg %}<p style="color:#ff4757;">{{ err_msg }}</p>{% endif %}
            <ul>
              {% for r in results %}
                <li><strong>[{{ r['tier'] }}]</strong> {{ r['name'] }} — {{ r['description'] }}</li>
              {% endfor %}
            </ul>
            <a class="btn" href="/">もう一度ガチャ画面へ</a>
          </div>
        </div>
        <div class="bottom-nav"><a href="/" class="active">ユーザー画面</a><a href="/zukan">図鑑</a><a href="/exchange">交換</a></div>
        """,
        user=updated_user,
        gift_summary=gift_summary,
        times=times,
        results=results,
        err_msg=err_msg,
    )


@app.route("/zukan")
def zukan():
    user = get_current_user()
    if not user:
        return redirect(url_for("index"))

    gifts = sb_select("gift_logs", {"user_id": f"eq.{user['id']}", "order": "id.desc", "limit": 5})
    gift_summary = "、".join([f"{g['gift_name']}({g['points']}pt)" for g in gifts]) if gifts else "まだギフト履歴なし"

    items = sb_select("gacha_items", {"order": "id.asc"})
    inv = sb_select("user_inventory", {"user_id": f"eq.{user['id']}"})
    inv_map = {int(r["item_id"]): int(r["count"]) for r in inv}

    rows = [{**gi, "owned": inv_map.get(int(gi["id"]), 0)} for gi in items]

    return render_template_string(
        BASE_STYLE + """
        <div class="top-gift-bar"><div><strong>{{ user['name'] }}</strong> さんのギフト: {{ gift_summary }}</div><div>{{ user['points'] }}p</div></div>
        <div class="container">
          <div class="card">
            <h2>図鑑（{{ user['name'] }}）</h2>
            <table>
              <tr><th>アイテム</th><th>区分</th><th>所持数</th><th>説明</th></tr>
              {% for r in rows %}
                <tr>
                  <td>{{ r['name'] if r['owned'] > 0 else '？？？' }}</td>
                  <td>{{ r['tier'] }}</td>
                  <td>{{ r['owned'] }}</td>
                  <td>{{ r['description'] if r['owned'] > 0 else '未獲得' }}</td>
                </tr>
              {% endfor %}
            </table>
          </div>
        </div>
        <div class="bottom-nav"><a href="/">ユーザー画面</a><a href="/zukan" class="active">図鑑</a><a href="/exchange">交換</a></div>
        """,
        user=user,
        gift_summary=gift_summary,
        rows=rows,
    )


@app.route("/exchange", methods=["GET", "POST"])
def exchange():
    user = get_current_user()
    if not user:
        return redirect(url_for("index"))

    msg = ""
    if request.method == "POST":
        action = request.form.get("action")
        if action == "save_gmail":
            g_addr = (request.form.get("user_gmail") or "").strip()
            notify = True if request.form.get("email_notify") == "1" else False
            sb_patch("users", {"id": f"eq.{user['id']}"}, {"user_gmail": g_addr, "email_notify": notify})
            user = sb_select("users", {"id": f"eq.{user['id']}", "limit": 1})[0]
            msg = "Gmail通知設定を保存しました。"
        elif action == "trade_item":
            item_id = int(request.form.get("item_id", "0"))
            it_rows = sb_select("gacha_items", {"id": f"eq.{item_id}", "limit": 1})
            inv_rows_u = sb_select("user_inventory", {"user_id": f"eq.{user['id']}", "item_id": f"eq.{item_id}", "limit": 1})
            owned = int(inv_rows_u[0]["count"]) if inv_rows_u else 0
            cost_cnt = max(1, int(it_rows[0]["exchange_cost"])) if it_rows else 3
            if it_rows and owned >= cost_cnt:
                add_inventory_count(int(user["id"]), item_id, -cost_cnt)
                sb_patch("users", {"id": f"eq.{user['id']}"}, {"points": int(user["points"]) + 100})
                user = sb_select("users", {"id": f"eq.{user['id']}", "limit": 1})[0]
                msg = f"「{it_rows[0]['name']}」を{cost_cnt}個交換して +100p 獲得しました！"
            else:
                msg = "交換に必要な所持数が足りません。"

    items = sb_select("gacha_items", {"order": "id.asc"})
    inv = sb_select("user_inventory", {"user_id": f"eq.{user['id']}"})
    inv_map = {int(r["item_id"]): int(r["count"]) for r in inv}
    inv_rows = [{**gi, "owned": inv_map.get(int(gi["id"]), 0)} for gi in items]

    return render_template_string(
        BASE_STYLE + """
        <div class="top-gift-bar"><div><strong>{{ user['name'] }}</strong>（PIN: {{ user['pin'] }}）</div><div>{{ user['points'] }}p</div></div>
        <div class="container">
          {% if msg %}<div class="card"><strong>{{ msg }}</strong></div>{% endif %}
          <div class="card">
            <h2>交換（アイテム→ポイント交換＆通知Gmail設定）</h2>
            <p>指定個数を消費して +100p に交換できます（仮仕様：後から調整可能）。</p>
            <table>
              <tr><th>対象</th><th>所持</th><th>必要数</th><th>操作</th></tr>
              {% for r in inv_rows %}
                <tr>
                  <td>{{ r['name'] }}</td>
                  <td>{{ r['owned'] }}</td>
                  <td>{{ r['exchange_cost'] }}</td>
                  <td>
                    <form method="post" style="margin:0;">
                      <input type="hidden" name="action" value="trade_item">
                      <input type="hidden" name="item_id" value="{{ r['id'] }}">
                      <button class="btn" type="submit">交換</button>
                    </form>
                  </td>
                </tr>
              {% endfor %}
            </table>
          </div>

          <div class="card">
            <h3>あなたの通知用Gmail設定</h3>
            <form method="post">
              <input type="hidden" name="action" value="save_gmail">
              <label>Gmailアドレス</label>
              <input type="email" name="user_gmail" value="{{ user['user_gmail'] }}" placeholder="example@gmail.com">
              <label><input type="checkbox" name="email_notify" value="1" {% if user['email_notify'] %}checked{% endif %} style="width:auto;"> 当選時メール通知を受け取る</label><br><br>
              <button class="btn" type="submit">Gmail設定を保存</button>
            </form>
          </div>
        </div>
        <div class="bottom-nav"><a href="/">ユーザー画面</a><a href="/zukan">図鑑</a><a href="/exchange" class="active">交換</a></div>
        """,
        user=user,
        inv_rows=inv_rows,
        msg=msg,
    )


@app.route("/admin", methods=["GET", "POST"])
def admin():
    pass_ok = request.cookies.get("gacha_admin_auth") == "1"
    if request.method == "POST" and request.form.get("action") == "admin_login":
        if request.form.get("password") == ADMIN_PASS:
            resp = make_response(redirect(url_for("admin")))
            resp.set_cookie("gacha_admin_auth", "1", max_age=60 * 60 * 24 * 7)
            return resp
        return "パスワードが違います。<a href='/admin'>戻る</a>", 403

    if not pass_ok:
        return render_template_string(
            BASE_STYLE + """
            <div class="container"><div class="card">
              <h2>管理者ログイン</h2>
              <form method="post">
                <input type="hidden" name="action" value="admin_login">
                <label>管理者パスワード</label>
                <input type="password" name="password" required>
                <button class="btn" type="submit">ログイン</button>
              </form>
            </div></div>
            """
        )

    msg = ""
    if request.method == "POST":
        act = request.form.get("action")
        if act == "add_user":
            uname = (request.form.get("name") or "").strip()
            pts = int(request.form.get("points") or "1000")
            memo = (request.form.get("memo") or "").strip()
            if uname:
                pin = generate_unique_pin()
                token = secrets.token_urlsafe(12)
                now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
                sb_insert(
                    "users",
                    {
                        "name": uname,
                        "pin": pin,
                        "token": token,
                        "points": pts,
                        "user_gmail": "",
                        "email_notify": True,
                        "memo": memo,
                        "join_log": f"作成: {now_s}",
                    },
                )
                msg = f"ユーザー「{uname}」を作成しました（PIN: {pin}）。"
        elif act == "update_user":
            uid = int(request.form.get("user_id"))
            pts = int(request.form.get("points") or "0")
            memo = request.form.get("memo") or ""
            sb_patch("users", {"id": f"eq.{uid}"}, {"points": pts, "memo": memo})
            msg = "ユーザー情報を更新しました。"
        elif act == "add_gift_log":
            uid = int(request.form.get("user_id"))
            gname = (request.form.get("gift_name") or "ギフト").strip()
            gpts = int(request.form.get("gift_points") or "10")
            sb_insert("gift_logs", {"user_id": uid, "gift_name": gname, "points": gpts})
            u_rows = sb_select("users", {"id": f"eq.{uid}", "limit": 1})
            if u_rows:
                sb_patch("users", {"id": f"eq.{uid}"}, {"points": int(u_rows[0]["points"]) + gpts})
            msg = f"ギフト履歴「{gname}（+{gpts}p）」を反映しました。"
        elif act == "save_admin_gmail":
            set_setting("admin_gmail", (request.form.get("admin_gmail") or "").strip())
            msg = "管理者Gmailを保存しました。"
        elif act == "add_announcement":
            title = (request.form.get("title") or "").strip()
            body = (request.form.get("body") or "").strip()
            if title and body:
                sb_insert("announcements", {"title": title, "body": body})
                msg = "お知らせを追加しました。"
        elif act == "save_schedule_url":
            s_url = (request.form.get("schedule_image_url") or "").strip()
            set_setting("schedule_image_url", s_url)
            msg = "配信スケジュール画像URLを保存しました。"
        elif act == "add_item":
            iname = (request.form.get("item_name") or "").strip()
            tier = request.form.get("tier") or "normal"
            weight = int(request.form.get("weight") or "10")
            desc = (request.form.get("description") or "").strip()
            if iname:
                sb_insert(
                    "gacha_items",
                    {"name": iname, "tier": tier, "weight": weight, "description": desc, "exchange_cost": 3},
                )
                msg = f"ガチャ項目「{iname}」を追加しました。"

    users = sb_select("users", {"order": "id.asc"})
    user_name_map = {int(u["id"]): u["name"] for u in users}
    gifts_raw = sb_select("gift_logs", {"order": "id.desc", "limit": 20})
    gifts = [{**g, "user_name": user_name_map.get(int(g["user_id"]), "不明")} for g in gifts_raw]
    items = sb_select("gacha_items", {"order": "id.asc"})
    admin_gmail = get_setting("admin_gmail")
    sched_img = get_setting("schedule_image_url")
    host_base = request.host_url.rstrip("/")

    return render_template_string(
        BASE_STYLE + """
        <div class="top-gift-bar"><div><strong>管理者画面</strong></div><div><a href="/" style="color:#70a1ff;">ユーザー画面へ</a></div></div>
        <div class="container">
          {% if msg %}<div class="card"><strong>{{ msg }}</strong></div>{% endif %}

          <div class="card">
            <h3>あたり通知用 管理者Gmail設定</h3>
            <form method="post">
              <input type="hidden" name="action" value="save_admin_gmail">
              <input type="email" name="admin_gmail" value="{{ admin_gmail }}" placeholder="admin@gmail.com">
              <button class="btn" type="submit">管理者Gmail保存</button>
            </form>
          </div>

          <div class="card">
            <h3>ユーザー追加（重複なしPIN・専用URL自動発行）</h3>
            <form method="post">
              <input type="hidden" name="action" value="add_user">
              <label>名前</label><input type="text" name="name" required>
              <label>初期ポイント</label><input type="number" name="points" value="1000">
              <label>メモ</label><input type="text" name="memo">
              <button class="btn" type="submit">ユーザー登録</button>
            </form>
          </div>

          <div class="card">
            <h3>ユーザー一覧・メモ・ポイント管理</h3>
            {% for u in users %}
              <form method="post" style="border-bottom:1px solid #eee;padding-bottom:10px;margin-bottom:10px;">
                <input type="hidden" name="action" value="update_user">
                <input type="hidden" name="user_id" value="{{ u['id'] }}">
                <p><strong>{{ u['name'] }}</strong> | PIN: <code>{{ u['pin'] }}</code> | Gmail: {{ u['user_gmail'] or '未設定' }}<br>
                専用URL: <a href="{{ host_base }}/?token={{ u['token'] }}">{{ host_base }}/?token={{ u['token'] }}</a><br>
                入室記録: {{ u['join_log'] }}</p>
                <label>ポイント</label><input type="number" name="points" value="{{ u['points'] }}">
                <label>管理者メモ</label><input type="text" name="memo" value="{{ u['memo'] }}">
                <button class="btn" type="submit">保存</button>
              </form>
            {% endfor %}
          </div>

          <div class="card">
            <h3>ギフト履歴反映（ヨヨ連携テスト／手動反映）</h3>
            <form method="post">
              <input type="hidden" name="action" value="add_gift_log">
              <label>ユーザー</label>
              <select name="user_id">
                {% for u in users %}<option value="{{ u['id'] }}">{{ u['name'] }}</option>{% endfor %}
              </select>
              <label>ギフト名</label><input type="text" name="gift_name" placeholder="例: 花束">
              <label>ポイント</label><input type="number" name="gift_points" value="500">
              <button class="btn" type="submit">ギフト反映</button>
            </form>
            <table>
              <tr><th>日時</th><th>ユーザー</th><th>ギフト</th><th>pt</th></tr>
              {% for g in gifts %}
                <tr><td>{{ g['created_at'] }}</td><td>{{ g['user_name'] }}</td><td>{{ g['gift_name'] }}</td><td>{{ g['points'] }}</td></tr>
              {% endfor %}
            </table>
          </div>

          <div class="card">
            <h3>お知らせ登録</h3>
            <form method="post">
              <input type="hidden" name="action" value="add_announcement">
              <label>タイトル</label><input type="text" name="title" required>
              <label>本文</label><textarea name="body" rows="2" required></textarea>
              <button class="btn" type="submit">お知らせ公開</button>
            </form>
          </div>

          <div class="card">
            <h3>配信スケジュール画像URL登録</h3>
            <form method="post">
              <input type="hidden" name="action" value="save_schedule_url">
              <label>画像URL（例：Supabase Storageの公開URLなど）</label>
              <input type="text" name="schedule_image_url" value="{{ sched_img }}" placeholder="https://...">
              <button class="btn" type="submit">スケジュールURL保存</button>
            </form>
          </div>

          <div class="card">
            <h3>ガチャラインナップ・確率（重み）・ハズレ設定</h3>
            <form method="post">
              <input type="hidden" name="action" value="add_item">
              <label>景品名</label><input type="text" name="item_name" required>
              <label>区分</label>
              <select name="tier">
                <option value="hit">あたり（管理者Gmail通知あり）</option>
                <option value="normal">通常</option>
                <option value="miss">ハズレ</option>
              </select>
              <label>排出重み（数値が大きいほど出やすい）</label><input type="number" name="weight" value="10">
              <label>説明</label><input type="text" name="description">
              <button class="btn" type="submit">景品を追加</button>
            </form>
            <table>
              <tr><th>名前</th><th>区分</th><th>重み</th><th>説明</th></tr>
              {% for it in items %}
                <tr><td>{{ it['name'] }}</td><td>{{ it['tier'] }}</td><td>{{ it['weight'] }}</td><td>{{ it['description'] }}</td></tr>
              {% endfor %}
            </table>
          </div>
        </div>
        """,
        msg=msg,
        admin_gmail=admin_gmail,
        users=users,
        gifts=gifts,
        items=items,
        sched_img=sched_img,
        host_base=host_base,
    )


if __name__ == "__main__":
    init_seed_data()
    app.run(host="0.0.0.0", port=5050, debug=True)