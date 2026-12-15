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
    total_pv = 0.0
    total_v = 0.0
    typical_prices = []
    for c in recent:
        tp = (c["h"] + c["l"] + c["c"]) / 3.0
        typical_prices.append(tp)
        if c["v"] > 0:
            total_pv += tp * c["v"]
            total_v += c["v"]
    if total_v > 0:
        return total_pv / total_v
    return sum(typical_prices) / len(typical_prices)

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
        return "BUY", "🟢 صاعد", ema9, ema21, rsi
    elif ema9 < ema21 and rsi <= 55:
        return "SELL", "🔴 هابط", ema9, ema21, rsi
    return "NEUTRAL", "🟡 عرضي", ema9, ema21, rsi

def detect_candle_pattern(candles):
    if len(candles) < 2:
        return "لا يوجد نموذج", "NEUTRAL"
    prev = candles[-2]
    curr = candles[-1]
    body = abs(curr["c"] - curr["o"])
    upper_wick = curr["h"] - max(curr["o"], curr["c"])
    lower_wick = min(curr["o"], curr["c"]) - curr["l"]
    if curr["c"] > curr["o"] and prev["c"] < prev["o"] and curr["c"] >= prev["o"] and curr["o"] <= prev["c"]:
        return "Bullish Engulfing (ابتلاع شرائي)", "BUY"
    if curr["c"] < curr["o"] and prev["c"] > prev["o"] and curr["c"] <= prev["o"] and curr["o"] >= prev["c"]:
        return "Bearish Engulfing (ابتلاع بيعي)", "SELL"
    if body > 0 and lower_wick >= (body * 2.0) and upper_wick <= (body * 0.5):
        return "Hammer (مطرقة صاعدة)", "BUY"
    if body > 0 and upper_wick >= (body * 2.0) and lower_wick <= (body * 0.5):
        return "Shooting Star (شهاب هابط)", "SELL"
    return "لا يوجد نموذج مؤكد", "NEUTRAL"

