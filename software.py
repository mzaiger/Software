#!/usr/bin/env python3
"""Software Board data builder.

Pulls rankings from three free, no-key sources and writes JSON for index.html.

For each source the board builds ONE top-100 list for the last 12 months, plus an all-time top 100:
  * 12 Months  = that top-100 list
  * 1/2/3/6 Months = only the items from that list that launched in that period
    (each item keeps its rank in the 12-month top 100)
  * All        = the all-time top 100

  github  -> data/github.json   most stars
  steam   -> data/steam.json    most played right now (Steam's Most Played chart, top 100 only)
  itunes  -> data/itunes.json   Apple top free chart (position)

  console -> data/console.json  console games not on Steam, IGDB "Playing" popularity (needs Twitch keys)

Usage:  python software.py [all|github|steam|itunes|console]
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

WINDOWS = [1, 2, 3, 6, 12]          # months; the 12-month list is the base. Rank key "0" is the All window (any launch date)
TOP_N = 100
DATA_DIR = "data"
STATE_DIR = "state"
UA = {"User-Agent": "software-board/1.0 (+https://github.com)"}

GITHUB_MIN_STARS = int(os.environ.get("GITHUB_MIN_STARS", "100"))             # repos with fewer stars are left out
STEAM_DETAIL_BUDGET = int(os.environ.get("STEAM_DETAIL_BUDGET", "250"))      # Steam store lookups per run (cached afterwards)
ITUNES_CHART_SIZE = int(os.environ.get("ITUNES_CHART_SIZE", "200"))          # chart positions read from Apple

NOW = datetime.now(timezone.utc)


def cutoff(months):
    return (NOW - timedelta(days=round(months * 30.44))).strftime("%Y-%m-%d")


def get_json(url, params=None, headers=None, retries=3, pause=3):
    h = dict(UA)
    if headers:
        h.update(headers)
    last = None
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, headers=h, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                last = f"HTTP {r.status_code}"
                time.sleep(pause * (attempt + 1))
                continue
            if r.status_code == 403 and "rate limit" in r.text.lower():
                last = "HTTP 403 rate limit"
                time.sleep(20 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            last = str(e)
            time.sleep(pause * (attempt + 1))
    raise RuntimeError(f"GET {url} failed: {last}")


def clip(text, n=500):
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0]
    return cut.rstrip(",.;:-") + "…"


def save(name, source, metric_label, items):
    os.makedirs(DATA_DIR, exist_ok=True)
    out = {
        "source": source,
        "metric": metric_label,
        "updated": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "items": items,
    }
    with open(os.path.join(DATA_DIR, name), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"  wrote data/{name}: {len(items)} items")


# --------------------------------------------------------------------------- GitHub
def fetch_github():
    """Two searches: top 100 repos created in the last 12 months, and the all-time top 100."""
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")      # optional; the Actions runner supplies one automatically
    if token:
        headers["Authorization"] = f"Bearer {token}"

    def search(q):
        data = get_json("https://api.github.com/search/repositories",
                        params={"q": q, "sort": "stars", "order": "desc", "per_page": TOP_N}, headers=headers)
        time.sleep(7 if not token else 2)       # unauthenticated search allows 10 requests a minute
        return (data.get("items") or [])[:TOP_N]

    items = {}

    def upsert(repo):
        key = repo["full_name"]
        if key not in items:
            owner = repo.get("owner") or {}
            desc = clip(repo.get("description"))
            if not desc and repo.get("topics"):
                desc = "Topics: " + ", ".join(repo["topics"][:6])
            items[key] = {
                "id": key,
                "title": key,
                "desc": desc or "No description provided.",
                # org avatar for org-owned repos; owner avatar otherwise; social card if neither exists
                "image": owner.get("avatar_url") or f"https://opengraph.githubassets.com/1/{key}",
                "date": (repo.get("created_at") or "")[:10],
                "url": repo.get("html_url") or f"https://github.com/{key}",
                "metric": repo.get("stargazers_count", 0),
                "ranks": {},
            }
        items[key]["metric"] = repo.get("stargazers_count", items[key]["metric"])
        return items[key]

    year = search(f"created:>={cutoff(12)} stars:>={GITHUB_MIN_STARS}")
    for i, repo in enumerate(year, 1):
        it = upsert(repo)
        for w in WINDOWS:                       # keep the 12-month rank in every window the repo launched in
            if it["date"] >= cutoff(w):
                it["ranks"][str(w)] = i
    print(f"  github 12 months: {len(year)} repos; in last month: {sum(1 for i in items.values() if '1' in i['ranks'])}")

    alltime = search("stars:>20000")
    for i, repo in enumerate(alltime, 1):
        upsert(repo)["ranks"]["0"] = i
    print(f"  github all time: {len(alltime)} repos")
    save("github.json", "github", "stars", list(items.values()))


# --------------------------------------------------------------------------- iTunes
def _itunes_chart():
    """Apple's top free apps chart. Returns [(position, app_id, name, image, date, desc, url)]."""
    rows = []
    try:
        d = get_json(f"https://itunes.apple.com/us/rss/topfreeapplications/limit={ITUNES_CHART_SIZE}/json")
        for pos, e in enumerate((d.get("feed") or {}).get("entry") or [], 1):
            img = (e.get("im:image") or [{}])[-1].get("label", "")
            rows.append((pos, str(e["id"]["attributes"]["im:id"]), e["im:name"]["label"],
                         re.sub(r"/\d+x\d+bb", "/512x512bb", img),
                         ((e.get("im:releaseDate") or {}).get("label") or "")[:10],
                         (e.get("summary") or {}).get("label", ""),
                         (e.get("id") or {}).get("label", "")))
    except Exception as ex:                        # fall back to the newer feed (top 100 only, no descriptions)
        print(f"  legacy feed failed ({ex}); using the 100-app feed")
        d = get_json("https://rss.applemarketingtools.com/api/v2/us/apps/top-free/100/apps.json")
        for pos, e in enumerate((d.get("feed") or {}).get("results") or [], 1):
            rows.append((pos, str(e["id"]), e.get("name", ""), e.get("artworkUrl100", ""),
                         (e.get("releaseDate") or "")[:10], "", e.get("url", "")))
    return rows


