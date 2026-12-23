import { useEffect, useState } from "react";
import { api } from "../api";
import { BallMark } from "./Icons";

type Status = {
  instance: string;
  redis: string;
  ai: string;
  matches: { id: string; status: string; lastSeq: number; run: number; lastBallSecondsAgo: number | null }[];
  instances: { id: string; connections: number; leader: boolean; seenSecondsAgo: number }[];
  llmToday: { feature: string; calls: number; failures: number }[];
};

/** Public page at /status: is the match moving, and who is serving it. */
export function StatusPage() {
  const [s, setS] = useState<Status | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    const load = () => api<Status>("/api/status").then((x) => { setS(x); setErr(""); }).catch((e) => setErr(e.detail));
    load();
    const t = window.setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);
  const stale = s?.matches.some((m) => m.id === "demo" && m.lastBallSecondsAgo != null && m.lastBallSecondsAgo > 30);
  return (
    <div className="status-page">
      <header className="bug bug-plain">
        <div className="bug-inner bug-top">
          <a className="brand" href="/"><BallMark /><span className="brand-word">krikbuzz</span></a>
          <span className="bug-meta">Live cricket match centre</span>
        </div>
      </header>
      <main className="status-main">
        <h1 className="status-title">System status</h1>
        <p className={`status-head ${err || stale ? "is-bad" : "is-ok"}`} role="status">
          <span className="dot" aria-hidden="true" />
          {err ? `Status unavailable: ${err}` : !s ? "Checking…" : stale ? "The demo match has stalled" : "All systems normal"}
        </p>
        {s && (
          <>
            <section className="module flush">
              <table className="grid">
                <caption className="micro cap">Matches</caption>
                <thead><tr><th scope="col" className="name">Match</th><th scope="col">State</th><th scope="col">Newest ball</th><th scope="col">Age</th></tr></thead>
                <tbody>
                  {s.matches.map((m) => (
                    <tr key={m.id}>
                      <th scope="row" className="name">{m.id} · match {m.run}</th>
                      <td>{m.status.replace("_", " ")}</td>
                      <td className="num">#{m.lastSeq}</td>
                      <td className={`num ${m.lastBallSecondsAgo != null && m.lastBallSecondsAgo > 30 && m.id === "demo" ? "tone-bad" : ""}`}>
                        {m.lastBallSecondsAgo == null ? "–" : `${m.lastBallSecondsAgo} s`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
            <section className="module flush">
              <table className="grid">
                <caption className="micro cap">Server instances</caption>
                <thead><tr><th scope="col" className="name">Instance</th><th scope="col">Fans connected</th><th scope="col">Ball writer</th></tr></thead>
                <tbody>
                  {s.instances.map((i) => (
                    <tr key={i.id}>
                      <th scope="row" className="name">{i.id}{i.id === s.instance ? " (served this page)" : ""}</th>
                      <td className="num">{i.connections}</td>
                      <td>{i.leader ? "leader" : "standby"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
            <dl className="module status-facts">
              <div><dt className="micro">Redis</dt><dd>{s.redis}</dd></div>
              <div><dt className="micro">AI</dt><dd>{s.ai}</dd></div>
              <div><dt className="micro">AI calls today</dt>
                <dd>{s.llmToday.length ? s.llmToday.map((u) => `${u.feature} ${u.calls}${u.failures ? ` (${u.failures} failed)` : ""}`).join(" · ") : "none"}</dd></div>
            </dl>
          </>
        )}
      </main>
    </div>
  );
}
