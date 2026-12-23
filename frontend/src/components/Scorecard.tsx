import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { timeAgo } from "../format";
import type { MatchView } from "../live/matchStore";
import { team } from "../teams";
import type { InningsCard, Scorecard as Card } from "../types";
import { MatchCharts, Partnerships } from "./MatchCharts";

const SAVE = (id: string) => `krikbuzz.card.${id}`;

function useScorecard(view: MatchView) {
  const [card, setCard] = useState<Card | null>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(SAVE(view.matchId)) || "null");
      return saved?.card ?? null;
    } catch {
      return null;
    }
  });
  const [savedAt, setSavedAt] = useState<number | null>(null);
  const [error, setError] = useState(false);
  // Refetch after new balls, at most every 2 s, with a random delay so all
  // fans do not ask in the same moment. The server builds each card once.
  const key = `${view.state?.run}-${view.lastSeq}-${view.state?.status}`;
  const lastFetch = useRef(0);
  useEffect(() => {
    let live = true;
    const wait = Math.max(0, 2000 - (Date.now() - lastFetch.current)) + Math.random() * 400;
    const t = window.setTimeout(() => {
      lastFetch.current = Date.now();
      api<Card>(`/api/matches/${view.matchId}/scorecard`)
        .then((c) => {
          if (!live) return;
          setCard(c);
          setSavedAt(null);
          setError(false);
          try {
            localStorage.setItem(SAVE(view.matchId), JSON.stringify({ card: c, at: Date.now() }));
          } catch {
            /* ignore */
          }
        })
        .catch(() => {
          if (!live) return;
          setError(true);
          try {
            const saved = JSON.parse(localStorage.getItem(SAVE(view.matchId)) || "null");
            if (saved) setSavedAt(saved.at);
          } catch {
            /* ignore */
          }
        });
    }, card ? wait : 0);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [key, view.matchId, view.conn === "offline"]);
  return { card, savedAt, error };
}

const marks = (r: { captain?: boolean; keeper?: boolean }) =>
  `${r.captain ? " (c)" : ""}${r.keeper ? " †" : ""}`;

function Batting({ inn }: { inn: InningsCard }) {
  const e = inn.extras;
  return (
    <table className="grid sc">
      <caption className="sr-only">{inn.battingTeam} batting</caption>
      <thead>
        <tr>
          <th scope="col" className="name">Batter</th>
          <th scope="col" abbr="Runs">R</th>
          <th scope="col" abbr="Balls">B</th>
          <th scope="col" abbr="Fours">4s</th>
          <th scope="col" abbr="Sixes">6s</th>
          <th scope="col" abbr="Strike rate">SR</th>
        </tr>
      </thead>
      <tbody>
        {inn.batting.map((r) => {
          const batting = r.notOut && inn.atCrease.includes(r.name) && !inn.complete;
          return (
            <tr key={r.name} className={batting ? "is-in" : ""}>
              <th scope="row" className="name">
                <span className="sc-name">{r.name}{marks(r)}</span>
                <span className={`sc-how ${batting ? "is-batting" : ""}`}>{batting ? "batting" : r.howOut}</span>
              </th>
              <td className="num strong">{r.runs}</td>
              <td className="num">{r.balls}</td>
              <td className="num">{r.fours}</td>
              <td className="num">{r.sixes}</td>
              <td className="num">{r.strikeRate.toFixed(2)}</td>
            </tr>
          );
        })}
      </tbody>
      <tbody className="sc-sum">
        <tr>
          <th scope="row" className="name">Extras</th>
          <td className="num strong">{e.total}</td>
          <td colSpan={4} className="sc-extras">b {e.byes}, lb {e.legbyes}, w {e.wides}, nb {e.noballs}</td>
        </tr>
        <tr className="sc-total">
          <th scope="row" className="name">Total</th>
          <td className="num" colSpan={2}>{inn.runs}/{inn.wickets}</td>
          <td colSpan={3} className="sc-extras">{inn.overs} ov · RR {inn.runRate.toFixed(2)}</td>
        </tr>
      </tbody>
    </table>
  );
}

