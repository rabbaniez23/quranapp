import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AlertCircle, AtSign, KeyRound, Lock, LogOut, Mail, Monitor, Smartphone, Trash2, User } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { daftarSesi, gantiSandiAkun, hapusAkun, keluarkanSesi, keluarkanSesiLain } from '../services/authApi';
import { initials } from '../components/layout/menu';

const Baris = ({ icon: Icon, label, value }) => (
  <div className="flex items-center gap-3 py-3">
    <Icon className="w-5 h-5 text-slate-500 shrink-0" />
    <div className="min-w-0">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="text-white break-all">{value || '–'}</p>
    </div>
  </div>
);

const Galat = ({ pesan }) => pesan && (
  <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
    <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" /> {pesan}
  </div>
);

const Berhasil = ({ pesan }) => pesan && (
  <p role="status" className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-300">{pesan}</p>
);

const KolomSandi = ({ label, value, onChange, autoComplete, autoFocus }) => (
  <label className="block text-sm text-slate-300">
    {label}
    <div className="relative mt-1.5">
      <Lock className="absolute left-4 top-3.5 w-5 h-5 text-slate-500" />
      <input type="password" value={value} onChange={(e) => onChange(e.target.value)} autoComplete={autoComplete}
        autoFocus={autoFocus}
        className="w-full bg-slate-900/50 border border-slate-700 focus:border-emerald-500 rounded-xl py-3 pl-12 pr-4 text-white focus:outline-none" />
    </div>
  </label>
);

// "2026-12-09T03:15:00Z" → "5 menit lalu" / "3 hari lalu" / "9 Des 2026"
const waktuRelatif = (iso) => {
  if (!iso) return '–';
  const detik = (Date.now() - new Date(iso).getTime()) / 1000;
  if (detik < 120) return 'baru saja';
  if (detik < 3600) return `${Math.floor(detik / 60)} menit lalu`;
  if (detik < 86400) return `${Math.floor(detik / 3600)} jam lalu`;
  if (detik < 86400 * 30) return `${Math.floor(detik / 86400)} hari lalu`;
  return new Date(iso).toLocaleDateString('id-ID', { day: 'numeric', month: 'short', year: 'numeric' });
};

