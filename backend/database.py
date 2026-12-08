"""Koneksi dan struktur database (MySQL; SQLite juga bisa untuk tes).

Alamat database diambil dari DATABASE_URL di file .env, contoh:
    DATABASE_URL=mysql+pymysql://quranapp:sandi@127.0.0.1:3306/quranapp?charset=utf8mb4

Struktur tabel analisis memakai pola data warehouse sederhana:
  - dim_ayat        : dimensi, semua 6.236 ayat (halaman, juz, jumlah kata)
  - murojaah_sesi   : fakta, satu baris per sesi murojaah
  - murojaah_ayat   : fakta, satu baris per ayat yang dibaca dalam sesi
  - murojaah_kata   : fakta, satu baris per kata yang salah / diberi catatan
Setiap fakta punya kolom `tanggal` (hari WIB), supaya rekap harian cukup GROUP BY tanggal.
"""
import json
import os
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from sqlalchemy import (
    Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, MetaData, SmallInteger, String, Table,
    create_engine, func, insert, inspect, select, text,
)

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

WIB = timezone(timedelta(hours=7))
DEFAULT_URL = "sqlite:///" + os.path.join(os.path.dirname(__file__), "data", "quranapp.db")

metadata = MetaData()

users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("nama", String(60), nullable=False),
    Column("username", String(20), nullable=False, unique=True),
    Column("password_hash", String(255), nullable=False),   # "!" = tanpa kata sandi (daftar lewat Google)
    Column("dibuat", DateTime, nullable=False),
    Column("email", String(254)),                             # sudah terverifikasi (kode email / Google)
    Column("google_sub", String(64)),                         # ID akun Google, kalau pernah masuk lewat Google
    Index("users_email", "email", unique=True),
    Index("users_google_sub", "google_sub", unique=True),
)

# Pendaftaran yang menunggu kode verifikasi email; jadi baris users setelah kodenya benar
pendaftaran = Table(
    "pendaftaran", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("email", String(254), nullable=False, index=True),
    Column("username", String(20), nullable=False),
    Column("nama", String(60), nullable=False),
    Column("password_hash", String(255), nullable=False),
    Column("kode_hash", String(64), nullable=False),
    Column("kedaluwarsa", DateTime, nullable=False),
    Column("percobaan", SmallInteger, nullable=False, default=0),   # kode salah dimasukkan
    Column("jumlah_kirim", SmallInteger, nullable=False, default=1),
    Column("dikirim", DateTime, nullable=False),                     # kode terakhir dikirim
)

# Kode untuk mengganti kata sandi yang lupa (satu baris per pengguna, dihapus setelah dipakai)
reset_sandi = Table(
    "reset_sandi", metadata,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False),
    Column("kode_hash", String(64), nullable=False),
    Column("kedaluwarsa", DateTime, nullable=False),
    Column("percobaan", SmallInteger, nullable=False, default=0),
    Column("dikirim", DateTime, nullable=False),
)

sessions = Table(
    "sessions", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("kedaluwarsa", DateTime, nullable=False),
    Column("dibuat", DateTime),         # kapan masuk (kosong untuk sesi lama)
    Column("terakhir", DateTime),       # terakhir dipakai (diperbarui paling sering tiap 15 menit)
    Column("perangkat", String(80)),    # mis. "Chrome · Android", untuk daftar perangkat di halaman Akun
)

# Kuota 24 jam untuk kode email: berapa kali dikirim dan berapa kali salah dimasukkan, per email
# (pendaftaran) atau per akun (lupa kata sandi). Disimpan di database supaya tidak hilang saat restart.
batas_kode = Table(
    "batas_kode", metadata,
    Column("kunci", String(270), primary_key=True),   # "daftar:<email>" / "reset:<user_id>"
    Column("mulai", DateTime, nullable=False),        # awal jendela 24 jam
    Column("kirim", SmallInteger, nullable=False, default=0),
    Column("gagal", SmallInteger, nullable=False, default=0),
)

dim_ayat = Table(
    "dim_ayat", metadata,
    Column("surat", SmallInteger, primary_key=True, autoincrement=False),
    Column("ayat", SmallInteger, primary_key=True, autoincrement=False),
    Column("halaman", SmallInteger, nullable=False, index=True),
    Column("juz", SmallInteger, nullable=False, index=True),
    Column("jumlah_kata", SmallInteger, nullable=False),
)

