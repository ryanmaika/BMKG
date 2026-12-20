import io
import json
import os
import urllib.parse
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
HEADERS = {"User-Agent": "Mozilla/5.0 (Bluesky-BMKG-InfoBot/2.1)"}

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

# Daftar Topik Buletin Khusus (Dilengkapi prompt visual untuk peta/ilustrasi)
TOPIK_BULETIN = [
    {
        "nama": "Prediksi Iklim & Musim",
        "tag": "#IklimBMKG #InfoMusim",
        "instruksi": (
            "Buat 1 post singkat buletin Prediksi Iklim & Musim Indonesia "
            "(transisi awal musim kemarau/hujan, curah hujan bulanan, dan indeks presipitasi). "
            "Beri catatan singkat untuk memantau rilis bulanan resmi di bmkg.go.id."
        ),
        "visual": "clean flat satellite map illustration of Indonesia archipelago showing green and blue rainfall climate zones, meteorological style, no text",
    },
    {
        "nama": "Kualitas Udara & Indeks UV",
        "tag": "#KualitasUdara #IndeksUV",
        "instruksi": (
            "Buat 1 post singkat pemantauan Kualitas Udara & Indeks UV "
            "(konsentrasi PM2.5/PM10, kimia air hujan, dan tips aman paparan sinar UV). "
            "Arahkan pembaca mengecek angka real-time di situs resmi BMKG."
        ),
        "visual": "modern atmospheric science illustration of clean blue sky, sun UV rays icon and subtle air quality haze over Indonesian city skyline, minimalist, no text",
    },
    {
        "nama": "Perubahan Iklim",
        "tag": "#PerubahanIklim #BMKG",
        "instruksi": (
            "Buat 1 post singkat edukasi/pemantauan Perubahan Iklim "
            "(tren suhu rata-rata, anomali iklim, dan dampak gas rumah kaca di Indonesia)."
        ),
        "visual": "globe centered on Indonesia showing warm orange and cool blue temperature anomaly heat map layers, scientific visualization style, no text",
    },
    {
        "nama": "Kekeringan Meteorologis & Cuaca Penerbangan",
        "tag": "#InfoKekeringan #CuacaPenerbangan",
        "instruksi": (
            "Buat 1 post singkat tentang pemantauan Hari Tanpa Hujan (HTH)/peringatan dini kekeringan "
            "serta informasi cuaca penerbangan (METAR/TAF, angin lapisan atas, dan Volcanic Ash Advisory/debu vulkanik)."
        ),
        "visual": "aviation meteorology satellite map over Indonesia with high altitude wind stream arrows and subtle volcanic ash cloud near mountain, clean graphic, no text",
    },
    {
        "nama": "Cuaca Maritim & Rob",
        "tag": "#CuacaMaritim #InfoNelayan",
        "instruksi": (
            "Buat 1 post singkat peringatan Cuaca Maritim untuk pelayaran & nelayan "
            "(tinggi gelombang laut, kecepatan angin perairan, arus laut, dan kewaspadaan banjir pesisir/rob). "
            "Sertakan pengingat cek maritim.bmkg.go.id sebelum melaut."
        ),
        "visual": "oceanographic map of Indonesian seas with blue wave height contours and wind direction arrows, maritime forecast visualization, no text",
    },
    {
        "nama": "Tanda Waktu Nasional & Astronomi",
        "tag": "#TandaWaktu #AstronomiBMKG",
        "instruksi": (
            "Buat 1 post singkat tentang Tanda Waktu Nasional (WIB, WITA, WIT) dan informasi astronomi "
            "(fase bulan, potensi gerhana, atau pengamatan hilal)."
        ),
        "visual": "minimalist dark blue map of Indonesia divided into three vertical time zones WIB WITA WIT with glowing crescent moon and stars above, no text",
    },
    {
        "nama": "Geofisika Potensial & Seismologi Teknik",
        "tag": "#Geofisika #SeismologiTeknik",
        "instruksi": (
            "Buat 1 post singkat tentang pemantauan Geofisika Potensial (magnet bumi & gravitasi) "
            "dan Seismologi Teknik (manfaat peta tingkat guncangan/shakemap serta analisis kerentanan seismik wilayah)."
        ),
        "visual": "scientific illustration of Earth magnetic field lines and seismic wave contour rings across the Indonesian archipelago, dark navy background, no text",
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


def url_gambar_ai(prompt_visual):
    encoded = urllib.parse.quote(prompt_visual)
    return f"https://image.pollinations.ai/prompt/{encoded}?width=1024&height=640&nologo=true"


def post_ke_bluesky(teks, img_url=None, img_alt="", fallback_visual=None):
    # Coba URL gambar utama dulu (misal: Shakemap BMKG / foto banjir)
    kandidat_gambar = []
    if img_url:
        kandidat_gambar.append(img_url)
    if fallback_visual:
        kandidat_gambar.append(url_gambar_ai(fallback_visual))

    for url in kandidat_gambar:
        try:
            print(f"Mengunduh gambar: {url[:80]}...")
            r = requests.get(url, headers=HEADERS, timeout=35)
            if r.status_code == 200 and r.content:
                img = Image.open(io.BytesIO(r.content)).convert("RGB")
                w, h = img.size
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=85, optimize=True)
                data = buf.getvalue()

                # Kompres ekstra jika melebihi ~950 KB (batas Bluesky 1 MB)
                if len(data) > 950_000:
                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=65, optimize=True)
                    data = buf.getvalue()

                bsky_client.send_image(
                    text=teks,
                    image=data,
                    image_alt=img_alt[:200],
                    image_aspect_ratio=models.AppBskyEmbedDefs.AspectRatio(width=w, height=h),
                )
                print(f"Berhasil posting teks + gambar ({len(data) // 1024} KB)!")
                return
        except Exception as e:
            print(f"Gagal unduh gambar ({url[:50]}): {e}")

    # Jika semua gambar gagal diunduh, tetap posting teks agar tidak kehilangan info
    bsky_client.send_post(text=teks)
    print("Berhasil posting teks saja (semua gambar gagal diunduh).")


