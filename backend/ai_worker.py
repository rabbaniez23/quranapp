"""Server AI saja (model Quran Muaalem), untuk dijalankan di komputer ber-GPU.

Server utama (server.py dengan AI_SERVER=...) meneruskan cek hafalan ke sini. Tidak ada akun,
database, atau website di sini; yang boleh masuk hanya yang membawa AI_KUNCI yang sama.

Isi .env di komputer ini:
    AI_KUNCI=<kunci rahasia, sama dengan di server utama>
    AI_HOST=<IP Tailscale komputer ini>   (default 127.0.0.1)
    AI_PORT=8020

Jalankan (dari folder backend):
    .venv\\Scripts\\python ai_worker.py
    .venv\\Scripts\\pythonw ai_worker.py --log ai_worker.log   (tanpa jendela, untuk Task Scheduler)
"""
import glob
import hmac
import os
import socket
import sys
import threading
import time
from contextlib import asynccontextmanager

# pythonw tidak punya konsol: arahkan semua keluaran ke file log
if "--log" in sys.argv:
    _log = open(sys.argv[sys.argv.index("--log") + 1], "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log
else:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import uvicorn  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
from fastapi import FastAPI, Header, HTTPException, WebSocket  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))


def _model_tersimpan() -> bool:
    """Model Muaalem sudah ada lengkap di cache Hugging Face komputer ini?"""
    hub = os.getenv("HF_HUB_CACHE") or os.path.join(
        os.getenv("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface"), "hub")
    return bool(glob.glob(os.path.join(hub, "models--obadx--muaalem-model-v3_2", "snapshots", "*", "model.safetensors")))


# Model sudah tersimpan: jangan bertanya ke huggingface.co tiap menyala. Setelah laptop bangun dari
# sleep internet sering belum siap, dan tiap file dicoba ulang 5 kali sebelum memakai salinan lokal.
# Harus diatur sebelum transformers diimpor. Belum tersimpan: diunduh seperti biasa.
# (HF_HUB_OFFLINE=0 di .env untuk memaksa memeriksa versi baru.)
if _model_tersimpan():
    os.environ.setdefault("HF_HUB_OFFLINE", "1")

AI_KUNCI = os.getenv("AI_KUNCI", "")
HOST = os.getenv("AI_HOST", "127.0.0.1")
PORT = int(os.getenv("AI_PORT", "8020"))
SAVE_RECORDINGS = os.getenv("SIMPAN_REKAMAN") == "1"


def _jam() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def tunggu_alamat_siap():
    """Tunggu sampai HOST:PORT bisa dipakai, BARU model dimuat.

    Setelah laptop bangun dari sleep, IP Tailscale sering belum ada. Dulu model (±1 menit kerja berat)
    dimuat dulu, lalu gagal memakai alamatnya, keluar, dan diulang Task Scheduler semenit kemudian.
    """
    menunggu = False
    while True:
        try:
            with socket.socket(socket.AF_INET6 if ":" in HOST else socket.AF_INET) as s:
                s.bind((HOST, PORT))
            if menunggu:
                print(f"▶️ {HOST}:{PORT} sudah siap ({_jam()})")
            return
        except OSError as err:
            if not menunggu:
                print(f"⏸️ Menunggu {HOST}:{PORT} bisa dipakai ({err.strerror or err}); dicek tiap 5 detik ({_jam()})")
                menunggu = True
            time.sleep(5)


# Menunggu sebelum PyTorch/model diimpor, supaya selama menunggu hampir tidak memakai RAM.
if __name__ == "__main__":
    if not AI_KUNCI:
        sys.exit("AI_KUNCI belum diisi di .env")
    tunggu_alamat_siap()

from hafalan_ws import layani_hafalan  # noqa: E402
from tajwid import TajwidChecker  # noqa: E402

checker: TajwidChecker | None = None
gpu_lock = threading.Lock()  # satu GPU, jadi proses satu per satu


def kunci_cocok(kunci: str | None) -> bool:
    return bool(AI_KUNCI) and kunci is not None and hmac.compare_digest(kunci, AI_KUNCI)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global checker
    t = time.time()
    lokal = " dari salinan lokal" if os.getenv("HF_HUB_OFFLINE") == "1" else ""
    print(f"⏳ Memuat model tajwid{lokal}... ({_jam()})")
    checker = TajwidChecker()
    print(f"✅ Server AI siap di {checker.device.upper()} ({time.time() - t:.0f} detik), http://{HOST}:{PORT}")
    yield
    print(f"⏹️ Server AI berhenti ({_jam()})")


app = FastAPI(title="QuranApp AI", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/api/health")
def health(x_ai_kunci: str | None = Header(default=None)):
    if not kunci_cocok(x_ai_kunci):
        raise HTTPException(403, "Kunci salah")
    return {"status": "ok" if checker else "loading", "device": checker.device if checker else None,
            "rekaman": SAVE_RECORDINGS}


@app.websocket("/ws/ai")
async def ws_ai(ws: WebSocket):
    if not kunci_cocok(ws.headers.get("x-ai-kunci")):
        await ws.close(code=4403)
        return
    await ws.accept()
    if checker is None:
        await ws.send_json({"type": "error", "pesan": "Model masih dimuat, coba lagi sebentar."})
        await ws.close()
        return

    def predict(wave, ref):
        with gpu_lock:
            return checker.predict(wave, ref)

    await layani_hafalan(ws, predict, SAVE_RECORDINGS)


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
