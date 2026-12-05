import React, { useEffect, useRef, useState } from 'react';
import { Capacitor } from '@capacitor/core';
import { useI18n } from './i18n.jsx';
import { isNative } from './native.js';

// "Continue with Google" (owner, 2026-12-05). Website: Google Identity Services draws Google's own button and gives us an ID token, which
// we send to the backend (backend/google_login.py checks it with Google). Nothing Google says about the user is trusted on this side.
// Phone app: Google blocks its sign-in page inside an app's web view, so the app uses the native plugin @capgo/capacitor-social-login
// (Android: Credential Manager with the WEB client ID; iPhone: Google Sign-In with the iOS client ID). App builds made before the plugin was
// added do not have it: the button is simply not shown there (safe for over-the-air updates).
const SCRIPT = 'https://accounts.google.com/gsi/client';
let loading = null;

function loadScript(hl) {
  if (window.google?.accounts?.id) return Promise.resolve();
  if (!loading) {
    loading = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = `${SCRIPT}?hl=${hl}`; s.async = true; s.defer = true;   // the button's language (Google's own text)
      s.onload = () => resolve();
      s.onerror = () => { loading = null; reject(new Error('google script')); };
      document.head.appendChild(s);
    });
  }
  return loading;
}

let current = null;   // initialize() is global: the newest button's handler gets the token

// ---- phone app ----
const nativeOk = () => isNative && Capacitor.isPluginAvailable('SocialLogin');
let nativeInit = null;
async function nativeToken(webClientId, iosClientId) {
  const { SocialLogin } = await import('@capgo/capacitor-social-login');
  if (!nativeInit) {
    nativeInit = SocialLogin.initialize({ google: Capacitor.getPlatform() === 'ios'
      ? { iOSClientId: iosClientId, iOSServerClientId: webClientId, mode: 'online' }
      : { webClientId, mode: 'online' } }).catch((e) => { nativeInit = null; throw e; });
  }
  await nativeInit;
  // email + profile are included by default; on Android passing ANY scopes is rejected on a stock BridgeActivity (plugin README)
  const res = await SocialLogin.login({ provider: 'google', options: Capacitor.getPlatform() === 'ios' ? { scopes: ['email', 'profile'] } : {} });
  return res?.result?.idToken || null;   // tokens are nested under result
}
// Will a button show here? (the login page hides its "or" line otherwise)
export const googleAvailable = (clientId, iosClientId) => !!clientId && (!isNative || (nativeOk() && (Capacitor.getPlatform() !== 'ios' || !!iosClientId)));
const cancelled = (e) => /cancel/i.test(String(e?.message || e?.code || e || ''));

function GoogleLogo() {
  return (
    <svg viewBox="0 0 48 48" className="h-5 w-5" aria-hidden="true">
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.9 1.2 8 3.1l5.7-5.7C34.1 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.9 1.2 8 3.1l5.7-5.7C34.1 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-7.9l-6.5 5C9.5 39.6 16.2 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
    </svg>
  );
}

export default function GoogleButton({ clientId, iosClientId = null, onToken, onError, text = 'continue_with', className = '' }) {
  const { lang, tr } = useI18n();
  const box = useRef(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  current = onToken;
  const nativeReady = isNative && googleAvailable(clientId, iosClientId);
  useEffect(() => {
    if (!clientId || isNative) return undefined;
    let alive = true;
    loadScript(lang === 'my' ? 'my' : 'en').then(() => {
      if (!alive || !box.current) return;
      window.google.accounts.id.initialize({ client_id: clientId, callback: (r) => r?.credential && current?.(r.credential), ux_mode: 'popup',
        auto_select: false, cancel_on_tap_outside: true });
      box.current.innerHTML = '';
      window.google.accounts.id.renderButton(box.current, { theme: 'outline', size: 'large', shape: 'pill', text, logo_alignment: 'center',
        width: Math.min(400, Math.max(200, box.current.offsetWidth || 300)), locale: lang === 'my' ? 'my' : 'en_US' });
    }).catch(() => alive && setFailed(true));
    return () => { alive = false; };
  }, [clientId, text, lang]);
  if (isNative) {
    if (!nativeReady) return null;
    const press = async () => {   // called with no arguments (never forward the tap event)
      setBusy(true);
      try {
        const tok = await nativeToken(clientId, iosClientId);
        if (tok) await onToken(tok);
        else onError?.(tr('Google sign-in did not work. Please try again.'));
      } catch (e) {
        if (!cancelled(e)) onError?.(tr('Google sign-in did not work. Please try again.'));
      } finally {
        setBusy(false);
      }
    };
    return (
      <button type="button" onClick={() => press()} disabled={busy} data-testid="google-button" aria-label={tr('Continue with Google')}
        className={`flex min-h-[44px] w-full items-center justify-center gap-2 rounded-full border border-slate-300 bg-white px-4 text-sm font-medium text-[#1f1f1f] disabled:opacity-60 ${className}`}>
        {busy ? <span className="h-5 w-5 animate-spin rounded-full border-2 border-violet-400 border-t-transparent" /> : <GoogleLogo />}
        {tr(text === 'signup_with' ? 'Sign up with Google' : 'Continue with Google')}
      </button>
    );
  }
  if (!clientId || failed) return null;
  return <div ref={box} className={`flex min-h-[44px] w-full justify-center ${className}`} data-testid="google-button" />;
}