function Bowling({ inn }: { inn: InningsCard }) {
  return (
    <table className="grid sc sc-bowl">
      <caption className="sr-only">{inn.bowlingTeam} bowling</caption>
      <thead>
        <tr>
          <th scope="col" className="name">Bowler</th>
          <th scope="col" abbr="Overs">O</th>
          <th scope="col" abbr="Maidens">M</th>
          <th scope="col" abbr="Runs">R</th>
          <th scope="col" abbr="Wickets">W</th>
          <th scope="col" abbr="No-balls" className="opt">NB</th>
          <th scope="col" abbr="Wides" className="opt">WD</th>
          <th scope="col" abbr="Economy">ECO</th>
        </tr>
      </thead>
      <tbody>
        {inn.bowling.map((r) => {
          const now = r.name === inn.currentBowler && !inn.complete;
          return (
            <tr key={r.name} className={now ? "is-in" : ""}>
              <th scope="row" className="name">
                <span className="sc-name">{r.name}</span>
                {now && <span className="sc-how is-batting">bowling</span>}
              </th>
              <td className="num">{r.overs}</td>
              <td className="num">{r.maidens}</td>
              <td className="num">{r.runs}</td>
              <td className="num strong">{r.wickets}</td>
              <td className="num opt">{r.noballs}</td>
              <td className="num opt">{r.wides}</td>
              <td className="num">{r.economy.toFixed(2)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function ScorecardPanel({ view }: { view: MatchView }) {
  const { card, savedAt, error } = useScorecard(view);
  const [chosen, setChosen] = useState<number | null>(null);
  if (!card) {
    return (
      <div className="scroll">
        <div className="stack">
          {error ? <p className="empty">Couldn't load the scorecard. Retrying when the connection is back.</p>
            : <section className="module"><div className="sk sk-block" /><div className="sk sk-block" /></section>}
        </div>
      </div>
    );
  }
  if (!card.innings.length) {
    return <div className="scroll"><div className="stack"><p className="empty">No balls bowled yet.</p></div></div>;
  }
  const current = card.innings[card.innings.length - 1].innings;
  const shown = card.innings.find((i) => i.innings === (chosen ?? current)) ?? card.innings[card.innings.length - 1];
  const summary = card.summaries.find((s) => s.innings === shown.innings);
  return (
    <div className="scroll" tabIndex={0} role="region" aria-label="Scorecard">
      <div className="stack">
        {savedAt && <p className="notice notice-quiet">Saved scorecard from {timeAgo(savedAt)}. Live updates resume when you're back online.</p>}
        {card.result && <p className="result-strip">{card.result}</p>}
        <div className="inn-switch" role="group" aria-label="Innings">
          {card.innings.map((i) => (
            <button key={i.innings} type="button" aria-pressed={i.innings === shown.innings} onClick={() => setChosen(i.innings)}>
              <span className="crest crest-sm" style={{ background: team(i.battingTeam).color }} aria-hidden="true">{team(i.battingTeam).code}</span>
              <span className="inn-name">{i.battingTeam}</span>
              <span className="inn-score">{i.runs}/{i.wickets} <small>({i.overs})</small></span>
            </button>
          ))}
        </div>
        {summary && (
          <section className="module sum" aria-labelledby={`sum-${summary.innings}`}>
            <div className="module-head"><span className="micro">Innings summary</span>
              <span className="micro">{summary.source === "ai" ? "AI · checked" : "From scorecard"}</span></div>
            <h2 className="sum-title" id={`sum-${summary.innings}`}>{summary.title}</h2>
            <ol className="sum-list">{summary.highlights.map((h) => <li key={h}>{h}</li>)}</ol>
          </section>
        )}
        <MatchCharts innings={card.innings} />
        <section className="module flush" aria-label={`${shown.battingTeam} innings`}>
          <Batting inn={shown} />
          {shown.yetToBat?.length > 0 && (
            <p className="sc-line"><span className="micro">{shown.complete ? "Did not bat" : "Yet to bat"}</span> {shown.yetToBat.join(", ")}</p>
          )}
          {shown.fallOfWickets.length > 0 && (
            <p className="sc-line"><span className="micro">Fall of wickets</span>{" "}
              {shown.fallOfWickets.map((f) => `${f.wicket}-${f.runs} (${f.player}, ${f.overs} ov)`).join(", ")}</p>
          )}
        </section>
        <Partnerships inn={shown} all={card.innings} />
        <section className="module flush" aria-label={`${shown.bowlingTeam} bowling`}>
          <Bowling inn={shown} />
        </section>
      </div>
    </div>
  );
}
