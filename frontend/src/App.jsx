import React, { useEffect, useRef, useState } from 'react';
import { App as CapacitorApp } from '@capacitor/app';
import { Capacitor } from '@capacitor/core';
import { bgUploadAvailable, cancelBgUpload, cleanLongPartWhenDone, cleanLongParts, clearPendingBgUpload, initBgUploads, rememberLongPart, isNative, nativeDeviceId, pendingBgUpload, removeBgUploadFiles, saveToDevice, saveVideoToPhotos, startBgUpload, waitBgUpload, newUploadId } from './native.js';
import { followedJobToResume, forgetFollowedJob, rememberFollowedJob } from './followedJob.js';
import { initLiveActivity, laActive, laEnd, laFollowJob, laStart, laSync, laUpdate, stateFromProgress } from './liveActivity.js';
import { videoTitle } from './videoTitle.js';
import { edgeSwipe, runBack } from './backStack.js';
import { pullToRefresh, PULL_TRIGGER } from './pullRefresh.js';
import axios from 'axios';
import Editor from './Editor.jsx';
import Mascot from './Mascot.jsx';
import Splash from './Splash.jsx';
import VoiceLibrary from './VoiceLibrary.jsx';
import Select from './Select.jsx';
import { voiceLabel } from './voiceNames.js';
import PreviewStudio, { ASPECTS } from './PreviewStudio.jsx';
import CaptionStyleControls from './CaptionStyleControls.jsx';
import { DEFAULT_CAPTION_STYLE } from './captionFonts.js';
import Shell, { ReferralBox } from './Shell.jsx';
import ProfilePage from './ProfilePage.jsx';
import TrimPanel from './TrimPanel.jsx';
import UsageDashboard from './UsageDashboard.jsx';
import PlanEndNotice from './PlanEndNotice.jsx';
import HistoryPage from './HistoryPage.jsx';
import TopUpPage from './TopUpPage.jsx';
import PresetsPage from './PresetsPage.jsx';
import FaqPage from './FaqPage.jsx';
import DeleteAccountDialog from './DeleteAccountDialog.jsx';
import { dropPush, initPush } from './push.js';
import NotificationsPage from './NotificationsPage.jsx';
import { listenServiceWorker, refreshWebPush, takeOpenFromUrl, unreadCount } from './notifications.js';
import GoogleButton, { googleAvailable } from './GoogleButton.jsx';
import AppleButton, { useAppleReady } from './AppleButton.jsx';
import PresetPicker from './PresetPicker.jsx';
import PostBanner from './PostBanner.jsx';
import { LangSwitch, useI18n } from './i18n.jsx';
import { loadVideo, markUploaded, saveVideo } from './deviceStore.js';
import ReviewBox, { reviewSkipped } from './ReviewBox.jsx';
import BgMusicPicker from './BgMusicPicker.jsx';
import { usePlayClone, useVoiceClones } from './VoiceClonePanel.jsx';

const API_BASE = import.meta.env.VITE_API_BASE || 'http://localhost:8000';
const loadDeviceRender = () => import('./deviceRenderPlan.js');

// A download link that also works inside the phone app (where <a download> does nothing): there it saves the file and opens the share sheet.

// Password field with an eye button to show / hide what was typed (owner, 2026-12-03).
function PasswordField({ className, value, onChange, placeholder }) {
  const [show, setShow] = React.useState(false);
  const { tr } = useI18n();
  return (
    <div className="relative">
      <input className={`${className} pr-11`} type={show ? 'text' : 'password'} autoComplete="current-password" autoCapitalize="none" autoCorrect="off" spellCheck={false}
        placeholder={placeholder} value={value} onChange={onChange} required />
      <button type="button" onClick={() => setShow((v) => !v)} aria-label={tr(show ? 'Hide password' : 'Show password')} aria-pressed={show}
        className="absolute inset-y-0 right-0 flex w-11 items-center justify-center text-ink-faint hover:text-violet-600">
        <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" />{show && <path d="M3 3l18 18" />}
        </svg>
      </button>
    </div>
  );
}

function DownloadLink({ href, filename, className, children, video = false }) {
  const { tr } = useI18n();
  const [busy, setBusy] = React.useState(false);
  const [note, setNote] = React.useState('');
  const [prog, setProg] = React.useState(null);   // { got, total } while the file comes down (owner 2026-12-23: users tapped again and again)
  const onProgress = React.useCallback((got, total) => setProg({ got, total }), []);
  const onClick = async (e) => {
    if (!isNative) return;   // the website keeps the normal browser download
    e.preventDefault();
    if (busy) return;   // already downloading: a second tap does nothing
    setBusy(true); setNote(''); setProg({ got: 0, total: 0 });
    try {
      // a video goes straight into the Photos / Gallery; anything else (subtitles), or an app build without the plugin, uses the share sheet
      if (video && await saveVideoToPhotos(href, filename, onProgress)) { setNote(tr('Saved to your Photos.')); setTimeout(() => setNote(''), 4000); }
      else await saveToDevice(href, filename, undefined, onProgress);
    } catch (err) { console.warn('save failed', err); window.alert(tr('Could not save the file. Please try again.')); } finally { setBusy(false); setProg(null); }
  };
  const pct = prog && prog.total > 0 ? Math.min(100, Math.floor((prog.got / prog.total) * 100)) : null;
  const done = prog && prog.total > 0 && prog.got >= prog.total;
  const label = !busy ? (note || children)
    : done ? tr('Saving…')
    : pct !== null ? `${tr('Downloading…')} ${pct}%`
    : prog && prog.got > 0 ? `${tr('Downloading…')} ${(prog.got / 1048576).toFixed(1)} MB`
    : tr('Starting download…');
  return (
    <a href={href} download={isNative ? undefined : ''} onClick={onClick} aria-busy={busy}
      className={`${className} relative overflow-hidden ${busy ? 'pointer-events-none' : ''}`}>
      {busy && <span aria-hidden="true" className={`absolute inset-y-0 left-0 bg-white/30 transition-[width] duration-300 ${pct === null ? 'animate-pulse' : ''}`}
        style={{ width: pct !== null ? `${pct}%` : '100%' }} />}
      <span className="relative inline-flex items-center gap-2">
        {busy && <span aria-hidden="true" className="h-4 w-4 rounded-full border-2 border-current border-t-transparent animate-spin" />}
        {label}
      </span>
    </a>
  );
}


