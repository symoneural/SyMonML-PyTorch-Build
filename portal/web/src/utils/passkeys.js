import { reqJson } from "./api.js";

export function isPasskeySupported() {
  return (
    typeof window !== "undefined" &&
    typeof window.PublicKeyCredential !== "undefined" &&
    typeof navigator !== "undefined" &&
    Boolean(navigator.credentials && typeof navigator.credentials.get === "function")
  );
}

export function defaultPasskeyLabel() {
  if (typeof navigator === "undefined") return "Passkey";
  const ua = navigator.userAgent || "";
  if (/iPhone/i.test(ua)) return "iPhone Passkey";
  if (/iPad/i.test(ua)) return "iPad Passkey";
  if (/Macintosh|Mac OS X/i.test(ua)) return "Mac Passkey";
  if (/Android/i.test(ua)) return "Android Passkey";
  if (/Windows/i.test(ua)) return "Windows Hello Passkey";
  return "Device Passkey";
}

export function b64uToBytes(b64u) {
  const clean = String(b64u || "").replace(/-/g, "+").replace(/_/g, "/");
  const pad = "=".repeat((4 - (clean.length % 4)) % 4);
  const bin = window.atob(clean + pad);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) {
    bytes[i] = bin.charCodeAt(i);
  }
  return bytes;
}

export function bytesToB64u(buf) {
  const bytes = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 1) {
    bin += String.fromCharCode(bytes[i]);
  }
  return window.btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

/**
 * Perform a W3C WebAuthn Passkey sign-in ceremony (1-tap discoverable or email-scoped).
 * Stores zero passwords — authenticates with device public-key cryptography.
 */
export async function signInWithPasskey({ email = "" } = {}) {
  if (!isPasskeySupported()) {
    throw new Error("Passkeys are not supported in this browser.");
  }
  const optRes = await reqJson("/api/auth/passkeys/login/options", {
    method: "POST",
    body: JSON.stringify({ email: (email || "").trim() }),
  });
  const opts = optRes?.options;
  if (!opts || !opts.challenge) {
    throw new Error("Server did not return passkey sign-in options.");
  }

  const publicKey = {
    challenge: b64uToBytes(opts.challenge),
    rpId: opts.rpId,
    timeout: opts.timeout || 120000,
    userVerification: opts.userVerification || "preferred",
    allowCredentials: Array.isArray(opts.allowCredentials)
      ? opts.allowCredentials.map((c) => ({
          type: c.type || "public-key",
          id: b64uToBytes(c.id),
          ...(Array.isArray(c.transports) && c.transports.length ? { transports: c.transports } : {}),
        }))
      : [],
  };

  let assertion;
  try {
    assertion = await navigator.credentials.get({ publicKey });
  } catch (err) {
    if (err && err.name === "NotAllowedError") {
      throw new Error("Passkey sign-in cancelled or no passkey found on this device.");
    }
    throw new Error(err?.message || "Passkey sign-in failed.");
  }
  if (!assertion || !assertion.response) {
    throw new Error("No passkey assertion returned.");
  }

  const payload = {
    id: assertion.id,
    rawId: bytesToB64u(assertion.rawId),
    type: assertion.type || "public-key",
    response: {
      clientDataJSON: bytesToB64u(assertion.response.clientDataJSON),
      authenticatorData: bytesToB64u(assertion.response.authenticatorData),
      signature: bytesToB64u(assertion.response.signature),
      userHandle: assertion.response.userHandle ? bytesToB64u(assertion.response.userHandle) : "",
    },
  };

  return reqJson("/api/auth/passkeys/login/verify", {
    method: "POST",
    body: JSON.stringify({ credential: payload }),
  });
}

/**
 * Perform a W3C WebAuthn Passkey registration ceremony (add passkey to signed-in account OR
 * create a brand-new passwordless account with `password_hash = NULL`).
 */
export async function registerPasskey({ email = "", label = "" } = {}) {
  if (!isPasskeySupported()) {
    throw new Error("Passkeys are not supported in this browser.");
  }
  const optRes = await reqJson("/api/auth/passkeys/register/options", {
    method: "POST",
    body: JSON.stringify({ email: (email || "").trim() }),
  });
  const opts = optRes?.options;
  if (!opts || !opts.challenge || !opts.user) {
    throw new Error("Server did not return passkey registration options.");
  }

  const publicKey = {
    challenge: b64uToBytes(opts.challenge),
    rp: opts.rp,
    user: {
      id: b64uToBytes(opts.user.id),
      name: opts.user.name,
      displayName: opts.user.displayName || opts.user.name,
    },
    pubKeyCredParams: opts.pubKeyCredParams || [
      { type: "public-key", alg: -7 },
      { type: "public-key", alg: -257 },
    ],
    timeout: opts.timeout || 120000,
    attestation: opts.attestation || "none",
    authenticatorSelection: opts.authenticatorSelection || {
      residentKey: "preferred",
      userVerification: "preferred",
    },
    excludeCredentials: Array.isArray(opts.excludeCredentials)
      ? opts.excludeCredentials.map((c) => ({
          type: c.type || "public-key",
          id: b64uToBytes(c.id),
          ...(Array.isArray(c.transports) && c.transports.length ? { transports: c.transports } : {}),
        }))
      : [],
  };

  let credential;
  try {
    credential = await navigator.credentials.create({ publicKey });
  } catch (err) {
    if (err && err.name === "NotAllowedError") {
      throw new Error("Passkey setup cancelled on this device.");
    }
    if (err && err.name === "InvalidStateError") {
      throw new Error("This device already has a passkey registered for this account.");
    }
    throw new Error(err?.message || "Passkey registration failed.");
  }
  if (!credential || !credential.response) {
    throw new Error("No passkey credential returned.");
  }

  const transports =
    typeof credential.response.getTransports === "function"
      ? credential.response.getTransports()
      : [];

  const payload = {
    id: credential.id,
    rawId: bytesToB64u(credential.rawId),
    type: credential.type || "public-key",
    response: {
      clientDataJSON: bytesToB64u(credential.response.clientDataJSON),
      attestationObject: bytesToB64u(credential.response.attestationObject),
      transports,
    },
  };

  return reqJson("/api/auth/passkeys/register/verify", {
    method: "POST",
    body: JSON.stringify({
      credential: payload,
      label: (label || "").trim() || defaultPasskeyLabel(),
    }),
  });
}
