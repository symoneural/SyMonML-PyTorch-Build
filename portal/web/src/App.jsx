import React, { Suspense, lazy, useEffect, useState } from "react";

import { NAV_EVENT, parseRoute } from "./nav/destinations.js";

const SymonChatPage = lazy(() => import("./pages/SymonChatPage.jsx"));
const AppPortalPage = lazy(() => import("./pages/AppPortalPage.jsx"));
const AdministrationPage = lazy(() => import("./pages/AdministrationPage.jsx"));
const GalleryPage = lazy(() => import("./pages/GalleryPage.jsx"));
const LandingPage = lazy(() => import("./pages/LandingPage.jsx"));
const LearnPage = lazy(() => import("./pages/LearnPage.jsx"));
const NotFoundPage = lazy(() => import("./pages/NotFoundPage.jsx"));
const PortalPage = lazy(() => import("./pages/PortalPage.jsx"));
const RavenCalcPage = lazy(() => import("./pages/RavenCalcPage.jsx"));
const SharedChatPage = lazy(() => import("./pages/SharedChatPage.jsx"));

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
      document.title =
        route.tab === "minio"
          ? "MinIO Checkpoints — Administration — SyMoNeuRaL"
          : "Administration — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (route.page === "portal") {
      document.title = route.isTrainingEntry
        ? "Training — Commercial Readiness — SyMoNeuRaL"
        : "Portal — Commercial Readiness — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (route.page === "symonchat" || (route.page === "landing" && route.view === "home")) {
      document.title = "SymonChat — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (route.page === "learn") {
      document.title = "Learn — Live Teaching — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (route.page === "gallery") {
      document.title = "Gallery — SyMoNeuRaL";
      document.body.className = "public-page";
    } else if (route.page === "ravencalc") {
      document.title = "RavenCalc — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (route.page === "share") {
      document.body.className = "chat-page"; // the page sets its own title from the shared chat
    } else if (route.page === "apps") {
      document.title = "Symon Portal — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (route.page === "not-found") {
      document.title = "404 Not Found — SyMoNeuRaL";
      document.body.className = "public-page";
    } else if (route.view === "stack") {
      document.title = "Architecture — SyMoNeuRaL";
      document.body.className = "public-page";
    } else if (route.view === "pricing") {
      document.title = "Pricing — SyMoNeuRaL";
      document.body.className = "public-page";
    } else if (route.view === "terms") {
      document.title = "Terms & Refunds — SyMoNeuRaL";
      document.body.className = "public-page";
    } else if (route.view === "privacy") {
      document.title = "Privacy & Tool Egress — SyMoNeuRaL";
      document.body.className = "public-page";
    } else {
      document.title = "SyMoNeuRaL — Sovereign Local Compute";
      document.body.className = "public-page";
    }
  }, [route.page, route.tab, route.view, route.isTrainingEntry]);

  let viewNode = null;
  if (route.page === "symonchat") {
    viewNode = <SymonChatPage />;
  } else if (route.page === "landing" && route.view === "home") {
    viewNode = <SymonChatPage homeMode />;
  } else if (route.page === "suggest") {
    viewNode = <SymonChatPage homeMode initialSuggest />;
  } else if (route.page === "share") {
    viewNode = <SharedChatPage shareId={route.shareId} />;
  } else if (route.page === "apps") {
    viewNode = <AppPortalPage deepLinkAppId={route.deepLinkAppId || ""} search={loc.search} />;
  } else if (route.page === "administration") {
    viewNode = <AdministrationPage activeTab={route.tab} search={loc.search} />;
  } else if (route.page === "portal") {
    viewNode = (
      <PortalPage
        activeTab={route.tab}
        modelId={route.modelId || ""}
        isTrainingEntry={Boolean(route.isTrainingEntry)}
      />
    );
  } else if (route.page === "learn") {
    viewNode = <LearnPage />;
  } else if (route.page === "gallery") {
    viewNode = <GalleryPage />;
  } else if (route.page === "ravencalc") {
    viewNode = <RavenCalcPage />;
  } else if (route.page === "not-found") {
    viewNode = <NotFoundPage path={route.path} />;
  } else {
    viewNode = <LandingPage view={route.view} />;
  }

  return (
    <Suspense fallback={<div className="public-page" style={{ minHeight: "100dvh", background: "#141413" }} />}>
      {viewNode}
    </Suspense>
  );
}
