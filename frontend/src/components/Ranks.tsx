import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { bucketLabel } from "../format";
import type { MatchView } from "../live/matchStore";
import type { LeaderEntry } from "../types";
import { requireSignIn, useAuth } from "../ui";
import { Avatar } from "./Avatar";
import { useMyPredictions } from "./PredictionCard";

function Rank({ n }: { n: number | null }) {
  if (n == null) return <span className="rank">–</span>;
  return <span className={`rank ${n <= 3 ? `rank-${n}` : ""}`}>{n}</span>;
}

export function RanksPanel({ view }: { view: MatchView }) {
  const auth = useAuth();
  const [rows, setRows] = useState<LeaderEntry[] | null>(null);
  const [me, setMe] = useState<LeaderEntry | null>(null);
  const [error, setError] = useState(false);
  const loaded = useRef(false);
  const { mine } = useMyPredictions(view.matchId, view.overVersion, view.state?.run);
  const last = [...mine].reverse().find((p) => p.status === "scored" && p.run === view.state?.run);

  useEffect(() => {
    let live = true;
    const load = () =>
      api<{ leaderboard: LeaderEntry[]; me: LeaderEntry | null }>(`/api/matches/${view.matchId}/leaderboard`)
        .then((r) => {
          if (!live) return;
          setRows(r.leaderboard);
          setMe(r.me);
          setError(false);
        })
        .catch(() => live && setError(true));
    // The first load is immediate. Refreshes after an over are spread over 2.5 s
    // so thousands of fans do not ask in the same moment.
    const t = window.setTimeout(load, loaded.current ? Math.random() * 2500 : 0);
    loaded.current = true;
    const poll = window.setInterval(load, 30000);
    return () => {
      live = false;
      clearTimeout(t);
      clearInterval(poll);
    };
  }, [view.overVersion, auth?.token, view.matchId]);

  const meInTop = me && rows?.some((r) => r.userId === me.userId);
  return (
    <div className="ranks">
      <div className="scroll" tabIndex={0} role="region" aria-label="Leaderboard">
        <div className="stack">
          {last && (
            <section className="module last-over" aria-label="Your last over">
              <div>
                <span className="micro">Over {last.over + 1} · {last.runsInOver} runs</span>
                <p>You picked <b>{bucketLabel(last.bucket)}</b>{last.points === 10 ? ", exact" : last.points ? ", one off" : ""}</p>
              </div>
              <span className={`pts pts-lg ${last.points ? "pts-won" : ""}`}>+{last.points}</span>
            </section>
          )}
          <section className="module flush" aria-labelledby="lb-h">
            <div className="module-head pad">
              <h2 className="micro" id="lb-h">Match {view.state?.run ?? ""} leaderboard</h2>
              <span className="micro">Exact +10 · one off +3</span>
            </div>
            {error && !rows && <p className="empty">Couldn't load the leaderboard. Retrying.</p>}
            {!rows && !error && <div className="pad"><div className="sk sk-block" /></div>}
            {rows && rows.length === 0 && <p className="empty">No points yet. Predict the next over to get on the board.</p>}
            {rows && rows.length > 0 && (
              <table className="grid lb">
                <caption className="sr-only">Leaderboard</caption>
                <thead>
                  <tr>
                    <th scope="col" className="lb-rank">#</th>
                    <th scope="col" className="name">Fan</th>
                    <th scope="col" abbr="Exact picks">Exact</th>
                    <th scope="col" abbr="Points">Pts</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const mineRow = r.userId === auth?.user.id;
                    return (
                      <tr key={r.userId} className={mineRow ? "is-me" : ""}>
                        <td className="lb-rank"><Rank n={r.rank} /></td>
                        <th scope="row" className="name">
                          <span className="lb-fan"><Avatar name={r.name} size={24} />{r.name}{mineRow && <span className="you">You</span>}</span>
                        </th>
                        <td className="num">{r.exact}</td>
                        <td className="num strong">{r.points}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </section>
        </div>
      </div>
      {auth && me && !meInTop && (
        <div className="me-bar" aria-label="Your rank">
          <Rank n={me.rank} />
          <span className="me-name">You</span>
          <span className="num">{me.exact} exact</span>
          <span className="num strong">{me.points} pts</span>
        </div>
      )}
      {!auth && (
        <div className="me-bar me-bar-cta">
          <span>Predict overs to get on the board.</span>
          <button type="button" className="btn btn-secondary" onClick={() => requireSignIn("Sign in to see your rank.")}>Sign in</button>
        </div>
      )}
    </div>
  );
}
