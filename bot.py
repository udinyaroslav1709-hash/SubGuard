from datetime import datetime
import json
import time
import urllib.request
from app import analytics, config, database as db, prices

states = {}


def tg_request(method, payload=None):
    url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/{method}"
    data = json.dumps(payload).encode("utf-8") if payload else None
    headers = {"Content-Type": "application/json"} if payload else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def kb(rows):
    return {"keyboard": rows, "resize_keyboard": True, "is_persistent": True}


def main_kb(logged_in):
    if not logged_in:
        rows = [[{"text": "Войти"}]]
    else:
        rows = [
            [{"text": "Добавить подписку"}, {"text": "Мои подписки"}],
            [{"text": "Срочные подписки"}, {"text": "Статистика"}],
            [{"text": "Выйти"}]
        ]
    if config.WEBAPP_URL.startswith("https://"):
        rows.append([{"text": "Открыть SubGuard", "web_app": {"url": config.WEBAPP_URL}}])
    return kb(rows)


def send(chat_id, text, keyboard=None):
    payload = {"chat_id": chat_id, "text": text}
    if keyboard:
        payload["reply_markup"] = keyboard
    tg_request("sendMessage", payload)


def handle_add(chat_id, text, user, catalog):
    st = states[chat_id]
    step = st["step"]

    if text == "Отмена":
        del states[chat_id]
        send(chat_id, "Отменено.", main_kb(True))
        return

    if step == "service":
        if text == "Свой сервис":
            st["step"] = "custom_service"
            send(chat_id, "Напиши название сервиса:", kb([[{"text": "Отмена"}]]))
            return

        plans = [c for c in catalog if c["icon_name"] != "custom_price" and c["service_name"].lower() == text.lower()]
        if plans:
            st["service_name"] = plans[0]["service_name"]
            st["icon_name"] = plans[0]["icon_name"]
            st["step"] = "plan"
            lines = [f"Тарифы ({st['service_name']}):"] + [f"- {p['plan_name']} ({int(p['current_price'])} тг)" for p in plans]
            rows = [[{"text": p["plan_name"]}] for p in plans] + [[{"text": "Отмена"}]]
            send(chat_id, "\n".join(lines), kb(rows))
        else:
            st["service_name"] = text
            st["icon_name"] = "custom"
            st["step"] = "plan"
            send(chat_id, "Напиши тариф или нажми Свой тариф:", kb([[{"text": "Свой тариф"}], [{"text": "Отмена"}]]))
        return

    if step == "custom_service":
        st["service_name"] = text
        st["icon_name"] = "custom"
        st["step"] = "plan"
        send(chat_id, "Напиши тариф или нажми Свой тариф:", kb([[{"text": "Свой тариф"}], [{"text": "Отмена"}]]))
        return

    if step == "plan":
        st["plan_name"] = text
        st["cat_price"] = None
        for c in catalog:
            if c["icon_name"] != "custom_price" and c["service_name"] == st["service_name"] and c["plan_name"].lower() == text.lower():
                st["plan_name"] = c["plan_name"]
                st["cat_price"] = float(c["current_price"])
                break
        st["step"] = "months"
        send(chat_id, "На сколько месяцев?", kb([[{"text": "1"}, {"text": "3"}, {"text": "6"}, {"text": "12"}], [{"text": "Отмена"}]]))
        return

    if step == "months":
        if not text.isdigit() or int(text) < 1:
            send(chat_id, "Введи число месяцев (1, 3, 6 или 12).")
            return
        st["months"] = int(text)
        st["step"] = "price"
        if st["cat_price"] is not None:
            suggested = int(round((st["cat_price"] / prices.get_plan_months(st["plan_name"])) * st["months"]))
            send(chat_id, f"Сумма за {st['months']} мес. (тг):", kb([[{"text": str(suggested)}], [{"text": "Отмена"}]]))
        else:
            send(chat_id, f"Введи сумму за {st['months']} мес. (тг):", kb([[{"text": "Отмена"}]]))
        return

    if step == "price":
        try:
            price = float(text.replace(",", "."))
        except ValueError:
            price = 0
        if price <= 0:
            send(chat_id, "Введи цену больше 0.")
            return
        st["price"] = price
        st["step"] = "date"
        send(chat_id, "Дата подключения (Сегодня или ДД.ММ.ГГГГ):", kb([[{"text": "Сегодня"}], [{"text": "Отмена"}]]))
        return

    if step == "date":
        if text.lower() == "сегодня":
            start_date = datetime.now().strftime("%Y-%m-%d")
        else:
            start_date = None
            for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
                try:
                    start_date = datetime.strptime(text, fmt).strftime("%Y-%m-%d")
                    break
                except ValueError:
                    pass
        if not start_date:
            send(chat_id, "Неверная дата. Нажми Сегодня или ДД.ММ.ГГГГ")
            return

        db.add_subscription(user["id"], st["service_name"], st["plan_name"], st["price"], st["months"], start_date, st["icon_name"])
        del states[chat_id]
        send(chat_id, f"Добавлено: {st['service_name']} ({st['plan_name']}) - {st['price']} тг", main_kb(True))