// A random id this browser keeps, so the owner's "one device per login" rule can tell devices apart.
const deviceId = () => {
  try {
    let id = localStorage.getItem('device_id');
    if (!id) { id = (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`).replace(/[^A-Za-z0-9_-]/g, ''); localStorage.setItem('device_id', id); }
    return id;
  } catch { return 'unknown'; }
};

// Glossy "3D" icons for the two modes (inline SVG, gradients + highlights + soft shadow)
function RecapIcon() {   // clapperboard
  return (
    <svg viewBox="0 0 64 64" className="h-16 w-16 drop-shadow-[0_6px_6px_rgba(0,0,0,0.45)]" aria-hidden="true">
      <defs>
        <linearGradient id="rc-body" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#7c8aa5" /><stop offset="1" stopColor="#2b3447" /></linearGradient>
        <linearGradient id="rc-top" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#f0abfc" /><stop offset="1" stopColor="#7e22ce" /></linearGradient>
        <linearGradient id="rc-play" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#ffffff" /><stop offset="1" stopColor="#d8b4fe" /></linearGradient>
      </defs>
      <rect x="6" y="26" width="52" height="30" rx="5" fill="url(#rc-body)" />
      <rect x="6" y="26" width="52" height="5" rx="2" fill="#ffffff" opacity="0.18" />
      <path d="M6 12 L58 5 L60 17 L8 24 Z" fill="url(#rc-top)" />
      <path d="M16 10.7 L24 9.6 L18 22.4 L10 23.4 Z M32 8.5 L40 7.4 L34 20.2 L26 21.3 Z M48 6.3 L56 5.2 L50 18 L42 19.1 Z" fill="#1e1b4b" opacity="0.55" />
      <path d="M6 24 L58 17 L58 24 L6 28 Z" fill="#4c1d95" />
      <path d="M26 33 L26 51 L42 42 Z" fill="url(#rc-play)" />
      <path d="M26 33 L34 37.5 L26 42 Z" fill="#fff" opacity="0.5" />
    </svg>
  );
}
function MovieIcon() {   // film reel on a base
  return (
    <svg viewBox="0 0 64 64" className="h-16 w-16 drop-shadow-[0_6px_6px_rgba(0,0,0,0.45)]" aria-hidden="true">
      <defs>
        <radialGradient id="mv-disc" cx="0.35" cy="0.3" r="0.9"><stop offset="0" stopColor="#fde68a" /><stop offset="0.55" stopColor="#f59e0b" /><stop offset="1" stopColor="#b45309" /></radialGradient>
        <radialGradient id="mv-hole" cx="0.4" cy="0.35" r="0.8"><stop offset="0" stopColor="#475569" /><stop offset="1" stopColor="#0f172a" /></radialGradient>
        <linearGradient id="mv-base" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#64748b" /><stop offset="1" stopColor="#1e293b" /></linearGradient>
      </defs>
      <ellipse cx="32" cy="58" rx="20" ry="3.5" fill="#000" opacity="0.35" />
      <rect x="18" y="50" width="28" height="8" rx="4" fill="url(#mv-base)" />
      <circle cx="32" cy="29" r="24" fill="url(#mv-disc)" />
      <ellipse cx="25" cy="15" rx="12" ry="6" fill="#fff" opacity="0.35" transform="rotate(-25 25 15)" />
      {[[32, 14], [46, 29], [32, 44], [18, 29]].map(([x, y]) => <circle key={`${x}-${y}`} cx={x} cy={y} r="6.2" fill="url(#mv-hole)" />)}
      <circle cx="32" cy="29" r="5" fill="#7c2d12" /><circle cx="32" cy="29" r="2.2" fill="#fde68a" />
      <circle cx="32" cy="29" r="24" fill="none" stroke="#fff" strokeOpacity="0.25" strokeWidth="1.2" />
    </svg>
  );
}

function StoryIcon() {   // open story book
  return (
    <svg viewBox="0 0 64 64" className="h-16 w-16 drop-shadow-[0_6px_6px_rgba(0,0,0,0.45)]" aria-hidden="true">
      <defs>
        <linearGradient id="st-l" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#c4b5fd" /><stop offset="1" stopColor="#6d28d9" /></linearGradient>
        <linearGradient id="st-r" x1="1" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#fbcfe8" /><stop offset="1" stopColor="#db2777" /></linearGradient>
        <linearGradient id="st-p" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#ffffff" /><stop offset="1" stopColor="#ede9fe" /></linearGradient>
      </defs>
      <ellipse cx="32" cy="57" rx="22" ry="3.5" fill="#000" opacity="0.3" />
      <path d="M6 14 Q19 9 32 15 L32 53 Q19 47 6 52 Z" fill="url(#st-l)" />
      <path d="M58 14 Q45 9 32 15 L32 53 Q45 47 58 52 Z" fill="url(#st-r)" />
      <path d="M10 16 Q20 12 30 17 L30 49 Q20 44 10 48 Z" fill="url(#st-p)" />
      <path d="M54 16 Q44 12 34 17 L34 49 Q44 44 54 48 Z" fill="url(#st-p)" />
      <path d="M14 23 Q20 21 26 24 M14 29 Q20 27 26 30 M14 35 Q20 33 26 36" stroke="#a78bfa" strokeWidth="2" fill="none" strokeLinecap="round" />
      <path d="M40 24 L40 38 L50 31 Z" fill="#db2777" opacity="0.85" />
      <path d="M44 6 L46 11 L51 12 L46 14 L44 19 L42 14 L37 12 L42 11 Z" fill="#fde68a" />
    </svg>
  );
}

const STEP_NAMES = ['Video', 'Look', 'Voice', 'Finish'];   // phone steps of the Create form

function AuthScreen({ onAuth, notice }) {
  const { tr, trs } = useI18n();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [referral, setReferral] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [signup, setSignup] = useState(false);   // "Create account": a Free-plan account on the user's own Gemini key
  const [canSignup, setCanSignup] = useState(false);
  const [password2, setPassword2] = useState('');
  const [googleId, setGoogleId] = useState(null);
  const [appleOn, setAppleOn] = useState(false);   // Sign in with Apple (iPhone app, backend/apple_login.py)
  const [appleWeb, setAppleWeb] = useState(null);   // the website's Apple Services ID (none = no website button)
  const appleReady = useAppleReady(appleOn, appleWeb);
  const [googleIos, setGoogleIos] = useState(null);   // the iOS client ID (the iPhone app signs in with it)   // the Web client ID: no ID = no Google button (backend/google_login.py)
  useEffect(() => { axios.get(`${API_BASE}/api/auth/options`).then((r) => { setCanSignup(!!r.data.free_signup); setGoogleId(r.data.google_client_id || null); setGoogleIos(r.data.google_ios_client_id || null); setAppleOn(!!r.data.apple_signin); setAppleWeb(r.data.apple_web_client_id || null); }).catch(() => {}); }, []);
  const social = (path) => async (idToken) => {
    setBusy(true); setError('');
    try {
      const device = (await nativeDeviceId()) || deviceId();
      const { data } = await axios.post(`${API_BASE}/api/auth/${path}`, { id_token: idToken, device_id: device, referral_code: referral.trim() || null });
      onAuth(data);
    } catch (err) {
      setError(trs(err.response?.data?.detail) || tr('Could not reach the server.'));
    } finally {
      setBusy(false);
    }
  };

  const submit = async (e) => {
    e.preventDefault();
    if (signup && password !== password2) { setError(tr('The two passwords are not the same.')); return; }
    setBusy(true);
    setError('');
    try {
      const device = (await nativeDeviceId()) || deviceId();
      const { data } = signup
        ? await axios.post(`${API_BASE}/api/auth/signup`, { username: username.trim(), password, device_id: device, referral_code: referral.trim() || null })
        : await axios.post(`${API_BASE}/api/auth/login`, { email: username.trim(), password, device_id: device, referral_code: referral.trim() || null });
      onAuth(data);
    } catch (err) {
      setError(trs(err.response?.data?.detail) || tr('Could not reach the server.'));
    } finally {
      setBusy(false);
    }
  };

  const input = 'w-full rounded-2xl bg-page border border-violet-100 px-4 py-3 text-sm text-ink placeholder:text-ink-faint outline-none transition-shadow focus:border-violet-400 focus:shadow-[0_0_0_4px_rgba(139,92,246,0.15)]';
  return (
    <div className="relative min-h-screen overflow-hidden text-ink p-6 pt-[max(1.5rem,var(--safe-top))] pb-[max(1.5rem,var(--safe-bottom))] font-sans flex items-center justify-center">
      {/* soft clouds drifting behind the card */}
      <div aria-hidden="true" className="pointer-events-none absolute -top-24 -left-20 h-72 w-72 rounded-full bg-lavender/50 blur-3xl animate-drift" />
      <div aria-hidden="true" className="pointer-events-none absolute -bottom-24 -right-16 h-80 w-80 rounded-full bg-blush/50 blur-3xl animate-drift [animation-delay:-4s]" />
      <div aria-hidden="true" className="pointer-events-none absolute top-1/4 right-1/4 h-40 w-40 rounded-full bg-popcorn/40 blur-3xl animate-drift [animation-delay:-2s]" />
      <div className="absolute right-4 top-[max(1rem,calc(var(--safe-top)+0.5rem))]"><LangSwitch /></div>
      <form onSubmit={submit} className="relative w-full max-w-sm rounded-[2rem] bg-white/90 backdrop-blur border border-white p-7 pt-16 shadow-card space-y-4 animate-rise">
        <div className="absolute -top-14 left-1/2 -translate-x-1/2 rounded-full bg-white p-2 shadow-card"><Mascot className="h-24 w-24" /></div>
        <div className="text-center">
          <h1 className="text-3xl font-bold tracking-tight whitespace-nowrap"><span className="bg-gradient-to-r from-violet-600 to-pink-500 bg-clip-text text-transparent">Recat</span> <span className="text-amber-500">Studio</span></h1>
          <p className="mt-1 text-sm text-ink-soft">{tr('Burmese recaps, purr-fectly made.')}</p>
        </div>
        {notice && !error && <p className="rounded-2xl bg-amber-50 px-3 py-2 text-sm text-amber-700">{trs(notice)}</p>}
        <input className={input} type="text" autoComplete="username" autoCapitalize="none" spellCheck={false} placeholder={tr('Username')} value={username} onChange={(e) => setUsername(e.target.value)} required />
        <PasswordField className={input} placeholder={tr(signup ? 'Password (at least 8 characters)' : 'Password')} value={password} onChange={(e) => setPassword(e.target.value)} />
        {signup && <PasswordField className={input} placeholder={tr('Type the password again')} value={password2} onChange={(e) => setPassword2(e.target.value)} />}
        <input className={`${input} font-mono uppercase placeholder:font-sans placeholder:normal-case`} type="text" autoCapitalize="characters" spellCheck={false} maxLength={40}
          placeholder={tr('Referral code (optional)')} value={referral} onChange={(e) => setReferral(e.target.value)} />
        {error && <p className="rounded-2xl bg-rose-50 px-3 py-2 text-sm text-rose-600 animate-pop">{error}</p>}
        {(googleAvailable(googleId, googleIos) || appleReady) && (canSignup || !signup) && (
          <div className={`space-y-2.5 ${busy ? 'pointer-events-none opacity-50' : ''}`}>
            <AppleButton on={appleOn} webClientId={appleWeb} onToken={social('apple')} onError={setError} signup={signup} />
            <GoogleButton clientId={googleId} iosClientId={googleIos} onToken={social('google')} onError={setError} text={signup ? 'signup_with' : 'continue_with'} />
            <div className="mt-4 flex items-center gap-3 text-[11px] text-ink-faint" aria-hidden="true"><span className="h-px flex-1 bg-violet-100" />{tr('or')}<span className="h-px flex-1 bg-violet-100" /></div>
          </div>
        )}
        <button disabled={busy} className="btn-candy animate-shimmer w-full py-3 rounded-2xl font-semibold text-white shadow-pop hover:-translate-y-0.5 disabled:opacity-50">{busy ? '…' : tr(signup ? 'Create account' : 'Log in')}</button>
        <p className="text-center text-xs text-ink-faint">{tr(signup ? 'Remember your password: if you forget it, ask the admin for a new one.' : (canSignup ? 'Forgot your password? Ask the admin for a new one.' : 'Your username and password are given to you by the admin.'))}</p>
        {canSignup && (
          <button type="button" onClick={() => { setSignup(!signup); setError(''); setPassword2(''); }} data-testid="toggle-signup"
            className="w-full rounded-2xl border border-violet-200 bg-white py-2.5 text-sm font-semibold text-violet-600 hover:bg-violet-50">
            {signup ? tr('I already have an account: Log in') : tr('Create account')}
          </button>
        )}
      </form>
    </div>
  );
}

const STEPS = [
  { label: 'Uploading your video', from: -1, to: 0 },
  { label: 'Finding subtitles and scene cuts', from: 0, to: 10 },
  { label: 'Transcribing and translating to Burmese', from: 10, to: 30 },
  { label: 'Shortening long lines to fit their scenes', from: 30, to: 35 },
  { label: 'Generating the Burmese voice-over', from: 35, to: 62 },
  { label: 'Fitting each line to its scene', from: 62, to: 75 },
  { label: 'Rendering the final video', from: 75, to: 100 },
];
// With "Render on my device" the video is made in two parts (server, then this device). They are shown as ONE run:
// the server part fills the first 70% of the bar and the device part the rest, so nothing looks like it starts again.
const DEVICE_SHARE = 30;
const overallPct = (progress, deviceJob) => (!deviceJob ? progress.pct : progress.device ? Math.round(100 - DEVICE_SHARE + (progress.pct * DEVICE_SHARE) / 100) : Math.round((progress.pct * (100 - DEVICE_SHARE)) / 100));
const mmss = (t) => `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`;

// What is done, what is running now, what is left, so a long job never looks stuck.
function ProcessingPanel({ upload, progress, elapsed, subsOnly, deviceJob }) {
  const { tr, trs } = useI18n();
  const preparing = progress.prep != null;                  // cutting / shrinking on this device, before any upload
  const uploading = preparing || (upload !== null && upload < 100);
  const onDevice = !!progress.device;                       // the server part is finished, this device is drawing the picture
  const pct = uploading ? -1 : onDevice ? 100 : progress.pct;   // every server step stays ticked while the device works
  const steps = deviceJob ? [...STEPS.slice(0, -1), { ...STEPS[STEPS.length - 1], label: 'Preparing the sound' }] : STEPS;
  return (
    <div className="w-full max-w-xs mt-3 rounded-2xl border border-violet-100 bg-white/60 p-3 text-xs">
      <div className="flex justify-between text-ink-soft mb-2">
        <span>{tr('Working on your video')}</span>
        <span className="font-mono">{mmss(elapsed)}</span>
      </div>
      {!uploading && progress.eta != null && (
        <div className="mb-2 text-violet-600">
          {progress.over ? tr('Almost done: this one is taking a little longer than usual')
            : progress.eta < 60 ? tr('Less than a minute left')
              : tr('About {m} min left', { m: Math.ceil(progress.eta / 60) })}
        </div>
      )}
      <ol className="space-y-1.5">
        {steps.map((st, i) => (subsOnly && i >= 3 && i <= 5 ? null : (st && { st, i }))).filter(Boolean).map(({ st, i }) => {
          const done = i === 0 ? !uploading : pct >= st.to;
          const active = !done && (i === 0 ? uploading : pct >= st.from && pct < st.to);
          return (
            <li key={st.label} className="flex items-start gap-2">
              <span className={`mt-0.5 w-4 h-4 flex-shrink-0 rounded-full flex items-center justify-center text-[10px] ${
                done ? 'bg-emerald-500 text-white animate-pop' : active ? 'border-2 border-violet-400 border-t-transparent animate-spin' : 'border border-violet-300'
              }`}>{done ? '✓' : ''}</span>
              <span className={done ? 'text-ink-soft' : active ? 'text-ink' : 'text-ink-faint'}>
                {tr(i === 0 && preparing ? 'Getting your video ready' : st.label)}
                {active && <span className="block text-violet-600">{i === 0 ? (preparing ? trs(progress.stage) : `${upload}%`) : trs(progress.stage)}</span>}
              </span>
            </li>
          );
        })}
        {deviceJob && (
          <li className="flex items-start gap-2">
            <span className={`mt-0.5 w-4 h-4 flex-shrink-0 rounded-full ${onDevice ? 'border-2 border-violet-400 border-t-transparent animate-spin' : 'border border-violet-300'}`} />
            <span className={onDevice ? 'text-ink' : 'text-ink-faint'}>
              {tr('Drawing the picture on this device')}
              {onDevice ? <span className="block text-violet-600">{tr('Last step, on this device: {n}% · keep this screen open', { n: progress.pct })}</span>
                : <span className="block">{tr('The last step is done by this device, not the server.')}</span>}
            </span>
          </li>
        )}
      </ol>
      <p className="mt-2 text-[11px] text-ink-faint">{tr('Longer videos can take a few minutes. If you cancel after it has started, the credits are still used.')}</p>
    </div>
  );
}

const AZURE_STANDARD = [   // Standard voices when the server does not list them (older server): the two Azure voices
  { id: 'Kore', name: 'Moe Moe', name_my: 'မိုးမိုး', engine: 'azure', gender: 'female', sample_url: '/api/azure-samples/female.wav' },
  { id: 'Charon', name: 'Ko Ko', name_my: 'ကိုကို', engine: 'azure', gender: 'male', sample_url: '/api/azure-samples/male.wav' },
];

function AppSession({ notice, setNotice, onSessionEnd }) {
  const { tr, trs, lang } = useI18n();
  const [token, setToken] = useState(() => localStorage.getItem('token') || '');
  const [contactUrl, setContactUrl] = useState(null);   // "Contact admin" = our Telegram channel (admin Settings -> Contact link)
  useEffect(() => { axios.get(`${API_BASE}/api/auth/options`).then((r) => setContactUrl(r.data.contact_url || null)).catch(() => {}); }, []);
  const [view, setView] = useState('create');   // sidebar page: create | usage
  const [visitedPages, setVisitedPages] = useState({});
  const createPageRef = useRef(null);
  const presetsPageRef = useRef(null);
  useEffect(() => { setVisitedPages((pages) => pages[view] ? pages : { ...pages, [view]: true }); }, [view]);
  useEffect(() => {
    for (const [name, ref] of [['create', createPageRef], ['presets', presetsPageRef]]) {
      if (view !== name) ref.current?.querySelectorAll('video, audio').forEach((media) => { if (!media.paused) media.pause(); });
    }
  }, [view]);
  const [usageKey, setUsageKey] = useState(0);   // bumped when a job ends so the usage page reloads
  const [account, setAccount] = useState(null); // { email, daily_minutes, remaining_seconds }
  const [menuOpen, setMenuOpen] = useState(false);
  const [showDelete, setShowDelete] = useState(false);   // the "Delete my account" dialog
  if (token) axios.defaults.headers.common.Authorization = `Bearer ${token}`;

  const logout = (why) => {
    dropPush(API_BASE, localStorage.getItem('token'));   // this phone stops getting this user's notifications
    setNotice(typeof why === 'string' ? why : '');
    localStorage.removeItem('token');
    delete axios.defaults.headers.common.Authorization;
    onSessionEnd();
  };
  const [splash, setSplash] = useState(() => !!localStorage.getItem('token'));   // opening animation (~2 s) for a signed-in user, and after signing in
  const onAuth = (data) => {
    setSplash(true);
    localStorage.setItem('token', data.token);
    axios.defaults.headers.common.Authorization = `Bearer ${data.token}`;
    setNotice('');
    setToken(data.token);
    setAccount(data);
  };
  useEffect(() => { if (account?.email) { initPush(API_BASE); initLiveActivity(API_BASE); } }, [account?.email]);   // phone app: ask for notifications once, save this phone's token
  // Notifications page badge (owner 2026-12-12): new admin messages / gifts. Checked at login, on every page change, every 2 minutes and
  // when the app comes back to the front. The browser's push token is saved again for this user if it already allowed us.
  const [unread, setUnread] = useState(0);
  const refreshUnread = () => { if (localStorage.getItem('token')) unreadCount(API_BASE).then(setUnread).catch(() => {}); };
  useEffect(() => { if (account?.email) refreshWebPush(API_BASE, lang); }, [account?.email]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (account?.email && view !== 'notifications') refreshUnread(); }, [account?.email, view]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!account?.email) return undefined;
    const t = setInterval(() => { if (!document.hidden) refreshUnread(); }, 120000);
    const vis = () => { if (!document.hidden) refreshUnread(); };
    document.addEventListener('visibilitychange', vis);
    return () => { clearInterval(t); document.removeEventListener('visibilitychange', vis); };
  }, [account?.email]); // eslint-disable-line react-hooks/exhaustive-deps
  const wasBlocked = useRef(false);
  const [justUnlocked, setJustUnlocked] = useState(false);   // an admin approved the review request while the pause card was showing
  const refreshAccount = () => axios.get(`${API_BASE}/api/auth/me`).then((r) => {
    setAccount(r.data);
    const blocked = r.data.upload_blocked_seconds > 0;
    if (wasBlocked.current && !blocked) setJustUnlocked(true);
    if (blocked) setJustUnlocked(false);
    wasBlocked.current = blocked;
    setBlockedUntil(blocked ? Date.now() + r.data.upload_blocked_seconds * 1000 : 0);
  }).catch(() => {});
  const [blockedUntil, setBlockedUntil] = useState(0);   // paused after repeated failed/cancelled videos
  const [nowTick, setNowTick] = useState(Date.now());
  useEffect(() => { if (!blockedUntil) return undefined; const id = setInterval(() => setNowTick(Date.now()), 30000); return () => clearInterval(id); }, [blockedUntil]);
  const blockedSeconds = Math.max(0, Math.round((blockedUntil - nowTick) / 1000));
  // while uploads are paused, look again every 20 s so an approved review request opens the form without a reload
  useEffect(() => { if (!blockedUntil) return undefined; const id = setInterval(() => refreshAccount(), 20000); return () => clearInterval(id); }, [blockedUntil]);   // eslint-disable-line react-hooks/exhaustive-deps
  const [unlockNote, setUnlockNote] = useState('');
  const [unlockBusy, setUnlockBusy] = useState(false);
  const [unlockErr, setUnlockErr] = useState('');
  const askForReview = async () => {
    setUnlockBusy(true); setUnlockErr('');
    try { await axios.post(`${API_BASE}/api/unlock-request`, { note: unlockNote.trim() }); setUnlockNote(''); await refreshAccount(); }
    catch (e) { const d = e.response?.data?.detail; setUnlockErr(typeof d === 'string' ? trs(d) : tr('We could not complete this just now. Our team has been notified. Please try again a little later.')); await refreshAccount(); }
    finally { setUnlockBusy(false); }
  };
  const unlockReq = account?.unlock_request || null;
  useEffect(() => {
    let active = true;
    const id = axios.interceptors.response.use((r) => r, (err) => {
      if (active && err.response?.status === 401 && !String(err.config?.url).includes('/api/auth/')) logout(err.response?.data?.detail);
      return Promise.reject(err);
    });
    return () => { active = false; axios.interceptors.response.eject(id); };
  }, []);
  useEffect(() => { if (token) refreshAccount(); }, [token]);
  const absUrl = (u) => (u.startsWith('http') ? u : API_BASE + u);

  // Form State
  const [videoFile, setVideoFile] = useState(null);
  // Video from a RedNote / YouTube / TikTok link instead of a file: the server fetches it, this page downloads that copy for the preview and
  // the on-device render, and "Generate" sends link_id instead of uploading the file again.
  const [linkText, setLinkText] = useState('');
  const [linkBusy, setLinkBusy] = useState('');     // '' | status text while fetching
  const [linkInfo, setLinkInfo] = useState(null);   // { id, title, file }
  const fetchLink = async () => {
    if (!linkText.trim() || linkBusy) return;
    setErrorMessage('');
    setLinkBusy(tr('Getting the video… (a long video can take a minute)'));
    try {
      const { data } = await axios.post(`${API_BASE}/api/link/fetch`, { url: linkText.trim() });
      const res = await axios.get(`${API_BASE}/api/link/${data.id}/file`, {
        responseType: 'blob',
        onDownloadProgress: (e) => setLinkBusy(`${tr('Loading the video')} ${Math.round((100 * e.loaded) / (e.total || data.size || 1))}%`),
      });
      const name = `${(data.title || 'video').replace(/[\\/:*?"<>|]/g, ' ').slice(0, 60)}.mp4`;
      const file = new File([res.data], name, { type: 'video/mp4' });
      setLinkInfo({ id: data.id, title: data.title || '', site: data.site || 'RedNote', file });
      setVideoFile(file);
      setLinkText('');
    } catch (error) {
      const detail = error.response?.data?.detail;
      setErrorMessage(typeof detail === 'string' && [400, 404, 429, 503].includes(error.response?.status) ? trs(detail)
        : tr('The video could not be fetched from this link. Please upload the video file instead.'));
    } finally {
      setLinkBusy('');
    }
  };
  const [customLogo, setCustomLogo] = useState(null);
  const [logoInputKey, setLogoInputKey] = useState(0); // changing it empties the file input (a chosen file cannot be cleared otherwise)
  const [voiceType, setVoiceType] = useState('Kore');
  const [voices, setVoices] = useState([]);
  const [looks, setLooks] = useState([]);
  const [showLibrary, setShowLibrary] = useState(false);
  const [voiceGender, setVoiceGender] = useState('female');
  const [voiceQuality, setVoiceQuality] = useState('standard'); // default Standard when the server offers it (owner's rule 2026-11-13; without Azure `standard` below is false = High quality). 'premium' = Gemini (30 voices, emotion) | 'standard' = Azure (2 voices, cheaper, more usage)
  const [standardOk, setStandardOk] = useState(false);
  // Standard voices from the server: 2 Azure (ids Kore = Moe Moe, Charon = Ko Ko) + up to 4 Nara voices on our CPU (ids "nara:<voice>").
  const [standardVoices, setStandardVoices] = useState(AZURE_STANDARD);
  const [standardFullNara, setStandardFullNara] = useState(false);   // server option: Nara voices also for full movies
  // Nara voices first: they run on our server and cost nothing (owner, 2026-12-03); Moe Moe / Ko Ko (Azure, paid per character) only when no Nara voice exists
  const standardFor = (gender, list = standardVoices) => (list.find((v) => v.gender === gender && String(v.id).startsWith('nara:')) || list.find((v) => v.gender === gender) || list[0] || AZURE_STANDARD[gender === 'male' ? 1 : 0]).id;
  const [narrators, setNarrators] = useState([]);
  const [gpuLooks, setGpuLooks] = useState([]);   // extra Voice set B character voices (Gemini looks cloned on the GPU)   // High-quality recap narrators voiced on our GPU (VoxCPM2); empty = the 30 Gemini voices
  const [separationOk, setSeparationOk] = useState(true);   // can the server remove the original speech (Demucs)? the small server cannot
  const standard = voiceQuality === 'standard' && standardOk;
  // Story recap is voiced with our Nara voices only: offered when the server has them
  const storyOk = standardOk && standardVoices.some((v) => String(v.id).startsWith('nara:'));
  const chooseMode = (k) => {
    setFilmMode(k);
    if (k === 'story') {
      setVoiceQuality('standard');
      setOutputKindRaw('dub'); setFinish((f) => ({ ...f, enable_subtitles: true }));
      if (!String(voiceType).startsWith('nara:')) setVoiceType(standardFor(voiceGender));
    }
  };
  const [playing, setPlaying] = useState(null);
  const audioRef = useRef(null);
  const audioUrlRef = useRef(null);
  const audioRequest = useRef(0);
  const stopAudio = () => {
    audioRequest.current += 1;
    audioRef.current?.pause();
    audioRef.current = null;
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    audioUrlRef.current = null;
  };

  useEffect(() => {
    axios.get(`${API_BASE}/api/voices`).then((r) => setVoices(r.data)).catch(() => setVoices([]));
    axios.get(`${API_BASE}/api/looks`).then((r) => setLooks(r.data)).catch(() => setLooks([]));
    axios.get(`${API_BASE}/api/voice-quality`).then((r) => { setStandardOk(!!r.data.standard); if (Array.isArray(r.data.standard_voices) && r.data.standard_voices.length) { setStandardVoices(r.data.standard_voices); const nara = r.data.standard_voices.find((v) => v.gender === 'female' && String(v.id).startsWith('nara:')); if (nara) setVoiceType((v) => (v === 'Kore' ? nara.id : v)); } setStandardFullNara(!!r.data.standard_full_nara); setNarrators(Array.isArray(r.data.narrators) ? r.data.narrators : []); setGpuLooks(Array.isArray(r.data.gpu_looks) ? r.data.gpu_looks : []); setSeparationOk(r.data.separation !== false); if (r.data.separation === false) setBgMode((m) => (m === 'separate' ? 'original' : m)); }).catch(() => setStandardOk(false));
    return () => stopAudio();
  }, []);

  const playSample = (voice) => {
    stopAudio();
    if (playing === voice.name) {
      setPlaying(null);
      return;
    }
    const audio = new Audio(`${API_BASE}${voice.sample_url}`);
    audio.onended = () => setPlaying(null);
    audio.play().catch(() => setPlaying(null));
    audioRef.current = audio;
    setPlaying(voice.name);
  };
  const [previewing, setPreviewing] = useState(null);
  const previewLine = async (line, voiceName) => {
    if (!jobId) return;
    stopAudio();
    const request = audioRequest.current;
    setPreviewing(line.key);
    try {
      const { data } = await axios.post(`${API_BASE}/api/jobs/${jobId}/preview-line`, { id: line.id ?? null, text: line.text, voice: voiceName }, { responseType: 'blob', timeout: 120000 });
      if (!sessionAlive.current || request !== audioRequest.current) return;
      const url = URL.createObjectURL(data);
      audioUrlRef.current = url;
      const audio = new Audio(url);
      audioRef.current = audio;
      audio.onended = () => { if (audioUrlRef.current === url) stopAudio(); };
      await audio.play();
    } catch (err) {
      if (request !== audioRequest.current || !sessionAlive.current) return;
      stopAudio();
      let msg = err.message;
      try { msg = JSON.parse(await err.response.data.text()).detail || msg; } catch { /* keep */ }
      window.alert(trs(msg));
    } finally {
      setPreviewing(null);
    }
  };
  // Feature Toggles
  // Finishing settings: not in the form any more, edited in the editor AFTER the first result (they re-render the video).
  const [finish, setFinish] = useState({ blur_subtitles: true, enable_subtitles: true, remove_watermark: false, enable_flip: false, bg_volume: null });
  const [bgKept, setBgKept] = useState(false);   // the result has the film's own music/effects under the voice
  // Sync policy: by default the voice is never sped up; the video slows/freezes to fit it.
  const [allowVoiceSpeedup, setAllowVoiceSpeedup] = useState(true);
  // Grading & speed
  const [videoSpeed, setVideoSpeed] = useState(1);
  const [brightness, setBrightness] = useState(0);
  const [zoom, setZoom] = useState(1);              // 1..2: zoom the picture (owner, 2026-12-04)
  const [autoZoom, setAutoZoom] = useState(false);  // slow gentle zoom in / out
  const [border, setBorder] = useState(0);          // coloured frame, share of the short side (0..0.08)
  const [borderColor, setBorderColor] = useState('#ffffff');
  const [contrast, setContrast] = useState(1);
  const [saturation, setSaturation] = useState(1);
  const [logoPosition, setLogoPosition] = useState('top-right');
  const [logoSize, setLogoSize] = useState(0.15);
  const [logoXY, setLogoXY] = useState(null); // dragged position in the preview (fractions of the frame); null = use logoPosition
  const [blurBoxes, setBlurBoxes] = useState([]); // user blur boxes, DISPLAYED coordinates (fractions)
  const [logoOnTop, setLogoOnTop] = useState(false);   // layer order: logo over the subtitle (default: subtitle over the logo)
  const [captionStyle, setCaptionStyle] = useState({ ...DEFAULT_CAPTION_STYLE });   // subtitle look chosen BEFORE generating
  const [deviceCap, setDeviceCap] = useState(null);     // can this phone/browser draw the video itself? (WebCodecs + WebGL + speed test)
  const [useDevice, setUseDevice] = useState(true);   // ON by default everywhere when the device passes the test (owner, 2026-12-13; was OFF in the phone app since 2026-12-08); a phone that leaves the app mid-render hands it to the server for free; only shown / sent when this device passes the capability test. "Render on my device (faster, beta)"
  const [queue, setQueue] = useState(null);              // server queue: { busy, wait_seconds, premium_busy }
  const [srcSeconds, setSrcSeconds] = useState(null);    // length of the chosen video (read in the browser): the High-quality busy check uses it
  const lastDevice = useRef(false);                      // the shown result was drawn on this device (re-renders then do the same)
  useEffect(() => {
    if (!token) return undefined;
    let active = true;
    loadDeviceRender().then(({ deviceCapability }) => deviceCapability()).then((cap) => { if (active) setDeviceCap(cap); })
      .catch((e) => { if (active) setDeviceCap({ ok: false, reason: `test did not load: ${String(e?.message || e).slice(0, 80)}` }); });
    return () => { active = false; };
  }, [token]);
  useEffect(() => {
    if (!token) return undefined;   // also tells the page when the admin turned maintenance mode on
    const load = () => axios.get(`${API_BASE}/api/queue`, { params: srcSeconds ? { seconds: Math.round(srcSeconds) } : {} })
      .then((r) => setQueue(r.data)).catch(() => {});
    load();
    const id = setInterval(load, 20000);
    return () => clearInterval(id);
  }, [token, srcSeconds]);
  const [resolution, setResolution] = useState('720'); // output size: 720 renders faster (recommended)
  const [aspect, setAspect] = useState('original'); // output format, chosen BEFORE uploading (like CapCut)
  const [fitMode, setFitMode] = useState('blur');     // 'blur' = whole picture over a blurred copy | 'crop' = fill the frame
  const [pan, setPan] = useState({ x: 0.5, y: 0.5 });  // crop mode: which part of the picture stays
  const previewFx = { videoSpeed, brightness, contrast, saturation, logoSize, logoPosition, logoXY, blurBoxes, logoOnTop, flip: !!finish.enable_flip,
    aspect, fitMode, panX: pan.x, panY: pan.y, zoom, autoZoom, border, borderColor };
  const removeLogo = () => { setCustomLogo(null); setLogoXY(null); setLogoInputKey((k) => k + 1); };
  // the red X next to the video field: forget the chosen (or fetched) video
  const clearVideo = () => { setVideoFile(null); setLinkInfo(null); if (videoInputRef.current) videoInputRef.current.value = ''; };
  const changePreviewFx = (patch) => {
    if (patch.removeLogo) { removeLogo(); return; }
    const set = { videoSpeed: setVideoSpeed, brightness: setBrightness, contrast: setContrast, saturation: setSaturation,
      logoSize: setLogoSize, logoPosition: setLogoPosition, logoXY: setLogoXY, blurBoxes: setBlurBoxes, logoOnTop: setLogoOnTop, captionStyle: setCaptionStyle,
      zoom: setZoom, autoZoom: setAutoZoom, border: setBorder, borderColor: setBorderColor };
    if ('panX' in patch) setPan((p) => ({ ...p, x: patch.panX }));
    if ('panY' in patch) setPan((p) => ({ ...p, y: patch.panY }));
    Object.entries(patch).forEach(([k, v]) => set[k]?.(v));
  };
  const [fitTranslation, setFitTranslation] = useState(true);
  const [keepBackground, setKeepBackground] = useState(false);
  const [filmMode, setFilmMode] = useState('recap'); // 'recap' = one narrator voice | 'full' = characters with their own voices | 'story' = Gemini watches and tells the story
  const [storyMinutes, setStoryMinutes] = useState(2);   // Story recap: length of the narrated recap
  const [libraryTab, setLibraryTab] = useState('videos');   // Library page: 'videos' | 'thumbs'
  // Full movie + High quality: Voice set A = the 30 voices with emotion, set B = the GPU voices (characters cast from the narrators, no emotion).
  const [voiceSet, setVoiceSet] = useState('a');   // A is the recommended set; B (GPU voices) is beta
  // High quality + recap (or full movie with set B) = the GPU narrators. The chosen voice always matches the picker shown.
  const gpuVoice = !standard && narrators.length > 0 && (filmMode === 'recap' || voiceSet === 'b');
  // The user's own voices (Tools -> Voice Clone): narrate a High-quality RECAP only (backend voice_clones.py).
  const [cloneData] = useVoiceClones(API_BASE, !!account && view === 'create');
  const [clonePlaying, playClone] = usePlayClone(API_BASE);
  const myVoices = (cloneData?.items || []).filter((v) => v.status === 'ready');
  useEffect(() => {
    const isClone = String(voiceType).startsWith('clone:');
    const isNarrator = narrators.some((n) => n.id === voiceType) || (isClone && filmMode === 'recap' && (!cloneData || myVoices.some((v) => v.id === voiceType)));
    if (gpuVoice && !isNarrator) setVoiceType((narrators.find((n) => n.gender === voiceGender) || narrators[0]).id);
    else if (!gpuVoice && (isNarrator || isClone)) setVoiceType(voiceGender === 'male' ? 'Charon' : 'Kore');
  }, [gpuVoice, voiceType, voiceGender, narrators, filmMode, cloneData]); // eslint-disable-line react-hooks/exhaustive-deps
  const setOutputKind = (kind) => { setOutputKindRaw(kind); setFinish((f) => ({ ...f, enable_subtitles: kind !== 'voice' })); };
  const [outputKind, setOutputKindRaw] = useState('dub'); // 'voice' = Burmese voice-over WITHOUT our subtitles (sent as output=dub + enable_subtitles=false) | 'dub' = Burmese voice-over | 'subtitles' = keep original sound, subtitles only
  const [bgMode, setBgMode] = useState('separate'); // full mode: the film's own sounds ('separate' = effects kept, speech removed | 'original' = all lowered | 'off')
  const [emotionOn, setEmotionOn] = useState(true);
  const [softMusic, setSoftMusic] = useState(false);
  const [bgMusic, setBgMusic] = useState('');           // background music track id ('' = none), bg_music.py
  const [bgMusicVolume, setBgMusicVolume] = useState(null);   // 0..1, null = the server's default
  const [progress, setProgress] = useState({ pct: 0, stage: '' });   // device: true while THIS device draws the picture (second part of a device render)
  const [deviceJob, setDeviceJob] = useState(false);                // the video being made ends with a step on this device
  const [notes, setNotes] = useState('');
  const [subtitleUrl, setSubtitleUrl] = useState('');
  const [timeline, setTimeline] = useState([]);
  const [project, setProject] = useState(null); // editable lines of the finished job
  const [jobId, setJobId] = useState('');
  const videoRef = useRef(null);
  const activeJob = useRef('');
  const [upload, setUpload] = useState(null); // % uploaded while the video is being sent
  const [elapsed, setElapsed] = useState(0);
  const [sourceUrl, setSourceUrl] = useState('');
  useEffect(() => {   // read the chosen video's length (metadata only) so "High quality: Busy" is judged for THIS video's length
    setSrcSeconds(null);
    if (!sourceUrl) return undefined;
    const v = document.createElement('video');
    v.preload = 'metadata';
    v.muted = true;
    const done = () => { if (Number.isFinite(v.duration) && v.duration > 0) setSrcSeconds(v.duration); };
    v.addEventListener('loadedmetadata', done);
    v.src = sourceUrl;
    return () => { v.removeEventListener('loadedmetadata', done); v.removeAttribute('src'); v.load(); };
  }, [sourceUrl]);
  // Part of the chosen video to use (owner, 2026-12-03): a video longer than the user may use (minutes left / the 10-minute
  // limit) is cut on this device to the part they choose, and a file over the upload limit (200 MB) is made smaller first.
  const notActivated = !!account?.gemini_key?.needed && account.gemini_key.activated === false;   // Free plan: not activated for this month
  const hasCredits = (account?.credit_seconds || 0) >= 60;   // a Free plan that is not active can still make videos with bought credits (our key)
  const needKey = !!account?.gemini_key?.needed && (notActivated ? !hasCredits
    : !(account.gemini_key.set && account.gemini_key.status === 'ok' && !account.gemini_key.blocked));   // active Free plan: no working own key = nothing can be made
  const maxUploadMb = account?.max_upload_mb || 200;
  // Credits per video minute of the current choice. The server sends this user's real rates (admin -> Credit prices) in
  // account.credit_rates; the fallback numbers are the defaults of backend/credits.py.
  const creditRates = account?.credit_rates || null;
  const voiceKind = (() => {
    if (outputKind === 'subtitles') return 'subtitles';
    const nara = standard && String(voiceType).startsWith('nara:') && (filmMode !== 'full' || standardFullNara || account?.plan === 'free');
    if (nara) return 'nara';
    if (standard) return standardVoices.some((v) => v.id === voiceType && v.free) ? 'nara' : 'azure';   // free = Moe Moe / Ko Ko through Edge: priced like Nara
    return String(voiceType).startsWith('NAR-') || String(voiceType).startsWith('look:') ? 'gpu' : 'high';
  })();
  const voiceRate = creditRates && Number.isFinite(creditRates[voiceKind]) ? creditRates[voiceKind]
    : ({ subtitles: account?.usage_by_key ? 0 : 1, nara: account?.usage_by_key ? 0 : 2, azure: 3, gpu: 4, high: 8 })[voiceKind];
  const allowedSeconds = (() => {
    const cap = account?.max_video_seconds || 600;
    if (!account) return cap;
    // credits (2026-12-03): remaining_seconds are CREDIT-seconds; a minute of this voice costs `rate` credits (server: backend/credits.py)
    // credits per minute (server: backend/credits.py): Nara 2 (0 on the Free plan), Moe Moe / Ko Ko 3, Natural (GPU) 4, High quality 8, subtitles 1
    const rate = voiceRate;
    let left = account.free ? account.free.left : rate > 0 ? account.remaining_seconds / rate : Infinity;   // trial (shared login): time left on this device
    return Number.isFinite(left) ? Math.max(0, Math.min(cap, left)) : cap;
  })();
  const trimByMinutes = allowedSeconds < (account?.max_video_seconds || 600);
  const [trimRange, setTrimRange] = useState(null);   // { start, end } in seconds, or null = whole video
  const needsTrim = !!(videoFile && srcSeconds && allowedSeconds >= 1 && srcSeconds > allowedSeconds + 1);
  useEffect(() => {
    setTrimRange(needsTrim ? { start: 0, end: Math.min(srcSeconds, Math.floor(allowedSeconds) - 0.5) } : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [videoFile, srcSeconds, needsTrim]);
  const tooBigFile = !!(videoFile && videoFile.size > maxUploadMb * 1024 * 1024);
  // "uses about N credits" next to Generate (owner, 2026-12-06): length of the part that will be used x the voice's rate + speech removal
  const estCredits = (() => {
    if (!videoFile || !srcSeconds || !account) return null;
    const cap = account.max_video_seconds || 600;
    const secs = trimRange ? Math.max(0, trimRange.end - trimRange.start) : Math.min(srcSeconds, cap);
    const removesSpeech = outputKind !== 'subtitles' && (filmMode === 'full' ? bgMode === 'separate' : keepBackground);
    const sep = removesSpeech ? (creditRates?.separation ?? 0) : 0;
    return Math.round(((secs / 60) * voiceRate + sep) * 10) / 10;
  })();

  const uploadAbort = useRef(null);    // AbortController of the running upload (Cancel stops the upload itself)
  const prepareCancel = useRef(null);  // cancels the on-device cut / shrink step

  const cancelled = useRef(false);
  const sessionAlive = useRef(true);
  const activeRenderSignal = useRef(null);
  const pollAbort = useRef(null);
  useEffect(() => {
    sessionAlive.current = true;
    return () => { sessionAlive.current = false; cancelled.current = true; pollAbort.current?.abort(); if (activeRenderSignal.current) activeRenderSignal.current.aborted = true; };
  }, []);

  // UI Processing & Result State
  const [loading, setLoading] = useState(false);
  // back in the app while it is not following a video itself: put the lock screen card / notification right (liveActivity.js laSync)
  useEffect(() => {
    const on = () => { if (!document.hidden && !loading) laSync(); };
    document.addEventListener('visibilitychange', on);
    return () => document.removeEventListener('visibilitychange', on);
  }, [loading]);
  // the iPhone lock screen / Dynamic Island card follows the same progress while the app is open (liveActivity.js; the server pushes it otherwise)
  useEffect(() => {
    if (!loading || !laActive()) return;
    laUpdate(stateFromProgress({ uploadPct: upload, prep: progress.prep ?? null, pct: progress.pct || 0, device: !!progress.device, deviceJob, queued: !!progress.queued,
      queuePos: progress.queuePos, etaSeconds: progress.eta, long: progress.long || null }));
  }, [loading, upload, progress, deviceJob]);   // eslint-disable-line react-hooks/exhaustive-deps
  // High quality is full right now for a video this long (same rule as the upload's check) and Standard exists: that card is
  // disabled with a red "Busy" tag and the form moves to Standard. Without Standard nothing is disabled (the upload explains).
  const premiumBusy = standardOk && !!queue?.premium_busy;
  // Plans (2026-12-03): free = Standard only, plus = Standard + the natural (GPU) voices, pro = everything. Locked choices stay visible
  // with a Plus / Pro tag; the server refuses them anyway (plans.py).
  const userPlan = account?.plan || 'pro';
  // Pro "Long video" (backend/long_video.py): a film longer than the 10-minute limit is cut into parts on this device and made side by side
  const LONG_MAX_SECONDS = 120 * 60;
  const longOk = !!(videoFile && srcSeconds && account && (userPlan === 'pro' || account.is_admin)
    && srcSeconds > (account.max_video_seconds || 600) + 1 && srcSeconds <= LONG_MAX_SECONDS + 1);
  const longVoiceOk = voiceKind !== 'high' && !(filmMode === 'full' && voiceKind === 'gpu');
  const [longMode, setLongMode] = useState(false);
  useEffect(() => { setLongMode(false); }, [videoFile]);
  const useLong = longMode && longOk && longVoiceOk;
  const longParts = longOk ? Math.ceil(srcSeconds / (account.max_video_seconds || 600)) : 0;
  const longCredits = longOk ? Math.round((srcSeconds / 60) * (voiceRate + 1) * 10) / 10 : 0;
  const activeLong = useRef('');
  // Free plan (owner, 2026-12-04): everything that costs us money (Moe Moe / Ko Ko, natural, High quality) needs credits: locked with no credits.
  // A trial (shared) login keeps the old rule: Nara voices only.
  const freeTrial = userPlan === 'free' && !!account?.is_trial;
  const creditLocked = userPlan === 'free' && !freeTrial && (account?.credit_seconds || 0) < 60;
  const premiumLocked = standardOk && (freeTrial || creditLocked || (userPlan === 'plus' && !narrators.length));   // plus without GPU voices = only Pro voices left
  const premiumNeeds = creditLocked ? 'Credits' : userPlan === 'free' && narrators.length ? 'Plus' : 'Pro';
  const setALocked = userPlan === 'plus';
  // Free plan (owner, 2026-12-03): Standard voices on our CPU only; Moe Moe / Ko Ko (Azure, ids Kore / Charon) are Plus and Pro
  const azureLocked = freeTrial || creditLocked;
  const azureNeeds = creditLocked ? 'Credits' : 'Plus';
  const isAzureStd = (id) => !String(id).startsWith('nara:') && !standardVoices.some((v) => v.id === id && v.free);   // free (Edge) voices are never locked
  useEffect(() => {
    if (!azureLocked || voiceQuality !== 'standard' || !isAzureStd(voiceType)) return;
    const nara = standardVoices.filter((v) => !isAzureStd(v.id));
    if (nara.length) setVoiceType((nara.find((v) => v.gender === voiceGender) || nara[0]).id);
  }, [azureLocked, voiceQuality, voiceType, standardVoices]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (premiumLocked && voiceQuality === 'premium') { setVoiceQuality('standard'); setVoiceType((v) => (standardVoices.some((x) => x.id === v) ? v : standardFor(voiceGender))); } }, [premiumLocked, voiceQuality]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (setALocked && voiceSet === 'a') setVoiceSet('b'); }, [setALocked, voiceSet]);
  useEffect(() => {
    if (premiumBusy && voiceQuality === 'premium' && !loading) {
      setVoiceQuality('standard');
      setVoiceType(standardFor(voiceGender));
    }
  }, [premiumBusy, voiceQuality, loading, voiceGender]);
  const [resultVideoUrl, setResultVideoUrl] = useState('');
  const [resultDownloadUrl, setResultDownloadUrl] = useState('');
  const [errorMessage, setErrorMessage] = useState('');

  useEffect(() => () => { if (resultVideoUrl.startsWith('blob:')) URL.revokeObjectURL(resultVideoUrl); }, [resultVideoUrl]);

  useEffect(() => {
    if (!videoFile) { setSourceUrl(''); return undefined; }
    const url = URL.createObjectURL(videoFile);
    setSourceUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [videoFile]);
  useEffect(() => {
    if (!loading) return undefined;
    setElapsed(0);
    const t0 = Date.now();
    const id = setInterval(() => setElapsed(Math.floor((Date.now() - t0) / 1000)), 1000);
    return () => clearInterval(id);
  }, [loading]);

  // Drag a video file from the computer and drop it anywhere on the Create page (same as choosing it with the button).
  const videoInputRef = useRef(null);
  const [dragOver, setDragOver] = useState(false);
  useEffect(() => {
    if (!token || view !== 'create') return undefined;
    const hasFiles = (e) => Array.from(e.dataTransfer?.types || []).includes('Files');
    const onFileInput = (e) => e.target?.tagName === 'INPUT' && e.target.type === 'file';   // the browser handles those itself
    let depth = 0;
    const enter = (e) => { if (!hasFiles(e)) return; depth += 1; setDragOver(true); };
    const leave = (e) => { if (!hasFiles(e)) return; depth = Math.max(0, depth - 1); if (!depth) setDragOver(false); };
    const over = (e) => {
      if (!hasFiles(e) || onFileInput(e)) return;
      e.preventDefault();                       // without this the browser opens the file instead of giving it to us
      e.dataTransfer.dropEffect = loading ? 'none' : 'copy';
    };
    const drop = (e) => {
      if (!hasFiles(e)) return;
      depth = 0; setDragOver(false);
      if (onFileInput(e)) return;
      e.preventDefault();
      if (loading) return;
      const file = Array.from(e.dataTransfer.files || []).find((f) => f.type.startsWith('video/') || /\.(mp4|mov|m4v|mkv|webm|avi|flv|wmv|ts|3gp)$/i.test(f.name));
      if (!file) { setErrorMessage(tr('That is not a video file. Please drop a video.')); return; }
      setErrorMessage('');
      setVideoFile(file);
      try {                                     // show the dropped file's name in the "Upload video" field too
        const dt = new DataTransfer(); dt.items.add(file);
        if (videoInputRef.current) videoInputRef.current.files = dt.files;
      } catch { /* older browsers: the preview still shows the video */ }
    };
    window.addEventListener('dragenter', enter); window.addEventListener('dragleave', leave);
    window.addEventListener('dragover', over); window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragenter', enter); window.removeEventListener('dragleave', leave);
      window.removeEventListener('dragover', over); window.removeEventListener('drop', drop);
      setDragOver(false);
    };
  }, [token, view, loading]);

  // The Create form is shown one step at a time on every screen size (back / forward or tap a step at any time; nothing is
  // unmounted, hidden steps keep their values).
  const [step, setStep] = useState(1);
  const formRef = useRef(null);
  const stepCls = (n) => (step === n ? 'contents' : 'hidden');
  const goStep = (n) => {
    setStep(Math.min(STEP_NAMES.length, Math.max(1, n)));
    requestAnimationFrame(() => formRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  };

  // Starting over: forget the finished video (preview, download, editor, notes) so the page is free for a NEW one. Runs whenever another video file
  // is chosen / dropped / fetched or the chosen one is removed (red X), and from "Make another video". The finished video stays in My videos.
  const resetResult = () => {
    setResultVideoUrl(''); setResultDownloadUrl(''); setSubtitleUrl(''); setTimeline([]); setProject(null); setBgKept(false);
    setJobId(''); setReviewJob(''); setNotes(''); setCopyNote(''); setErrorMessage(''); lastDevice.current = false;
  };
  const lastVideoFile = useRef(null);
  useEffect(() => {
    if (lastVideoFile.current !== videoFile && !loading) resetResult();
    lastVideoFile.current = videoFile;
  }, [videoFile]);   // eslint-disable-line react-hooks/exhaustive-deps
  const startNewVideo = () => { clearVideo(); resetResult(); goStep(1); window.scrollTo?.({ top: 0, behavior: 'smooth' }); };
  // "Done" under a finished video (owner, 2026-12-06): back to step 1 with EVERY setting back to its starting value ("Make another video"
  // keeps the settings). Keep this list in step with the form's useState starting values.
  const resetSettings = () => {
    setAspect('original'); setFitMode('blur'); setPan({ x: 0.5, y: 0.5 }); setResolution('720');
    setVideoSpeed(1); setBrightness(0); setContrast(1); setSaturation(1); setZoom(1); setAutoZoom(false); setBorder(0); setBorderColor('#ffffff');
    setCustomLogo(null); setLogoInputKey((k) => k + 1); setLogoPosition('top-right'); setLogoSize(0.15); setLogoXY(null); setLogoOnTop(false); setBlurBoxes([]);
    setFinish({ blur_subtitles: true, enable_subtitles: true, remove_watermark: false, enable_flip: false, bg_volume: null });
    setCaptionStyle({ ...DEFAULT_CAPTION_STYLE });
    setVoiceQuality(standardOk ? 'standard' : 'premium'); setVoiceGender('female'); setVoiceType(standardOk ? standardFor('female') : 'Kore'); setVoiceSet('a');
    setFilmMode('recap'); setStoryMinutes(2); setOutputKindRaw('dub'); setBgMode('separate'); setEmotionOn(true); setSoftMusic(false); setBgMusic(''); setBgMusicVolume(null);
    setKeepBackground(false); setFitTranslation(true); setAllowVoiceSpeedup(true); setUseDevice(true); setTrimRange(null); setLongMode(false);
    setActivePreset('');
  };
  const doneWithVideo = () => { resetSettings(); startNewVideo(); };

  // Presets: saved settings for a new video (Presets page); the Preset button on the Create form fills the form with one of them.
  const [presets, setPresets] = useState(null);       // { mine, shared }
  const [activePreset, setActivePreset] = useState('');
  useEffect(() => {
    if (!token || view !== 'create') return;
    axios.get(`${API_BASE}/api/presets`).then((r) => setPresets(r.data)).catch(() => {});
  }, [token, view]);
  // "Use previous settings": everything chosen for the user's last new video (the server reads it from that video's settings)
  const [prevSettings, setPrevSettings] = useState(null);
  const [prevNote, setPrevNote] = useState(false);
  useEffect(() => {
    if (!token || view !== 'create') return;
    axios.get(`${API_BASE}/api/presets/last`).then((r) => setPrevSettings(r.data?.settings && Object.keys(r.data.settings).length ? r.data : null)).catch(() => {});
  }, [token, view, jobId]);
  const usePrevious = () => {
    if (!prevSettings) return;
    applyPreset({ id: 0, settings: prevSettings.settings });
    setActivePreset('');
    setPrevNote(true);
    setTimeout(() => setPrevNote(false), 4000);
  };
  const applyPreset = (p) => {
    const st = p.settings || {};
    if (st.aspect) setAspect(st.aspect);
    if (st.fitMode) setFitMode(st.fitMode);
    if (st.resolution) setResolution(st.resolution);
    if (st.videoSpeed != null) setVideoSpeed(st.videoSpeed);
    if (st.brightness != null) setBrightness(st.brightness);
    if (st.contrast != null) setContrast(st.contrast);
    if (st.saturation != null) setSaturation(st.saturation);
    if (st.logoPosition) setLogoPosition(st.logoPosition);
    if (st.logoSize != null) setLogoSize(st.logoSize);
    if (st.logoOnTop != null) setLogoOnTop(st.logoOnTop);
    setZoom(st.zoom ?? 1); setAutoZoom(!!st.autoZoom); setBorder(st.border ?? 0); if (st.borderColor) setBorderColor(st.borderColor);
    setFinish((f) => ({ ...f, ...(st.blurSubtitles != null ? { blur_subtitles: st.blurSubtitles } : {}), ...(st.watermark != null ? { remove_watermark: st.watermark } : {}), ...(st.flip != null ? { enable_flip: st.flip } : {}) }));
    if (st.outputKind) setOutputKind(st.outputKind);
    const quality = st.voiceQuality === 'standard' && !standardOk ? 'premium' : (st.voiceQuality || voiceQuality);
    setVoiceQuality(quality);
    if (st.voiceType) {
      setVoiceType(st.voiceType);
      const v = voices.find((x) => x.name === st.voiceType) || standardVoices.find((x) => x.id === st.voiceType);
      setVoiceGender(v ? v.gender : (st.voiceType === 'Charon' ? 'male' : 'female'));
      if (String(st.voiceType).startsWith('nara:') && !standardVoices.some((x) => x.id === st.voiceType)) setVoiceType(standardFor(v ? v.gender : 'female'));   // Nara not on this server
    }
    if (st.filmMode) setFilmMode(st.filmMode);
    if (st.bgMode) setBgMode(st.bgMode === 'separate' && !separationOk ? 'original' : st.bgMode);
    if (st.emotionOn != null) setEmotionOn(st.emotionOn);
    if (st.softMusic != null) setSoftMusic(st.softMusic);
    setBgMusic(st.bgMusic || '');
    setBgMusicVolume(st.bgMusicVolume ?? null);
    setCaptionStyle({ ...DEFAULT_CAPTION_STYLE, ...(st.captionStyle || {}) });
    setActivePreset(`${p.id}${(presets?.shared || []).some((x) => x.id === p.id) ? 's' : 'm'}`);
  };

  // what the editor's "Apply changes & re-render" costs for the video on screen: the first 3 are free, then a share of its minutes
  const [editPrice, setEditPrice] = useState(null);
  useEffect(() => {
    setEditPrice(null);
    if (!jobId || !project) return;
    axios.get(`${API_BASE}/api/jobs/${jobId}/edit-price`).then((r) => setEditPrice(r.data)).catch(() => {});
  }, [jobId, project]);

  // ---------- background upload (phone app, native plugin; owner 2026-12-06) ----------
  // Waits for a started background upload and returns { job_id }. Cancel (uploadAbort) removes the native upload.
  const finishBgUpload = async ({ uploadId, pluginId, paths }) => {
    let stop;
    const stopped = new Promise((_, reject) => { stop = () => reject(Object.assign(new Error('Cancelled'), { cancelled: true })); });
    uploadAbort.current = { abort: () => { cancelBgUpload(pluginId); stop(); } };
    try {
      let failed = null;
      try { await Promise.race([waitBgUpload(pluginId, (pct) => setUpload(Math.round(pct))), stopped]); } catch (e) { if (e.cancelled) throw e; failed = e; }
      // the plugin knows only the status: the server says which job the upload became, or why it was refused
      for (let i = 0; i < 6; i += 1) {
        const { data } = await axios.get(`${API_BASE}/api/uploads/${uploadId}`);
        if (data.job_id) return { job_id: data.job_id };
        if (data.status) throw Object.assign(new Error(data.detail || 'Refused'), { response: { status: data.status, data: { detail: data.detail } } });
        if (failed && !failed.status) throw failed;   // never reached the server (no network)
        await new Promise((r) => setTimeout(r, 1500));
      }
      throw failed || new Error('Upload result unknown');
    } finally {
      uploadAbort.current = null;
      clearPendingBgUpload();
      removeBgUploadFiles(paths);
    }
  };
  const sendInBackground = async (formData, uploadId = null) => {
    const fields = {};
    const files = [];
    for (const [k, v] of formData.entries()) {
      if (v instanceof Blob) files.push({ field: k, blob: v, name: v.name || (k === 'custom_logo' ? 'logo.png' : 'video.mp4') });
      else fields[k] = v;
    }
    setProgress({ pct: 0, stage: tr('Preparing the upload') });
    const token = String(axios.defaults.headers.common.Authorization || '').replace(/^Bearer\s+/, '');
    const started = await startBgUpload({ url: `${API_BASE}/api/jobs`, token, fields, files, uploadId });
    if (cancelled.current) { cancelBgUpload(started.pluginId); clearPendingBgUpload(); removeBgUploadFiles(started.paths); throw Object.assign(new Error('Cancelled'), { cancelled: true }); }
    setProgress({ pct: 0, stage: tr('Uploading: you can leave the app, it keeps going') });
    return finishBgUpload(started);
  };
  // App opened again while (or after) a background upload ran: pick up its video. The original file is not in the page any more, so a
  // video meant for this device is drawn by the server instead (finishOnDevice falls back by itself).
  const resumedUpload = useRef(false);
  useEffect(() => {
    if (!token || !bgUploadAvailable()) return;
    initBgUploads();
    const pending = pendingBgUpload();
    if (!pending || resumedUpload.current || loading) return;
    resumedUpload.current = true;
    (async () => {
      cancelled.current = false; activeJob.current = '';
      setLoading(true); setErrorMessage(''); setView('create');
      setUpload(0); setProgress({ pct: 0, stage: tr('Uploading: you can leave the app, it keeps going') });
      let laOutcome = 'done';
      try {
        const started = await finishBgUpload(pending);
        setUpload(null); setProgress({ pct: 0, stage: tr('Queued') });
        await followJob(started.job_id);
      } catch (e) { laOutcome = e?.offline ? '' : e?.cancelled ? 'cancelled' : 'failed'; showError(e); } finally { if (laActive() && laOutcome) laEnd(laOutcome); setLoading(false); setUpload(null); refreshAccount(); setUsageKey((k) => k + 1); }
    })();
  }, [token]);   // eslint-disable-line react-hooks/exhaustive-deps

  // The page was reloaded while a video was being made (an update installed, or iOS freed the page's memory while the user was in
  // another app; owner 2026-12-15): follow it again instead of showing an empty form. The picked file is gone with the old page, so a
  // video meant for this device is drawn by the server instead (finishOnDevice falls back by itself).
  const resumedFollow = useRef(false);
  useEffect(() => {
    if (!token || resumedFollow.current || loading) return;
    if (bgUploadAvailable() && pendingBgUpload()) return;   // the background-upload resume above takes it
    const id = followedJobToResume();
    if (!id) return;
    resumedFollow.current = true;
    (async () => {
      let job;
      try { ({ data: job } = await axios.get(`${API_BASE}/api/jobs/${id}`)); } catch (e) { return; }
      if (!job || job.status === 'cancelled' || job.status === 'error') { forgetFollowedJob(id); return; }
      cancelled.current = false; activeJob.current = '';
      setLoading(true); setErrorMessage(''); setView('create');
      setProgress({ pct: job.progress || 0, stage: job.stage || tr('Queued') });
      let laOutcome = 'done';
      try { await followJob(id); }
      catch (e) { laOutcome = e?.offline ? '' : e?.cancelled ? 'cancelled' : 'failed'; showError(e); }
      finally { if (laActive() && laOutcome) laEnd(laOutcome); setLoading(false); setUpload(null); refreshAccount(); setUsageKey((k) => k + 1); }
    })();
  }, [token]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Pro Long video: ask the server how to cut it, cut every part on this device, upload them (in the background in the phone app: the
  // app may be closed afterwards; the result then waits in My videos), then follow the parts until the server has joined them.
  const runLongVideo = async (formData) => {
    const stop = () => Object.assign(new Error('Cancelled'), { cancelled: true });
    const fields = {};
    let logo = null;
    for (const [k, v] of formData.entries()) {
      if (v instanceof Blob) { if (k === 'custom_logo') logo = v; } else fields[k] = v;
    }
    setProgress({ pct: 0, stage: tr('Long video: getting ready') });
    const { data: lv } = await axios.post(`${API_BASE}/api/long`, {
      title: (videoFile.name || 'Long video').replace(/\.[^.]+$/, ''), seconds: srcSeconds,
      mode: fields.mode, output: fields.output, voice_quality: fields.voice_quality, voice_type: fields.voice_type,
    });
    activeLong.current = lv.id;
    await laStart({ title: videoFile.name, kind: 'long', longId: lv.id });   // one card / notification for the whole film
    const { prepareVideo } = await import('./prepareUpload.js');
    const bg = bgUploadAvailable();
    const token = String(axios.defaults.headers.common.Authorization || '').replace(/^Bearer\s+/, '');
    for (let i = 0; i < lv.parts; i += 1) {
      if (cancelled.current) throw stop();
      const start = i * lv.part_seconds;
      const end = Math.min(srcSeconds, start + lv.part_seconds);
      const label = { i: i + 1, n: lv.parts };
      let part;
      try {
        part = await prepareVideo(videoFile, {
          start, end, duration: srcSeconds, maxBytes: maxUploadMb * 1024 * 1024, cancelRef: prepareCancel,
          onProgress: (stage, f) => setProgress({ pct: Math.round(((i + f) / lv.parts) * 20), stage: tr('Long video: preparing part {i} of {n}', label), long: { parts: lv.parts, part: i + 1, uploading: true } }),
        });
      } catch (error) {
        if (error.cancelled || cancelled.current) throw stop();
        throw Object.assign(new Error('prepare'), { response: { status: 400, data: { detail: error.tooBig
          ? 'This video is too large for this device to cut into parts. Please choose a smaller video.'
          : 'This device could not cut the video. Please cut it in your gallery first, then choose it again.' } } });
      }
      const name = `part${i + 1}.mp4`;
      const partFields = { ...fields, long_id: lv.id, long_index: i };
      if (bg) {
        setProgress({ pct: Math.round(((i + 1) / lv.parts) * 20), stage: tr('Long video: handing part {i} of {n} to the uploader', label) });
        const files = [{ field: 'video_file', blob: part, name }];
        if (logo) files.push({ field: 'custom_logo', blob: logo, name: logo.name || 'logo.png' });
        const started = await startBgUpload({ url: `${API_BASE}/api/jobs`, token, fields: partFields, files, remember: false });
        rememberLongPart({ pluginId: started.pluginId, paths: started.paths, uploadId: started.uploadId });
        cleanLongPartWhenDone(started);
      } else {
        const fd = new FormData();
        Object.entries(partFields).forEach(([k, v]) => fd.append(k, v));
        fd.append('video_file', new File([part], name, { type: 'video/mp4' }));
        if (logo) fd.append('custom_logo', logo);
        const controller = new AbortController();
        uploadAbort.current = controller;
        try {
          setProgress({ pct: Math.round((i / lv.parts) * 20), stage: tr('Long video: uploading part {i} of {n}', label) });
          await axios.post(`${API_BASE}/api/jobs`, fd, { signal: controller.signal, onUploadProgress: (e) => e.total && setUpload(Math.round((100 * e.loaded) / e.total)) });
        } catch (error) {
          if (cancelled.current || error.code === 'ERR_CANCELED') throw stop();
          throw error;
        } finally { uploadAbort.current = null; setUpload(null); }
      }
    }
    setProgress({ pct: 20, stage: bg ? tr('Long video: uploading. You can leave the app; the video will be in Library.') : tr('Long video: making the parts') });
    for (;;) {
      if (cancelled.current) throw stop();
      await new Promise((r) => setTimeout(r, 4000));
      let v;
      try { ({ data: v } = await axios.get(`${API_BASE}/api/long/${lv.id}`)); } catch (e) { continue; }
      const done = v.parts.filter((p) => p.status === 'done').length;
      const uploaded = v.parts.filter((p) => p.status !== 'waiting').length;
      setProgress({ pct: Math.round(20 + v.progress * 0.8), long: { parts: v.parts.length, part: done + 1, joining: v.status === 'joining' },
        stage: v.status === 'joining' ? tr('Long video: joining the parts')
        : uploaded < v.parts.length ? tr('Long video: {u} of {n} parts uploaded, {d} done', { u: uploaded, n: v.parts.length, d: done })
          : tr('Long video: {d} of {n} parts done', { d: done, n: v.parts.length }) });
      if (v.status === 'done') {
        setResultVideoUrl(absUrl(v.video_url));
        setResultDownloadUrl(absUrl(v.download_url));
        if (v.subtitle_url) setSubtitleUrl(absUrl(v.subtitle_url));
        setNotes(tr('Your long video is ready. Each part is also in Library.'));
        activeLong.current = '';
        return;
      }
      if (v.status === 'error' || v.status === 'cancelled') {
        activeLong.current = '';
        if (v.status === 'cancelled') throw stop();
        throw Object.assign(new Error('part'), { response: { status: 400, data: { detail:
          `Part ${(v.failed_parts[0] ?? 0) + 1} of your long video could not be made. The other parts are in Library.` } } });
      }
    }
  };
  useEffect(() => { if (token && bgUploadAvailable()) cleanLongParts(); }, [token]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Handle Form Submission
  const handleGenerateRecap = async (e) => {
    e.preventDefault();
    if (uploadPause) return;
    if (!videoFile) {
      setStep(1);
      alert(tr('Please select a video file.'));
      return;
    }
    if (videoFile && srcSeconds && allowedSeconds < 1) {
      setErrorMessage(tr('Your available credits are not enough for this video.'));
      return;
    }

    cancelled.current = false;
    activeJob.current = '';
    setLoading(true);
    setErrorMessage('');
    setNotes('');
    setCopyNote('');
    setResultVideoUrl('');
    setTimeline([]);
    setProject(null);

    // the lock screen card / progress notification starts now (owner, 2026-12-08: on Android it used to start only after the upload, so
    // nothing showed while a big video was shrunk and sent); the background upload's id is made here so the server can link it to the job
    const laTitle = videoTitle(videoFile?.name, { lang });
    const earlyUploadId = !useLong && bgUploadAvailable() ? newUploadId() : null;
    if (!useLong) await laStart({ title: laTitle, kind: filmMode, uploadId: earlyUploadId });
    // cut to the chosen part / shrink below the upload limit on this device first (nothing changes when the file already fits)
    let uploadFile = videoFile;
    if (!useLong && ((trimRange && needsTrim) || tooBigFile)) {
      try {
        setUpload(null);
        setProgress({ pct: 0, prep: 0, stage: tr('Preparing the video on this device') });
        const { prepareVideo } = await import('./prepareUpload.js');
        uploadFile = await prepareVideo(videoFile, {
          start: needsTrim && trimRange ? trimRange.start : 0, end: needsTrim && trimRange ? trimRange.end : null,
          duration: srcSeconds, maxBytes: maxUploadMb * 1024 * 1024, cancelRef: prepareCancel,
          onProgress: (stage, f) => setProgress({ pct: 0, prep: Math.round(f * 100), stage: stage === 'shrink'
            ? tr('Making the video smaller on this device: {n}%', { n: Math.round(f * 100) })
            : tr('Cutting the chosen part: {n}%', { n: Math.round(f * 100) }) }),
        });
      } catch (error) {
        setLoading(false);
        if (laActive()) laEnd(error.cancelled || cancelled.current ? 'cancelled' : 'failed');
        if (error.cancelled || cancelled.current) { showError({ cancelled: true }); return; }
        console.error('prepare failed', error);
        setErrorMessage(error.tooBig
          ? tr('This video is larger than {mb} MB and this device cannot make it smaller. Please choose a shorter part or a smaller video.', { mb: maxUploadMb })
          : tr('This device could not cut the video. Please cut it in your gallery first, then choose it again.'));
        return;
      }
      if (cancelled.current) { setLoading(false); if (laActive()) laEnd('cancelled'); showError({ cancelled: true }); return; }
    }

    const formData = new FormData();
    if (linkInfo && linkInfo.file === videoFile && uploadFile === videoFile) {   // fetched from a link: the server already has it
      formData.append('link_id', linkInfo.id);
      formData.append('link_title', linkInfo.title);
    } else {
      formData.append('video_file', uploadFile);
      formData.append('video_title', videoTitle(videoFile?.name, { lang: 'en' }));   // short name for Library (phones give ids as names)
    }
    if (customLogo) formData.append('custom_logo', customLogo);
    formData.append('voice_type', voiceType);
    formData.append('voice_quality', standard ? 'standard' : 'premium');
    formData.append('target_language', 'my');
    formData.append('blur_subtitles', finish.blur_subtitles);
    formData.append('enable_subtitles', finish.enable_subtitles);
    formData.append('remove_watermark', finish.remove_watermark);
    formData.append('enable_flip', finish.enable_flip);
    if (finish.bg_volume != null) formData.append('bg_volume', finish.bg_volume);
    formData.append('allow_voice_speedup', allowVoiceSpeedup);
    formData.append('video_speed', videoSpeed);
    formData.append('brightness', brightness);
    formData.append('zoom', zoom);
    formData.append('auto_zoom', autoZoom ? 'true' : 'false');
    formData.append('border', border);
    formData.append('border_color', borderColor);
    formData.append('contrast', contrast);
    formData.append('saturation', saturation);
    formData.append('logo_position', logoPosition);
    formData.append('logo_size', logoSize);
    formData.append('logo_above_subtitle', logoOnTop ? 'true' : 'false');
    if (customLogo && logoXY) {
      formData.append('logo_x', logoXY[0]);
      formData.append('logo_y', logoXY[1]);
    }
    // Boxes are in the output frame as shown (the render applies them after reframe and flip).
    formData.append('manual_blurs', JSON.stringify(blurBoxes.map((b) => [b.x, b.y, b.w, b.h])));
    if (JSON.stringify(captionStyle) !== JSON.stringify(DEFAULT_CAPTION_STYLE)) formData.append('caption_style', JSON.stringify(captionStyle));
    formData.append('resolution', resolution);
    formData.append('device_render', !!(useDevice && deviceCap?.ok && filmMode !== 'story'));   // a story recap is drawn by the server
    // Why the server renders (admin Video details): 'on', 'unticked' (the user turned it off), 'unsupported' (the device test failed, box hidden), 'checking' (test not finished yet)
    formData.append('device_check', JSON.stringify({
      state: !deviceCap ? 'checking' : !deviceCap.ok ? 'unsupported' : useDevice ? 'on' : 'unticked',
      reason: deviceCap?.reason || '', fps: deviceCap?.fps ?? null, cores: deviceCap?.cores ?? null, memory: deviceCap?.memory ?? null,
    }));
    setDeviceJob(!!(useDevice && deviceCap?.ok && filmMode !== 'story'));
    formData.append('aspect', aspect);
    formData.append('fit_mode', fitMode);
    formData.append('pan_x', pan.x);
    formData.append('pan_y', pan.y);
    formData.append('fit_translation', fitTranslation);
    formData.append('keep_background', keepBackground);
    formData.append('mode', filmMode);
    formData.append('output', filmMode === 'story' ? 'dub' : (outputKind === 'subtitles' ? 'subtitles' : 'dub'));
    if (filmMode === 'story') formData.append('story_minutes', storyMinutes);
    if (filmMode === 'full') formData.append('background', bgMode);
    formData.append('emotion', emotionOn && !gpuVoice);
    formData.append('soft_music', softMusic && !bgMusic);
    if (bgMusic) {
      formData.append('bg_music', bgMusic);
      if (bgMusicVolume != null) formData.append('bg_music_volume', bgMusicVolume);
    }

    let laOutcome = 'done';
    try {
      if (useLong) { await runLongVideo(formData); return; }
      const bgUpload = bgUploadAvailable() && formData.has('video_file');
      const uploadId = bgUpload ? (earlyUploadId || newUploadId()) : null;
      if (!laActive()) await laStart({ title: laTitle, kind: filmMode, uploadId });   // lock screen card / progress notification (liveActivity.js)
      setUpload(0);
      setProgress({ pct: 0, stage: tr('Uploading') });
      const controller = new AbortController();
      uploadAbort.current = controller;
      let started;
      try {
        if (bgUpload) {
          // phone app: the native uploader keeps sending when the app goes to the background or is closed
          started = await sendInBackground(formData, uploadId);
        } else {
        ({ data: started } = await axios.post(`${API_BASE}/api/jobs`, formData, {
          signal: controller.signal,
          onUploadProgress: (e) => e.total && setUpload(Math.round((100 * e.loaded) / e.total)),
        }));
        }
      } catch (error) {
        if (cancelled.current || error.name === 'CanceledError' || error.code === 'ERR_CANCELED') throw Object.assign(new Error('Cancelled'), { cancelled: true });
        throw error;
      } finally {
        uploadAbort.current = null;
      }
      setUpload(null);
      setProgress({ pct: 0, stage: tr('Queued') });
      if (!laActive()) await laStart({ title: laTitle, kind: filmMode, jobId: started.job_id });
      await followJob(started.job_id);
    } catch (error) {
      // lost contact with the server while it keeps working: the card stays and the server finishes it (never a false "failed")
      laOutcome = error?.offline ? '' : error?.cancelled || cancelled.current ? 'cancelled' : 'failed';
      showError(error);
    } finally {
      if (laActive() && laOutcome) laEnd(laOutcome);
      setLoading(false);
      setUpload(null);
      refreshAccount();
      setUsageKey((k) => k + 1);
    }
  };

  const cancelJob = async () => {
    cancelled.current = true;
    uploadAbort.current?.abort();      // stop an upload that is still sending (the video was never created)
    try { prepareCancel.current?.(); } catch (e) { /* not running */ }
    pollAbort.current?.abort();
    if (activeRenderSignal.current) activeRenderSignal.current.aborted = true;
    if (activeLong.current) {
      try { await axios.post(`${API_BASE}/api/long/${activeLong.current}/cancel`); } catch (e) { /* the loop stops anyway */ }
      activeLong.current = '';
    }
    if (activeJob.current) {
      try { await axios.post(`${API_BASE}/api/jobs/${activeJob.current}/cancel`); } catch (e) { /* the loop below stops anyway */ }
    }
  };

  // Every error notice the user SEES is reported to the server (admin Video details "Phone side" + an alert to the owner), with the real
  // cause, so a video that is Done on the server but failed on the phone is visible to the admin (2026-12-13). Never throws.
  const reportShown = (shownText, error, where, jobIdHint) => {
    try {
      const cause = error ? [error.code, error.message, typeof error.response?.data?.detail === 'string' ? error.response.data.detail : '']
        .filter(Boolean).join(' | ').slice(0, 300) : '';
      axios.post(`${API_BASE}/api/client-errors`, { job_id: jobIdHint || activeJob.current || null, shown: String(shownText).slice(0, 400),
        cause, status: error?.response?.status || null, where: where || (activeJob.current ? 'follow' : 'upload') }).catch(() => {});
    } catch (e) { /* reporting must never break the app */ }
  };

  const showError = (error, where) => {
    if (error.cancelled) {
      setErrorMessage('');
      setNotes(resultVideoUrl ? tr('Cancelled. Your previous video is unchanged.') : '');
      return;
    }
    if (error.offline) {
      setErrorMessage(tr('We lost contact with the server. Your video is still being made: you will find it in Library when it is ready.'));
      reportShown('We lost contact with the server. Your video is still being made: you will find it in Library when it is ready.', error, where || error.where);
      return;
    }
    console.error('Processing error:', error);
    // Users get calm notices, never raw errors: texts written for users (limits, busy, paused) come through; anything else (network, 500, code errors) is a generic notice. The admin sees the real error in the job log.
    const status = error.response?.status;
    const detail = error.response?.data?.detail;
    const userText = typeof detail === 'string' && [400, 402, 403, 413, 429, 503].includes(status) ? detail : (!error.response && error.message && /busy|refunded|minutes|credits/i.test(error.message) ? error.message : '');
    const shown = isNative ? userText.replace(/\s*Please top up (?:minutes|credits) to make it\./, '') : userText;   // the store app has no top-up: no call to buy
    const generic = 'We could not complete this just now. Our team has been notified. Please try again a little later.';
    setErrorMessage(shown ? trs(shown) : tr(generic));
    reportShown(shown || generic, error, where || error.where);
  };

  // A video drawn on this device is kept in two places for the keeping time: this browser's storage (opens at once, no download)
  // and the server (so "My videos" works on other devices and after the browser cleared its storage).
  const [copyNote, setCopyNote] = useState('');
  const [reviewJob, setReviewJob] = useState('');   // id of the finished video the optional star rating is offered for ('' = none)
  const uploadDeviceVideo = async (id, blob) => {
    if (!sessionAlive.current) return;
    try {
      const form = new FormData();
      form.append('video', blob, `recat_${id}.mp4`);
      await axios.post(`${API_BASE}/api/jobs/${id}/device-video`, form, {
        onUploadProgress: (e) => { if (e.total) setCopyNote(tr('Saving a copy to Library: {n}%', { n: Math.round((e.loaded / e.total) * 100) })); },
      });
      await markUploaded(id);
      setCopyNote(tr('Saved to Library.'));
      setUsageKey((k) => k + 1);
    } catch (e) {
      setCopyNote(tr('The copy for Library could not be uploaded. Download the video now to keep it.'));
    }
  };
  const keepDeviceVideo = async (id, blob) => {
    setCopyNote(tr('Saving a copy to Library: {n}%', { n: 0 }));
    await saveVideo(id, blob);
    if (sessionAlive.current) await uploadDeviceVideo(id, blob);
  };

  // Draw the video on this device from the server's plan. Returns the video's blob URL, or null after handing the job to the server.
  const finishOnDevice = async (job, result, source = videoFile, logo = customLogo) => {   // source / logo: from Library, downloaded again
    const signal = { aborted: false };
    activeRenderSignal.current = signal;
    // Phones and tablets suspend a hidden page (the decoder dies), so the render is stopped and the server takes over.
    // A computer keeps a hidden tab running: there the render simply continues (2026-11-15: a Windows PC lost two renders to a tab switch).
    const handheld = /iPhone|iPad|iPod|Android/i.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
    const onHide = () => { if (document.hidden && handheld) signal.aborted = true; };   // iOS pauses the page in the background: the decoder dies
    let lock = null, ok = false, error = '', stats = null;
    const t0 = Date.now();
    try {
      if (!source) throw new Error('The original video is not on this device any more');
      setDeviceJob(true);
      setProgress({ pct: 0, device: true, stage: tr('Making the picture on your device: keep this screen open') });
      document.addEventListener('visibilitychange', onHide);
      try { lock = await navigator.wakeLock?.request('screen'); } catch (e) { /* optional */ }
      const audioResponse = await fetch(absUrl(result.audio_url));
      if (!audioResponse.ok) throw new Error(`Audio download failed (${audioResponse.status})`);
      const audioBlob = await audioResponse.blob();
      const { renderFromPlan } = await loadDeviceRender();
      const run = () => renderFromPlan(source, result.device_plan, audioBlob, logo, {
        signal,
        onProgress: (p) => { if (cancelled.current) signal.aborted = true; setProgress({ pct: Math.round(p * 100), device: true, stage: tr('Making the picture on your device: keep this screen open') }); },
      });
      let out;
      try { out = await run(); } catch (e) { if (signal.aborted) throw e; out = await run(); }   // the first run after choosing a file sometimes fails once
      ok = true; stats = out.stats;
      axios.post(`${API_BASE}/api/jobs/${job.id}/device-log`, { ok: true, seconds: stats.seconds, speed: stats.speed, info: { cores: deviceCap?.cores, memory: deviceCap?.memory, fps: deviceCap?.fps, ua: deviceCap?.ua, decode_s: stats.decodeSeconds, draw_s: stats.drawSeconds, encode_s: stats.encodeSeconds, frames: stats.frames, samples: stats.samples, source: stats.source, output: stats.output } }).catch(() => {});
      keepDeviceVideo(job.id, out.blob);   // not awaited: the result is shown at once, the copies are saved behind it
      return URL.createObjectURL(out.blob);
    } catch (e) {
      if (cancelled.current) { const err = new Error('Cancelled'); err.cancelled = true; throw err; }
      error = String(e?.message || e).slice(0, 300);
    } finally {
      if (activeRenderSignal.current === signal) activeRenderSignal.current = null;
      document.removeEventListener('visibilitychange', onHide);
      try { await lock?.release(); } catch (e) { /* ignore */ }
    }
    // fallback: the same video, rendered by the server (voice clips are cached, nothing is charged)
    axios.post(`${API_BASE}/api/jobs/${job.id}/device-log`, { ok: false, error, fell_back: true, seconds: (Date.now() - t0) / 1000, info: { cores: deviceCap?.cores, memory: deviceCap?.memory, fps: deviceCap?.fps, ua: deviceCap?.ua } }).catch(() => {});
    setDeviceJob(false);
    setProgress({ pct: 0, stage: tr('Your device could not make it, so the server is doing it') });
    let copyId;
    try { copyId = await renderOnServer(job.id, result); } catch (e) { if (e && typeof e === 'object') e.where = e.where || 'fallback'; throw e; }
    await followJob(copyId);
    return null;
  };

  // The same video drawn by the server instead of a device (free, once per video: backend main.rerender `fallback`): voice clips are cached.
  const renderOnServer = async (id, result) => {
    const lines = (result.project?.segments || []).map((g) => ({ id: g.id, start: g.start, text: g.text, source_text: g.source_text || '', tempo: g.tempo || null, speaker: g.speaker || null }));
    // Asked again when the answer is lost (2026-12-13: iOS cut this request while the app was in the background, the server had already
    // started the copy and finished it, but the app said "could not complete"). Safe: the server returns the copy it already started.
    for (let tries = 1; ; tries++) {
      try {
        const { data } = await axios.post(`${API_BASE}/api/jobs/${id}/rerender`, { segments: lines, device_render: false, fallback: true });
        return data.job_id;
      } catch (error) {
        if (cancelled.current) throw Object.assign(new Error('Cancelled'), { cancelled: true });
        const st = error.response?.status;
        if (st && st < 500 && st !== 429) throw error;   // a real answer (e.g. the video changed): show it
        if (tries >= 8) throw Object.assign(new Error('offline'), { offline: true });   // Library offers "Get my video" later
        await new Promise((resolve) => setTimeout(resolve, Math.min(10000, 1500 * tries)));
      }
    }
  };

  // Poll a job until it finishes, then show its result (used for new videos and for editor re-renders).
  const followJob = async (id) => {
    rememberFollowedJob(id);   // a page reload (OTA, iOS freeing memory) can pick it up again
    try { await followJobLoop(id); } finally { forgetFollowedJob(id); }
  };
  const followJobLoop = async (id) => {
    let job;
    activeJob.current = id;
    laFollowJob(id);
    const stopped = () => Object.assign(new Error('Cancelled'), { cancelled: true });
    let misses = 0;
    if (cancelled.current) { if (sessionAlive.current) await cancelJob(); throw stopped(); } // Cancel was pressed while the job was being created
    do {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      if (cancelled.current) throw stopped();
      const controller = new AbortController();
      pollAbort.current = controller;
      try { ({ data: job } = await axios.get(`${API_BASE}/api/jobs/${id}`, { signal: controller.signal })); misses = 0; }
      catch (error) {
        if (cancelled.current) throw stopped();
        // a dropped connection, the app waking up, a server restart: keep asking (owner, 2026-12-08: one failed check showed an error
        // while the server finished the video). Only a real answer (401/403/404) or ~5 minutes without any answer stops it.
        const st = error.response?.status;
        if (st && st < 500 && st !== 429) throw error;
        if (++misses > 100) throw Object.assign(new Error('offline'), { offline: true });
        if (pollAbort.current === controller) pollAbort.current = null;
        await new Promise((resolve) => setTimeout(resolve, Math.min(10000, 1000 * misses)));
        job = { status: 'running', progress: progress.pct || 0 };
        continue;
      }
      finally { if (pollAbort.current === controller) pollAbort.current = null; }
      if (!sessionAlive.current || cancelled.current) throw stopped();
      const waiting = job.status === 'queued' && job.queue_position
        ? (job.eta_seconds
          ? tr('Waiting in line: you are #{n}, about {m} min', { n: job.queue_position, m: Math.max(1, Math.ceil(job.eta_seconds / 60)) })
          : tr('Waiting in line: you are #{n}, starting soon', { n: job.queue_position }))
        : job.stage;
      setProgress({ pct: job.progress, stage: waiting, eta: job.status === 'running' && Number.isFinite(job.eta_seconds) ? job.eta_seconds : null, over: !!job.eta_over,
        queued: job.status === 'queued', queuePos: job.queue_position || null });
    } while (job.status === 'running' || job.status === 'queued');

    if (job.status === 'cancelled') throw stopped();
    if (job.status === 'error') throw new Error(job.error);
    const result = job.result;
    if (result.expired) throw new Error(tr('This result has expired. Please generate it again.'));
    if (result.device_plan) {   // the server made the sound + a plan: this device draws the picture (any problem -> the server renders instead)
      const done = await finishOnDevice(job, result);
      if (!done) return;   // fell back: a new server job is being followed
      showFinished(job, result, done);
      return;
    }
    showFinished(job, result, null);
  };

  // A finished video on screen (server video, or the blob URL a device render made).
  const showFinished = (job, result, deviceUrl) => {
    if (deviceUrl) {
      lastDevice.current = true;
      setResultVideoUrl(deviceUrl); setResultDownloadUrl(deviceUrl);
    } else {
      lastDevice.current = false;
      setResultVideoUrl(absUrl(result.video_url));
      setResultDownloadUrl(absUrl(result.download_url));
    }
    setSubtitleUrl(absUrl(result.subtitle_url));
    setTimeline(result.timeline.filter((scene) => scene.text));
    setProject(result.project || null);
    setBgKept(!!result.background_kept);
    setJobId(job.id);
    setReviewJob(job.review_wanted && !reviewSkipped(job.id) ? job.id : '');
    setNotes(
      [
        result.subtitles_detected ? tr('Source subtitles detected and blurred.') : tr('No source subtitles found, nothing blurred.'),
        keepBackground && outputKind !== 'subtitles' && !result.background_kept ? tr('Background music separation failed; voice-only audio.') : '',
        ...(result.warnings || []).map(trs),
      ].filter(Boolean).join(' ')
    );
  };

  const applyEdits = async (lines, speakerVoices, blurWindows, captionStyle, voiceType) => {
    let laOutcome = 'done';
    cancelled.current = false;
    activeJob.current = '';
    setLoading(true);
    setErrorMessage('');
    setNotes('');
    setCopyNote('');
    try {
      const { data } = await axios.post(`${API_BASE}/api/jobs/${jobId}/rerender`, { segments: lines, speaker_voices: speakerVoices || undefined, blur_windows: blurWindows || undefined, caption_style: captionStyle || undefined, voice_type: voiceType || undefined, ...finish, device_render: lastDevice.current && !!videoFile });
      setProgress({ pct: 0, stage: tr('Queued') });
      await laStart({ title: videoFile?.name || tr('Your video'), kind: 'edit', jobId: data.job_id });
      await followJob(data.job_id);
    } catch (error) {
      laOutcome = error?.cancelled || cancelled.current ? 'cancelled' : 'failed';
      showError(error, 'edit');
    } finally {
      if (laActive()) laEnd(laOutcome);
      setLoading(false);
    }
  };

  // Open a finished video from "My videos": the same preview, download and editor as right after rendering.
  const openJob = async (id) => {
    try {
      const { data: job } = await axios.get(`${API_BASE}/api/jobs/${id}`);
      const result = job.result;
      setDeviceJob(false);
      setCopyNote('');
      const local = result?.device_plan ? await loadVideo(id) : null;   // made on this device: its copy is in this browser
      if (result?.device_plan && !local && !result.video_url) {
        // made for a device that never drew the picture (the app was closed while the server worked): the server draws it now, free
        if (!result.project?.segments?.length) { setErrorMessage(tr('This video was made on another device and its copy did not reach the server. Upload the video again to make it again.')); setView('create'); return; }
        setView('create'); setErrorMessage(''); setNotes('');
        cancelled.current = false; activeJob.current = '';
        setLoading(true); setResultVideoUrl(''); setTimeline([]); setProject(null);
        setProgress({ pct: 0, queued: true, stage: tr('The server is finishing your video') });
        setNotes(tr('Started: the server is finishing this video now, at no extra charge. You can leave the app: it will be in Library when ready.'));
        window.scrollTo?.({ top: 0 });
        let laOutcome = 'done';
        try {
          const newId = await renderOnServer(id, result);
          await laStart({ title: job.title || videoTitle(''), kind: 'recap', jobId: newId });   // lock screen card / progress notification for it too
          await followJob(newId);
        } catch (e) {
          laOutcome = e?.offline ? '' : e?.cancelled ? 'cancelled' : 'failed';
          showError(e, 'fallback');
        } finally { if (laActive() && laOutcome) laEnd(laOutcome); setLoading(false); refreshAccount(); setUsageKey((k) => k + 1); }
        return;
      }
      if (!result || (result.expired && !local)) { setErrorMessage(tr('This result has expired. Please generate it again.')); setView('create'); return; }
      setErrorMessage('');
      if (local) {
        const url = URL.createObjectURL(local.blob);
        setResultVideoUrl(url); setResultDownloadUrl(url);
        if (!result.video_url) uploadDeviceVideo(id, local.blob);   // the upload did not finish last time: try again now
      } else {
        setResultVideoUrl(absUrl(result.video_url));
        setResultDownloadUrl(absUrl(result.download_url));
      }
      lastDevice.current = false;
      setSubtitleUrl(absUrl(result.subtitle_url));
      setTimeline((result.timeline || []).filter((scene) => scene.text));
      setProject(result.project || null);
      setBgKept(!!result.background_kept);
      setJobId(job.id);
      setReviewJob(job.review_wanted && !reviewSkipped(job.id) ? job.id : '');
      setNotes((result.warnings || []).map(trs).join(' '));
      setView('create');
      window.scrollTo?.({ top: 0 });
    } catch (e) {
      setErrorMessage(tr('We could not complete this just now. Our team has been notified. Please try again a little later.'));
      reportShown('We could not complete this just now. Our team has been notified. Please try again a little later.', e, 'open', id);
      setView('create');
    }
  };

  // Library: draw a device video on this phone AGAIN, free (owner, 2026-12-13): the server's part is done and paid; only the picture is
  // missing. The original upload is downloaded from the server (the phone may not have the file any more), then the same plan is drawn.
  // If the phone fails again, the server makes it (free, once) as before.
  const fetchWithProgress = async (url, onPct) => {
    const res = await fetch(url);
    if (!res.ok) throw Object.assign(new Error(`Download failed (${res.status})`), { response: { status: res.status } });
    const total = Number(res.headers.get('content-length')) || 0;
    if (!res.body || !total) return res.blob();
    const reader = res.body.getReader();
    const parts = [];
    let got = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (cancelled.current) { reader.cancel().catch(() => {}); throw Object.assign(new Error('Cancelled'), { cancelled: true }); }
      parts.push(value); got += value.length;
      onPct(Math.min(100, Math.round((100 * got) / total)));
    }
    return new Blob(parts, { type: res.headers.get('content-type') || 'video/mp4' });
  };
  const redrawOnDevice = async (id) => {
    setView('create'); setErrorMessage(''); setNotes(''); setCopyNote('');
    cancelled.current = false; activeJob.current = id;
    setLoading(true); setResultVideoUrl(''); setTimeline([]); setProject(null);
    setProgress({ pct: 0, device: true, stage: tr('Getting the original video: {n}%', { n: 0 }) });
    window.scrollTo?.({ top: 0 });
    try {
      const { data: job } = await axios.get(`${API_BASE}/api/jobs/${id}`);
      const result = job.result;
      if (!result?.device_plan || result.expired) throw Object.assign(new Error('not a device video'), { response: { status: 400, data: { detail: 'This result has expired. Please generate it again.' } } });
      const { data: link } = await axios.get(`${API_BASE}/api/jobs/${id}/source-link`);
      const blob = await fetchWithProgress(absUrl(link.url), (n) => setProgress({ pct: n, device: true, stage: tr('Getting the original video: {n}%', { n }) }));
      const source = new File([blob], 'source.mp4', { type: blob.type || 'video/mp4' });
      let logo = null;
      if (link.logo_url) {
        try { const lb = await fetchWithProgress(absUrl(link.logo_url), () => {}); logo = new File([lb], 'logo.png', { type: lb.type || 'image/png' }); } catch (e) { /* drawn without the logo */ }
      }
      const done = await finishOnDevice(job, result, source, logo);
      if (done) showFinished(job, result, done);   // null = the phone failed and the server is making it (followed inside)
    } catch (e) {
      showError(e, 'device');
    } finally { setLoading(false); refreshAccount(); setUsageKey((k) => k + 1); }
  };

  // A tapped notification (phone push, browser push, or a /?open= link from the browser's service worker) opens its page.
  const openFromPush = useRef(null);
  openFromPush.current = (d) => {
    if (!d?.open) return;
    if (d.open === 'notifications') setView('notifications');
    else if (d.open === 'job' && d.job_id) openJob(d.job_id);
    else if (d.open === 'job' || d.open === 'history') setView('history');
    else return;
    refreshUnread();
  };
  useEffect(() => {
    if (!account?.email) return undefined;
    const fromUrl = takeOpenFromUrl();
    if (fromUrl) openFromPush.current(fromUrl);
    const on = (e) => openFromPush.current(e.detail);
    window.addEventListener('recat-open', on);
    const stop = listenServiceWorker();
    return () => { window.removeEventListener('recat-open', on); stop(); };
  }, [account?.email]);

  // One "back" for the Android back button / back swipe and the iPhone left-edge swipe: closes what is on top, then a screen inside the page
  // (a tool in Studio Tools: backStack.js), then goes back to Create / the previous step. -> false when there is nowhere to go back to.
  const goBack = () => {
    if (window.__recatCloseOverlay) window.__recatCloseOverlay();   // a full-screen viewer (e.g. thumbnail samples)
    else if (showDelete) setShowDelete(false);
    else if (showLibrary) setShowLibrary(false);
    else if (menuOpen) setMenuOpen(false);
    else if (runBack()) { /* a screen inside the page went back */ }
    else if (view === 'notifications') setView('profile');
    else if (view !== 'create') setView('create');
    else if (step > 1) setStep((n) => n - 1);
    else return false;
    window.scrollTo?.({ top: 0 });
    return true;
  };
  const goBackRef = useRef(goBack);
  goBackRef.current = goBack;
  useEffect(() => {
    if (!isNative || Capacitor.getPlatform() !== 'android' || !token) return undefined;
    let disposed = false;
    let handle;
    CapacitorApp.addListener('backButton', () => {
      if (!goBackRef.current()) CapacitorApp.minimizeApp().catch(() => {});
    }).then((listener) => { if (disposed) listener.remove(); else handle = listener; }).catch(() => {});
    return () => { disposed = true; handle?.remove(); };
  }, [token]);
  // iPhone app: swipe from the left edge = back (a small arrow follows the finger)
  const [edgeDrag, setEdgeDrag] = useState(0);
  useEffect(() => {
    if (!isNative || Capacitor.getPlatform() !== 'ios' || !token) return undefined;
    return edgeSwipe(() => goBackRef.current(), setEdgeDrag);
  }, [token]);
  // Phone app: pull the page down to refresh (credits, Library, notifications, usage), like Facebook; the page is NOT reloaded, so a video
  // being made or an open editor stays as it is.
  const [pullDrag, setPullDrag] = useState(0);
  const [pullBusy, setPullBusy] = useState(false);
  const [pullKey, setPullKey] = useState(0);
  const pullBlocked = useRef(false);
  pullBlocked.current = menuOpen || showDelete || splash || pullBusy;
  const pullFns = useRef(null);
  pullFns.current = { refreshAccount, refreshUnread };   // the newest ones (the listener is set up once per sign-in)
  useEffect(() => {
    if (!isNative || !token) return undefined;
    return pullToRefresh({
      canStart: () => !pullBlocked.current,
      onDrag: setPullDrag,
      onRefresh: async () => {
        setPullBusy(true);
        const t0 = Date.now();
        try {
          await Promise.allSettled([pullFns.current.refreshAccount()]);
          pullFns.current.refreshUnread();
          setUsageKey((k) => k + 1);   // Library, Profile, Usage reload
          setPullKey((k) => k + 1);    // Notifications reload
        } finally {
          setTimeout(() => setPullBusy(false), Math.max(0, 600 - (Date.now() - t0)));   // the spinner shows long enough to be seen
        }
      },
    });
  }, [token]);

  if (!token) return <AuthScreen onAuth={onAuth} notice={notice} />;

  // the admin turned maintenance mode on: the Create page shows a notice instead of the form (a video in progress or just finished stays on screen)
  const maintenance = !!queue?.maintenance && !loading && !resultVideoUrl;
  // the lighter switch (admin "Pause uploads"): the whole app stays open, only new videos cannot be started (notice + Generate off)
  const uploadPause = !!queue?.upload_pause && !queue?.maintenance;

  const makeInvite = async () => { const { data } = await axios.post(`${API_BASE}/api/referral/mine`); setAccount((a) => (a ? { ...a, my_invite: data } : a)); };
  return (
    <Shell view={view} setView={setView} badges={{ profile: unread }} menuOpen={menuOpen} onMenuChange={setMenuOpen} account={account} onLogout={() => logout()} onDeleteAccount={() => setShowDelete(true)}
      onInvite={makeInvite}>
      {showDelete && <DeleteAccountDialog apiBase={API_BASE} noPassword={account?.google?.has_password === false} onClose={() => setShowDelete(false)} onDeleted={() => { setShowDelete(false); logout(tr('Your account was deleted. Thank you for using Recat.')); }} />}
      {splash && <Splash onDone={() => setSplash(false)} />}
      {edgeDrag > 8 && (
        <div aria-hidden="true" className="pointer-events-none fixed left-0 top-1/2 z-[60] -translate-y-1/2" style={{ transform: `translate(${Math.min(edgeDrag, 90) * 0.5 - 20}px, -50%)`, opacity: Math.min(1, edgeDrag / 80) }}>
          <div className={`flex h-10 w-10 items-center justify-center rounded-full text-lg font-bold shadow-pop ${edgeDrag > 80 ? 'bg-violet-500 text-white' : 'bg-white text-violet-600'}`}>←</div>
        </div>
      )}
      {(pullDrag > 0 || pullBusy) && (
        <div aria-hidden={!pullBusy} role={pullBusy ? 'status' : undefined} aria-label={pullBusy ? tr('Refreshing') : undefined}
          className="pointer-events-none fixed inset-x-0 z-[60] flex justify-center"
          style={{ top: `calc(var(--safe-top) + ${pullBusy ? 56 : Math.max(0, pullDrag - 14)}px)`, opacity: pullBusy ? 1 : Math.min(1, pullDrag / PULL_TRIGGER) }}>
          <div className={`flex h-10 w-10 items-center justify-center rounded-full bg-white text-lg font-bold shadow-pop ${pullBusy || pullDrag >= PULL_TRIGGER ? 'text-violet-600' : 'text-violet-300'}`}>
            <span className={pullBusy ? 'animate-spin' : ''} style={pullBusy ? undefined : { display: 'inline-block', transform: `rotate(${pullDrag * 3}deg)` }}>↻</span>
          </div>
        </div>
      )}
      {dragOver && view === 'create' && (
        <div className="fixed inset-0 z-50 pointer-events-none flex items-center justify-center bg-ink/80 p-6 text-white">
          <div className="rounded-3xl border-4 border-dashed border-violet-400 bg-violet-500/10 px-8 py-10 text-center">
            <div className="text-4xl mb-3" aria-hidden="true">🎬</div>
            <p className="text-lg font-semibold text-ink">{loading ? tr('A video is being made. Please wait until it is finished.') : tr('Drop the video here')}</p>
          </div>
        </div>
      )}
      {showLibrary && (
        <VoiceLibrary voices={voices} looks={looks} selected={voiceType} playing={playing} onPlay={playSample}
          onSelect={(v) => { setVoiceType(v.name); setVoiceGender(v.gender); }} onClose={() => setShowLibrary(false)} apiBase={API_BASE} />
      )}
      {view === 'create' && maintenance && (
        <div className="max-w-3xl mx-auto rounded-[2rem] border border-white bg-white p-8 sm:p-12 text-center shadow-card animate-rise">
          {/* the owner's sticker (docs/Chibi Cat Under Construction Sticker.png, cropped; no words in it, so ours are translated) */}
          <img src="/recat-maintenance.webp" alt="" aria-hidden="true" draggable={false} className="mx-auto w-full max-w-[17rem] sm:max-w-xs select-none animate-floaty" />
          <h1 className="mt-4 text-2xl sm:text-3xl font-bold text-ink">{tr('Under Maintenance')}</h1>
          <p className="mt-2 text-sm sm:text-base text-ink-soft">{tr('Please try again later.')}</p>
        </div>
      )}
      <div ref={createPageRef} className={view === 'create' && !maintenance ? '' : 'hidden'}>
      {/* top banner: our own "What are we recapping today?" card first, then the pictures the admin posted (Posts), swiped sideways.
          Every slide is 16:9, the shape the admin uploads. */}
      {uploadPause && (
        <div className="max-w-3xl mx-auto mb-4 flex items-center gap-3 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-amber-900 animate-rise" data-testid="upload-pause">
          <img src="/recat-maintenance.webp" alt="" aria-hidden="true" draggable={false} className="h-14 w-14 shrink-0 select-none object-contain" />
          <span className="min-w-0"><b className="block text-sm">{tr('Under Maintenance')}</b><span className="text-sm">{tr('Please try again later.')}</span></span>
        </div>
      )}
      <PlanEndNotice account={account} className="max-w-3xl mx-auto mb-4" />
      {(() => {   // Free plan: videos need the user's own working Gemini key (user_keys.py); say so before they set up a video
        const k = account?.gemini_key;
        if (!k?.needed || (k.activated !== false && k.set && k.status === 'ok' && !k.blocked)) return null;
        const endedOn = k.ended_at ? new Date(k.ended_at).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' }) : '';
        const text = k.activated === false ? (k.ended_at
            ? (hasCredits ? tr('Your Free month ended on {d}. Videos use your bought credits. Contact the admin to renew it.', { d: endedOn })
              : tr('Your Free month ended on {d}. Contact the admin to renew it.', { d: endedOn }))
            : hasCredits ? tr('Your Free plan is not active yet. Videos use your bought credits.')
            : tr('Your Free plan is not active yet. Contact the admin to activate it.'))
          : !k.set ? tr('On the Free plan, videos are made with your own Gemini API key. Please add it in Profile first.')
          : k.blocked ? tr("Your Gemini API key has used today's free requests. Please try again after it resets.")
          : tr('Your Gemini API key did not work the last time it was tested. Please test it again or add a new one in Profile.');
        return (
          <div className="max-w-3xl mx-auto mb-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900" data-testid="gemini-key-notice">
            <span className="min-w-0 flex-1">{text}</span>
            <button type="button" onClick={() => setView('profile')} className="shrink-0 rounded-full bg-violet-500 px-4 py-2 text-xs font-semibold text-white">{tr('Add API key')}</button>
          </div>
        );
      })()}
      <PostBanner apiBase={API_BASE} className={`max-w-3xl mx-auto mb-5 ${step > 1 ? 'hidden' : ''}`}>
        <div className="relative flex h-full w-full flex-col justify-center overflow-hidden bg-gradient-to-br from-violet-500 via-purple-400 to-pink-300 p-5 pr-32 sm:p-10 sm:pr-64 text-white">
          <div aria-hidden="true" className="pointer-events-none absolute -right-10 -top-16 h-56 w-56 sm:h-96 sm:w-96 rounded-full border border-white/20" />
          <div aria-hidden="true" className="pointer-events-none absolute -right-24 -top-28 h-80 w-80 sm:h-[34rem] sm:w-[34rem] rounded-full border border-white/15" />
          <div aria-hidden="true" className="pointer-events-none absolute left-1/3 -bottom-8 h-20 w-40 rounded-full bg-white/15 blur-xl animate-drift" />
          <span className="self-start rounded-full bg-white/90 px-3 py-1 text-xs font-semibold text-violet-600">Recat Studio</span>
          <h1 className="mt-3 text-xl sm:text-4xl font-bold leading-tight">{tr('What are we recapping today?')}</h1>
          <p className="mt-1 sm:mt-3 text-xs sm:text-base text-white/85">{tr('Drop in a video and Recat turns it into Burmese.')}</p>
          <Mascot className="absolute right-2 sm:right-10 bottom-2 sm:bottom-8 h-28 w-28 sm:h-56 sm:w-56 drop-shadow-xl" />
        </div>
      </PostBanner>
      <div className="max-w-3xl mx-auto bg-white border border-white rounded-[2rem] p-5 sm:p-7 shadow-card animate-rise [animation-delay:80ms]">

        {blockedSeconds > 0 && (
          <div role="alert" className="mb-5 rounded-2xl border-2 border-amber-400/70 bg-amber-500/10 p-4 flex gap-3 animate-[selectIn_200ms_ease-out]">
            <span className="text-2xl leading-none" aria-hidden="true">⚠️</span>
            <div className="min-w-0 text-sm text-amber-700 space-y-1">
              <p className="font-semibold">{tr('Your uploads are paused for now')}</p>
              <p>{tr('Your last 5 videos did not finish (failed or cancelled), so new videos are paused to keep the service stable. Please try again in about {t}. Our admin has been notified.', { t: blockedSeconds >= 3600 ? tr('{h} h {m} min', { h: Math.floor(blockedSeconds / 3600), m: Math.ceil((blockedSeconds % 3600) / 60) }) : tr('{m} min', { m: Math.max(1, Math.ceil(blockedSeconds / 60)) }) })}</p>
              {unlockReq?.status === 'pending' && <p role="status" className="font-medium">{tr('Your request was sent. The admin will review it and you can continue as soon as it is approved.')}</p>}
              {unlockReq?.status === 'rejected' && (
                <p role="status" className="font-medium">{tr('The admin reviewed your request and did not unlock it. Please wait until the pause ends.')}{unlockReq.admin_note ? ` ${unlockReq.admin_note}` : ''}</p>
              )}
              {!unlockReq && (
                <div className="pt-1 space-y-2">
                  <p>{tr('Think it was not your fault? Ask the admin to review it so you can continue now.')}</p>
                  <input value={unlockNote} maxLength={300} onChange={(e) => setUnlockNote(e.target.value)} placeholder={tr('Add a short note (optional)')}
                    className="w-full rounded-xl border border-amber-300 bg-white px-3 py-2 text-ink outline-none focus:border-amber-500" />
                  <button type="button" onClick={askForReview} disabled={unlockBusy}
                    className="rounded-xl bg-amber-500 px-4 py-2 font-semibold text-white shadow-card hover:bg-amber-600 disabled:opacity-50">{unlockBusy ? tr('Sending…') : tr('Ask the admin to review')}</button>
                  {unlockErr && <p className="text-rose-600">{unlockErr}</p>}
                </div>
              )}
            </div>
          </div>
        )}
        {blockedSeconds <= 0 && justUnlocked && (
          <div role="status" className="mb-5 rounded-2xl border-2 border-emerald-400/70 bg-emerald-500/10 p-4 text-sm font-medium text-emerald-700">{tr('The admin approved your request. You can upload videos again.')}</div>
        )}
        <form ref={formRef} onSubmit={handleGenerateRecap} className="flex flex-col gap-6 scroll-mt-20">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <PresetPicker presets={presets} active={activePreset} onPick={(p) => { applyPreset(p); setPrevNote(false); }} onClear={() => setActivePreset('')} onManage={() => setView('presets')} />
            {prevSettings && (
              <button type="button" onClick={usePrevious} disabled={loading}
                className="flex items-center gap-2 rounded-2xl border border-violet-200 bg-white px-3.5 py-2 text-sm font-semibold text-violet-600 shadow-card hover:bg-violet-50 disabled:opacity-50">
                <svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5M12 7v5l3 2" /></svg>
                {tr('Use previous settings')}
              </button>
            )}
            {prevNote && <span role="status" className="text-xs text-emerald-700">{tr('Settings from your last video are applied.')}</span>}
          </div>
          {/* Phones: the form is split into 4 steps (one on screen at a time, free to jump); wide screens show everything */}
          <ol className="flex items-center gap-1.5" aria-label={tr('Steps')}>
            {STEP_NAMES.map((name, i) => {
              const n = i + 1; const on = step === n; const done = n < step;
              return (
                <li key={name} className={on ? 'flex-[2.2] min-w-0' : 'flex-1 min-w-0'}>
                  <button type="button" onClick={() => goStep(n)} aria-current={on ? 'step' : undefined}
                    className={`w-full flex items-center justify-center gap-1.5 rounded-full px-2 py-2 text-xs font-semibold transition-all duration-300 ${on ? 'bg-violet-500 text-white shadow-pop' : done ? 'bg-violet-100 text-violet-600' : 'bg-page text-ink-faint border border-violet-100'}`}>
                    <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] ${on ? 'bg-white/25' : done ? 'bg-violet-500 text-white' : 'bg-violet-100 text-ink-soft'}`}>{done ? '✓' : n}</span>
                    <span className={`truncate ${on ? '' : 'max-sm:hidden'}`}>{tr(name)}</span>
                  </button>
                </li>
              );
            })}
          </ol>
          
          <div className={stepCls(1)}>
          {/* Format first, then the video (like CapCut) */}
          <div className="rounded-2xl border border-violet-100 bg-violet-50/30 p-4 space-y-3">
            <label className="block text-sm font-medium text-ink-soft">{tr('Video format')}</label>
            <div className="flex flex-wrap gap-2">
              {[['original', tr('Original')], ['9:16', '9:16'], ['1:1', '1:1'], ['4:5', '4:5'], ['16:9', '16:9']].map(([k, label]) => {
                const [w, h] = ASPECTS[k] || [3, 4];
                const s = 26 / Math.max(w, h);
                return (
                  <button
                    key={k} type="button" onClick={() => setAspect(k)}
                    className={`flex items-center gap-2 px-3 py-2 rounded-2xl text-sm border ${aspect === k ? 'border-violet-400 bg-violet-500/30 text-ink' : 'border-violet-200 bg-violet-50/50 text-ink-soft'}`}
                  >
                    <span className={`inline-block border-2 rounded-sm ${aspect === k ? 'border-violet-300' : 'border-violet-300'}`} style={{ width: ASPECTS[k] ? w * s : 20, height: ASPECTS[k] ? h * s : 20, borderStyle: ASPECTS[k] ? 'solid' : 'dashed' }} />
                    {label}
                  </button>
                );
              })}
            </div>
            {aspect !== 'original' && (
              <div className="flex gap-4 text-sm text-ink-soft flex-wrap">
                {[['blur', tr('Fit (blurred background)')], ['crop', tr('Fill (crop)')]].map(([k, label]) => (
                  <label key={k} className="flex items-center gap-2 cursor-pointer">
                    <input type="radio" name="fitMode" checked={fitMode === k} onChange={() => setFitMode(k)} className="accent-violet-500" />
                    {label}
                  </label>
                ))}
              </div>
            )}
            {!sourceUrl && (
              <div className="flex justify-center">
                <div
                  style={{ aspectRatio: ASPECTS[aspect] ? ASPECTS[aspect].join(' / ') : '16 / 9', width: ASPECTS[aspect] && ASPECTS[aspect][1] > ASPECTS[aspect][0] ? 'min(100%, 12rem)' : 'min(100%, 20rem)' }}
                  className="rounded-2xl border border-dashed border-violet-300 flex items-center justify-center text-xs text-ink-faint text-center p-2"
                >
                  {tr('Choose a video to see it in this frame')}
                </div>
              </div>
            )}
          </div>
          </div>

          <div className={stepCls(4)}>
          <div>
            <label className="block text-sm font-medium text-ink-soft mb-2">{tr('Video quality (size)')}</label>
            <Select value={resolution} onChange={setResolution} options={[
              { value: '720', label: tr('720p - faster (recommended)') },
              { value: '1080', label: tr('1080p - sharper, slower') }]} />
          </div>

          {deviceCap?.ok && filmMode !== 'story' && (
            <div className={`rounded-2xl border-2 p-3 transition-all duration-300 ease-out ${useDevice
              ? 'border-emerald-400 bg-emerald-500/15 shadow-[0_0_0_3px_rgba(52,211,153,0.15)]'
              : 'border-violet-200 bg-violet-50/60 hover:border-violet-300'}`}>
              <label className="flex items-start gap-3 cursor-pointer select-none">
                <input type="checkbox" checked={useDevice} onChange={(e) => setUseDevice(e.target.checked)} className="peer sr-only" />
                <span aria-hidden="true" className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md border-2 transition-all duration-300 ease-out peer-focus-visible:ring-2 peer-focus-visible:ring-emerald-300 ${useDevice
                  ? 'border-emerald-400 bg-emerald-500 scale-110 text-white'
                  : 'border-violet-300 bg-white'}`}>
                  <svg viewBox="0 0 20 20" className={`h-4 w-4 text-ink transition-all duration-300 ease-out ${useDevice ? 'opacity-100 scale-100' : 'opacity-0 scale-50'}`} fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M4 10.5l4 4 8-9" />
                  </svg>
                </span>
                <span className={`text-sm transition-colors duration-300 ${useDevice ? 'text-emerald-700' : 'text-ink'}`}>
                  <span className="font-semibold">{tr('Render on my device (faster)')}</span>
                  <span className={`block text-xs mt-0.5 transition-colors duration-300 ${useDevice ? 'text-emerald-700/80' : 'text-ink-soft'}`}>{tr('Rendered with your phone\'s own processor. Keep the screen open.')}</span>
                </span>
              </label>
              {queue?.busy && !useDevice && (
                <div className="mt-2 text-xs text-amber-700">
                  {tr('The server is busy: about {m} min wait.', { m: Math.max(1, Math.ceil(queue.wait_seconds / 60)) })}{' '}
                  <button type="button" onClick={() => setUseDevice(true)} className="underline font-semibold">{tr('Use my phone instead (faster)')}</button>
                </div>
              )}
            </div>
          )}
          </div>

          <div className={stepCls(1)}>
          {/* File Upload Section */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-ink-soft mb-2">
                {tr('Upload video')}
              </label>
              <div className="flex items-center gap-2">
              <input
                ref={videoInputRef}
                type="file"
                accept="video/*"
                onChange={(e) => setVideoFile(e.target.files[0] || null)}
                className="min-w-0 flex-1 text-sm text-ink-soft file:mr-4 file:py-2 file:px-4 file:rounded-2xl file:border-0 file:text-sm file:font-semibold file:bg-violet-500 file:text-white hover:file:bg-violet-500 cursor-pointer"
              />
              {videoFile && !loading && <button type="button" onClick={clearVideo} aria-label={tr('Remove video')} title={tr('Remove video')} className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full bg-rose-500 text-white shadow hover:bg-rose-600 active:scale-95"><svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg></button>}
              </div>
              <p className="hidden md:block mt-1 text-xs text-ink-faint">{tr('You can also drag a video file and drop it anywhere on this page.')}</p>
              {<div className="mt-3">   {/* owner, 2026-12-04: the link field is back in the phone app too */}
                <label className="block text-xs text-ink-soft mb-1">{tr('Or paste a RedNote, YouTube or TikTok link')}</label>
                <div className="flex gap-2">
                  <input type="text" inputMode="url" value={linkText} onChange={(e) => setLinkText(e.target.value)} disabled={!!linkBusy || loading}
                    onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); fetchLink(); } }}
                    placeholder="https://…"
                    className="min-w-0 flex-1 rounded-2xl bg-violet-50 border border-violet-200 px-3 py-2 text-sm text-ink outline-none focus:border-violet-400" />
                  <button type="button" onClick={fetchLink} disabled={!linkText.trim() || !!linkBusy || loading}
                    className="shrink-0 px-3 py-2 rounded-2xl bg-violet-500 text-white text-sm font-semibold disabled:opacity-40">{tr('Get video')}</button>
                </div>
                {linkBusy && <p className="mt-1 text-xs text-violet-600">{linkBusy}</p>}
                {!linkBusy && linkInfo && linkInfo.file === videoFile && (
                  <p className="mt-1 text-xs text-emerald-700 break-words">{tr('From {site}: {title}', { site: linkInfo.site, title: linkInfo.title || tr('video') })}</p>
                )}
              </div>}
              {videoFile && srcSeconds && allowedSeconds < 1 && (
                <p className="mt-3 rounded-2xl bg-rose-50 px-3 py-2 text-xs text-rose-700">{tr('You have no credits left for a new video.')}</p>
              )}
              {longOk && (
                <div className="mt-3 rounded-2xl bg-violet-50 border border-violet-200 px-3 py-3 text-sm" data-testid="long-video-option">
                  <label className="flex items-start gap-2">
                    <input type="checkbox" className="mt-1" checked={longMode} disabled={!longVoiceOk} onChange={(e) => setLongMode(e.target.checked)} />
                    <span>
                      <span className="font-semibold text-ink">{tr('Make the whole video (Long video, Pro)')}</span>
                      <span className="block text-xs text-ink-soft">{tr('{n} parts made at the same time, then joined into one video. About {c} credits (normal rate + 1 a minute).', { n: longParts, c: longCredits })}</span>
                      {!longVoiceOk && <span className="block text-xs text-amber-700">{tr('Long videos use the Standard or Natural voices (a full movie: Standard). Choose one of them in step 3.')}</span>}
                    </span>
                  </label>
                </div>
              )}
              {needsTrim && trimRange && !useLong && (
                <TrimPanel sourceUrl={sourceUrl} duration={srcSeconds} allowed={Math.floor(allowedSeconds) - 0.5} byMinutes={trimByMinutes} range={trimRange} onRange={setTrimRange}
                  sizeNote={tooBigFile ? tr('Only this part is uploaded. If it is still larger than {mb} MB, this device makes it smaller first.', { mb: maxUploadMb }) : ''} />
              )}
              {!needsTrim && tooBigFile && (
                <p className="mt-3 rounded-2xl bg-amber-50 px-3 py-2 text-xs text-amber-800">{tr('This file is larger than {mb} MB, so this device makes it smaller before uploading. This can take a few minutes.', { mb: maxUploadMb })}</p>
              )}
            </div>

            <div>
              <label className="block text-sm font-medium text-ink-soft mb-2">
                {tr('Logo (optional)')}
              </label>
              <div className="flex items-center gap-2">
              <input
                key={logoInputKey}
                type="file"
                accept="image/*"
                onChange={(e) => setCustomLogo(e.target.files[0] || null)}
                className="min-w-0 flex-1 text-sm text-ink-soft file:mr-4 file:py-2 file:px-4 file:rounded-2xl file:border-0 file:text-sm file:font-semibold file:bg-violet-100 file:text-ink hover:file:bg-violet-200 cursor-pointer"
              />
              {customLogo && <button type="button" onClick={removeLogo} aria-label={tr('Remove logo')} title={tr('Remove logo')} className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full bg-rose-500 text-white shadow hover:bg-rose-600 active:scale-95"><svg viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round"><path d="M6 6l12 12M18 6L6 18" /></svg></button>}
              </div>
            </div>
          </div>
          </div>

          <div className={stepCls(2)}>
          {sourceUrl && !loading && (
            <>
              <PreviewStudio src={sourceUrl} logoFile={customLogo} fx={{ ...previewFx, captionStyle: outputKind === 'voice' ? null : captionStyle }} onChange={changePreviewFx} />
            </>
          )}
          {/* the same switches the editor has ("Look & sound"), so the FIRST video already comes out right; they can still be changed after */}
          <div className="rounded-2xl border border-violet-100 bg-page p-4 space-y-2 text-sm text-ink-soft">
            <p className="text-sm font-semibold text-ink">{tr('Finishing options')}</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {[
                ['blur_subtitles', tr('Blur original subtitles')],
                ['enable_subtitles', tr('Burmese subtitles')],
                ['remove_watermark', tr('Blur lower-right watermark')],
                ['enable_flip', tr('Horizontal flip')],
              ].map(([key, label]) => {
                const locked = key === 'enable_subtitles' && outputKind === 'subtitles';   // "subtitles only" always has them
                return (
                  <label key={key} className={`flex items-center gap-2 ${locked ? 'opacity-60' : 'cursor-pointer'}`}>
                    <input type="checkbox" disabled={locked || loading} checked={locked ? true : !!finish[key]} className="w-4 h-4 accent-violet-500"
                      onChange={(e) => (key === 'enable_subtitles' ? setOutputKind(e.target.checked ? 'dub' : 'voice') : setFinish((f) => ({ ...f, [key]: e.target.checked })))} />
                    {label}
                  </label>
                );
              })}
            </div>
            <p className="text-xs text-ink-faint">{tr('You can still change these after the video is made.')}</p>
          </div>
          {sourceUrl && !loading && (
            <>
              {outputKind !== 'voice' && <CaptionStyleControls cap={captionStyle} onChange={setCaptionStyle} showSample={false} />}
              {outputKind !== 'voice' && <p className="text-xs text-ink-faint -mt-2">{tr('The sample line in the preview shows the subtitle style. Drag it up or down to place it. "Automatic" puts subtitles over the original ones when they are found.')}</p>}
            </>
          )}
          {!(sourceUrl && !loading) && (
            <p className="rounded-2xl border border-dashed border-violet-200 bg-page p-6 text-center text-sm text-ink-soft">
              {!sourceUrl ? tr('Choose a video in step 1 first. Then you can set the look here.') : tr('The look is set while the video is being made.')}
            </p>
          )}
          </div>

          <div className={stepCls(3)}>
          {/* What kind of video is this? */}
          <div className="rounded-2xl border border-violet-100 bg-violet-50/30 p-4 space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              {[['recap', tr('Recap video'), tr('One narrator voice')], ['full', tr('Full movie / drama'), tr('A voice for each character')],
                ['story', tr('Story recap'), tr('AI watches the clip and tells its story')]].map(([k, title, sub]) => {
                const on = filmMode === k;
                const off = k === 'story' && !storyOk;
                return (
                  <button
                    key={k} type="button" disabled={off} onClick={() => chooseMode(k)} aria-pressed={on}
                    className={`group flex sm:flex-col items-center sm:text-center gap-4 sm:gap-3 rounded-2xl px-4 py-5 sm:py-6 text-left border-2 transition-all duration-300 ease-out active:scale-[0.98] ${on
                      ? 'border-violet-400 bg-violet-500/25 shadow-[0_8px_30px_-8px_rgba(139,92,246,0.45)] sm:-translate-y-0.5'
                      : 'border-violet-200 bg-violet-50/50 hover:border-violet-300 hover:bg-violet-50'}`}
                  >
                    <span className={`shrink-0 transition-transform duration-300 ease-out ${on ? 'scale-110 -rotate-3' : 'group-hover:scale-105'}`}>
                      {k === 'recap' ? <RecapIcon /> : k === 'full' ? <MovieIcon /> : <StoryIcon />}
                    </span>
                    <span className="min-w-0">
                      <span className="flex items-center gap-1.5 sm:justify-center text-base font-bold text-ink">{title}
</span>
                      <span className={`block text-xs mt-0.5 transition-colors duration-300 ${on ? 'text-violet-600' : 'text-ink-soft'}`}>{sub}</span>
                    </span>
                  </button>
                );
              })}
            </div>
            {filmMode === 'story' && (
              <div className="space-y-2 rounded-2xl bg-white/70 p-3 text-sm text-ink-soft" data-testid="story-options">
                <p>{tr('For a raw drama or film clip: the AI watches the whole clip, picks the key moments and tells the story in Burmese with Burmese subtitles. The narrator is one of Hla Hla, Nwe Nwe, Zayar or Kaung.')}</p>
                <label className="flex flex-col sm:flex-row sm:items-center gap-1 sm:gap-2">
                  <span className="font-medium text-ink">{tr('Recap length')}</span>
                  <Select size="sm" className="w-full sm:w-auto" value={String(storyMinutes)} onChange={(v) => setStoryMinutes(Number(v))}
                    options={[1, 2, 3, 5].map((m) => ({ value: String(m), label: tr('About {m} min', { m }) }))} />
                </label>
                <p className="text-xs text-ink-faint">{tr('Made on our server (a few minutes). It cannot be changed in the editor afterwards.')}</p>
              </div>
            )}
            <div className={`text-sm text-ink-soft ${filmMode === 'story' ? 'hidden' : ''}`}>
                <div className="flex gap-4 flex-wrap">
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input type="radio" name="outputKind" checked={outputKind === 'dub'} onChange={() => setOutputKind('dub')} className="accent-violet-500" />
                    {tr('Burmese voice-over + subtitles')}
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input type="radio" name="outputKind" checked={outputKind === 'voice'} onChange={() => setOutputKind('voice')} className="accent-violet-500" />
                    {tr('Burmese voice-over only (no subtitles)')}
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input type="radio" name="outputKind" checked={outputKind === 'subtitles'} onChange={() => setOutputKind('subtitles')} className="accent-violet-500" />
                    {tr('Burmese subtitles only (original sound stays)')}
                  </label>
                </div>
            </div>
            {filmMode === 'full' && (
              <div className="space-y-3 text-sm text-ink-soft">
                {outputKind !== 'subtitles' && (
                  <>
                    <label className="flex flex-col sm:flex-row sm:items-center gap-1 sm:gap-2">
                      <span>{tr('Original music & sounds')}</span>
                      <Select size="sm" className="w-full sm:w-auto min-w-0 sm:max-w-md" value={bgMode} onChange={setBgMode} options={[
                        ...(separationOk ? [{ value: 'separate', label: tr('Keep music & sound effects, remove the original speech (recommended)') }] : []),
                        { value: 'original', label: tr(separationOk ? 'Keep everything, lowered (original speech stays faintly audible)' : 'Keep everything, original sound quiet under the Burmese voice (recommended)') },
                        { value: 'off', label: tr('Remove all original sound') }]} />
                    </label>
                    {!standard && !gpuVoice && (<label className="flex items-center gap-2 cursor-pointer">
                      <input type="checkbox" checked={emotionOn} onChange={(e) => setEmotionOn(e.target.checked)} className="w-4 h-4 accent-violet-500" />
                      {tr('Add emotion to the voices (angry, sad, scared…; a few key lines)')}
                    </label>)}
                  </>
                )}
              </div>
            )}
            {filmMode !== 'story' && <BgMusicPicker apiBase={API_BASE} value={bgMusic} onChange={setBgMusic} volume={bgMusicVolume} onVolume={setBgMusicVolume} />}
            {!bgMusic && filmMode !== 'story' && (<label className="flex items-center gap-2 cursor-pointer text-sm text-ink-soft">
              <input type="checkbox" checked={softMusic} onChange={(e) => setSoftMusic(e.target.checked)} className="w-4 h-4 accent-violet-500" />
              {tr('Add a soft background tone (optional)')}
            </label>)}
          </div>
          {standardOk && filmMode !== 'story' && (
            <div className="rounded-2xl border border-violet-100 bg-violet-50/30 p-4 space-y-2">
              <label className="block text-sm font-medium text-ink-soft">{tr('Voice quality')}</label>
              <div className="grid gap-2 sm:grid-cols-2">
                {[['standard', 'Standard', standardVoices.length > 2 ? '{n} clear Burmese voices, no emotion. Cheaper and almost always available.' : 'Two clear Burmese voices (female / male), no emotion. Cheaper and almost always available.'],
                  ['premium', 'High quality', narrators.length ? 'Natural narrator voices. Full movies: choose voice set A (30 voices, emotion) or B (natural voices).' : '30 voices to choose from, with emotion. Uses more of your allowance.']].map(([q, title, text]) => (
                  <button key={q} type="button" onClick={() => { if (q === 'premium' && premiumLocked) return; setVoiceQuality(q); if (q === 'standard' && !standardVoices.some((v) => v.id === voiceType)) { setVoiceType(standardFor(voiceGender)); } if (q === 'premium' && String(voiceType).startsWith('nara:')) { setVoiceType(voiceGender === 'male' ? 'Charon' : 'Kore'); } }}
                    aria-pressed={voiceQuality === q}
                    disabled={q === 'premium' && (premiumBusy || premiumLocked)}
                    className={`relative text-left rounded-2xl border-2 p-3 pr-11 transition-all duration-300 ${q === 'premium' && premiumLocked
                      ? 'border-violet-100 bg-white/70 text-ink-faint cursor-not-allowed'
                      : q === 'premium' && premiumBusy
                      ? 'border-red-200 bg-red-50/60 text-ink-faint cursor-not-allowed'
                      : voiceQuality === q
                      ? 'border-violet-500 bg-gradient-to-br from-violet-500 to-violet-400 text-white shadow-pop sm:-translate-y-0.5'
                      : 'border-violet-100 bg-white text-ink opacity-80 hover:opacity-100 hover:border-violet-300'}`}>
                    {/* the chosen card is filled and ticked; the other one is plain white with an empty circle */}
                    <span aria-hidden="true" className={`absolute right-3 top-3 flex h-6 w-6 items-center justify-center rounded-full border-2 ${voiceQuality === q ? 'border-white bg-white text-violet-600' : 'border-violet-200 bg-white text-transparent'}`}>
                      <svg key={String(voiceQuality === q)} viewBox="0 0 20 20" className={`h-3.5 w-3.5 ${voiceQuality === q ? 'animate-pop' : ''}`} fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"><path d="M4 10.5l4 4 8-9" /></svg>
                    </span>
                    <span className="flex items-center gap-2 text-sm font-semibold">{tr(title)}
                      {q === 'premium' && premiumLocked && <PlanLock need={premiumNeeds} />}
                      {q === 'premium' && premiumBusy && !premiumLocked && <span className="rounded-full bg-red-500 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-white">{tr('Busy')}</span>}
                    </span>
                    {q === 'premium' && premiumLocked && <span className="block text-xs mt-0.5 text-ink-soft">{tr(premiumNeeds === 'Credits' ? 'Uses credits. Top up credits to unlock it.' : premiumNeeds === 'Plus' ? 'Part of the Plus and Pro plans.' : 'Part of the Pro plan.')}</span>}
                    {!(q === 'premium' && premiumLocked) && <span className={`block text-xs mt-0.5 ${q === 'premium' && premiumBusy ? 'text-red-600' : voiceQuality === q ? 'text-white/90' : 'text-ink-soft'}`}>
                      {tr(q === 'premium' && premiumBusy ? 'Fully booked right now. Please use Standard, or try High quality again later.' : text, { n: standardVoices.length })}</span>}
                  </button>
                ))}
              </div>
            </div>
          )}

          {standard ? (
            <div className="rounded-2xl border border-violet-400/30 bg-violet-100/30 p-4">
              <p className="text-sm text-violet-600 mb-3">{tr('The Standard voice reads everything in one clear Burmese voice. In a full movie, all female characters share the female voice and all male characters the male voice.')}</p>
              <div className="grid grid-cols-3 gap-1.5 sm:gap-2">
                {standardVoices.filter((sv) => filmMode !== 'story' || String(sv.id).startsWith('nara:')).map((sv) => { const locked = azureLocked && isAzureStd(sv.id); return (
                  <div key={sv.id} className={`relative min-w-0 p-1.5 sm:p-2 rounded-xl sm:rounded-2xl border ${locked ? 'border-violet-100 bg-white opacity-70' : voiceType === sv.id ? 'border-violet-400 bg-violet-100/40' : 'border-violet-100 bg-violet-50/50 hover:bg-violet-50'}`}>
                    {locked && <span className="absolute right-1 top-1"><PlanLock need={azureNeeds} /></span>}
                    <button type="button" aria-pressed={voiceType === sv.id} disabled={locked} onClick={() => { if (locked) return; setVoiceGender(sv.gender); setVoiceType(sv.id); }} className="w-full text-left disabled:cursor-not-allowed">
                      <span className="font-semibold text-xs sm:text-sm block truncate">{lang === 'my' && sv.name_my ? sv.name_my : sv.name}</span>
                      <span className="text-[10px] sm:text-xs text-violet-600 capitalize"><span className="sm:hidden">{tr(sv.gender)}</span><span className="hidden sm:inline">{tr('{gender} Burmese voice', { gender: tr(sv.gender) })}</span></span>
                    </button>
                    <button type="button" onClick={() => playSample({ name: `std-${sv.id}`, sample_url: sv.sample_url })} className="mt-1 sm:mt-2 text-[11px] sm:text-xs text-violet-600 hover:text-ink">
                      {playing === `std-${sv.id}` ? tr('■ Stop') : tr('▶ Play')}
                    </button>
                  </div>
                ); })}
              </div>
              {filmMode === 'full' && String(voiceType).startsWith('nara:') && !standardFullNara && !azureLocked && (
                <p className="mt-2 text-xs text-ink-soft">{tr('Full movies use Moe Moe (female) and Ko Ko (male) for now.')}</p>
              )}
            </div>
          ) : (<>
          {filmMode === 'full' && narrators.length > 0 && (
            <div className="rounded-2xl border border-violet-100 bg-violet-50/30 p-4 space-y-2">
              <label className="block text-sm font-medium text-ink-soft">{tr('Voice set')}</label>
              <div className="grid gap-2 sm:grid-cols-2">
                {[['a', 'Voice set A', '30 voices, with emotion (angry, sad, scared…).'],
                  ['b', 'Voice set B', 'Natural voices, faster. No emotion.']].map(([k, title, text]) => (
                  <button key={k} type="button" onClick={() => { if (!(k === 'a' && setALocked)) setVoiceSet(k); }} aria-pressed={voiceSet === k} disabled={k === 'a' && setALocked}
                    className={`relative text-left rounded-2xl border-2 p-3 pr-11 transition-all duration-300 ${k === 'a' && setALocked
                      ? 'border-violet-100 bg-white/70 text-ink-faint cursor-not-allowed'
                      : voiceSet === k
                      ? 'border-violet-500 bg-gradient-to-br from-violet-500 to-violet-400 text-white shadow-pop sm:-translate-y-0.5'
                      : 'border-violet-100 bg-white text-ink opacity-80 hover:opacity-100 hover:border-violet-300'}`}>
                    <span aria-hidden="true" className={`absolute right-3 top-3 flex h-6 w-6 items-center justify-center rounded-full border-2 ${voiceSet === k ? 'border-white bg-white text-violet-600' : 'border-violet-200 bg-white text-transparent'}`}>
                      <svg viewBox="0 0 20 20" className="h-3.5 w-3.5" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"><path d="M4 10.5l4 4 8-9" /></svg>
                    </span>
                    <span className="flex items-center gap-2 text-sm font-semibold">{tr(title)}
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${k === 'a'
                        ? (voiceSet === k ? 'bg-white text-violet-600' : 'bg-violet-500 text-white')
                        : (voiceSet === k ? 'bg-popcorn text-ink' : 'bg-popcorn/70 text-ink')}`}>{tr(k === 'a' ? 'Recommended' : 'Beta')}</span>
                      {k === 'a' && setALocked && <PlanLock need="Pro" />}
                    </span>
                    <span className={`block text-xs mt-0.5 ${voiceSet === k ? 'text-white/90' : 'text-ink-soft'}`}>{tr(text)}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          {gpuVoice ? (
            <div className="rounded-2xl border border-violet-400/30 bg-violet-100/30 p-4">
              <p className="text-sm text-violet-600 mb-3">{tr(filmMode === 'full' ? 'Choose the voice of the main character. The other characters get the other voices of their gender.' : 'Choose the narrator who tells your recap. The same voice reads every line.')}</p>
              <div className="grid grid-cols-3 gap-1.5 sm:gap-2">
                {narrators.map((n) => (
                  <div key={n.id} className={`min-w-0 p-1.5 sm:p-2 rounded-xl sm:rounded-2xl border transition-all ${voiceType === n.id
                    ? 'border-violet-500 bg-violet-100 ring-2 ring-violet-400 shadow-pop' : 'border-violet-100 bg-white hover:bg-violet-50'}`}>
                    <button type="button" onClick={() => { setVoiceType(n.id); setVoiceGender(n.gender); }} className="w-full text-left">
                      <span className="font-semibold text-xs sm:text-sm block truncate">{tr(n.label)}</span>
                      <span className="text-[10px] sm:text-xs text-violet-600 capitalize"><span className="sm:hidden">{tr(n.gender)}</span><span className="hidden sm:inline">{tr('{gender} Burmese voice', { gender: tr(n.gender) })}</span></span>
                    </button>
                    <button type="button" onClick={() => playSample({ name: n.id, sample_url: n.sample_url })} className="mt-1 sm:mt-2 text-[11px] sm:text-xs text-violet-600 hover:text-ink">
                      {playing === n.id ? tr('■ Stop') : tr('▶ Play')}
                    </button>
                  </div>
                ))}
              </div>
              {filmMode === 'recap' && (
                <div className="mt-3" data-testid="my-voices">
                  <p className="text-[11px] font-bold uppercase tracking-wide text-violet-600 mb-1">{tr('My voices')}</p>
                  {myVoices.length ? (
                    <div className="grid grid-cols-3 gap-1.5 sm:gap-2">
                      {myVoices.map((v) => (
                        <div key={v.id} className={`min-w-0 p-1.5 sm:p-2 rounded-xl sm:rounded-2xl border transition-all ${voiceType === v.id
                          ? 'border-violet-500 bg-violet-100 ring-2 ring-violet-400 shadow-pop' : 'border-violet-100 bg-white hover:bg-violet-50'}`}>
                          <button type="button" onClick={() => { setVoiceType(v.id); setVoiceGender(v.gender); }} className="w-full text-left">
                            <span className="font-semibold text-xs sm:text-sm block truncate">{v.name}</span>
                            <span className="text-[10px] sm:text-xs text-violet-600">{tr('My voice')}</span>
                          </button>
                          <button type="button" onClick={() => { stopAudio(); setPlaying(null); playClone(v.id); }} className="mt-1 sm:mt-2 text-[11px] sm:text-xs text-violet-600 hover:text-ink">
                            {clonePlaying === `${v.id}:sample` ? tr('■ Stop') : tr('▶ Play')}
                          </button>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <button type="button" onClick={() => setView('presets')} className="text-xs text-violet-600 underline">{tr('Narrate in your own voice: add it in Tools → Voice Clone')}</button>
                  )}
                </div>
              )}
              {filmMode === 'full' && gpuLooks.length > 0 && (
                <details className="mt-3 rounded-2xl border border-violet-100 bg-white/70 p-3">
                  <summary className="cursor-pointer text-sm font-semibold">{tr('Character voices ({n})', { n: gpuLooks.length })}</summary>
                  <p className="text-xs text-ink-soft mt-2 mb-2">{tr('Given automatically to old people, children, creatures and animals in the film. You can change any character’s voice in the editor after the video is made.')}</p>
                  {['age', 'creature', 'machine', 'animal', 'mood'].filter((g) => gpuLooks.some((x) => x.group === g)).map((g) => (
                    <div key={g} className="mb-2">
                      <p className="text-[11px] font-bold uppercase tracking-wide text-violet-600 mb-1">{tr(g)}</p>
                      <div className="flex flex-wrap gap-1.5">
                        {gpuLooks.filter((x) => x.group === g).map((x) => (
                          <button key={x.id} type="button" onClick={() => playSample({ name: x.id, sample_url: x.sample_url })}
                            className={`px-2.5 py-1 rounded-full text-xs border ${playing === x.id ? 'bg-violet-500 text-white border-violet-500' : 'bg-white border-violet-100 hover:bg-violet-50'}`}>
                            {playing === x.id ? '■' : '▶'} {tr(x.label)}
                          </button>
                        ))}
                      </div>
                    </div>
                  ))}
                </details>
              )}
            </div>
          ) : (
          <div className="rounded-2xl border border-violet-400/30 bg-violet-100/30 p-4">
            <div className="flex gap-2 mb-3">
              {['female', 'male'].map((g) => (
                <button
                  key={g}
                  type="button"
                  onClick={() => setVoiceGender(g)}
                  className={`px-3 py-1 rounded-lg text-xs font-semibold capitalize ${
                    voiceGender === g ? 'bg-violet-500 text-white' : 'bg-violet-50 text-ink-soft hover:bg-violet-100'
                  }`}
                >
                  {tr(g)}
                </button>
              ))}
            </div>
            {voices.length === 0 && (
              <p className="text-xs text-ink-soft">{tr('No voice samples available: the default voice will be used.')}</p>
            )}
            <div className="grid grid-cols-3 gap-1.5 sm:gap-2 md:grid-cols-4">
              {[...voices.filter((v) => v.gender === voiceGender).slice(0, 4), ...voices.filter((v) => v.gender === voiceGender).slice(4).filter((v) => v.name === voiceType)].map((v) => (
                <div
                  key={v.name}
                  className={`min-w-0 p-1.5 sm:p-2 rounded-xl sm:rounded-2xl border transition-all ${
                    voiceType === v.name
                      ? 'border-violet-500 bg-violet-100 ring-2 ring-violet-400 shadow-pop'
                      : 'border-violet-100 bg-white hover:bg-violet-50'
                  }`}
                >
                  <button type="button" onClick={() => setVoiceType(v.name)} className="w-full text-left">
                    <span className="font-semibold text-xs sm:text-sm block truncate">{voiceLabel(v.name, lang)}</span>
                    <span className="text-[10px] sm:text-xs text-violet-600 capitalize"><span className="sm:hidden">{tr(v.gender)}</span><span className="hidden sm:inline">{tr('{gender} Burmese voice', { gender: tr(v.gender) })}</span></span>
                  </button>
                  <div className="flex items-center gap-3 mt-1 sm:mt-2 text-[11px] sm:text-xs whitespace-nowrap">
                    <button type="button" onClick={() => playSample(v)} className="text-violet-600 hover:text-ink whitespace-nowrap">
                      {playing === v.name ? tr('■ Stop') : tr('▶ Play')}
                    </button>
                  </div>
                </div>
              ))}
            </div>
            <button type="button" onClick={() => setShowLibrary(true)} className="mt-3 w-full px-3 py-2.5 rounded-2xl bg-violet-50 hover:bg-violet-100 text-sm text-violet-600 text-center leading-snug">
              {/* long text: the two halves wrap onto their own lines on a phone instead of running off the button */}
              <span className="flex flex-wrap justify-center items-center gap-x-2 gap-y-0.5">
                {tr('See more voices ({n}) · search & categories →', { n: voices.length + looks.length }).split(' · ').map((part, i) => (
                  <span key={i} className={`break-words min-w-0 ${i ? 'text-xs text-violet-600/80' : 'font-medium'}`}>{part}</span>
                ))}
              </span>
            </button>
          </div>
          )}
          </>)}

          </div>

          <div className={stepCls(4)}>
          {/* Sync policy + editing tools (a story recap times itself) */}
          <div className={`rounded-2xl border border-violet-100 bg-violet-50/30 p-4 space-y-4 ${filmMode === 'story' ? 'hidden' : ''}`}>
            <label className="flex items-center space-x-3 cursor-pointer">
              <input
                type="checkbox"
                checked={fitTranslation}
                onChange={(e) => setFitTranslation(e.target.checked)}
                className="w-4 h-4 accent-violet-500"
              />
              <span className="text-sm text-ink-soft">
                {tr('Tighten long translations to fit each scene')}
              </span>
            </label>
            {filmMode === 'recap' && outputKind !== 'subtitles' && <label className="flex items-center space-x-3 cursor-pointer">
              <input
                type="checkbox"
                checked={keepBackground}
                onChange={(e) => setKeepBackground(e.target.checked)}
                className="w-4 h-4 accent-violet-500"
              />
              <span className="text-sm text-ink-soft">{tr('Keep original background music and effects (slower)')}</span>
            </label>}
            <label className="flex items-center space-x-3 cursor-pointer">
              <input
                type="checkbox"
                checked={allowVoiceSpeedup}
                onChange={(e) => setAllowVoiceSpeedup(e.target.checked)}
                className="w-4 h-4 accent-violet-500"
              />
              <span className="text-sm text-ink-soft">
                {tr(standard && String(voiceType).startsWith('nara:') ? 'Allow slight voice speed-up (up to 1.15x) before slowing the video'   // Nara: backend NARA_MAX_SPEEDUP (owner 2026-12-23)
                  : filmMode === 'full' ? 'Allow slight voice speed-up (up to 1.3x) before slowing the video' : 'Allow slight voice speed-up (up to 1.4x) before slowing the video')}
              </span>
            </label>
          </div>

          {/* Submit Button (Free plan without a working own Gemini key: sends the user to Profile instead) */}
          {needKey && !loading ? (
            <div className="space-y-2" data-testid="need-key">
              <button type="button" onClick={() => (notActivated && contactUrl ? window.open(contactUrl, '_blank', 'noopener') : setView('profile'))}
                className="btn-candy animate-shimmer w-full py-4 font-bold rounded-2xl shadow-pop hover:-translate-y-0.5 cursor-pointer text-white">
                {notActivated ? tr('Contact the admin to activate your account') : <>🔑 {tr('Insert your own Gemini API Key')}</>}
              </button>
              <p className="text-center text-xs text-ink-soft">{notActivated ? tr('Activate the Free plan or top up credits to make videos.') : tr('Add your key in Profile to generate videos on the Free plan, or upgrade your plan.')}{' '}
                <button type="button" onClick={() => setView('profile')} className="font-semibold text-violet-600 hover:underline">{tr('See plans')}</button></p>
            </div>
          ) : (<>
          <button
            type="submit"
            disabled={loading || blockedSeconds > 0 || uploadPause}
            className="btn-candy animate-shimmer w-full py-4 font-bold rounded-2xl shadow-pop hover:-translate-y-0.5 disabled:opacity-50 cursor-pointer text-white"
          >
            {loading ? tr('⚡ Processing…') : uploadPause ? tr('Under Maintenance') : tr('✨ Generate video')}
            {!loading && !uploadPause && estCredits != null && (
              <span data-testid="est-credits" className="ml-1.5 font-semibold opacity-90">
                ({(useLong ? longCredits : estCredits) > 0 ? tr('est. {n} credits').replace('{n}', (useLong ? longCredits : estCredits).toLocaleString(undefined, { maximumFractionDigits: 1 })) : tr('free')})
              </span>
            )}
          </button>
          </>)}
          </div>
          <div className="flex items-center gap-3">
            {step > 1 && <button type="button" onClick={() => goStep(step - 1)} className="flex-1 rounded-2xl border border-violet-200 bg-white py-3 text-sm font-semibold text-ink-soft">← {tr('Back')}</button>}
            {step < STEP_NAMES.length && <button type="button" onClick={() => goStep(step + 1)} className="flex-[2] rounded-2xl bg-violet-500 py-3 text-sm font-semibold text-white shadow-pop">{tr('Next')} →</button>}
          </div>
        </form>

        {loading && (
          <div className="mt-4">
            <div className="flex justify-between items-center text-xs text-ink-soft mb-1">
              <span>{trs(progress.stage)}</span>
              <span className="flex items-center gap-3">
                {overallPct(progress, deviceJob)}%
                <button type="button" onClick={cancelJob} className="px-2 py-0.5 rounded bg-violet-100 hover:bg-rose-200 text-ink">{tr('Cancel')}</button>
              </span>
            </div>
            <div className="h-2 bg-violet-50 rounded-full overflow-hidden">
              <div className="h-full bg-violet-500 transition-all text-white" style={{ width: `${overallPct(progress, deviceJob)}%` }} />
            </div>
          </div>
        )}

        {/* Error Message */}
        {errorMessage && (
          <div className="mt-4 p-4 bg-amber-500/10 border border-amber-400/60 text-amber-700 rounded-2xl text-sm flex gap-2">
            <span aria-hidden="true">ℹ️</span><span>{errorMessage}</span>
          </div>
        )}

        {/* Preview & Download Section */}
        {(resultVideoUrl || (loading && sourceUrl)) && (
          <div className="mt-8 border-t border-violet-100 pt-6">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-semibold text-ink">{tr('Preview & download')}</h2>
              {resultVideoUrl && !loading && (
                <button type="button" onClick={startNewVideo} className="rounded-full border border-violet-200 bg-white px-4 py-1.5 text-sm font-semibold text-violet-600 shadow-card hover:bg-violet-50">{tr('Make another video')}</button>
              )}
            </div>
            <div className="flex flex-col items-center space-y-4">
              <div className="relative w-full max-w-xs min-h-[16rem]">
                <video
                  ref={videoRef}
                  src={resultVideoUrl || sourceUrl}
                  controls={!loading}
                  className="w-full rounded-2xl border border-violet-100 shadow-lg"
                />
                {loading && (
                  <div className="absolute inset-0 rounded-2xl bg-white/80 backdrop-blur-sm flex flex-col items-center justify-center gap-3 p-4 text-center text-ink">
                    <Mascot className="h-24 w-24 shrink-0" />
                    <p className="text-sm font-medium text-ink">{upload !== null && upload < 100 ? tr('Uploading {n}%', { n: upload }) : trs(progress.stage) || tr('Working…')}</p>
                    <div className="w-40 h-2 shrink-0 bg-violet-100 rounded-full overflow-hidden">
                      <div className="h-full rounded-full btn-candy animate-shimmer transition-all duration-700" style={{ width: `${upload !== null && upload < 100 ? upload : progress.prep != null ? progress.prep : overallPct(progress, deviceJob)}%` }} />
                    </div>
                    <button type="button" onClick={cancelJob} className="mt-1 px-4 py-1.5 shrink-0 rounded-full bg-white border border-violet-200 hover:bg-rose-100 hover:border-rose-200 text-sm font-medium">
                      {tr('Cancel')}
                    </button>
                  </div>
                )}
              </div>
              {loading && <ProcessingPanel upload={upload} progress={progress} elapsed={elapsed} deviceJob={deviceJob} subsOnly={(project ? project.output : outputKind) === 'subtitles'} />}
              {resultVideoUrl && <DownloadLink
                href={resultDownloadUrl}
                video
                filename="recat-video.mp4"
                className="px-6 py-2.5 bg-emerald-600 hover:bg-emerald-500 text-white font-semibold rounded-2xl text-sm transition-all shadow-md"
              >
                {tr('📥 Download video (MP4)')}
              </DownloadLink>}
              {resultVideoUrl && <DownloadLink
                href={subtitleUrl}
                filename="recat-subtitles.srt"
                className="px-6 py-2.5 bg-violet-100 hover:bg-violet-200 text-ink font-semibold rounded-2xl text-sm transition-all"
              >
                {tr('Download subtitles (.srt)')}
              </DownloadLink>}
              {notes && <p className="text-xs text-ink-soft">{notes}</p>}
              {copyNote && <p className="text-xs text-violet-600">{copyNote}</p>}
              {reviewJob && reviewJob === jobId && !loading && <ReviewBox key={`review-${reviewJob}`} apiBase={API_BASE} jobId={reviewJob} onClose={() => setReviewJob('')} />}
              {project && (
                <Editor key={jobId} project={project} videoRef={videoRef} busy={loading} voices={voices} looks={looks} narrators={narrators} gpuLooks={gpuLooks} standardVoices={standardVoices} playingVoice={playing} onPlaySample={playSample} onPreviewLine={previewLine} previewing={previewing} onApply={applyEdits} finish={finish} onFinish={(patch) => setFinish((f) => ({ ...f, ...patch }))} hasBackground={bgKept} editPrice={editPrice} />
              )}
              {!project && timeline.length > 0 && (
                <ul className="w-full text-xs text-ink-soft space-y-1">
                  {timeline.map((scene, i) => (
                    <li key={i}>
                      {scene.output_start.toFixed(1)}s · {scene.action}
                      {scene.action !== 'natural' && ` (source ${(scene.source_end - scene.source_start).toFixed(1)}s → ${scene.output_length.toFixed(1)}s)`}
                    </li>
                  ))}
                </ul>
              )}
              {resultVideoUrl && !loading && (
                <div className="flex w-full max-w-md flex-col gap-2 pt-2 sm:flex-row" data-testid="result-actions">
                  <button type="button" onClick={startNewVideo} className="flex-1 rounded-2xl border border-violet-200 bg-white px-4 py-3 text-sm font-semibold text-violet-600 shadow-card hover:bg-violet-50">{tr('Make another video')}</button>
                  <button type="button" onClick={doneWithVideo} className="flex-1 rounded-2xl bg-violet-500 px-4 py-3 text-sm font-semibold text-white shadow-pop hover:bg-violet-600" data-testid="result-done">{tr('Done')}</button>
                </div>
              )}
              {resultVideoUrl && !loading && <p className="text-center text-[11px] text-ink-faint">{tr('"Make another video" keeps your settings. "Done" starts fresh.')}</p>}
            </div>
          </div>
        )}

      </div>
      </div>
      {(view === 'history' || visitedPages.history) && <div hidden={view !== 'history'}><HistoryPage apiBase={API_BASE} active={view === 'history'} refreshKey={usageKey} onOpen={openJob} onRedraw={deviceCap?.ok && !loading ? redrawOnDevice : null} tab={libraryTab} onTab={setLibraryTab} onMakeThumb={() => setView('presets')} /></div>}
      {!isNative && (view === 'topup' || visitedPages.topup) && <div hidden={view !== 'topup'}><TopUpPage apiBase={API_BASE} active={view === 'topup'} onChanged={refreshAccount} /></div>}
      {view === 'help' && <FaqPage />}
      {(view === 'profile' || visitedPages.profile) && <div hidden={view !== 'profile'}>
        <ProfilePage apiBase={API_BASE} account={account} active={view === 'profile'} refreshKey={usageKey} onUsage={() => setView('usage')} onHelp={() => setView('help')}
          onLogout={() => logout()} onDeleteAccount={() => setShowDelete(true)} onInvite={makeInvite} onAccountChanged={refreshAccount}
          unread={unread} onNotifications={() => setView('notifications')}>
          {account && !account.is_admin && <ReferralBox account={account} />}
        </ProfilePage></div>}
      {view === 'notifications' && <NotificationsPage key={pullKey} apiBase={API_BASE} onBack={() => setView('profile')} onUnread={setUnread}
        onClaimed={() => { refreshAccount(); setUsageKey((k) => k + 1); }} />}
      {(view === 'usage' || visitedPages.usage) && <div hidden={view !== 'usage'}>
        <button type="button" onClick={() => setView('profile')} className="mb-3 text-sm font-medium text-violet-600 hover:underline">← {tr('Profile')}</button>
        <UsageDashboard apiBase={API_BASE} active={view === 'usage'} refreshKey={usageKey} expiresAt={account?.expires_at || null} /></div>}
      {(view === 'presets' || visitedPages.presets) && <div ref={presetsPageRef} hidden={view !== 'presets'}><PresetsPage apiBase={API_BASE} active={view === 'presets'} onThumbs={() => { setLibraryTab('thumbs'); setView('history'); }} onUse={(p) => { applyPreset(p); setView('create'); }} /></div>}
    </Shell>
  );
}

// A locked choice: still shown, with the plan that includes it (plans.py decides on the server).
function PlanLock({ need }) {
  const { tr } = useI18n();
  return <span className="inline-flex items-center gap-1 rounded-full bg-violet-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-violet-700" title={tr(need === 'Credits' ? 'Uses credits. Top up credits to unlock it.' : need === 'Plus' ? 'Part of the Plus and Pro plans.' : 'Part of the Pro plan.')}>
    <svg viewBox="0 0 20 20" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round"><rect x="4" y="9" width="12" height="8" rx="2" /><path d="M7 9V6.5a3 3 0 0 1 6 0V9" /></svg>{need === 'Credits' ? tr('Credits') : need}</span>;
}

export default function App() {
  const [generation, setGeneration] = useState(0);
  const [notice, setNotice] = useState('');
  return <AppSession key={generation} notice={notice} setNotice={setNotice} onSessionEnd={() => setGeneration((n) => n + 1)} />;
}