def detect_chart_patterns(candles, price, offset=0.0, atr=2.0):
    window = candles[-70:] if len(candles) >= 70 else candles
    swing_highs, swing_lows = [], []
    for i in range(2, len(window) - 2):
        h = window[i]["h"] - offset
        l = window[i]["l"] - offset
        if h >= (window[i-1]["h"] - offset) and h >= (window[i-2]["h"] - offset) and h > (window[i+1]["h"] - offset) and h > (window[i+2]["h"] - offset):
            swing_highs.append((i, h))
        if l <= (window[i-1]["l"] - offset) and l <= (window[i-2]["l"] - offset) and l < (window[i+1]["l"] - offset) and l < (window[i+2]["l"] - offset):
            swing_lows.append((i, l))

    bos_txt = "هيكل متوازن"
    bos_dir = "NEUTRAL"
    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        h1, h2 = swing_highs[-2][1], swing_highs[-1][1]
        l1, l2 = swing_lows[-2][1], swing_lows[-1][1]
        if h2 < h1 and price > h2:
            bos_txt = f"🟢 كسر هيكل صاعد (BOS) فوق ${h2:,.2f}"
            bos_dir = "BUY"
        elif l2 > l1 and price < l2:
            bos_txt = f"🔴 كسر هيكل هابط (BOS) تحت ${l2:,.2f}"
            bos_dir = "SELL"
        elif h2 > h1 and l2 > l1:
            bos_txt = f"📈 هيكل صاعد (HH/HL) | دعم: ${l2:,.2f}"
            bos_dir = "BUY"
        elif h2 < h1 and l2 < l1:
            bos_txt = f"📉 هيكل هابط (LH/LL) | مقاومة: ${h2:,.2f}"
            bos_dir = "SELL"

    tol = max(atr * 0.7, 1.5)
    pat_txt = "لا يوجد نموذج كلاسيكي مكتمل"
    pat_dir = "NEUTRAL"

    if len(swing_highs) >= 3:
        (i1, s1), (i2, head), (i3, s2) = swing_highs[-3], swing_highs[-2], swing_highs[-1]
        if head > s1 + tol and head > s2 + tol and abs(s1 - s2) <= tol * 1.5:
            neck = min((window[k]["l"] - offset) for k in range(i1, i3 + 1))
            if price < neck:
                pat_txt = f"🔴 رأس وكتفين + كسر خط العنق (${neck:,.2f})"
                pat_dir = "SELL"
            else:
                pat_txt = f"⚠️ رأس وكتفين قيد التكوّن (خط العنق: ${neck:,.2f})"

    if pat_dir == "NEUTRAL" and len(swing_lows) >= 3:
        (i1, s1), (i2, head), (i3, s2) = swing_lows[-3], swing_lows[-2], swing_lows[-1]
        if head < s1 - tol and head < s2 - tol and abs(s1 - s2) <= tol * 1.5:
            neck = max((window[k]["h"] - offset) for k in range(i1, i3 + 1))
            if price > neck:
                pat_txt = f"🟢 رأس وكتفين مقلوب + اختراق خط العنق (${neck:,.2f})"
                pat_dir = "BUY"
            else:
                pat_txt = f"⚠️ رأس وكتفين مقلوب قيد التكوّن (خط العنق: ${neck:,.2f})"

    if pat_dir == "NEUTRAL" and len(swing_highs) >= 2:
        i1, p1 = swing_highs[-2]
        i2, p2 = swing_highs[-1]
        if abs(p1 - p2) <= tol and i2 - i1 >= 4:
            neck = min((window[k]["l"] - offset) for k in range(i1, i2 + 1))
            if price < neck:
                pat_txt = f"🔴 قمة مزدوجة + كسر خط العنق (${neck:,.2f})"
                pat_dir = "SELL"
            else:
                pat_txt = f"⚠️ قمة مزدوجة قيد التكوّن (خط العنق: ${neck:,.2f})"

    if pat_dir == "NEUTRAL" and len(swing_lows) >= 2:
        i1, p1 = swing_lows[-2]
        i2, p2 = swing_lows[-1]
        if abs(p1 - p2) <= tol and i2 - i1 >= 4:
            neck = max((window[k]["h"] - offset) for k in range(i1, i2 + 1))
            if price > neck:
                pat_txt = f"🟢 قاع مزدوج + كسر خط العنق (${neck:,.2f})"
                pat_dir = "BUY"
            else:
                pat_txt = f"⚠️ قاع مزدوج قيد التكوّن (خط العنق: ${neck:,.2f})"

    if pat_dir == "NEUTRAL" and len(swing_highs) >= 2 and len(swing_lows) >= 2:
        h1, h2 = swing_highs[-2][1], swing_highs[-1][1]
        l1, l2 = swing_lows[-2][1], swing_lows[-1][1]
        if abs(h1 - h2) <= tol and l2 > l1 + tol:
            if price > max(h1, h2):
                pat_txt = f"🟢 مثلث صاعد + اختراق المقاومة (${max(h1, h2):,.2f})"
                pat_dir = "BUY"
            else:
                pat_txt = f"📐 مثلث صاعد (ننتظر إغلاق فوق ${max(h1, h2):,.2f})"
        elif abs(l1 - l2) <= tol and h2 < h1 - tol:
            if price < min(l1, l2):
                pat_txt = f"🔴 مثلث هابط + كسر الدعم (${min(l1, l2):,.2f})"
                pat_dir = "SELL"
            else:
                pat_txt = f"📐 مثلث هابط (ننتظر إغلاق تحت ${min(l1, l2):,.2f})"

    if pat_dir == "NEUTRAL" and len(window) >= 20:
        pole_move = (window[-10]["c"] - offset) - (window[-20]["c"] - offset)
        flag_high = max(c["h"] - offset for c in window[-10:-1])
        flag_low = min(c["l"] - offset for c in window[-10:-1])
        if pole_move > atr * 2.5 and (flag_high - flag_low) < pole_move * 0.6:
            if price > flag_high:
                pat_txt = f"🟢 علم صاعد (Bull Flag) + اختراق (${flag_high:,.2f})"
                pat_dir = "BUY"
            else:
                pat_txt = f"🚩 علم صاعد (اختراق شراء فوق ${flag_high:,.2f})"
        elif pole_move < -atr * 2.5 and (flag_high - flag_low) < abs(pole_move) * 0.6:
            if price < flag_low:
                pat_txt = f"🔴 علم هابط (Bear Flag) + كسر (${flag_low:,.2f})"
                pat_dir = "SELL"
            else:
                pat_txt = f"🚩 علم هابط (كسر بيع تحت ${flag_low:,.2f})"

    return bos_txt, bos_dir, pat_txt, pat_dir