# Waktu WIB saat ini
WIB = timezone(timedelta(hours=7))
sekarang_wib = datetime.now(WIB)
slot_jam = sekarang_wib.strftime("%Y-%m-%d %H")

state = load_state()
ada_update = False

# =========================================================
# 1. GEMPA TERBARU + SHAKEMAP ASLI BMKG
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
            f"Ubah data BMKG ini jadi 1 post peringatan gempa Bluesky (Bahasa Indonesia, maks 300 karakter, emoji 🚨 & #InfoBMKG #Gempa):\n{info}"
        )
        img_url = f"{BMKG_IMAGE_BASE}{gempa['Shakemap']}" if gempa.get("Shakemap") else None
        post_ke_bluesky(
            teks,
            img_url=img_url,
            img_alt=f"Shakemap Gempa M{gempa['Magnitude']} {gempa['Wilayah']}",
            fallback_visual="seismograph earthquake map of Indonesia archipelago with red concentric epicenter rings, scientific style, no text",
        )
        state["gempa"] = gempa_id
        ada_update = True
    else:
        print("Gempa: belum ada data baru.")
except Exception as e:
    print("Error cek gempa:", e)

# =========================================================
# 2. PERINGATAN DINI CUACA EKSTREM BMKG
# =========================================================
try:
    r = requests.get(BMKG_ALERT_RSS, headers=HEADERS, timeout=20)
    feed = feedparser.parse(r.content)
    if feed.entries:
        entry = feed.entries[0]
        alert_id = entry.get("id", entry.get("link", ""))
        if alert_id != state.get("alert"):
            judul = entry.get("title", "")
            teks = buat_teks_ai(
                f"Ubah peringatan dini cuaca BMKG ini jadi 1 post Bluesky (Bahasa Indonesia, maks 300 karakter, emoji ⚠️ & #PeringatanDini #BMKG):\n{judul}\n{entry.get('summary', '')}"
            )
            post_ke_bluesky(
                teks,
                img_url=None,
                img_alt=f"Ilustrasi peringatan dini cuaca: {judul}",
                fallback_visual="satellite weather radar map of Indonesia showing dark storm rain clouds in yellow and red, meteorological visualization, no text",
            )
            state["alert"] = alert_id
            ada_update = True
        else:
            print("Peringatan dini: belum ada data baru.")
except Exception as e:
    print("Error cek peringatan dini:", e)

# =========================================================
# 3. INFO BANJIR MULTI-KOTA (PetaBencana.id)
# =========================================================
if "banjir" not in state or not isinstance(state["banjir"], dict):
    state["banjir"] = {}

