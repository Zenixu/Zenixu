#!/usr/bin/env python3
"""Generate Omori White Space profile cards (PNG) from live GitHub data.

Runs in GitHub Actions daily. Black on white only, hand-drawn feel:
sketchy borders, Caveat + Gaegu fonts, door + hanging bulb.
"""
import io
import json
import math
import os
import random
import re
import urllib.request
from datetime import date, datetime, timedelta, timezone

import cairosvg
from PIL import Image, ImageDraw, ImageFont

USER = "Zenixu"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUT = os.path.join(os.path.dirname(__file__), "..", "assets")
CACHE = os.path.join(os.path.dirname(__file__), ".cache")
INK = (17, 17, 17)
GRAY = (85, 85, 85)
LIGHT = (221, 221, 221)
S = 2  # supersample


def fetch(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data)
    req.add_header("User-Agent", "zenixu-profile-cards")
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def fetch_json(url, data=None):
    return json.loads(fetch(url, data=data, headers={"Accept": "application/vnd.github+json"}))


# ---------------------------------------------------------------- fonts/icons
def cached(name, url):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(fetch(url))
    return path


def font(name, size):
    urls = {
        "caveat": "https://github.com/google/fonts/raw/main/ofl/caveat/Caveat%5Bwght%5D.ttf",
        "gaegu": "https://github.com/google/fonts/raw/main/ofl/gaegu/Gaegu-Regular.ttf",
        "gaegu-bold": "https://github.com/google/fonts/raw/main/ofl/gaegu/Gaegu-Bold.ttf",
    }
    return ImageFont.truetype(cached(name + ".ttf", urls[name]), size * S)


def icon(name, px):
    """Simple Icons glyph, forced black, as RGBA image."""
    raw = cached(f"icon-{name}.svg", f"https://cdn.simpleicons.org/{name}").encode() \
        if False else open(cached(f"icon-{name}.svg", f"https://cdn.simpleicons.org/{name}"), "rb").read()
    svg = re.sub(rb'fill="#[0-9A-Fa-f]+"', b'fill="#111111"', raw)
    png = cairosvg.svg2png(bytestring=svg, output_width=px * S, output_height=px * S)
    return Image.open(io.BytesIO(png)).convert("RGBA")


