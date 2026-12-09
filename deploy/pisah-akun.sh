#!/bin/bash
# Pindahkan TemanTahfidz ke user Linux sendiri ("temantahfidz": tanpa login, tanpa sudo, tanpa docker),
# supaya kalau website lain di server ini kebobolan, data TemanTahfidz tidak ikut terbuka (dan sebaliknya).
#
# Jalankan dari akun admin (yang sekarang menjalankan website), satu langkah per perintah:
#   sudo bash deploy/pisah-akun.sh siapkan     buat user, folder, salinan kode, .env, venv; uji di port 8011.
#                                              Website lama tetap jalan, belum ada yang berubah untuk pengunjung.
#   sudo bash deploy/pisah-akun.sh pindah      service lama dimatikan, service baru dinyalakan (±5 detik).
#                                              Kalau service baru tidak sehat, otomatis kembali ke yang lama.
#   sudo bash deploy/pisah-akun.sh cek         periksa hasilnya (boleh dijalankan kapan saja)
#   sudo bash deploy/pisah-akun.sh bersihkan   setelah beberapa hari lancar: hapus .env & backup lama di home admin
#   sudo bash deploy/pisah-akun.sh kembalikan  darurat: kembali ke service lama
set -euo pipefail

PERINTAH="${1:-}"
case "$PERINTAH" in
    siapkan|pindah|cek|bersihkan|kembalikan) ;;
    *) sed -n '2,12p' "$0"; exit 1 ;;
esac

gagal() { printf '\nGAGAL: %s\n' "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || gagal "jalankan dengan sudo: sudo bash $0 $PERINTAH"
ADMIN="${SUDO_USER:-}"
[ -n "$ADMIN" ] && [ "$ADMIN" != root ] || gagal "jalankan lewat sudo dari akun admin, bukan dari login root"
ADMIN_HOME=$(getent passwd "$ADMIN" | cut -d: -f6)
[ -d "$ADMIN_HOME" ] || gagal "folder home $ADMIN tidak ditemukan"

APP_USER=temantahfidz
GRUP_KUNJUNGAN=kunjungan
LAMA="$ADMIN_HOME/apps/quranapp"
BARU=/srv/temantahfidz
KUNJUNGAN=/var/lib/hp-monitor-kunjungan
BACKUP=/var/backups/temantahfidz
BACKUP_ENKRIPSI=/var/backups/temantahfidz-terenkripsi
SUDOERS=/etc/sudoers.d/temantahfidz
UJI=/run/systemd/system/temantahfidz.service.d

langkah() { printf '\n== %s\n' "$*"; }
sebagai_admin() { sudo -u "$ADMIN" -H "$@"; }
user_systemctl() { systemctl --user -M "$ADMIN@" "$@"; }

# Website menjawab dan database tersambung (login salah harus dijawab 401, bukan error)
sehat() {
    local port=$1
    for _ in $(seq 1 60); do
        if curl -fsS -o /dev/null --max-time 2 "http://127.0.0.1:$port/api/auth/config" 2>/dev/null; then
            local kode
            kode=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X POST -H 'Content-Type: application/json' \
                -d '{"username":"uji_pisah_akun","password":"bukan-sandi-asli"}' "http://127.0.0.1:$port/api/auth/masuk")
            [ "$kode" = 401 ] && return 0
            echo "login uji dijawab $kode (harusnya 401)"
            return 1
        fi
        sleep 0.5
    done
    echo "tidak menjawab di port $port"
    return 1
}

hapus_uji() {
    rm -rf "$UJI"
    systemctl daemon-reload
}

