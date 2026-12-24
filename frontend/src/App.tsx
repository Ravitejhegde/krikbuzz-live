import { Component, lazy, Suspense, useEffect, useState, type ReactNode } from "react";
import { Feed } from "./components/Feed";
import { PredictionCard } from "./components/PredictionCard";
import { ScoreBug } from "./components/ScoreBug";
import { SignInSheet } from "./components/SignInSheet";
import { tabPanelProps, Tabs, type TabDef } from "./components/Tabs";
import { dismissal, spoken, surname } from "./format";
import { authStore } from "./api";
import { getMatchStore, useMatch, type MatchStore, type MatchView } from "./live/matchStore";
import { pushSupported, resyncPush } from "./push";
import { announce, prefs, useAnnouncement } from "./ui";

// Screens a fan opens later load on demand, so the first paint ships only the live view.
const loadScorecard = () => import("./components/Scorecard");
const loadChat = () => import("./components/Chat");
const loadRanks = () => import("./components/Ranks");
const loadAsk = () => import("./components/Ask");
const ScorecardPanel = lazy(() => loadScorecard().then((m) => ({ default: m.ScorecardPanel })));
const ChatPanel = lazy(() => loadChat().then((m) => ({ default: m.ChatPanel })));
const RanksPanel = lazy(() => loadRanks().then((m) => ({ default: m.RanksPanel })));
const AskPanel = lazy(() => loadAsk().then((m) => ({ default: m.AskPanel })));
const StatusPage = lazy(() => import("./components/StatusPage").then((m) => ({ default: m.StatusPage })));

/** Once the page is idle, fetch the other screens too: tabs then open at once, and the
 *  service worker keeps a copy, so the saved scorecard still opens offline. */
function warmScreens() {
  const warm = () => [loadScorecard, loadChat, loadRanks, loadAsk].forEach((load) => load().catch(() => undefined));
  const w = window as Window & { requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number };
  if (w.requestIdleCallback) w.requestIdleCallback(warm, { timeout: 4000 });
  else window.setTimeout(warm, 2500);
}

/** A screen that failed to load (offline before it was ever opened, or replaced by a
 *  new release) shows a reload button instead of blanking the app. */
class ScreenBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="empty" role="alert">
        <p>This screen couldn't load.</p>
        <button type="button" className="btn btn-secondary" style={{ marginTop: 12 }} onClick={() => location.reload()}>Reload</button>
      </div>
    );
  }
}

const screenSkeleton = (
  <div className="scroll"><div className="stack"><section className="module" aria-busy="true"><div className="sk sk-block" /></section></div></div>
);

type Tab = "live" | "card" | "chat" | "ranks" | "ask";
const PHONE_TABS: TabDef<Tab>[] = [
  { id: "live", label: "Live" },
  { id: "card", label: "Scorecard" },
  { id: "chat", label: "Chat" },
  { id: "ranks", label: "Leaderboard" },
  { id: "ask", label: "Ask" },
];
const MAIN_TABS = PHONE_TABS.slice(0, 2);
const RAIL_TABS = PHONE_TABS.slice(2);

function useWide() {
  const query = "(min-width: 1024px)";
  const [wide, setWide] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const m = matchMedia(query);
    const fn = () => setWide(m.matches);
    m.addEventListener("change", fn);
    return () => m.removeEventListener("change", fn);
  }, []);
  return wide;
}

function LiveRegion() {
  const a = useAnnouncement();
  // The key changes the node, so screen readers read repeats too.
  return <div className="sr-only" role="status" aria-live="polite" key={a.n}>{a.text}</div>;
}

export function App() {
  if (location.pathname === "/status") {
    return <ScreenBoundary><Suspense fallback={null}><StatusPage /></Suspense></ScreenBoundary>;
  }
  return <MatchCentre />;
}

function Screen({ id, view, store, wide }: { id: Tab; view: MatchView; store: MatchStore; wide: boolean }) {
  switch (id) {
    case "live": return <Feed view={view} store={store} withPrediction={!wide} />;
    case "card": return <ScorecardPanel view={view} />;
    case "chat": return <ChatPanel view={view} store={store} />;
    case "ranks": return <RanksPanel view={view} />;
    case "ask": return <AskPanel view={view} />;
  }
}

function Panel(props: { id: Tab; view: MatchView; store: MatchStore; wide: boolean }) {
  return (
    <ScreenBoundary key={props.id}>
      <Suspense fallback={screenSkeleton}><Screen {...props} /></Suspense>
    </ScreenBoundary>
  );
}

