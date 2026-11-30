import { type FormEvent, useState } from "react";
import { Navigate, useLocation } from "react-router";

import { ApiError } from "../api";
import { useAuth } from "../auth";
import { Icon } from "../components/Icon";
import { Robot } from "../components/Robot";
import { Petals, Skyline, Tree } from "../components/Scenery";
import { Spinner } from "../components/Spinner";

export function Login() {
  const { user, login } = useAuth();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={from} replace />;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username, password);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? "Wrong username or password."
          : "Cannot reach the API. Is the stack running?",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-page">
      <div className="login-scene" aria-hidden="true">
        <span className="orb" />
        <Skyline />
        <Tree className="tree-left" />
        <Tree className="tree-right" />
        <Petals />
      </div>
      <div className="login-hero">
        <p className="brand brand-large">
          <span className="brand-mark">
            <Robot mood="idle" size={44} />
          </span>
          <span className="brand-name">
            onRamp <span>Scraper</span>
          </span>
        </p>
        <div className="login-crew" aria-hidden="true">
          <Robot mood="done" size={150} />
          <Robot mood="working" size={176} />
          <Robot mood="idle" size={132} />
        </div>
        <p className="login-tagline">
          Robots that read three anime sites, politely, and keep every version.
        </p>
        <p className="login-sub" lang="ja">
          アニメを読み、すべてのバージョンを大切に。
        </p>
      </div>
      <section className="login panel">
        <h1>
          Sign in <Icon name="spark" size={22} />
        </h1>
        <form onSubmit={submit}>
          <label>
            Username
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              autoFocus
              required
            />
          </label>
          <label>
            Password
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </label>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" className="primary" disabled={busy || !username || !password} aria-busy={busy}>
            {busy ? (
              <>
                <Spinner /> Signing in…
              </>
            ) : (
              "Sign in"
            )}
          </button>
        </form>
        <p className="muted small">Accounts come from ADMIN_* and VIEWER_* in .env.</p>
      </section>
    </main>
  );
}
