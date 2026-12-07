import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

PUBLIC_API = "https://public.api.bsky.app/xrpc"
AUTH_API = "https://bsky.social/xrpc"

SEED_HANDLES = [
    "simonwillison.net",
    "404media.co",
    "theverge.com",
    "techcrunch.com",
    "wired.com",
    "arstechnica.com",
    "karpathy.bsky.social",
    "emollick.bsky.social",
    "hardmaru.bsky.social",
]

# Dynamic discovery queries for Bluesky Algorithmic Custom Feeds (For You / Community Feeds)
ALGORITHMIC_FEED_TOPICS = [
    "AI",
    "Machine Learning",
    "Cybersecurity",
    "Open Source",
]

GLOBAL_SEARCH_QUERIES = [
    "free AI API",
    "free LLM tokens",
    "free AI credits",
    "openrouter free",
    "free AI video generator",
    "free AI image generator",
    "AI video free trial",
    "ComfyUI workflow",
    "Kling OR Veo OR Sora OR Wan2",
    "uncensored LLM",
    "abliterated model",
    "open source AI model",
    "AI trick OR prompt trick",
    "MCP server github",
    "Claude Code OR OpenCode",
    "jailbreak LLM",
    "prompt injection",
    "AI pentest OR bug bounty",
]

MIN_LIKES_AUTHOR = 8
MIN_LIKES_GLOBAL = 10
MIN_LIKES_ALGO_FEED = 12
MAX_POSTS = 50


