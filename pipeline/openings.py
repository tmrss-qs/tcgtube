#!/usr/bin/env python3
"""Second source for the Openings bucket: YouTube engagement, not Reddit vouches.

Reddit almost never vouches for pack openings (~365 vouched, max 16 vouches), so
openings get their own pipeline:

1. Discover opening channels: search.list (order=viewCount) for opening queries
   per game. A channel counts as an "opening channel" when it shows up with
   >= MIN_HITS opening videos across the searches.
2. Depth: walk each opening channel's uploads playlist (cheap: 1 unit/50 videos),
   keep titles that look like openings.
3. Rank: videos.list stats -> engagement score = like_rate * log10(views),
   with minimum views and no Shorts.

Output: data/openings.json — same record shape as enriched.json, plus
        source="youtube", likes, comments, engagement. `vouchers` = 0.
Quota: 100 units per search; 18 queries x 2 durations ≈ 3,600 of the 10k/day.
"""
import json
import math
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
YT_TOKEN = os.path.expanduser("~/.hermes/scripts/yt_token.py")
API = "https://www.googleapis.com/youtube/v3/"

QUERIES = {
    "MTG": ["collector booster box opening", "mtg booster box opening",
            "magic the gathering play booster box opening", "mtg vintage booster box opening",
            "secret lair opening mtg", "mtg collector booster opening"],
    "Pokemon": ["pokemon booster box opening", "pokemon elite trainer box opening",
                "pokemon vintage pack opening", "pokemon booster bundle opening"],
    "Yu-Gi-Oh": ["yugioh booster box opening", "yugioh vintage box opening"],
    "Lorcana": ["lorcana booster box opening"],
    "FAB": ["flesh and blood booster box opening"],
    "Riftbound": ["riftbound booster box opening", "riftbound pack opening"],
    "One Piece": ["one piece card game booster box opening"],
    "Digimon": ["digimon card game booster box opening"],
}
OPENING_RX = re.compile(
    r"\bopen(ing|s|ed)?\b|unbox|box break|case break|\bbreak\b|booster box|collector box|"
    r"collector booster|\bETB\b|elite trainer|\bpacks?\b|pulls?\b|cracking|bundle|display|"
    r"secret lair|god pack|chase", re.I)
NOT_OPENING_RX = re.compile(r"\bgameplay\b|deck ?tech|\bvs\.?\b|tier list|price|investing|"
                            r"should you buy|worth (it )?to buy|top \d+ cards", re.I)
MIN_HITS = 2          # opening videos in search results before a channel is "known"
MAX_UPLOAD_PAGES = 10  # 500 most recent uploads per channel
MIN_VIEWS = 5000
MIN_DURATION_S = 60


def token():
    return subprocess.check_output(["python3", YT_TOKEN]).decode().strip()


CACHE_PATH = os.path.join(DATA, "openings_cache.json")
CACHE = json.load(open(CACHE_PATH)) if os.path.exists(CACHE_PATH) else {}
_dirty = 0


def get(path, **params):
    global _dirty
    q = urllib.parse.urlencode(params)
    key = path + "?" + q
    if key in CACHE:
        return CACHE[key]
    out = _get(path, q)
    if out:
        CACHE[key] = out
        _dirty += 1
        if _dirty % 25 == 0:
            json.dump(CACHE, open(CACHE_PATH, "w"))
    return out


def _get(path, q):
    for attempt in range(4):
        try:
            req = urllib.request.Request(API + path + "?" + q,
                                         headers={"Authorization": "Bearer " + TOKEN})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as ex:
            body = ex.read().decode()[:300]
            if ex.code == 403 and "quota" in body.lower():
                raise SystemExit("YouTube quota exhausted: " + body)
            print(f"  HTTP {ex.code} on {path}: {body}", flush=True)
            time.sleep(3 * (attempt + 1))
        except Exception as ex:  # noqa: BLE001
            print(f"  retry {path}: {ex}", flush=True)
            time.sleep(3 * (attempt + 1))
    return {}


