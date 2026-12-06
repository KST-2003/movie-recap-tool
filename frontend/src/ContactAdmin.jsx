import React from 'react';

// "Contact admin" = our Telegram channel (owner, 2026-12-07). The link is set in admin Settings ("Contact link"), served as contact_url by
// /api/auth/options and /api/plans, so it can change without an app update. No link set = the button is not drawn.
// In the phone app a target=_blank https link leaves the app (Safari / Chrome), which hands t.me links to Telegram.
export function TelegramIcon({ className = 'h-5 w-5' }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true">
      <circle cx="12" cy="12" r="12" fill="#29A9EB" />
      <path fill="#fff" d="M5.4 11.8 16.9 7.3c.5-.2 1 .1.8.9l-1.9 9.1c-.1.6-.5.8-1 .5l-2.9-2.1-1.4 1.3c-.2.2-.3.3-.6.3l.2-3 5.4-4.9c.2-.2 0-.3-.3-.1l-6.7 4.2-2.9-.9c-.6-.2-.6-.6.1-.9z" />
    </svg>
  );
}

export default function ContactAdmin({ url, label, className = '' }) {
  if (!url) return null;
  return (
    <a href={url} target="_blank" rel="noreferrer" data-testid="contact-admin"
      className={`inline-flex min-h-[44px] items-center justify-center gap-2 rounded-full bg-[#29A9EB] px-4 text-sm font-semibold text-white shadow-card transition hover:-translate-y-0.5 hover:brightness-105 ${className}`}>
      <TelegramIcon className="h-5 w-5 rounded-full ring-2 ring-white/60" />
      {label}
    </a>
  );
}
