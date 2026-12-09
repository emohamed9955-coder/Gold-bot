import datetime
import json
import os
import statistics
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

TELEGRAM_TOKEN = "".join(os.environ["TELEGRAM_TOKEN"].split())
MY_CHAT_ID = "".join(os.environ["MY_CHAT_ID"].split())
ACCOUNT_BALANCE = 1000
RISK_PCT = 1.0

def fetch_spot_gold():
    try:
        req = urllib.request.Request("https://api.gold-api.com/price/XAU", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            return float(json.loads(resp.read().decode("utf-8"))["price"])
    except Exception:
        try:
            req = urllib.request.Request("https://data-asg.goldprice.org/dbXRates/USD", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                return float(json.loads(resp.read().decode("utf-8"))["items"][0]["xauPrice"])
        except Exception:
            return None

def fetch_gold_ohlc(interval="1m", range_str="1d"):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/GC=F?range={range_str}&interval={interval}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    q = data["chart"]["result"][0]["indicators"]["quote"][0]
    cleaned = [(o, h, l, c) for o, h, l, c in zip(q["open"], q["high"], q["low"], q["close"]) if None not in (o, h, l, c)]
    return [x[0] for x in cleaned], [x[1] for x in cleaned], [x[2] for x in cleaned], [x[3] for x in cleaned]

def get_egypt_session():
    egypt_tz = datetime.timezone(datetime.timedelta(hours=2))
    now = datetime.datetime.now(egypt_tz)
    h = now.hour
    if 15 <= h < 19:
        return now.strftime("%H:%M"), "تداخل لندن + نيويورك ✅"
    elif 10 <= h < 15:
        return now.strftime("%H:%M"), "جلسة لندن ✅"
    elif 19 <= h < 23:
        return now.strftime("%H:%M"), "نهاية نيويورك ⚠️"
    return now.strftime("%H:%M"), "آسيا / خارج الذروة ❌"

def get_news_note():
    rss_url = "https://news.google.com/rss/search?q=gold+price+OR+Federal+Reserve+OR+CPI+XAUUSD&hl=en-US&gl=US&ceid=US:en"
    keywords = ["fed", "fomc", "rate", "cpi", "inflation", "nfp", "payroll", "powell"]
    try:
        req = urllib.request.Request(rss_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            root = ET.fromstring(resp.read())
        titles = [item.find("title").text for item in root.findall(".//item")[:2]]
        has_risk = any(any(k in t.lower() for k in keywords) for t in titles)
        return "⚠️ تنبيه: أخبار فائدة/تضخم في العناوين (تداول بحذر)" if has_risk else "✅ العناوين هادئة نسبياً"
    except Exception:
        return "⚠️ تعذر فحص الأخبار"

def calc_ema(prices, period):
    k = 2 / (period + 1)
    ema = prices[0]
    for p in prices[1:]:
        ema = (p * k) + (ema * (1 - k))
    return ema

def calc_rsi(prices, period=14):
    diffs = [prices[i] - prices[i - 1] for i in range(-period, 0)]
    avg_gain = sum(d for d in diffs if d > 0) / period
    avg_loss = sum(abs(d) for d in diffs if d < 0) / period
    if avg_loss == 0:
        return 95.0
    return round(100 - (100 / (1 + (avg_gain / avg_loss))), 1)

def detect_candle_pattern(opens, highs, lows, closes):
    o1, c1 = opens[-2], closes[-2]
    o2, h2, l2, c2 = opens[-1], highs[-1], lows[-1], closes[-1]
    body2 = max(abs(c2 - o2), 0.01)
    upper_wick = h2 - max(o2, c2)
    lower_wick = min(o2, c2) - l2
    if c1 < o1 and c2 > o2 and o2 <= c1 and c2 >= o1:
        return "BULLISH", "ابتلاع شرائي 🕯️"
    if lower_wick >= (2 * body2) and upper_wick <= body2 and c2 >= o2:
        return "BULLISH", "مطرقة / بن بار صاعد 🔨"
    if c1 > o1 and c2 < o2 and o2 >= c1 and c2 <= o1:
        return "BEARISH", "ابتلاع بيعي 🕯️"
    if upper_wick >= (2 * body2) and lower_wick <= body2 and c2 <= o2:
        return "BEARISH", "شهاب / بن بار هابط ☄️"
    return "NONE", "لا يوجد نموذج شمعة واضح"

def run_once():
    _, h5, l5, c5 = fetch_gold_ohlc("5m", "2d")
    c5, h5, l5 = c5[:-1], h5[:-1], l5[:-1]
    m5_ema9 = calc_ema(c5[-30:], 9)
    m5_ema21 = calc_ema(c5[-50:], 21)
    m5_rsi = calc_rsi(c5, 14)
    m5_trend = "UP" if m5_ema9 > m5_ema21 else "DOWN"
    support_5m = min(l5[-20:])
    resistance_5m = max(h5[-20:])

    o1, h1, l1, c1 = fetch_gold_ohlc("1m", "1d")
    o1, h1, l1, c1 = o1[:-1], h1[:-1], l1[:-1], c1[:-1]
    fut_price = c1[-1]
    m1_ema9 = calc_ema(c1[-30:], 9)
    m1_ema21 = calc_ema(c1[-50:], 21)
    m1_rsi = calc_rsi(c1, 14)
    atr1 = statistics.mean([h1[i] - l1[i] for i in range(-14, 0)])
    candle_dir, candle_name = detect_candle_pattern(o1, h1, l1, c1)

    # ضبط السعر ومستويات الدخول على السعر الفوري الحقيقي (XAU/USD)
    spot = fetch_spot_gold()
    offset = (fut_price - spot) if spot else 0.0
    price = spot if spot else fut_price
    price_label = "السعر الفوري (XAU/USD)" if spot else "السعر الآجل (GC=F)"

    stop_dist = max(atr1 * 2.0, 1.0)
    max_risk_usd = ACCOUNT_BALANCE * (RISK_PCT / 100)
    ounces = max_risk_usd / stop_dist
    lots = ounces / 100
    time_str, session_name = get_egypt_session()
    news_note = get_news_note()

    buy_zone = f"{support_5m - offset:.2f} – {min(m5_ema9, m5_ema21) - offset:.2f}"
    sell_zone = f"{max(m5_ema9, m5_ema21) - offset:.2f} – {resistance_5m - offset:.2f}"

    if m5_trend == "UP" and m1_ema9 > m1_ema21 and m1_rsi < 68 and (candle_dir == "BULLISH" or fut_price > m1_ema9):
        sl, tp = price - stop_dist, price + (stop_dist * 2.0)
        signal = (
            f"🟢 إشارة شراء (توافق 5m + 1m)\n"
            f"الدخول: {price:.2f} | SL: {sl:.2f} | TP: {tp:.2f}\n"
            f"🛡️ الحجم الآمن ({RISK_PCT}%): {ounces:.2f} أونصة ({lots:.3f} لوت)"
        )
    elif m5_trend == "DOWN" and m1_ema9 < m1_ema21 and m1_rsi > 32 and (candle_dir == "BEARISH" or fut_price < m1_ema9):
        sl, tp = price + stop_dist, price - (stop_dist * 2.0)
        signal = (
            f"🔴 إشارة بيع (توافق 5m + 1m)\n"
            f"الدخول: {price:.2f} | SL: {sl:.2f} | TP: {tp:.2f}\n"
            f"🛡️ الحجم الآمن ({RISK_PCT}%): {ounces:.2f} أونصة ({lots:.3f} لوت)"
        )
    else:
        signal = "⏳ انتظار: السعر بين المناطق ولم يتأكد التقاطع على الفريمين"

    msg = (
        f"⚡ تقرير الذهب الفوري ({time_str} مصر | 5m + 1m)\n"
        f"{price_label}: {price:.2f} | ATR(1m): {atr1:.2f}\n"
        f"فريم 5m: {m5_trend} (RSI: {m5_rsi}) | فريم 1m: {candle_name} (RSI: {m1_rsi})\n"
        f"الجلسة: {session_name}\n"
        f"{news_note}\n\n"
        f"📍 منطقة الشراء: {buy_zone}\n"
        f"📍 منطقة البيع: {sell_zone}\n\n"
        f"{signal}"
    )

    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = urllib.parse.urlencode({"chat_id": MY_CHAT_ID, "text": msg}).encode("utf-8")
    urllib.request.urlopen(urllib.request.Request(url, data=payload), timeout=10)

if __name__ == "__main__":
    run_once()
