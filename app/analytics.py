from functools import reduce


def calculate_stats(subs):
    if not subs:
        return {
            "monthly_total": 0,
            "yearly_total": 0,
            "urgent_count": 0,
            "hiked_count": 0
        }

    monthly_prices = list(map(lambda s: s["user_price"] / s["months"], subs))
    monthly_total = reduce(lambda acc, x: acc + x, monthly_prices, 0.0)

    urgent = list(filter(lambda s: s["days_left"] <= 3, subs))
    hiked = list(filter(lambda s: s["price_hiked"], subs))

    return {
        "monthly_total": round(monthly_total, 2),
        "yearly_total": round(monthly_total * 12, 2),
        "urgent_count": len(urgent),
        "hiked_count": len(hiked)
    }
