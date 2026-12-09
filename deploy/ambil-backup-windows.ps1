<#
Ambil salinan backup TERENKRIPSI TemanTahfidz dari hp-server ke laptop ini (backup di luar server).
File .gpg hanya bisa dibuka dengan kunci rahasia backup, jadi aman disimpan di laptop atau
disinkronkan ke Google Drive. Kunci rahasianya JANGAN ditaruh di folder yang sama.

Jalankan sekali sekarang (PowerShell, dari folder repo):
    powershell -ExecutionPolicy Bypass -File deploy\ambil-backup-windows.ps1
Pasang jadwal harian otomatis (jam 09.00, atau begitu laptop menyala kalau terlewat):
    powershell -ExecutionPolicy Bypass -File deploy\ambil-backup-windows.ps1 -Pasang
Hasil dan catatan: %USERPROFILE%\Backup\TemanTahfidz (ambil-backup.log)
#>
param(
    [string]$Server = "hp-server",
    # Kosong = otomatis: folder user temantahfidz kalau sudah dipisah, kalau belum folder lama di home
    [string]$Sumber = "",
    [string]$Tujuan = (Join-Path $env:USERPROFILE "Backup\TemanTahfidz"),
    [int]$SimpanHari = 90,
    [switch]$Pasang
)
$ErrorActionPreference = "Stop"

if ($Pasang) {
    $aksi = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    $pemicu = New-ScheduledTaskTrigger -Daily -At 9am
    $setelan = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
    Register-ScheduledTask -TaskName "TemanTahfidz - ambil backup" -Action $aksi -Trigger $pemicu -Settings $setelan `
        -Description "Salin backup terenkripsi TemanTahfidz dari hp-server ke laptop" -Force | Out-Null
    Write-Output "Jadwal terpasang: setiap hari jam 09.00 (atau begitu laptop menyala kalau terlewat)."
    return
}

New-Item -ItemType Directory -Force -Path $Tujuan | Out-Null
$log = Join-Path $Tujuan "ambil-backup.log"

function Write-BackupLog([string]$pesan) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $pesan" | Add-Content -Path $log -Encoding UTF8
    Write-Output $pesan
}

try {
    if (-not $Sumber) {
        $cari = 'for d in /var/backups/temantahfidz-terenkripsi backup/quranapp/terenkripsi; do test -d $d && echo $d && break; done'
        $Sumber = "$(& ssh -o BatchMode=yes -o ConnectTimeout=15 $Server $cari)".Trim()
        if ($LASTEXITCODE -ne 0 -or -not $Sumber) { throw "folder backup terenkripsi tidak ditemukan di $Server" }
    }
    $daftar = & ssh -o BatchMode=yes -o ConnectTimeout=15 $Server "ls -1 $Sumber"
    if ($LASTEXITCODE -ne 0) { throw "tidak bisa membaca daftar backup di $Server (ssh kode $LASTEXITCODE)" }
    $baru = 0
    foreach ($nama in @($daftar)) {
        # Hanya nama file backup yang wajar (jangan percaya begitu saja isi daftar dari server)
        if ($nama -notmatch '^[A-Za-z0-9._-]+\.sql\.gz\.gpg$') { continue }
        $lokal = Join-Path $Tujuan $nama
        if (Test-Path $lokal) { continue }
        & scp -q -p -o BatchMode=yes "${Server}:$Sumber/$nama" "$lokal.sebagian"
        if ($LASTEXITCODE -ne 0) { throw "gagal menyalin $nama (scp kode $LASTEXITCODE)" }
        Move-Item -Force "$lokal.sebagian" $lokal
        $baru++
    }
    $batas = (Get-Date).AddDays(-$SimpanHari)
    $lama = @(Get-ChildItem -Path $Tujuan -Filter "*.sql.gz.gpg" | Where-Object { $_.LastWriteTime -lt $batas })
    $lama | Remove-Item
    $total = @(Get-ChildItem -Path $Tujuan -Filter "*.sql.gz.gpg").Count
    Write-BackupLog "OK: $baru backup baru, $($lama.Count) backup lama dihapus, total $total di $Tujuan"
}
catch {
    Write-BackupLog "GAGAL: $_"
    exit 1
}
