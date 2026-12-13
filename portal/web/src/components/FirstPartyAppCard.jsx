import React from "react";
import { getFirstPartyAppSpec } from "../apps/registry.js";

export default function FirstPartyAppCard({
  card,
  onAskSymon = null,
  onBalanceUpdate = null,
  onOpenArtifact = null,
  onRequireAuth = null,
  onRequireCredits = null,
  onCardUpdate = null,
}) {
  if (!card || !card.app_id) return null;
  const spec = getFirstPartyAppSpec(card.app_id);
  if (!spec || !spec.Component) return null;
  const AppComponent = spec.Component;
  return (
    <AppComponent
      card={card}
      standalone={false}
      onAskSymon={onAskSymon}
      onBalanceUpdate={onBalanceUpdate}
      onOpenArtifact={onOpenArtifact}
      onRequireAuth={onRequireAuth}
      onRequireCredits={onRequireCredits}
      onCardUpdate={onCardUpdate}
    />
  );
}
