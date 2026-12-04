#!/usr/bin/env python3
"""rewindcraft — your GitHub year as a Wrapped-style card.

One command, no sign-in:

    python3 wrapped.py

Open http://localhost:8000 and type any GitHub username.
Optional: pip install pillow  -> enables the server-side share card
(/card/<user>.png, used for link previews). Set GITHUB_TOKEN for
higher GitHub API rate limits.
"""
import io
import json
import os
import re
import html
import time
import datetime
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

HOST = os.environ.get("HOST", "127.0.0.1")  # set HOST=0.0.0.0 in Docker
PORT = int(os.environ.get("PORT", "8000"))
TOKEN = os.environ.get("GITHUB_TOKEN", "")
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = {}  # username -> (timestamp, payload)
CACHE_TTL = 600  # 10 minutes

try:
    from PIL import Image, ImageDraw, ImageFont
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
WEEKDAYS_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

THEMES = {
    "neon": {
        "bg": "#0b0b10", "panel": "#17171f", "text": "#f2f2f5", "muted": "#8b8b96",
        "tiles": [("#c8f542", "#101014"), ("#ff5ea8", "#101014"),
                  ("#b48cf2", "#101014"), ("#ff7a3d", "#101014"),
                  ("#4d7cff", "#ffffff")],
        "heat": ["#22222b", "#0e4429", "#006d32", "#26a641", "#39d353"],
    },
    "greens": {
        "bg": "#0d1117", "panel": "#161b22", "text": "#e6edf3", "muted": "#7d8590",
        "tiles": [("#39d353", "#0d1117"), ("#8ce99a", "#0d1117"),
                  ("#26a641", "#ffffff"), ("#1a7f37", "#ffffff"),
                  ("#0e4429", "#e6edf3")],
        "heat": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
    },
    "ocean": {
        "bg": "#081420", "panel": "#0f2033", "text": "#e8f1f8", "muted": "#7d93a8",
        "tiles": [("#38bdf8", "#08222e"), ("#22d3ee", "#08222e"),
                  ("#818cf8", "#101038"), ("#34d399", "#06301f"),
                  ("#f472b6", "#3a0f28")],
        "heat": ["#0f2033", "#0e3a4a", "#0e5a6d", "#14b8a6", "#2dd4bf"],
    },
    "sunset": {
        "bg": "#160a12", "panel": "#241019", "text": "#f7ecef", "muted": "#a88a93",
        "tiles": [("#fb923c", "#331303"), ("#f87171", "#3d0a0a"),
                  ("#fbbf24", "#3a2a02"), ("#e879f9", "#38073f"),
                  ("#fda4af", "#3d0f1c")],
        "heat": ["#241019", "#4a1526", "#8a2542", "#d64560", "#fb7185"],
    },
    "paper": {
        "bg": "#f4efe6", "panel": "#ffffff", "text": "#191512", "muted": "#6b6257",
        "tiles": [("#ffd166", "#191512"), ("#ef8354", "#191512"),
                  ("#8ecae6", "#191512"), ("#90be6d", "#191512"),
                  ("#f4acb7", "#191512")],
        "heat": ["#e7e0d2", "#b7d9a8", "#7fbc5c", "#44923c", "#1f6b2a"],
    },
}
DEFAULT_THEME = "neon"


def http_get(url, accept="application/vnd.github+json"):
    req = urllib.request.Request(url)
    req.add_header("User-Agent", "rewindcraft")
    req.add_header("Accept", accept)
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def gh_api(path):
    return json.loads(http_get("https://api.github.com" + path).decode("utf-8", "replace"))


def parse_contributions(username):
    """Scrape the public contribution calendar (no API token needed)."""
    page = http_get(f"https://github.com/users/{username}/contributions",
                    accept="text/html").decode("utf-8", "replace")
    cells = re.findall(
        r'data-date="(\d{4}-\d{2}-\d{2})"\s+id="(contribution-day-component-[^"]+)"\s+data-level="(\d)"',
        page)
    tips = {m.group(1): html.unescape(m.group(2)).strip()
            for m in re.finditer(
                r'<tool-tip[^>]*for="(contribution-day-component-[^"]+)"[^>]*>(.*?)</tool-tip>',
                page, re.S)}
    days = []
    for date, cid, level in cells:
        tip = tips.get(cid, "")
        m = re.match(r"(\d+)", tip)
        days.append({"date": date,
                     "count": int(m.group(1)) if m else 0,
                     "level": int(level)})
    days.sort(key=lambda d: d["date"])
    return days


