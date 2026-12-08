import { Download } from 'lucide-react';
import { installAplikasi, useBisaInstall } from '../pwa';

// Tombol "Install Aplikasi": hanya muncul kalau browser menawarkan install
// (Chrome/Edge, belum ter-install). Setelah di-install, tombol hilang sendiri.
const TombolInstall = ({ className = '', onSelesai }) => {
  const bisa = useBisaInstall();
  if (!bisa) return null;

  return (
    <button
      type="button"
      onClick={async () => { await installAplikasi(); onSelesai?.(); }}
      className={`flex items-center justify-center gap-2 px-4 py-2.5 text-sm font-medium text-emerald-300 border border-emerald-500/30 rounded-full hover:bg-emerald-500/10 transition-colors ${className}`}
    >
      <Download className="w-4 h-4" /> Install Aplikasi
    </button>
  );
};

export default TombolInstall;
