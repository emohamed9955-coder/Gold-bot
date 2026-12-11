import os
import json
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

TELEGRAM_TOKEN = "".join(os.environ.get("TELEGRAM_TOKEN", "").split())
MY_CHAT_ID = "".join(os.environ.get("MY_CHAT_ID", "").split())

def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))

def fetch_spot_gold():
    try:
        data = fetch_json("https://api.gold-api.com/price/XAU")
        if "price" in data and data["price"]:
            return float(data["price"])
    except Exception:
        pass
    try:
        data = fetch_json("https://data-asg.goldprice.org/dbXRates/USD")
        items = data.get("items", [])
        if items and "xauPrice" in items[0]:
            return float(items[0]["xauPrice"])
    except Exception:
        pass
    return None

def fetch_gold_ohlc(range_str="1d", interval="5m"):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/GC=F?range={range_str}&interval={interval}"
    data = fetch_json(url)
    result = data["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    opens = quote.get("open", [])
    highs = quote.get("high", [])
    lows = quote.get("low", [])
    closes = quote.get("close", [])
    vols = quote.get("volume", [])
    candles = []
    for i in range(len(closes)):
        if opens[i] is not None and highs[i] is not None and lows[i] is not None and closes[i] is not None:
            v = vols[i] if i < len(vols) and vols[i] is not None else 0
            candles.append({"o": float(opens[i]), "h": float(highs[i]), "l": float(lows[i]), "c": float(closes[i]), "v": float(v)})
    return candles

def calc_ema(values, period):
    if len(values) < period:
        return sum(values) / len(values)
    k = 2 / (period + 1)
    ema = sum(values[:period]) / period
    for v in values[period:]:
        ema = (v * k) + (ema * (1 - k))
    return ema

def calc_rsi(closes, period=7):
    if len(closes) <= period:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))

def calc_atr(candles, period=14):
    if len(candles) < 2:
        return 2.0
    trs = []
    for i in range(1, len(candles)):
        h, l, prev_c = candles[i]["h"], candles[i]["l"], candles[i - 1]["c"]
        trs.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    recent = trs[-period:]
    return sum(recent) / len(recent)

def calc_vwap(candles):
    total_pv = 0.0
    total_v = 0.0
    typical_prices = []
    for c in candles:
        tp = (c["h"] + c["l"] + c["c"]) / 3.0
        typical_prices.append(tp)
        if c["v"] > 0:
            total_pv += tp * c["v"]
            total_v += c["v"]
    if total_v > 0:
        return total_pv / total_v
    return sum(typical_prices) / len(typical_prices)

def analyze_timeframe(candles, offset=0.0):
    closes = [c["c"] - offset for c in candles]
    ema9 = calc_ema(closes, 9)
    ema21 = calc_ema(closes, 21)
    rsi7 = calc_rsi(closes, 7)
    if ema9 > ema21 and rsi7 >= 45:
        return "BUY", "🟢 صاعد", ema9, ema21, rsi7
    elif ema9 < ema21 and rsi7 <= 55:
        return "SELL", "🔴 هابط", ema9, ema21, rsi7
    return "NEUTRAL", "🟡 عرضي", ema9, ema21, rsi7

def check_news_alert():
    try:
        url = "https://news.google.com/rss/search?q=gold+price+OR+Federal+Reserve+OR+CPI+XAUUSD&hl=en-US&gl=US&ceid=US:en"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        keywords = ["fed", "powell", "cpi", "inflation", "interest rate", "payroll", "nfp"]
        for item in root.findall("./channel/item")[:5]:
            raw_title = item.findtext("title") or ""
            title = raw_title.lower()
            for kw in keywords:
                if kw in title:
                    return f"⚠️ تنبيه أخبار مهمة: {raw_title}"
    except Exception:
        pass
    return "✅ لا توجد أخبار عاجلة حالياً"

def get_egypt_session():
    egypt_now = datetime.now(timezone(timedelta(hours=2)))
    h = egypt_now.hour
    time_str = egypt_now.strftime("%I:%M %p")
    if 15 <= h < 19:
        return time_str, "🔥 ذروة السيولة (لندن + نيويورك)"
    elif 10 <= h < 15:
        return time_str, "🟢 جلسة لندن (حركة جيدة)"
    elif 19 <= h < 23:
        return time_str, "🟡 جلسة نيويورك المتأخرة"
    return time_str, "🔴 جلسة آسيا (سيولة ضعيفة - يفضل الانتظار)"

