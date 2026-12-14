import psycopg2
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from app import analytics, database as db, prices

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")


class AuthData(BaseModel):
    username: str
    password: str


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
@app.exception_handler(psycopg2.Error)
def db_error_handler(request, exc):
    print("Ошибка БД:", exc)
    return JSONResponse(status_code=503, content={"detail": "База данных временно недоступна"})


def get_current_user(request: Request):
    token = request.cookies.get("session_token")
    if not token:
        raise HTTPException(status_code=401, detail="Нужно войти в аккаунт")

    user = db.get_user_by_token(token)
    if not user:
        raise HTTPException(status_code=401, detail="Сессия истекла, войдите снова")

    return user


@app.get("/")
def read_index():
    return FileResponse("static/index.html")


@app.post("/api/register")
def register(data: AuthData, response: Response):
    if len(data.username.strip()) < 3:
        raise HTTPException(status_code=400, detail="Логин должен быть от 3 символов")
    if len(data.password) < 4:
        raise HTTPException(status_code=400, detail="Пароль должен быть от 4 символов")

    user = db.register_user(data.username, data.password)
    if not user:
        raise HTTPException(status_code=400, detail="Такой логин уже занят")

    token = db.create_session(user["id"])
    response.set_cookie(key="session_token", value=token, httponly=True, max_age=60 * 60 * 24 * 30)
    return {"status": "ok", "username": user["username"]}


@app.post("/api/login")
def login(data: AuthData, response: Response):
    user = db.login_user(data.username, data.password)
    if not user:
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")

    token = db.create_session(user["id"])
    response.set_cookie(key="session_token", value=token, httponly=True, max_age=60 * 60 * 24 * 30)
    return {"status": "ok", "username": user["username"]}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get("session_token")
    if token:
        db.delete_session(token)
    response.delete_cookie("session_token")
    return {"status": "ok"}


@app.get("/api/me")
def get_me(request: Request):
    token = request.cookies.get("session_token")
    if not token:
        return {"authenticated": False}
    user = db.get_user_by_token(token)
    if not user:
        return {"authenticated": False}
    return {"authenticated": True, "username": user["username"]}


@app.get("/api/dashboard")
def get_dashboard(request: Request):
    user = get_current_user(request)
    catalog, subs = db.get_all_data(user["id"])

    visible_catalog = []
    for c in catalog:
        if c["icon_name"] != "custom_price":
            visible_catalog.append(c)

    stats = analytics.calculate_stats(subs)
    return {
        "username": user["username"],
        "catalog": visible_catalog,
        "subscriptions": subs,
        "stats": stats
    }


@app.post("/api/subscriptions")
def create_sub(item: SubscriptionCreate, request: Request):
    user = get_current_user(request)
    db.add_subscription(
        user["id"], item.service_name, item.plan_name, item.price, item.months, item.start_date, item.icon_name
    )
    return {"status": "ok"}


@app.put("/api/subscriptions/{sub_id}/accept-price")
def accept_price(sub_id: int, data: PriceAccept, request: Request):
    user = get_current_user(request)
    db.accept_new_price(sub_id, data.new_price, user["id"])
    return {"status": "updated"}


@app.delete("/api/subscriptions/{sub_id}")
def remove_sub(sub_id: int, request: Request):
    user = get_current_user(request)
    db.delete_subscription(sub_id, user["id"])
    return {"status": "deleted"}


@app.post("/api/check-prices")
def check_prices(request: Request):
    user = get_current_user(request)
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

    catalog, subs = db.get_all_data(user["id"])
    catalog_keys = []
    for c in catalog:
        if c["icon_name"] != "custom_price":
            catalog_keys.append((c["service_name"], c["plan_name"]))

    for s in subs:
        key = (s["service_name"], s["plan_name"])
        if key not in catalog_keys:
            usd_price = prices.find_custom_price(s["service_name"], s["plan_name"])
            if usd_price is not None:
                kzt_price = int(round(usd_price * rate, -1))
                db.save_custom_price(s["service_name"], s["plan_name"], kzt_price)

    return {"status": "prices_updated", "usd_kzt": round(rate, 2)}