siapkan() {
    [ -f "$LAMA/backend/.env" ] || gagal "tidak menemukan $LAMA/backend/.env"
    [ -f "$LAMA/frontend/dist/index.html" ] || gagal "belum ada $LAMA/frontend/dist (deploy dulu)"
    systemctl is-active --quiet temantahfidz.service && gagal "temantahfidz.service sudah jalan; sudah pernah dipindah?"

    langkah "1/9 Grup '$GRUP_KUNJUNGAN' dan user '$APP_USER' (tanpa login, tanpa sudo/docker)"
    getent group "$GRUP_KUNJUNGAN" >/dev/null || groupadd --system "$GRUP_KUNJUNGAN"
    id "$APP_USER" >/dev/null 2>&1 || useradd --system --user-group --home-dir /nonexistent --no-create-home \
        --shell /usr/sbin/nologin "$APP_USER"
    usermod -a -G "$GRUP_KUNJUNGAN" "$APP_USER"
    id "$APP_USER"

    langkah "2/9 Salinan kode di $BARU (milik $ADMIN, user $APP_USER hanya bisa membaca)"
    install -d -o "$ADMIN" -g "$ADMIN" -m 755 "$BARU"
    if [ ! -d "$BARU/.git" ]; then
        sebagai_admin git clone -q "$LAMA" "$BARU"
        sebagai_admin git -C "$BARU" remote set-url origin "$(sebagai_admin git -C "$LAMA" remote get-url origin)"
    fi
    sebagai_admin git -C "$BARU" pull -q --ff-only || echo "(peringatan: gagal mengambil versi terbaru dari GitHub)"
    sebagai_admin git -C "$BARU" log --oneline -1

    langkah "3/9 Lingkungan Python (backend/requirements-server.txt)"
    [ -x "$BARU/backend/.venv/bin/python" ] || sebagai_admin python3 -m venv "$BARU/backend/.venv"
    sebagai_admin "$BARU/backend/.venv/bin/python" -m pip install -q -r "$BARU/backend/requirements-server.txt"

    langkah "4/9 Tampilan website (frontend/dist) dari folder lama"
    sebagai_admin rm -rf "$BARU/frontend/dist"
    sebagai_admin cp -a "$LAMA/frontend/dist" "$BARU/frontend/dist"

    langkah "5/9 Rahasia (.env): hanya bisa dibaca user $APP_USER"
    install -o "$APP_USER" -g "$APP_USER" -m 600 "$LAMA/backend/.env" "$BARU/backend/.env"
    stat -c '%A %U:%G %n' "$BARU/backend/.env"

    langkah "6/9 Folder catatan kunjungan (bersama dashboard) dan folder backup"
    install -d -o "$ADMIN" -g "$GRUP_KUNJUNGAN" -m 3770 "$KUNJUNGAN"
    install -d -o "$APP_USER" -g "$APP_USER" -m 700 "$BACKUP"
    install -d -o "$APP_USER" -g "$APP_USER" -m 755 "$BACKUP_ENKRIPSI"
    stat -c '%A %U:%G %n' "$KUNJUNGAN" "$BACKUP" "$BACKUP_ENKRIPSI"

    langkah "7/9 Service systemd (dipasang, belum dinyalakan)"
    install -m 644 "$BARU/deploy/temantahfidz.service" "$BARU/deploy/temantahfidz-backup.service" \
        "$BARU/deploy/temantahfidz-backup.timer" /etc/systemd/system/
    systemctl daemon-reload

    langkah "8/9 Izin sempit untuk $ADMIN tanpa sandi: restart website, backup manual, alat darurat"
    local tmp
    tmp=$(mktemp)
    cat > "$tmp" <<EOF
# Dibuat oleh deploy/pisah-akun.sh (TemanTahfidz)
$ADMIN ALL=(root) NOPASSWD: /usr/bin/systemctl restart temantahfidz, /usr/bin/systemctl start temantahfidz-backup
$ADMIN ALL=($APP_USER) NOPASSWD: $BARU/backend/.venv/bin/python $BARU/backend/darurat.py *
EOF
    visudo -cf "$tmp" >/dev/null || { rm -f "$tmp"; gagal "aturan sudoers tidak valid"; }
    install -o root -g root -m 440 "$tmp" "$SUDOERS"
    rm -f "$tmp"

    langkah "9/9 Uji coba service baru di port 8011 (website lama tetap di 8010)"
    mkdir -p "$UJI"
    printf '[Service]\nEnvironment=PORT=8011\nRestart=no\n' > "$UJI/uji.conf"
    systemctl daemon-reload
    if ! systemctl start temantahfidz.service || ! sehat 8011; then
        journalctl -u temantahfidz -n 30 --no-pager || true
        systemctl stop temantahfidz.service || true
        hapus_uji
        gagal "service baru belum sehat (lihat log di atas). Website lama tidak tersentuh."
    fi
    systemctl stop temantahfidz.service
    hapus_uji
    echo "OK: service baru jalan sebagai $APP_USER, database tersambung."
    # Login uji tadi tercatat sebagai kunjungan: file harus milik $APP_USER dan bisa dibaca dashboard (644)
    local catatan="$KUNJUNGAN/tahfidz.jsonl" izin
    izin=$(stat -c '%a %U' "$catatan" 2>/dev/null || true)
    if [ "$izin" = "644 $APP_USER" ]; then
        echo "OK: catatan kunjungan bisa ditulis ($izin)"
        rm -f "$catatan"  # buang baris uji supaya tidak ikut terhitung di dashboard
    elif [ -n "$izin" ]; then
        echo "PERINGATAN: izin catatan kunjungan '$izin' (harusnya '644 $APP_USER'); dashboard mungkin tidak bisa membaca"
    else
        echo "PERINGATAN: catatan kunjungan tidak terbentuk di $KUNJUNGAN"
    fi
    echo
    echo "Siap. Pengunjung belum merasakan apa-apa. Langkah berikutnya: sudo bash $BARU/deploy/pisah-akun.sh pindah"
}

