import React from 'react';
import { useI18n } from './i18n.jsx';

// Owner, 2026-12-04: a yellow box when 7 days or less are left (a Plus / Pro plan's end date, or the end of a Free plan's activated
// month), and after a paid plan ended. Nothing is suspended or deleted at the end: a paid plan becomes a Free account that is not
// activated (bought credits keep working at the normal rates); a Free month's end removes the key and expires the activation credits.
// Backend: /api/auth/me expires_at, plan_ended / paid_plan, gemini_key.active_until.
const DAY = 86400000;
const PLAN = { plus: 'Plus', pro: 'Pro', free: 'Free' };

export function planEndState(account, now = Date.now()) {
  if (!account || account.is_admin || account.is_trial) return null;
  if (account.plan_ended) return { ended: true, kind: 'paid' };
  const freeUntil = account.gemini_key?.active_until;
  if (freeUntil) {
    const end = new Date(freeUntil);
    const days = Math.ceil((end - now) / DAY);
    return days <= 7 ? { ended: false, kind: 'free', end, days: Math.max(0, days) } : null;
  }
  if (!account.expires_at) return null;
  const end = new Date(account.expires_at);
  const days = Math.ceil((end - now) / DAY);
  return days <= 7 ? { ended: false, kind: 'paid', end, days: Math.max(0, days) } : null;
}

export default function PlanEndNotice({ account, className = '' }) {
  const { lang } = useI18n();
  const st = planEndState(account);
  if (!st) return null;
  const my = lang === 'my';
  const date = (d) => d.toLocaleDateString(my ? 'my-MM' : [], { year: 'numeric', month: 'short', day: 'numeric' });
  const plan = PLAN[account.paid_plan || account.plan] || 'Pro';
  let title, body;
  if (st.ended) {
    title = my ? `သင့် ${plan} plan သက်တမ်းကုန်သွားပါပြီ` : `Your ${plan} plan has ended`;
    body = my ? 'သင့်အကောင့်သည် ယခု အသက်မသွင်းထားသော Free အကောင့် ဖြစ်ပါသည်။ ဘာမှ မဖျက်ပါ၊ ဝယ်ထားသော ခရက်ဒစ်ဖြင့် ပုံမှန်နှုန်းဖြင့် ဗီဒီယို ဆက်လုပ်နိုင်ပါသည်။ သက်တမ်းတိုးရန် admin ကို ဆက်သွယ်ပါ။'
      : 'Your account is now a Free account that is not activated. Nothing is deleted, and you can keep making videos with your bought credits at the normal rates. Contact the admin to renew.';
  } else if (st.kind === 'free') {
    title = my ? `Free plan အသက်သွင်းမှု ${st.days} ရက်သာ ကျန်ပါသည်` : `Your Free plan ends in ${st.days} day${st.days === 1 ? '' : 's'}`;
    body = my ? `${date(st.end)} တွင် ကုန်ပါမည်။ ထို့နောက် သင့် Gemini API key ကို ဖယ်ရှားပြီး မသုံးရသေးသော အသက်သွင်း ခရက်ဒစ်များ ကုန်ဆုံးပါမည်။ ဆက်သုံးရန် ၅၀၀ ဘတ် ပေးချေပြီး admin ကို ထပ်မံ အသက်သွင်းခိုင်းပါ။ ဝယ်ထားသော ခရက်ဒစ် မပျောက်ပါ။`
      : `It ends on ${date(st.end)}. Then your Gemini API key is removed and unused activation credits expire. To continue, pay 500 THB and ask the admin to activate it again. Bought credits are kept.`;
  } else {
    title = my ? `သင့် plan သက်တမ်း ${st.days} ရက်သာ ကျန်ပါသည်` : `Your plan ends in ${st.days} day${st.days === 1 ? '' : 's'}`;
    body = my ? `${date(st.end)} တွင် သက်တမ်းကုန်ပါမည်။ ထို့နောက် အကောင့်သည် အသက်မသွင်းထားသော Free အကောင့် ဖြစ်သွားပါမည် (ဘာမှ မဖျက်ပါ၊ ဝယ်ထားသော ခရက်ဒစ် ဆက်သုံးနိုင်ပါသည်)။ သက်တမ်းတိုးရန် admin ကို ဆက်သွယ်ပါ။`
      : `It ends on ${date(st.end)}. After that your account becomes a Free account that is not activated (nothing is deleted; bought credits keep working). Contact the admin to renew.`;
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
