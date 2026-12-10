from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from app import analytics, database as db, prices

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")


class SubscriptionCreate(BaseModel):
    service_name: str
    plan_name: str
    price: float
    months: int
    start_date: str
    icon_name: str


class PriceAccept(BaseModel):
    new_price: float


@app.exception_handler(ConnectionError)
@app.exception_handler(RuntimeError)
def db_error_handler(request: Request, exc: Exception):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.get("/")
def read_index():
    return FileResponse("static/index.html")


@app.get("/api/dashboard")
def get_dashboard():
    catalog, subs = db.get_all_data()

    price_map = {}
    visible_catalog = []
    for c in catalog:
        key = (c["service_name"], c["plan_name"])
        price_map[key] = (float(c["current_price"]), c["icon_name"])
        if c["icon_name"] != "custom_price":
            visible_catalog.append(c)

    for s in subs:
        key = (s["service_name"], s["plan_name"])
        if key in price_map:
            actual_price, cat_icon = price_map[key]
            base_months = 1 if cat_icon == "custom_price" else prices.get_plan_months(s["plan_name"])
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
    rate = prices.get_usd_rate()

    updates = []
    for service, plan, usd_price in prices.USD_PLANS:
        updates.append({
            "service_name": service,
            "plan_name": plan,
            "current_price": int(round(usd_price * rate, -1))
        })
    db.update_catalog_prices(updates)

    yandex_month = prices.search_price_online(
        "Яндекс Плюс цена подписки в месяц Казахстан тенге", 1500, 4500, 2499
    )
    yandex_year = prices.search_price_online(
        "Яндекс Плюс годовая подписка 12 месяцев цена Казахстан тенге", 15000, 35000, 24990
    )
    db.sync_yandex_catalog([
        ("Yandex Plus", "Яндекс Плюс (1 мес)", yandex_month),
        ("Yandex Plus", "Яндекс Плюс (12 мес)", yandex_year),
    ])

    catalog, subs = db.get_all_data()
    catalog_keys = {
        (c["service_name"], c["plan_name"])
        for c in catalog
        if c["icon_name"] != "custom_price"
    }

    for s in subs:
        key = (s["service_name"], s["plan_name"])
        if key not in catalog_keys:
            usd_price = prices.find_custom_price(s["service_name"], s["plan_name"])
            if usd_price is not None:
                kzt_price = int(round(usd_price * rate, -1))
                db.save_custom_price(s["service_name"], s["plan_name"], kzt_price)

    return {"status": "prices_updated", "usd_kzt": round(rate, 2)}
