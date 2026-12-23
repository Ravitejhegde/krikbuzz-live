import { team } from "../teams";

/** Initials on a colour picked from the name, so each fan keeps the same colour. */
const HUES = ["#1F6F55", "#2F5BB7", "#6B4FA8", "#A8481E", "#1A6E86", "#9C3D63", "#56712A", "#4A5A6A"];

function hash(s: string) {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return h;
}

export function Avatar({ name, size = 28 }: { name: string; size?: number }) {
  const parts = name.trim().split(/\s+/);
  const initials = ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
  return (
    <span className="avatar" aria-hidden="true"
          style={{ width: size, height: size, background: HUES[hash(name) % HUES.length], fontSize: size * 0.4 }}>
      {initials || "?"}
    </span>
  );
}

export function Crest({ name, size = 26 }: { name: string; size?: number }) {
  const t = team(name);
  return (
    <span className="crest" aria-hidden="true" style={{ background: t.color, height: size, minWidth: size * 1.55 }}>
      {t.code}
    </span>
  );
}