// Ganti kata sandi (akun yang punya kata sandi): sandi lama → sandi baru, perangkat lain dikeluarkan
const GantiSandi = ({ token, onBerhasil }) => {
  const [buka, setBuka] = useState(false);
  const [lama, setLama] = useState('');
  const [baru, setBaru] = useState('');
  const [ulang, setUlang] = useState('');
  const [error, setError] = useState(null);
  const [info, setInfo] = useState(null);
  const [loading, setLoading] = useState(false);

  const tutup = () => {
    setBuka(false);
    setLama('');
    setBaru('');
    setUlang('');
    setError(null);
  };

  const simpan = async (e) => {
    e.preventDefault();
    if (!lama) return setError('Masukkan kata sandi lama.');
    if (baru.length < 8) return setError('Kata sandi baru minimal 8 karakter.');
    if (baru !== ulang) return setError('Kata sandi baru tidak sama.');
    setLoading(true);
    setError(null);
    try {
      await gantiSandiAkun(token, lama, baru);
      tutup();
      setInfo('Kata sandi berhasil diganti. Semua perangkat lain sudah dikeluarkan.');
      onBerhasil();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  if (!buka) {
    return (
      <div className="space-y-3">
        <Berhasil pesan={info} />
        <button onClick={() => { setBuka(true); setInfo(null); }}
          className="px-4 py-2.5 rounded-xl bg-slate-700 hover:bg-slate-600 text-white text-sm font-medium">
          Ganti kata sandi
        </button>
      </div>
    );
  }
  return (
    <form onSubmit={simpan} className="space-y-3" noValidate>
      <Galat pesan={error} />
      <KolomSandi label="Kata sandi lama" value={lama} onChange={setLama} autoComplete="current-password" autoFocus />
      <KolomSandi label="Kata sandi baru (minimal 8 karakter)" value={baru} onChange={setBaru} autoComplete="new-password" />
      <KolomSandi label="Ulangi kata sandi baru" value={ulang} onChange={setUlang} autoComplete="new-password" />
      <div className="flex flex-wrap items-center gap-2">
        <button type="submit" disabled={loading}
          className="px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-sm font-semibold">
          {loading ? 'Menyimpan...' : 'Simpan kata sandi baru'}
        </button>
        <button type="button" onClick={tutup} className="px-4 py-2.5 rounded-xl text-slate-300 hover:bg-slate-700 text-sm">Batal</button>
        <Link to="/lupa-sandi" className="text-sm text-slate-400 hover:text-emerald-400 ml-auto">Lupa kata sandi lama?</Link>
      </div>
    </form>
  );
};

// Perangkat yang sedang masuk ke akun ini, dengan tombol untuk mengeluarkannya
const DaftarPerangkat = ({ token, versi }) => {
  const [sesi, setSesi] = useState(null);
  const [error, setError] = useState(null);
  const [sibuk, setSibuk] = useState(null); // id yang sedang dikeluarkan, atau 'semua'

  const muat = useCallback(
    () => daftarSesi(token).then((s) => { setSesi(s); setError(null); }).catch((err) => setError(err.message)),
    [token]
  );

  useEffect(() => {
    muat();
  }, [muat, versi]);

  const keluarkan = async (id) => {
    setSibuk(id);
    setError(null);
    try {
      if (id === 'semua') await keluarkanSesiLain(token);
      else await keluarkanSesi(token, id);
    } catch (err) {
      setError(err.message);
    }
    await muat();
    setSibuk(null);
  };

  const lain = sesi?.filter((s) => !s.ini).length || 0;

  return (
    <div className="space-y-3">
      <Galat pesan={error} />
      {!sesi ? (
        !error && <p className="text-sm text-slate-500">Memuat...</p>
      ) : (
        <ul className="divide-y divide-white/5">
          {sesi.map((s) => {
            const Ikon = /Android|iPhone/.test(s.perangkat) ? Smartphone : Monitor;
            return (
              <li key={s.id} className="flex items-center gap-3 py-3">
                <Ikon className="w-5 h-5 text-slate-500 shrink-0" />
                <div className="min-w-0 flex-1">
                  <p className="text-white text-sm">
                    {s.perangkat}
                    {s.ini && <span className="ml-2 text-xs rounded-full bg-emerald-500/15 text-emerald-300 px-2 py-0.5">Perangkat ini</span>}
                  </p>
                  <p className="text-xs text-slate-500">
                    {s.ini ? 'Sedang dipakai' : `Aktif ${waktuRelatif(s.terakhir)}`}
                    {s.dibuat && ` · masuk ${waktuRelatif(s.dibuat)}`}
                  </p>
                </div>
                {!s.ini && (
                  <button onClick={() => keluarkan(s.id)} disabled={sibuk !== null}
                    className="text-xs px-3 py-1.5 rounded-lg border border-white/10 text-slate-300 hover:bg-slate-700 disabled:opacity-50">
                    {sibuk === s.id ? 'Mengeluarkan...' : 'Keluarkan'}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {lain > 1 && (
        <button onClick={() => keluarkan('semua')} disabled={sibuk !== null}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-slate-700 hover:bg-slate-600 disabled:opacity-50 text-white text-sm font-medium">
          <LogOut className="w-4 h-4" /> {sibuk === 'semua' ? 'Mengeluarkan...' : 'Keluar dari semua perangkat lain'}
        </button>
      )}
    </div>
  );
};

// Halaman /akun: data akun, kata sandi, perangkat yang masuk, dan hapus akun beserta seluruh datanya
const AkunPage = () => {
  const { user, token, logout } = useAuth();
  const navigate = useNavigate();
  const [buka, setBuka] = useState(false);
  const [isian, setIsian] = useState('');
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);
  const [versiSesi, setVersiSesi] = useState(0); // naik → daftar perangkat dimuat ulang
  const pakaiSandi = user?.punya_sandi !== false;

  const hapus = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      await hapusAkun(token, pakaiSandi ? isian : '', pakaiSandi ? '' : isian);
      await logout();
      navigate('/', { replace: true });
    } catch (err) {
      setError(err.message);
      setLoading(false);
    }
  };

  return (
    <div className="max-w-2xl mx-auto space-y-6 pb-10">
      <header className="flex items-center gap-4">
        <div className="w-14 h-14 rounded-full bg-gradient-to-br from-emerald-400 to-emerald-700 flex items-center justify-center text-white text-lg font-bold">
          {initials(user?.nama)}
        </div>
        <div>
          <h1 className="font-serif text-3xl text-white">Akun Saya</h1>
          <p className="text-slate-400 text-sm">Data akun dan pengaturan privasi.</p>
        </div>
      </header>

      <section className="rounded-3xl border border-white/5 bg-slate-800/30 px-5 sm:px-6 py-2 divide-y divide-white/5">
        <Baris icon={User} label="Nama" value={user?.nama} />
        <Baris icon={AtSign} label="Username" value={user?.username} />
        <Baris icon={Mail} label="Email" value={user?.email} />
      </section>

      <section className="rounded-3xl border border-white/5 bg-slate-800/30 p-5 sm:p-6">
        <h2 className="text-lg font-semibold text-white flex items-center gap-2 mb-2"><KeyRound className="w-5 h-5 text-slate-400" /> Kata sandi</h2>
        {pakaiSandi ? (
          <>
            <p className="text-sm text-slate-400 mb-4">Setelah diganti, semua perangkat lain otomatis dikeluarkan dan kami kirim pemberitahuan ke emailmu.</p>
            <GantiSandi token={token} onBerhasil={() => setVersiSesi((v) => v + 1)} />
          </>
        ) : (
          <>
            <p className="text-sm text-slate-400 mb-4">Akunmu dibuat lewat Google dan belum punya kata sandi. Kamu bisa membuatnya supaya bisa masuk juga tanpa Google.</p>
            {user?.email
              ? <Link to="/lupa-sandi" className="inline-block px-4 py-2.5 rounded-xl bg-slate-700 hover:bg-slate-600 text-white text-sm font-medium">Buat kata sandi</Link>
              : <p className="text-sm text-amber-300">Akun ini belum punya email, jadi kata sandi belum bisa dibuat lewat email.</p>}
          </>
        )}
      </section>

      <section className="rounded-3xl border border-white/5 bg-slate-800/30 p-5 sm:p-6">
        <h2 className="text-lg font-semibold text-white flex items-center gap-2 mb-2"><Smartphone className="w-5 h-5 text-slate-400" /> Perangkat yang sedang masuk</h2>
        <p className="text-sm text-slate-400 mb-2">Ada perangkat yang tidak kamu kenal? Keluarkan, lalu ganti kata sandimu.</p>
        <DaftarPerangkat token={token} versi={versiSesi} />
      </section>

      <section className="rounded-3xl border border-red-500/20 bg-red-500/5 p-5 sm:p-6">
        <h2 className="text-lg font-semibold text-red-300 flex items-center gap-2 mb-2"><Trash2 className="w-5 h-5" /> Hapus akun</h2>
        <p className="text-sm text-slate-300 mb-4">
          Akun beserta <span className="text-white">seluruh riwayat murojaah dan progres hafalanmu</span> akan dihapus permanen
          dan tidak bisa dikembalikan. Salinan cadangan server ikut terhapus dalam 14 hari.
        </p>
        {!buka ? (
          <button onClick={() => setBuka(true)} className="px-4 py-2.5 rounded-xl border border-red-500/40 text-red-300 hover:bg-red-500/10 text-sm font-medium">
            Saya ingin menghapus akun
          </button>
        ) : (
          <form onSubmit={hapus} className="space-y-3" noValidate>
            <Galat pesan={error} />
            <label className="block text-sm text-slate-300">
              {pakaiSandi ? 'Masukkan kata sandi untuk konfirmasi' : <>Ketik username <span className="text-white font-mono">{user?.username}</span> untuk konfirmasi</>}
              <div className="relative mt-1.5">
                <Lock className="absolute left-4 top-3.5 w-5 h-5 text-slate-500" />
                <input type={pakaiSandi ? 'password' : 'text'} value={isian} onChange={(e) => setIsian(e.target.value)}
                  autoComplete={pakaiSandi ? 'current-password' : 'off'} autoFocus
                  className="w-full bg-slate-900/50 border border-slate-700 focus:border-red-400 rounded-xl py-3 pl-12 pr-4 text-white focus:outline-none" />
              </div>
            </label>
            <div className="flex flex-wrap gap-2">
              <button type="submit" disabled={!isian || loading}
                className="px-4 py-2.5 rounded-xl bg-red-600 hover:bg-red-500 disabled:opacity-50 text-white text-sm font-semibold">
                {loading ? 'Menghapus...' : 'Hapus akun permanen'}
              </button>
              <button type="button" onClick={() => { setBuka(false); setIsian(''); setError(null); }}
                className="px-4 py-2.5 rounded-xl text-slate-300 hover:bg-slate-700 text-sm">Batal</button>
            </div>
          </form>
        )}
      </section>
    </div>
  );
};

export default AkunPage;