def streaks(counts, year):
    today = datetime.date.today()
    cur = 0
    d = today
    if counts.get(d.isoformat(), 0) == 0:
        d -= datetime.timedelta(days=1)  # today may still be in progress
    while counts.get(d.isoformat(), 0) > 0:
        cur += 1
        d -= datetime.timedelta(days=1)
    longest = run = 0
    d = datetime.date(year, 1, 1)
    end = min(today, datetime.date(year, 12, 31))
    while d <= end:
        if counts.get(d.isoformat(), 0) > 0:
            run += 1
            longest = max(longest, run)
        else:
            run = 0
        d += datetime.timedelta(days=1)
    return cur, longest


def get_stats(username):
    if username in CACHE and time.time() - CACHE[username][0] < CACHE_TTL:
        return CACHE[username][1]

    profile = gh_api(f"/users/{username}")
    if "login" not in profile:
        raise ValueError(profile.get("message", "user not found"))
    year = datetime.date.today().year

    days = parse_contributions(username)
    y_days = [d for d in days if f"{year}-01-01" <= d["date"] <= f"{year}-12-31"]
    counts = {d["date"]: d["count"] for d in days}
    total = sum(d["count"] for d in y_days)
    cur, longest = streaks(counts, year)
    busiest = max(y_days, key=lambda d: d["count"], default=None)
    active = sum(1 for d in y_days if d["count"] > 0)

    month_totals = [0] * 12
    weekday_totals = [0] * 7
    for d in y_days:
        dt = datetime.date.fromisoformat(d["date"])
        month_totals[dt.month - 1] += d["count"]
        weekday_totals[dt.weekday()] += d["count"]
    best_month = max(range(12), key=lambda m: month_totals[m]) if total else None
    best_weekday = max(range(7), key=lambda w: weekday_totals[w]) if total else None

    repos = gh_api(f"/users/{username}/repos?per_page=100&type=owner")
    own = [r for r in repos if not r.get("fork")]
    stars = sum(r.get("stargazers_count", 0) for r in repos)
    created_year = sum(1 for r in repos
                       if r.get("created_at", "") >= f"{year}-01-01")
    lang_counter = {}
    for r in own:
        lang = r.get("language")
        if lang:
            lang_counter[lang] = lang_counter.get(lang, 0) + 1
    lang_total = sum(lang_counter.values())
    languages = [{"name": k, "repos": v,
                  "pct": round(100 * v / lang_total) if lang_total else 0}
                 for k, v in sorted(lang_counter.items(), key=lambda kv: -kv[1])]

    def search_count(q):
        try:
            return gh_api(f"/search/issues?q={q}&per_page=1").get("total_count", 0)
        except Exception:
            return None  # search API rate limit is tight without a token

    prs = search_count(f"author:{username}+type:pr+created:{year}-01-01..{year}-12-31")
    issues = search_count(f"author:{username}+type:issue+created:{year}-01-01..{year}-12-31")

    payload = {
        "username": profile["login"],
        "name": profile.get("name") or profile["login"],
        "avatar": profile.get("avatar_url", ""),
        "bio": profile.get("bio") or "",
        "followers": profile.get("followers", 0),
        "year": year,
        "contributions": total,
        "active_days": active,
        "avg_per_active_day": round(total / active, 1) if active else 0,
        "current_streak": cur,
        "longest_streak": longest,
        "busiest_day": busiest,
        "best_month": best_month,        # index 0-11 or None
        "best_weekday": best_weekday,    # index 0=Mon or None
        "month_totals": month_totals,
        "prs": prs,
        "issues": issues,
        "repos_created": created_year,
        "stars_earned": stars,
        "languages": languages,
        "heatmap": [{"date": d["date"], "count": d["count"], "level": d["level"]}
                    for d in y_days],
    }
    CACHE[username] = (time.time(), payload)
    return payload


# ---------- server-side PNG card (optional, needs Pillow) ----------

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/local/share/fonts/DejaVuSans-Bold.ttf",
]
FONT_REGULAR_CANDIDATES = [p.replace("Bold.ttf", ".ttf") for p in FONT_CANDIDATES]


def load_font(size, bold=True):
    for path in (FONT_CANDIDATES if bold else FONT_REGULAR_CANDIDATES):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def compact(n):
    if n is None:
        return "-"
    if n >= 1_000_000:
        v = f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".")
        return v + "M"
    if n >= 10_000:
        return f"{round(n / 1000)}K"
    return f"{n:,}"


