import json
import os
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

# ---------------------------------------------------------
# 1) إعدادات تليجرام (من GitHub Secrets)
# ---------------------------------------------------------
TELEGRAM_TOKEN = "".join(os.environ.get("TELEGRAM_TOKEN", "").split())
MY_CHAT_ID = "".join(os.environ.get("MY_CHAT_ID", "").split())

# توقيت مصر (UTC+2)
EGYPT_TZ = timezone(timedelta(hours=2))


def http_get_text(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def send_telegram(text: str) -> None:
    if not TELEGRAM_TOKEN or not MY_CHAT_ID:
        print("MISSING TELEGRAM_TOKEN or MY_CHAT_ID")
        print(text)
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    data = urllib.parse.urlencode(
        {"chat_id": MY_CHAT_ID, "text": text, "disable_web_page_preview": "true"}
    ).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read()


# ---------------------------------------------------------
# 2) جلب السعر الفوري (Spot) والشموع (GC=F) مع معايرة السعر
# ---------------------------------------------------------
def fetch_spot_gold() -> float:
    try:
        raw = http_get_text("https://api.gold-api.com/price/XAU")
        data = json.loads(raw)
        price = float(data["price"])
        if price > 1000:
            return price
    except Exception:
        pass
    raw = http_get_text("https://data-asg.goldprice.org/dbXRates/USD")
    data = json.loads(raw)
    return float(data["items"][0]["xauPrice"])


def fetch_candles(range_str: str, interval: str, offset: float = 0.0):
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/GC=F"
        f"?range={range_str}&interval={interval}"
    )
    raw = http_get_text(url)
    data = json.loads(raw)
    result = data["chart"]["result"][0]
    timestamps = result.get("timestamp", [])
    quote = result["indicators"]["quote"][0]
    opens = quote.get("open", [])
    highs = quote.get("high", [])
    lows = quote.get("low", [])
    closes = quote.get("close", [])
    volumes = quote.get("volume", [])

    candles = []
    for i in range(len(timestamps)):
        o, h, l, c = opens[i], highs[i], lows[i], closes[i]
        v = volumes[i] if i < len(volumes) and volumes[i] is not None else 1
        if None in (o, h, l, c):
            continue
        candles.append(
            {
                "ts": int(timestamps[i]),
                "o": float(o) - offset,
                "h": float(h) - offset,
                "l": float(l) - offset,
                "c": float(c) - offset,
                "v": float(v) if v > 0 else 1.0,
            }
        )
    return candles


# ---------------------------------------------------------
# 3) المؤشرات الفنية الأساسية
# ---------------------------------------------------------
def calc_ema(values, period: int):
    if len(values) < period:
        return [values[-1]] * len(values) if values else []
    k = 2.0 / (period + 1)
    ema = [sum(values[:period]) / period]
    for v in values[period:]:
        ema.append(v * k + ema[-1] * (1.0 - k))
    return ema


def calc_rsi_wilder(closes, period: int = 14) -> float:
    if len(closes) < period + 2:
        return 50.0
    gains = []
    losses = []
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