# ------------------------------------------------------------------- drawing
def sketch_rect(d, box, width=3, seed=1, radius=14):
    """Hand-drawn-ish rounded rectangle: jittered polyline."""
    rng = random.Random(seed)
    x0, y0, x1, y1 = [v * S for v in box]
    r = radius * S
    pts = []
    corners = []
    for cx, cy, a0 in [(x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                       (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)]:
        for k in range(5):
            a = math.radians(a0 + k * 22.5)
            corners.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    for i in range(len(corners)):
        ax, ay = corners[i]
        bx, by = corners[(i + 1) % len(corners)]
        steps = max(2, int(math.hypot(bx - ax, by - ay) / (46 * S)))
        for t in range(steps):
            f = t / steps
            pts.append((ax + (bx - ax) * f + rng.uniform(-0.55, 0.55) * S,
                        ay + (by - ay) * f + rng.uniform(-0.55, 0.55) * S))
    d.line(pts + [pts[0]], fill=INK, width=width * S, joint="curve")


def card(w, h, seed=1):
    img = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([4 * S, 4 * S, (w - 4) * S, (h - 4) * S], radius=16 * S, fill=(255, 255, 255, 255))
    sketch_rect(d, (5, 5, w - 5, h - 5), seed=seed)
    return img, d


def text(d, xy, s, fnt, fill=INK, anchor="la", spacing=0):
    x, y = xy[0] * S, xy[1] * S
    if spacing:
        if anchor == "ma":
            x -= (text_w(d, s, fnt, spacing) * S) / 2
        for ch in s:
            d.text((x, y), ch, font=fnt, fill=fill, anchor="la")
            x += d.textlength(ch, font=fnt) + spacing * S
    else:
        d.text((x, y), s, font=fnt, fill=fill, anchor=anchor)


def text_w(d, s, fnt, spacing=0):
    return (d.textlength(s, font=fnt) + spacing * S * max(0, len(s) - 1)) / S


def save(img, name):
    os.makedirs(OUT, exist_ok=True)
    img.save(os.path.join(OUT, name))
    print("wrote", name, img.size)


# ---------------------------------------------------------------------- data
def github_data():
    user = fetch_json(f"https://api.github.com/users/{USER}")
    repos = fetch_json(f"https://api.github.com/users/{USER}/repos?per_page=100")
    stars = sum(r["stargazers_count"] for r in repos)
    since = user["created_at"][:4]

    days = {}   # date -> contribution count, last 12 months
    total = None
    if TOKEN:
        q = {"query": """query($login:String!){user(login:$login){
            contributionsCollection{contributionCalendar{totalContributions
            weeks{contributionDays{date contributionCount}}}}}}""",
             "variables": {"login": USER}}
        try:
            resp = fetch_json("https://api.github.com/graphql", data=json.dumps(q).encode())
            cal = resp["data"]["user"]["contributionsCollection"]["contributionCalendar"]
            total = cal["totalContributions"]
            for wk in cal["weeks"]:
                for day in wk["contributionDays"]:
                    days[date.fromisoformat(day["date"])] = day["contributionCount"]
        except Exception as e:  # keep cards alive without contribution data
            print("graphql failed:", e)
    if not days:  # fallback: public events (recent only)
        try:
            for ev in fetch_json(f"https://api.github.com/users/{USER}/events/public?per_page=100"):
                dt = datetime.fromisoformat(ev["created_at"].replace("Z", "+00:00")).date()
                days[dt] = days.get(dt, 0) + 1
        except Exception as e:
            print("events failed:", e)
    return user, repos, stars, since, days, total


def streaks(days):
    today = datetime.now(timezone.utc).date()
    cur, d = 0, today
    if days.get(d, 0) == 0:
        d -= timedelta(days=1)
    while days.get(d, 0) > 0:
        cur += 1
        d -= timedelta(days=1)
    best, run, prev = 0, 0, None
    for d in sorted(days):
        run = run + 1 if prev and (d - prev).days == 1 and days[d] > 0 else (1 if days[d] > 0 else 0)
        best = max(best, run)
        prev = d
    active = sum(1 for v in days.values() if v > 0)
    return cur, best, active


def personality(days, best_streak):
    if not days:
        return "The Dreamer", "still dreaming, still building"
    weekend = sum(v for d, v in days.items() if d.weekday() >= 5)
    total = sum(days.values()) or 1
    active_ratio = sum(1 for v in days.values() if v > 0) / max(1, len(days))
    if best_streak >= 21:
        return "The Marathoner", f"{best_streak} days in a row at best"
    if weekend / total > 0.42:
        return "The Weekend Wanderer", "the dream gets busy on weekends"
    if active_ratio < 0.18:
        return "The Phantom", "appears, builds, vanishes"
    return "The Dreamer", "still dreaming, still building"


def _exp_cdf(x):
    return 1 - 2 ** (-x)


def _log_normal_cdf(x):
    return x / (1 + x)


def official_rank(commits, prs, issues, reviews, stars, followers):
    """github-readme-stats calculateRank, verbatim formula."""
    medians = {"commits": 250, "prs": 50, "issues": 25, "reviews": 2, "stars": 50, "followers": 10}
    weights = {"commits": 2, "prs": 3, "issues": 1, "reviews": 1, "stars": 4, "followers": 1}
    total_weight = sum(weights.values())
    score = (
        weights["commits"] * _exp_cdf(commits / medians["commits"])
        + weights["prs"] * _exp_cdf(prs / medians["prs"])
        + weights["issues"] * _exp_cdf(issues / medians["issues"])
        + weights["reviews"] * _exp_cdf(reviews / medians["reviews"])
        + weights["stars"] * _log_normal_cdf(stars / medians["stars"])
        + weights["followers"] * _log_normal_cdf(followers / medians["followers"])
    ) / total_weight
    percentile = (1 - score) * 100
    levels = ["S", "A+", "A", "B+", "B", "C+", "C", "D"]
    thresholds = [1, 12.5, 25, 37.5, 50, 62.5, 75, 87.5, 100]
    grade = next(lv for lv, th in zip(levels, thresholds) if percentile <= th)
    return grade, percentile


def rank_inputs(user, stars):
    """Counts the official formula needs, from GitHub search + GraphQL."""
    def search_count(q):
        try:
            return fetch_json(f"https://api.github.com/search/issues?q={q}&per_page=1")["total_count"]
        except Exception as e:
            print("search failed", q, e)
            return 0
    prs = search_count(f"author:{USER}+type:pr")
    issues = search_count(f"author:{USER}+type:issue")
    commits, reviews = 0, 0
    try:
        commits = fetch_json(
            f"https://api.github.com/search/commits?q=author:{USER}&per_page=1")["total_count"]
    except Exception as e:
        print("commit search failed", e)
    if TOKEN:
        q = {"query": """query($login:String!){user(login:$login){
            contributionsCollection{totalPullRequestReviewContributions}}}""",
             "variables": {"login": USER}}
        try:
            resp = fetch_json("https://api.github.com/graphql", data=json.dumps(q).encode())
            reviews = resp["data"]["user"]["contributionsCollection"]["totalPullRequestReviewContributions"]
        except Exception as e:
            print("reviews graphql failed", e)
    print(f"rank inputs commits={commits} prs={prs} issues={issues} reviews={reviews} "
          f"stars={stars} followers={user['followers']}")
    return official_rank(commits, prs, issues, reviews, stars, user["followers"])


# --------------------------------------------------------------------- cards
def banner():
    img, d = card(880, 340, seed=11)
    text(d, (42, 30), "GITHUB.COM/ZENIXU", font("gaegu", 16), spacing=3)
    label = "● OPEN TO COLLABORATION"
    f = font("gaegu", 16)
    w = text_w(d, label, f, 2)
    sketch_rect(d, (880 - 42 - w - 30, 24, 880 - 42, 58), width=2, seed=5, radius=10)
    text(d, (880 - 42 - w - 15, 30), label, f, spacing=2)
    text(d, (40, 52), "Zennrch", font("caveat", 104))
    text(d, (42, 168), "Full-Stack Developer", font("gaegu-bold", 27))
    text(d, (42, 204), "Building digital worlds, one line at a time.", font("gaegu", 21), fill=(51, 51, 51))
    text(d, (42, 232), "TypeScript, React, Next.js - and whatever the dream needs.", font("gaegu", 21), fill=(51, 51, 51))
    pill = "Backend Dev @ Kantin Skoolia"
    f = font("gaegu", 19)
    sketch_rect(d, (42, 268, 42 + text_w(d, pill, f) + 34, 302), width=2, seed=7, radius=16)
    text(d, (59, 273), pill, f)
    # hanging bulb + white door
    d.line([672 * S, 6 * S, 672 * S, 66 * S], fill=INK, width=2 * S)
    d.ellipse([650 * S, 66 * S, 694 * S, 110 * S], outline=INK, width=3 * S, fill=(255, 255, 255))
    sketch_rect(d, (726, 128, 836, 334), width=3, seed=9, radius=3)
    d.ellipse([806 * S, 222 * S, 820 * S, 236 * S], outline=INK, width=3 * S)
    save(img, "banner.png")


def stats(user, stars, since, days, total, cur=0, best=0):
    img, d = card(432, 360, seed=21)
    text(d, (36, 28), f"GITHUB · SINCE {since}", font("gaegu", 15), spacing=3)
    big = total if total is not None else user["public_repos"]
    text(d, (34, 54), f"{big:,}", font("caveat", 80))
    text(d, (36, 146), "contributions, last 12 months" if total is not None else "public repositories",
         font("gaegu", 21))
    grade, percentile = rank_inputs(user, stars)
    sketch_rect(d, (326, 56, 396, 148), width=2, seed=25, radius=10)
    text(d, (361, 62), grade, font("caveat", 52), anchor="ma")
    text(d, (361, 116), "RATING", font("gaegu", 13), fill=GRAY, anchor="ma", spacing=1)
    text(d, (361, 132), f"top {percentile:.1f}%", font("gaegu", 12), fill=GRAY, anchor="ma")
    # monthly bars, last 12 months
    today = datetime.now(timezone.utc).date()
    months = []
    y, m = today.year, today.month
    for _ in range(12):
        months.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    months.reverse()
    vals = [sum(v for dte, v in days.items() if (dte.year, dte.month) == ym) for ym in months]
    peak = max(vals) or 1
    base, top = 262, 188
    bw = (432 - 72 - 11 * 8) / 12
    for i, ((yy, mm), v) in enumerate(zip(months, vals)):
        x = 36 + i * (bw + 8)
        h = max(4, (base - top) * v / peak)
        box = [x * S, (base - h) * S, (x + bw) * S, base * S]
        if v == peak and v > 0:
            d.rectangle(box, fill=INK)
        else:
            d.rectangle(box, outline=INK, width=2 * S)
        text(d, (x + bw / 2, base + 5), "JFMAMJJASOND"[mm - 1], font("gaegu", 13), fill=GRAY, anchor="ma")
    d.line([36 * S, base * S, 396 * S, base * S], fill=INK, width=2 * S)
    cells = [("REPOSITORIES", user["public_repos"]), ("STARS EARNED", stars), ("FOLLOWERS", user["followers"])]
    cw = (432 - 72 - 2 * 12) / 3
    for i, (label, val) in enumerate(cells):
        x = 36 + i * (cw + 12)
        sketch_rect(d, (x, 292, x + cw, 340), width=2, seed=30 + i, radius=8)
        text(d, (x + 12, 299), label, font("gaegu", 12), fill=GRAY, spacing=1)
        text(d, (x + 12, 313), str(val), font("gaegu-bold", 26))
    save(img, "stats.png")


def dreamer(days, cur, best, active):
    img, d = card(432, 360, seed=41)
    name, note = personality(days, best)
    text(d, (36, 28), "WHITE SPACE · LAST 12 MONTHS", font("gaegu", 15), spacing=3)
    words = name.split(" ", 1)
    text(d, (34, 52), words[0], font("caveat", 60))
    second = words[1] if len(words) > 1 else ""
    size = 76
    while size > 30 and text_w(d, second, font("caveat", size)) > 432 - 64:
        size -= 4
    text(d, (34, 106), second, font("caveat", size))
    text(d, (36, 190), "coding personality", font("gaegu", 20))
    f = font("gaegu", 19)
    w = text_w(d, note, f)
    d.rounded_rectangle([36 * S, 218 * S, (36 + w + 36) * S, 252 * S], radius=17 * S, fill=INK)
    text(d, (54, 224), note, f, fill=(255, 255, 255))
    text(d, (36, 264), f"streak {cur} days now - best {best} - active {active} days",
         font("gaegu", 18), fill=(51, 51, 51))
    # dot heatmap: last 26 weeks
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=26 * 7 - 1)
    peak = max(days.values()) if days else 1
    for i in range(26 * 7):
        dte = start + timedelta(days=i)
        col, row = i // 7, i % 7
        v = days.get(dte, 0)
        fill = LIGHT if v == 0 else (INK if v >= peak * 0.55 else (136, 136, 136))
        x, y = 37 + col * 13.9, 296 + row * 9
        d.ellipse([x * S, y * S, (x + 8) * S, (y + 8) * S], fill=fill)
    save(img, "personality.png")
    return name, note