def iso_s(d):
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    return int(m[1] or 0) * 3600 + int(m[2] or 0) * 60 + int(m[3] or 0) if m else 0


def looks_like_opening(title):
    return bool(OPENING_RX.search(title)) and not NOT_OPENING_RX.search(title)


def main():
    global TOKEN
    TOKEN = token()
    hits, chan_game, chan_name = Counter(), {}, {}
    ids = set()
    for game, qs in QUERIES.items():
        for q in qs:
          for dur in ("medium", "long"):
            d = get("search", part="snippet", q=q, type="video", order="viewCount",
                    videoDuration=dur, maxResults=50, relevanceLanguage="en")
            n = 0
            for it in d.get("items", []):
                sn = it["snippet"]
                if looks_like_opening(sn["title"]):
                    ids.add(it["id"]["videoId"])
                    hits[sn["channelId"]] += 1
                    chan_game.setdefault(sn["channelId"], Counter())[game] += 1
                    chan_name[sn["channelId"]] = sn["channelTitle"]
                    n += 1
            print(f"search [{game}] {q!r} ({dur}): {n} openings", flush=True)
    known = [c for c, n in hits.items() if n >= MIN_HITS]
    print(f"{len(known)} opening channels (>= {MIN_HITS} hits) of {len(hits)} seen", flush=True)

    # uploads playlists for depth
    for i in range(0, len(known), 50):
        d = get("channels", part="contentDetails", id=",".join(known[i:i + 50]), maxResults=50)
        for it in d.get("items", []):
            up = it["contentDetails"]["relatedPlaylists"]["uploads"]
            page, tok = 0, None
            while page < MAX_UPLOAD_PAGES:
                kw = dict(part="snippet", playlistId=up, maxResults=50)
                if tok:
                    kw["pageToken"] = tok
                p = get("playlistItems", **kw)
                for pi in p.get("items", []):
                    t = pi["snippet"]["title"]
                    if looks_like_opening(t):
                        ids.add(pi["snippet"]["resourceId"]["videoId"])
                tok = p.get("nextPageToken")
                page += 1
                if not tok:
                    break
        json.dump(CACHE, open(CACHE_PATH, "w"))
        print(f"  uploads walked for {min(i + 50, len(known))}/{len(known)} channels; {len(ids):,} ids", flush=True)

    # stats
    recs, ids = [], sorted(ids)
    for i in range(0, len(ids), 50):
        d = get("videos", part="snippet,contentDetails,statistics", id=",".join(ids[i:i + 50]),
                maxResults=50)
        for v in d.get("items", []):
            st, sn = v.get("statistics", {}), v["snippet"]
            views, likes = int(st.get("viewCount", 0)), int(st.get("likeCount", 0))
            dur = iso_s(v["contentDetails"].get("duration"))
            if views < MIN_VIEWS or dur < MIN_DURATION_S or not likes:
                continue
            like_rate = likes / views
            game = (chan_game.get(sn["channelId"]) or Counter({"General": 1})).most_common(1)[0][0]
            recs.append({
                "video_id": v["id"], "title": sn["title"], "channel": sn["channelTitle"],
                "published": sn["publishedAt"][:10], "duration_s": dur, "views": views,
                "likes": likes, "comments": int(st.get("commentCount", 0)),
                "category": sn.get("categoryId"), "vouchers": 0, "mentions": 0,
                "subreddits": [], "why": "", "source": "youtube", "game_hint": game,
                "engagement": round(like_rate * math.log10(views) * 100, 3),
            })
    json.dump(CACHE, open(CACHE_PATH, "w"))
    recs.sort(key=lambda r: -r["engagement"])
    with open(os.path.join(DATA, "openings.json"), "w") as fh:
        json.dump(recs, fh, ensure_ascii=False)
    print(f"wrote {len(recs):,} openings from {len(known)} channels", flush=True)
    for r in recs[:15]:
        print(f"  {r['engagement']:6.2f} {r['views']:>9,}v  {r['title'][:60]} | {r['channel']}")


if __name__ == "__main__":
    main()
