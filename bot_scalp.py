import os
import json
import urllib.request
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

def calc_rsi(closes, period=14):
    if len(closes) <= period:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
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

def calc_vwap(candles, lookback=48):
    recent = candles[-lookback:] if len(candles) >= lookback else candles
    total_pv, total_v, tps = 0.0, 0.0, []
    for c in recent:
        tp = (c["h"] + c["l"] + c["c"]) / 3.0
        tps.append(tp)
        if c["v"] > 0:
            total_pv += tp * c["v"]
            total_v += c["v"]
    return (total_pv / total_v) if total_v > 0 else (sum(tps) / len(tps))

def calc_fib_levels(high, low):
    diff = high - low
    if diff <= 0:
        return high, high, high
    return high - (diff * 0.382), high - (diff * 0.500), high - (diff * 0.618)

def analyze_timeframe(candles, offset=0.0):
    closes = [c["c"] - offset for c in candles]
    ema9 = calc_ema(closes, 9)
    ema21 = calc_ema(closes, 21)
    rsi = calc_rsi(closes, 14)
    if ema9 > ema21 and rsi >= 45:
        return "BUY", "🟢 صاعد", rsi
    elif ema9 < ema21 and rsi <= 55:
        return "SELL", "🔴 هابط", rsi
    return "NEUTRAL", "🟡 عرضي", rsi

def check_5m_close_trigger(c5, zone_low, zone_high, vwap, offset=0.0):
    if len(c5) < 3:
        return "NEUTRAL", "بيانات غير كافية"
    prev = c5[-2]
    curr = c5[-1]
    c_open = curr["o"] - offset
    c_close = curr["c"] - offset
    c_low = curr["l"] - offset
    c_high = curr["h"] - offset
    p_open = prev["o"] - offset
    p_close = prev["c"] - offset

    touched_buy_zone = (c_low <= zone_high + 1.5 and c_low >= zone_low - 2.5) or (c_low <= vwap + 1.5 and c_close > vwap)
    if c_close > c_open and (touched_buy_zone or (c_close >= p_open and p_close < p_open)):
        return "BUY", f"🟢 إغلاق شمعة 5m زرقاء صاعدة (${c_close:,.2f})"

    touched_sell_zone = (c_high >= zone_low - 1.5 and c_high <= zone_high + 2.5) or (c_high >= vwap - 1.5 and c_close < vwap)
    if c_close < c_open and (touched_sell_zone or (c_close <= p_open and p_close > p_open)):
        return "SELL", f"🔴 إغلاق شمعة 5m حمراء هابطة (${c_close:,.2f})"

    return "NEUTRAL", "⏳ ننتظر إغلاق شمعة 5m مؤكدة"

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
    return time_str, "🔴 جلسة آسيا (سيولة ضعيفة - التزم بـ 0.01 لوت)"

def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = json.dumps({"chat_id": MY_CHAT_ID, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8")

def run_bot():
    c1h = fetch_gold_ohlc("1mo", "1h")
    c15 = fetch_gold_ohlc("5d", "15m")
    c5 = fetch_gold_ohlc("5d", "5m")
    if len(c1h) < 22 or len(c15) < 22 or len(c5) < 25:
        send_telegram("⚠️ البيانات غير كافية للتحليل حالياً.")
        return

    fut_price = c5[-1]["c"]
    spot_price = fetch_spot_gold()
    offset = (fut_price - spot_price) if spot_price else 0.0
    price = spot_price if spot_price else fut_price

    dir_1h, lbl_1h, rsi_1h = analyze_timeframe(c1h, offset)
    dir_15m, lbl_15m, rsi_15m = analyze_timeframe(c15, offset)
    dir_5m, lbl_5m, rsi_5m = analyze_timeframe(c5, offset)

    vwap = calc_vwap(c5, 48) - offset
    atr = calc_atr(c5, 14)

    wave_high = max(c["h"] for c in c15[-32:]) - offset
    wave_low = min(c["l"] for c in c15[-32:]) - offset
    fib382, fib500, fib618 = calc_fib_levels(wave_high, wave_low)
    zone_low = min(fib500, fib618)
    zone_high = max(fib500, fib618)

    candle_dir, candle_txt = check_5m_close_trigger(c5, zone_low, zone_high, vwap, offset)
    sl_dist = max(atr * 1.3, 2.5)

    if dir_15m == "BUY" and dir_5m == "BUY" and candle_dir == "BUY" and price > vwap:
        tag = "🔥 متوافقة مع الساعة (1H)" if dir_1h == "BUY" else "⚡ ارتداد سكالبينج (عكس 1H - أمّن بدري)"
        signal = f"🟢 دخول شراء (BUY) | {tag}"
        sl = min(zone_low - 1.5, price - sl_dist)
        tp1 = price + max((price - sl) * 1.2, 4.0)
        tp2 = price + max((price - sl) * 2.0, 7.0)
        levels_txt = f"🛑 وقف الخسارة (SL): ${sl:,.2f}\n🎯 الهدف الأول (TP1): ${tp1:,.2f}\n🚀 الهدف الثاني (TP2): ${tp2:,.2f}"
    elif dir_15m == "SELL" and dir_5m == "SELL" and candle_dir == "SELL" and price < vwap:
        tag = "🔥 متوافقة مع الساعة (1H)" if dir_1h == "SELL" else "⚡ ارتداد سكالبينج (عكس 1H - أمّن بدري)"
        signal = f"🔴 دخول بيع (SELL) | {tag}"
        sl = max(zone_high + 1.5, price + sl_dist)
        tp1 = price - max((sl - price) * 1.2, 4.0)
        tp2 = price - max((sl - price) * 2.0, 7.0)
        levels_txt = f"🛑 وقف الخسارة (SL): ${sl:,.2f}\n🎯 الهدف الأول (TP1): ${tp1:,.2f}\n🚀 الهدف الثاني (TP2): ${tp2:,.2f}"
    else:
        signal = "🟡 انتظار (WAIT) - راقب الصندوق وإغلاق شمعة 5m"
        levels_txt = (
            f"📦 صندوق الارتداد (فيبوناتشي + VWAP):\n"
            f"• المنطقة: ${zone_low:,.2f} - ${zone_high:,.2f} | VWAP: ${vwap:,.2f}\n"
            f"• شراء: لو شمعة 5m قفلت زرقاء جوه/فوق الصندوق\n"
            f"• بيع: لو شمعة 5m قفلت حمراء تحت ${zone_low:,.2f}"
        )

    time_str, session_txt = get_egypt_session()
    msg = (
        f"⚡ بوت السكالبينج (صندوق الارتداد) | {time_str}\n"
        f"💰 السعر الفوري: ${price:,.2f}\n"
        f"📢 القرار: {signal}\n\n"
        f"🔭 الفريمات:\n"
        f"• 1H: {lbl_1h} ({rsi_1h:.0f}) | 15m: {lbl_15m} ({rsi_15m:.0f}) | 5m: {lbl_5m} ({rsi_5m:.0f})\n"
        f"• VWAP: ${vwap:,.2f}\n"
        f"• شمعة 5m: {candle_txt}\n\n"
        f"📐 الصندوق الذهبي (50% - 61.8%):\n"
        f"• ${zone_low:,.2f} إلى ${zone_high:,.2f}\n\n"
        f"{levels_txt}\n\n"
        f"🕒 {session_txt}\n"
        f"⚠️ تذكير: التزم بلوت 0.01 فقط على التجريبي (Demo)."
    )
    send_telegram(msg)

if __name__ == "__main__":
    run_bot()
  
