"""Backend QuranApp: akun (daftar/masuk), riwayat murojaah, cek hafalan real-time (WebSocket),
dan cek tajwid per ayat.

Dua cara jalan:
- Semua di satu komputer (default): model AI dimuat di sini.
- AI_SERVER=http://<ip>:8020 di .env: model AI ada di komputer lain (ai_worker.py), cek hafalan
  diteruskan ke sana. Kalau komputer AI mati, website tetap jalan dan cek hafalan pakai Google.

Jalankan (dari folder backend):
    .venv\\Scripts\\python server.py
"""
import asyncio
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Literal
from dataclasses import asdict

import numpy as np
import uvicorn
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

import akun
import database
import kunjungan
import progres
import surel

# Supaya log berhuruf Arab/emoji tidak error saat output dialihkan ke file (Windows cp1252)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


class SensorToken(logging.Filter):
    """Token login dikirim lewat ?token=... (WebSocket); jangan sampai tercatat utuh di log."""

    def filter(self, record):
        record.args = tuple(re.sub(r"token=[^&\s\"]+", "token=***", a) if isinstance(a, str) else a
                            for a in (record.args or ()))
        return True


logging.getLogger("uvicorn.access").addFilter(SensorToken())
logging.getLogger("uvicorn.error").addFilter(SensorToken())

PORT = int(os.getenv("PORT", "8010"))
# Alamat frontend yang boleh memanggil API ini (pisahkan dengan koma)
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
MAX_SECONDS = 90
SAMPLE_RATE = 16000
# SIMPAN_REKAMAN=1 → tiap sesi murojaah disimpan ke folder rekaman/ (audio + keputusan AI),
# untuk dianalisis ulang kalau ada kata yang salah dinilai. Hanya di komputer ini.
SAVE_RECORDINGS = os.getenv("SIMPAN_REKAMAN") == "1"
# Model AI di komputer lain (ai_worker.py). Kosong = model dimuat di sini.
AI_SERVER = os.getenv("AI_SERVER", "").rstrip("/")
AI_KUNCI = os.getenv("AI_KUNCI", "")
# Hasil `npm run build` frontend; kalau ada, ikut disajikan dari sini (cukup satu alamat di server)
FRONTEND_DIST = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "frontend", "dist"))

checker = None  # TajwidChecker, hanya kalau model dimuat di sini
gpu_lock = threading.Lock()  # satu GPU, jadi proses satu per satu


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global checker
    database.init_db()
    print(f"🗄️  Database siap ({database.engine.url.render_as_string(hide_password=True)})")
    if AI_SERVER:
        print(f"🔗 Model AI di {AI_SERVER}")
    else:
        from tajwid import TajwidChecker  # torch hanya di-import kalau modelnya memang di sini
        t = time.time()
        print("⏳ Memuat model tajwid...")
        checker = TajwidChecker()
        print(f"✅ Model siap di {checker.device.upper()} ({time.time() - t:.0f} detik)")
    yield


# Dokumentasi API (/docs, /redoc, /openapi.json) hanya untuk development: API_DOCS=1 di .env.
# Di server publik dimatikan, supaya peta lengkap API tidak dibagikan ke semua orang.
_DOCS = os.getenv("API_DOCS") == "1"
app = FastAPI(title="QuranApp Backend", lifespan=lifespan, docs_url="/docs" if _DOCS else None,
              redoc_url="/redoc" if _DOCS else None, openapi_url="/openapi.json" if _DOCS else None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)

# --- ANTI-BOT: Cloudflare Turnstile (kotak "Saya bukan robot") ---
# Aktif kalau kedua kunci diisi di .env (dari dashboard Cloudflare → Turnstile). Kosong = tanpa anti-bot.
TURNSTILE_SITE_KEY = os.getenv("TURNSTILE_SITE_KEY", "")
TURNSTILE_SECRET_KEY = os.getenv("TURNSTILE_SECRET_KEY", "")
TURNSTILE_AKTIF = bool(TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY)
# Login: kotak anti-bot muncul setelah sekian kali salah sandi (per username / per IP)
CAPTCHA_SETELAH_GAGAL, CAPTCHA_SETELAH_GAGAL_IP = 3, 10
_TS = " https://challenges.cloudflare.com" if TURNSTILE_AKTIF else ""

