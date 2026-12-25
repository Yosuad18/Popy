import { useState } from 'react';
import { login, register } from '../lib/api';

export default function LoginScreen({ onAuthenticated }) {
  const [mode, setMode] = useState('login');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    setError('');
    setBusy(true);
    try {
      const user = mode === 'login'
        ? await login(username.trim(), password)
        : await register(username.trim(), password);
      onAuthenticated(user);
    } catch (err) {
      setError(err.message || 'No se pudo completar la autenticación');
    } finally {
      setBusy(false);
    }
  }

  function switchMode(next) {
    setMode(next);
    setError('');
  }

  return (
    <div className="w-full max-w-md bg-white rounded-2xl shadow-card overflow-hidden border border-[#ece7e0] animate-fade-up">
      <div className="relative overflow-hidden bg-gradient-to-r from-emerald-700 via-emerald-600 to-teal-600 px-6 py-6 text-white">
        <div
          className="pointer-events-none absolute -top-12 -right-12 w-40 h-40 rounded-full opacity-25 blur-2xl"
          style={{ background: 'radial-gradient(circle, #a7f3d0 0%, transparent 70%)' }}
        />
        <div className="relative flex items-center gap-3">
          <div className="flex items-center justify-center w-11 h-11 rounded-full bg-white/15 ring-1 ring-white/25">
            <span aria-hidden="true" className="text-xl">🛍️</span>
          </div>
          <div>
            <h1 className="font-display font-bold text-xl tracking-tight">Popy</h1>
            <p className="text-xs text-emerald-100">Tu asistente del restaurante</p>
          </div>
        </div>
      </div>

      <div className="p-6 bg-[#fdfaf6]">
        <div className="flex gap-1 p-1 rounded-xl bg-[#f0ece5] mb-5">
          <button
            type="button"
            onClick={() => switchMode('login')}
            className={`flex-1 py-2 rounded-lg text-xs font-semibold transition ${
              mode === 'login'
                ? 'bg-white text-emerald-800 shadow-sm'
                : 'text-[#6b7280] hover:text-[#1a1a2e]'
            }`}
          >
            Iniciar sesión
          </button>
          <button
            type="button"
            onClick={() => switchMode('register')}
            className={`flex-1 py-2 rounded-lg text-xs font-semibold transition ${
              mode === 'register'
                ? 'bg-white text-emerald-800 shadow-sm'
                : 'text-[#6b7280] hover:text-[#1a1a2e]'
            }`}
          >
            Crear cuenta rápida
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="auth-username" className="block text-xs font-semibold text-[#4b5563] mb-1.5">
              Usuario
            </label>
            <input
              id="auth-username"
              type="text"
              autoComplete="username"
              required
              minLength={3}
              maxLength={32}
              pattern="[A-Za-z0-9_.-]{3,32}"
              value={username}
              onChange={e => setUsername(e.target.value)}
              placeholder="tu_usuario"
              className="w-full rounded-xl border border-[#e5e0d8] bg-white px-3.5 py-2.5 text-sm text-[#1a1a2e] outline-none transition focus:border-emerald-500 focus:ring-2 focus:ring-emerald-100"
            />
          </div>

          <div>
            <label htmlFor="auth-password" className="block text-xs font-semibold text-[#4b5563] mb-1.5">
              Contraseña
            </label>
            <input
              id="auth-password"
              type="password"
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              required
              minLength={8}
              maxLength={72}
              value={password}
              onChange={e => setPassword(e.target.value)}
              placeholder="Mínimo 8 caracteres"
              className="w-full rounded-xl border border-[#e5e0d8] bg-white px-3.5 py-2.5 text-sm text-[#1a1a2e] outline-none transition focus:border-emerald-500 focus:ring-2 focus:ring-emerald-100"
            />
          </div>

          {error && (
            <p role="alert" className="rounded-lg bg-red-50 border border-red-200 px-3 py-2 text-xs text-red-700">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={busy}
            className="w-full rounded-xl bg-gradient-to-r from-emerald-600 to-teal-600 px-4 py-3 text-sm font-semibold text-white shadow-sm transition hover:from-emerald-700 hover:to-teal-700 active:translate-y-0 disabled:opacity-60 disabled:cursor-not-allowed"
          >
            {busy ? 'Un momento…' : mode === 'login' ? 'Entrar al chat →' : 'Crear cuenta y entrar →'}
          </button>
        </form>

        <p className="mt-4 text-center text-[11px] text-[#9ca3af]">
          {mode === 'register'
            ? 'Las cuentas nuevas se crean como usuario estándar.'
            : '¿Primera vez? Crea tu cuenta en segundos.'}
        </p>
      </div>
    </div>
  );
}
