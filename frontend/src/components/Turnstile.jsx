import { useEffect, useRef, useState } from 'react';
import { getAuthConfig } from '../services/authApi';

// Kotak anti-bot Cloudflare Turnstile. Aktif hanya kalau server memberi site key (lihat /api/auth/config).
let skripPromise;
const muatTurnstile = () => {
  skripPromise ||= new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
    script.async = true;
    script.onload = () => resolve(window.turnstile);
    script.onerror = () => {
      skripPromise = null;
      reject(new Error('Gagal memuat pemeriksaan anti-bot'));
    };
    document.head.appendChild(script);
  });
  return skripPromise;
};

// Site key dari server: undefined = sedang dicek, null = anti-bot tidak dipakai
// eslint-disable-next-line react-refresh/only-export-components
export const useTurnstileSiteKey = () => {
  const [siteKey, setSiteKey] = useState(undefined);
  useEffect(() => {
    let alive = true;
    getAuthConfig()
      .then((c) => alive && setSiteKey(c.turnstile_site_key || null))
      .catch(() => alive && setSiteKey(null));
    return () => { alive = false; };
  }, []);
  return siteKey;
};

// onToken(token) dipanggil saat lolos; onToken('') saat token kedaluwarsa/gagal.
// Token hanya bisa dipakai sekali: setelah dikirim ke server, pasang ulang komponen ini (ganti `key`).
const Turnstile = ({ siteKey, onToken }) => {
  const ref = useRef(null);
  const onTokenRef = useRef(onToken);
  const [gagalMuat, setGagalMuat] = useState(false);

  useEffect(() => {
    onTokenRef.current = onToken;
  }, [onToken]);

  useEffect(() => {
    let alive = true;
    let widgetId;
    muatTurnstile()
      .then((turnstile) => {
        if (!alive || !ref.current) return;
        widgetId = turnstile.render(ref.current, {
          sitekey: siteKey,
          theme: 'dark',
          // Layar HP sempit: versi ringkas (kotak normal butuh lebar minimal 300px)
          size: ref.current.offsetWidth < 300 ? 'compact' : 'flexible',
          callback: (token) => onTokenRef.current(token),
          'expired-callback': () => onTokenRef.current(''),
          'error-callback': () => onTokenRef.current(''), // Turnstile mencoba lagi sendiri (retry: auto)
        });
      })
      .catch(() => alive && setGagalMuat(true));
    return () => {
      alive = false;
      if (widgetId !== undefined) {
        try { window.turnstile?.remove(widgetId); } catch { /* sudah dilepas */ }
      }
    };
  }, [siteKey]);

  return (
    <div>
      <div ref={ref} className="flex justify-center min-h-[65px]" />
      {gagalMuat && (
        <p className="text-xs text-amber-300 text-center mt-1">
          Pemeriksaan anti-bot tidak bisa dimuat. Periksa koneksi internet lalu muat ulang halaman.
        </p>
      )}
    </div>
  );
};

export default Turnstile;
