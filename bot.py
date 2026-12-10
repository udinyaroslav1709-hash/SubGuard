import json
import time
import urllib.request
from app import analytics, config, database as db


def tg_request(method, payload=None):
    url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/{method}"
    data = json.dumps(payload).encode("utf-8") if payload else None
    headers = {"Content-Type": "application/json"} if payload else {}
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send_message(chat_id, text, with_button=False):
    payload = {"chat_id": chat_id, "text": text}
    if with_button and config.WEBAPP_URL.startswith("https://"):
        payload["reply_markup"] = {
            "inline_keyboard": [
                [{"text": "Открыть SubGuard", "web_app": {"url": config.WEBAPP_URL}}]
            ]
        }
    tg_request("sendMessage", payload)


def handle_message(chat_id, text):
    cmd = text.strip().split()[0].lower()

    if cmd == "/start":
        msg = (
            "SubGuard — учёт подписок.\n\n"
            "/subs — все подписки\n"
            "/urgent — срочные (<= 3 дней)\n"
            "/stats — статистика"
        )
        send_message(chat_id, msg, with_button=True)
        return

    try:
        _, subs = db.get_all_data()
    except Exception as e:
        send_message(chat_id, f"Ошибка сервера БД: {e}")
        return

    if cmd == "/subs":
        if not subs:
            send_message(chat_id, "Подписок пока нет.", with_button=True)
            return
        lines = [
            f"- {s['service_name']} ({s['plan_name']}): {s['user_price']} тг, через {s['days_left']} дн."
            for s in subs
        ]
        send_message(chat_id, "\n".join(lines), with_button=True)

    elif cmd == "/urgent":
        urgent = [s for s in subs if s["days_left"] <= 3]
        if not urgent:
            send_message(chat_id, "Срочных оплат в ближайшие 3 дня нет.")
            return
        lines = [
            f"- {s['service_name']}: {s['user_price']} тг ({s['next_payment']})"
            for s in urgent
        ]
        send_message(chat_id, "\n".join(lines), with_button=True)

    elif cmd == "/stats":
        stats = analytics.calculate_stats(subs)
        msg = (
            f"В месяц: {stats['monthly_total']} тг\n"
            f"В год: {stats['yearly_total']} тг\n"
            f"Срочных: {stats['urgent_count']}\n"
            f"Подорожали: {stats['hiked_count']}"
        )
        send_message(chat_id, msg, with_button=True)

    else:
        send_message(chat_id, "Неизвестная команда. Нажми /start")


def main():
    if config.BOT_TOKEN == "ВСТАВЬ_ТОКЕН_БОТА":
        print("Укажи BOT_TOKEN в .env или в app/config.py")
        return

    print("Бот запущен...")
    offset = 0
    while True:
        try:
            res = tg_request("getUpdates", {"offset": offset, "timeout": 20})
            for update in res.get("result", []):
                offset = update["update_id"] + 1
                msg = update.get("message")
                if msg and "text" in msg:
                    handle_message(msg["chat"]["id"], msg["text"])
        except Exception as e:
            print("Ошибка Telegram API:", e)
            time.sleep(3)


if __name__ == "__main__":
    main()
