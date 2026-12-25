import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { get, messageOf } from "./api";
import { ErrorPanel, Loading } from "./components/States";
import type { User } from "./types";

type Auth = { user: User | null; setUser: (user: User | null) => void };
const AuthContext = createContext<Auth>({ user: null, setUser: () => {} });
export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [problem, setProblem] = useState("");
  const [round, setRound] = useState(0);

  useEffect(() => {
    get<{ user: User | null }>("/auth/me").then(
      (data) => {
        setUser(data.user);
        setState("ready");
      },
      (error: unknown) => {
        setProblem(messageOf(error));
        setState("error");
      },
    );
  }, [round]);

  useEffect(() => {
    const signedOut = () => setUser(null);
    window.addEventListener("signed-out", signedOut);
    return () => window.removeEventListener("signed-out", signedOut);
  }, []);

  if (state === "loading") return <Loading label="Opening the box office" />;
  if (state === "error") return <ErrorPanel message={problem} retry={() => setRound((n) => n + 1)} />;
  return <AuthContext value={{ user, setUser }}>{children}</AuthContext>;
}
