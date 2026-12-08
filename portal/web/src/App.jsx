import React, { useEffect } from "react";
import AdministrationPage from "./pages/AdministrationPage.jsx";
import DesignPreviewPage from "./pages/DesignPreviewPage.jsx";
import LandingPage from "./pages/LandingPage.jsx";
import SymonChatPage from "./pages/SymonChatPage.jsx";

export default function App() {
  const path = window.location.pathname || "/";
  const isAdmin = path === "/administration" || path.startsWith("/administration/");
  const isChat = path === "/symonchat" || path.startsWith("/symonchat/");
  const isDesignPreview = path === "/design-preview" || path.startsWith("/design-preview/");

  useEffect(() => {
    if (isAdmin) {
      document.title = "Administration — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (isChat) {
      document.title = "SymonChat — SyMoNeuRaL";
      document.body.className = "chat-page";
    } else if (isDesignPreview) {
      document.title = "Design Preview — SyMoNeuRaL";
      document.body.className = "public-page";
    } else {
      document.title = "SyMoNeuRaL — Sovereign Native AI";
      document.body.className = "public-page";
    }
  }, [isAdmin, isChat, isDesignPreview]);

  if (isAdmin) return <AdministrationPage />;
  if (isChat) return <SymonChatPage />;
  if (isDesignPreview) return <DesignPreviewPage />;
  return <LandingPage />;
}