def fetch_itunes():
    chart = _itunes_chart()
    info = {}
    ids = [r[1] for r in chart]
    for i in range(0, len(ids), 150):             # lookup gives the original release date and the full description
        try:
            d = get_json("https://itunes.apple.com/lookup", params={"id": ",".join(ids[i:i + 150]), "country": "us"})
            for r in d.get("results", []):
                info[str(r.get("trackId"))] = r
        except Exception as ex:
            print(f"  lookup batch failed: {ex}")
        time.sleep(1)
    apps = []
    for pos, aid, name, img, date, desc, url in chart:
        r = info.get(aid, {})
        apps.append({
            "id": aid,
            "title": r.get("trackName") or name,
            "desc": clip(r.get("description") or desc) or "No description provided.",
            "image": r.get("artworkUrl512") or img,
            "date": (r.get("releaseDate") or date or "")[:10],
            "url": r.get("trackViewUrl") or url,
            "metric": pos,                         # Apple chart position
            "ranks": {},
        })
    for a in apps[:TOP_N]:                        # All: the top 100 chart positions, any release date
        a["ranks"]["0"] = a["metric"]
    year = [a for a in apps if a["date"] and a["date"] >= cutoff(12)][:TOP_N]     # chart order is already best first
    for i, a in enumerate(year, 1):
        for w in WINDOWS:                         # keep the 12-month rank in every window the app launched in
            if a["date"] >= cutoff(w):
                a["ranks"][str(w)] = i
    print(f"  itunes 12 months: {len(year)} apps in the top {len(chart)}; in last month: {sum(1 for a in year if '1' in a['ranks'])}")
    save("itunes.json", "itunes", "apple ranking", [a for a in apps if a["ranks"]])


# --------------------------------------------------------------------------- Steam
STEAM_DATE_FORMATS = ["%b %d, %Y", "%d %b, %Y", "%B %d, %Y", "%d %B, %Y", "%b %Y", "%B %Y"]


