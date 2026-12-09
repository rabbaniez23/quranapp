# Rencana insiden TemanTahfidz

Pegangan kalau ada dugaan kebocoran data, akun dibobol, atau server diambil alih.
Baca sekali sekarang supaya saat panik tidak perlu berpikir dari nol.

## Tanda-tanda

- Pengguna menerima email "Kata sandi TemanTahfidz kamu baru saja diganti" padahal tidak menggantinya.
- Lonjakan pendaftaran atau login gagal (`darurat.py status`, *Security → Events* di Cloudflare).
- File, proses, akun Linux, atau `crontab` yang tidak kamu kenal di server; CPU tinggi terus-menerus.
- Isi website berubah tanpa kamu deploy.

## Satu jam pertama

Catat jam berapa kamu tahu, dan simpan bukti (salin log, screenshot) **sebelum** mengubah apa pun.

Perintah di bawah untuk website yang sudah jalan sebagai user `temantahfidz` (`deploy/pisah-akun.sh`).
Sebelum dipisah: `systemctl --user stop|start quranapp`, folder `~/apps/quranapp`, backup di `~/backup/quranapp`.

1. **Hentikan kebocoran.** Kalau server dicurigai diambil alih, matikan website dulu:
   `sudo systemctl stop temantahfidz` (pengunjung melihat error, tapi data tidak bisa diambil lewat web).
2. **Keluarkan semua sesi**:
   `sudo -u temantahfidz /srv/temantahfidz/backend/.venv/bin/python /srv/temantahfidz/backend/darurat.py keluarkan-semua`
   Kalau hanya satu akun yang dibobol: `... darurat.py kunci <username>`.
3. **Ganti semua rahasia** di `/srv/temantahfidz/backend/.env` (`sudo nano ...`), lalu restart:
   - sandi database: `sudo mariadb -e "ALTER USER 'quranapp'@'localhost' IDENTIFIED BY '<sandi baru>'"`, lalu ubah `DATABASE_URL`
   - Sandi Aplikasi Gmail (`SMTP_PASSWORD`): cabut di myaccount.google.com/apppasswords, buat yang baru
   - `AI_KUNCI` (sama di server dan komputer AI): `python3 -c "import secrets;print(secrets.token_hex(24))"`
   - `TURNSTILE_SECRET_KEY`: *Rotate secret key* di Cloudflare → Turnstile
   - token Cloudflare Tunnel, kalau server benar-benar diambil alih: buat tunnel baru, hapus yang lama
4. **Cari dan tutup celahnya** (update library, kembalikan deploy terakhir, hapus akses SSH/akun asing).
   Kalau server sudah tidak bisa dipercaya, pasang ulang dari nol lalu pulihkan dari backup.
5. **Pulihkan data** kalau ada yang rusak atau dihapus (lihat di bawah).

## Kewajiban memberi tahu (UU No. 27/2022 tentang PDP, Pasal 46)

Kalau data pribadi pengguna (nama, email, hash kata sandi, riwayat murojaah) terbuka ke pihak lain,
**paling lambat 3 × 24 jam** sejak diketahui, beri tahu secara tertulis:

1. **pengguna yang terdampak** (email), dan
2. **lembaga penyelenggara pelindungan data pribadi** (cek kanal pelaporan terbaru di situs Komdigi).

Isi pemberitahuan minimal: data apa yang terbuka, kapan dan bagaimana, serta apa yang sudah dilakukan.
Contoh email ke pengguna:

> **Pemberitahuan keamanan akun TemanTahfidz**
>
> Assalamu'alaikum. Pada [tanggal], kami menemukan [apa yang terjadi]. Data yang mungkin terbuka:
> [nama, email, kata sandi dalam bentuk acak/hash, riwayat murojaah]. Kata sandi tidak disimpan dalam
> bentuk asli. Kami sudah [mengeluarkan semua sesi, menutup celah, ...].
> Mohon ganti kata sandimu lewat "Lupa kata sandi", dan ganti juga di layanan lain kalau kamu memakai
> kata sandi yang sama. Pertanyaan: balas email ini. Mohon maaf atas ketidaknyamanannya.

## Memulihkan dari backup

Backup harian ada di server (`/var/backups/temantahfidz/*.sql.gz`, 14 hari, hanya bisa dibaca dengan sudo)
dan salinan terenkripsinya di laptop (`%USERPROFILE%\Backup\TemanTahfidz\*.sql.gz.gpg`, 90 hari).

```bash
# Dari backup di server
sudo ls -t /var/backups/temantahfidz/          # pilih file yang mau dipulihkan
sudo systemctl stop temantahfidz
sudo zcat /var/backups/temantahfidz/quranapp-YYYYMMDD-HHMM.sql.gz | sudo mariadb quranapp
sudo systemctl start temantahfidz

# Dari salinan terenkripsi (di laptop, Git Bash; butuh kunci rahasia backup yang sudah di-import)
gpg --decrypt quranapp-YYYYMMDD-HHMM.sql.gz.gpg > pulih.sql.gz
scp pulih.sql.gz hp-server:   # lalu di server: zcat ~/pulih.sql.gz | sudo mariadb quranapp ; rm ~/pulih.sql.gz
```

Dump berisi `DROP TABLE` + `CREATE TABLE` untuk setiap tabel, jadi isi database diganti sepenuhnya
dengan isi backup (data setelah jam backup hilang).

## Uji pulih (sebulan sekali, ±5 menit)

Backup yang tidak pernah dicoba dipulihkan belum tentu bisa dipakai.

```bash
B=$(sudo sh -c 'ls -t /var/backups/temantahfidz/*.sql.gz | head -1')
sudo mariadb -e "CREATE DATABASE uji_pulih"
sudo zcat "$B" | sudo mariadb uji_pulih
sudo mariadb uji_pulih -e "SELECT COUNT(*) AS akun FROM users; SELECT COUNT(*) AS murojaah FROM murojaah_sesi"
sudo mariadb quranapp  -e "SELECT COUNT(*) AS akun FROM users; SELECT COUNT(*) AS murojaah FROM murojaah_sesi"
sudo mariadb -e "DROP DATABASE uji_pulih"
```

Angkanya harus sama atau hampir sama. Sekalian buka satu file `.gpg` di laptop dengan `gpg --decrypt`
untuk memastikan kunci rahasia backup masih ada dan bisa dipakai.

## Setelah insiden

Tulis kronologi singkat (kapan tahu, apa penyebabnya, apa yang dilakukan, apa yang diubah supaya tidak
terulang), lalu perbarui dokumen ini kalau ada langkah yang ternyata kurang.