def calc_atr(candles, period: int = 14) -> float:
    if len(candles) < period + 1:
        return 3.0
    trs = []
    for i in range(1, len(candles)):
        h = candles[i]["h"]
        l = candles[i]["l"]
        pc = candles[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return sum(trs[-period:]) / period


def calc_vwap(candles_5m, lookback: int = 48) -> float:
    sub = candles_5m[-lookback:] if len(candles_5m) > lookback else candles_5m
    num = 0.0
    den = 0.0
    for bar in sub:
        tp = (bar["h"] + bar["l"] + bar["c"]) / 3.0
        vol = bar["v"] if bar["v"] > 0 else 1.0
        num += tp * vol
        den += vol
    return num / den if den > 0 else sub[-1]["c"]


def timeframe_bias(candles):
    closes = [b["c"] for b in candles]
    e9 = calc_ema(closes, 9)[-1]
    e21 = calc_ema(closes, 21)[-1]
    rsi = calc_rsi_wilder(closes, 14)
    if e9 > e21 and rsi >= 48:
        return "صاعد 🟢", 1, rsi
    if e9 < e21 and rsi <= 52:
        return "هابط 🔴", -1, rsi
    return "متذبذب 🟡", 0, rsi


# ---------------------------------------------------------
# 4) الجلسات + الدمج + نسبة السيولة + حدود جلسة آسيا
# ---------------------------------------------------------
def analyze_sessions(now_eg: datetime, candles_15m):
    hour = now_eg.hour + now_eg.minute / 60.0

    # الأوقات بتوقيت مصر الشتوي (UTC+2)
    sydney_open = hour >= 23 or hour < 8
    tokyo_open = 2 <= hour < 11
    london_open = 10 <= hour < 19
    ny_open = 15 <= hour < 24

    active = []
    if sydney_open:
        active.append("سيدني")
    if tokyo_open:
        active.append("طوكيو/آسيا")
    if london_open:
        active.append("لندن")
    if ny_open:
        active.append("نيويورك")

    if london_open and ny_open:
        overlap = "دمج لندن + نيويورك 🔥"
        liquidity = 95
        advice = "ذروة السيولة (الأقوى في اليوم) - التزم بـ SL"
    elif tokyo_open and london_open:
        overlap = "دمج طوكيو + لندن ⚡"
        liquidity = 70
        advice = "بداية سيولة أوروبا - راقب كسر قمة/قاع آسيا"
    elif london_open:
        overlap = "لندن منفردة 🟢"
        liquidity = 75
        advice = "ثاني أقوى جلسة - حركة واضحة"
    elif ny_open and hour < 21:
        overlap = "باقي نيويورك 🟡"
        liquidity = 60
        advice = "سيولة متوسطة وتبدأ تهدأ بعد 9م"
    elif ny_open:
        overlap = "نهاية نيويورك / هدنة ⚪"
        liquidity = 30
        advice = "سيولة ضعيفة وسبريد قد يتوسع"
    elif sydney_open and tokyo_open:
        overlap = "دمج سيدني + طوكيو 🌙"
        liquidity = 35
        advice = "تجميع آسيوي - ممتاز ترسم حدوده"
    else:
        overlap = "فترة هدنة / انتقال ⚪"
        liquidity = 20
        advice = "سيولة ضعيفة جداً - يفضل الانتظار"

    today_date = now_eg.date()
    asia_bars = [
        b for b in candles_15m
        if datetime.fromtimestamp(b["ts"], tz=EGYPT_TZ).date() == today_date
        and 2 <= datetime.fromtimestamp(b["ts"], tz=EGYPT_TZ).hour < 10
    ]
    if not asia_bars:
        asia_bars = [
            b for b in candles_15m[-96:]
            if 2 <= datetime.fromtimestamp(b["ts"], tz=EGYPT_TZ).hour < 10
        ]

    asia_high = max(b["h"] for b in asia_bars) if asia_bars else None
    asia_low = min(b["l"] for b in asia_bars) if asia_bars else None

    return {
        "active": " + ".join(active) if active else "مغلق/هدوء",
        "overlap": overlap,
        "liquidity": liquidity,
        "advice": advice,
        "asia_high": asia_high,
        "asia_low": asia_low,
    }


# ---------------------------------------------------------
# 5) تحليل SMC الكامل (الـ 14 مصطلح)
# ---------------------------------------------------------
def detect_structure_smc(candles, atr: float):
    # يفرق بين BoS (استمرار)، CHoCH (أول كسر عكسي)، و MSS (تحول قوي)
    recent = candles[-36:]
    t1 = recent[:12]
    t2 = recent[12:24]
    t3 = recent[24:]

    h1, h2 = max(b["h"] for b in t1), max(b["h"] for b in t2)
    l1, l2 = min(b["l"] for b in t1), min(b["l"] for b in t2)
    prev_trend = 1 if (h2 > h1 and l2 >= l1) else (-1 if (l2 < l1 and h2 <= h1) else 0)

    last = recent[-2]
    last_close = last["c"]
    last_body = abs(last["c"] - last["o"])
    strong_move = last_body >= max(atr * 0.9, 1.8)

    if last_close > h2:
        if prev_trend == -1:
            tag = "MSS صعودي قوي (تحول هيكل) 🔥" if strong_move else "CHoCH صعودي (تغير سلوك) 🔄"
        else:
            tag = "BoS صعودي (استمرار صعود) 📈"
    elif last_close < l2:
        if prev_trend == 1:
            tag = "MSS هبوطي قوي (تحول هيكل) 🔥" if strong_move else "CHoCH هبوطي (تغير سلوك) 🔄"
        else:
            tag = "BoS هبوطي (استمرار هبوط) 📉"
    else:
        tag = "متوازن / عرضي (لا يوجد BoS أو CHoCH حالياً) ↔️"

    return tag, max(h2, max(b["h"] for b in t3)), min(l2, min(b["l"] for b in t3))


def detect_fvg_or_bag(candles, atr: float):
    # يفرق بين FVG (فجوة عادية) و BAG (فجوة هروب/اختراق غير مملوءة)
    sub = candles[-20:]
    for i in range(len(sub) - 1, 1, -1):
        c1, c2, c3 = sub[i - 2], sub[i - 1], sub[i]
        imp = abs(c2["c"] - c2["o"])
        after_bars = sub[i + 1:]

        # Bullish gap
        if c3["l"] > c1["h"] and (c3["l"] - c1["h"]) >= 0.8:
            filled = any(b["l"] <= c1["h"] for b in after_bars)
            if not filled and imp >= max(1.6 * atr, 3.0):
                return f"BAG صعودية (فجوة هروب) بين ${c1['h']:.2f} - ${c3['l']:.2f}"
            return f"FVG صعودية (شراء) بين ${c1['h']:.2f} - ${c3['l']:.2f}"

        # Bearish gap
        if c1["l"] > c3["h"] and (c1["l"] - c3["h"]) >= 0.8:
            filled = any(b["h"] >= c1["l"] for b in after_bars)
            if not filled and imp >= max(1.6 * atr, 3.0):
                return f"BAG هبوطية (فجوة هروب) بين ${c3['h']:.2f} - ${c1['l']:.2f}"
            return f"FVG هبوطية (بيع) بين ${c3['h']:.2f} - ${c1['l']:.2f}"

    return "لا توجد فجوة (FVG/BAG) واضحة قريبة"


def detect_ob_bb_mb(candles, atr: float):
    # يرصد OB (أوردر بلوك)، BB (أوردر بلوك مكسور انقلب دوره)، و MB (كتلة تخفيف)
    sub = candles[-28:]
    ob_txt = "لا يوجد OB قريب مؤكد"
    bb_txt = "لا يوجد BB قريب"
    mb_txt = "لا يوجد MB واضح"

    for i in range(len(sub) - 2, 1, -1):
        cur, prev = sub[i], sub[i - 1]
        body = abs(cur["c"] - cur["o"])
        if body < max(1.1 * atr, 2.0):
            continue

        after = sub[i + 1:]
        # Bullish OB candidate
        if cur["c"] > cur["o"] and prev["c"] < prev["o"]:
            zone_lo, zone_hi = prev["l"], prev["h"]
            broken = any(b["c"] < zone_lo for b in after)
            if broken and bb_txt == "لا يوجد BB قريب":
                bb_txt = f"BB بيع (OB مكسور) ${zone_lo:.2f}-${zone_hi:.2f}"
            elif not broken and ob_txt == "لا يوجد OB قريب مؤكد":
                ob_txt = f"OB شراء: ${zone_lo:.2f}-${zone_hi:.2f}"
            if broken and mb_txt == "لا يوجد MB واضح":
                mb_txt = f"MB محتمل قرب ${zone_lo:.2f}-${zone_hi:.2f}"

        # Bearish OB candidate
        elif cur["c"] < cur["o"] and prev["c"] > prev["o"]:
            zone_lo, zone_hi = prev["l"], prev["h"]
            broken = any(b["c"] > zone_hi for b in after)
            if broken and bb_txt == "لا يوجد BB قريب":
                bb_txt = f"BB شراء (OB مكسور) ${zone_lo:.2f}-${zone_hi:.2f}"
            elif not broken and ob_txt == "لا يوجد OB قريب مؤكد":
                ob_txt = f"OB بيع: ${zone_lo:.2f}-${zone_hi:.2f}"
            if broken and mb_txt == "لا يوجد MB واضح":
                mb_txt = f"MB محتمل قرب ${zone_lo:.2f}-${zone_hi:.2f}"

    return ob_txt, bb_txt, mb_txt


def detect_eqh_eql(candles):
    sub = candles[-40:-1]
    if len(sub) < 15:
        return "لا توجد قمم/قيعان متساوية"
    avg_p = sum(b["c"] for b in sub) / len(sub)
    tol = avg_p * 0.0008  # تقريباً $3 على الذهب

    swing_h = []
    swing_l = []
    for i in range(2, len(sub) - 2):
        if sub[i]["h"] >= max(sub[i-1]["h"], sub[i-2]["h"], sub[i+1]["h"], sub[i+2]["h"]):
            swing_h.append((i, sub[i]["h"]))
        if sub[i]["l"] <= min(sub[i-1]["l"], sub[i-2]["l"], sub[i+1]["l"], sub[i+2]["l"]):
            swing_l.append((i, sub[i]["l"]))

    found = []
    for a in range(len(swing_h)):
        for b in range(a + 1, len(swing_h)):
            if abs(swing_h[a][1] - swing_h[b][1]) <= tol and (swing_h[b][0] - swing_h[a][0]) >= 3:
                lvl = (swing_h[a][1] + swing_h[b][1]) / 2.0
                found.append(f"EQH (سيولة فوق) ~${lvl:.2f}")
                break
        if found:
            break

    for a in range(len(swing_l)):
        for b in range(a + 1, len(swing_l)):
            if abs(swing_l[a][1] - swing_l[b][1]) <= tol and (swing_l[b][0] - swing_l[a][0]) >= 3:
                lvl = (swing_l[a][1] + swing_l[b][1]) / 2.0
                found.append(f"EQL (سيولة تحت) ~${lvl:.2f}")
                break
        if len(found) >= 2:
            break

    return " | ".join(found) if found else "لا توجد قمم/قيعان متساوية قريبة"


def detect_liquidity_and_fakeout(candles_5m, asia_high, asia_low):
    last = candles_5m[-2]
    prev_bars = candles_5m[-16:-2]
    local_h = max(b["h"] for b in prev_bars)
    local_l = min(b["l"] for b in prev_bars)

    lg_txt = "لا يوجد سحب سيولة (LG) في آخر شمعة"
    fake_txt = "لا يوجد اختراق وهمي حالياً"

    if asia_high is not None and last["h"] > asia_high and last["c"] < asia_high:
        lg_txt = f"LG علوي (سحب قمة آسيا ${asia_high:.2f} 🔴)"
        fake_txt = f"Fake Breakout علوي فوق ${asia_high:.2f} ورجع تحته"
    elif asia_low is not None and last["l"] < asia_low and last["c"] > asia_low:
        lg_txt = f"LG سفلي (سحب قاع آسيا ${asia_low:.2f} 🟢)"
        fake_txt = f"Fake Breakout سفلي تحت ${asia_low:.2f} ورجع فوقه"
    elif last["h"] > local_h and last["c"] < local_h:
        lg_txt = f"LG محلي علوي فوق ${local_h:.2f} 🔴"
        fake_txt = f"Fake Breakout علوي فوق ${local_h:.2f} (رفض هبوطي)"
    elif last["l"] < local_l and last["c"] > local_l:
        lg_txt = f"LG محلي سفلي تحت ${local_l:.2f} 🟢"
        fake_txt = f"Fake Breakout سفلي تحت ${local_l:.2f} (رفض صعودي)"

    return lg_txt, fake_txt


def detect_crt(candles_1h, candles_5m):
    # نظرية نطاق الشموع (CRT) على آخر شمعة ساعة (1H) مغلقة
    if len(candles_1h) < 3 or len(candles_5m) < 3:
        return "CRT غير متاح"
    ref = candles_1h[-2]  # شمعة الساعة السابقة المغلقة
    cur = candles_5m[-2]  # آخر شمعة 5m مغلقة
    cr_h, cr_l = ref["h"], ref["l"]

    if cur["h"] > cr_h and cur["c"] < cr_h:
        return f"CRT هابط 🔴 (ضرب قمة ساعة ${cr_h:.2f} ورجع جواها -> هدف ${cr_l:.2f})"
    if cur["l"] < cr_l and cur["c"] > cr_l:
        return f"CRT صاعد 🟢 (ضرب قاع ساعة ${cr_l:.2f} ورجع جواها -> هدف ${cr_h:.2f})"
    return f"نطاق CRT للساعة السابقة: ${cr_l:.2f} - ${cr_h:.2f}"


def detect_patterns(candles):
    sub = candles[-40:]
    if len(sub) < 20:
        return "بيانات غير كافية"
    highs = [b["h"] for b in sub]
    lows = [b["l"] for b in sub]
    mid = len(sub) // 2
    h1, h2 = max(highs[:mid]), max(highs[mid:])
    l1, l2 = min(lows[:mid]), min(lows[mid:])
    avg = (h1 + l1) / 2.0
    tol = avg * 0.0012

    if abs(h1 - h2) <= tol and sub[-1]["c"] < (h1 + l2) / 2.0:
        return "قمة مزدوجة (Double Top - سلبي 🔴)"
    if abs(l1 - l2) <= tol and sub[-1]["c"] > (h2 + l1) / 2.0:
        return "قاع مزدوج (Double Bottom - إيجابي 🟢)"
    if h2 < h1 - tol and abs(l1 - l2) <= tol:
        return "مثلث هابط (Descending Triangle)"
    if l2 > l1 + tol and abs(h1 - h2) <= tol:
        return "مثلث صاعد (Ascending Triangle)"
    if h2 < h1 and l2 > l1:
        return "مثلث متماثل (انفجار سعري قريب)"
    return "لا يوجد نموذج كلاسيكي مكتمل"


# ---------------------------------------------------------
# 6) فيبوناتشي الموجة الموحدة (15m)
# ---------------------------------------------------------
def calc_fib_15m(candles_15m):
    sub = candles_15m[-32:]
    hi = max(b["h"] for b in sub)
    lo = min(b["l"] for b in sub)
    diff = max(hi - lo, 5.0)
    hi_idx = max(range(len(sub)), key=lambda i: sub[i]["h"])
    lo_idx = min(range(len(sub)), key=lambda i: sub[i]["l"])
    is_up = hi_idx >= lo_idx

    if is_up:
        f382 = hi - 0.382 * diff
        f500 = hi - 0.500 * diff
        f618 = hi - 0.618 * diff
    else:
        f382 = lo + 0.382 * diff
        f500 = lo + 0.500 * diff
        f618 = lo + 0.618 * diff
    return hi, lo, f382, f500, f618, is_up


# ---------------------------------------------------------
# 7) قراءة الأخبار وتفسيرها بالعربي
# ---------------------------------------------------------
def interpret_news_title(title: str):
    t = title.lower()
    if any(k in t for k in ["rate cut", "dovish", "cool", "cooling", "slows", "soft", "safe haven", "tension", "war", "geopolitical"]):
        return "🟢 قد يدعم الصعود (شراء)"
    if any(k in t for k in ["rate hike", "hawkish", "hot inflation", "strong jobs", "dollar surges", "yields rise"]):
        return "🔴 قد يضغط للهبوط (بيع)"
    return "🟡 تأثير متباين / راقب السيولة"


def fetch_latest_news():
    try:
        url = (
            "https://news.google.com/rss/search?"
            "q=gold+price+OR+Federal+Reserve+OR+CPI+XAUUSD&hl=en-US&gl=US&ceid=US:en"
        )
        raw = http_get_text(url, timeout=10)
        root = ET.fromstring(raw)
        item = root.find(".//item")
        if item is not None:
            raw_title = item.findtext("title") or ""
            return raw_title.strip(), interpret_news_title(raw_title)
    except Exception:
        pass
    return "", "لا توجد أخبار عاجلة حالياً"


# ---------------------------------------------------------
# 8) التشغيل الرئيسي وبناء الرسالة الشاملة
# ---------------------------------------------------------
def build_report() -> str:
    now_eg = datetime.now(EGYPT_TZ)
    spot = fetch_spot_gold()

    raw_c5 = fetch_candles("5d", "5m", offset=0.0)
    if len(raw_c5) < 30:
        return "⚠️ البيانات غير كافية للتحليل حالياً."
    offset = raw_c5[-1]["c"] - spot

    c1h = fetch_candles("1mo", "1h", offset=offset)
    c15 = fetch_candles("5d", "15m", offset=offset)
    c5 = fetch_candles("5d", "5m", offset=offset)
    if len(c1h) < 25 or len(c15) < 36 or len(c5) < 30:
        return "⚠️ البيانات غير كافية للتحليل حالياً."

    b1h_txt, b1h, rsi1h = timeframe_bias(c1h)
    b15_txt, b15, rsi15 = timeframe_bias(c15)
    b5_txt, b5, rsi5 = timeframe_bias(c5)

    vwap = calc_vwap(c5, lookback=48)
    atr15 = calc_atr(c15, 14)

    sess = analyze_sessions(now_eg, c15)
    struct_txt, sh, sl = detect_structure_smc(c15, atr15)
    gap_txt = detect_fvg_or_bag(c15, atr15)
    ob_txt, bb_txt, mb_txt = detect_ob_bb_mb(c15, atr15)
    eq_txt = detect_eqh_eql(c15)
    lg_txt, fake_txt = detect_liquidity_and_fakeout(c5, sess["asia_high"], sess["asia_low"])
    crt_txt = detect_crt(c1h, c5)
    pat_txt = detect_patterns(c15)

    hi, lo, f382, f500, f618, is_up = calc_fib_15m(c15)
    box_low, box_high = min(f500, f618), max(f500, f618)

    last_closed = c5[-2]
    is_closed_bull = last_closed["c"] > last_closed["o"]
    candle_txt = (
        f"زرقاء صاعدة (${last_closed['c']:.2f})"
        if is_closed_bull
        else f"حمراء هابطة (${last_closed['c']:.2f})"
    )

    score = b1h + b15 + b5
    if score >= 2 and spot >= vwap:
        decision = "🟢 ميل شرائي (انتظر ارتداد أو إغلاق مؤكد)"
        entry_dir = "BUY"
    elif score <= -2 and spot <= vwap:
        decision = "🔴 ميل بيعي (انتظر ارتداد أو إغلاق مؤكد)"
        entry_dir = "SELL"
    else:
        decision = "🟡 انتظار (WAIT) - راقب الصندوق وإغلاق 5m"
        entry_dir = "WAIT"

    if entry_dir == "BUY":
        sl_price = box_low - max(atr15 * 0.4, 2.0)
        tp1 = hi
        tp2 = hi + atr15 * 1.2
                plan = (
            f"• شراء من الصندوق: ${box_low:.2f} - ${box_high:.2f} مع شمعة 5m زرقاء\n"
            f"• أو اختراق شراء: إغلاق 15m فوق ${hi:.2f}\n"
            f"• SL: ${sl_price:.2f} | TP1: ${tp1:.2f} | TP2: ${tp2:.2f}"
        )
    elif entry_dir == "SELL":
        sl_price = box_high + max(atr15 * 0.4, 2.0)
        tp1 = lo
        tp2 = lo - atr15 * 1.2
        plan = (
            f"• بيع من الصندوق: ${box_low:.2f} - ${box_high:.2f} مع شمعة 5m حمراء\n"
            f"• أو كسر بيع: إغلاق 15m تحت ${lo:.2f}\n"
            f"• SL: ${sl_price:.2f} | TP1: ${tp1:.2f} | TP2: ${tp2:.2f}"
        )
    else:
        plan = (
            f"• شراء: إغلاق 5m زرقاء فوق ${box_high:.2f} (أو بعد LG قاع آسيا)\n"
            f"• بيع: إغلاق 5m حمراء تحت ${box_low:.2f} (أو بعد LG قمة آسيا)\n"
            f"• اختراق شراء: فوق ${hi:.2f} | كسر بيع: تحت ${lo:.2f}"
        )

    asia_txt = (
        f"${sess['asia_low']:.2f} إلى ${sess['asia_high']:.2f}"
        if sess["asia_high"] is not None and sess["asia_low"] is not None
        else "قيد التشكّل"
    )

    news_title, news_impact = fetch_latest_news()
    news_block = (
        f"• {news_impact}\n• العنوان: {news_title[:90]}"
        if news_title
        else f"• {news_impact}"
    )

    time_str = now_eg.strftime("%I:%M %p")
    msg = (
        f"🏆 التقرير الشامل للذهب (XAU/USD) | {time_str}\n"
        f"💰 السعر الفوري: ${spot:.2f} | VWAP: ${vwap:.2f}\n"
        f"📣 القرار: {decision}\n\n"
        f"🕒 الجلسات والسيولة (توقيت مصر):\n"
        f"• المفتوح الآن: {sess['active']}\n"
        f"• الدمج: {sess['overlap']}\n"
        f"• قوة السيولة: {sess['liquidity']}% — {sess['advice']}\n"
        f"• حدود آسيا: {asia_txt}\n"
        f"• الفتح: سيدني 11م | طوكيو 2ص | لندن 10ص | نيويورك 3م\n\n"
        f"🔭 اختيار الفريمات (HTF vs LTF):\n"
        f"• HTF (1H اتجاه): {b1h_txt} (RSI {rsi1h:.0f})\n"
        f"• MTF (15m مناطق): {b15_txt} (RSI {rsi15:.0f})\n"
        f"• LTF (5m دخول): {b5_txt} (RSI {rsi5:.0f}) | آخر إغلاق: {candle_txt}\n\n"
        f"🏛 مصطلحات SMC الكاملة (14/14):\n"
        f"• الهيكل (BoS/CHoCH/MSS): {struct_txt}\n"
        f"• الفجوة (BAG vs FVG): {gap_txt}\n"
        f"• {ob_txt}\n"
        f"• {bb_txt}\n"
        f"• {mb_txt}\n"
        f"• السيولة (LG): {lg_txt}\n"
        f"• القمم/القيعان (EQH/EQL): {eq_txt}\n"
        f"• الكسر الوهمي: {fake_txt}\n"
        f"• النطاق (CRT): {crt_txt}\n"
        f"• نموذج كلاسيكي: {pat_txt}\n\n"
        f"📐 الصندوق الذهبي فيبوناتشي (15m):\n"
        f"• القمة: ${hi:.2f} | القاع: ${lo:.2f}\n"
        f"• 38.2%: ${f382:.2f} | 50%: ${f500:.2f} | 61.8%: ${f618:.2f}\n"
        f"• منطقة الارتداد: ${box_low:.2f} - ${box_high:.2f}\n\n"
        f"🎯 خطة الدخول:\n{plan}\n\n"
        f"📰 الأخبار:\n{news_block}\n\n"
        f"⚠️ للتدريب على التجريبي فقط — التزم بصفقة واحدة و SL."
    )
    return msg


if __name__ == "__main__":
    report = build_report()
    print(report)
    send_telegram(report)

  