def http_json(url, data=None, token=None):
    headers = {"User-Agent": "bsky-ai-radar/2.2", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_auth_token():
    handle = os.environ.get("BSKY_HANDLE", "").strip()
    password = os.environ.get("BSKY_APP_PASSWORD", "").strip()
    if not handle or not password:
        print("INFO: BSKY_HANDLE or BSKY_APP_PASSWORD not set; skipping global search.")
        return None
    try:
        res = http_json(
            f"{AUTH_API}/com.atproto.server.createSession",
            data={"identifier": handle, "password": password},
        )
        print(f"AUTH OK: logged in as {res.get('handle', handle)}")
        return res.get("accessJwt")
    except Exception as e:
        print(f"AUTH FAILED: {e}")
        return None


def discover_algorithmic_feeds():
    uris = []
    seen = set()
    for topic in ALGORITHMIC_FEED_TOPICS:
        try:
            qs = urllib.parse.urlencode({"query": topic, "limit": 2})
            data = http_json(f"{PUBLIC_API}/app.bsky.unspecced.getPopularFeedGenerators?{qs}")
            for gen in data.get("feeds") or []:
                uri = gen.get("uri")
                if uri and uri not in seen:
                    seen.add(uri)
                    uris.append((gen.get("displayName") or topic, uri))
        except Exception as e:
            print(f"Feed discovery failed ({topic}): {e}")
    return uris[:6]


def extract_post_item(post):
    record = post.get("record") or {}
    text = (record.get("text") or "").strip()
    if len(text) < 35:
        return None
    author = post.get("author") or {}
    handle = author.get("handle") or "unknown"
    uri = post.get("uri") or ""
    rkey = uri.rsplit("/", 1)[-1] if "/" in uri else ""
    if not rkey:
        return None

    likes = int(post.get("likeCount") or 0)
    reposts = int(post.get("repostCount") or 0)
    created_raw = record.get("createdAt") or ""
    try:
        dt = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
    except Exception:
        dt = datetime.now(timezone.utc)

    image_url = ""
    embed = post.get("embed") or {}
    images = embed.get("images") or (embed.get("media") or {}).get("images") or []
    if images and isinstance(images[0], dict):
        image_url = images[0].get("thumb") or images[0].get("fullsize") or ""
    elif isinstance(embed.get("external"), dict):
        image_url = embed["external"].get("thumb") or ""
        ext_uri = embed["external"].get("uri") or ""
        if ext_uri and ext_uri not in text:
            text = f"{text}\n{ext_uri}"

    first_line = text.splitlines()[0].strip()[:140]
    return {
        "id": uri,
        "title": f"@{handle}: {first_line}",
        "link": f"https://bsky.app/profile/{handle}/post/{rkey}",
        "description": f"{text}\n\n❤️ {likes} likes · 🔁 {reposts} reposts",
        "pubDate": dt,
        "image": image_url,
        "score": likes + 2 * reposts,
    }


def main():
    collected = {}
    token = get_auth_token()

    # 1. Bluesky Algorithmic Custom Feeds (For You / Community Feeds)
    algo_feeds = discover_algorithmic_feeds()
    print(f"Discovered {len(algo_feeds)} algorithmic feeds: {[name for name, _ in algo_feeds]}")
    for feed_name, feed_uri in algo_feeds:
        try:
            qs = urllib.parse.urlencode({"feed": feed_uri, "limit": 15})
            data = http_json(f"{PUBLIC_API}/app.bsky.feed.getFeed?{qs}")
            for entry in data.get("feed") or []:
                post = entry.get("post") or {}
                if int(post.get("likeCount") or 0) < MIN_LIKES_ALGO_FEED:
                    continue
                item = extract_post_item(post)
                if item:
                    collected[item["id"]] = item
        except Exception as e:
            print(f"Algorithmic feed fetch failed ({feed_name}): {e}")

    # 2. Global viral search across all of Bluesky (if authenticated)
    if token:
        for q in GLOBAL_SEARCH_QUERIES:
            try:
                qs = urllib.parse.urlencode({"q": q, "sort": "top", "limit": 12, "lang": "en"})
                data = http_json(f"{AUTH_API}/app.bsky.feed.searchPosts?{qs}", token=token)
                for post in data.get("posts") or []:
                    if int(post.get("likeCount") or 0) < MIN_LIKES_GLOBAL:
                        continue
                    item = extract_post_item(post)
                    if item:
                        collected[item["id"]] = item
            except Exception as e:
                print(f"Global search failed ({q}): {e}")

    # 3. Seed author feeds
    for handle in SEED_HANDLES:
        try:
            qs = urllib.parse.urlencode({"actor": handle, "limit": 10, "filter": "posts_no_replies"})
            data = http_json(f"{PUBLIC_API}/app.bsky.feed.getAuthorFeed?{qs}")
            for entry in data.get("feed") or []:
                if entry.get("reason"):
                    continue
                post = entry.get("post") or {}
                if int(post.get("likeCount") or 0) < MIN_LIKES_AUTHOR:
                    continue
                item = extract_post_item(post)
                if item:
                    collected[item["id"]] = item
        except Exception as e:
            print(f"Author fetch failed ({handle}): {e}")

    items = sorted(collected.values(), key=lambda x: x["pubDate"], reverse=True)[:MAX_POSTS]
    now_rfc = format_datetime(datetime.now(timezone.utc))

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">',
        "  <channel>",
        "    <title>Bluesky AI Viral Radar</title>",
        "    <link>https://bsky.app</link>",
        "    <description>Global viral AI news, algorithmic feeds, free APIs, uncensored models, tricks, security and open source from Bluesky</description>",
        f"    <lastBuildDate>{escape(now_rfc)}</lastBuildDate>",
    ]
    for it in items:
        lines.append("    <item>")
        lines.append(f"      <title>{escape(it['title'])}</title>")
        lines.append(f"      <link>{escape(it['link'])}</link>")
        lines.append(f'      <guid isPermaLink="true">{escape(it["link"])}</guid>')
        lines.append(f"      <pubDate>{escape(format_datetime(it['pubDate']))}</pubDate>")
        lines.append(f"      <description>{escape(it['description'])}</description>")
        if it["image"]:
            lines.append(f'      <media:content url="{escape(it["image"])}" medium="image" />')
        lines.append("    </item>")
    lines.append("  </channel>")
    lines.append("</rss>")

    with open("bsky-ai-radar.xml", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Saved {len(items)} posts to bsky-ai-radar.xml")


if __name__ == "__main__":
    main()
