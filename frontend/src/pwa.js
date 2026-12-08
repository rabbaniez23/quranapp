import { useSyncExternalStore } from 'react';
import { registerSW } from 'virtual:pwa-register';

// Supaya TemanTahfidz bisa di-"Install" dari Chrome dan terbuka seperti aplikasi.
// Chrome mengirim `beforeinstallprompt` sekali, bisa sebelum komponen mana pun dimuat,
// jadi ditangkap di sini (dipanggil dari main.jsx) lalu dibagikan ke tombol Install.

let promptInstall = null; // event dari Chrome; ada = aplikasi bisa di-install sekarang
const pendengar = new Set();
const kabari = () => pendengar.forEach((fn) => fn());

export function mulaiPWA() {
  registerSW({ immediate: true });

  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault(); // jangan munculkan banner bawaan; pakai tombol kita sendiri
    promptInstall = e;
    kabari();
  });
  window.addEventListener('appinstalled', () => {
    promptInstall = null;
    kabari();
  });
}

// Membuka jendela "Install aplikasi" milik Chrome. Hasil: true kalau pengguna menyetujui.
export async function installAplikasi() {
  if (!promptInstall) return false;
  const e = promptInstall;
  promptInstall = null; // satu event hanya bisa dipakai sekali
  kabari();
  e.prompt();
  const { outcome } = await e.userChoice;
  return outcome === 'accepted';
}

const langganan = (fn) => {
  pendengar.add(fn);
  return () => pendengar.delete(fn);
};

// true kalau tombol Install perlu ditampilkan
export const useBisaInstall = () => useSyncExternalStore(langganan, () => promptInstall !== null);