def interpret_news_title(raw_title):
    t = raw_title.lower()
    if any(k in t for k in ["fed", "powell", "rate", "fomc"]):
        if any(k in t for k in ["cut", "lower", "dovish", "pause", "ease"]):
            return "الخبر: توقعات خفض الفائدة الأمريكية", "🟢 مفيد للذهب (يميل للشراء / الصعود)"
        if any(k in t for k in ["hike", "raise", "hawkish", "tight"]):
            return "الخبر: توقعات تشديد أو رفع الفائدة الأمريكية", "🔴 يضر الذهب (يميل للبيع / الهبوط)"
        return "الخبر: تصريحات أو ترقّب قرار الفيدرالي", "🟡 تذبذب قوي (انتظر استقرار السعر بعد الخبر)"
    if any(k in t for k in ["cpi", "inflation", "pce"]):
        if any(k in t for k in ["cool", "drop", "fall", "slow", "ease", "revive"]):
            return "الخبر: تباطؤ التضخم الأمريكي (CPI)", "🟢 مفيد للذهب (قد يدعم الشراء / الصعود)"
        if any(k in t for k in ["hot", "rise", "jump", "surge", "high"]):
            return "الخبر: ارتفاع التضخم الأمريكي (CPI)", "🔴 يضغط على الذهب (قد يدفع للبيع / الهبوط)"
        return "الخبر: ترقّب بيانات التضخم الأمريكية (CPI)", "🟡 تذبذب عنيف متوقع وقت صدور الخبر"
    if any(k in t for k in ["nfp", "payroll", "jobs", "unemployment"]):
        if any(k in t for k in ["weak", "miss", "slow", "fall", "rise"]):
            return "الخبر: ضعف بيانات الوظائف الأمريكية", "🟢 مفيد للذهب (يضعف الدولار ويدعم الشراء)"
        if any(k in t for k in ["strong", "beat", "surge", "gain"]):
            return "الخبر: قوة سوق العمل الأمريكي", "🔴 يضر الذهب (يقوّي الدولار ويدفع للبيع)"
        return "الخبر: بيانات سوق العمل الأمريكي (الوظائف)", "🟡 حركة سريعة متوقعة وقت الإعلان"
    if any(k in t for k in ["war", "geopolit", "safe haven", "crisis", "conflict", "tariff"]):
        return "الخبر: توترات جيوسياسية وطلب ملاذ آمن", "🟢 مفيد للذهب (يميل للشراء / الصعود)"
    if any(k in t for k in ["dollar", "usd", "yield"]):
        if any(k in t for k in ["rise", "gain", "strong", "jump", "rally"]):
            return "الخبر: صعود الدولار أو عوائد السندات", "🔴 يضر الذهب (يضغط للبيع / الهبوط)"
        if any(k in t for k in ["fall", "drop", "weak", "slip"]):
            return "الخبر: هبوط الدولار أو عوائد السندات", "🟢 مفيد للذهب (يدعم الشراء / الصعود)"
    return "الخبر: متابعة حركة الذهب العالمية", "🟡 تأثير متوسط (الاعتماد على التحليل الفني)"

