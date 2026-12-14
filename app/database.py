from datetime import datetime, timedelta
import hashlib
import secrets
import psycopg2
from psycopg2.extras import RealDictCursor
from app import config, prices


def get_connection():
    try:
        return psycopg2.connect(
            host=config.DB_HOST,
            port=config.DB_PORT,
            dbname=config.DB_NAME,
            user=config.DB_USER,
            password=config.DB_PASSWORD,
            cursor_factory=RealDictCursor,
            connect_timeout=5
        )
    except psycopg2.OperationalError as e:
        print("Ошибка подключения к PostgreSQL:", e)
        raise ConnectionError("Сервер базы данных PostgreSQL недоступен")


def hash_password(password):
    salt = secrets.token_hex(8)
    hashed = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
    return salt + ":" + hashed


def verify_password(password, stored_hash):
    parts = stored_hash.split(":")
    if len(parts) != 2:
        return False
    check = hashlib.sha256((parts[0] + password).encode("utf-8")).hexdigest()
    return check == parts[1]


def register_user(username, password):
    clean_user = username.strip().lower()
    pw_hash = hash_password(password)

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM users WHERE username = %s;", (clean_user,))
    if cursor.fetchone():
        cursor.close()
        conn.close()
        return None

    cursor.execute(
        "INSERT INTO users (username, password_hash) VALUES (%s, %s) RETURNING id, username;",
        (clean_user, pw_hash)
    )
    user = dict(cursor.fetchone())
    conn.commit()
    cursor.close()
    conn.close()
    return user


def login_user(username, password):
    clean_user = username.strip().lower()

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, username, password_hash FROM users WHERE username = %s;",
        (clean_user,)
    )
    row = cursor.fetchone()
    cursor.close()
    conn.close()

    if row and verify_password(password, row["password_hash"]):
        return {"id": row["id"], "username": row["username"]}
    return None


def create_session(user_id):
    token = secrets.token_hex(24)
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO sessions (token, user_id) VALUES (%s, %s);", (token, user_id))
    conn.commit()
    cursor.close()
    conn.close()
    return token


def get_user_by_token(token):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT u.id, u.username
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token = %s;
        """,
        (token,)
    )
    row = cursor.fetchone()
    cursor.close()
    conn.close()
    return dict(row) if row else None


def delete_session(token):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM sessions WHERE token = %s;", (token,))
    conn.commit()
    cursor.close()
    conn.close()


def link_telegram(user_id, chat_id):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET telegram_chat_id = NULL WHERE telegram_chat_id = %s;", (chat_id,))
    cursor.execute("UPDATE users SET telegram_chat_id = %s WHERE id = %s;", (chat_id, user_id))
    conn.commit()
    cursor.close()
    conn.close()


def unlink_telegram(chat_id):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET telegram_chat_id = NULL WHERE telegram_chat_id = %s;", (chat_id,))
    conn.commit()
    cursor.close()
    conn.close()


def get_user_by_tg(chat_id):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username FROM users WHERE telegram_chat_id = %s;", (chat_id,))
    row = cursor.fetchone()
    cursor.close()
    conn.close()
    return dict(row) if row else None


def get_all_data(user_id):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM catalog ORDER BY id;")
    catalog = []
    for row in cursor.fetchall():
        item = dict(row)
        item["current_price"] = float(item["current_price"])
        catalog.append(item)

    cursor.execute(
        "SELECT * FROM user_subscriptions WHERE user_id = %s ORDER BY next_payment ASC;",
        (user_id,)
    )
    subs = []
    for row in cursor.fetchall():
        subs.append(dict(row))

    cursor.close()
    conn.close()

    price_map = {}
    for c in catalog:
        price_map[(c["service_name"], c["plan_name"])] = (c["current_price"], c["icon_name"])

    today = datetime.now().date()

    for s in subs:
        s["user_price"] = float(s["user_price"])
        s["days_left"] = (s["next_payment"] - today).days
        s["start_date"] = str(s["start_date"])
        s["next_payment"] = str(s["next_payment"])
        s["price_hiked"] = False
        s["new_price"] = s["user_price"]
        s["diff"] = 0

        key = (s["service_name"], s["plan_name"])
        if key in price_map:
            actual_price, cat_icon = price_map[key]
            if cat_icon == "custom_price":
                base_months = 1
            else:
                base_months = prices.get_plan_months(s["plan_name"])

            expected = round((actual_price / base_months) * s["months"], 2)

            if expected > s["user_price"]:
                s["price_hiked"] = True
                s["new_price"] = expected
                s["diff"] = round(expected - s["user_price"], 2)

    return catalog, subs


def add_subscription(user_id, service_name, plan_name, price, months, start_date_str, icon_name):
    clean_service = service_name.strip()
    if icon_name == "custom":
        clean_service = clean_service.capitalize()

    clean_plan = plan_name.strip()
    if not clean_plan:
        clean_plan = "Свой тариф"

    start_dt = datetime.strptime(start_date_str, "%Y-%m-%d").date()
    next_dt = start_dt + timedelta(days=30 * months)

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO user_subscriptions
            (user_id, service_name, plan_name, user_price, months, start_date, next_payment, icon_name)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
        """,
        (user_id, clean_service, clean_plan, price, months, start_dt, next_dt, icon_name)
    )
    conn.commit()
    cursor.close()
    conn.close()


def accept_new_price(sub_id, new_price, user_id):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE user_subscriptions SET user_price = %s WHERE id = %s AND user_id = %s;",
        (new_price, sub_id, user_id)
    )
    conn.commit()
    cursor.close()
    conn.close()


def delete_subscription(sub_id, user_id):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM user_subscriptions WHERE id = %s AND user_id = %s;",
        (sub_id, user_id)
    )
    conn.commit()
    cursor.close()
    conn.close()


def update_catalog_prices(updates):
    conn = get_connection()
    cursor = conn.cursor()
    for item in updates:
        cursor.execute(
            "UPDATE catalog SET current_price = %s WHERE service_name = %s AND plan_name = %s;",
            (item["current_price"], item["service_name"], item["plan_name"])
        )
    conn.commit()
    cursor.close()
    conn.close()


def sync_yandex_catalog(yandex_plans):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM catalog WHERE icon_name = 'yandex';")
    for service_name, plan_name, price in yandex_plans:
        cursor.execute(
            "INSERT INTO catalog (service_name, plan_name, current_price, icon_name) VALUES (%s, %s, %s, 'yandex');",
            (service_name, plan_name, price)
        )
    conn.commit()
    cursor.close()
    conn.close()


def save_custom_price(service_name, plan_name, price):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM catalog WHERE service_name = %s AND plan_name = %s;",
        (service_name, plan_name)
    )
    row = cursor.fetchone()
    if row:
        cursor.execute("UPDATE catalog SET current_price = %s WHERE id = %s;", (price, row["id"]))
    else:
        cursor.execute(
            "INSERT INTO catalog (service_name, plan_name, current_price, icon_name) VALUES (%s, %s, %s, 'custom_price');",
            (service_name, plan_name, price)
        )
    conn.commit()
    cursor.close()
    conn.close()