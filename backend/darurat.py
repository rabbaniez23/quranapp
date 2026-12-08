"""Alat darurat untuk dijalankan di server (dari folder backend) saat ada dugaan akun atau server kebobolan.
Lihat juga deploy/INSIDEN.md.

    .venv/bin/python darurat.py status               ringkasan akun, sesi, dan pendaftaran
    .venv/bin/python darurat.py sesi <username>      perangkat yang sedang masuk ke akun itu
    .venv/bin/python darurat.py keluarkan <username> keluarkan akun itu dari semua perangkat
    .venv/bin/python darurat.py kunci <username>     matikan kata sandinya + keluarkan dari semua perangkat
                                                     (pemiliknya membuat sandi baru lewat "Lupa kata sandi")
    .venv/bin/python darurat.py keluarkan-semua      SEMUA pengguna keluar dari semua perangkat

Perintah yang mengubah data meminta konfirmasi (ketik "ya"); tambahkan --ya untuk melewatinya.
"""
import sys
from datetime import timedelta

from sqlalchemy import delete, func, select, update

import database as db

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _konfirmasi(pesan: str) -> bool:
    if "--ya" in sys.argv:
        return True
    return input(f"{pesan} Ketik 'ya' untuk lanjut: ").strip().lower() == "ya"


def _akun(conn, username: str):
    user = conn.execute(select(db.users).where(db.users.c.username == username.strip().lower())).first()
    if user is None:
        sys.exit(f"Akun '{username}' tidak ditemukan.")
    return user


def status():
    now = db.utc_now()
    with db.engine.connect() as conn:
        hitung = lambda q: conn.execute(q).scalar()  # noqa: E731
        print("Akun                  :", hitung(select(func.count()).select_from(db.users)))
        print("Akun baru 24 jam      :", hitung(select(func.count()).select_from(db.users).where(
            db.users.c.dibuat > now - timedelta(days=1))))
        print("Sesi aktif            :", hitung(select(func.count()).select_from(db.sessions).where(
            db.sessions.c.kedaluwarsa > now)))
        print("Pendaftaran menunggu  :", hitung(select(func.count()).select_from(db.pendaftaran).where(
            db.pendaftaran.c.kedaluwarsa > now)))
        print("Kode reset aktif      :", hitung(select(func.count()).select_from(db.reset_sandi).where(
            db.reset_sandi.c.kedaluwarsa > now)))
        kuota_habis = hitung(select(func.count()).select_from(db.batas_kode).where(
            db.batas_kode.c.mulai > now - timedelta(days=1),
            (db.batas_kode.c.kirim >= 10) | (db.batas_kode.c.gagal >= 10)))
        print("Email/akun kuota habis:", kuota_habis, "(banyak = tanda ada yang menyerang)")
        teratas = conn.execute(
            select(db.users.c.username, func.count().label("n"))
            .join(db.sessions, db.sessions.c.user_id == db.users.c.id)
            .where(db.sessions.c.kedaluwarsa > now)
            .group_by(db.users.c.username).order_by(func.count().desc()).limit(5)).all()
    print("Sesi terbanyak        :", ", ".join(f"{u} ({n})" for u, n in teratas) or "-")


def sesi(username: str):
    with db.engine.connect() as conn:
        user = _akun(conn, username)
        rows = conn.execute(select(db.sessions).where(
            db.sessions.c.user_id == user.id, db.sessions.c.kedaluwarsa > db.utc_now())).all()
    print(f"{user.username} ({user.nama}): {len(rows)} perangkat (waktu UTC)")
    for r in rows:
        print(f"  {r.token_hash[:16]}  {r.perangkat or 'perangkat lama':<24} masuk {r.dibuat}  terakhir {r.terakhir}")


def keluarkan(username: str):
    with db.engine.begin() as conn:
        user = _akun(conn, username)
        n = conn.execute(delete(db.sessions).where(db.sessions.c.user_id == user.id)).rowcount
    print(f"{user.username}: {n} sesi dikeluarkan.")


def kunci(username: str):
    with db.engine.connect() as conn:
        user = _akun(conn, username)
    if not _konfirmasi(f"Kata sandi '{user.username}' akan dimatikan dan semua sesinya dikeluarkan."):
        return print("Dibatalkan.")
    with db.engine.begin() as conn:
        conn.execute(update(db.users).where(db.users.c.id == user.id).values(password_hash="!"))
        n = conn.execute(delete(db.sessions).where(db.sessions.c.user_id == user.id)).rowcount
        conn.execute(delete(db.reset_sandi).where(db.reset_sandi.c.user_id == user.id))
    print(f"{user.username}: kata sandi dimatikan, {n} sesi dikeluarkan.")
    print("Pemiliknya bisa membuat sandi baru lewat 'Lupa kata sandi' (kode dikirim ke emailnya)"
          + (", atau masuk dengan Google." if user.google_sub else "."))


def keluarkan_semua():
    if not _konfirmasi("SEMUA pengguna akan dikeluarkan dari semua perangkat."):
        return print("Dibatalkan.")
    with db.engine.begin() as conn:
        n = conn.execute(delete(db.sessions)).rowcount
        conn.execute(delete(db.reset_sandi))  # kode reset yang mungkin sudah dicuri ikut tidak berlaku
    print(f"{n} sesi dikeluarkan. Semua pengguna harus masuk lagi.")


PERINTAH = {"status": (status, 0), "sesi": (sesi, 1), "keluarkan": (keluarkan, 1), "kunci": (kunci, 1),
            "keluarkan-semua": (keluarkan_semua, 0)}

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--ya"]
    if not args or args[0] not in PERINTAH or len(args) - 1 != PERINTAH[args[0]][1]:
        sys.exit(__doc__)
    fungsi, _ = PERINTAH[args[0]]
    fungsi(*args[1:])