function MatchCentre() {
  const matchId = new URLSearchParams(location.search).get("match") || "demo";
  const store = getMatchStore(matchId);
  const view = useMatch(store);
  const wide = useWide();
  const fromHash = PHONE_TABS.find((t) => `#${t.id}` === location.hash)?.id;
  const [tab, setTab] = useState<Tab>(fromHash ?? "live");
  const [main, setMain] = useState<Tab>(fromHash === "card" ? "card" : "live");
  const [rail, setRail] = useState<Tab>(fromHash && RAIL_TABS.some((t) => t.id === fromHash) ? fromHash : "chat");

  useEffect(() => {
    history.replaceState(null, "", `${location.pathname}${location.search}${tab === "live" ? "" : `#${tab}`}`);
  }, [tab]);

  useEffect(warmScreens, []);

  useEffect(() => {
    store.onBall((b) => {
      const p = prefs.get();
      if (!p.paused && p.announce !== "off") {
        if (p.announce === "every") announce(spoken(b));
        else if (b.wicket) announce(`Wicket. ${spoken(b)}`);
        else if (b.overEnded) announce(`End of over ${b.over + 1}: ${b.overRuns} runs. ${b.score.battingTeam} ${b.score.runs} for ${b.score.wickets}.`);
      }
      // With Web Push the server sends wicket alerts; this is for browsers without it.
      if (p.alerts && !pushSupported() && b.wicket && document.hidden && typeof Notification !== "undefined"
        && Notification.permission === "granted") {
        const title = `Wicket: ${surname(b.wicket.playerOut)} ${dismissal(b)}`;
        const body = `${b.score.battingTeam} ${b.score.runs}/${b.score.wickets} (${b.score.overs} ov)`;
        navigator.serviceWorker?.ready
          .then((reg) => reg.showNotification(title, { body, tag: `wicket-${b.seq}`, icon: "/icon-192.png", badge: "/icon-192.png" }))
          .catch(() => new Notification(title, { body }));
      }
    });
  }, [store]);

  // Alerts on: tell the server about this device again (it may have restarted).
  useEffect(() => {
    if (prefs.get().alerts && authStore.get()) resyncPush(matchId).catch(() => undefined);
  }, [matchId]);

  // Unread chat: messages newer than the newest one shown while chat was open.
  const chatOpen = wide ? rail === "chat" : tab === "chat";
  const newestChat = view.chat.length ? view.chat[view.chat.length - 1].id : 0;
  const [seenChat, setSeenChat] = useState(0);
  useEffect(() => {
    if (chatOpen || !seenChat) setSeenChat(newestChat);
  }, [chatOpen, newestChat]);
  const unread = chatOpen ? 0 : view.chat.filter((m) => m.id > seenChat).length;
  const withBadge = (tabs: TabDef<Tab>[]) =>
    tabs.map((t) => (t.id === "chat" && unread ? { ...t, badge: unread > 99 ? "99+" : String(unread) } : t));

  return (
    <div className="app">
      <a className="skip" href="#main">Skip to content</a>
      <ScoreBug view={view} matchId={matchId} />
      {wide ? (
        <main id="main" className="desk">
          <section className="col col-main" aria-label="Match">
            <Tabs tabs={MAIN_TABS} value={main} onChange={setMain} label="Match views" idBase="main" />
            <div className="col-body" {...tabPanelProps("main", main)}>
              <Panel id={main} view={view} store={store} wide />
            </div>
          </section>
          <aside className="col col-rail" aria-label="Fans">
            <div className="rail-pred"><PredictionCard view={view} /></div>
            <div className="rail-panel">
              <Tabs tabs={withBadge(RAIL_TABS)} value={rail} onChange={setRail} label="Fan panels" idBase="rail" />
              <div className="col-body" {...tabPanelProps("rail", rail)}>
                <Panel id={rail} view={view} store={store} wide />
              </div>
            </div>
          </aside>
        </main>
      ) : (
        <>
          <nav className="phone-tabs" aria-label="Sections">
            <Tabs tabs={withBadge(PHONE_TABS)} value={tab} onChange={setTab} label="Match screens" idBase="phone" variant="dark" />
          </nav>
          <main id="main" className="screen">
            <div className="screen" {...tabPanelProps("phone", tab)}>
              <Panel id={tab} view={view} store={store} wide={false} />
            </div>
          </main>
        </>
      )}
      <SignInSheet />
      <LiveRegion />
    </div>
  );
}
