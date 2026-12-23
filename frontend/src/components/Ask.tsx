import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api";
import type { MatchView } from "../live/matchStore";
import { requireSignIn } from "../ui";
import { IconMic, IconSpeaker } from "./Icons";

type Answer = { answer: string; asOf: string | null; refused?: boolean; intent: string };
type Item = { id: number; question: string; state: "loading" | "done" | "error"; answer?: Answer };

const FULL: Record<string, string> = {
  "Top scorer?": "Who is the top scorer?",
  "Best bowler?": "Who is the best bowler?",
  "Last over?": "What happened in the last over?",
  "How many sixes?": "How many sixes so far?",
  "Required rate?": "What is the required run rate?",
  "Run rate?": "What is the run rate?",
};

// Voice input where the browser offers it (Chrome, Edge, Safari).
const Recognition: any = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;

export function AskPanel({ view }: { view: MatchView }) {
  const [items, setItems] = useState<Item[]>([]);
  const [draft, setDraft] = useState("");
  const [listening, setListening] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const nextId = useRef(1);

  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [items.length]);

  const ask = async (question: string, reuse?: number) => {
    if (!(await requireSignIn("Sign in to ask about the match."))) return;
    const id = reuse ?? nextId.current++;
    setItems((xs) => [...xs.filter((x) => x.id !== id), { id, question, state: "loading" }]);
    try {
      const r = await api<Answer>(`/api/matches/${view.matchId}/ask`, { method: "POST", json: { question }, timeoutMs: 8000 });
      setItems((xs) => xs.map((x) => (x.id === id ? { ...x, state: "done", answer: r } : x)));
    } catch (e) {
      setItems((xs) => xs.map((x) => (x.id === id ? { ...x, state: "error" } : x)));
      if ((e as ApiError).status === 401) requireSignIn("Sign in to ask about the match.");
    }
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = draft.trim();
    if (q.length < 2) return;
    setDraft("");
    ask(q);
  };

  const listen = () => {
    const rec = new Recognition();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.onresult = (e: any) => {
      const q = e.results[0][0].transcript as string;
      setDraft(q);
      ask(q);
    };
    rec.onend = () => setListening(false);
    rec.onerror = () => setListening(false);
    setListening(true);
    rec.start();
  };

  const speak = (text: string) => {
    if ("speechSynthesis" in window) {
      speechSynthesis.cancel();
      speechSynthesis.speak(new SpeechSynthesisUtterance(text));
    }
  };

  return (
    <div className="ask">
      <div className="scroll" ref={list} tabIndex={0} role="region" aria-label="Questions and answers">
        <div className="stack">
          {items.length === 0 && (
            <section className="module ask-intro">
              <h2 className="micro">Ask the match</h2>
              <p>Runs, wickets, batters, bowlers, overs, the chase. Answers come only from this match's ball-by-ball data.</p>
              <p className="t-3">If the data can't answer it, you'll be told so instead of a guess.</p>
            </section>
          )}
          {items.map((it) => (
            <section key={it.id} className="qa" aria-live="polite">
              <h2 className="qa-q"><span className="qa-tag" aria-hidden="true">Q</span>{it.question}</h2>
              <div className={`qa-a ${it.answer?.refused || it.state === "error" ? "is-refused" : ""}`}>
                <span className="qa-tag" aria-hidden="true">A</span>
                <div>
                  {it.state === "loading" && <p className="t-3">Checking the scorecard…</p>}
                  {it.state === "error" && (
                    <p>No answer this time. <button type="button" className="btn-text" onClick={() => ask(it.question, it.id)}>Try again</button></p>
                  )}
                  {it.state === "done" && it.answer && (
                    <>
                      <p>{it.answer.answer}</p>
                      <p className="qa-src">
                        <span>{it.answer.refused ? "Not in the match data" : `Ball-by-ball data${it.answer.asOf ? ` · as of ${it.answer.asOf}` : ""}`}</span>
                        {"speechSynthesis" in window && (
                          <button type="button" className="btn-text" onClick={() => speak(it.answer!.answer)}>
                            <IconSpeaker size={15} /> Read aloud
                          </button>
                        )}
                      </p>
                    </>
                  )}
                </div>
              </div>
            </section>
          ))}
        </div>
      </div>
      <div className="composer-wrap">
        <div className="chips" role="group" aria-label="Suggested questions">
          {["Top scorer?", "Best bowler?", "Last over?", "How many sixes?", view.state?.innings === 2 ? "Required rate?" : "Run rate?"].map((q) => (
            <button key={q} type="button" className="chip" onClick={() => ask(FULL[q])}>{q}</button>
          ))}
        </div>
        <form className="composer" onSubmit={submit}>
          <label className="sr-only" htmlFor="ask-input">Ask a question about this match</label>
          <input id="ask-input" value={draft} maxLength={300} placeholder="Ask about this match" autoComplete="off"
                 onChange={(e) => setDraft(e.target.value)} />
          {Recognition && (
            <button type="button" className={`btn btn-ghost btn-icon ${listening ? "is-on" : ""}`} onClick={listen}
                    aria-label={listening ? "Listening" : "Ask by voice"} aria-pressed={listening}>
              <IconMic size={19} />
            </button>
          )}
          <button type="submit" className="btn btn-primary">Ask</button>
        </form>
      </div>
    </div>
  );
}
