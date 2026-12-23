import { useEffect, useRef, useState } from "react";
import { authStore } from "../api";
import { requireSignIn, setPrefs, useAuth, usePrefs } from "../ui";
import { Avatar } from "./Avatar";
import { IconMore } from "./Icons";

/** Account, match switch and live settings, behind one button. */
export function AppMenu({ matchId }: { matchId: string }) {
  const [open, setOpen] = useState(false);
  const auth = useAuth();
  const p = usePrefs();
  const box = useRef<HTMLDivElement>(null);
  const canNotify = typeof Notification !== "undefined";

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const toggleAlerts = async () => {
    if (!p.alerts && canNotify && Notification.permission !== "granted") {
      if ((await Notification.requestPermission()) !== "granted") return;
    }
    setPrefs({ alerts: !p.alerts });
  };

  return (
    <div className="menu-wrap" ref={box}>
      <button type="button" className="menu-btn" aria-label="Menu" aria-expanded={open} onClick={() => setOpen(!open)}>
        {auth ? <Avatar name={auth.user.name} size={26} /> : <IconMore />}
      </button>
      {open && (
        <div className="menu" role="dialog" aria-label="Menu">
          <div className="menu-section">
            {auth ? (
              <div className="menu-account">
                <Avatar name={auth.user.name} size={36} />
                <div>
                  <div className="strong">{auth.user.name}</div>
                  <div className="t-3">{auth.user.email}</div>
                </div>
                <button type="button" className="btn-text" onClick={() => authStore.set(null)}>Sign out</button>
              </div>
            ) : (
              <button type="button" className="btn btn-primary btn-block" onClick={() => { setOpen(false); requireSignIn(""); }}>
                Sign in
              </button>
            )}
          </div>
          <div className="menu-section">
            <div className="menu-label">Match</div>
            <a className={`menu-link ${matchId === "demo" ? "is-on" : ""}`} href="/">Live demo match</a>
            <a className={`menu-link ${matchId === "manual" ? "is-on" : ""}`} href="/?match=manual">Practice match (admin-paced)</a>
          </div>
          <fieldset className="menu-section">
            <legend className="menu-label">Screen reader reads out</legend>
            {([["key", "Wickets and end of overs"], ["every", "Every ball"], ["off", "Nothing"]] as const).map(([v, label]) => (
              <label key={v} className="check-row">
                <input type="radio" name="announce" checked={p.announce === v} onChange={() => setPrefs({ announce: v })} />
                {label}
              </label>
            ))}
          </fieldset>
          <div className="menu-section">
            <label className="check-row">
              <input type="checkbox" checked={p.paused} onChange={() => setPrefs({ paused: !p.paused })} />
              Pause the commentary feed
            </label>
            {canNotify && (
              <label className="check-row">
                <input type="checkbox" checked={p.alerts} onChange={toggleAlerts} />
                Wicket alerts in a background tab
              </label>
            )}
          </div>
          <div className="menu-section menu-foot">
            <a href="/status" className="t-3">System status</a>
          </div>
        </div>
      )}
    </div>
  );
}
