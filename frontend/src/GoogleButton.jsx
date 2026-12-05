import React, { useEffect, useRef, useState } from 'react';
import { useI18n } from './i18n.jsx';
import { isNative } from './native.js';

// "Continue with Google" (owner, 2026-12-05). Website: Google Identity Services draws Google's own button and gives us an ID token, which
// we send to the backend (backend/google_login.py checks it with Google). Nothing Google says about the user is trusted on this side.
// Phone app: Google blocks its sign-in page inside an app's web view, so the app needs a native plugin + iOS / Android client IDs and a
// new store build: until then the button is not shown in the app (isNative).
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

export default function GoogleButton({ clientId, onToken, text = 'continue_with', className = '' }) {
  const { lang } = useI18n();
  const box = useRef(null);
  const [failed, setFailed] = useState(false);
  current = onToken;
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
  if (!clientId || isNative || failed) return null;
  return <div ref={box} className={`flex min-h-[44px] w-full justify-center ${className}`} data-testid="google-button" />;
}