def parse_steam_date(s):
    s = (s or "").strip()
    for f in STEAM_DATE_FORMATS:
        try:
            return datetime.strptime(s, f).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""


def steam_chart():
    """Most played right now: {appid: players}."""
    for url, field in (("https://api.steampowered.com/ISteamChartsService/GetGamesByConcurrentPlayers/v1/", "concurrent_in_game"),
                       ("https://api.steampowered.com/ISteamChartsService/GetMostPlayedGames/v1/", "peak_in_game")):
        try:
            d = get_json(url)
            ranks = (d.get("response") or {}).get("ranks") or []
            out = {int(r["appid"]): int(r.get(field) or r.get("peak_in_game") or 0) for r in ranks}
            if out:
                return out
        except Exception as ex:
            print(f"  steam chart {url.split('/')[-3]} failed: {ex}")
    return {}


def steam_details(appid):
    try:
        d = get_json("https://store.steampowered.com/api/appdetails",
                     params={"appids": appid, "cc": "us", "l": "english"}, retries=2, pause=5)
        e = (d.get(str(appid)) or {})
        if not e.get("success"):
            return {"skip": True}
        g = e["data"]
        rd = g.get("release_date") or {}
        return {
            "name": g.get("name", ""),
            "type": g.get("type", ""),
            "desc": clip(g.get("short_description") or g.get("about_the_game")),
            "image": g.get("header_image", ""),
            "date": "" if rd.get("coming_soon") else parse_steam_date(rd.get("date")),
        }
    except Exception:
        return None


