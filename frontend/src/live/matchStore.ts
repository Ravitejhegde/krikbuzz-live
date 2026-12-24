/**
 * Everything the screens show about one match, kept up to date over the
 * WebSocket. Screens only read from here; they never talk to the network
 * for live data themselves.
 *
 * Connection states (see the design plan, "Connection behaviour"):
 *   connecting -> live
 *   live -> reconnecting   (6 s without any message, or the socket closed)
 *   reconnecting -> catching_up -> live   (missed balls replayed in order)
 *   reconnecting -> offline   (nothing for 30 s, or the phone says it is offline)
 *   polling: the WebSocket is blocked (some office networks); ask every 2 s instead
 */
import { useSyncExternalStore } from "react";
import { buildRecap, gapRecap, RECAP_MIN, type Recap } from "../recap";
import { api } from "../api";
import type { Ball, ChatMessage, ConnState, InningsSummary, MatchState, Scorecard } from "../types";
import { backoffMs, checkBall } from "./ballChecker";

const MAX_BALLS = 400;
const SILENCE_MS = 6000;
const OFFLINE_AFTER_MS = 30000;

export interface OverResult {
  innings: number;
  over: number;
  runs: number;
  bucket: string;
  predictions: number;
  correct: number;
}

export interface MatchView {
  matchId: string;
  conn: ConnState;
  catchingUp: number;
  lastSeq: number;
  state: MatchState | null;
  balls: Ball[]; // this run of the match, oldest first
  chat: ChatMessage[];
  overResult: OverResult | null;
  overVersion: number; // goes up after every scored over
  summaries: InningsSummary[];
  missed: Recap | null; // "While you were away", after a drop or a return to the app
  wicket: Ball | null; // newest wicket, shown for 2 s
  savedAt: number | null; // when the offline copy was saved
  loaded: boolean;
}

const SAVE_KEY = (id: string) => `krikbuzz.match.${id}`;

export class MatchStore {
  private view: MatchView;
  private listeners = new Set<() => void>();
  private ws: WebSocket | null = null;
  private attempts = 0;
  private wsFailures = 0;
  private lastMessageAt = 0;
  private downSince = 0;
  private reconnectTimer: number | undefined;
  private wicketTimer: number | undefined;
  private fetching = false;
  private pending = new Map<number, Ball>();
  private heldChat: ChatMessage[] = [];
  private catchUpTarget = 0;
  private catchUp: { lastSeen?: Ball; balls: Ball[] } | null = null;
  private hiddenTimer: number | undefined;
  private stopped = false;
  private announcer: ((ball: Ball) => void) | null = null;
  private queue: Ball[] = [];
  private flushScheduled = false;
  private helloState: MatchState | null = null;
  private polls = 0;
  private polling = false;

  constructor(matchId: string) {
    this.view = {
      matchId, conn: "connecting", catchingUp: 0, lastSeq: 0, state: null, balls: [], chat: [],
      overResult: null, overVersion: 0, summaries: [], missed: null, wicket: null, savedAt: null, loaded: false,
    };
    // The server puts the current score into the page itself (see main.py),
    // so the score shows before anything else has loaded.
    const snap = (window as unknown as { __SNAPSHOT__?: { matchId: string; lastSeq: number; state: MatchState } })
      .__SNAPSHOT__;
    if (snap && snap.matchId === matchId && snap.state?.score) {
      this.view.state = snap.state;
    } else {
      const saved = this.loadSaved();
      if (saved) Object.assign(this.view, saved);
    }
  }

