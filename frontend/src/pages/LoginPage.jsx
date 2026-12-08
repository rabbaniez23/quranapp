import { useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { BookOpen, User, Lock, AlertCircle } from 'lucide-react';
import Button from '../components/ui/Button';
import AuthField from '../components/AuthField';
import GoogleButton from '../components/GoogleButton';
import Turnstile, { useTurnstileSiteKey } from '../components/Turnstile';
import { useAuth } from '../context/AuthContext';

const CAPTCHA_SETELAH_GAGAL = 3; // sama dengan backend: kotak anti-bot muncul setelah 3x salah

const LoginPage = () => {
  const { user, login, loginGoogle, serverError } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState(serverError);
  const pesan = location.state?.pesan; // mis. setelah kata sandi diganti
  const [loading, setLoading] = useState(false);
  const siteKey = useTurnstileSiteKey();
  const [gagal, setGagal] = useState(0);
  const [perluCaptcha, setPerluCaptcha] = useState(false); // server menjawab 428
  const [captcha, setCaptcha] = useState('');
  const [versiCaptcha, setVersiCaptcha] = useState(0); // naik → kotak anti-bot dipasang ulang (token sekali pakai)
  const tampilCaptcha = Boolean(siteKey) && (perluCaptcha || gagal >= CAPTCHA_SETELAH_GAGAL);

  // Halaman yang tadi mau dibuka sebelum diminta masuk
  const tujuan = location.state?.from?.pathname
    ? location.state.from.pathname + (location.state.from.search || '')
    : '/dashboard';

  if (user) return <Navigate to={tujuan} replace />;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!username.trim() || !password) return setError('Isi username/email dan kata sandi.');
    if (tampilCaptcha && !captcha) return setError('Tunggu sampai pemeriksaan anti-bot di bawah selesai.');
    setLoading(true);
    setError(null);
    try {
      await login(username, password, tampilCaptcha ? captcha : '');
      navigate(tujuan, { replace: true });
    } catch (err) {
      setError(err.message);
      if (err.status === 401) setGagal((g) => g + 1);
      if (err.status === 428) setPerluCaptcha(true);
      if (tampilCaptcha) {
        setCaptcha('');
        setVersiCaptcha((v) => v + 1);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleGoogle = async (credential) => {
    setError(null);
    try {
      await loginGoogle(credential);
      navigate(tujuan, { replace: true });
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="min-h-[calc(100vh-12rem)] flex items-center justify-center p-4">
      <div className="w-full max-w-md bg-slate-800/50 backdrop-blur-xl border border-white/10 rounded-3xl p-8 shadow-2xl">
        <div className="text-center mb-8">
          <BookOpen className="w-10 h-10 text-emerald-400 mx-auto mb-4" />
          <h1 className="font-serif text-3xl text-white mb-2">Selamat Datang Kembali</h1>
          <p className="text-slate-400 text-sm">Masuk untuk melanjutkan hafalanmu.</p>
        </div>

        {error && (
          <div role="alert" className="mb-6 flex items-start gap-2 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" /> {error}
          </div>
        )}

        {pesan && !error && (
          <p role="status" className="mb-6 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-300">{pesan}</p>
        )}

        <GoogleButton onCredential={handleGoogle} text="signin_with" />

        <form onSubmit={handleSubmit} className="space-y-5" noValidate>
          <AuthField
            label="Username atau email" icon={User} value={username} onChange={setUsername}
            placeholder="mis. naufal" autoComplete="username" autoFocus
          />
          <AuthField
            label="Kata sandi" icon={Lock} value={password} onChange={setPassword}
            type="password" placeholder="••••••••" autoComplete="current-password"
          />
          <div className="text-right -mt-2">
            <Link to="/lupa-sandi" className="text-sm text-slate-400 hover:text-emerald-400">Lupa kata sandi?</Link>
          </div>
          {tampilCaptcha && <Turnstile key={versiCaptcha} siteKey={siteKey} onToken={setCaptcha} />}
          <Button type="submit" loading={loading} className="w-full py-3.5">Masuk Sekarang</Button>
        </form>

        <p className="text-center text-slate-400 text-sm mt-8">
          Belum punya akun? <Link to="/register" state={location.state} className="text-emerald-400 hover:underline">Daftar di sini</Link>
        </p>
      </div>
    </div>
  );
};

export default LoginPage;
