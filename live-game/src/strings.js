// All on-screen text. Burmese is the default; ?lang=en or the panel switch picks English.
export const STRINGS = {
  my: {
    title: 'ကန်မလား ကျမလား',
    joinHint: 'Comment မှာ အနီ သို့ အပြာ ရေးပြီး ဝင်ပါ',
    roseHint: 'Rose = အား +1',
    red: 'အနီအသင်း',
    blue: 'အပြာအသင်း',
    wins: '{team} အနိုင်ရ!',
    top: 'အားပေးအများဆုံး',
    welcome: '{name} ကြိုဆိုပါတယ်',
    shield: 'ဒိုင်းကာ!',
    ready: 'အသင့်ပြင်!',
    joined: '{name} → {team}',
    autoJoined: '{name} → {team} (အလိုအလျောက်)',
    shieldBlock: '{team} ဒိုင်းကာ ကွဲသွားပြီ!',
    score: 'အနိုင် {red} - {blue}',
    gift: '{name}: {gift} +{n}',
    switchLater: '{name} နောက်ပွဲမှ {team} ပြောင်းမည်',
    round: 'ပွဲ {n}',
  },
  en: {
    title: 'Kick or Fall',
    joinHint: 'Comment red or blue to join',
    roseHint: 'Rose = +1 energy',
    red: 'Red team',
    blue: 'Blue team',
    wins: '{team} wins!',
    top: 'Top supporters',
    welcome: 'Welcome {name}',
    shield: 'Shield!',
    ready: 'Get ready!',
    joined: '{name} → {team}',
    autoJoined: '{name} → {team} (auto)',
    shieldBlock: "{team}'s shield broke!",
    score: 'Wins {red} - {blue}',
    gift: '{name}: {gift} +{n}',
    switchLater: '{name} moves to {team} next round',
    round: 'Round {n}',
  },
};

export function t(lang, key, vars = {}) {
  const s = (STRINGS[lang] || STRINGS.my)[key] ?? STRINGS.en[key] ?? key;
  return s.replace(/\{(\w+)\}/g, (_, k) => (vars[k] ?? ''));
}
