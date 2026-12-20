import io
import json
import os
import feedparser
import requests
from datetime import datetime, timezone, timedelta
from PIL import Image
from atproto import Client, models
from google import genai

# =========================================================
# KONFIGURASI UTAMA
# =========================================================
STATE_FILE = "state.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (Bluesky-BMKG-InfoBot/2.0)"}

# URL Data Publik Resmi (Real-time)
BMKG_GEMPA_URL = "https://data.bmkg.go.id/DataMKG/TEWS/autogempa.json"
BMKG_IMAGE_BASE = "https://data.bmkg.go.id/DataMKG/TEWS/"
BMKG_ALERT_RSS = "https://www.bmkg.go.id/alerts/nowcast/id"

# Daftar Kota Besar Indonesia untuk Rotasi Prakiraan Cuaca (API resmi BMKG adm4)
KOTA_CUACA = [
    {"nama": "Jakarta", "adm4": "31.71.01.1001"},
    {"nama": "Bandung", "adm4": "32.73.01.1001"},
    {"nama": "Surabaya", "adm4": "35.78.01.1001"},
    {"nama": "Semarang", "adm4": "33.74.01.1001"},
    {"nama": "Yogyakarta", "adm4": "34.71.01.1001"},
    {"nama": "Medan", "adm4": "12.71.01.1001"},
    {"nama": "Makassar", "adm4": "73.71.01.1001"},
    {"nama": "Denpasar", "adm4": "51.71.01.1001"},
    {"nama": "Balikpapan", "adm4": "64.71.01.1001"},
    {"nama": "Jayapura", "adm4": "91.71.01.1001"},
]

# Daftar Kode Kota untuk PetaBencana.id (Banjir Nasional)
KOTA_BANJIR = [
    {"kode": "jbd", "nama": "Jabodetabek"},
    {"kode": "bdg", "nama": "Bandung"},
    {"kode": "sby", "nama": "Surabaya"},
    {"kode": "smg", "nama": "Semarang"},
]

# Daftar Topik Buletin Khusus (Diposting bergiliran setiap kali bot jalan)
TOPIK_BULETIN = [
    {
        "nama": "Prediksi Iklim & Musim",
        "tag": "#IklimBMKG #InfoMusim",
        "instruksi": (
            "Buat 1 post singkat buletin Prediksi Iklim & Musim Indonesia "
            "(mencakup transisi awal musim kemarau/hujan, curah hujan bulanan, dan indeks presipitasi). "
            "Beri catatan singkat untuk memantau rilis bulanan resmi di bmkg.go.id."
        ),
    },
    {
        "nama": "Kualitas Udara & Indeks UV",
        "tag": "#KualitasUdara #IndeksUV",
        "instruksi": (
            "Buat 1 post singkat pemantauan Kualitas Udara & Indeks UV "
            "(penjelasan singkat konsentrasi PM2.5/PM10, kimia air hujan, dan tips aman paparan sinar UV). "
            "Arahkan pembaca mengecek angka real-time di situs resmi BMKG."
        ),
    },
    {
        "nama": "Perubahan Iklim",
        "tag": "#PerubahanIklim #BMKG",
        "instruksi": (
            "Buat 1 post singkat edukasi/pemantauan Perubahan Iklim "
            "(tren suhu rata-rata, anomali iklim, dan dampak gas rumah kaca di Indonesia)."
        ),
    },
    {
        "nama": "Kekeringan Meteorologis & Cuaca Penerbangan",
        "tag": "#InfoKekeringan #CuacaPenerbangan",
        "instruksi": (
            "Buat 1 post singkat gabungan tentang pemantauan Hari Tanpa Hujan (HTH)/peringatan dini kekeringan "
            "serta informasi cuaca penerbangan (METAR/TAF, angin lapisan atas, dan Volcanic Ash Advisory/debu vulkanik)."
        ),
    },
    {
        "nama": "Cuaca Maritim & Rob",
        "tag": "#CuacaMaritim #InfoNelayan",
        "instruksi": (
            "Buat 1 post singkat peringatan Cuaca Maritim untuk pelayaran & nelayan "
            "(tinggi gelombang laut, kecepatan angin perairan, arus laut, dan kewaspadaan banjir pesisir/rob). "
            "Sertakan pengingat cek maritim.bmkg.go.id sebelum melaut."
        ),
    },
    {
        "nama": "Tanda Waktu Nasional & Astronomi",
        "tag": "#TandaWaktu #AstronomiBMKG",
        "instruksi": (
            "Buat 1 post singkat tentang Tanda Waktu Nasional (WIB, WITA, WIT) dan informasi astronomi "
            "(fase bulan, potensi gerhana, atau pengamatan hilal)."
        ),
    },
    {
        "nama": "Geofisika Potensial & Seismologi Teknik",
        "tag": "#Geofisika #SeismologiTeknik",
        "instruksi": (
            "Buat 1 post singkat tentang pemantauan Geofisika Potensial (magnet bumi & gravitasi) "
            "dan Seismologi Teknik (manfaat peta tingkat guncangan/shakemap serta analisis kerentanan seismik wilayah)."
        ),
    },
]