def handle_message(chat_id, text):
    clean = text.strip()
    if not clean:
        return
    parts = clean.split()
    cmd = parts[0].lower()

    try:
        if cmd == "/login":
            states.pop(chat_id, None)
            if len(parts) != 3:
                send(chat_id, "Формат: /login логин пароль", main_kb(False))
                return
            user = db.login_user(parts[1], parts[2])
            if not user:
                send(chat_id, "Неверный логин или пароль.", main_kb(False))
                return
            db.link_telegram(user["id"], chat_id)
            send(chat_id, f"Вы вошли как {user['username']}.", main_kb(True))
            return

        if cmd == "/logout" or clean == "Выйти":
            states.pop(chat_id, None)
            db.unlink_telegram(chat_id)
            send(chat_id, "Вы вышли из аккаунта.", main_kb(False))
            return

        if clean == "Войти":
            send(chat_id, "Введи: /login логин пароль", main_kb(False))
            return

        user = db.get_user_by_tg(chat_id)
        if cmd == "/start":
            states.pop(chat_id, None)
            msg = f"SubGuard - аккаунт {user['username']}." if user else "SubGuard.\nВойди: /login логин пароль"
            send(chat_id, msg, main_kb(bool(user)))
            return

        if not user:
            send(chat_id, "Сначала войди: /login логин пароль", main_kb(False))
            return

        catalog, subs = db.get_all_data(user["id"])
        if chat_id in states:
            handle_add(chat_id, clean, user, catalog)
            return
    except Exception as e:
        send(chat_id, f"Ошибка БД: {e}")
        return

    if clean == "Добавить подписку":
        services = list(dict.fromkeys(c["service_name"] for c in catalog if c["icon_name"] != "custom_price"))
        rows = [[{"text": s} for s in services[i:i + 2]] for i in range(0, len(services), 2)]
        rows.append([{"text": "Свой сервис"}, {"text": "Отмена"}])
        states[chat_id] = {"step": "service"}
        send(chat_id, "Выбери сервис или напиши свой:", kb(rows))

    elif clean == "Мои подписки":
        if not subs:
            send(chat_id, "Подписок пока нет.", main_kb(True))
            return
        lines = [f"- {s['service_name']} ({s['plan_name']}): {s['user_price']} тг, через {s['days_left']} дн." for s in subs]
        send(chat_id, "\n".join(lines), main_kb(True))

    elif clean == "Срочные подписки":
        urgent = [s for s in subs if s["days_left"] <= 3]
        if not urgent:
            send(chat_id, "Срочных оплат в ближайшие 3 дня нет.", main_kb(True))
            return
        lines = [f"- {s['service_name']}: {s['user_price']} тг ({s['next_payment']})" for s in urgent]
        send(chat_id, "\n".join(lines), main_kb(True))

    elif clean == "Статистика":
        st = analytics.calculate_stats(subs)
        send(chat_id, f"Аккаунт: {user['username']}\nВ месяц: {st['monthly_total']} тг\nВ год: {st['yearly_total']} тг\nСрочных: {st['urgent_count']}\nПодорожали: {st['hiked_count']}", main_kb(True))

    else:
        send(chat_id, "Выбери действие кнопками ниже:", main_kb(True))


def main():
    if not config.BOT_TOKEN:
        print("Не указан BOT_TOKEN в .env")
        return

    try:
        tg_request("deleteMyCommands")
    except Exception:
        pass

    print("Бот запущен...")
    offset = 0
    while True:
        try:
            res = tg_request("getUpdates", {"offset": offset, "timeout": 20})
            for upd in res.get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message")
                if msg and "text" in msg:
                    handle_message(msg["chat"]["id"], msg["text"])
        except Exception as e:
            print("Ошибка Telegram API:", e)
            time.sleep(3)


if __name__ == "__main__":
    main()