pindah() {
    [ -f /etc/systemd/system/temantahfidz.service ] || gagal "jalankan dulu: sudo bash $0 siapkan"
    [ -f "$BARU/backend/.env" ] || gagal "belum ada $BARU/backend/.env; jalankan dulu: siapkan"
    hapus_uji

    langkah "1/3 Matikan service lama (user $ADMIN), nyalakan service baru (user $APP_USER)"
    user_systemctl stop quranapp.service || true
    systemctl enable temantahfidz.service
    if ! systemctl start temantahfidz.service || ! sehat 8010; then
        journalctl -u temantahfidz -n 30 --no-pager || true
        systemctl disable --now temantahfidz.service || true
        user_systemctl start quranapp.service
        gagal "service baru tidak sehat, website sudah dikembalikan ke service lama"
    fi
    user_systemctl disable quranapp.service || true  # tidak ikut menyala lagi saat boot
    echo "OK: website sekarang jalan sebagai $APP_USER"

    langkah "2/3 Backup harian pindah ke systemd timer (jalan sebagai $APP_USER)"
    { crontab -u "$ADMIN" -l 2>/dev/null || true; } | { grep -v 'deploy/backup-db.sh' || true; } | crontab -u "$ADMIN" -
    systemctl enable --now temantahfidz-backup.timer
    if systemctl start temantahfidz-backup.service; then
        journalctl -u temantahfidz-backup -n 2 --no-pager -o cat
    else
        journalctl -u temantahfidz-backup -n 20 --no-pager || true
        echo "PERINGATAN: backup uji gagal (website tetap jalan). Kirim log di atas untuk diperiksa."
    fi

    langkah "3/3 Pemeriksaan"
    cek
    echo
    echo "Selesai. Mulai sekarang deploy memakai $BARU dan: sudo systemctl restart temantahfidz"
}

