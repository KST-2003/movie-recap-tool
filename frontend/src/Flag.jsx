import React from 'react';

// Small round-cornered flags for the language switch (drawn, not emoji: Windows shows emoji flags as letters).
// my = Myanmar, en = United Kingdom. Keep the copies in admin/src and website/src the same.
export default function Flag({ code, className = 'h-3 w-[1.125rem]' }) {
  if (code === 'my') {
    return (
      <svg viewBox="0 0 18 12" className={`${className} shrink-0 overflow-hidden rounded-[2px] shadow-[0_0_0_0.5px_rgba(0,0,0,0.18)]`} aria-hidden="true">
        <rect width="18" height="4" fill="#FECB00" />
        <rect y="4" width="18" height="4" fill="#34B233" />
        <rect y="8" width="18" height="4" fill="#EA2839" />
        <path d="M9 1.6l1.18 3.63h3.82l-3.09 2.24 1.18 3.63L9 8.86 5.91 11.1l1.18-3.63L4 5.23h3.82z" fill="#fff" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 60 40" className={`${className} shrink-0 overflow-hidden rounded-[2px] shadow-[0_0_0_0.5px_rgba(0,0,0,0.18)]`} aria-hidden="true">
      <clipPath id="flag-uk"><rect width="60" height="40" /></clipPath>
      <g clipPath="url(#flag-uk)">
        <rect width="60" height="40" fill="#012169" />
        <path d="M0 0l60 40M60 0L0 40" stroke="#fff" strokeWidth="8" />
        <path d="M0 0l60 40M60 0L0 40" stroke="#C8102E" strokeWidth="3" />
        <path d="M30 0v40M0 20h60" stroke="#fff" strokeWidth="12" />
        <path d="M30 0v40M0 20h60" stroke="#C8102E" strokeWidth="7" />
      </g>
    </svg>
  );
}
