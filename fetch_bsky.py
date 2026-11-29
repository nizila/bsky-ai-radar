import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

QUERIES = [
    "free API AI",
    "free credits LLM",
    "free trial AI no credit card",
    "AI video generator free",
    "Kling OR Veo OR Sora OR Runway OR Hailuo OR Seedance",
    "Flux OR Midjourney OR Ideogram OR ComfyUI free",
    "open source LLM github",
    "new year OR holiday AI deal free",
    "Claude OR DeepSeek OR Gemini OR OpenAI",
]
MIN_LIKES = 20

def fetch_posts(query):
    params = urllib.parse.urlencode({"q": query, "sort": "latest", "limit": 25})
    url = f"https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "AIRadar/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8")).get("posts", [])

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

def main():
    seen = {}
    for q in QUERIES:
        try:
            for p in fetch_posts(q):
                uri = p.get("uri", "")
                if not uri or uri in seen:
                    continue
                likes = int(p.get("likeCount") or 0)
                if likes < MIN_LIKES:
                    continue
                rec = p.get("record") or {}
                text = (rec.get("text") or "").strip()
                if len(text) < 40:
                    continue
                handle = (p.get("author") or {}).get("handle") or "user"
                rkey = uri.split("/")[-1]
                seen[uri] = {
                    "user": handle,
                    "text": text,
                    "likes": likes,
                    "rts": int(p.get("repostCount") or 0),
                    "link": f"https://bsky.app/profile/{handle}/post/{rkey}",
                    "pub_date": parse_iso(rec.get("createdAt", "")),
                    "image": extract_image(p.get("embed")),
                }
        except Exception as e:
            print(f"Query failed ({q}): {e}")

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
