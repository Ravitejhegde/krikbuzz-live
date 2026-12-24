import { memo, useEffect, useRef, useState } from "react";
import { dismissal, eventOf, figures, resultWord, surname, tidyCommentary } from "../format";
import type { MatchStore, MatchView } from "../live/matchStore";
import type { Ball, InningsSummary } from "../types";
import { team } from "../teams";
import { usePrefs } from "../ui";
import { MiniScorecard } from "./MiniScorecard";
import { PredictionCard } from "./PredictionCard";

const PAGE = 60;

// Balls never change once bowled, so a row renders once; a new ball renders only its own row.
const BallRow = memo(function BallRow({ b }: { b: Ball }) {
  const e = eventOf(b);
  const marked = e === "four" || e === "six" || e === "wicket";
  const w = b.wicket;
  return (
    <article className={`c-row c-${e}`} data-seq={b.seq}>
      <div className="c-gutter">
        <span className="c-ball">{b.label}</span>
        {marked && <span className={`c-ev ev-${e}`} aria-hidden="true">{e === "wicket" ? "W" : e === "six" ? "6" : "4"}</span>}
      </div>
      <div className="c-body">
        <p className="c-text">
          <span className="c-who">{surname(b.bowler)} to {surname(b.batter)}</span>,{" "}
          <strong className={`c-res ${marked ? `res-${e}` : ""}`}>{resultWord(b)}</strong>
        </p>
        {b.commentary && (
          <p className="c-say">
            {tidyCommentary(b.commentary, b)}
            {b.commentarySource === "ai" && (
              <abbr className="badge-ai" title="Written by AI from the ball data">AI</abbr>
            )}
          </p>
        )}
        {w && (
          <p className="c-out">
            {w.playerOut} {dismissal(b)}
            {w.runs != null && <> <b>{w.runs}</b> ({w.balls}) <span className="c-out-x">4s {w.fours} · 6s {w.sixes}</span></>}
          </p>
        )}
      </div>
    </article>
  );
});

const OverBreak = memo(function OverBreak({ b }: { b: Ball }) {
  const c = b.crease;
  const t = team(b.score.battingTeam);
  return (
    <div className="c-over" role="note" aria-label={`End of over ${b.over + 1}`}>
      <div className="c-over-head">
        <span className="c-over-title">End of over {b.over + 1}</span>
        <span className="c-over-runs">{b.overRuns} run{b.overRuns === 1 ? "" : "s"}</span>
        <span className="c-over-score">{t.code} {b.score.runs}/{b.score.wickets}</span>
      </div>
      {c && (
        <div className="c-over-body">
          {c.batters.map((x) => (
            <span key={x.name}>{surname(x.name)} <b>{x.runs}</b> ({x.balls})</span>
          ))}
          {c.bowler && <span className="c-over-bowler">{surname(c.bowler.name)} {figures(c.bowler)}</span>}
        </div>
      )}
    </div>
  );
});

const InningsEnd = memo(function InningsEnd({ b, summary }: { b: Ball; summary?: InningsSummary }) {
  return (
    <section className="c-innings" aria-label={`End of innings ${b.innings}`}>
      <div className="c-innings-head">
        <span className="micro">{b.result ? "Result" : "End of innings"}</span>
        <span className="c-innings-score">{b.score.battingTeam} {b.score.runs}/{b.score.wickets} <small>({b.score.overs} ov)</small></span>
      </div>
      {b.result && <p className="c-result">{b.result}</p>}
      {summary && (
        <>
          <h3 className="c-sum-title">
            {summary.title}
            {summary.source === "ai" && <abbr className="badge-ai" title="Written by AI, every number checked against the scorecard">AI</abbr>}
          </h3>
          <ul className="c-sum">{summary.highlights.map((h) => <li key={h}>{h}</li>)}</ul>
        </>
      )}
    </section>
  );
});

export function Feed({ view, store, withPrediction }: { view: MatchView; store: MatchStore; withPrediction: boolean }) {
  const prefs = usePrefs();
  const box = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLElement>(null);
  // While the fan reads older balls (or pauses), new ones wait behind a
  // button instead of pushing the page down.
  const [frozenAt, setFrozenAt] = useState<number | null>(null);
  const [show, setShow] = useState(PAGE);
  const paused = prefs.paused;

  useEffect(() => {
    if (paused && frozenAt === null) setFrozenAt(view.lastSeq);
    if (!paused && frozenAt !== null && !scrolledAway()) setFrozenAt(null);
  }, [paused]);

  const scrolledAway = () => {
    const el = box.current, l = list.current;
    if (!el || !l) return false;
    return el.scrollTop > l.offsetTop + 120;
  };

  const onScroll = () => {
    const away = scrolledAway();
    if (away && frozenAt === null) setFrozenAt(view.lastSeq);
    else if (!away && frozenAt !== null && !paused) setFrozenAt(null);
    const el = box.current;
    if (el && el.scrollTop + el.clientHeight > el.scrollHeight - 300) setShow((n) => n + PAGE);
  };

  const visible = frozenAt === null ? view.balls : view.balls.filter((b) => b.seq <= frozenAt);
  const waiting = view.balls.length - visible.length;
  const rows = [...visible].reverse().slice(0, show);

  const jumpToLive = () => {
    setFrozenAt(null);
    const l = list.current;
    box.current?.scrollTo({ top: l ? Math.max(0, l.offsetTop - 8) : 0 });
  };

  return (
    // Focusable so keyboard users can scroll it with the arrow keys.
    <div className="scroll" ref={box} onScroll={onScroll} tabIndex={0} role="region" aria-label="Live">
      <div className="stack">
        <MiniScorecard view={view} />
        {withPrediction && <PredictionCard view={view} />}
        {view.missed && (
          <div className="notice" role="status">
            <span>
              <b>Caught up.</b> You missed {view.missed.balls} ball{view.missed.balls === 1 ? "" : "s"} ({view.missed.fromLabel}–{view.missed.toLabel})
              {view.missed.runs || view.missed.wickets ? `: ${view.missed.runs} runs, ${view.missed.wickets} wkt${view.missed.wickets === 1 ? "" : "s"}` : ""}.
            </span>
            <button type="button" className="btn-text" onClick={() => store.clearMissed()}>Dismiss</button>
          </div>
        )}
        <section className="module commentary" aria-labelledby="commentary-h" ref={list}>
          <div className="module-head">
            <h2 className="title" id="commentary-h">Commentary</h2>
            {paused && <span className="micro tone-warn">Paused</span>}
          </div>
          {waiting > 0 && (
            <button type="button" className="new-balls" onClick={jumpToLive}>
              {waiting} new ball{waiting === 1 ? "" : "s"}
            </button>
          )}
          {!view.loaded && Array.from({ length: 5 }, (_, i) => <div key={i} className="c-row"><div className="sk sk-line" /></div>)}
          {view.loaded && rows.length === 0 && (
            <p className="empty">{view.state?.status === "innings_break" ? "Innings break. The chase starts soon." : "First ball coming up."}</p>
          )}
          {rows.map((b) => (
            <div key={b.seq} className="c-item">
              {b.inningsComplete && <InningsEnd b={b} summary={view.summaries.find((s) => s.innings === b.innings)} />}
              {b.overEnded && !b.inningsComplete && <OverBreak b={b} />}
              <BallRow b={b} />
            </div>
          ))}
        </section>
      </div>
    </div>
  );
}
