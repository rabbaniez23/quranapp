import { apiFetch } from "./apiConfig";

// captcha = token kotak anti-bot (Turnstile); kosong kalau anti-bot tidak dipakai server

// Daftar langkah 1: kode verifikasi dikirim ke email. website = jebakan bot (selalu kosong untuk manusia)
export const daftar = (nama, username, email, password, website = "", captcha = "") =>
  apiFetch("/api/auth/daftar", { method: "POST", body: { nama, username, email, password, website, captcha } });

// Daftar langkah 2: kode benar → akun dibuat, hasil { token, user }
export const verifikasiDaftar = (email, kode) =>
  apiFetch("/api/auth/daftar/verifikasi", { method: "POST", body: { email, kode } });

export const kirimUlangKode = (email) =>
  apiFetch("/api/auth/daftar/kirim-ulang", { method: "POST", body: { email } });

// username boleh diisi username atau email. Setelah beberapa kali salah, server minta captcha (status 428).
export const masuk = (username, password, captcha = "") =>
  apiFetch("/api/auth/masuk", { method: "POST", body: { username, password, captcha } });

// Lupa kata sandi: kode dikirim ke email (jawaban selalu ok, terdaftar atau tidak emailnya)
export const lupaSandi = (email, captcha = "") =>
  apiFetch("/api/auth/lupa-sandi", { method: "POST", body: { email, captcha } });

export const gantiSandi = (email, kode, password) =>
  apiFetch("/api/auth/lupa-sandi/ganti", { method: "POST", body: { email, kode, password } });

// Ganti kata sandi dari halaman Akun (sandi lama benar → perangkat lain dikeluarkan)
export const gantiSandiAkun = (token, sandiLama, sandiBaru) =>
  apiFetch("/api/auth/ganti-sandi", { method: "POST", token, body: { sandi_lama: sandiLama, sandi_baru: sandiBaru } });

// Perangkat yang sedang masuk: [{ id, perangkat, dibuat, terakhir, ini }]
export const daftarSesi = (token) => apiFetch("/api/auth/sesi", { token }).then((json) => json.sesi);

export const keluarkanSesi = (token, id) =>
  apiFetch("/api/auth/sesi/keluar", { method: "POST", token, body: { id } });

export const keluarkanSesiLain = (token) =>
  apiFetch("/api/auth/sesi/keluar-lain", { method: "POST", token });

// Akun dengan kata sandi: isi password. Akun Google: isi konfirmasi = username.
export const hapusAkun = (token, password, konfirmasi) =>
  apiFetch("/api/auth/hapus-akun", { method: "POST", token, body: { password, konfirmasi } });

export const masukGoogle = (credential) =>
  apiFetch("/api/auth/google", { method: "POST", body: { credential } });

// { google_client_id, turnstile_site_key } — null kalau fiturnya belum diaktifkan di server
let configPromise;
export const getAuthConfig = () => {
  configPromise ||= apiFetch("/api/auth/config").catch((err) => {
    configPromise = null;
    throw err;
  });
  return configPromise;
};

export const saya = (token) => apiFetch("/api/auth/saya", { token }).then((json) => json.user);

export const keluar = (token) => apiFetch("/api/auth/keluar", { method: "POST", token });