# --- HEADER KEAMANAN (untuk semua jawaban: halaman, file, dan API) ---
# CSP: halaman hanya boleh memuat skrip/gaya/koneksi dari sumber yang memang dipakai website ini
# (Google Sign-In, Google Fonts, API Al-Quran/hadits/jadwal sholat, Turnstile). blob: untuk AudioWorklet mikrofon.
_CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' blob: https://accounts.google.com/gsi/client" + _TS,
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://accounts.google.com/gsi/style",
    "font-src 'self' https://fonts.gstatic.com",
    "img-src 'self' data: https:",
    "media-src 'self' blob: https:",
    "connect-src 'self' {ws} https://api.quran.com https://verses.quran.com https://equran.id "
    "https://api.myquran.com https://hadis-api-id.vercel.app https://accounts.google.com/gsi/" + _TS,
    "frame-src https://accounts.google.com/gsi/" + _TS,
    "frame-ancestors 'none'",  # tidak boleh dimuat di dalam iframe situs lain (clickjacking)
    "base-uri 'self'",
    "form-action 'self'",
    "object-src 'none'",
])


@app.middleware("http")
async def header_keamanan(request: Request, call_next):
    response = await call_next(request)
    host = request.headers.get("host", "")
    h = response.headers
    h.setdefault("Content-Security-Policy", _CSP.format(ws=f"wss://{host} ws://{host}"))
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("Permissions-Policy", "microphone=(self), camera=(), geolocation=(), payment=()")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")  # popup Masuk dengan Google
    if request.headers.get("x-forwarded-proto") == "https":  # lewat Cloudflare
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response


@app.middleware("http")
async def catat_kunjungan(request: Request, call_next):
    """Catat kunjungan untuk dashboard server (lihat kunjungan.py). Tidak menyimpan IP."""
    mulai = time.perf_counter()
    request.state  # siapkan wadah state supaya user_id dari dependency `pengguna` terbaca di sini
    try:
        response = await call_next(request)
    except Exception:
        kunjungan.catat(request, 500, (time.perf_counter() - mulai) * 1000, ip_klien(request))
        raise
    kunjungan.catat(request, response.status_code, (time.perf_counter() - mulai) * 1000, ip_klien(request))
    return response


# Alamat resmi website (dari ALLOWED_ORIGINS yang https), mis. temantahfidz.my.id
HOST_RESMI = {o.strip().split("://", 1)[1].rstrip("/") for o in ALLOWED_ORIGINS if o.strip().startswith("https://")}
# Alamat lengkap untuk tautan di email, mis. https://temantahfidz.my.id
SITUS = next((o.strip().rstrip("/") for o in ALLOWED_ORIGINS if o.strip().startswith("https://")), "")


@app.middleware("http")
async def paksa_https(request: Request, call_next):
    """Pengunjung yang membuka http:// (mis. link dari WhatsApp) dipindah ke https://, supaya kata sandi
    tidak pernah terkirim tanpa enkripsi. Cloudflare memberi tahu lewat X-Forwarded-Proto."""
    host = request.headers.get("host", "")
    if request.headers.get("x-forwarded-proto") == "http" and host in HOST_RESMI:
        url = str(request.url.replace(scheme="https", netloc=host))
        return RedirectResponse(url, status_code=301 if request.method in ("GET", "HEAD") else 308)
    return await call_next(request)


def ip_klien(request: Request) -> str:
    """IP pengunjung. Di server, semua permintaan datang dari cloudflared (127.0.0.1), jadi IP aslinya
    diambil dari header Cloudflare; header itu hanya dipercaya kalau permintaannya memang dari mesin ini."""
    host = request.client.host if request.client else ""
    if host in ("127.0.0.1", "::1"):
        return (request.headers.get("cf-connecting-ip")
                or request.headers.get("x-forwarded-for", "").split(",")[0].strip() or host)
    return host


