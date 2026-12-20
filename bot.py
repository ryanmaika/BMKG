import os
import feedparser
from atproto import Client
from google import genai

# 1. Konfigurasi
RSS_URL = os.environ.get("X_RSS_URL", "https://rss.app/feeds/TW5fnZdsqKp02jyn.xml")
LAST_ID_FILE = "last_id.txt"

ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# 2. Baca tweet terbaru dari RSS
feed = feedparser.parse(RSS_URL)
if not feed.entries:
    print("Tidak ada tweet ditemukan di RSS.")
    exit(0)

latest_entry = feed.entries[0]
tweet_id = latest_entry.get("id", latest_entry.link)
tweet_text = latest_entry.get("title", "") or latest_entry.get("summary", "")

# 3. Cek apakah tweet ini sudah pernah diposting
last_id = ""
if os.path.exists(LAST_ID_FILE):
    with open(LAST_ID_FILE, "r") as f:
        last_id = f.read().strip()

if tweet_id == last_id:
    print("Belum ada tweet baru. Lewati posting.")
    exit(0)

print("Tweet baru ditemukan:", tweet_text)

# 4. Olah dengan Gemini AI (terjemahkan / tulis ulang agar rapi di Bluesky)
prompt = f"""
Ubah informasi dari facebook berikut menjadi 1 postingan singkat untuk Bluesky dalam Bahasa Indonesia yang santai, informatif, dan menarik.
Facebook asli: "{facebook_text}"

Aturan:
1. Maksimal 300 karakter.
2. Jangan gunakan tanda kutip di awal/akhir.
3. Sertakan 1-2 hashtag relevan.
4. Langsung berikan teks postingannya saja.
"""

response = ai_client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents=prompt,
)
isi_postingan = response.text.strip()[:290]

# 5. Posting ke Bluesky
bsky_client = Client()
bsky_client.login(os.environ["BLUESKY_HANDLE"], os.environ["BLUESKY_APP_PASSWORD"])
post = bsky_client.send_post(text=isi_postingan)
print("Berhasil posting ke Bluesky! URI:", post.uri)

# 6. Simpan ID tweet terbaru agar tidak dobel
with open(LAST_ID_FILE, "w") as f:
    f.write(tweet_id)
