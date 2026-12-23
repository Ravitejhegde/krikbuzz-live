import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "../api";
import type { MatchStore, MatchView } from "../live/matchStore";
import type { ChatMessage } from "../types";
import { requireSignIn, useAuth } from "../ui";
import { Avatar } from "./Avatar";
import { IconSend } from "./Icons";

type Own = { key: string; text: string; status: "sending" | "failed" };

export function ChatPanel({ view, store }: { view: MatchView; store: MatchStore }) {
  const auth = useAuth();
  const [draft, setDraft] = useState("");
  const [own, setOwn] = useState<Own[]>([]);
  const [blocked, setBlocked] = useState("");
  const [waitUntil, setWaitUntil] = useState(0);
  const [, tick] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true);

  const labels = useMemo(() => new Map(view.balls.map((b) => [b.seq, b.label])), [view.balls]);
  const wait = Math.max(0, Math.ceil((waitUntil - Date.now()) / 1000));

  useEffect(() => {
    if (!wait) return;
    const t = window.setInterval(() => tick((n) => n + 1), 500);
    return () => clearInterval(t);
  }, [wait > 0]);

  useEffect(() => {
    // Follow new messages only if the fan is already at the bottom.
    if (atBottom.current && list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [view.chat.length, own.length]);

  const onScroll = () => {
    const el = list.current;
    if (el) atBottom.current = el.scrollTop + el.clientHeight > el.scrollHeight - 60;
  };

  const send = async (text: string, key: string = String(Date.now() + Math.random())) => {
    if (!(await requireSignIn("Sign in to chat with other fans."))) return;
    setBlocked("");
    setOwn((o) => [...o.filter((m) => m.key !== key), { key, text, status: "sending" }]);
    try {
      const r = await api<{ message: ChatMessage }>(`/api/matches/${view.matchId}/chat`, { method: "POST", json: { text } });
      store.addOwnChat(r.message);
      setOwn((o) => o.filter((m) => m.key !== key));
    } catch (e) {
      const err = e as ApiError;
      setOwn((o) => o.filter((m) => m.key !== key));
      if (err.status === 422) {
        setBlocked("Not sent: it breaks the chat rules. Edit it and try again.");
        setDraft(text); // the text comes back to the box, never lost
      } else if (err.status === 429) {
        setWaitUntil(Date.now() + (err.retryAfter || 5) * 1000);
        setDraft(text);
      } else if (err.status === 400) {
        setBlocked(err.detail);
        setDraft(text);
      } else {
        setOwn((o) => [...o, { key, text, status: "failed" }]);
      }
    }
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text || wait) return;
    setDraft("");
    send(text);
  };

  const me = auth?.user;
  return (
    <div className="chat">
      <div className="chat-list" ref={list} onScroll={onScroll} aria-live="polite" aria-relevant="additions" tabIndex={0}
           aria-label="Fan chat messages">
        {view.chat.length === 0 && own.length === 0 && (
          <div className="empty">
            <p className="strong">No messages yet</p>
            <p>Messages appear in step with your score, so chat never spoils a wicket.</p>
          </div>
        )}
        {view.chat.map((m) => {
          const mine = me?.id === m.userId;
          return (
            <div key={m.id} className={`msg ${mine ? "is-mine" : ""}`}>
              <Avatar name={m.name} size={26} />
              <p className="msg-body">
                <span className="msg-name">{mine ? "You" : m.name}</span>
                <span className="msg-text">{m.text}</span>
              </p>
              <span className="msg-at" title="Ball when it was sent">{labels.get(m.atSeq) ?? ""}</span>
            </div>
          );
        })}
        {own.map((m) => (
          <div key={m.key} className={`msg is-mine ${m.status === "failed" ? "is-failed" : "is-sending"}`}>
            <Avatar name={me?.name ?? "You"} size={26} />
            <p className="msg-body">
              <span className="msg-name">You</span>
              <span className="msg-text">{m.text}</span>
              <span className="msg-state">
                {m.status === "sending" ? "Sending…" : (
                  <>Not sent · <button type="button" className="btn-text" onClick={() => send(m.text, m.key)}>Retry</button></>
                )}
              </span>
            </p>
          </div>
        ))}
      </div>
      <div className="composer-wrap">
        {blocked && <p className="form-error" role="alert">{blocked}</p>}
        <form className="composer" onSubmit={submit}>
          <label className="sr-only" htmlFor="chat-input">Message</label>
          <input id="chat-input" value={draft} maxLength={200} placeholder={me ? "Say something nice" : "Sign in to chat"} autoComplete="off"
                 onChange={(e) => { setDraft(e.target.value); setBlocked(""); }}
                 onFocus={() => { if (!auth) requireSignIn("Sign in to chat with other fans."); }} />
          <button type="submit" className="btn btn-primary btn-icon" disabled={!!wait || !draft.trim()}
                  aria-label={wait ? `Wait ${wait} seconds` : "Send"}>
            {wait ? <span className="wait">{wait}s</span> : <IconSend size={18} />}
          </button>
        </form>
        <p className="composer-note">5 messages per 10 seconds · AI checks messages for abuse</p>
      </div>
    </div>
  );
}
