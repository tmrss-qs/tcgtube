#!/usr/bin/env python3
"""Classify enriched videos into The Vault's four TCG buckets.

Input:  data/enriched.json            -> data/labels.json  {video_id: {"bucket", "game"}}
        data/openings.json (mode `openings`) -> data/labels_openings.json {video_id: {"keep", "game"}}

Buckets (Tom's pivot, 29 Nov 2026):
  learn    — learn the TCG: how to play, rules, deckbuilding, strategy, card evaluation
  openings — pack / box / case openings and box breaks
  play     — real-life (PAPER) play: tournament coverage, feature matches, table games
  culture  — culture & stories: essays, lore, history, comedy, finance, collecting, news
  drop     — digital-client gameplay (MTGO/Arena/TCG Live/Master Duel), music videos,
             and anything not about trading card games

LLM: Nous Portal free model via the Hermes OAuth credential in ~/.hermes/auth.json.
Resumable: already-labelled IDs are skipped, progress is saved per batch.
"""
import json
import os
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
OUT = os.path.join(DATA, "labels.json")
API = "https://inference-api.nousresearch.com/v1/chat/completions"
MODEL = os.environ.get("VAULT_MODEL", "upstage/solar-mini4:free")
BATCH = 40
WORKERS = int(os.environ.get("VAULT_WORKERS", "4"))

BUCKETS = {"learn", "openings", "play", "culture", "drop"}
GAMES = {"MTG", "Pokemon", "Yu-Gi-Oh", "Lorcana", "FAB", "Riftbound", "One Piece",
         "Digimon", "Other TCG", "General"}

PROMPT = """You label YouTube videos for a site that curates trading card game (TCG) videos.
For each numbered video, choose ONE bucket and ONE game.

Buckets:
- learn: teaches you to play better — how to play, rules, deckbuilding, deck techs, strategy, card evaluation, beginner guides
- openings: opening packs / booster boxes / collector boxes / cases / box breaks, pull videos
- play: an actual recorded game or match played with PAPER cards — tournament coverage, feature matches, pro tour/GP rounds, recorded table games, commander/EDH gameplay episodes
- culture: essays, lore, history, documentaries, comedy, sketches, parodies, web series, highlight/bug/cheating clips, famous moments, card-combo curiosities, finance/market talk, collecting, sleeves/storage/accessories, news, trailers, podcasts, interviews
- drop: gameplay on a DIGITAL client (MTGO, MTG Arena, Pokemon TCG Live/PTCGO, Master Duel, Duel Links, Hearthstone, Cockatrice, Untap), music videos, or anything NOT about trading card games

Games: MTG, Pokemon, Yu-Gi-Oh, Lorcana, FAB (Flesh and Blood), Riftbound, One Piece, Digimon, Other TCG, General (multiple/none)

Reply with exactly one line per video, format: N|bucket|game
No other text.

Videos:
"""


OPENINGS_PROMPT = """These YouTube videos come from pack-opening channels. For each numbered video decide:
- keep: it opens trading card game product (packs, booster boxes, ETBs, collector boxes, tins, cases, box breaks) for MTG, Pokemon, Yu-Gi-Oh, Lorcana, Flesh and Blood, Riftbound, One Piece, Digimon, Dragon Ball or another TCG. Japanese/Chinese product is fine if the title is in English.
- drop: sports cards, Marvel/Topps/Panini, toys, Pop Mart/blind boxes, giveaways or contests, channel news/announcements, gameplay, or a title not in English.

Reply with exactly one line per video, format: N|keep|game  or  N|drop|-
game is one of: MTG, Pokemon, Yu-Gi-Oh, Lorcana, FAB, Riftbound, One Piece, Digimon, Other TCG
No other text.

Videos:
"""
OPENINGS_OUT = os.path.join(DATA, "labels_openings.json")


def label_openings_batch(batch):
    msg = OPENINGS_PROMPT + "\n".join(f"{i + 1}. {r['title']} | channel: {r['channel']}"
                                         for i, r in enumerate(batch))
    out = {}
    for ln in chat(msg).splitlines():
        m = re.match(r"\s*(\d+)\s*\|\s*(keep|drop)\s*\|\s*(.*?)\s*$", ln, re.I)
        if m and 1 <= int(m[1]) <= len(batch):
            g = m[3].strip()
            out[batch[int(m[1]) - 1]["video_id"]] = {
                "keep": m[2].lower() == "keep", "game": g if g in GAMES else "Other TCG"}
    return out


def token():
    with open(os.path.expanduser("~/.hermes/auth.json")) as fh:
        return json.load(fh)["providers"]["nous"]["agent_key"]


def chat(msg):
    body = json.dumps({"model": MODEL, "temperature": 0, "max_tokens": 1500,
                       "messages": [{"role": "user", "content": msg}]}).encode()
    for attempt in range(5):
        try:
            req = urllib.request.Request(API, data=body, headers={
                "Authorization": "Bearer " + token(), "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read())["choices"][0]["message"].get("content") or ""
        except Exception as ex:  # noqa: BLE001 — retry anything transient
            print(f"  retry {attempt + 1}: {ex}", flush=True)
            time.sleep(5 * (attempt + 1))
    return ""


def line(i, r):
    why = re.sub(r"\s+", " ", r.get("why") or "")[:140]
    subs = ",".join(r["subreddits"] if isinstance(r["subreddits"], list) else r["subreddits"])
    return f"{i}. {r['title']} | channel: {r['channel']} | subs: {subs} | reddit: {why}"


def label_batch(batch):
    msg = PROMPT + "\n".join(line(i + 1, r) for i, r in enumerate(batch))
    out = {}
    for ln in chat(msg).splitlines():
        m = re.match(r"\s*(\d+)\s*\|\s*([a-z]+)\s*\|\s*(.+?)\s*$", ln)
        if not m:
            continue
        n, b, g = int(m[1]), m[2].lower(), m[3].strip()
        if 1 <= n <= len(batch) and b in BUCKETS:
            out[batch[n - 1]["video_id"]] = {"bucket": b, "game": g if g in GAMES else "General"}
    return out


def main():
    # `classify.py openings` labels the YouTube openings source with its own keep/drop prompt;
    # plain `classify.py [limit]` labels the Reddit-vouched set into the four buckets.
    openings_mode = len(sys.argv) > 1 and sys.argv[1] == "openings"
    if openings_mode:
        sys.argv.pop(1)
    global OUT
    if openings_mode:
        recs, OUT = json.load(open(os.path.join(DATA, "openings.json"))), OPENINGS_OUT
    else:
        recs = json.load(open(os.path.join(DATA, "enriched.json")))
    fn = label_openings_batch if openings_mode else label_batch
    labels = json.load(open(OUT)) if os.path.exists(OUT) else {}
    todo = [r for r in recs if r["video_id"] not in labels]
    if len(sys.argv) > 1:  # optional limit for sampling
        todo = todo[: int(sys.argv[1])]
    print(f"{len(labels):,} labelled, {len(todo):,} to go, model={MODEL}", flush=True)
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
    done = 0
    with ThreadPoolExecutor(WORKERS) as ex:
        for res in ex.map(fn, batches):
            labels.update(res)
            done += 1
            if done % 10 == 0 or done == len(batches):
                with open(OUT, "w") as fh:
                    json.dump(labels, fh)
                print(f"  {done}/{len(batches)} batches, {len(labels):,} labelled", flush=True)
    with open(OUT, "w") as fh:
        json.dump(labels, fh)


if __name__ == "__main__":
    main()