for kb in KOTA_BANJIR:
    kode = kb["kode"]
    nama_kota = kb["nama"]
    try:
        url = f"https://data.petabencana.id/reports?city={kode}&disaster=flood"
        r = requests.get(url, headers=HEADERS, timeout=20)
        features = r.json().get("result", {}).get("features", [])
        if features:
            prop = features[0].get("properties", {})
            banjir_id = str(prop.get("pkey", ""))
            if banjir_id and banjir_id != state["banjir"].get(kode):
                laporan = prop.get("text", "Genangan/banjir terdeteksi.")
                teks = buat_teks_ai(
                    f"Ubah laporan banjir di {nama_kota} ini jadi 1 post peringatan singkat Bluesky (Bahasa Indonesia, maks 300 karakter, emoji 🌊 & #InfoBanjir #{nama_kota.replace(' ', '')}):\nLaporan: {laporan}"
                )
                post_ke_bluesky(
                    teks,
                    img_url=prop.get("image_url"),
                    img_alt=f"Laporan banjir {nama_kota}",
                    fallback_visual="clean city flood hazard map visualization with blue water level contour lines, tropical rain, Indonesian urban landscape, no text",
                )
                state["banjir"][kode] = banjir_id
                ada_update = True
                break
    except Exception as e:
        print(f"Error cek banjir {nama_kota}:", e)

# =========================================================
# 4. PRAKIRAAN CUACA SELURUH INDONESIA (Rotasi Kota + Visual Cuaca)
# =========================================================
if state.get("last_cuaca_date") != slot_jam:
    idx = state.get("cuaca_index", 0) % len(KOTA_CUACA)
    kota = KOTA_CUACA[idx]
    try:
        url = f"https://api.bmkg.go.id/publik/prakiraan-cuaca?adm4={kota['adm4']}"
        r = requests.get(url, headers=HEADERS, timeout=20)
        cuaca = r.json()["data"][0]["cuaca"][0][0]
        kondisi = cuaca["weather_desc"]
        info = (
            f"Kota: {kota['nama']}\nWaktu: {cuaca['local_datetime']}\n"
            f"Kondisi: {kondisi}\nSuhu: {cuaca['t']}°C\n"
            f"Kelembapan: {cuaca['hu']}%\nAngin: {cuaca['ws']} km/j"
        )
        teks = buat_teks_ai(
            f"Buat 1 post prakiraan cuaca singkat & ramah untuk Bluesky (Bahasa Indonesia, maks 300 karakter, emoji cuaca & #Cuaca{kota['nama']} #BMKG):\n{info}"
        )
        visual_cuaca = f"weather map and clean atmospheric sky view of {kota['nama']} Indonesia showing {kondisi} weather condition, realistic meteorological graphic, no text"
        post_ke_bluesky(
            teks,
            img_url=None,
            img_alt=f"Visual prakiraan cuaca {kota['nama']}: {kondisi}",
            fallback_visual=visual_cuaca,
        )
        state["cuaca_index"] = (idx + 1) % len(KOTA_CUACA)
        state["last_cuaca_date"] = slot_jam
        ada_update = True
    except Exception as e:
        print(f"Error cek cuaca {kota['nama']}:", e)

# =========================================================
# 5. BULETIN KHUSUS (Iklim, Udara/UV, HTH/Penerbangan, Maritim, Waktu, Geofisika)
# =========================================================
if state.get("last_buletin_date") != slot_jam:
    b_idx = state.get("buletin_index", 0) % len(TOPIK_BULETIN)
    topik = TOPIK_BULETIN[b_idx]
    try:
        waktu_str = sekarang_wib.strftime("%d %b %Y %H:%M WIB")
        teks = buat_teks_ai(
            f"{topik['instruksi']}\n"
            f"Waktu saat ini: {waktu_str}.\n"
            f"Aturan wajib: Bahasa Indonesia rapi, maks 300 karakter, gunakan emoji relevan, "
            f"akhiri dengan {topik['tag']}. Langsung isi postingannya saja."
        )
        post_ke_bluesky(
            teks,
            img_url=None,
            img_alt=f"Ilustrasi {topik['nama']}",
            fallback_visual=topik["visual"],
        )
        state["buletin_index"] = (b_idx + 1) % len(TOPIK_BULETIN)
        state["last_buletin_date"] = slot_jam
        ada_update = True
    except Exception as e:
        print(f"Error buat buletin {topik['nama']}:", e)

if ada_update:
    save_state(state)
    print("state.json berhasil diperbarui.")
