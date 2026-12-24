# Software Board

A static board of new software, ranked four ways, in the same style as the Movie Board. Everything uses **free APIs** (only the Console tab needs keys, see Setup). GitHub Actions fetch the data daily and commit it as JSON, and `index.html` (GitHub Pages) reads those files.

| Source | Ranked by | Date shown | API |
|---|---|---|---|
| GitHub | Most stars | Repo created | `api.github.com/search/repositories` (`created:>=`, `sort=stars`) |
| Steam | Most played (players in game now) | Game release date | `ISteamChartsService` (Most Played chart), store `appdetails` |
| App Store | Apple ranking (Top Free Apps chart position) | App release date | `itunes.apple.com/.../topfreeapplications` feed and `itunes.apple.com/lookup` |
| Console | IGDB "Playing" popularity, games with no Steam link | Game release date | `api.igdb.com/v4` (`popularity_primitives`, `games`) |

## Files

| File | What it is |
|---|---|
| `index.html`, `style.css`, `app.js`, `favicon.svg` | The page: markup, styles, script, icon (keep all four together) |
| `software.py` | Does all the work: `python software.py all` (or `github`, `steam`, `itunes`, `console`) |
| `.github/workflows/software-daily.yml` | Daily at 06:17 UTC; also runnable from the Actions tab |
| `data/github.json`, `steam.json`, `itunes.json`, `console.json` | One file per source |
| `state/steam_cache.json` | Steam release date, description and header image per game, so each is looked up once |
| `requirements.txt` | `requests` |

## The page

* **Source:** GitHub, Steam, App Store, Console.
* **Time frame:** each source gets one **top 100 for the last 12 months** plus an **all-time top 100**. **12 Months** shows that whole list. **1, 2, 3, 6 Months** show only the items from that list that launched in that period, and each keeps its rank in the 12-month top 100 (a 1 month view can show #34 or #71). **All** is the all-time top 100 (most-starred repos, most-played Steam games right now, Apple chart top 100, console games IGDB users are playing most).
* **Links:** every item links to its own page (GitHub repo, Steam store page, App Store page, IGDB game page) from the title, the image, and an Open button (tiles) or Link column (rows).
* **Layout:** Tiles or Rows. **Sort:** Ranking or Newest. Tick the ★ on any item to pin it in a **Favorites** box at the top (like SlickDealsTracker). Favorites are kept in your browser, shown for the selected source, and stay even after an item leaves the window; **Clear** empties that source's box.
* **Bottom of each tile (next to the date):** stars, players now, Apple chart position, or (Console) IGDB user rating out of 100 and vote count. Console tiles also list their consoles under the title.
* **Images:** GitHub owner avatar (org avatar for org repos; GitHub's social card if there is no avatar), Steam header image, App Store app icon, IGDB cover art. The IGDB button icon is `https://igdb.com/favicon.ico`.
* **Descriptions:** GitHub repo description (falls back to its topics, then "No description provided."), Steam short description, App Store description, IGDB summary.

## JSON format

`data/<source>.json`: `{"source", "metric", "updated", "items": [...]}`. Each item:

| Field | Meaning |
|---|---|
| `id`, `title`, `desc`, `image`, `url`, `date` | Identity, summary, image, link and launch date (`YYYY-MM-DD`) |
| `metric` | Stars, players in game, Apple chart position, or (Console) the list of consoles |
| `ranks` | `{"1": 4, "3": 9, "0": 2, ...}` (`0` = All) its rank in the 12-month top 100, stored under every window it launched in (a missing window means it did not launch in that period); `0` is the all-time rank |

Console items also have `rating` (IGDB user rating, 0-100, `null` if unrated) and `votes`.

## Setup

1. Put these files in a new GitHub repo named `software`.
2. **Settings > Actions > General > Workflow permissions:** Read and write.
3. **Settings > Pages:** deploy from the main branch, root folder.
4. For the Console tab, register an app at `dev.twitch.tv/console/apps` (your Twitch account needs two-factor authentication) with redirect URL `http://localhost` and client type Confidential. Add its ID and secret under **Settings > Secrets and variables > Actions** as `TWITCH_CLIENT_ID` and `TWITCH_CLIENT_SECRET`.
5. **Actions** tab: run *Update software rankings*.

GitHub, Steam and App Store need no secrets. Without the two Twitch secrets, the Console job is skipped. The workflow passes the built-in `GITHUB_TOKEN` only to raise GitHub's search limit; the script works without it.

Run locally: `pip install -r requirements.txt`, `python software.py all` (set the two Twitch variables to include Console), then `python -m http.server` and open `http://localhost:8000`.

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `STEAM_DETAIL_BUDGET` | 250 | Steam store lookups per run (results are cached, so the first runs fill in gradually) |
| `ITUNES_CHART_SIZE` | 200 | Chart positions read from Apple |
| `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET` | none | IGDB login for the Console tab |
| `GITHUB_MIN_STARS` | 100 | New repos with fewer stars are left out of the month windows |

## Limits and notes

* **A source that fails keeps its previous JSON file**, and the other sources still update.
* **Apple:** only apps inside the chart can appear, so short windows can have few apps. The ranking shown is the real chart position, which can be above 100 because 200 positions are read.
* **Steam:** only games on Steam's Most Played chart (top 100 by players right now) are used. The 12-month list is the games on that chart released in the last year, so it holds well under 100 and the 1 to 6 month views are smaller still. The first run looks up each game's release date and description (about 3 minutes); later runs only look up newcomers.
* **Console:** PS4, PS5, Xbox One, Series X|S, Switch and Switch 2. Candidates are IGDB's 5,000 games with the highest "Playing" score, so short windows can be thin. A Steam game can slip through if IGDB has no Steam link for it, and the ranking reflects IGDB users, not console player counts.
* **GitHub:** `created_at` is the repo creation date, not necessarily when the software launched.
* The Steam and Apple endpoints are not formally documented. The script, Console included, was tested against mock responses only, so check the first workflow run's log.