  // ---- React glue ----------------------------------------------------------------------
  subscribe = (fn: () => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  getSnapshot = () => this.view;
  private set(patch: Partial<MatchView>) {
    this.view = { ...this.view, ...patch };
    this.listeners.forEach((fn) => fn());
  }
  onBall(fn: (ball: Ball) => void) {
    this.announcer = fn;
  }

  // ---- start and stop ------------------------------------------------------------------
  async start() {
    window.addEventListener("online", this.onOnline);
    window.addEventListener("offline", this.onOffline);
    window.addEventListener("pagehide", this.onPageHide);
    document.addEventListener("visibilitychange", this.onVisibility);
    window.setInterval(this.watch, 1000);
    // Read what this device showed last time before loadRecent saves over it.
    await this.loadRecent(this.lastSeen());
    this.connect();
    this.loadChat();
  }

  stop() {
    this.stopped = true;
    this.ws?.close();
    window.removeEventListener("online", this.onOnline);
    window.removeEventListener("offline", this.onOffline);
    window.removeEventListener("pagehide", this.onPageHide);
    document.removeEventListener("visibilitychange", this.onVisibility);
  }

  /** The run and ball this device last showed, from its saved copy. */
  private lastSeen(): { run: number; seq: number } | null {
    const saved = this.loadSaved();
    return saved?.state && saved.lastSeq ? { run: saved.state.run, seq: saved.lastSeq } : null;
  }

  private async loadRecent(seen: { run: number; seq: number } | null = null) {
    try {
      const id = this.view.matchId;
      // The scorecard needs nothing from the other two requests, so it is asked for at the same time.
      const cardReq = api<Scorecard>(`/api/matches/${id}/scorecard`).catch(() => null);
      const m = await api<{ match: { lastSeq: number; run: number; state: MatchState } }>(`/api/matches/${id}`);
      const run = m.match.run;
      // A fan back on the same match also gets every ball since they left (and the one
      // they saw last), for the "While you were away" card.
      const back = seen && seen.run === run && seen.seq < m.match.lastSeq ? seen.seq : null;
      const since = Math.max(0, Math.min(m.match.lastSeq - 150, back === null ? Infinity : back - 1));
      const page = await api<{ balls: Ball[] }>(`/api/matches/${id}/balls?since=${since}&limit=${MAX_BALLS}`);
      const balls = page.balls.filter((b) => b.run === run);
      let missed: Recap | null = null;
      if (back !== null) {
        const away = balls.filter((b) => b.seq > back);
        if (away.length >= RECAP_MIN) missed = buildRecap(away, balls.find((b) => b.seq === back));
      }
      const card = await cardReq;
      const fresh = card && card.run === run ? card : null;
      // Kept for offline use, even by a fan who never opened the Scorecard screen.
      if (fresh) saveCard(id, fresh);
      this.set({
        state: m.match.state, balls, lastSeq: page.balls.length ? page.balls[page.balls.length - 1].seq : m.match.lastSeq,
        summaries: fresh?.summaries ?? [], loaded: true, savedAt: null, missed,
      });
      this.save();
    } catch {
      this.set({ loaded: true, conn: this.view.balls.length ? "offline" : "reconnecting" });
      this.downSince = this.downSince || Date.now();
    }
  }

  private async loadChat() {
    try {
      const r = await api<{ messages: ChatMessage[] }>(`/api/matches/${this.view.matchId}/chat?limit=50`);
      const seen = new Set(this.view.chat.map((c) => c.id));
      this.set({ chat: [...r.messages.filter((m) => !seen.has(m.id)), ...this.view.chat].slice(-200) });
    } catch {
      /* chat history is optional */
    }
  }

  // ---- the WebSocket --------------------------------------------------------------------
  private connect() {
    if (this.stopped || this.ws) return;
    clearTimeout(this.reconnectTimer);
    const proto = location.protocol === "https:" ? "wss" : "ws";
    // With nothing on screen yet, ask for live balls only; otherwise replay
    // everything after the newest ball we have.
    const since = this.tailSeq();
    const url = `${proto}://${location.host}/ws?matchId=${encodeURIComponent(this.view.matchId)}` +
      (since > 0 ? `&since=${since}` : "");
    let opened = false;
    let ws: WebSocket;
    try {
      ws = new WebSocket(url);
    } catch {
      this.scheduleReconnect();
      return;
    }
    this.ws = ws;
    ws.onopen = () => {
      opened = true;
      this.wsFailures = 0;
      this.polling = false; // the WebSocket works (again): stop polling
      this.lastMessageAt = Date.now();
    };
    ws.onmessage = (e) => {
      this.lastMessageAt = Date.now();
      try {
        this.handle(JSON.parse(e.data));
      } catch (err) {
        console.error("bad message", err);
      }
    };
    ws.onclose = () => {
      if (this.ws !== ws) return;
      this.ws = null;
      if (!opened) this.wsFailures += 1;
      if (this.stopped || this.polling) return;
      if (this.wsFailures >= 3 && navigator.onLine) {
        this.pollIfServerUp();
        return;
      }
      this.markDown();
      this.scheduleReconnect();
    };
  }

  private scheduleReconnect() {
    clearTimeout(this.reconnectTimer);
    this.reconnectTimer = undefined;
    // While the device says it has no network, trying is pointless (and noisy).
    // The "online" event, or the watch loop below, connects again.
    if (!navigator.onLine) return;
    const wait = backoffMs(this.attempts++);
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = undefined;
      this.connect();
    }, wait);
  }

  private markDown() {
    if (!this.downSince) this.downSince = Date.now();
    const offline = !navigator.onLine || Date.now() - this.downSince > OFFLINE_AFTER_MS;
    this.set({ conn: offline ? "offline" : "reconnecting", catchingUp: 0 });
  }

  /** Runs every second: notices a silent connection, and moves to Offline after 30 s. */
  private watch = () => {
    const c = this.view.conn;
    if ((c === "live" || c === "catching_up") && this.ws && Date.now() - this.lastMessageAt > SILENCE_MS) {
      // The server sends at least a heartbeat every 3 s, so 6 s of silence
      // means the connection is dead even if the browser has not noticed.
      const dead = this.ws;
      this.ws = null;
      dead.close();
      this.markDown();
      this.scheduleReconnect();
    } else if (c === "reconnecting" && this.downSince && Date.now() - this.downSince > OFFLINE_AFTER_MS) {
      this.set({ conn: "offline" });
    }
    // Back on a network but the "online" event never came: connect now.
    if ((c === "offline" || c === "reconnecting") && !this.ws && this.reconnectTimer === undefined &&
        !this.polling && !this.stopped && navigator.onLine) {
      this.connect();
    }
  };

  private onOnline = () => {
    this.attempts = 0;
    this.wsFailures = 0;
    if (!this.ws) this.connect();
  };
  private onOffline = () => {
    this.ws?.close();
    this.set({ conn: "offline" });
    this.downSince = this.downSince || Date.now();
  };
  // Saved when the fan leaves, so the next visit knows exactly which balls they missed.
  private onPageHide = () => this.save();

  private onVisibility = () => {
    if (document.hidden) {
      this.save();
      // A phone in a pocket does not need live balls. Close after 30 s to
      // save battery; on return, the missed balls are replayed.
      this.hiddenTimer = window.setTimeout(() => {
        const ws = this.ws;
        this.ws = null;
        ws?.close();
      }, 30000);
    } else {
      clearTimeout(this.hiddenTimer);
      if (!this.ws && !this.polling) {
        this.attempts = 0;
        this.connect();
      }
    }
  };

  // ---- messages ------------------------------------------------------------------------
  private handle(msg: any) {
    switch (msg.type) {
      case "hello": {
        this.attempts = 0;
        this.downSince = 0;
        const have = this.tailSeq();
        const behind = msg.latestSeq - have;
        this.catchUpTarget = msg.latestSeq;
        this.helloState = msg.state;
        if (have > 0 && behind > 0) {
          // Keep showing the old score until the missed balls replay, so the
          // score and the feed never disagree.
          this.catchUp = { lastSeen: this.view.balls[this.view.balls.length - 1], balls: [] };
          this.set({ conn: "catching_up", catchingUp: behind, state: this.view.state ?? msg.state });
        } else {
          this.set({ conn: "live", catchingUp: 0, state: msg.state ?? this.view.state });
        }
        return;
      }
      case "ball":
        this.receiveBall(msg as Ball);
        return;
      case "commentary":
        this.set({
          balls: this.view.balls.map((b) =>
            b.seq === msg.seq ? { ...b, commentary: msg.commentary, commentarySource: msg.commentarySource } : b),
        });
        return;
      case "chat":
        this.receiveChat(msg as ChatMessage);
        return;
      case "over":
        this.set({ overResult: msg, overVersion: this.view.overVersion + 1 });
        return;
      case "innings_end":
      case "innings_start":
      case "match_start":
        if (msg.state) this.set({ state: msg.state });
        if (msg.type === "match_start") this.set({ balls: [], summaries: [], missed: null, overResult: null });
        this.save();
        return;
      case "summary":
        if (msg.run === this.view.state?.run) {
          this.set({ summaries: [...this.view.summaries.filter((s) => s.innings !== msg.innings), msg] });
        }
        return;
      case "gap":
        // Away for too long to replay every ball: jump ahead and say so.
        this.set({ lastSeq: msg.to, balls: [], missed: gapRecap(msg.to - msg.from) });
        return;
      default:
        return; // ping, pong
    }
  }

  /** The newest seq received, including balls waiting to be drawn. */
  private tailSeq() {
    return this.queue.length ? this.queue[this.queue.length - 1].seq : this.view.lastSeq;
  }

  private receiveBall(ball: Ball) {
    const verdict = checkBall(this.tailSeq(), ball.seq);
    if (verdict.action === "repeat") return;
    if (verdict.action === "fetch" || this.fetching) {
      this.pending.set(ball.seq, ball);
      if (!this.fetching) this.fillGap(this.tailSeq());
      return;
    }
    this.queue.push(ball);
    this.scheduleFlush();
  }

  /** Draw queued balls once per frame, so a replay of 100 balls is one update, not 100. */
  private scheduleFlush() {
    if (this.flushScheduled) return;
    this.flushScheduled = true;
    const run = () => {
      this.flushScheduled = false;
      const q = this.queue;
      this.queue = [];
      if (q.length) this.apply(q);
    };
    if (document.hidden) window.setTimeout(run, 500);
    else requestAnimationFrame(run);
  }

  /** A ball went missing: fetch it before showing anything after it. */
  private async fillGap(after: number) {
    this.fetching = true;
    try {
      const page = await api<{ balls: Ball[] }>(`/api/matches/${this.view.matchId}/balls?since=${after}&limit=500`);
      page.balls.forEach((b) => this.pending.set(b.seq, b));
    } catch {
      /* the next reconnect replays from lastSeq anyway */
    } finally {
      this.fetching = false;
    }
    let next = this.tailSeq() + 1;
    while (this.pending.has(next)) {
      this.queue.push(this.pending.get(next)!);
      this.pending.delete(next);
      next += 1;
    }
    for (const seq of [...this.pending.keys()]) if (seq < next) this.pending.delete(seq);
    this.scheduleFlush();
  }

  private apply(incoming: Ball[]) {
    let { balls, state, lastSeq, wicket } = this.view;
    let newRun = false;
    for (const b of incoming) {
      if (b.seq <= lastSeq) continue;
      if (state && b.run !== state.run) {
        balls = [];
        newRun = true;
        // A new match began in the gap: the card covers this match only.
        if (this.catchUp) this.catchUp = { balls: [] };
      }
      balls = [...balls, b];
      lastSeq = b.seq;
      state = deriveState(state, b);
      if (b.wicket) wicket = b;
      this.catchUp?.balls.push(b);
      if (this.view.conn === "live") this.announcer?.(b);
    }
    if (balls.length > MAX_BALLS) balls = balls.slice(-MAX_BALLS);
    const patch: Partial<MatchView> = { balls, state, lastSeq };
    if (newRun) Object.assign(patch, { summaries: [], overResult: null });
    if (wicket !== this.view.wicket && wicket) {
      patch.wicket = wicket;
      clearTimeout(this.wicketTimer);
      this.wicketTimer = window.setTimeout(() => this.set({ wicket: null }), 2000);
    }
    if (this.view.conn === "catching_up") {
      const left = Math.max(0, this.catchUpTarget - lastSeq);
      patch.catchingUp = left;
      if (left === 0) {
        patch.conn = "live";
        const c = this.catchUp;
        if (c && c.balls.length >= RECAP_MIN) patch.missed = buildRecap(c.balls, c.lastSeen);
        this.catchUp = null;
        // Caught up with the moment we connected: the server's state is exact
        // again (it also knows about breaks and new innings we did not see).
        if (this.helloState && lastSeq === this.catchUpTarget) patch.state = this.helloState;
      }
    }
    this.set(patch);
    this.releaseChat();
    if (incoming.some((b) => b.overEnded) || lastSeq % 10 === 0) this.save();
  }

  // ---- chat, kept in step with the balls ------------------------------------------------
  private receiveChat(m: ChatMessage) {
    if (this.view.chat.some((c) => c.id === m.id)) return;
    // A message about a ball this fan has not seen yet waits for that ball,
    // so chat never spoils the score.
    if (m.atSeq > this.view.lastSeq) this.heldChat.push(m);
    else this.set({ chat: [...this.view.chat, m].slice(-200) });
  }

  private releaseChat() {
    if (!this.heldChat.length) return;
    const ready = this.heldChat.filter((m) => m.atSeq <= this.view.lastSeq);
    if (!ready.length) return;
    this.heldChat = this.heldChat.filter((m) => m.atSeq > this.view.lastSeq);
    const seen = new Set(this.view.chat.map((c) => c.id));
    this.set({ chat: [...this.view.chat, ...ready.filter((m) => !seen.has(m.id))].slice(-200) });
  }

  addOwnChat(m: ChatMessage) {
    this.receiveChat({ ...m, atSeq: Math.min(m.atSeq, this.view.lastSeq) });
  }

  clearMissed() {
    this.set({ missed: null });
  }

  // ---- when the WebSocket is blocked ---------------------------------------------------
  /** The socket keeps failing. If plain HTTP works, the network blocks WebSockets: poll. */
  private async pollIfServerUp() {
    try {
      await api("/api/health", { timeoutMs: 4000 });
      this.startPolling();
    } catch {
      this.markDown(); // the server itself is down: keep trying to reconnect
      this.scheduleReconnect();
    }
  }

  private startPolling() {
    if (this.polling) return;
    this.polling = true;
    this.set({ conn: "polling" });
    const tick = async () => {
      if (!this.polling || this.stopped) return;
      // Every 30 s, try the WebSocket again. If it opens, onopen stops polling;
      // if it fails, onclose ignores it because we are still polling.
      if (this.polls % 15 === 14 && !this.ws) this.connect();
      try {
        const page = await api<{ balls: Ball[] }>(`/api/matches/${this.view.matchId}/balls?since=${this.view.lastSeq}&limit=200`);
        if (page.balls.length) this.apply(page.balls);
        if (this.polls++ % 3 === 0) this.loadChat();
        const m = await api<{ match: { state: MatchState } }>(`/api/matches/${this.view.matchId}`);
        if (this.polling) this.set({ state: { ...m.match.state }, conn: "polling" });
      } catch {
        /* try again next tick */
      }
      if (this.polling) window.setTimeout(tick, 2000);
    };
    tick();
  }

  // ---- the offline copy -------------------------------------------------------------------
  private save() {
    try {
      const v = this.view;
      localStorage.setItem(SAVE_KEY(v.matchId), JSON.stringify({
        state: v.state, lastSeq: v.lastSeq, balls: v.balls.slice(-36), summaries: v.summaries, savedAt: Date.now(),
      }));
    } catch {
      /* storage full or blocked */
    }
  }

  private loadSaved(): Partial<MatchView> | null {
    try {
      const raw = localStorage.getItem(SAVE_KEY(this.view.matchId));
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }
}

