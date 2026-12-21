// Sign in to GitHub: the person types a short code at github.com; nothing is typed here.
import { useCallback, useEffect, useState } from "react";
import { contextsApi, problem } from "./client";

export function GitHubSignIn({ onChange }: { onChange?: () => void }) {
  const [state, setState] = useState<{ available: boolean; signed_in: boolean; login: string } | null>(null);
  const [code, setCode] = useState<{ code: string; address: string; interval: number } | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    const { data } = await contextsApi.GET("/api/sharing/github");
    if (data) setState(data);
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!code) return;
    const timer = setTimeout(async () => {
      const { data, error } = await contextsApi.POST("/api/sharing/github/poll");
      if (!data) {
        setCode(null);
        return setError(problem(error));
      }
      if (!data.signed_in) return setCode({ ...code });
      setCode(null);
      setState(data);
      onChange?.();
    }, (code.interval + 1) * 1000);
    return () => clearTimeout(timer);
  }, [code, onChange]);

  if (!state?.available) return null;
  if (state.signed_in)
    return (
      <p className="cx-muted">
        Signed in to GitHub{state.login ? ` as ${state.login}` : ""}.{" "}
        <button className="cx-link link" onClick={async () => { await contextsApi.POST("/api/sharing/github/signout"); load(); }}>
          Sign out
        </button>
      </p>
    );
  return (
    <div className="cx-field">
      {code ? (
        <p role="status">
          Open <a href={code.address} target="_blank" rel="noreferrer">{code.address}</a> and enter <strong>{code.code}</strong>.
          Waiting for you to approve…
        </p>
      ) : (
        <button
          className="btn"
          onClick={async () => {
            setError("");
            const { data, error } = await contextsApi.POST("/api/sharing/github/start");
            if (data) setCode(data);
            else setError(problem(error));
          }}
        >
          Sign in to GitHub
        </button>
      )}
      {!code && <span className="cx-muted">Only needed for addresses starting https://github.com/</span>}
      {error && <span role="alert">{error}</span>}
    </div>
  );
}