def tech():
    img, d = card(880, 252, seed=51)
    text(d, (42, 24), "Tech stack", font("caveat", 48))
    rows = [("BUILD", ["typescript", "javascript", "react", "nextdotjs", "nodedotjs",
                       "go", "flutter", "python", "tailwindcss", "postgresql"]),
            ("DAILY TOOLS", ["git", "github", "fedora", "figma", "vercel", "supabase"])]
    y = 92
    for label, names in rows:
        text(d, (42, y + 8), label, font("gaegu", 15), fill=GRAY, spacing=2)
        x = 190
        for n in names:
            img.paste(icon(n, 44), (x * S, y * S), icon(n, 44))
            x += 62
        y += 76
    save(img, "tech.png")


def section_header(title, name, seed):
    img, d = card(880, 84, seed=seed)
    text(d, (42, 18), title, font("caveat", 46))
    save(img, name)


def social():
    section_header("Social", "social-header.png", 61)
    items = [("instagram", "Instagram", "@aruthtale"), ("tiktok", "TikTok", "@aruthtale"),
             ("github", "GitHub", "@Zenixu"), ("discord", "Discord", "aruthtale")]
    for i, (ic, name, handle) in enumerate(items):
        img, d = card(432, 92, seed=70 + i)
        img.paste(icon(ic, 36), (26 * S, 28 * S), icon(ic, 36))
        text(d, (82, 20), name, font("gaegu-bold", 25))
        text(d, (82, 52), handle, font("gaegu", 19), fill=GRAY)
        save(img, f"social-{ic}.png")