# Salah sandi per username / per IP dalam 10 menit. Dengan Turnstile batasnya lebih longgar, karena
# setelah 3 kali salah tiap percobaan harus lolos kotak anti-bot dulu (jadi orang iseng tidak mudah
# mengunci akun orang lain dengan sengaja salah sandi berkali-kali).
pembatas_login = akun.PembatasPercobaan(batas=20 if TURNSTILE_AKTIF else 8, jendela=600)
pembatas_login_ip = akun.PembatasPercobaan(batas=100 if TURNSTILE_AKTIF else 30, jendela=600)
# Sandi salah saat sudah masuk (ganti sandi, hapus akun), per akun
pembatas_sandi_akun = akun.PembatasPercobaan(batas=8, jendela=600)
# Kirim kode ke email (daftar & lupa kata sandi): per email, per IP, dan batas total website
# (supaya website ini tidak bisa dipakai bot untuk membanjiri email orang)
pembatas_kode_email = akun.PembatasPercobaan(batas=5, jendela=3600)
pembatas_kode_ip = akun.PembatasPercobaan(batas=10, jendela=3600)
pembatas_kode_semua = akun.PembatasPercobaan(batas=300, jendela=3600)

_TURNSTILE_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def periksa_turnstile(token: str) -> bool | None:
    """Tanyakan ke Cloudflare apakah token kotak anti-bot ini asli dan belum dipakai.
    True = lolos, False = palsu/kedaluwarsa/sudah dipakai, None = Cloudflare tidak bisa dihubungi."""
    data = urllib.parse.urlencode({"secret": TURNSTILE_SECRET_KEY, "response": token}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(_TURNSTILE_URL, data=data), timeout=8) as r:
            hasil = json.load(r)
    except (OSError, ValueError) as e:
        print(f"⚠️  Turnstile tidak bisa dihubungi: {e!r}")
        return None
    if hasil.get("success"):
        return True
    kode = hasil.get("error-codes") or []
    if "internal-error" in kode or any("secret" in k for k in kode):
        print(f"⚠️  Turnstile menolak: {kode}")  # secret salah / gangguan di Cloudflare
        return None
    return False


def wajib_turnstile(token: str):
    """Hentikan permintaan yang belum lolos kotak anti-bot (428: frontend menampilkan kotaknya)."""
    if not TURNSTILE_AKTIF:
        return
    if not token:
        raise HTTPException(428, "Selesaikan dulu pemeriksaan anti-bot di bawah.")
    hasil = periksa_turnstile(token)
    if hasil is None:
        raise HTTPException(503, "Pemeriksaan anti-bot sedang gangguan. Coba lagi sebentar.")
    if not hasil:
        raise HTTPException(428, "Pemeriksaan anti-bot gagal atau kedaluwarsa. Coba lagi.")


# --- AKUN ---
def _token(authorization: str | None) -> str | None:
    if authorization and authorization.startswith("Bearer "):
        return authorization[7:]
    return None


def _sesi_baru(user_id: int, request: Request) -> str:
    """Token login baru; nama perangkatnya (mis. "Chrome · Android") untuk daftar perangkat di halaman Akun."""
    return akun.buat_sesi(user_id, akun.ringkas_perangkat(request.headers.get("user-agent")))


def _kirim_pemberitahuan_sandi(hasil: dict, perangkat: str):
    try:
        waktu = datetime.now(database.WIB).strftime("%d-%m-%Y %H:%M")
        surel.kirim_pemberitahuan_sandi(hasil["email"], hasil["nama"], perangkat, waktu, SITUS)
    except Exception as e:  # dijalankan setelah jawaban terkirim; gagal kirim email tidak boleh merusak apa pun
        print(f"⚠️  Gagal kirim pemberitahuan ganti sandi: {e!r}")


def _beri_tahu_sandi_diganti(background: BackgroundTasks, hasil: dict, request: Request):
    """Email ke pemilik akun bahwa sandinya baru diganti (dikirim di latar belakang)."""
    if hasil.get("email"):
        background.add_task(_kirim_pemberitahuan_sandi, hasil,
                            akun.ringkas_perangkat(request.headers.get("user-agent")))


