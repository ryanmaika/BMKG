import io
import json
import os
import feedparser
import requests
from PIL import Image
from atproto import Client, models
from google import genai

# ==========================================
# KONFIGURASI (Silakan ubah sesuai kota kamu)
# ==========================================
STATE_FILE = "state.json"

# Contoh kode adm4 BMKG untuk wilayah DKI Jakarta (Gambir: 31.71.01.1001)
# Cari kode wilayah lain di: https://kodewilayah.id
KODE_WILAYAH_CUACA = "31.71.01.1001"
NAMA_KOTA_CUACA = "Jakarta"

# URL API Resmi & Publik (Gratis)
BMKG_GEMPA_URL = "https://data.bmkg.go.id/DataMKG/TEWS/autogempa.json"
BMKG_IMAGE_BASE = "https://data.bmkg.go.id/DataMKG/TEWS/"
BMKG_CUACA_URL = f"https://api.bmkg.go.id/publik/prakiraan-cuaca?adm4={KODE_WILAYAH_CUACA}"
BMKG_ALERT_RSS = "https://www.bmkg.go.id/alerts/nowcast/id"
# jbd = Jabodetabek, bdg = Bandung, sby = Surabaya, smg = Semarang
BANJIR_API_URL = "https://data.petabencana.id/reports?city=jbd&disaster=flood"

HEADERS = {"User-Agent": "Mozilla/5.0 (Bluesky-InfoBot/1.0)"}

ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    return {"gempa": "", "alert": "", "cuaca": "", "banjir": ""}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def buat_teks_ai(instruksi):
    res = ai_client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=instruksi,
    )
    return res.text.strip()[:295]


def post_ke_bluesky(bsky, teks, img_url=None, img_alt=""):
    if img_url:
        try:
            r = requests.get(img_url, headers=HEADERS, timeout=25)
            if r.status_code == 200:
                img = Image.open(io.BytesIO(r.content)).convert("RGB")
                w, h = img.size
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=85, optimize=True)
                bsky.send_image(
                    text=teks,
                    image=buf.getvalue(),
                    image_alt=img_alt[:200],
                    image_aspect_ratio=models.AppBskyEmbedDefs.AspectRatio(width=w, height=h),
                )
                print("Berhasil posting teks + gambar!")
                return
        except Exception as e:
            print("Gagal unduh gambar, lanjut teks saja:", e)

    bsky.send_post(text=teks)
    print("Berhasil posting teks!")


# Login Bluesky
bsky_client = Client()
bsky_client.login(os.environ["BLUESKY_HANDLE"], os.environ["BLUESKY_APP_PASSWORD"])

state = load_state()
ada_update = False

# ==========================================
# 1. CEK DATA GEMPA TERBARU BMKG (+ Shakemap)
# ==========================================
try:
    r = requests.get(BMKG_GEMPA_URL, headers=HEADERS, timeout=20)
    gempa = r.json()["Infogempa"]["gempa"]
    gempa_id = f"{gempa['Tanggal']} {gempa['Jam']}"

    if gempa_id != state.get("gempa"):
        info = (
            f"Waktu: {gempa_id}\nMagnitudo: {gempa['Magnitude']}\n"
            f"Kedalaman: {gempa['Kedalaman']}\nWilayah: {gempa['Wilayah']}\n"
            f"Potensi: {gempa['Potensi']}\nDirasakan: {gempa.get('Dirasakan', '-')}"
        )
        teks = buat_teks_ai(
            f"Ubah data BMKG ini jadi 1 post peringatan gempa Bluesky (Bahasa Indonesia, maks 300 karakter, sertakan emoji & #InfoBMKG #Gempa):\n{info}"
        )
        img_url = f"{BMKG_IMAGE_BASE}{gempa['Shakemap']}" if gempa.get("Shakemap") else None
        post_ke_bluesky(bsky_client, teks, img_url, f"Shakemap Gempa M{gempa['Magnitude']} {gempa['Wilayah']}")
        state["gempa"] = gempa_id
        ada_update = True
    else:
        print("Gempa: tidak ada data baru.")
