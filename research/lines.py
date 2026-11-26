"""Shared Burmese test lines. 0-3 = the lines of backend/compare_tts.py (Gemini / Cloud clips + scores exist for them),
4-6 = the owner-approved recap translation (gemini_dub.DEFAULT_EXAMPLES)."""
LINES = [
    "မင်္ဂလာပါ။ ဒီနေ့ ကျွန်တော်တို့ ရုပ်ရှင်ကားတစ်ကား အကြောင်း ပြောပြပါမယ်။",
    "သူမက တံခါးကို ဖွင့်လိုက်တဲ့အခါ အခန်းထဲမှာ ဘယ်သူမှ မရှိတော့ဘူး။ ဒါပေမယ့် စားပွဲပေါ်မှာ စာတစ်စောင် ချန်ထားခဲ့တယ်။",
    "မလုပ်ပါနဲ့! ကျွန်တော့်ကို လွှတ်ပေးပါ! ဒီအတွက် မင်းနောင်တရရလိမ့်မယ်!",
    "နှစ်ပေါင်းများစွာ ကြာပြီးနောက်မှာတော့ သူတို့နှစ်ယောက် ပြန်ဆုံကြပြီး အရင်ကလို ပြုံးပြုံးရွှင်ရွှင် စကားပြောခဲ့ကြတယ်။",
    "ညီအစ်မနှစ်ယောက်က ကြင်ဖက်ရွေးပွဲမှာ အခွင့်အရေးပျက်အောင် လုပ်ကြတယ်။",
    "ညီမဖြစ်သူက ဝက်ပေါင်ကို အငမ်းမရ စားနေချိန်မှာ အစ်မဖြစ်သူက ပန်းကန်ထဲ အစာတွေ ထပ်ထည့်ပေးနေတယ်။",
    "စားသောက်ပုံယဉ်ကျေးမှု ဆိုးလေလေ ဘယ်သူမှ မရွေးလေလေ ဖြစ်မယ်လို့ သူတို့တွေ ထင်ထားကြတယ်။",
]
# Reference clips for cloning (path from repo root, exact text spoken in it). Test only: these are Google Cloud TTS clips;
# a product voice would be cloned from a voice actor we have the rights to.
REFS = {
    "clone_f": ("backend/compare_tts/cloud__gemini-2.5-flash-tts__Kore__0.wav", LINES[0]),
    "clone_m": ("backend/compare_tts/cloud__gemini-2.5-flash-tts__Charon__0.wav", LINES[0]),
}