def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = json.dumps({"chat_id": MY_CHAT_ID, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8")

def run_bot():
    c1h = fetch_gold_ohlc("10d", "1h")
    c15 = fetch_gold_ohlc("5d", "15m")
    c5 = fetch_gold_ohlc("2d", "5m")
    c_daily = fetch_gold_ohlc("5d", "1d")
    
    if len(c1h) < 22 or len(c15) < 22 or len(c5) < 25 or len(c_daily) < 2:
        send_telegram("⚠️ البيانات غير كافية للتحليل حالياً.")
        return

    fut_price = c5[-1]["c"]
    spot_price = fetch_spot_gold()
    if spot_price:
        offset = fut_price - spot_price
        price = spot_price
        price_note = "سعر فوري لحظي (Spot)"
    else:
        offset = 0.0
        price = fut_price
        price_note = "سعر العقود الآجلة (GC=F)"

    dir_1h, lbl_1h, _, _, rsi_1h = analyze_timeframe(c1h, offset)
    dir_15m, lbl_15m, _, _, rsi_15m = analyze_timeframe(c15, offset)
    dir_5m_base, lbl_5m, ema9, ema21, rsi7 = analyze_timeframe(c5, offset)

    vwap = calc_vwap(c5) - offset
    atr = calc_atr(c5, 14)

    dir_5m = "NEUTRAL"
    if dir_5m_base == "BUY" and price > vwap and rsi7 <= 72:
        dir_5m = "BUY"
    elif dir_5m_base == "SELL" and price < vwap and rsi7 >= 28:
        dir_5m = "SELL"

    # حساب فيبوناتشي على شمعة اليوم السابق فقط
    prev_day = c_daily[-2]
    day_high = prev_day["h"] - offset
    day_low = prev_day["l"] - offset
    day_mid = (day_high + day_low) / 2.0
    diff = day_high - day_low

    fib382 = day_high - (diff * 0.382)
    fib500 = day_high - (diff * 0.500)
    fib618 = day_high - (diff * 0.618)

    # حساب مناطق الدخول والخروج بناءً على الفريمات اليومي و15 دقيقة
    res_15m = max(c["h"] for c in c15[-16:]) - offset
    sup_15m = min(c["l"] for c in c15[-16:]) - offset

    if dir_1h == "BUY" and dir_15m == "BUY":
        entry_guide = (
            f"🟢 خطة الدخول (التجاه العام صاعد):\n"
            f"• منطقة الارتداد المثالية: بين فيبوناتشي 50% (${fib500:,.2f}) و 61.8% (${fib618:,.2f})\n"
            f"• اختراق الشراء: انتظر إغلاق شمعة 15m أو 1h فوق مقاومة ${res_15m:,.2f}"
        )
    elif dir_1h == "SELL" and dir_15m == "SELL":
        entry_guide = (
            f"🔴 خطة الدخول (التجاه العام هابط):\n"
            f"• منطقة الارتداد المثالية: بين فيبوناتشي 50% (${fib500:,.2f}) و 61.8% (${fib618:,.2f})\n"
            f"• كسر البيع: انتظر إغلاق شمعة 15m أو 1h تحت دعم ${sup_15m:,.2f}"
        )
    else:
        entry_guide = (
            f"🟡 خطة الدخول (حركة عرضية بين الفريمات):\n"
            f"• التزم بمناطق فيبوناتشي: الشراء عند الدعم (${fib618:,.2f})، والبيع عند المقاومة (${fib382:,.2f})"
        )

    sl_dist = max(atr * 1.5, 2.0)
    if dir_1h == "BUY" and dir_15m == "BUY" and dir_5m == "BUY":
        signal = "🟢 إشارة دخول شراء (BUY على فريم 5m)"
        sl = price - sl_dist
        tp1 = price + (sl_dist * 1.5)
        tp2 = price + (sl_dist * 2.5)
        levels_txt = f"🛑 وقف الخسارة (SL): ${sl:,.2f}\n🎯 الهدف الأول (TP1): ${tp1:,.2f}\n🚀 الهدف الثاني (TP2): ${tp2:,.2f}"
    elif dir_1h == "SELL" and dir_15m == "SELL" and dir_5m == "SELL":
        signal = "🔴 إشارة دخول بيع (SELL على فريم 5m)"
        sl = price + sl_dist
        tp1 = price - (sl_dist * 1.5)
        tp2 = price - (sl_dist * 2.5)
        levels_txt = f"🛑 وقف الخسارة (SL): ${sl:,.2f}\n🎯 الهدف الأول (TP1): ${tp1:,.2f}\n🚀 الهدف الثاني (TP2): ${tp2:,.2f}"
    else:
        signal = "🟡 انتظار (WAIT) - الفريمات لم تتطابق بعد"
        levels_txt = "⏳ راقب إغلاق الشمعة القادمة عند مناطق الفيبوناتشي المحددة."

    time_str, session_txt = get_egypt_session()
    news_txt = check_news_alert()

    msg = (
        f"🪙 تحليل الذهب المتوافق (XAU/USD) | {time_str}\n"
        f"💰 السعر الحالي: ${price:,.2f} ({price_note})\n"
        f"📢 القرار: {signal}\n\n"
        f"🔭 تأكيد الفريمات:\n"
        f"• فريم الساعة (1H): {lbl_1h} (RSI: {rsi_1h:.0f})\n"
        f"• فريم 15 دقيقة (15m): {lbl_15m} (RSI: {rsi_15m:.0f})\n"
        f"• فريم 5 دقائق (5m): {lbl_5m} | VWAP: ${vwap:,.2f}\n\n"
        f"📐 فيبوناتشي اليوم السابق (Daily High-Low):\n"
        f"• القمة السابقة: ${day_high:,.2f} | القاع السابق: ${day_low:,.2f}\n"
        f"• المنتصف (0.50): ${day_mid:,.2f}\n"
        f"• 38.2%: ${fib382:,.2f} | 50%: ${fib500:,.2f} | 61.8%: ${fib618:,.2f}\n\n"
        f"{entry_guide}\n\n"
        f"{levels_txt}\n\n"
        f"🕒 الجلسة: {session_txt}\n"
        f"{news_txt}\n"
        f"⚠️ للحساب التجريبي (Demo) فقط - إدارة رأس المال 1%."
    )
    send_telegram(msg)

if __name__ == "__main__":
    run_bot()
    
