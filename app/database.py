from contextlib import contextmanager
from datetime import datetime, timedelta
import psycopg2
from psycopg2.extras import RealDictCursor
from app import config


@contextmanager
def db_cursor():
    conn = None
    try:
        conn = psycopg2.connect(
            host=config.DB_HOST,
            port=config.DB_PORT,
            dbname=config.DB_NAME,
            user=config.DB_USER,
            password=config.DB_PASSWORD,
            cursor_factory=RealDictCursor,
            connect_timeout=5
        )
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    except psycopg2.OperationalError as e:
        print("Ошибка БД: сервер PostgreSQL недоступен ->", e)
        raise ConnectionError("Сервер базы данных PostgreSQL недоступен")
    except psycopg2.Error as e:
        if conn:
            conn.rollback()
        print("Ошибка БД ->", e)
        raise RuntimeError("Ошибка при работе с базой данных")
    finally:
        if conn:
            conn.close()


def get_all_data():
    with db_cursor() as cur:
        cur.execute("SELECT * FROM catalog ORDER BY id;")
        catalog = [dict(row) for row in cur.fetchall()]
        cur.execute("SELECT * FROM user_subscriptions ORDER BY next_payment ASC;")
        subs = [dict(row) for row in cur.fetchall()]

    actual_prices = {(c["service_name"], c["plan_name"]): float(c["current_price"]) for c in catalog}
    today = datetime.now().date()

    for s in subs:
        s["user_price"] = float(s["user_price"])
        s["days_left"] = (s["next_payment"] - today).days
        s["start_date"] = str(s["start_date"])
        s["next_payment"] = str(s["next_payment"])

        actual = actual_prices.get((s["service_name"], s["plan_name"]))
        if actual is not None and actual > s["user_price"]:
            s["price_hiked"] = True
            s["new_price"] = actual
            s["diff"] = round(actual - s["user_price"], 2)
        else:
            s["price_hiked"] = False
            s["new_price"] = s["user_price"]
            s["diff"] = 0

    return catalog, subs


def add_subscription(service_name, plan_name, price, months, start_date_str, icon_name):
    clean_service = service_name.strip()
    if icon_name == "custom":
        clean_service = clean_service.capitalize()

    clean_plan = plan_name.strip() or "Свой тариф"
    start_dt = datetime.strptime(start_date_str, "%Y-%m-%d").date()
    next_dt = start_dt + timedelta(days=30 * months)

    with db_cursor() as cur:
        cur.execute(
            """
            INSERT INTO user_subscriptions
                (service_name, plan_name, user_price, months, start_date, next_payment, icon_name)
            VALUES (%s, %s, %s, %s, %s, %s, %s);
            """,
            (clean_service, clean_plan, price, months, start_dt, next_dt, icon_name)
        )


def accept_new_price(sub_id, new_price):
    with db_cursor() as cur:
        cur.execute("UPDATE user_subscriptions SET user_price = %s WHERE id = %s;", (new_price, sub_id))


def delete_subscription(sub_id):
    with db_cursor() as cur:
        cur.execute("DELETE FROM user_subscriptions WHERE id = %s;", (sub_id,))


def update_catalog_prices(updates):
    with db_cursor() as cur:
        for item in updates:
            cur.execute(
                "UPDATE catalog SET current_price = %s WHERE service_name = %s AND plan_name = %s;",
                (item["current_price"], item["service_name"], item["plan_name"])
            )


def sync_yandex_catalog(yandex_plans):
    with db_cursor() as cur:
        cur.execute("DELETE FROM catalog WHERE icon_name = 'yandex';")
        for service_name, plan_name, price in yandex_plans:
            cur.execute(
                "INSERT INTO catalog (service_name, plan_name, current_price, icon_name) VALUES (%s, %s, %s, 'yandex');",
                (service_name, plan_name, price)
            )


def save_custom_price(service_name, plan_name, price):
    with db_cursor() as cur:
        cur.execute("SELECT id FROM catalog WHERE service_name = %s AND plan_name = %s;", (service_name, plan_name))
        row = cur.fetchone()
        if row:
            cur.execute("UPDATE catalog SET current_price = %s WHERE id = %s;", (price, row["id"]))
        else:
            cur.execute(
                "INSERT INTO catalog (service_name, plan_name, current_price, icon_name) VALUES (%s, %s, %s, 'custom_price');",
                (service_name, plan_name, price)
            )


if __name__ == "__main__":
    try:
        catalog, subs = get_all_data()
        print("Каталог:", len(catalog), "записей")
        print("Подписки:", len(subs), "записей")
    except Exception as e:
        print("Проверка БД не прошла:", e)