import html
import json
import re
import urllib.parse
import urllib.request

USD_PLANS = [
    ("Telegram Premium", "На 1 месяц", 3.99),
    ("Telegram Premium", "Выгодный (12 мес)", 28.99),
    ("Spotify", "Individual", 4.99),
    ("Spotify", "Family (до 6 чел)", 7.99),
    ("YouTube Premium", "Индивидуальный", 5.99),
    ("YouTube Premium", "Семейный", 9.99),
    ("iCloud+", "50 ГБ", 1.49),
    ("iCloud+", "200 ГБ", 3.99),
    ("Faceit", "Plus", 6.99),
    ("Faceit", "Premium", 10.99),ирнт
]

EXTRA_SERVICES = {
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
        print("Не удалось получить курс USD:", e)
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
        matches = re.findall(r"(\d[\d\s]{2,6})\s*(?:₸|тенге|тг)", clean_text, flags=re.IGNORECASE)

        found = []
        for m in matches:
            digits = re.sub(r"\s+", "", m)
            if digits.isdigit():
                val = int(digits)
                if min_price <= val <= max_price:
                    found.append(val)

        if found:
            return max(set(found), key=found.count)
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
    for name, price in EXTRA_SERVICES.items():
        if name in text:
            return price
    return None
