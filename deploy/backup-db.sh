#!/bin/bash
# Backup harian database TemanTahfidz (MariaDB). Salinan lebih dari 14 hari dihapus.
# Kredensial dibaca dari backend/.env (DATABASE_URL), tidak ditulis di sini.
#
# Hasil:
#   $BACKUP_DIR/<db>-<waktu>.sql.gz                   untuk pemulihan cepat di server ini
#   $BACKUP_DIR/terenkripsi/<db>-<waktu>.sql.gz.gpg   dienkripsi dengan deploy/kunci-backup-publik.asc;
#       hanya bisa dibuka dengan kunci rahasia yang disimpan di luar server. Salinan ini yang dibawa
#       ke tempat lain (laptop: deploy/ambil-backup-windows.ps1).
#
# Pasang (crontab -e):  30 2 * * * $HOME/apps/quranapp/deploy/backup-db.sh >> $HOME/backup/quranapp/backup.log 2>&1
# Bisa diatur lewat env: APP_DIR (folder repo), BACKUP_DIR, SIMPAN_HARI
set -euo pipefail

APP="${APP_DIR:-$HOME/apps/quranapp}"
TUJUAN="${BACKUP_DIR:-$HOME/backup/quranapp}"
SIMPAN_HARI="${SIMPAN_HARI:-14}"
KUNCI_PUBLIK="$APP/deploy/kunci-backup-publik.asc"

URL=$(sed -n 's/^DATABASE_URL=//p' "$APP/backend/.env" | tr -d '\r')
# mysql+pymysql://user:sandi@host:port/nama?charset=...
USER_DB=$(sed -E 's#^[^:]+://([^:]+):.*#\1#' <<<"$URL")
SANDI=$(sed -E 's#^[^:]+://[^:]+:([^@]*)@.*#\1#' <<<"$URL")
HOST=$(sed -E 's#^[^@]+@([^:/]+).*#\1#' <<<"$URL")
PORT=$(sed -nE 's#^[^@]+@[^:/]+:([0-9]+)/.*#\1#p' <<<"$URL")
NAMA=$(sed -E 's#^.*/([^/?]+)(\?.*)?$#\1#' <<<"$URL")

umask 077
mkdir -p "$TUJUAN/terenkripsi"
chmod 700 "$TUJUAN" "$TUJUAN/terenkripsi"
# Sandi lewat file sementara (bukan argumen), supaya tidak terlihat di daftar proses
CNF=$(mktemp)
GPG_HOME=$(mktemp -d)  # gpg butuh folder kerja; kunci publiknya dibaca langsung dari file
trap 'rm -rf "$CNF" "$GPG_HOME"' EXIT
printf '[client]\nuser=%s\npassword=%s\nhost=%s\nport=%s\n' "$USER_DB" "$SANDI" "$HOST" "${PORT:-3306}" > "$CNF"

FILE="$TUJUAN/$NAMA-$(date +%Y%m%d-%H%M).sql.gz"
mariadb-dump --defaults-extra-file="$CNF" --single-transaction --routines "$NAMA" | gzip > "$FILE"

# Pastikan backup-nya utuh: gzip tidak rusak dan dump selesai sampai baris terakhir
gzip -t "$FILE"
if ! zcat "$FILE" | tail -n 1 | grep -q '^-- Dump completed'; then
    echo "GAGAL: dump tidak lengkap: $FILE" >&2
    exit 1
fi

TERENKRIPSI=""
if [ -f "$KUNCI_PUBLIK" ]; then
    TERENKRIPSI="$TUJUAN/terenkripsi/$(basename "$FILE").gpg"
    GNUPGHOME="$GPG_HOME" gpg --batch --yes --quiet --trust-model always \
        --recipient-file "$KUNCI_PUBLIK" --output "$TERENKRIPSI" --encrypt "$FILE"
fi

find "$TUJUAN" -maxdepth 1 -name "$NAMA-*.sql.gz" -mtime +"$SIMPAN_HARI" -delete
find "$TUJUAN/terenkripsi" -maxdepth 1 -name "$NAMA-*.sql.gz.gpg" -mtime +"$SIMPAN_HARI" -delete
echo "backup: $FILE ($(du -h "$FILE" | cut -f1))${TERENKRIPSI:+, terenkripsi: $(basename "$TERENKRIPSI")}"
