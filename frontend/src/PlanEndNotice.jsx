import React from 'react';
import { useI18n } from './i18n.jsx';

// Owner, 2026-12-05: a yellow box when 5 days or less are left (was 7) (a Plus / Pro plan's end date, or the end of a Free plan's activated
// month), and after a paid plan ended. Nothing is suspended or deleted at the end: a paid plan becomes a Free account that is not
// activated (bought credits keep working at the normal rates); a Free month's end removes the key and expires the activation credits.
// Backend: /api/auth/me expires_at, plan_ended / paid_plan, gemini_key.active_until.
const DAY = 86400000;
export const NOTICE_DAYS = 5;
const PLAN = { plus: 'Plus', pro: 'Pro', free: 'Free' };

export function planEndState(account, now = Date.now()) {
  if (!account || account.is_admin || account.is_trial) return null;
  if (account.plan_ended) return { ended: true, kind: 'paid' };
  const freeUntil = account.gemini_key?.active_until;
  if (freeUntil) {
    const end = new Date(freeUntil);
    const days = Math.ceil((end - now) / DAY);
    return days <= NOTICE_DAYS ? { ended: false, kind: 'free', end, days: Math.max(0, days) } : null;
  }
  if (!account.expires_at) return null;
  const end = new Date(account.expires_at);
  const days = Math.ceil((end - now) / DAY);
  return days <= NOTICE_DAYS ? { ended: false, kind: 'paid', end, days: Math.max(0, days) } : null;
}

export default function PlanEndNotice({ account, className = '' }) {
  const { lang } = useI18n();
  const st = planEndState(account);
  if (!st) return null;
  const my = lang === 'my';
  const date = (d) => d.toLocaleDateString(my ? 'my-MM' : [], { year: 'numeric', month: 'short', day: 'numeric' });
  const plan = PLAN[account.paid_plan || account.plan] || 'Pro';
  const held = Number(account.held_credits || 0);
  const heldEn = held > 0 ? ` Your ${Math.floor(held).toLocaleString('en-US')} remaining plan credits are kept on hold: they can be used again after you activate the Free plan (500 THB) or renew.` : '';
  const heldMy = held > 0 ? ` ကျန်ရှိသော plan ခရက်ဒစ် ${Math.floor(held).toLocaleString('en-US')} ကို ခေတ္တ ရပ်ထားပါသည်။ Free plan (၅၀၀ ဘတ်) အသက်သွင်းပြီး သို့မဟုတ် သက်တမ်းတိုးပြီးမှ ပြန်သုံးနိုင်ပါမည်။` : '';
  let title, body;
  if (st.ended) {
    title = my ? `သင့် ${plan} plan သက်တမ်းကုန်သွားပါပြီ` : `Your ${plan} plan has ended`;
    body = (my ? 'သင်သည် ယခု Free plan တွင် ရှိပါသည်။ သက်တမ်းတိုးရန် Admin ကို ဆက်သွယ်ပါ။' : 'You are now on the Free plan. Contact the admin to renew your plan.') + (my ? heldMy : heldEn);
  } else if (st.kind === 'free') {
    title = my ? `Free plan အသက်သွင်းမှု ${st.days} ရက်သာ ကျန်ပါသည်` : `Your Free plan ends in ${st.days} day${st.days === 1 ? '' : 's'}`;
    body = my ? `${date(st.end)} တွင် ကုန်ပါမည်။ ဆက်သုံးရန် Admin ကို ဆက်သွယ်ပါ။` : `It ends on ${date(st.end)}. Contact the admin to renew your plan.`;
  } else {
    title = my ? `သင့် plan သက်တမ်း ${st.days} ရက်သာ ကျန်ပါသည်` : `Your plan ends in ${st.days} day${st.days === 1 ? '' : 's'}`;
    body = my ? `${date(st.end)} တွင် သက်တမ်းကုန်ပါမည်။ သက်တမ်းတိုးရန် Admin ကို ဆက်သွယ်ပါ။` : `It ends on ${date(st.end)}. Contact the admin to renew your plan.`;
  }
  return (
    <div role="alert" data-testid="plan-end-notice" className={`rounded-2xl border-2 border-amber-300 bg-amber-50 p-3 sm:p-4 text-amber-900 ${className}`}>
      <p className="flex items-center gap-2 text-sm font-bold">
        <svg viewBox="0 0 20 20" className="h-5 w-5 shrink-0 text-amber-500" fill="currentColor" aria-hidden="true"><path d="M10 2 1 18h18L10 2Zm-1 6h2v5H9V8Zm0 6h2v2H9v-2Z" /></svg>
        {title}
      </p>
      <p className="mt-1 text-xs leading-relaxed text-amber-900/90">{body}</p>
    </div>
  );
}