# =========================================================
# INISIALISASI CLIENT
# =========================================================
ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

bsky_handle = os.environ["BLUESKY_HANDLE"].strip().lstrip("@")
bsky_password = os.environ["BLUESKY_APP_PASSWORD"].strip()
print(f"Login Bluesky sebagai: '{bsky_handle}' (panjang password: {len(bsky_password)})")

bsky_client = Client()
bsky_client.login(bsky_handle, bsky_password)


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    return {
        "gempa": "",
        "alert": "",
        "banjir": {},
        "cuaca_index": 0,
        "buletin_index": 0,
        "last_cuaca_date": "",
        "last_buletin_date": "",
    }


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def buat_teks_ai(prompt):
    res = ai_client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
    )
    return res.text.strip()[:295]


def post_ke_bluesky(teks, img_url=None, img_alt=""):
    if img_url:
        try:
            r = requests.get(img_url, headers=HEADERS, timeout=25)
            if r.status_code == 200:
                img = Image.open(io.BytesIO(r.content)).convert("RGB")
                w, h = img.size
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=85, optimize=True)
                bsky_client.send_image(
                    text=teks,
                    image=buf.getvalue(),
                    image_alt=img_alt[:200],
                    image_aspect_ratio=models.AppBskyEmbedDefs.AspectRatio(width=w, height=h),
                )
                print("Berhasil posting teks + gambar!")
                return
        except Exception as e:
            print("Gagal unduh gambar, lanjut teks saja:", e)

    bsky_client.send_post(text=teks)
    print("Berhasil posting teks!")


# Waktu WIB saat ini
WIB = timezone(timedelta(hours=7))
sekarang_wib = datetime.now(WIB)
slot_jam = sekarang_wib.strftime("%Y-%m-%d %H")  # 1x per jam untuk rotasi cuaca/buletin

state = load_state()
ada_update = False

# =========================================================
# 1. GEMPA TERBARU + SHAKEMAP (Nasional - Real-time)
# =========================================================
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
            f"Ubah data BMKG ini jadi 1 post peringatan gempa Bluesky (Bahasa Indonesia, maks 260 karakter, emoji 🚨 & #InfoBMKG #Gempa):\n{info}"
        )
        img_url = f"{BMKG_IMAGE_BASE}{gempa['Shakemap']}" if gempa.get("Shakemap") else None
        post_ke_bluesky(teks, img_url, f"Shakemap Gempa M{gempa['Magnitude']} {gempa['Wilayah']}")
        state["gempa"] = gempa_id
        ada_update = True
    else:
        print("Gempa: belum ada data baru.")
except Exception as e:
    print("Error cek gempa:", e)

# =========================================================
# 2. PERINGATAN DINI CUACA EKSTREM (Nasional - Real-time)
# =========================================================
try:
    r = requests.get(BMKG_ALERT_RSS, headers=
