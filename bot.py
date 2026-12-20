import io
import os
import re
import feedparser
import requests
from PIL import Image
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

# 3. Cek duplikat
last_id = ""
if os.path.exists(LAST_ID_FILE):
    with open(LAST_ID_FILE, "r") as f:
        last_id = f.read().strip()

if tweet_id == last_id:
    print("Belum ada tweet baru. Lewati posting.")
    exit(0)

print("Tweet baru ditemukan:", tweet_text)

# 4. Cari URL gambar dari entri RSS (jika ada)
image_url = None

# Cek di media_content (umum di RSS XML)
if "media_content" in latest_entry and latest_entry.media_content:
    for media in latest_entry.media_content:
        if "url" in media and (
            media.get("type", "").startswith("image")
            or media.get("medium") == "image"
            or any(ext in media["url"].lower() for ext in [".jpg", ".jpeg", ".png", ".webp"])
        ):
            image_url = media["url"]
            break

# Cek di enclosures jika belum ketemu
if not image_url and "enclosures" in latest_entry and latest_entry.enclosures:
    for enc in latest_entry.enclosures:
        if enc.get("type", "").startswith("image") and "href" in enc:
            image_url = enc["href"]
            break

# Cek tag <img src="..."> di dalam summary/description HTML
if not image_url:
    html_content = latest_entry.get("summary", "") or latest_entry.get("description", "")
    match = re.search(r'<img[^>]+src="([^">]+)"', html_content)
    if match:
        image_url = match.group(1)

print("URL Gambar ditemukan:" if image_url else "Tidak ada gambar di tweet ini.", image_url or "")

# 5. Unduh & kompres gambar agar di bawah batas 1 MB Bluesky
img_data = None
if image_url:
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        res = requests.get(image_url, headers=headers, timeout=30)
        if res.status_code == 200:
            img = Image.open(io.BytesIO(res.content)).convert("RGB")
            # Perkecil dimensi jika terlalu besar
            img.thumbnail((1600, 1600))
            buffer = io.BytesIO()
            quality = 85
            img.save(buffer, format="JPEG", quality=quality, optimize=True)
            # Pastikan ukuran pasti di bawah 950 KB
            while buffer.tell() > 950_000 and quality > 40:
                buffer = io.BytesIO()
                quality -= 10
                img.save(buffer, format="JPEG", quality=quality, optimize=True)
            img_data = buffer.getvalue()
            print(f"Gambar siap diunggah ({len(img_data) // 1024} KB)")
    except Exception as e:
        print("Gagal mengunduh/memproses gambar, lanjut posting teks saja:", e)

# 6. Olah teks dengan Gemini AI
prompt = f"""
Ubah informasi dari tweet berikut menjadi 1 postingan singkat untuk Bluesky dalam Bahasa Indonesia yang santai, informatif, dan menarik.
Tweet asli: "{tweet_text}"

Aturan:
1. Maksimal 250 karakter.
2. Jangan gunakan tanda kutip di awal/akhir.
3. Sertakan 1-2 hashtag relevan.
4. Langsung berikan teks postingannya saja.
"""

response = ai_client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents=prompt,
)
isi_postingan = response.text.strip()[:290]

# 7. Posting ke Bluesky (Teks + Gambar jika ada, atau teks saja)
bsky_client = Client()
bsky_client.login(os.environ["BLUESKY_HANDLE"], os.environ["BLUESKY_APP_PASSWORD"])

if img_data:
    post = bsky_client.send_image(
        text=isi_postingan,
        image=img_data,
        image_alt=tweet_text[:200] or "Gambar dari tweet",
    )
    print("Berhasil posting teks + gambar ke Bluesky! URI:", post.uri)
else:
    post = bsky_client.send_post(text=isi_postingan)
    print("Berhasil posting teks saja ke Bluesky! URI:", post.uri)

# 8. Simpan ID tweet terbaru agar tidak dobel
with open(LAST_ID_FILE, "w") as f:
    f.write(tweet_id)