def work():
    section_header("Selected work", "work-header.png", 81)
    items = [("arutha", "Arutha", "Pendamping refleksi harian dengan Soul Arbiter.", "NEXT.JS \u00b7 SUPABASE"),
             ("arwatcher", "ArWatcher", "Nonton bareng privat, playback sinkron + chat.", "NEXT.JS \u00b7 SOCKET.IO"),
             ("arnest", "ArNest", "Keuangan pribadi offline-first, data lokal utama.", "NEXT.JS \u00b7 CAPACITOR"),
             ("kantin", "Kantin Skoolia", "Backend kantin sekolah, PKL di PT ASQI.", "JAVA \u00b7 SPRING BOOT")]
    for i, (slug, name, desc, tags) in enumerate(items):
        img, d = card(432, 116, seed=90 + i)
        text(d, (28, 16), name, font("gaegu-bold", 27))
        text(d, (28, 52), desc, font("gaegu", 17), fill=(51, 51, 51))
        text(d, (28, 82), tags, font("gaegu", 12), fill=GRAY, spacing=2)
        save(img, f"work-{slug}.png")


def findme():
    img, d = card(880, 168, seed=101)
    text(d, (440, 22), "Find me", font("caveat", 46), anchor="ma")
    text(d, (440, 84), "aruthtales.my.id  •  rchibnu.aruthtales.my.id  •  aruthtale@gmail.com",
         font("gaegu", 21), anchor="ma")
    text(d, (440, 122), "- you have been living here for as long as you can remember. -",
         font("gaegu", 18), fill=GRAY, anchor="ma")
    save(img, "findme.png")


def main():
    user, repos, stars, since, days, total = github_data()
    cur, best, active = streaks(days)
    print(f"repos={user['public_repos']} stars={stars} followers={user['followers']} "
          f"total={total} streak cur={cur} best={best} active={active}")
    banner()
    stats(user, stars, since, days, total, cur, best)
    dreamer(days, cur, best, active)
    tech()
    social()
    work()
    findme()


if __name__ == "__main__":
    main()
