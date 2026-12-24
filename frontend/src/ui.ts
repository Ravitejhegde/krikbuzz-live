/**
 * Small shared app state: sign-in, the sign-in sheet, the screen reader
 * announcer and the reading settings.
 */
import { useSyncExternalStore } from "react";
import { authStore } from "./api";
import type { User } from "./types";

function createStore<T>(initial: T) {
  let value = initial;
  const listeners = new Set<() => void>();
  return {
    get: () => value,
    set(next: T) {
      value = next;
      listeners.forEach((fn) => fn());
    },
    subscribe(fn: () => void) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
}

export function useAuth(): { token: string; user: User } | null {
  return useSyncExternalStore(authStore.subscribe, authStore.get);
}

// ---- the sign-in sheet: opened only when a fan first predicts, chats or asks ----
type SheetState = { open: boolean; reason: string };
export const sheet = createStore<SheetState>({ open: false, reason: "" });
let waiting: Array<(ok: boolean) => void> = [];

/** Resolves true once signed in (opening the sheet if needed), false if dismissed. */
export function requireSignIn(reason: string): Promise<boolean> {
  if (authStore.get()) return Promise.resolve(true);
  sheet.set({ open: true, reason });
  return new Promise((resolve) => waiting.push(resolve));
}
export function closeSheet(signedIn: boolean) {
  sheet.set({ open: false, reason: "" });
  const w = waiting;
  waiting = [];
  w.forEach((fn) => fn(signedIn));
}
export function useSheet() {
  return useSyncExternalStore(sheet.subscribe, sheet.get);
}

// ---- reading settings --------------------------------------------------------------
export type Announce = "key" | "every" | "off";
type Prefs = { announce: Announce; paused: boolean; alerts: boolean; largeText: boolean };
const PREFS_KEY = "krikbuzz.prefs";
const DEFAULTS: Prefs = { announce: "key", paused: false, alerts: false, largeText: false };
const loadPrefs = (): Prefs => {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(PREFS_KEY) || "{}") };
  } catch {
    return DEFAULTS;
  }
};

/** Larger text: every size is in rem, so one class on <html> makes all text an eighth bigger. */
function applyTextSize(large: boolean) {
  document.documentElement.classList.toggle("text-lg", large);
}

export const prefs = createStore<Prefs>(loadPrefs());
// Before the first paint, so the page does not jump when it is on.
applyTextSize(prefs.get().largeText);

export function setPrefs(patch: Partial<Prefs>) {
  const next = { ...prefs.get(), ...patch };
  prefs.set(next);
  if ("largeText" in patch) applyTextSize(next.largeText);
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify({ announce: next.announce, alerts: next.alerts, largeText: next.largeText }));
  } catch {
    /* ignore */
  }
}
export function usePrefs() {
  return useSyncExternalStore(prefs.subscribe, prefs.get);
}

// ---- screen reader announcements --------------------------------------------------
export const announcement = createStore<{ text: string; n: number }>({ text: "", n: 0 });
export function announce(text: string) {
  announcement.set({ text, n: announcement.get().n + 1 });
}
export function useAnnouncement() {
  return useSyncExternalStore(announcement.subscribe, announcement.get);
}