def check_news_alert():
    try:
        url = "https://news.google.com/rss/search?q=gold+price+OR+Federal+Reserve+OR+CPI+XAUUSD&hl=en-US&gl=US&ceid=US:en"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        keywords = ["fed", "powell", "cpi", "inflation", "interest rate", "payroll", "nfp", "dollar", "yield", "war", "tariff"]
        for item in root.findall("./channel/item")[:5]:
            raw_title = item.findtext("title") or ""
            title = raw_title.lower()
            for kw in keywords:
                if kw in title:
                    ar_topic, impact = interpret_news_title(raw_title)
                    return f"📰 {ar_topic}\n• التأثير: {impact}\n• العنوان: {raw_title}"
    except Exception:
        pass
    return "✅ لا توجد أخبار اقتصادية عاجلة مؤثرة حالياً"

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
    c1h = fetch_gold_ohlc("1mo", "1h")
    c15 = fetch_gold_ohlc("5d", "15m")
    c5 = fetch_gold_ohlc("5d", "5m")
    if len(c1h) < 22 or len(c15) < 22 or len(c5) < 25:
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
    dir_5m_base, lbl_5m, _, _, rsi_5m = analyze_timeframe(c5, offset)

    vwap = calc_vwap(c5, 48) - offset
    atr = calc_atr(c5, 14)
    pattern_name, pattern_dir = detect_candle_pattern(c5)
    bos_txt, bos_dir, chart_pat_txt, chart_dir = detect_chart_patterns(c5, price, offset, atr)

    dir_5m = "NEUTRAL"
    if dir_5m_base == "BUY" and price > vwap and rsi_5m <= 72:
        dir_5m = "BUY"
    elif dir_5m_base == "SELL" and price < vwap and rsi_5m >= 28:
        dir_5m = "SELL"

    wave_high = max(c["h"] for c in c15[-32:]) - offset
    wave_low = min(c["l"] for c in c15[-32:]) - offset
    fib382, fib500, fib618 = calc_fib_levels(wave_high, wave_low)

    res_15m = max(c["h"] for c in c15[-12:]) - offset
    sup_15m = min(c["l"] for c in c15[-12:]) - offset
    zone_low = min(fib500, fib618)
    zone_high = max(fib500, fib618)

    if dir_1h == "BUY" and dir_15m == "BUY":
        entry_guide = (
            f"🟢 خطة الدخول (الاتجاه العام صاعد):\n"
            f"• منطقة الارتداد المثالية: بين فيبوناتشي 50% (${fib500:,.2f}) و 61.8% (${fib618:,.2f})\n"
            f"• انتظار إغلاق الشمعة: استنى إغلاق شمعة 5m أو 15m خضراء داخل (${zone_low:,.2f} - ${zone_high:,.2f})\n"
            f"• اختراق الشراء: لو شمعة 15m قفلت فوق مقاومة ${res_15m:,.2f}"
        )
    elif dir_1h == "SELL" and dir_15m == "SELL":
        entry_guide = (
            f"🔴 خطة الدخول (الاتجاه العام هابط):\n"
            f"• منطقة الارتداد المثالية: بين فيبوناتشي 50% (${fib500:,.2f}) و 61.8% (${fib618:,.2f})\n"
            f"• انتظار إغلاق الشمعة: استنى إغلاق شمعة 5m أو 15m حمراء داخل (${zone_low:,.2f} - ${zone_high:,.2f})\n"
            f"• كسر البيع: لو شمعة 15m قفلت تحت دعم ${sup_15m:,.2f}"
        )
    else:
        entry_guide = (
            f"🟡 خطة الدخول (الفريمات متضاربة - انتظر إغلاق مؤكد):\n"
            f"• منطقة الارتداد المثالية: بين فيبوناتشي 50% (${fib500:,.2f}) و 61.8% (${fib618:,.2f})\n"
            f"• للشراء: انتظر إغلاق شمعة 15m فوق ${res_15m:,.2f}\n"
            f"• للبيع: انتظر إغلاق شمعة 15m تحت ${sup_15m:,.2f}"
        )

    sl_dist = max(atr * 1.5, 2.5)
    extra_buy = (pattern_dir == "BUY" or bos_dir == "BUY" or chart_dir == "BUY")
    extra_sell = (pattern_dir == "SELL" or bos_dir == "SELL" or chart_dir == "SELL")

    if dir_1h == "BUY" and dir_15m == "BUY" and dir_5m == "BUY":
        tag = "مؤكدة بالهيكل والشموع" if extra_buy else "توافق الفريمات الثلاثة"
        signal = f"🟢 إشارة دخول شراء (BUY) - {tag}"
        sl = price - sl_dist
        tp1 = price + (sl_dist * 1.5)
        tp2 = price + (sl_dist * 2.5)
        levels_txt = f"🛑 وقف الخسارة (SL): ${sl:,.2f}\n🎯 الهدف الأول (TP1): ${tp1:,.2f}\n🚀 الهدف الثاني (TP2): ${tp2:,.2f}"
    elif dir_1h == "SELL" and dir_15m == "SELL" and dir_5m == "SELL":
        tag = "مؤكدة بالهيكل والشموع" if extra_sell else "توافق الفريمات الثلاثة"
        signal = f"🔴 إشارة دخول بيع (SELL) - {tag}"
        sl = price + sl_dist
        tp1 = price - (sl_dist * 1.5)
        tp2 = price - (sl_dist * 2.5)
        levels_txt = f"🛑 وقف الخسارة (SL): ${sl:,.2f}\n🎯 الهدف الأول (TP1): ${tp1:,.2f}\n🚀 الهدف الثاني (TP2): ${tp2:,.2f}"
    else:
        signal = "🟡 انتظار (WAIT) - ننتظر تطابق الفريمات وإغلاق الشمعة"
        levels_txt = "⏳ مفيش دخول فوري الآن؛ راقب منطقة الارتداد وإغلاق الشمعة بالأعلى."

    time_str, session_txt = get_egypt_session()
    news_txt = check_news_alert()

    msg = (
        f"🪙 تحليل الذهب المركز (XAU/USD) | {time_str}\n"
        f"💰 السعر الحالي: ${price:,.2f} ({price_note})\n"
        f"📢 القرار: {signal}\n\n"
        f"🔭 تأكيد الفريمات:\n"
        f"• فريم الساعة (1H): {lbl_1h} (RSI: {rsi_1h:.0f})\n"
        f"• فريم 15 دقيقة (15m): {lbl_15m} (RSI: {rsi_15m:.0f})\n"
        f"• فريم 5 دقائق (5m): {lbl_5m} | VWAP: ${vwap:,.2f}\n"
        f"• شمعة 5 دقائق (5m): {pattern_name}\n\n"
        f"🏛️ الهيكل والنماذج:\n"
        f"• هيكل السوق: {bos_txt}\n"
        f"• النماذج الكلاسيكية: {chart_pat_txt}\n\n"
        f"📐 فيبوناتشي الموجة الحالية (15m):\n"
        f"• القمة: ${wave_high:,.2f} | القاع: ${wave_low:,.2f}\n"
        f"• المنتصف (0.50): ${fib500:,.2f}\n"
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
                         