def pengguna(request: Request, authorization: str | None = Header(default=None)) -> dict:
    """Dependency: pengguna yang sedang masuk (dari header Authorization: Bearer <token>)."""
    user = akun.pengguna_dari_token(_token(authorization))
    if user is None:
        raise HTTPException(401, "Silakan masuk dulu.")
    request.state.user_id = user["id"]  # untuk pencatat kunjungan (hanya id, bukan token)
    return user


class DaftarBody(BaseModel):
    nama: str = Field(max_length=100)
    username: str = Field(max_length=40)
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    website: str = Field(default="", max_length=200)  # jebakan bot: kolom tersembunyi, manusia tidak mengisinya
    captcha: str = Field(default="", max_length=2048)  # token Turnstile


class VerifikasiBody(BaseModel):
    email: str = Field(max_length=254)
    kode: str = Field(max_length=10)


class EmailBody(BaseModel):
    email: str = Field(max_length=254)
    captcha: str = Field(default="", max_length=2048)


class MasukBody(BaseModel):
    username: str = Field(max_length=254)  # username atau email
    password: str = Field(max_length=200)
    captcha: str = Field(default="", max_length=2048)


class GoogleBody(BaseModel):
    credential: str = Field(max_length=4096)


class ResetBody(BaseModel):
    email: str = Field(max_length=254)
    kode: str = Field(max_length=10)
    password: str = Field(max_length=200)


class HapusAkunBody(BaseModel):
    password: str = Field(default="", max_length=200)
    konfirmasi: str = Field(default="", max_length=40)


class GantiSandiBody(BaseModel):
    sandi_lama: str = Field(max_length=200)
    sandi_baru: str = Field(max_length=200)


class SesiBody(BaseModel):
    id: str = Field(max_length=16)  # 16 huruf awal hash token, dari GET /api/auth/sesi


def _boleh_kirim_kode(email: str, ip: str):
    email = email.strip().lower()
    if pembatas_kode_email.diblokir(email) or pembatas_kode_ip.diblokir(ip) or pembatas_kode_semua.diblokir("semua"):
        raise HTTPException(429, "Terlalu banyak permintaan kode. Coba lagi nanti.")
    pembatas_kode_email.catat_gagal(email)
    pembatas_kode_ip.catat_gagal(ip)
    pembatas_kode_semua.catat_gagal("semua")


@app.get("/api/auth/config")
def auth_config():
    """Pengaturan untuk halaman masuk/daftar (Client ID Google dan site key Turnstile bukan rahasia)."""
    return {"google_client_id": akun.GOOGLE_CLIENT_ID or None,
            "turnstile_site_key": TURNSTILE_SITE_KEY if TURNSTILE_AKTIF else None}


@app.post("/api/auth/daftar")
def daftar(body: DaftarBody, request: Request):
    """Langkah 1: data dicek, kode verifikasi dikirim ke email. Akun baru dibuat setelah kodenya benar."""
    if body.website:  # bot: pura-pura berhasil, tapi tidak ada yang dikirim/dibuat
        return {"email": body.email.strip().lower(), "perlu_verifikasi": True}
    wajib_turnstile(body.captcha)
    _boleh_kirim_kode(body.email, ip_klien(request))
    try:
        email = akun.mulai_daftar(body.nama, body.username, body.email, body.password)
    except akun.AkunError as e:
        raise HTTPException(400, str(e)) from e
    except OSError as e:  # SMTP gagal
        print(f"⚠️  Gagal kirim email: {e!r}")
        raise HTTPException(503, "Email verifikasi gagal dikirim. Coba lagi sebentar.") from e
    return {"email": email, "perlu_verifikasi": True}


@app.post("/api/auth/daftar/kirim-ulang")
def kirim_ulang(body: EmailBody, request: Request):
    _boleh_kirim_kode(body.email, ip_klien(request))
    try:
        akun.kirim_ulang_kode(body.email)
    except akun.AkunError as e:
        raise HTTPException(400, str(e)) from e
    except OSError as e:
        print(f"⚠️  Gagal kirim email: {e!r}")
        raise HTTPException(503, "Email verifikasi gagal dikirim. Coba lagi sebentar.") from e
    return {"ok": True}