def render_card_png(stats, theme_name=DEFAULT_THEME):
    """Landscape 1200x630 share card. Returns PNG bytes."""
    if not HAS_PIL:
        raise RuntimeError("Pillow is not installed")
    t = THEMES.get(theme_name, THEMES[DEFAULT_THEME])
    W, H = 1200, 630
    img = Image.new("RGB", (W, H), t["bg"])
    dr = ImageDraw.Draw(img)
    f_label = load_font(17)
    f_big = load_font(88)
    f_med = load_font(46)
    f_small = load_font(22, bold=False)
    f_tiny = load_font(17, bold=False)
    f_brand = load_font(20)

    # left panel
    dr.rounded_rectangle([24, 24, 354, 606], radius=24, fill=t["panel"])
    # avatar
    try:
        av = Image.open(io.BytesIO(http_get(stats["avatar"], accept="image/*")))
        av = av.convert("RGBA").resize((168, 168))
        mask = Image.new("L", (168, 168), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, 168, 168], fill=255)
        av = av.resize((96, 96))
        mask = mask.resize((96, 96))
        img.paste(av, (48, 48), mask)
    except Exception:
        dr.ellipse([48, 48, 144, 144], fill=t["muted"])
    name = stats["name"]
    if len(name) > 18:
        name = name[:17] + "…"
    dr.text((48, 168), name, font=load_font(32), fill=t["text"])
    dr.text((48, 212), "@" + stats["username"], font=f_tiny, fill=t["muted"])

    c0, ink0 = t["tiles"][0]
    dr.text((48, 286), "REWINDCRAFT", font=f_label, fill=t["muted"])
    dr.text((44, 316), str(stats["year"]), font=load_font(100), fill=c0)

    # mini heatmap strip in the panel
    cell, gap = 4, 1
    year, x0, y0 = stats["year"], 48, 500
    first = datetime.date(year, 1, 1)
    offset = first.weekday()
    for day in stats["heatmap"]:
        dt = datetime.date.fromisoformat(day["date"])
        doy = (dt - first).days
        col = (doy + offset) // 7
        row = (doy + offset) % 7
        x = x0 + col * (cell + gap)
        if x + cell > 354 - 24:
            continue
        dr.rectangle([x, y0 + row * (cell + gap), x + cell,
                      y0 + row * (cell + gap) + cell], fill=t["heat"][day["level"]])
    dr.text((48, 566), "rewindcraft", font=f_brand, fill=t["muted"])

    def tile(x, y, w, h, color, label, value, ink, sub=None, value_font=None):
        dr.rounded_rectangle([x, y, x + w, y + h], radius=20, fill=color)
        dr.text((x + 24, y + 20), label, font=f_label, fill=ink)
        dr.text((x + 22, y + h - (96 if sub else 88)), value,
                font=value_font or f_big, fill=ink)
        if sub:
            dr.text((x + 24, y + h - 40), sub, font=f_small, fill=ink)

    # contributions tile with monthly bars
    c1, ink1 = t["tiles"][0]
    x, y, w, h = 368, 24, 490, 240
    dr.rounded_rectangle([x, y, x + w, y + h], radius=20, fill=c1)
    dr.text((x + 24, y + 20), "CONTRIBUTIONS", font=f_label, fill=ink1)
    dr.text((x + 22, y + 52), compact(stats["contributions"]), font=f_big, fill=ink1)
    mt = stats["month_totals"]
    peak = max(mt) or 1
    bw, bg_, base = 26, 8, y + h - 22
    for i, v in enumerate(mt):
        bh = max(3, round(56 * v / peak)) if v else 3
        bx = x + 24 + i * (bw + bg_)
        dr.rounded_rectangle([bx, base - bh, bx + bw, base], radius=3,
                             fill=ink1 if v == peak else _fade(c1, ink1))

    # streak tile
    c2, ink2 = t["tiles"][1]
    tile(872, 24, 304, 240, c2, "DAY STREAK", str(stats["current_streak"]),
         ink2, sub=f"longest: {stats['longest_streak']} days")

    # row 2
    bm = MONTHS_SHORT[stats["best_month"]] if stats["best_month"] is not None else "-"
    bd = WEEKDAYS_SHORT[stats["best_weekday"]] if stats["best_weekday"] is not None else "-"
    c3, ink3 = t["tiles"][2]
    c4, ink4 = t["tiles"][3]
    c5, ink5 = t["tiles"][4]
    tile(368, 278, 256, 170, c3, "BEST MONTH", bm, ink3, value_font=f_med)
    tile(638, 278, 256, 170, c4, "BEST DAY", bd, ink4, value_font=f_med)
    tile(908, 278, 268, 170, c5, "STARS EARNED", compact(stats["stars_earned"]),
         ink5, value_font=f_med)

    # languages tile
    x, y, w, h = 368, 462, 808, 144
    dr.rounded_rectangle([x, y, x + w, y + h], radius=20, fill=t["panel"])
    dr.text((x + 24, y + 18), "TOP LANGUAGES", font=f_label, fill=t["muted"])
    langs = stats["languages"][:4]
    other = max(0, 100 - sum(l["pct"] for l in langs))
    bar_y, bar_h = y + 52, 30
    bx = x + 24
    bar_w = w - 48
    segs = [(l["name"], l["pct"]) for l in langs if l["pct"] > 0]
    if other:
        segs.append(("Other", other))
    total_pct = sum(p for _, p in segs) or 1
    legend_x = x + 24
    for i, (lname, pct) in enumerate(segs):
        sw = max(2, round(bar_w * pct / total_pct))
        color = t["tiles"][i % len(t["tiles"])][0]
        last = i == len(segs) - 1
        dr.rounded_rectangle([bx, bar_y, bx + sw, bar_y + bar_h], radius=8, fill=color)
        if not last:  # square off right edge of non-final segments
            dr.rectangle([bx + sw - 8, bar_y, bx + sw, bar_y + bar_h], fill=color)
        bx += sw
    for i, (lname, pct) in enumerate(segs[:5]):
        color = t["tiles"][i % len(t["tiles"])][0]
        dr.ellipse([legend_x, y + 100, legend_x + 14, y + 114], fill=color)
        label = f"{lname} {pct}%"
        dr.text((legend_x + 20, y + 96), label, font=f_tiny, fill=t["text"])
        legend_x += 26 + 9 * len(label)

    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def _fade(bg_hex, ink_hex):
    """A mid tint between tile color and ink, for non-peak bars."""
    def rgb(h):
        return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
    b, k = rgb(bg_hex), rgb(ink_hex)
    return "#%02x%02x%02x" % tuple((b[i] + k[i]) // 2 for i in range(3))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if path == "/":
            with open(os.path.join(HERE, "index.html"), encoding="utf-8") as f:
                page = f.read()
            user = qs.get("u", [""])[0]
            if user and re.fullmatch(r"[A-Za-z0-9-]{1,39}", user):
                base = f"http://{self.headers.get('Host', 'localhost:%d' % PORT)}"
                page = (page
                        .replace("%%OG_TITLE%%", f"@{user}'s {datetime.date.today().year} in code - rewindcraft")
                        .replace("%%OG_IMAGE%%", f"{base}/card/{user}.png"))
            else:
                page = (page
                        .replace("%%OG_TITLE%%", "rewindcraft - your GitHub year as a card")
                        .replace("%%OG_IMAGE%%", ""))
            body = page.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path.startswith("/api/stats/"):
            username = path.rsplit("/", 1)[-1].strip()
            if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", username):
                return self.send_json({"error": "invalid username"}, 400)
            try:
                self.send_json(get_stats(username))
            except urllib.error.HTTPError as e:
                self.send_json({"error": f"GitHub returned {e.code}"}, 502)
            except Exception as e:
                self.send_json({"error": str(e)}, 502)
        elif path.startswith("/card/") and path.endswith(".png"):
            if not HAS_PIL:
                return self.send_json(
                    {"error": "server PNG needs Pillow: pip install pillow"}, 501)
            username = path[len("/card/"):-len(".png")]
            if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", username):
                return self.send_json({"error": "invalid username"}, 400)
            theme = qs.get("theme", [DEFAULT_THEME])[0]
            try:
                png = render_card_png(get_stats(username), theme)
            except Exception as e:
                return self.send_json({"error": str(e)}, 502)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "public, max-age=600")
            self.send_header("Content-Length", str(len(png)))
            self.end_headers()
            self.wfile.write(png)
        elif path == "/api/themes":
            self.send_json({"themes": list(THEMES.keys()), "default": DEFAULT_THEME})
        else:
            self.send_json({"error": "not found"}, 404)


if __name__ == "__main__":
    print(f"rewindcraft running at http://localhost:{PORT}")
    if not HAS_PIL:
        print("note: Pillow not installed, /card/<user>.png disabled "
              "(pip install pillow to enable)")
    HTTPServer((HOST, PORT), Handler).serve_forever()