def fetch_steam():
    os.makedirs(STATE_DIR, exist_ok=True)
    cache_path = os.path.join(STATE_DIR, "steam_cache.json")
    try:
        cache = json.load(open(cache_path, encoding="utf-8"))
    except Exception:
        cache = {}

    players = steam_chart()
    print(f"  steam chart: {len(players)} games")
    today = NOW.strftime("%Y-%m-%d")
    oldest = cutoff(12)

    # release date, description and header image come from the store (cached forever once found)
    budget = STEAM_DETAIL_BUDGET
    for a in sorted(players, key=lambda x: -players[x]):
        k = str(a)
        if k in cache or budget <= 0:
            continue
        det = steam_details(a)
        budget -= 1
        if det is not None:
            cache[k] = det
        time.sleep(1.6)                           # the store API allows roughly 200 requests per 5 minutes
    json.dump(cache, open(cache_path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    games = []
    for a, n in players.items():
        c = cache.get(str(a))
        if not c or c.get("skip") or not c.get("name"):      # keep everything on the chart, whatever Steam calls its type
            continue
        games.append({
            "id": str(a),
            "title": c["name"],
            "desc": c.get("desc") or "No description provided.",
            "image": c.get("image") or f"https://cdn.cloudflare.steamstatic.com/steam/apps/{a}/header.jpg",
            "date": c.get("date", ""),
            "url": f"https://store.steampowered.com/app/{a}/",
            "metric": n,
            "ranks": {},
        })
    games.sort(key=lambda g: -g["metric"])
    for i, g in enumerate(games[:TOP_N], 1):      # All: most played right now, any release date
        g["ranks"]["0"] = i
    print(f"  steam all time: {min(len(games), TOP_N)} games")
    year = [g for g in games if g["date"] and oldest <= g["date"] <= today][:TOP_N]
    for i, g in enumerate(year, 1):
        for w in WINDOWS:                         # keep the 12-month rank in every window the game launched in
            if g["date"] >= cutoff(w):
                g["ranks"][str(w)] = i
    print(f"  steam 12 months: {len(year)} games; in last month: {sum(1 for g in year if '1' in g['ranks'])}")
    save("steam.json", "steam", "most played", [g for g in games if g["ranks"]])


# --------------------------------------------------------------------------- Console (IGDB)
CONSOLES = {48: "PS4", 167: "PS5", 49: "Xbox One", 169: "Series X|S", 130: "Switch", 508: "Switch 2"}


def fetch_console():
    """Console games with no Steam listing, ranked by IGDB's "Playing" popularity."""
    cid, secret = os.environ.get("TWITCH_CLIENT_ID"), os.environ.get("TWITCH_CLIENT_SECRET")
    if not (cid and secret):
        print("  TWITCH_CLIENT_ID / TWITCH_CLIENT_SECRET not set; skipping")
        return
    r = requests.post("https://id.twitch.tv/oauth2/token", timeout=30,
                      data={"client_id": cid, "client_secret": secret, "grant_type": "client_credentials"})
    if not r.ok:                                  # don't echo the request, it holds the secret
        raise RuntimeError(f"Twitch login failed: HTTP {r.status_code}")
    headers = dict(UA, **{"Client-ID": cid, "Authorization": "Bearer " + r.json()["access_token"]})

    def igdb(endpoint, query):
        for attempt in range(4):
            time.sleep(0.3 + attempt * 2)         # IGDB allows 4 requests a second
            r = requests.post(f"https://api.igdb.com/v4/{endpoint}", headers=headers, data=query, timeout=30)
            if r.status_code != 429 and r.status_code < 500:
                break
        r.raise_for_status()
        return r.json()

    playing = next(t["id"] for t in igdb("popularity_types", "fields name; limit 100;") if t["name"].lower() == "playing")
    score = {}
    for offset in range(0, 5000, 500):
        rows = igdb("popularity_primitives", f"fields game_id,value; where popularity_type = {playing}; "
                                             f"sort value desc; limit 500; offset {offset};")
        score.update((x["game_id"], x["value"]) for x in rows)
        if len(rows) < 500:
            break
    ids, found = list(score), []
    for i in range(0, len(ids), 500):
        found += igdb("games", "fields name,summary,url,rating,rating_count,first_release_date,cover.image_id,platforms,"
                               "external_games.external_game_source; "
                               f"where id = ({','.join(map(str, ids[i:i + 500]))}) "
                               f"& platforms = ({','.join(map(str, CONSOLES))}) & version_parent = null; limit 500;")

    today, games = NOW.strftime("%Y-%m-%d"), []
    for g in sorted(found, key=lambda g: -score[g["id"]]):
        if any(e.get("external_game_source") == 1 for e in g.get("external_games") or []):     # 1 = Steam
            continue
        ts = g.get("first_release_date")
        date = datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d") if ts else ""
        if date > today:
            continue
        img = (g.get("cover") or {}).get("image_id")
        games.append({
            "id": str(g["id"]),
            "title": g.get("name", ""),
            "desc": clip(g.get("summary")) or "No description provided.",
            "image": f"https://images.igdb.com/igdb/image/upload/t_cover_big_2x/{img}.jpg" if img else "",
            "date": date,
            "url": g.get("url", ""),
            "metric": " · ".join(CONSOLES[p] for p in g.get("platforms", []) if p in CONSOLES),
            "rating": round(g["rating"]) if g.get("rating_count") else None,     # IGDB user rating, 0-100
            "votes": g.get("rating_count", 0),
            "ranks": {},
        })
    if not games:
        raise RuntimeError("IGDB returned no games")
    for i, g in enumerate(games[:TOP_N], 1):
        g["ranks"]["0"] = i
    year = [g for g in games if g["date"] >= cutoff(12)][:TOP_N]
    for i, g in enumerate(year, 1):
        for w in WINDOWS:
            if g["date"] >= cutoff(w):
                g["ranks"][str(w)] = i
    print(f"  console all time: {min(len(games), TOP_N)}; 12 months: {len(year)}")
    save("console.json", "console", "platforms", [g for g in games if g["ranks"]])


# --------------------------------------------------------------------------- main
JOBS = {"github": fetch_github, "steam": fetch_steam, "itunes": fetch_itunes, "console": fetch_console}


def main():
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    names = list(JOBS) if which == "all" else [which]
    failed = []
    for n in names:
        if n not in JOBS:
            sys.exit(f"unknown source {n!r}; use all, github, steam, itunes or console")
        print(f"[{n}]")
        try:
            JOBS[n]()
        except Exception as ex:                   # a failed source keeps its previous JSON file
            print(f"  {n} FAILED: {ex}")
            failed.append(n)
    if failed and len(failed) == len(names):
        sys.exit(1)


if __name__ == "__main__":
    main()