@app.post("/api/auth/daftar/verifikasi")
def verifikasi(body: VerifikasiBody, request: Request):
    """Langkah 2: kode dari email benar → akun dibuat dan langsung masuk."""
    ip = ip_klien(request)
    if pembatas_login_ip.diblokir(ip):  # tebak-tebakan kode dari satu alamat
        raise HTTPException(429, "Terlalu banyak percobaan. Coba lagi 10 menit lagi.")
    try:
        user = akun.verifikasi_daftar(body.email, body.kode)
    except akun.AkunError as e:
        pembatas_login_ip.catat_gagal(ip)
        raise HTTPException(400, str(e)) from e
    return {"token": _sesi_baru(user["id"], request), "user": user}


@app.post("/api/auth/google")
def masuk_google(body: GoogleBody, request: Request):
    try:
        user = akun.masuk_google(body.credential)
    except akun.AkunError as e:
        raise HTTPException(400, str(e)) from e
    return {"token": _sesi_baru(user["id"], request), "user": user}


@app.post("/api/auth/masuk")
def masuk(body: MasukBody, request: Request):
    kunci, ip = body.username.strip().lower(), ip_klien(request)
    if pembatas_login.diblokir(kunci) or pembatas_login_ip.diblokir(ip):
        raise HTTPException(429, "Terlalu banyak percobaan. Coba lagi 10 menit lagi.")
    # Sudah beberapa kali salah: percobaan berikutnya harus lolos kotak anti-bot dulu
    if (pembatas_login.jumlah(kunci) >= CAPTCHA_SETELAH_GAGAL
            or pembatas_login_ip.jumlah(ip) >= CAPTCHA_SETELAH_GAGAL_IP):
        wajib_turnstile(body.captcha)
    user = akun.masuk(body.username, body.password)
    if user is None:
        pembatas_login.catat_gagal(kunci)
        pembatas_login_ip.catat_gagal(ip)
        raise HTTPException(401, "Username/email atau kata sandi salah.")
    pembatas_login.reset(kunci)
    return {"token": _sesi_baru(user["id"], request), "user": user}


@app.get("/api/auth/saya")
def saya(user: dict = Depends(pengguna)):
    return {"user": user}


@app.post("/api/auth/lupa-sandi")
def lupa_sandi(body: EmailBody, request: Request):
    """Kirim kode ganti kata sandi. Jawabannya selalu sama, terdaftar atau tidak emailnya."""
    wajib_turnstile(body.captcha)
    _boleh_kirim_kode(body.email, ip_klien(request))
    try:
        akun.minta_reset(body.email)
    except OSError as e:
        print(f"⚠️  Gagal kirim email: {e!r}")
        raise HTTPException(503, "Email gagal dikirim. Coba lagi sebentar.") from e
    return {"ok": True}


@app.post("/api/auth/lupa-sandi/ganti")
def lupa_sandi_ganti(body: ResetBody, request: Request, background: BackgroundTasks):
    ip = ip_klien(request)
    if pembatas_login_ip.diblokir(ip):
        raise HTTPException(429, "Terlalu banyak percobaan. Coba lagi 10 menit lagi.")
    try:
        hasil = akun.reset_sandi(body.email, body.kode, body.password)
    except akun.AkunError as e:
        pembatas_login_ip.catat_gagal(ip)
        raise HTTPException(400, str(e)) from e
    _beri_tahu_sandi_diganti(background, hasil, request)
    return {"ok": True}


@app.post("/api/auth/ganti-sandi")
def ganti_sandi(body: GantiSandiBody, request: Request, background: BackgroundTasks,
                user: dict = Depends(pengguna), authorization: str | None = Header(default=None)):
    """Ganti kata sandi dari halaman Akun. Perangkat lain dikeluarkan, perangkat ini tetap masuk."""
    kunci = f"ganti:{user['id']}"
    if pembatas_sandi_akun.diblokir(kunci):
        raise HTTPException(429, "Terlalu banyak percobaan. Coba lagi 10 menit lagi.")
    try:
        hasil = akun.ganti_sandi(user["id"], body.sandi_lama, body.sandi_baru, _token(authorization))
    except akun.AkunError as e:
        pembatas_sandi_akun.catat_gagal(kunci)
        raise HTTPException(400, str(e)) from e
    pembatas_sandi_akun.reset(kunci)
    _beri_tahu_sandi_diganti(background, hasil, request)
    return {"ok": True}