cek() {
    local pid
    pid=$(systemctl show -p MainPID --value temantahfidz.service 2>/dev/null || echo 0)
    echo "Service website     : $(systemctl is-active temantahfidz.service 2>/dev/null || true)"
    echo "Jalan sebagai user  : $([ "${pid:-0}" != 0 ] && stat -c %U "/proc/$pid" 2>/dev/null || echo -)"
    echo "Grup user $APP_USER : $(id -nG "$APP_USER" 2>/dev/null || echo 'belum ada')"
    echo "Website lokal       : $(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8010/api/auth/config || true)"
    echo "Izin .env           : $(stat -c '%A %U:%G' "$BARU/backend/.env" 2>/dev/null || echo 'belum ada')"
    if sudo -u "$ADMIN" test -r "$BARU/backend/.env"; then
        echo "PERINGATAN          : $ADMIN masih bisa membaca .env baru"
    else
        echo ".env dari $ADMIN     : tidak bisa dibaca tanpa sudo (bagus)"
    fi
    [ -f "$LAMA/backend/.env" ] && echo "Sisa .env lama      : masih ada di $LAMA/backend (hapus dengan: bersihkan)"
    echo "Tingkat pembatasan  : $(systemd-analyze security temantahfidz.service 2>/dev/null | tail -n 1 | sed 's/.*: //' || true)"
    echo "Jadwal backup       : $(systemctl list-timers temantahfidz-backup.timer --no-legend 2>/dev/null | awk '{print $1, $2, $3}' || true)"
    echo "Backup terenkripsi  : $(ls -t "$BACKUP_ENKRIPSI" 2>/dev/null | head -n 1 || true)"
}

bersihkan() {
    systemctl is-active --quiet temantahfidz.service || gagal "service baru belum jalan; jangan dibersihkan dulu"
    langkah "Pindahkan backup lama ke folder user $APP_USER"
    if [ -d "$ADMIN_HOME/backup/quranapp" ]; then
        find "$ADMIN_HOME/backup/quranapp" -maxdepth 1 -name '*.sql.gz' -exec mv -n {} "$BACKUP/" \;
        [ -d "$ADMIN_HOME/backup/quranapp/terenkripsi" ] && \
            find "$ADMIN_HOME/backup/quranapp/terenkripsi" -maxdepth 1 -name '*.gpg' -exec mv -n {} "$BACKUP_ENKRIPSI/" \;
        chown -R "$APP_USER:$APP_USER" "$BACKUP" "$BACKUP_ENKRIPSI"
        chmod 600 "$BACKUP"/*.sql.gz 2>/dev/null || true
        chmod 644 "$BACKUP_ENKRIPSI"/*.gpg 2>/dev/null || true
        ls "$BACKUP" | tail -n 3
    fi
    langkah "Hapus salinan rahasia lama dan service lama di akun $ADMIN"
    [ -f "$LAMA/backend/.env" ] && shred -u "$LAMA/backend/.env" && echo "dihapus: $LAMA/backend/.env"
    rm -rf "$LAMA/backend/.venv-lama"
    rm -f "$ADMIN_HOME/.config/systemd/user/quranapp.service"
    user_systemctl daemon-reload || true
    echo "Folder $LAMA tidak dipakai lagi (tanpa rahasia). Boleh dihapus kapan saja."
}

kembalikan() {
    [ -f "$LAMA/backend/.env" ] || gagal "service lama tidak bisa dinyalakan: $LAMA/backend/.env sudah dihapus"
    langkah "Kembali ke service lama (user $ADMIN)"
    hapus_uji
    systemctl disable --now temantahfidz.service temantahfidz-backup.timer || true
    user_systemctl enable --now quranapp.service
    { crontab -u "$ADMIN" -l 2>/dev/null | grep -v 'deploy/backup-db.sh' || true
      echo "30 2 * * * \$HOME/apps/quranapp/deploy/backup-db.sh >> \$HOME/backup/quranapp/backup.log 2>&1"; } \
        | crontab -u "$ADMIN" -
    sehat 8010 && echo "OK: website kembali memakai service lama."
}

"$PERINTAH"
