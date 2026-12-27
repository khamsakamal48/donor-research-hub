// Sign-in. Production: Microsoft 365 (Entra ID) through MSAL, the API validates the access token.
// Development (HUB_AUTH_MODE=dev): no sign-in; an X-Dev-User header picks the user and roles.
import { PublicClientApplication, InteractionRequiredAuthError, type AccountInfo } from "@azure/msal-browser";

export type HubConfig = { auth_mode: "entra" | "dev"; tenant_id: string; client_id: string; api_scope: string };

let cfg: HubConfig | null = null;
let msal: PublicClientApplication | null = null;
let account: AccountInfo | null = null;

const DEV_KEY = "hub.devUser";
export const DEV_USERS = [
  "researcher@iitb.local|Researcher|researcher",
  "fundraiser@iitb.local|Fundraiser|fundraiser",
  "head@iitb.local|Head of DR|head_dr",
  "ceo@iitb.local|Leadership (CEO, VP, vertical head)|viewer",
  "dev@iitb.local|Admin|admin,researcher,head_dr",
];

export function devUser(): string {
  try {
    const v = localStorage.getItem(DEV_KEY);
    // an entry saved under an older display name still picks the same person
    return DEV_USERS.find((u) => v && u.split("|")[0] === v.split("|")[0]) ?? DEV_USERS[0];
  } catch {
    return DEV_USERS[0];
  }
}

export function setDevUser(v: string) {
  try {
    localStorage.setItem(DEV_KEY, v);
  } catch {
    /* private mode: the default user is used */
  }
}

export function authMode() {
  return cfg?.auth_mode ?? "dev";
}

/** Load /api/config and, in Entra mode, make sure someone is signed in (redirects if not). */
export async function initAuth(): Promise<void> {
  cfg = await (await fetch("/api/config")).json();
  if (cfg!.auth_mode !== "entra") return;
  msal = new PublicClientApplication({
    auth: {
      clientId: cfg!.client_id,
      authority: `https://login.microsoftonline.com/${cfg!.tenant_id}`,
      redirectUri: window.location.origin + "/",
    },
    cache: { cacheLocation: "sessionStorage" },
  });
  await msal.initialize();
  const res = await msal.handleRedirectPromise();
  account = res?.account ?? msal.getAllAccounts()[0] ?? null;
  if (!account) {
    sessionStorage.setItem("hub.returnTo", window.location.pathname + window.location.search);
    await msal.loginRedirect({ scopes: [cfg!.api_scope] });
    return new Promise(() => {}); // the page is navigating away
  }
  msal.setActiveAccount(account);
  const back = sessionStorage.getItem("hub.returnTo");
  if (back) {
    sessionStorage.removeItem("hub.returnTo");
    window.history.replaceState(null, "", back);
  }
}

export async function authHeaders(): Promise<Record<string, string>> {
  if (!cfg || cfg.auth_mode !== "entra") return { "X-Dev-User": devUser() };
  try {
    const r = await msal!.acquireTokenSilent({ scopes: [cfg.api_scope], account: account! });
    return { Authorization: `Bearer ${r.accessToken}` };
  } catch (e) {
    if (e instanceof InteractionRequiredAuthError) {
      await msal!.acquireTokenRedirect({ scopes: [cfg.api_scope] });
    }
    throw e;
  }
}

export async function signOut() {
  if (msal) await msal.logoutRedirect();
}
