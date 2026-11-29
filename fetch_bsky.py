import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

# اکانت‌های فعال و معتبر هوش مصنوعی، ابزارهای رایگان، ویدیوسازها و متن‌باز در Bluesky
AI_HANDLES = [
    "simonwillison.net",
    "huggingface.co",
    "ollama.com",
    "replicate.com",
    "runwayml.bsky.social",
    "stabilityai.bsky.social",
    "mistralai.bsky.social",
    "anthropic.com",
    "openai.com",
    "deepmind.bsky.social",
    "perplexity.ai",
    "cursor.com",
    "vercel.com",
    "github.com",
    "producthunt.com",
    "techcrunch.com",
    "theverge.com",
    "arstechnica.com",
    "404media.co",
    "bensbites.bsky.social",
]

AI_FILTER = re.compile(
    r"\b(ai|llm|gpt|claude|gemini|deepseek|qwen|llama|mistral|sora|veo|kling|runway|flux|"
    r"midjourney|comfyui|video|image|open[- ]?source|github|mcp|agent|free|trial|credits?|api|model|release|launch)\b",
    re.I,
)
MIN_LIKES = 5
MAX_AGE_HOURS = 48
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json",
}

def get_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))

def post_json(url, payload):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={**HEADERS, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))

def extract_image(embed):
    if not isinstance(embed, dict):
        return ""
    if "images" in embed and embed["images"]:
        return embed["images"][0].get("fullsize") or embed["images"][0].get("thumb") or ""
    if "external" in embed and isinstance(embed["external"], dict):
        return embed["external"].get("thumb") or ""
    if "media" in embed:
        return extract_image(embed["media"])
    return ""

def parse_iso(dt_str):
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        return datetime.now(timezone.utc)

def fetch_author_posts(handle):
    params = urllib.parse.urlencode({"actor": handle, "limit": 15, "filter": "posts_no_replies"})
    url = f"https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?{params}"
    data = get_json(url)
    return [entry.get("post") for entry in data.get("feed", []) if isinstance(entry.get("post"), dict)]

def fetch_search_with_auth():
    handle = os.environ.get("BSKY_HANDLE", "").strip()
    password = os.environ.get("BSKY_APP_PASSWORD", "").strip()
    if not handle or not password:
        return []
    session = post_json("https://bsky.social/xrpc/com.atproto.server.createSession", {"identifier": handle, "password": password})
    token = session.get("accessJwt", "")
    if not token:
        return []
    auth_headers = {**HEADERS, "Authorization": f"Bearer {token}"}
    queries = [
        "free API AI",
        "free credits LLM",
        "AI video generator free",
        "Kling OR Veo OR Sora OR Runway OR Flux",
        "open source LLM github",
    ]
    posts = []
    for q in queries:
        try:
            params = urllib.parse.urlencode({"q": q, "sort": "latest", "limit": 20})
            data = get_json(f"https://bsky.social/xrpc/app.bsky.feed.searchPosts?{params}", headers=auth_headers)
            posts.extend(data.get("posts", []))
        except Exception as e:
            print(f"Auth search failed ({q}): {e}")
    return posts

def main():
    cutoff = datetime.now(timezone.utc) - timedelta(hours=MAX_AGE_HOURS)
    raw_posts = []

    for handle in AI_HANDLES:
        try:
            raw_posts.extend(fetch_author_posts(handle))
        except Exception as e:
            print(f"Author fetch failed ({handle}): {e}")

    raw_posts.extend(fetch_search_with_auth())

    seen = {}
    for p in raw_posts:
        uri = p.get("uri", "")
        if not uri or uri in seen:
            continue
        likes = int(p.get("likeCount") or 0)
        if likes < MIN_LIKES:
            continue
        rec = p.get("record") or {}
        text = (rec.get("text") or "").strip()
        if len(text) < 40 or not AI_FILTER.search(text):
            continue
        pub_date = parse_iso(rec.get("createdAt", ""))
        if pub_date < cutoff:
            continue
        author_handle = (p.get("author") or {}).get("handle") or "user"
        rkey = uri.split("/")[-1]
        seen[uri] = {
            "user": author_handle,
            "text": text,
            "likes": likes,
            "rts": int(p.get("repostCount") or 0),
            "link": f"https://bsky.app/profile/{author_handle}/post/{rkey}",
            "pub_date": pub_date,
            "image": extract_image(p.get("embed")),
        }

    items = sorted(seen.values(), key=lambda x: x["pub_date"], reverse=True)[:40]
    rss_items = []
    for it in items:
        first_line = it["text"].split("\n")[0][:140]
        title = escape(f"@{it['user']}: {first_line}")
        desc = escape(f"{it['text']}\n\n❤️ {it['likes']} likes · 🔁 {it['rts']} reposts")
        link = escape(it["link"])
        pub = format_datetime(it["pub_date"])
        media = f'\n      <media:content url="{escape(it["image"])}" medium="image" />' if it["image"] else ""
        rss_items.append(
            f"""    <item>
      <title>{title}</title>
      <link>{link}</link>
      <guid isPermaLink="true">{link}</guid>
      <pubDate>{pub}</pubDate>
      <description>{desc}</description>{media}
    </item>"""
        )

    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
  <channel>
    <title>Bluesky AI Viral Radar</title>
    <link>https://bsky.app</link>
    <description>Viral AI news, free APIs, video tools and open source from Bluesky</description>
    <lastBuildDate>{format_datetime(datetime.now(timezone.utc))}</lastBuildDate>
{chr(10).join(rss_items)}
  </channel>
</rss>
"""
    with open("bsky-ai-radar.xml", "w", encoding="utf-8") as f:
        f.write(rss_xml)
    print(f"Saved {len(items)} posts to bsky-ai-radar.xml")

if __name__ == "__main__":
    main()
