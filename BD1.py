import psycopg2
from psycopg2.extras import RealDictCursor
from datetime import datetime, timedelta

DB_NAME = "subguard_db"
DB_USER = "postgres"
DB_PASSWORD = "123"
DB_HOST = "localhost"
DB_PORT = 5432


def get_connection():
    conn = psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        cursor_factory=RealDictCursor
    )
    return conn


def get_all_data():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM catalog ORDER BY id;")
    catalog = []
    for row in cursor.fetchall():
        catalog.append(dict(row))

    cursor.execute("SELECT * FROM user_subscriptions ORDER BY next_payment ASC;")
    subs = []
    for row in cursor.fetchall():
        subs.append(dict(row))

    cursor.close()
    conn.close()

    actual_prices = {}
    for c in catalog:
        actual_prices[(c["service_name"], c["plan_name"])] = float(c["current_price"])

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

    clean_plan = plan_name.strip()
    if not clean_plan:
        clean_plan = "Свой тариф"

    start_dt = datetime.strptime(start_date_str, "%Y-%m-%d").date()
    next_dt = start_dt + timedelta(days=30 * months)

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO user_subscriptions (service_name, plan_name, user_price, months, start_date, next_payment, icon_name)
        VALUES (%s, %s, %s, %s, %s, %s, %s);
        """,
        (clean_service, clean_plan, price, months, start_dt, next_dt, icon_name)
    )
    conn.commit()
    cursor.close()
    conn.close()


def accept_new_price(sub_id, new_price):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE user_subscriptions SET user_price = %s WHERE id = %s;", (new_price, sub_id))
    conn.commit()
    cursor.close()
    conn.close()


def delete_subscription(sub_id):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM user_subscriptions WHERE id = %s;", (sub_id,))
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


if __name__ == "__main__":
    catalog, subs = get_all_data()
    print("Каталог:", len(catalog), "записей")
    print("Подписки:", subs)