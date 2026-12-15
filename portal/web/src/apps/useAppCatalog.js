import { useCallback, useEffect, useRef, useState } from "react";
import { navigateTo } from "../nav/destinations.js";
import { reqJson } from "../utils/api.js";

const APP_ID_RE = /^[a-z][a-z0-9-]{0,47}$/;

function buildSignInUrl(expired = false) {
  const path = window.location.pathname || "/apps/";
  const search = window.location.search || "";
  const safeNext = path.startsWith("/apps") ? `${path}${search}` : "/apps/";
  const reason = expired ? "&reason=expired" : "";
  return `/symonchat/?auth=signin&next=${encodeURIComponent(safeNext)}${reason}`;
}

export function useAppCatalog({ deepLinkAppId = "", search = "" } = {}) {
  const [data, setData] = useState(null);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const active = useRef(null);
  const launching = useRef(false);
  const hadSession = useRef(false);
  const autoAttempted = useRef("");

  const queryOpen = new URLSearchParams(search || "").get("open") || "";
  const rawDeepLink = deepLinkAppId || queryOpen;
  const requestedAppId = APP_ID_RE.test(rawDeepLink) ? rawDeepLink : "";

  const redirectToSignIn = useCallback(() => {
    setData(null);
    window.location.replace(buildSignInUrl(hadSession.current));
  }, []);

  const refresh = useCallback(async (message = "") => {
    active.current?.abort();
    const request = new AbortController();
    active.current = request;
    setError(message);
    try {
      const catalog = await reqJson("/api/apps/catalog", { cache: "no-store", signal: request.signal });
      if (request.signal.aborted) return;
      if (catalog.schema !== "symon.apps.v1" || !Array.isArray(catalog.apps)) throw new Error();
      hadSession.current = true;
      setData(catalog);
    } catch (err) {
      if (request.signal.aborted) return;
      if (err.status === 401) return redirectToSignIn();
      setData(null);
      setError("Your apps could not be loaded. Check the connection and try again.");
    }
  }, [redirectToSignIn]);

  const launch = useCallback(async (app) => {
    if (launching.current || !APP_ID_RE.test(app.id)) return;
    if (app.readiness === "unavailable") {
      setError(`${app.name} is temporarily unavailable. Try refreshing shortly.`);
      return;
    }
    launching.current = true;
    setPending(app.id);
    setError("");
    const request = new AbortController();
    active.current?.abort();
    active.current = request;
    try {
      const result = await reqJson("/api/apps/" + app.id + "/launch", {
        method: "POST", cache: "no-store", signal: request.signal,
      });
      if (request.signal.aborted) return;
      const expected = app.path || (app.kind === "hosted" ? "/run/" + app.id + "/" : "/" + app.id + "/");
      if (result.url !== expected) throw new Error();
      window.location.assign(expected);
    } catch (err) {
      if (request.signal.aborted) return;
      if (err.status === 401) return redirectToSignIn();
      launching.current = false;
      setPending("");
      refresh(err.status === 404 ? "This app is no longer assigned to your account." : "Could not open this app. Try again.");
    }
  }, [redirectToSignIn, refresh]);

  useEffect(() => {
    refresh();
    const resume = () => {
      if (document.hidden) {
        active.current?.abort();
        setData(null);
      } else {
        launching.current = false;
        setPending("");
        refresh();
      }
    };
    const restored = (event) => { if (event.persisted) resume(); };
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("pageshow", restored);
    return () => {
      active.current?.abort();
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("pageshow", restored);
    };
  }, [refresh]);

  useEffect(() => {
    if (!requestedAppId || !data || autoAttempted.current === requestedAppId) return;
    autoAttempted.current = requestedAppId;
    const match = data.apps.find((a) => a.id === requestedAppId);
    if (!match) {
      setError("The requested app is unavailable or not assigned to your account.");
      return;
    }
    if (match.readiness === "unavailable") {
      setError(`${match.name} is temporarily unavailable. Try refreshing shortly.`);
      return;
    }
    launch(match);
  }, [requestedAppId, data, launch]);

  function clearDeepLink() {
    autoAttempted.current = "";
    setError("");
    navigateTo("/apps/", { spa: true, replace: true });
  }

  async function logout() {
    try {
      setData(null);
      await reqJson("/api/auth/logout", { method: "POST" });
      window.location.replace("/");
    } catch {
      setError("Sign out failed. Check your connection and try again.");
    }
  }
  return { data, error, refresh, launch, pending, logout, requestedAppId, clearDeepLink };
}