@app.get("/api/auth/sesi")
def daftar_sesi(user: dict = Depends(pengguna), authorization: str | None = Header(default=None)):
    """Perangkat yang sedang masuk ke akun ini."""
    return {"sesi": akun.daftar_sesi(user["id"], _token(authorization))}


@app.post("/api/auth/sesi/keluar")
def keluarkan_sesi(body: SesiBody, user: dict = Depends(pengguna),
                   authorization: str | None = Header(default=None)):
    if not akun.keluarkan_sesi(user["id"], body.id, _token(authorization)):
        raise HTTPException(404, "Perangkat itu sudah keluar.")
    return {"ok": True}


@app.post("/api/auth/sesi/keluar-lain")
def keluarkan_sesi_lain(user: dict = Depends(pengguna), authorization: str | None = Header(default=None)):
    """Keluarkan semua perangkat lain (mis. lupa keluar di HP teman / komputer warnet)."""
    return {"ok": True, "jumlah": akun.keluarkan_sesi_lain(user["id"], _token(authorization))}


@app.post("/api/auth/hapus-akun")
def hapus_akun(body: HapusAkunBody, user: dict = Depends(pengguna)):
    kunci = f"hapus:{user['id']}"
    if pembatas_sandi_akun.diblokir(kunci):
        raise HTTPException(429, "Terlalu banyak percobaan. Coba lagi 10 menit lagi.")
    try:
        akun.hapus_akun(user["id"], body.password, body.konfirmasi)
    except akun.AkunError as e:
        pembatas_sandi_akun.catat_gagal(kunci)
        raise HTTPException(400, str(e)) from e
    putuskan_sesi_hafalan(user["id"])
    return {"ok": True}


@app.post("/api/auth/keluar")
def keluar(authorization: str | None = Header(default=None)):
    token = _token(authorization)
    if token:
        akun.hapus_sesi(token)
    return {"ok": True}


# --- RIWAYAT MUROJAAH & PROGRES ---
class KesalahanBody(BaseModel):
    surat: int = Field(ge=1, le=114)
    ayat: int = Field(ge=1, le=286)
    kata_index: int = Field(ge=0, le=200)
    kata: str = Field(max_length=80)
    jenis: Literal["salah", "catatan"]  # salah = harus diulang, catatan = kesalahan kecil
    pesan: str = Field(default="", max_length=500)


class MurojaahBody(BaseModel):
    surat: int = Field(ge=1, le=114)
    nama_surat: str = Field(max_length=60)
    halaman: int = Field(ge=1, le=604)
    ayat_awal: int = Field(ge=1, le=286)
    ayat_akhir: int = Field(ge=1, le=286)
    kata_benar: int = Field(ge=0, le=10000)
    kata_salah: int = Field(ge=0, le=10000)
    durasi_detik: int = Field(default=0, ge=0, le=86400)
    selesai: bool
    kesalahan: list[KesalahanBody] = Field(default_factory=list, max_length=500)


@app.post("/api/murojaah")
def simpan_murojaah(body: MurojaahBody, user: dict = Depends(pengguna)):
    return {"id": progres.simpan_murojaah(user["id"], body.model_dump())}


@app.get("/api/murojaah/ringkasan")
def ringkasan_murojaah(user: dict = Depends(pengguna)):
    return progres.ringkasan_dashboard(user["id"])


@app.get("/api/progres/harian")
def progres_harian(tanggal: date | None = None, user: dict = Depends(pengguna)):
    """Apa saja yang dibaca pada satu hari (default: hari ini, WIB)."""
    return progres.harian(user["id"], tanggal or database.hari_ini())


@app.get("/api/progres/analitik")
def progres_analitik(hari: int = Query(30, ge=7, le=365), user: dict = Depends(pengguna)):
    """Tren harian, cakupan per juz/surat, dan kata yang sering salah."""
    return progres.analitik(user["id"], hari)


