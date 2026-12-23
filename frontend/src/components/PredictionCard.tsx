import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import { bucketLabel } from "../format";
import type { MatchView } from "../live/matchStore";
import { BUCKETS, type Bucket, type Prediction } from "../types";
import { requireSignIn, useAuth } from "../ui";
import { IconCheck } from "./Icons";

type Phase = "choose" | "saving" | "error";

/** The over fans can predict now: the next one not yet started. */
export function nextOpenOver(view: MatchView): { innings: number; over: number } | null {
  const st = view.state;
  if (!st) return null;
  if (st.status === "innings_break") return { innings: 2, over: 0 };
  if (st.status !== "live") return null;
  const over = st.lastOver + 1;
  return over < st.maxOvers ? { innings: st.innings, over } : null;
}

export function useMyPredictions(matchId: string, overVersion: number, run: number | undefined) {
  const auth = useAuth();
  const [mine, setMine] = useState<Prediction[]>([]);
  const reload = async () => {
    if (!auth) return setMine([]);
    try {
      const r = await api<{ predictions: Prediction[] }>(`/api/matches/${matchId}/predictions/me`);
      setMine(r.predictions);
    } catch {
      /* keep what we have */
    }
  };
  const lastKey = useRef("");
  useEffect(() => {
    // After an over ends, thousands of fans refresh at once; a random delay of
    // up to 1.5 s spreads that out. Sign-in, a new match or a first load is immediate.
    const key = `${auth?.token}-${run}-${matchId}`;
    const t = window.setTimeout(reload, key === lastKey.current ? Math.random() * 1500 : 0);
    lastKey.current = key;
    return () => clearTimeout(t);
  }, [auth?.token, overVersion, run, matchId]);
  return { mine, reload, setMine };
}

function LastResult({ p }: { p: Prediction }) {
  const verdict = p.points === 10 ? "exact" : p.points ? "one off" : "missed";
  return (
    <p className="pred-last">
      <span className="micro">Over {p.over + 1}</span>
      <span>{p.runsInOver} runs · you picked {bucketLabel(p.bucket)} · {verdict}</span>
      <span className={`pts ${p.points ? "pts-won" : ""}`}>+{p.points}</span>
    </p>
  );
}

export function PredictionCard({ view }: { view: MatchView }) {
  const target = nextOpenOver(view);
  const { mine, reload, setMine } = useMyPredictions(view.matchId, view.overVersion, view.state?.run);
  const [pick, setPick] = useState<Bucket | null>(null);
  const [phase, setPhase] = useState<Phase>("choose");
  const [message, setMessage] = useState("");
  const key = target ? `${target.innings}-${target.over}` : "none";

  useEffect(() => {
    setPick(null);
    setPhase("choose");
    setMessage("");
  }, [key]);

  const run = view.state?.run;
  const forRun = mine.filter((p) => p.run === run);
  const existing = target && forRun.find((p) => p.innings === target.innings && p.over === target.over);
  const lastScored = [...forRun].reverse().find((p) => p.status === "scored");

  const confirm = async () => {
    if (!target || !pick) return;
    if (!(await requireSignIn("Sign in to predict and join the leaderboard."))) return;
    setPhase("saving");
    try {
      const r = await api<{ prediction: Prediction }>(`/api/matches/${view.matchId}/predictions`, {
        method: "POST", json: { innings: target.innings, over: target.over, bucket: pick },
      });
      setMine([...mine, r.prediction]);
    } catch (e) {
      const err = e as ApiError;
      if (err.code === "already_predicted") {
        await reload();
      } else if (err.code === "prediction_locked") {
        setMessage(`Over ${target.over + 1} has started. Pick for the next one.`);
      } else {
        setMessage(err.status === 0 ? "Not saved: no connection. Try again." : `Not saved: ${err.detail}`);
      }
      setPhase("error");
    }
  };

  if (!view.state) return <section className="module pred" aria-busy="true"><div className="sk sk-block" /></section>;

  const second = target?.innings === 2 && view.state.innings === 1;
  const head = (
    <div className="module-head">
      <h2 className="micro">Predict the over</h2>
      {target && <span className="micro">Over {target.over + 1}{second ? " · 2nd inns" : ""}</span>}
    </div>
  );

  if (!target) {
    return (
      <section className="module pred">
        {head}
        <p className="pred-note">{view.state.status === "finished"
          ? "Predictions open with the next match."
          : "No overs left to predict in this innings."}</p>
        {lastScored && <LastResult p={lastScored} />}
      </section>
    );
  }

  if (existing) {
    return (
      <section className="module pred" aria-live="polite">
        {head}
        <p className="pred-locked">
          <span className="pred-check"><IconCheck size={16} /></span>
          <span><strong>{bucketLabel(existing.bucket)} runs</strong> locked in for over {target.over + 1}</span>
        </p>
        <p className="pred-note">Scored when the over ends.</p>
        {lastScored && <LastResult p={lastScored} />}
      </section>
    );
  }

  return (
    <section className="module pred">
      {head}
      <fieldset className="pred-form" disabled={phase === "saving"}>
        <legend className="pred-q">Runs in over {target.over + 1}?</legend>
        <div className="seg">
          {BUCKETS.map((b) => (
            <label key={b} className="seg-item">
              <input type="radio" name={`bucket-${key}`} value={b} checked={pick === b} onChange={() => setPick(b)} />
              <span>{bucketLabel(b)}</span>
            </label>
          ))}
        </div>
        <div className="pred-foot">
          <span className="pred-rule">Exact <b>+10</b> · one off <b>+3</b></span>
          <button type="button" className="btn btn-primary" disabled={!pick || phase === "saving"} onClick={confirm}>
            {phase === "saving" ? "Locking…" : "Lock in"}
          </button>
        </div>
      </fieldset>
      {message && <p className="form-error" role="alert">{message}</p>}
      {lastScored && <LastResult p={lastScored} />}
    </section>
  );
}
