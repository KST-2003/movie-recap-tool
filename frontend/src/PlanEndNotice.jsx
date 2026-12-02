import React from 'react';
import { useI18n } from './i18n.jsx';

// Owner, 2026-12-03: a yellow box when 7 days or less are left on the account, and during the 7 grace days after the end date
// (the account is on the Free plan then; not renewed by grace_until = suspended and its videos and data may be deleted).
// Backend: db.GRACE_DAYS, /api/auth/me plan_ended / paid_plan / grace_until.
const DAY = 86400000;
const PLAN = { plus: 'Plus', pro: 'Pro', free: 'Free' };

export function planEndState(account, now = Date.now()) {
  if (!account || account.is_admin || !account.expires_at) return null;
  const end = new Date(account.expires_at);
  if (account.plan_ended) {
    const until = account.grace_until ? new Date(account.grace_until) : new Date(end.getTime() + 7 * DAY);
    return { ended: true, end, until, days: Math.max(0, Math.ceil((until - now) / DAY)) };
  }
  const days = Math.ceil((end - now) / DAY);
  return days <= 7 ? { ended: false, end, days: Math.max(0, days) } : null;
}

export default function PlanEndNotice({ account, className = '' }) {
  const { lang } = useI18n();
  const st = planEndState(account);
  if (!st) return null;
  const my = lang === 'my';
  const date = (d) => d.toLocaleDateString(my ? 'my-MM' : [], { year: 'numeric', month: 'short', day: 'numeric' });
  const plan = PLAN[account.paid_plan || account.plan] || 'Pro';
  const title = st.ended
    ? (my ? `သင့် ${plan} plan သက်တမ်းကုန်သွားပါပြီ` : `Your ${plan} plan has ended`)
    : (my ? `သင့် plan သက်တမ်း ${st.days} ရက်သာ ကျန်ပါသည်` : `Your plan ends in ${st.days} day${st.days === 1 ? '' : 's'}`);
  const body = st.ended
    ? (my ? `${date(st.until)} အထိ (${st.days} ရက်) Free plan ဖြင့် ဆက်သုံးနိုင်ပါသည်။ ထိုရက်မတိုင်မီ plan အသစ် မတိုးပါက အကောင့်ကို ရပ်ဆိုင်းမည်ဖြစ်ပြီး ဗီဒီယိုများနှင့် ဒေတာအားလုံး ဆုံးရှုံးပါမည်။ သက်တမ်းတိုးရန် admin ကို ဆက်သွယ်ပါ။`
      : `You are on the Free plan until ${date(st.until)} (${st.days} day${st.days === 1 ? '' : 's'} left). If you do not renew before then, your account is suspended and all your videos and data will be lost. Contact the admin to renew.`)
    : (my ? `${date(st.end)} တွင် သက်တမ်းကုန်ပါမည်။ ထို့နောက် ၇ ရက်ကြာ Free plan ဖြင့်သာ သုံးနိုင်ပါမည်။ ထို ၇ ရက်အတွင်း plan အသစ် မတိုးပါက အကောင့်ကို ရပ်ဆိုင်းမည်ဖြစ်ပြီး ဗီဒီယိုများနှင့် ဒေတာအားလုံး ဆုံးရှုံးပါမည်။ သက်တမ်းတိုးရန် admin ကို ဆက်သွယ်ပါ။`
      : `It ends on ${date(st.end)}. After that you are on the Free plan for 7 days. If you do not renew within those 7 days, your account is suspended and all your videos and data will be lost. Contact the admin to renew.`);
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