murojaah_sesi = Table(
    "murojaah_sesi", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("tanggal", Date, nullable=False),          # hari (WIB)
    Column("waktu", DateTime, nullable=False),        # UTC
    Column("surat", SmallInteger, nullable=False),
    Column("nama_surat", String(60), nullable=False),
    Column("halaman", SmallInteger, nullable=False),
    Column("ayat_awal", SmallInteger, nullable=False),
    Column("ayat_akhir", SmallInteger, nullable=False),
    Column("kata_benar", Integer, nullable=False),
    Column("kata_salah", Integer, nullable=False),
    Column("durasi_detik", Integer, nullable=False, default=0),
    Column("selesai", Boolean, nullable=False),
    Index("murojaah_sesi_user_tanggal", "user_id", "tanggal"),
)

murojaah_ayat = Table(
    "murojaah_ayat", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("sesi_id", Integer, ForeignKey("murojaah_sesi.id", ondelete="CASCADE"), nullable=False),
    Column("user_id", Integer, nullable=False),
    Column("tanggal", Date, nullable=False),
    Column("surat", SmallInteger, nullable=False),
    Column("ayat", SmallInteger, nullable=False),
    Index("murojaah_ayat_user_ayat", "user_id", "surat", "ayat"),
    Index("murojaah_ayat_user_tanggal", "user_id", "tanggal"),
)

murojaah_kata = Table(
    "murojaah_kata", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("sesi_id", Integer, ForeignKey("murojaah_sesi.id", ondelete="CASCADE"), nullable=False),
    Column("user_id", Integer, nullable=False),
    Column("tanggal", Date, nullable=False),
    Column("surat", SmallInteger, nullable=False),
    Column("ayat", SmallInteger, nullable=False),
    Column("kata_index", SmallInteger, nullable=False),
    Column("kata", String(80), nullable=False),
    Column("jenis", String(10), nullable=False),      # "salah" (harus diulang) / "catatan" (kesalahan kecil)
    Column("pesan", String(500), nullable=False, default=""),
    Index("murojaah_kata_user_kata", "user_id", "surat", "ayat", "kata_index"),
)


def make_engine(url: str | None = None):
    url = url or os.getenv("DATABASE_URL") or DEFAULT_URL
    if url.startswith("sqlite"):
        os.makedirs(os.path.join(os.path.dirname(__file__), "data"), exist_ok=True)
        return create_engine(url, connect_args={"check_same_thread": False})
    # pool_pre_ping: sambungan MySQL yang sudah ditutup server otomatis diganti
    return create_engine(url, pool_pre_ping=True, pool_recycle=3600)


engine = make_engine()


def init_db(eng=None):
    """Buat tabel yang belum ada, lalu isi dim_ayat (sekali saja)."""
    eng = eng or engine
    metadata.create_all(eng)
    _tambah_kolom_baru(eng)
    with eng.begin() as conn:
        if conn.execute(select(func.count()).select_from(dim_ayat)).scalar():
            return
        path = os.path.join(os.path.dirname(__file__), "quran_meta.json")
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)["ayat"]
        conn.execute(insert(dim_ayat), [
            {"surat": s, "ayat": a, "halaman": h, "juz": j, "jumlah_kata": k} for s, a, h, j, k in rows
        ])


# Kolom yang ditambahkan setelah tabelnya sudah ada di server (create_all tidak mengubah tabel lama)
KOLOM_BARU = {
    "users": (("email", "VARCHAR(254)"), ("google_sub", "VARCHAR(64)")),
    "sessions": (("dibuat", "DATETIME"), ("terakhir", "DATETIME"), ("perangkat", "VARCHAR(80)")),
}
INDEKS_UNIK_BARU = {"users": ("email", "google_sub")}


def _tambah_kolom_baru(eng):
    """Database lama: tambahkan kolom + indeks yang belum ada (semua boleh kosong, jadi data lama aman)."""
    insp = inspect(eng)
    with eng.begin() as conn:
        for tabel, daftar in KOLOM_BARU.items():
            kolom = {c["name"] for c in insp.get_columns(tabel)}
            for nama, tipe in daftar:
                if nama not in kolom:
                    conn.execute(text(f"ALTER TABLE {tabel} ADD COLUMN {nama} {tipe} NULL"))
        for tabel, daftar in INDEKS_UNIK_BARU.items():
            indeks = {i["name"] for i in insp.get_indexes(tabel)}
            for nama in daftar:
                if f"{tabel}_{nama}" not in indeks:
                    conn.execute(text(f"CREATE UNIQUE INDEX {tabel}_{nama} ON {tabel} ({nama})"))


def utc_now() -> datetime:
    """Waktu sekarang (UTC, tanpa zona) untuk disimpan di kolom DATETIME."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hari_ini():
    """Tanggal hari ini menurut WIB."""
    return datetime.now(WIB).date()
