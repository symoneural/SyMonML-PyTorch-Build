import { useCallback, useEffect, useRef, useState } from "react";
import { reqJson } from "../utils/api.js";

const signIn = () => window.location.replace("/symonchat/?auth=signin&next=%2Fapps%2F");

export function useAppCatalog() {
  const [data, setData] = useState(null);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const active = useRef(null);
  const launching = useRef(false);

  const refresh = useCallback(async (message = "") => {
    active.current?.abort();
    const request = new AbortController();
    active.current = request;
    setError(message);
    try {
      const catalog = await reqJson("/api/apps/catalog", { cache: "no-store", signal: request.signal });
      if (request.signal.aborted) return;
      if (catalog.schema !== "symon.apps.v1" || !Array.isArray(catalog.apps)) throw new Error();
      setData(catalog);
    } catch (err) {
      if (request.signal.aborted) return;
      if (err.status === 401) return signIn();
      setData(null);
      setError("Your apps could not be loaded. Check the connection and try again.");
    }
  }, []);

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

  async function launch(app) {
    if (launching.current || !/^[a-z][a-z0-9-]{0,47}$/.test(app.id)) return;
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
      const expected = app.kind === "hosted" ? "/run/" + app.id + "/" : "/" + app.id + "/";
      if (result.url !== expected) throw new Error();
      window.location.assign(expected);
    } catch (err) {
      if (request.signal.aborted) return;
      if (err.status === 401) return signIn();
      launching.current = false;
      setPending("");
      refresh(err.status === 404 ? "This app is no longer assigned to your account." : "Could not open this app. Try again.");
    }
  }

  async function logout() {
    try {
      await reqJson("/api/auth/logout", { method: "POST" });
      window.location.replace("/");
    } catch {
      setError("Sign out failed. Check your connection and try again.");
    }
  }
  return { data, error, refresh, launch, pending, logout };
}
