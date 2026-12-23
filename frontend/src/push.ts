/**
 * Wicket alerts by Web Push: a notification on this device even when the app is closed.
 *
 * The browser subscribes at its own push service (Google, Mozilla, Apple or Microsoft)
 * with our server's public key, and we send the subscription to our server. On a
 * wicket the server encrypts an alert for this browser and the push service delivers
 * it; the service worker (public/sw.js) shows it.
 */
import { api } from "./api";

export const pushSupported = () =>
  typeof window !== "undefined" && "serviceWorker" in navigator && "PushManager" in window
  && typeof Notification !== "undefined";

/** iPhone and iPad give web apps push only once they are added to the Home Screen. */
export const needsHomeScreen = () =>
  /iPad|iPhone|iPod/.test(navigator.userAgent) && !("PushManager" in window);

/** The server sends its key as base64url; the browser wants the bytes. */
export function keyBytes(base64url: string): Uint8Array {
  const b64 = base64url.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (base64url.length % 4)) % 4);
  const raw = atob(b64);
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

function sameKey(sub: PushSubscription, publicKey: string): boolean {
  const had = sub.options.applicationServerKey;
  if (!had) return false;
  const a = new Uint8Array(had);
  const b = keyBytes(publicKey);
  return a.length === b.length && a.every((v, i) => v === b[i]);
}

export async function currentSubscription(): Promise<PushSubscription | null> {
  if (!pushSupported()) return null;
  const reg = await navigator.serviceWorker.getRegistration();
  return reg ? reg.pushManager.getSubscription() : null;
}

/** Turn alerts on: ask permission, subscribe at the browser's push service, tell our server. */
export async function enablePush(matchId: string): Promise<void> {
  if ((await Notification.requestPermission()) !== "granted") {
    throw new Error("Notifications are blocked for this site. Allow them in your browser's site settings.");
  }
  const { publicKey } = await api<{ publicKey: string }>("/api/push/key");
  const reg = await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  // A subscription made with an older server key would be refused by the push service.
  if (sub && !sameKey(sub, publicKey)) {
    await sub.unsubscribe();
    sub = null;
  }
  sub ??= await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) });
  await api("/api/push/subscribe", { method: "POST", json: { matchId, subscription: sub.toJSON() } });
}

/** Turn alerts off on this device. */
export async function disablePush(): Promise<void> {
  const sub = await currentSubscription();
  if (!sub) return;
  await api("/api/push/subscribe", { method: "DELETE", json: { endpoint: sub.endpoint } }).catch(() => undefined);
  await sub.unsubscribe();
}

/**
 * On start: if alerts are on, tell the server about this device again. The server may
 * have started over (the free demo forgets everything on a restart) or changed its key.
 * Never asks for permission here: that needs the fan's click.
 */
export async function resyncPush(matchId: string): Promise<void> {
  if (!pushSupported() || Notification.permission !== "granted") return;
  await enablePush(matchId);
}