# --- STATUS SERVER AI (kalau modelnya di komputer lain) ---
_status_ai = {"waktu": 0.0, "hasil": {"status": "offline"}}


def _tanya_ai() -> dict:
    req = urllib.request.Request(f"{AI_SERVER}/api/health", headers={"X-AI-Kunci": AI_KUNCI})
    with urllib.request.urlopen(req, timeout=2) as r:
        return json.load(r)


async def status_ai() -> dict:
    # Disimpan 10 detik supaya tiap pengunjung tidak memicu panggilan ke komputer AI
    if time.time() - _status_ai["waktu"] > 10:
        try:
            hasil = await run_in_threadpool(_tanya_ai)
        except Exception:
            hasil = {"status": "offline"}
        _status_ai.update(waktu=time.time(), hasil=hasil)
    return _status_ai["hasil"]


@app.get("/api/health")
async def health():
    if AI_SERVER:
        ai = await status_ai()
        return {"status": ai.get("status", "offline"), "device": ai.get("device"), "rekaman": ai.get("rekaman", False)}
    return {
        "status": "ok" if checker else "loading",
        "device": checker.device if checker else None,
        "rekaman": SAVE_RECORDINGS,  # supaya website bisa memberi tahu pengguna kalau suaranya disimpan
    }


@app.post("/api/cek-tajwid")
async def cek_tajwid(
    request: Request,
    surat: int = Query(..., ge=1, le=114),
    ayat: int = Query(..., ge=1, le=286),
    _user: dict = Depends(pengguna),
):
    """Body: audio mentah float32 mono 16 kHz (application/octet-stream)."""
    # Dicek sebelum membaca isi, supaya kiriman raksasa tidak sempat memenuhi memori server
    if checker is None:
        raise HTTPException(503, "Model tidak tersedia di server ini" if AI_SERVER else "Model masih dimuat")
    maks_byte = MAX_SECONDS * SAMPLE_RATE * 4
    try:
        panjang = int(request.headers.get("content-length") or 0)
    except ValueError:
        panjang = 0
    if panjang > maks_byte:
        raise HTTPException(413, f"Audio terlalu panjang (maks {MAX_SECONDS} detik)")
    body = bytearray()
    async for potongan in request.stream():
        body += potongan
        if len(body) > maks_byte:
            raise HTTPException(413, f"Audio terlalu panjang (maks {MAX_SECONDS} detik)")
    if not body or len(body) % 4:
        raise HTTPException(400, "Audio kosong atau formatnya salah")
    wave = np.frombuffer(bytes(body), dtype=np.float32)

    def run():
        with gpu_lock:
            return checker.check(wave, surat, ayat)

    t = time.perf_counter()
    try:
        hasil = await run_in_threadpool(run)
    except Exception as e:  # mis. nomor ayat melebihi jumlah ayat surat
        raise HTTPException(400, f"Gagal memproses: {e}") from e

    return {
        "surat": surat,
        "ayat": ayat,
        "kata": hasil["kata"],
        "kesalahan": [asdict(k) for k in hasil["kesalahan"]],
        "waqaf_setelah_kata": hasil["waqaf_setelah_kata"],
        "durasi_audio": round(len(wave) / SAMPLE_RATE, 1),
        "waktu_proses_ms": round((time.perf_counter() - t) * 1000),
    }


@app.websocket("/ws/hafalan")
async def ws_hafalan(ws: WebSocket):
    """Cek hafalan real-time.

    Dari browser : JSON {"type": "mulai", "surat", "ayat", "kata"} / {"type": "berhenti"},
                   lalu audio mentah float32 mono 16 kHz terus-menerus (pesan biner).
    Ke browser   : JSON "siap", "kata" (benar/dibenarkan), "salah", "ayat_selesai", "surat_selesai", "error".
    """
    if ws.headers.get("origin") not in ALLOWED_ORIGINS:
        await ws.close(code=1008)
        return
    # Hanya pengguna yang sudah masuk (token dikirim lewat ?token=..., karena browser
    # tidak bisa menambah header Authorization ke WebSocket)
    user = akun.pengguna_dari_token(ws.query_params.get("token"))
    if user is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    # Satu akun satu sesi: sesi lama (mis. tab lain) diputus, supaya satu akun tidak bisa memborong GPU
    putuskan_sesi_hafalan(user["id"])
    sesi_hafalan[user["id"]] = ws
    try:
        if AI_SERVER:
            await teruskan_ke_ai(ws)
            return
        if checker is None:
            await ws.send_json({"type": "error", "pesan": "Model masih dimuat, coba lagi sebentar."})
            await ws.close()
            return

        from hafalan_ws import layani_hafalan

        def predict(wave, ref):
            with gpu_lock:
                return checker.predict(wave, ref)

        await layani_hafalan(ws, predict, SAVE_RECORDINGS)
    finally:
        if sesi_hafalan.get(user["id"]) is ws:
            del sesi_hafalan[user["id"]]


