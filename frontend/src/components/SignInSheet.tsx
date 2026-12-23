import { useEffect, useRef, useState } from "react";
import { api, ApiError, authStore } from "../api";
import type { User } from "../types";
import { closeSheet, useSheet } from "../ui";
import { BallMark, IconClose } from "./Icons";

const DEMO = { email: "fan@krikbuzz.live", password: "fan-pass-123" };

export function SignInSheet() {
  const { open, reason } = useSheet();
  const [mode, setMode] = useState<"in" | "up">("in");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDivElement>(null);
  const firstField = useRef<HTMLInputElement>(null);
  const opener = useRef<Element | null>(null);

  useEffect(() => {
    if (!open) return;
    opener.current = document.activeElement;
    setError("");
    // Focus at once, so a fast typist or a screen reader user loses no keystrokes.
    firstField.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeSheet(false);
      if (e.key === "Tab" && dialog.current) {
        // Keep keyboard focus inside the dialog while it is open.
        const items = dialog.current.querySelectorAll<HTMLElement>("button:not(:disabled), input");
        const first = items[0], last = items[items.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      (opener.current as HTMLElement | null)?.focus?.();
    };
  }, [open]);

  if (!open) return null;

  const submit = async (e?: React.FormEvent, creds?: { email: string; password: string }) => {
    e?.preventDefault();
    setBusy(true);
    setError("");
    try {
      const body = creds ?? (mode === "in" ? { email, password } : { email, password, name });
      const path = creds || mode === "in" ? "/api/auth/login" : "/api/auth/signup";
      const r = await api<{ token: string; user: User }>(path, { method: "POST", json: body });
      authStore.set(r);
      setPassword("");
      closeSheet(true);
    } catch (err) {
      setError((err as ApiError).detail);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="overlay" onClick={(e) => e.target === e.currentTarget && closeSheet(false)}>
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="sheet-title" ref={dialog}>
        <div className="dialog-head">
          <BallMark size={26} />
          <h2 id="sheet-title">{mode === "in" ? "Sign in" : "Create account"}</h2>
          <button type="button" className="btn btn-ghost btn-icon" aria-label="Close" onClick={() => closeSheet(false)}>
            <IconClose size={18} />
          </button>
        </div>
        {reason && <p className="dialog-reason">{reason} The match keeps playing behind this.</p>}
        <form onSubmit={submit} className="form">
          {mode === "up" && (
            <label className="field"><span>Display name</span>
              <input ref={firstField} value={name} onChange={(e) => setName(e.target.value)} maxLength={40} required autoComplete="nickname" />
            </label>
          )}
          <label className="field"><span>Email</span>
            <input ref={mode === "in" ? firstField : undefined} type="email" value={email} onChange={(e) => setEmail(e.target.value)}
                   required autoComplete="email" />
          </label>
          <label className="field"><span>Password</span>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={mode === "up" ? 8 : 1}
                   autoComplete={mode === "in" ? "current-password" : "new-password"} />
            {mode === "up" && <small>At least 8 characters</small>}
          </label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
            {busy ? "Please wait…" : mode === "in" ? "Sign in" : "Create account"}
          </button>
        </form>
        <div className="divider"><span>or</span></div>
        <button type="button" className="btn btn-secondary btn-block" disabled={busy} onClick={() => submit(undefined, DEMO)}>
          Continue as demo fan
        </button>
        <p className="dialog-foot">
          {mode === "in" ? "New to Krikbuzz?" : "Already have an account?"}{" "}
          <button type="button" className="btn-text" onClick={() => { setMode(mode === "in" ? "up" : "in"); setError(""); }}>
            {mode === "in" ? "Create an account" : "Sign in"}
          </button>
        </p>
      </div>
    </div>
  );
}
