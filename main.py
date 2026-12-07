import html
import json
import re
import urllib.parse
import urllib.request
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel
import BD1 as db
import analytics

app = FastAPI()


class SubscriptionCreate(BaseModel):
    service_name: str
    plan_name: str
    price: float
    months: int
    start_date: str
    icon_name: str


class PriceAccept(BaseModel):
    new_price: float


extra_services = {
    "gpt pro": 200,
    "gpt": 20,
    "гпт": 20,
    "claude": 20,
    "gemini": 20,
    "cursor": 20,
    "copilot": 10,
    "netflix": 15.5,
    "нетфликс": 15.5,
    "discord": 10,
    "nitro": 10,
    "ps plus": 10,
    "xbox": 12,
    "adobe": 23,
    "canva": 13,
    "notion": 10,
    "vpn": 10,
    "впн": 10,
    "apple music": 6,
    "кинопоиск": 4
}
\

def get_usd_rate():
    url = "https://open.er-api.com/v6/latest/USD"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        response = urllib.request.urlopen(req, timeout=5)
        data = json.loads(response.read().decode("utf-8"))
        rate = float(data["rates"]["KZT"])
        print("Курс доллара:", rate)
        return rate
    except Exception as e:
        print("Не удалось получить курс:", e)
        return 460.0


def search_price_online(query, min_price, max_price, fallback_price):
    url = "https://html.duckduckgo.com/html/"
    try:
        form_data = urllib.parse.urlencode({"q": query}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=form_data,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        )
        response = urllib.request.urlopen(req, timeout=6)
        raw_html = response.read().decode("utf-8", errors="ignore")

        clean_text = html.unescape(re.sub(r"<[^>]+>", " ", raw_html))
        matches = re.findall(r"(\d[\d\s]{2,6})\s*(?:₸|тенге|тг\b)", clean_text, flags=re.IGNORECASE)

        found = []
        for m in matches:
            digits = re.sub(r"\s+", "", m)
            if digits.isdigit():
                val = int(digits)
                if min_price <= val <= max_price:
                    found.append(val)

        print(f"Поиск [{query}] -> найдено:", found)
        if found:
            best_price = max(set(found), key=found.count)
            return best_price
    except Exception as e:
        print("Ошибка поиска цены:", e)

    return fallback_price


def get_plan_months(plan_name):
    text = plan_name.lower()
    if "12" in text:
        return 12
    if "6" in text:
        return 6
    if "3" in text:
        return 3
    return 1


def find_custom_price(service_name, plan_name):
    text = (service_name + " " + plan_name).lower()
    for name, price in extra_services.items():
        if name in text:
            return price
    return None


def save_custom_price(service_name, plan_name, price):
    conn = db.get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM catalog WHERE service_name = %s AND plan_name = %s;",
        (service_name, plan_name)
    )
    row = cursor.fetchone()
    if row:
        cursor.execute(
            "UPDATE catalog SET current_price = %s WHERE id = %s;",
            (price, row["id"])
        )
    else:
        cursor.execute(
            "INSERT INTO catalog (service_name, plan_name, current_price, icon_name) VALUES (%s, %s, %s, %s);",
            (service_name, plan_name, price, "custom_price")
        )
    conn.commit()
    cursor.close()
    conn.close()


@app.get("/")
def read_index():
    return FileResponse("static/index.html")


@app.get("/api/dashboard")
def get_dashboard():
    catalog, subs = db.get_all_data()

    prices = {}
    visible_catalog = []
    for c in catalog:
        key = (c["service_name"], c["plan_name"])
        prices[key] = (float(c["current_price"]), c["icon_name"])
        if c["icon_name"] != "custom_price":
            visible_catalog.append(c)

    for s in subs:
        key = (s["service_name"], s["plan_name"])
        if key in prices:
            actual_price, cat_icon = prices[key]
            if cat_icon == "custom_price":
                base_months = 1
            else:
                base_months = get_plan_months(s["plan_name"])

            expected = round((actual_price / base_months) * s["months"], 2)
            if expected > s["user_price"]:
                s["price_hiked"] = True
                s["new_price"] = expected
                s["diff"] = round(expected - s["user_price"], 2)
            else:
                s["price_hiked"] = False
                s["new_price"] = s["user_price"]
                s["diff"] = 0

    stats = analytics.calculate_stats(subs)
    return {"catalog": visible_catalog, "subscriptions": subs, "stats": stats}


@app.post("/api/subscriptions")
def create_sub(item: SubscriptionCreate):
    db.add_subscription(
        item.service_name, item.plan_name, item.price, item.months, item.start_date, item.icon_name
    )
    return {"status": "ok"}


@app.put("/api/subscriptions/{sub_id}/accept-price")
def accept_price(sub_id: int, data: PriceAccept):
    db.accept_new_price(sub_id, data.new_price)
    return {"status": "updated"}


@app.delete("/api/subscriptions/{sub_id}")
def remove_sub(sub_id: int):
    db.delete_subscription(sub_id)
    return {"status": "deleted"}


@app.post("/api/check-prices")
def check_prices():
    rate = get_usd_rate()

    usd_plans = [
        ("Telegram Premium", "На 1 месяц", 3.99),
        ("Telegram Premium", "Выгодный (12 мес)", 28.99),
        ("Spotify", "Individual", 4.99),
        ("Spotify", "Family (до 6 чел)", 7.99),
        ("YouTube Premium", "Индивидуальный", 5.99),
        ("YouTube Premium", "Семейный", 9.99),
        ("iCloud+", "50 ГБ", 1.49),
        ("iCloud+", "200 ГБ", 3.99),
        ("Faceit", "Plus", 6.99),
        ("Faceit", "Premium", 10.99),
    ]

    updates = []
    for service, plan, usd_price in usd_plans:
        kzt_price = int(round(usd_price * rate, -1))
        updates.append({
            "service_name": service,
            "plan_name": plan,
            "current_price": kzt_price
        })

    db.update_catalog_prices(updates)

    yandex_month = search_price_online(
        "Яндекс Плюс цена подписки в месяц Казахстан тенге", 1500, 4500, 2499
    )
    yandex_year = search_price_online(
        "Яндекс Плюс годовая подписка 12 месяцев цена Казахстан тенге", 15000, 35000, 24990
    )

    db.sync_yandex_catalog([
        ("Yandex Plus", "Яндекс Плюс (1 мес)", yandex_month),
        ("Yandex Plus", "Яндекс Плюс (12 мес)", yandex_year),
    ])

    catalog, subs = db.get_all_data()
    catalog_keys = []
    for c in catalog:
        if c["icon_name"] != "custom_price":
            catalog_keys.append((c["service_name"], c["plan_name"]))

    for s in subs:
        key = (s["service_name"], s["plan_name"])
        if key not in catalog_keys:
            usd_price = find_custom_price(s["service_name"], s["plan_name"])
            if usd_price is not None:
                kzt_price = int(round(usd_price * rate, -1))
                save_custom_price(s["service_name"], s["plan_name"], kzt_price)

    return {"status": "prices_updated", "usd_kzt": round(rate, 2)}