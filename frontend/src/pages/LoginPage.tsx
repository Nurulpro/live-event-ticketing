import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router";
import { messageOf, post } from "../api";
import { useAuth } from "../auth";
import { Notice } from "../components/States";
import { useTitle } from "../hooks";
import type { User } from "../types";

export function LoginPage() {
  useTitle("Sign in");
  const { user, setUser } = useAuth();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  if (user) return <Navigate to={from} replace />;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setProblem(null);
    try {
      setUser((await post<{ user: User }>("/auth/login", { email, password })).user);
    } catch (error) {
      setProblem(messageOf(error));
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <div>
        <h1>Good seats, held while you pay.</h1>
        <p className="lead">Sign in to choose seats on the live map.</p>
      </div>
      <form className="panel" onSubmit={(event) => void submit(event)}>
        <label>
          Email
          <input
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        {problem && <Notice tone="warn">{problem}</Notice>}
        <button className="button primary" disabled={busy}>
          {busy ? "Signing in" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
