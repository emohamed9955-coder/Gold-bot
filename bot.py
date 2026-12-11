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
    return None

def fetch_gold_ohlc(range_str="5d", interval="5m"):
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

def calc_macd(closes, fast=12, slow=26, signal=9):
    if len(closes) < slow:
        return 0, 0, 0
    fast_ema = [calc_ema(closes[:i], fast) if i >= fast else closes[i-1] for i in range(1, len(closes)+1)]
    slow_ema = [calc_ema(closes[:i], slow) if i >= slow else closes[i-1] for i in range(1, len(closes)+1)]
    macd_line = [f - s for f, s in zip(fast_ema, slow_ema)]
    signal_line = [calc_ema(macd_line[:i], signal) if i >= signal else macd_line[i-1] for i in range(1, len(macd_line)+1)]
    histogram = [m - s for m, s in zip(macd_line, signal_line)]
    return macd_line[-1], signal_line[-1], histogram[-1]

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
    total_pv, total_v = 0.0, 0.0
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
            root = ET.fromstring(resp.read())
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
    c1h = fetch_gold_ohlc("5d", "1h")
    c15 = fetch_gold_ohlc("2d", "15m")
    c5 = fetch_gold_ohlc("2d", "5m")
    c_daily = fetch_gold_ohlc("7d", "1d")
    
    if len(c1h) < 22 or len(c15) < 22 or len(c5) < 25 or len(c_daily) < 2:
        send_telegram("⚠️ البيانات غير كافية للتحليل حالياً.")
        return

    fut_price = c5[-1]["c"]
    spot_price = fetch_spot_gold()
    offset = (fut_price - spot_price) if spot_price else 0.0
    price = spot_price if spot_price else fut_price
    price_note = "سعر فوري لحظي (Spot)" if spot_price else "سعر العقود الآجلة (GC=F)"

    dir_1h, lbl_1h, _, _, _ = analyze_timeframe(c1h, offset)
    dir_15m, lbl_15m, _, _, _ = analyze_timeframe(c15, offset)
    _, lbl_5m, ema9_5m, ema21_5m, rsi7_5m = analyze_timeframe(c5, offset)

    vwap = calc_vwap(c5) - offset
    atr = calc_atr(c5, 14)
    closes_5m = [c["c"] - offset for c in c5]
    macd_line, signal_line, macd_hist = calc_macd(closes_5m)

    prev_day = c_daily[-2]
    day_high = prev_day["h"] - offset
    day_low = prev_day["l"] - offset
    mid_50 = (day_high + day_low) / 2.0

    curr_c5 = c5[-1]
    prev_c5 = c5[-2]
    curr_low = curr_c5["l"] - offset
    curr_high = curr_c5["h"] - offset
    prev_low = prev_c5["l"] - offset
    prev_high = prev_c5["h"] - offset

    sweep_signal = "لا يوجد سحب سيولة"
    sweep_type = None

    if prev_high < mid_50 and curr_high > mid_50 and price < mid_50:
        sweep_signal = f"⚡ سحب سيولة بيعي (كسر القمة والعودة أسفل خط المنتصف {mid_50:,.2f})"
        sweep_type = "SELL"
    elif prev_low > mid_50 and curr_low < mid_50 and price > mid_50:
        sweep_signal = f"⚡ سحب سيولة شرائي (كسر القاع والعودة أعلى خط المنتصف {mid_50:,.2f})"
        sweep_type = "BUY"

    sl_dist = max(atr * 1.5, 2.0)
    
    if sweep_type == "BUY" and dir_1h == "BUY" and dir_15m == "BUY" and macd_hist > 0:
        signal = "🟢 إشارة شراء مؤكدة (دعم الماكد + سحب السيولة)"
        tp1 = price + (sl_dist * 1.5)
        tp2 = price + (sl_dist * 2.5)
        levels_txt = f"🛑 SL: ${price - sl_dist:,.2f}\n🎯 TP1: ${tp1:,.2f}\n🚀 TP2: ${tp2:,.2f}"
    elif sweep_type == "SELL" and dir_1h == "SELL" and dir_15m == "SELL" and macd_hist < 0:
        signal = "🔴 إشارة بيع مؤكدة (دعم الماكد + سحب السيولة)"
        tp1 = price - (sl_dist * 1.5)
        tp2 = price - (sl_dist * 2.5)
        levels_txt = f"🛑 SL: ${price + sl_dist:,.2f}\n🎯 TP1: ${tp1:,.2f}\n🚀 TP2: ${tp2:,.2f}"
    else:
        signal = "🟡 انتظار (WAIT) - ننتظر تطابق زخم الماكد مع السعر"
        levels_txt = "⏳ راقب إغلاق الشمعة القادمة لتمام الإشارة."

    time_str, session_txt = get_egypt_session()
    news_txt = check_news_alert()

    msg = (
        f"🪙 تحليل الذهب المتكامل (SMC + Fibo + MACD) | {time_str}\n"
        f"💰 السعر الحالي: ${price:,.2f} ({price_note})\n"
        f"📢 القرار: {signal}\n\n"
        f"📐 فيبوناتشي اليوم السابق:\n"
        f"• القمة: ${day_high:,.2f} \vert{} القاع: ${day_low:,.2f}\n"
        f"• خط المنتصف (50%): ${mid_50:,.2f}\n\n"
        f"🔍 حالة السيولة:\n{sweep_signal}\n\n"
        f"📊 الزخم (MACD Hist: {macd_hist:,.2f}):\n"
        f"• خط الماكد: {macd_line:,.2f} | خط الإشارة: {signal_line:,.2f}\n\n"
        f"🔭 الاتجاه العام (الفريمات):\n"
        f"• الـساعة (1H): {lbl_1h} | 15m: {lbl_15m}\n"
        f"• 5m: {lbl_5m} | VWAP: ${vwap:,.2f}\n\n"
        f"{levels_txt}\n\n"
        f"🕒 الجلسة: {session_txt}\n"
        f"{news_txt}\n"
        f"⚠️ للحساب التجريبي (Demo) فقط."
    )
    send_telegram(msg)

if __name__ == "__main__":
    run_bot()
    