except Exception as e:
    print("Error cek gempa:", e)

# ==========================================
# 2. CEK PERINGATAN DINI CUACA EKSTREM BMKG
# ==========================================
try:
    r = requests.get(BMKG_ALERT_RSS, headers=HEADERS, timeout=20)
    feed = feedparser.parse(r.content)
    if feed.entries:
        entry = feed.entries[0]
        alert_id = entry.get("id", entry.get("link", ""))
        if alert_id != state.get("alert"):
            judul = entry.get("title", "")
            ringkasan = entry.get("summary", "")
            teks = buat_teks_ai(
                f"Ubah peringatan dini cuaca BMKG ini jadi 1 post Bluesky yang jelas (Bahasa Indonesia, maks 260 karakter, pakai emoji ⚠️ & #PeringatanDini #BMKG):\n{judul}\n{ringkasan}"
            )
            post_ke_bluesky(bsky_client, teks)
            state["alert"] = alert_id
            ada_update = True
        else:
            print("Peringatan dini: tidak ada data baru.")
except Exception as e:
    print("Error cek peringatan dini:", e)

# ==========================================
# 3. CEK PRAKIRAAN CUACA BMKG (Per 3 Jam)
# ==========================================
try:
    r = requests.get(BMKG_CUACA_URL, headers=HEADERS, timeout=20)
    data_cuaca = r.json()["data"][0]["cuaca"][0][0]
    cuaca_id = data_cuaca["local_datetime"]

    if cuaca_id != state.get("cuaca"):
        info = (
            f"Kota: {NAMA_KOTA_CUACA}\nWaktu: {cuaca_id}\n"
            f"Kondisi: {data_cuaca['weather_desc']}\nSuhu: {data_cuaca['t']}°C\n"
            f"Kelembapan: {data_cuaca['hu']}%\nAngin: {data_cuaca['ws']} km/j"
        )
        teks = buat_teks_ai(
            f"Buat 1 post prakiraan cuaca singkat & ramah untuk Bluesky (Bahasa Indonesia, maks 300 karakter, sertakan emoji cuaca & #Cuaca{NAMA_KOTA_CUACA} #BMKG):\n{info}"
        )
        post_ke_bluesky(bsky_client, teks)
        state["cuaca"] = cuaca_id
        ada_update = True
    else:
        print("Cuaca: belum waktunya update baru.")
except Exception as e:
    print("Error cek cuaca:", e)

# ==========================================
# 4. CEK LAPORAN BANJIR (PetaBencana.id)
# ==========================================
try:
    r = requests.get(BANJIR_API_URL, headers=HEADERS, timeout=20)
    features = r.json().get("result", {}).get("features", [])
    if features:
        laporan = features[0]
        prop = laporan.get("properties", {})
        banjir_id = str(prop.get("pkey", ""))
        if banjir_id and banjir_id != state.get("banjir"):
            teks_laporan = prop.get("text", "Genangan/banjir terdeteksi.")
            waktu = prop.get("created_at", "")
            teks = buat_teks_ai(
                f"Ubah laporan banjir ini jadi 1 post peringatan singkat untuk Bluesky (Bahasa Indonesia, maks 260 karakter, emoji 🌊 & #InfoBanjir):\nWaktu: {waktu}\nLaporan: {teks_laporan}"
            )
            img_url = prop.get("image_url")
            post_ke_bluesky(bsky_client, teks, img_url, f"Laporan banjir: {teks_laporan}")
            state["banjir"] = banjir_id
            ada_update = True
        else:
            print("Banjir: tidak ada laporan baru.")
except Exception as e:
    print("Error cek banjir:", e)

if ada_update:
    save_state(state)
    print("State berhasil diperbarui.")
