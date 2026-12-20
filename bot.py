import io
import os
import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image
from atproto import Client, models
from google import genai

# 1. Konfigurasi
RSS_URL = os.environ["X_RSS_URL"] or "https://xcancel.com/infoBMKG/rss"
LAST_ID_FILE = "last_id.txt"

ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# 2. Ambil feed RSS dengan User-Agent browser agar tidak diblokir
headers = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}
res = requests.get(RSS_URL, headers=headers, timeout=30)
feed = feedparser.parse(res.content)

if not feed.entries:
    print("Tidak ada tweet ditemukan di RSS. Cek kembali URL RSS kamu.")
    exit(0)

latest_entry = feed.entries[0]
tweet_id = latest_entry.get("id", latest_entry.get("link", ""))
raw_title = latest_entry.get("title", "")
raw_html = latest_entry.get("summary", "") or latest_entry.get("description", "")

# 3. Cegah duplikat posting
last_id = ""
if os.path.exists(LAST_ID_FILE):
    with open(LAST_ID_FILE, "r") as f:
        last_id = f.read().strip()

if tweet_id == last_id:
    print("Belum ada tweet baru. Lewati posting.")
    exit(0)

# 4. Ekstrak teks bersih & URL gambar pertama dari HTML RSS
soup = BeautifulSoup(raw_html, "html.parser")
tweet_text = raw_title if raw_title else soup.get_text(" ", strip=True)

image_url = None
# Cek tag <img> di dalam isi RSS
img_tag = soup.find("img")
if img_tag and img_tag.get("src"):
    image_url = img_tag["src"]

# Cadangan: cek media_content atau enclosures (jika format RSS mendukungnya)
if not image_url and latest_entry.get("media_content"):
    image_url = latest_entry.media_content[0].get("url")
if not image_url and latest_entry.get("enclosures"):
    for enc in latest_entry.enclosures:
        if "image" in enc.get("type", ""):
            image_url = enc.get("href")
            break

print("Tweet baru:", tweet_text)
print("URL gambar:", image_url)

# 5. Olah teks dengan Gemini AI
prompt = f"""
Ubah informasi dari tweet berikut menjadi 1 postingan singkat untuk Bluesky dalam Bahasa Indonesia yang santai, informatif, dan menarik.
Tweet asli: "{tweet_text}"

Aturan wajib:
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

# 6. Unduh & kompres gambar (jika ada) agar aman di bawah 1 MB Bluesky
img_data = None
aspect_ratio = None
if image_url:
    try:
        img_res = requests.get(image_url, headers=headers, timeout=30)
        if img_res.status_code == 200:
            img = Image.open(io.BytesIO(img_res.content)).convert("RGB")
            width, height = img.size
            aspect_ratio = models.AppBskyEmbedDefs.AspectRatio(width=width, height=height)

            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=85, optimize=True)
            img_data = buffer.getvalue()

            # Jika masih > 950 KB, turunkan kualitas otomatis
            if len(img_data) > 950_000:
                buffer = io.BytesIO()
                img.save(buffer, format="JPEG", quality=65, optimize=True)
                img_data = buffer.getvalue()

            print(f"Gambar siap diunggah ({len(img_data) // 1024} KB)")
    except Exception as e:
        print("Gagal mengunduh gambar, lanjut posting teks saja:", e)

# 7. Posting ke Bluesky
bsky_client = Client()
bsky_client.login(os.environ["BLUESKY_HANDLE"], os.environ["BLUESKY_APP_PASSWORD"])

if img_data:
    post = bsky_client.send_image(
        text=isi_postingan,
        image=img_data,
        image_alt=tweet_text[:200],
        image_aspect_ratio=aspect_ratio,
    )
    print("Berhasil posting teks + gambar! URI:", post.uri)
else:
    post = bsky_client.send_post(text=isi_postingan)
    print("Berhasil posting teks saja! URI:", post.uri)

# 8. Simpan ID tweet terakhir
with open(LAST_ID_FILE, "w") as f:
    f.write(tweet_id)