sesi_hafalan: dict[int, WebSocket] = {}  # user_id -> sesi cek hafalan yang sedang berjalan
MAKS_PESAN_AUDIO = 1 << 17                # 128 KB; potongan normal 16 KB (0,25 detik)


def putuskan_sesi_hafalan(user_id: int):
    lama = sesi_hafalan.pop(user_id, None)
    if lama is not None:
        asyncio.create_task(_tutup_diam(lama, 4409))


async def _tutup_diam(ws: WebSocket, code: int):
    try:
        await ws.close(code=code)
    except Exception:
        pass  # sudah tertutup


async def teruskan_ke_ai(ws: WebSocket):
    """Teruskan sesi cek hafalan ke ai_worker.py apa adanya (dua arah).
    Kalau komputer AI tidak bisa dihubungi atau putus, browser menerima error/tutup → pindah ke Google."""
    from websockets.asyncio.client import connect

    try:
        ai = await connect(f"{AI_SERVER.replace('http', 'ws', 1)}/ws/ai", additional_headers={"X-AI-Kunci": AI_KUNCI},
                           open_timeout=4, max_size=2**22)
    except Exception as e:
        print(f"⚠️  Server AI tidak bisa dihubungi: {e!r}")
        _status_ai.update(waktu=time.time(), hasil={"status": "offline"})
        await ws.send_json({"type": "error", "pesan": "Server AI tidak tersedia."})
        await ws.close()
        return

    async def ke_ai():
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            if message.get("bytes") is not None:
                if len(message["bytes"]) <= MAKS_PESAN_AUDIO:  # potongan aneh yang terlalu besar dibuang
                    await ai.send(message["bytes"])
            elif message.get("text"):
                await ai.send(message["text"])

    async def ke_browser():
        async for message in ai:
            if isinstance(message, str):
                await ws.send_text(message)

    tugas = [asyncio.create_task(ke_ai()), asyncio.create_task(ke_browser())]
    try:
        await asyncio.wait(tugas, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tugas:
            t.cancel()
        await asyncio.gather(*tugas, return_exceptions=True)
        await ai.close()
        try:
            await ws.close()
        except Exception:
            pass  # browser sudah menutup duluan


# --- FRONTEND (harus paling akhir, karena menangkap semua alamat lain) ---
# File PWA yang menentukan versi aplikasi: selalu dicek ulang ke server (juga oleh Cloudflare),
# supaya versi baru langsung sampai ke aplikasi yang sudah di-install.
TANPA_CACHE = {"Cache-Control": "no-cache"}

if os.path.isdir(FRONTEND_DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(FRONTEND_DIST, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Tidak ditemukan")
        file = os.path.realpath(os.path.join(FRONTEND_DIST, path))
        if file.startswith(FRONTEND_DIST + os.sep) and os.path.isfile(file):
            nama = os.path.basename(file)
            if nama == "manifest.webmanifest":
                return FileResponse(file, media_type="application/manifest+json", headers=TANPA_CACHE)
            if nama in ("sw.js", "index.html") or nama.startswith("workbox-"):
                return FileResponse(file, headers=TANPA_CACHE)
            return FileResponse(file)
        # Alamat halaman React (/login, /progres, ...) diarahkan ke index.html
        return FileResponse(os.path.join(FRONTEND_DIST, "index.html"), headers=TANPA_CACHE)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT)
