import React, { useEffect, useState } from "react";
import AdministrationPage from "./pages/AdministrationPage.jsx";
import DesignPreviewPage from "./pages/DesignPreviewPage.jsx";
import LandingPage from "./pages/LandingPage.jsx";
import LearnPage from "./pages/LearnPage.jsx";
import NotFoundPage from "./pages/NotFoundPage.jsx";
import SymonChatPage from "./pages/SymonChatPage.jsx";
import { NAV_EVENT, parseRoute } from "./nav/destinations.js";

function readLocation() {
  return {
    pathname: window.location.pathname || "/",
    search: window.location.search || "",
  };
}

export default function App() {
  const [loc, setLoc] = useState(readLocation);

  useEffect(() => {
    const sync = () => setLoc(readLocation());
    window.addEventListener("popstate", sync);
    window.addEventListener(NAV_EVENT, sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener(NAV_EVENT, sync);
    };
  }, []);

  const route = parseRoute(loc.pathname);

  useEffect(() => {
    if (route.page === "administration") {
      document.title = route.tab === "minio" ? "MinIO Checkpoints — Administration — SyMoNeuRaL" : "Administration — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (route.page === "symonchat") {
      document.title = "SymonChat — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (route.page === "learn") {
      document.title = "Learn — Live Teaching — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (route.page === "design-preview") {
      document.title = "Design Preview — SyMoNeuRaL";
      document.body.className = "public-page";
    } else if (route.page === "not-found") {
      document.title = "404 Not Found — SyMoNeuRaL";
      document.body.className = "public-page";
    } else if (route.view === "stack") {
      document.title = "Architecture — SyMoNeuRaL";
      document.body.className = "public-page";
    } else if (route.view === "pricing") {
      document.title = "Pricing — SyMoNeuRaL";
      document.body.className = "public-page";
    } else {
      document.title = "SyMoNeuRaL — Sovereign Native AI";
      document.body.className = "public-page";
    }
  }, [route.page, route.tab, route.view]);

  if (route.page === "administration") {
    return <AdministrationPage activeTab={route.tab} search={loc.search} />;
  }
  if (route.page === "symonchat") {
    return <SymonChatPage />;
  }
  if (route.page === "learn") {
    return <LearnPage />;
  }
  if (route.page === "design-preview") {
    return <DesignPreviewPage />;
  }
  if (route.page === "not-found") {
    return <NotFoundPage path={route.path} />;
  }
  return <LandingPage view={route.view} />;
}
