import { dismissal, timeAgo } from "../format";
import type { MatchView } from "../live/matchStore";
import type { Score } from "../types";
import { AppMenu } from "./AppMenu";
import { Crest } from "./Avatar";
import { BallMark } from "./Icons";

function ConnBadge({ view }: { view: MatchView }) {
  const status = view.state?.status;
  let text = "LIVE";
  let kind = "live";
  if (view.conn === "connecting") [text, kind] = ["CONNECTING", "wait"];
  else if (view.conn === "reconnecting") [text, kind] = ["RECONNECTING", "warn"];
  else if (view.conn === "catching_up") [text, kind] = [`CATCHING UP · ${view.catchingUp}`, "warn"];
  else if (view.conn === "offline") [text, kind] = ["OFFLINE", "off"];
  else if (status === "innings_break") [text, kind] = ["INNINGS BREAK", "wait"];
  else if (status === "finished") [text, kind] = ["RESULT", "wait"];
  else if (view.conn === "polling") [text, kind] = ["LIVE · SLOW LINK", "live"];
  return (
    <span className={`conn conn-${kind}`} role="status" aria-live="polite">
      {kind === "live" && <span className="conn-dot" aria-hidden="true" />}
      {text}
    </span>
  );
}

function TeamRow({ name, score, active, note }: { name: string; score: Score | null; active: boolean; note?: string }) {
  return (
    <div className={`team-row ${active ? "is-active" : ""}`}>
      <Crest name={name} />
      <span className="team-name">{name}</span>
      {score ? (
        <span className="team-score">
          <span className="runs">{score.runs}/{score.wickets}</span>
          <span className="ovs">({score.overs})</span>
        </span>
      ) : (
        <span className="team-note">{note}</span>
      )}
    </div>
  );
}

function StatusLine({ view }: { view: MatchView }) {
  const st = view.state!;
  const s = st.score;
  if (view.wicket?.wicket) {
    const b = view.wicket;
    const w = b.wicket!;
    return (
      <p className="bug-status is-wicket">
        <span className="wk-chip">WICKET</span>
        <span>{w.playerOut} {dismissal(b)}{w.runs != null ? ` ${w.runs} (${w.balls})` : ""}</span>
      </p>
    );
  }
  if (view.conn === "offline") {
    return (
      <p className="bug-status is-muted">
        {view.savedAt ? `Saved score from ${timeAgo(view.savedAt)}` : `No connection · score as of ${st.score.overs} ov`}. Reconnects automatically.
      </p>
    );
  }
  if (st.status === "finished") return <p className="bug-status is-result">{st.result}</p>;
  if (st.status === "innings_break") {
    const chasing = st.teams.find((t) => t !== st.battingFirst);
    return <p className="bug-status">Innings break · {chasing} need {s.runs + 1} to win</p>;
  }
  if (s.target) {
    return <p className="bug-status">{s.battingTeam} need {s.need} run{s.need === 1 ? "" : "s"} in {s.ballsLeft} ball{s.ballsLeft === 1 ? "" : "s"}</p>;
  }
  return <p className="bug-status is-muted">{s.battingTeam} batting · {s.maxOvers} overs a side</p>;
}

function Rates({ s }: { s: Score }) {
  const left = s.maxOvers * 6 - s.legalBalls;
  const projected = s.legalBalls >= 18 && !s.target ? Math.round(s.runs + (s.runRate * left) / 6) : null;
  return (
    <p className="bug-rates">
      <span><abbr title="Current run rate">CRR</abbr> {s.runRate.toFixed(2)}</span>
      {s.target != null && s.requiredRate != null && (s.need ?? 0) > 0 && (
        <span><abbr title="Required run rate">RRR</abbr> {s.requiredRate.toFixed(2)}</span>
      )}
      {s.target != null && <span>Target {s.target}</span>}
      {projected != null && <span title="Runs at the current rate after 20 overs">Projected {projected}</span>}
    </p>
  );
}

export function ScoreBug({ view, matchId }: { view: MatchView; matchId: string }) {
  const st = view.state;
  const first = st?.battingFirst ?? "";
  const second = st?.teams.find((t) => t !== first) ?? "";
  const inn1 = st ? (st.innings === 1 ? st.score : st.firstInnings) : null;
  const inn2 = st?.innings === 2 ? st.score : null;
  const live = st?.status === "live";
  // After the result, the winner's row stays bright.
  const finished = st?.status === "finished" && inn1 && inn2;
  const winner = finished ? (inn2!.runs > inn1!.runs ? 2 : inn1!.runs > inn2!.runs ? 1 : 0) : 0;
  return (
    <header className="bug">
      <div className="bug-inner">
        <div className="bug-top">
          <a className="brand" href={matchId === "demo" ? "/" : `/?match=${matchId}`} aria-label="Krikbuzz Live, home">
            <BallMark />
            <span className="brand-word">krikbuzz</span>
          </a>
          <span className="bug-meta">
            {st ? `T20 · MATCH ${st.run}${matchId === "manual" ? " · PRACTICE" : ""} · SIMULATED` : "\u00a0"}
          </span>
          <ConnBadge view={view} />
          <AppMenu matchId={matchId} />
        </div>
        {st ? (
          <>
            <h1 className="sr-only">
              {st.score.battingTeam} {st.score.runs} for {st.score.wickets} after {st.score.overs} overs
            </h1>
            <div className="bug-body">
              <div className="bug-teams">
                <TeamRow name={first} score={inn1} active={(st.innings === 1 && live) || winner === 1} />
                <TeamRow name={second} score={inn2} active={(st.innings === 2 && live) || winner === 2}
                         note={st.innings === 1 ? "Yet to bat" : ""} />
              </div>
              <div className="bug-line">
                <StatusLine view={view} />
                {st.status !== "finished" && <Rates s={st.score} />}
              </div>
            </div>
          </>
        ) : (
          <div className="bug-teams" aria-busy="true">
            <div className="team-row"><span className="sk sk-crest" /><span className="sk sk-text" /></div>
            <div className="team-row"><span className="sk sk-crest" /><span className="sk sk-text" /></div>
          </div>
        )}
      </div>
    </header>
  );
}
