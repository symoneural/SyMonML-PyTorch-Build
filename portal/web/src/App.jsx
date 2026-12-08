import React, { useEffect } from "react";
import DesignPreviewPage from "./pages/DesignPreviewPage.jsx";
import LandingPage from "./pages/LandingPage.jsx";
import SymonChatPage from "./pages/SymonChatPage.jsx";

export default function App() {
  const path = window.location.pathname || "/";
  const isChat = path === "/symonchat" || path.startsWith("/symonchat/");
  const isDesignPreview = path === "/design-preview" || path.startsWith("/design-preview/");

  useEffect(() => {
    if (isChat) {
      document.title = "SymonChat — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (isDesignPreview) {
      document.title = "Design Preview — SyMoNeuRaL";
      document.body.className = "public-page";
    } else {
      document.title = "SyMoNeuRaL — Sovereign Native AI";
      document.body.className = "public-page";
    }
  }, [isChat, isDesignPreview]);

  if (isChat) return <SymonChatPage />;
  if (isDesignPreview) return <DesignPreviewPage />;
  return <LandingPage />;
}