/** The match state after a ball, worked out on the phone so it never lags the feed. */
export function deriveState(prev: MatchState | null, b: Ball): MatchState | null {
  if (!prev) return prev;
  const s: MatchState = { ...prev, score: b.score, innings: b.innings, lastOver: b.over, run: b.run,
    crease: b.crease ?? prev.crease };
  if (b.innings === 2 && prev.innings === 1) s.firstInnings = prev.score;
  if (b.inningsComplete) {
    s.status = b.innings === 1 ? "innings_break" : "finished";
    if (b.result) s.result = b.result;
  } else {
    s.status = "live";
  }
  return s;
}

const stores = new Map<string, MatchStore>();
export function getMatchStore(matchId: string): MatchStore {
  if (!stores.has(matchId)) {
    const store = new MatchStore(matchId);
    stores.set(matchId, store);
    store.start();
  }
  return stores.get(matchId)!;
}

/** Where the last scorecard is kept for offline use. The Scorecard screen reads and refreshes it. */
export const cardKey = (matchId: string) => `krikbuzz.card.${matchId}`;

export function saveCard(matchId: string, card: Scorecard) {
  try {
    localStorage.setItem(cardKey(matchId), JSON.stringify({ card, at: Date.now() }));
  } catch {
    /* storage full or blocked: the card still shows, it just is not kept */
  }
}

export function useMatch(store: MatchStore): MatchView {
  return useSyncExternalStore(store.subscribe, store.getSnapshot);
}
