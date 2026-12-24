import { ordinal } from "../format";
import type { Recap, RecapScore } from "../recap";
import { IconClose } from "./Icons";

const score = (s: RecapScore) => `${s.runs}/${s.wickets}`;
const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function extras(r: Recap): string {
  const hits = [r.fours && count(r.fours, "four"), r.sixes && count(r.sixes, "six", "sixes")].filter(Boolean);
  const best = r.bestOver ? `best over: ${ordinal(r.bestOver.number)}, ${count(r.bestOver.runs, "run")}` : "";
  return [hits.length ? hits.join(", ") : "No boundaries", best].filter(Boolean).join(" · ");
}

/** "While you were away": the balls a fan missed, in a few lines, built only from stored balls. */
export function RecapCard({ recap, onClose }: { recap: Recap; onClose: () => void }) {
  const known = recap.innings.length > 0;
  const wickets = recap.wickets.slice(0, 4);
  return (
    <section className="module recap" role="status" aria-labelledby="recap-h">
      <div className="module-head">
        <div>
          <h2 className="title" id="recap-h">While you were away</h2>
          <p className="micro">{count(recap.balls, "ball")}{known ? ` · ${recap.from}–${recap.to}` : ""}</p>
        </div>
        <button type="button" className="btn btn-ghost btn-icon" onClick={onClose} aria-label="Close catch-up">
          <IconClose />
        </button>
      </div>
      {!known ? (
        <p className="recap-note">Too many to replay ball by ball. The score above is the latest.</p>
      ) : (
        <ul className="recap-list">
          {recap.innings.map((inn, i) => (
            <li key={inn.innings} className="recap-score">
              <span className="strong">{inn.team}</span>
              {i === 0 && recap.before ? (
                <>
                  <span aria-hidden="true"><span className="t-3">{score(recap.before)}</span> → </span>
                  <span className="sr-only">was {score(recap.before)}, now</span>
                </>
              ) : null}
              <b className="num">{score(inn)}</b>
              <span className="t-3">({inn.overs} ov){inn.ended ? " · innings over" : ""}</span>
            </li>
          ))}
          {wickets.map((w) => (
            <li key={`${w.label}-${w.name}`} className="recap-wicket">
              <span className="c-ev ev-wicket" aria-hidden="true">W</span>
              <span>
                <b>{w.name}</b> {w.how}{w.runs !== null ? ` ${w.runs} (${w.balls})` : ""}
                <span className="t-3"> · {w.score} in {w.label}</span>
              </span>
            </li>
          ))}
          {recap.wickets.length > wickets.length && (
            <li className="t-3">and {count(recap.wickets.length - wickets.length, "more wicket")}</li>
          )}
          {recap.milestones.map((m) => (
            <li key={`${m.name}-${m.runs}`}><span><b>{m.name}</b> reached {m.runs}</span> <span className="t-3">in {m.label}</span></li>
          ))}
          <li className="t-3">{extras(recap)}</li>
          {recap.result && <li className="recap-result">{recap.result}</li>}
        </ul>
      )}
    </section>
  );
}
