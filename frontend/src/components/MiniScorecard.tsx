import { useRef } from "react";
import { ballSymbol, eventOf, stableOrder, strikeRate } from "../format";
import type { MatchView } from "../live/matchStore";
import type { Ball, Crease } from "../types";

/** Batters at the crease, the bowler, partnership and last wicket: the box every cricket app has. */
export function MiniScorecard({ view }: { view: MatchView }) {
  const st = view.state;
  const crease: Crease | undefined = st?.crease ?? view.balls[view.balls.length - 1]?.crease;
  const order = useRef<string[]>([]);
  if (!st) return <section className="module mini" aria-busy="true"><div className="sk sk-block" /></section>;
  if (!crease || st.status === "finished") return null;
  const between = st.status === "innings_break";
  order.current = stableOrder(order.current, crease.batters.map((b) => b.name));
  const batters = [...crease.batters].sort((a, b) => order.current.indexOf(a.name) - order.current.indexOf(b.name));
  return (
    <section className="module mini" aria-label="At the crease">
      <table className="grid">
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
          {batters.map((b) => (
            <tr key={b.name}>
              <th scope="row" className="name">
                {b.name}
                {b.onStrike && !between && <span className="strike" aria-label=", on strike">*</span>}
              </th>
              <td className="num strong">{b.runs}</td>
              <td className="num">{b.balls}</td>
              <td className="num">{b.fours}</td>
              <td className="num">{b.sixes}</td>
              <td className="num">{strikeRate(b.runs, b.balls)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {crease.bowler && (
        <table className="grid">
          <thead>
            <tr>
              <th scope="col" className="name">Bowler</th>
              <th scope="col" abbr="Overs">O</th>
              <th scope="col" abbr="Maidens">M</th>
              <th scope="col" abbr="Runs">R</th>
              <th scope="col" abbr="Wickets">W</th>
              <th scope="col" abbr="Economy">ECO</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row" className="name">{crease.bowler.name}</th>
              <td className="num">{crease.bowler.overs}</td>
              <td className="num">{crease.bowler.maidens}</td>
              <td className="num">{crease.bowler.runs}</td>
              <td className="num strong">{crease.bowler.wickets}</td>
              <td className="num">{economy(crease.bowler.overs, crease.bowler.runs)}</td>
            </tr>
          </tbody>
        </table>
      )}
      <dl className="mini-foot">
        <div><dt>P'ship</dt><dd>{crease.partnership.runs} ({crease.partnership.balls})</dd></div>
        {crease.lastWicket && (
          <div>
            <dt>Last wkt</dt>
            <dd>{crease.lastWicket.name} {crease.lastWicket.runs} ({crease.lastWicket.balls}) · {crease.lastWicket.score}, {crease.lastWicket.overs} ov</dd>
          </div>
        )}
      </dl>
      <Recent balls={view.balls} innings={st.innings} />
    </section>
  );
}

function economy(overs: string, runs: number) {
  const [o, b = "0"] = overs.split(".");
  const balls = Number(o) * 6 + Number(b);
  return balls ? ((runs * 6) / balls).toFixed(2) : "0.00";
}

/** The last few overs as scorers write them, newest on the right. */
function Recent({ balls, innings }: { balls: Ball[]; innings: number }) {
  const inn = balls.filter((b) => b.innings === innings);
  // The row is there before any ball of the innings, so the cards below never jump down.
  if (!inn.length) return <div className="recent"><span className="micro">Recent</span></div>;
  const lastOver = inn[inn.length - 1].over;
  const shown = inn.filter((b) => b.over >= lastOver - 2);
  const overs: Ball[][] = [];
  for (const b of shown) {
    if (!overs.length || overs[overs.length - 1][0].over !== b.over) overs.push([]);
    overs[overs.length - 1].push(b);
  }
  const current = overs[overs.length - 1];
  const spokenText = current.map((b) => (ballSymbol(b) === "•" ? "dot" : ballSymbol(b))).join(", ");
  return (
    <div className="recent">
      <span className="micro">Recent</span>
      <p className="sr-only">This over so far: {spokenText}.</p>
      <div className="recent-strip" aria-hidden="true">
        {overs.map((o, i) => (
          <div key={o[0].over} className="recent-over">
            {i > 0 && <span className="recent-sep" />}
            {o.map((b) => (
              <span key={b.seq} className={`pip pip-${eventOf(b)}`}>{ballSymbol(b)}</span>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
