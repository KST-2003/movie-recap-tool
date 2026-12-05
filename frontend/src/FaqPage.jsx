import React, { useMemo, useState } from 'react';
import { useI18n } from './i18n.jsx';
import { isNative } from './native.js';

// Help / FAQ page (owner, 2026-12-01). Rules for the texts: never name the AI models / providers we use and never quote prices
// (both confidential); everything else describes how the app really works (keep in sync with CLAUDE.md when a rule changes).
// Burmese written by an AI assistant: needs a native read. Search looks in the question AND answer, in both languages.
const FAQ = [
  ['Getting started', 'စတင်အသုံးပြုခြင်း', [
    ['What does Recat Studio do?', 'Recat Studio ဘာလုပ်ပေးသလဲ။',
      'You give it a short video in Chinese, Thai or English. It translates the speech into Burmese, adds a Burmese voice-over and Burmese subtitles, and can blur the original subtitles, add your logo, change the format and more.',
      'တရုတ်၊ ထိုင်း သို့မဟုတ် အင်္ဂလိပ် စကားပြော ဗီဒီယိုတိုကို ထည့်ပေးလိုက်ရုံဖြင့် မြန်မာလို ဘာသာပြန်ပြီး မြန်မာအသံ နှင့် မြန်မာစာတန်းထိုး ထည့်ပေးပါသည်။ မူရင်းစာတန်းကို ဝါးပေးခြင်း၊ လိုဂို ထည့်ခြင်း၊ ပုံစံ (format) ပြောင်းခြင်းများလည်း ပြုလုပ်နိုင်ပါသည်။'],
    ['How do I get an account?', 'အကောင့် ဘယ်လိုရနိုင်သလဲ။',
      'Accounts are made by our admins. You receive a username and password from the admin and log in with them. If someone gave you a referral code, type it in the optional field on the login page.',
      'အကောင့်များကို admin များက ပြုလုပ်ပေးပါသည်။ admin ထံမှ အသုံးပြုသူအမည် နှင့် စကားဝှက် ရရှိပြီး ၎င်းတို့ဖြင့် ဝင်ရောက်ပါ။ ရည်ညွှန်းကုဒ် ရထားပါက login စာမျက်နှာရှိ (မထည့်လည်းရ) အကွက်တွင် ထည့်ပါ။'],
    ['What is a trial account?', 'Trial အကောင့် ဆိုတာ ဘာလဲ။',
      'A trial account can make videos within the daily and monthly credits the admin set for it, on any number of devices. It cannot buy extra credits. Ask the admin to upgrade it to a full account.',
      'Trial အကောင့်ဖြင့် admin သတ်မှတ်ထားသော နေ့စဉ် နှင့် လစဉ် ခရက်ဒစ်အတွင်း စက်အရေအတွက် အကန့်အသတ်မရှိ ဗီဒီယို ပြုလုပ်နိုင်ပါသည်။ ခရက်ဒစ် ထပ်ဝယ်၍ မရပါ။ အပြည့်အစုံ အကောင့်အဖြစ် ပြောင်းရန် admin ကို ဆက်သွယ်ပါ။'],
    ['What are the Free, Plus and Pro plans?', 'Free၊ Plus နှင့် Pro plan များ ဆိုတာ ဘာလဲ။',
      'Free: anyone can make a Free account on the login page. The admin activates it for one month at a time (500 THB a month): during that month you add your own Gemini API key, and Hla Hla, Nwe Nwe, Zayar, Kaung and subtitles only are free with no daily limit. Every other voice and thumbnails use credits; you get 10 credits to try them. When the month ends your key is removed and the 10 credits expire; ask the admin to activate it again. Without activation you can still make videos with bought credits at the normal rates. Plus: 2,000 credits a month, all Standard voices plus the natural narrator and character voices, with the editor. Pro: 2,300 credits a month, every voice including High quality with emotion. Plan credits reset each month. Buying 2 or more months at once costs less (the saving is shown on the Profile page). A trial login is shared by many people: each device gets a few minutes once and sees only its own videos. To get or renew a plan, contact the admin team.',
      'Free: Login စာမျက်နှာမှ မည်သူမဆို Free အကောင့် ဖွင့်နိုင်ပါသည်။ Admin က တစ်ကြိမ်လျှင် တစ်လ (တစ်လ ၅၀၀ ဘတ်) အသက်သွင်းပေးပါသည်။ ထိုတစ်လအတွင်း ကိုယ်ပိုင် Gemini API key ထည့်နိုင်ပြီး လှလှ၊ နွယ်နွယ်၊ ဇေယျာ၊ ကောင်း နှင့် စာတန်းထိုးသီးသန့်ကို နေ့စဉ် ကန့်သတ်ချက်မရှိ အခမဲ့ သုံးနိုင်ပါသည်။ အခြားအသံများနှင့် Thumbnail များ ခရက်ဒစ် သုံးပြီး စမ်းသုံးရန် ခရက်ဒစ် ၁၀ ရပါသည်။ လကုန်လျှင် key ကို ဖယ်ရှားပြီး ခရက်ဒစ် ၁၀ လည်း ကုန်ဆုံးပါမည်။ ထပ်မံ အသက်သွင်းရန် admin ကို ဆက်သွယ်ပါ။ အသက်မသွင်းထားလည်း ဝယ်ထားသော ခရက်ဒစ်ဖြင့် ပုံမှန်နှုန်းဖြင့် ဗီဒီယို ပြုလုပ်နိုင်ပါသည်။ Plus: တစ်လ ၂,၀၀၀ ခရက်ဒစ်၊ Standard အသံအားလုံး နှင့် သဘာဝကျသော ဇာတ်ကြောင်းပြော၊ ဇာတ်ကောင် အသံများ၊ Editor ပါ။ Pro: တစ်လ ၂,၃၀၀ ခရက်ဒစ်၊ ခံစားချက်ပါ High quality အပါအဝင် အသံအားလုံး။ Plan ခရက်ဒစ်များ လစဉ် ပြန်စပါသည်။ ၂ လ နှင့်အထက် တစ်ခါတည်း ဝယ်လျှင် ပိုသက်သာပါသည် (Profile စာမျက်နှာတွင် ပြထားသည်)။ စမ်းသပ် login ကို လူများစွာ မျှသုံးပြီး စက်တစ်လုံးစီသည် မိနစ်အနည်းငယ်ကို တစ်ကြိမ်သာ ရကာ ၎င်း၏ ဗီဒီယိုများကိုသာ မြင်ရပါသည်။ Plan ရယူရန် သို့မဟုတ် သက်တမ်းတိုးရန် admin အဖွဲ့ထံ ဆက်သွယ်ပါ။'],
    ['Can I use my account on two phones?', 'ဖုန်းနှစ်လုံးတွင် အကောင့်တစ်ခုတည်း သုံးလို့ရသလား။',
      'One login works on one device at a time. When you log in on a new device, the oldest device is signed out. A video that is already being made keeps going and appears in My videos on the new device.',
      'Login တစ်ခုကို တစ်ကြိမ်လျှင် စက်တစ်လုံးတွင်သာ သုံးနိုင်ပါသည်။ စက်အသစ်တွင် ဝင်လိုက်ပါက အဟောင်းဆုံးစက်မှ အလိုအလျောက် ထွက်သွားပါမည်။ ပြုလုပ်နေဆဲ ဗီဒီယိုသည် ဆက်လက်ပြုလုပ်နေပြီး စက်အသစ်ရှိ "ကျွန်ုပ်၏ ဗီဒီယိုများ" တွင် တွေ့ရပါမည်။'],
  ]],
  ['Making a video', 'ဗီဒီယို ပြုလုပ်ခြင်း', [
    ['Which languages are supported?', 'ဘယ်ဘာသာစကားတွေ ရသလဲ။',
      'Speech in Chinese, Thai or English is translated into Burmese.',
      'တရုတ်၊ ထိုင်း သို့မဟုတ် အင်္ဂလိပ် စကားပြောကို မြန်မာဘာသာသို့ ပြန်ဆိုပေးပါသည်။'],
    ['How long can my video be?', 'ဗီဒီယို ဘယ်လောက်ရှည်ရှည် ထည့်လို့ရသလဲ။',
      'Up to 10 minutes. A longer video is accepted, but only its first 10 minutes are used, and only those minutes are counted.',
      'အများဆုံး ၁၀ မိနစ်ဖြစ်ပါသည်။ ပိုရှည်သော ဗီဒီယိုကို လက်ခံသော်လည်း ပထမ ၁၀ မိနစ်ကိုသာ အသုံးပြုပြီး ထိုမိနစ်များကိုသာ ရေတွက်ပါသည်။'],
    ['How do I add a video?', 'ဗီဒီယို ဘယ်လိုထည့်ရမလဲ။',
      isNative
        ? 'Tap the video field on the Create page and choose a video from your phone.'
        : 'Choose a file on the Create page, drag and drop it onto the page, or paste a RedNote or YouTube link and tap "Get video".',
      isNative
        ? 'ဖန်တီးရန် စာမျက်နှာရှိ ဗီဒီယို အကွက်ကို နှိပ်ပြီး ဖုန်းထဲမှ ဗီဒီယိုကို ရွေးပါ။'
        : 'ဖန်တီးရန် စာမျက်နှာတွင် ဖိုင်ရွေးပါ၊ စာမျက်နှာပေါ်သို့ ဆွဲချပါ၊ သို့မဟုတ် RedNote / YouTube link ကို ထည့်ပြီး "Get video" ကို နှိပ်ပါ။'],
    ['What is the difference between Recap and Full movie?', 'Recap နှင့် Full movie ဘာကွာသလဲ။',
      'Recap: one storyteller voice narrates the whole video, best for recap clips. Full movie / drama: each character gets their own voice, for films and series with dialogue.',
      'Recap: အသံတစ်မျိုးတည်းဖြင့် ဗီဒီယိုတစ်ခုလုံးကို ဇာတ်ကြောင်းပြောပြပါသည် (recap ဗီဒီယိုများအတွက် အသင့်တော်ဆုံး)။ Full movie / drama: ဇာတ်ကောင်တစ်ဦးချင်းစီကို ကိုယ်ပိုင်အသံ ပေးပါသည် (စကားပြောများသော ရုပ်ရှင်နှင့် ဇာတ်လမ်းတွဲများအတွက်)။'],
    ['What is the difference between Standard and High quality voice?', 'Standard နှင့် High quality အသံ ဘာကွာသလဲ။',
      'Standard has several clear Burmese voices (female and male) and is very steady. High quality has many more voices and character voices with more natural, expressive speech. If High quality shows "Busy", choose Standard or try again later.',
      'Standard တွင် ကြည်လင်သော မြန်မာအသံ အမျိုးသမီးနှင့် အမျိုးသား အသံ အများအပြား ရှိပြီး အလွန်တည်ငြိမ်ပါသည်။ High quality တွင် အသံနှင့် ဇာတ်ကောင်အသံ များစွာ ရှိပြီး ပိုမို သဘာဝကျ၍ ခံစားချက်ပါပါသည်။ High quality တွင် "Busy" ပြနေပါက Standard ကို ရွေးပါ သို့မဟုတ် နောက်မှ ထပ်ကြိုးစားပါ။'],
    ['What can I get as a result?', 'ဘယ်လို ရလဒ်မျိုး ရနိုင်သလဲ။',
      'Three choices: Burmese voice-over with subtitles, voice-over only (no subtitles), or Burmese subtitles only (the original sound stays).',
      'ရွေးချယ်စရာ သုံးမျိုး ရှိပါသည်- မြန်မာအသံ နှင့် စာတန်းထိုး၊ အသံသာ (စာတန်းမပါ)၊ သို့မဟုတ် မြန်မာစာတန်းထိုးသာ (မူရင်းအသံ ဆက်ရှိနေမည်)။'],
    ['How long does it take?', 'ဘယ်လောက်ကြာမလဲ။',
      'Usually a few minutes, roughly as long as the video or less. The progress panel shows each step and the time left. When many people are making videos you may wait in line first; the app shows your place.',
      'ပုံမှန်အားဖြင့် မိနစ်အနည်းငယ်သာ ကြာပြီး ဗီဒီယိုအရှည်ခန့် သို့မဟုတ် ထို့ထက်နည်းပါသည်။ လုပ်ဆောင်နေသည့် အဆင့်တိုင်း နှင့် ကျန်ချိန်ကို ပြသပေးပါသည်။ လူများစွာ တစ်ပြိုင်နက် သုံးနေပါက တန်းစီစောင့်ရနိုင်ပြီး သင့်အလှည့်ကို ပြပေးပါသည်။'],
    ['What is "Render on my device"?', '"Render on my device" ဆိုတာ ဘာလဲ။',
      'The translation and voice are made on our server, and the final video is drawn by your own phone or computer, which is often faster. Keep the screen open until it finishes; if it stops, the server finishes the video for you automatically.',
      'ဘာသာပြန်ခြင်းနှင့် အသံကို ကျွန်ုပ်တို့ server တွင် ပြုလုပ်ပြီး နောက်ဆုံး ဗီဒီယိုကို သင့်ဖုန်း သို့မဟုတ် ကွန်ပျူတာက ဆွဲပေးပါသည် (များသောအားဖြင့် ပိုမြန်ပါသည်)။ ပြီးဆုံးသည်အထိ screen ကို ဖွင့်ထားပါ။ ရပ်သွားပါက server က အလိုအလျောက် ဆက်လုပ်ပေးပါမည်။'],
    ['Can I save my settings for next time?', 'Setting တွေကို နောက်တစ်ခါအတွက် သိမ်းထားလို့ရသလား။',
      'Yes. Save up to 5 presets on the Presets page and pick one with the "Preset" button, or tap "Use previous settings" to repeat your last video\'s settings. Your logo file and hand-drawn blur boxes are not saved in presets.',
      'ရပါသည်။ Presets စာမျက်နှာတွင် preset ၅ ခုအထိ သိမ်းပြီး "Preset" ခလုတ်ဖြင့် ရွေးနိုင်ပါသည်၊ သို့မဟုတ် "Use previous settings" ကို နှိပ်၍ နောက်ဆုံးဗီဒီယို၏ setting များကို ပြန်သုံးနိုင်ပါသည်။ လိုဂိုဖိုင် နှင့် ကိုယ်တိုင်ဆွဲထားသော blur အကွက်များကို preset တွင် မသိမ်းပါ။'],
  ]],
  ['Editing', 'ပြင်ဆင်ခြင်း', [
    ['Can I change the text or voice after the video is made?', 'ဗီဒီယိုပြီးမှ စာ သို့မဟုတ် အသံကို ပြင်လို့ရသလား။',
      'Yes. Under the result, the editor lets you change any line\'s text, its start time, voice speed or character voice, split or delete lines, and listen to a line before applying. Then tap "Apply changes & re-render". Only the changed lines get a new voice.',
      'ရပါသည်။ ရလဒ်အောက်ရှိ editor တွင် စာကြောင်းတိုင်း၏ စာသား၊ စတင်ချိန်၊ အသံအမြန်နှုန်း သို့မဟုတ် ဇာတ်ကောင်အသံကို ပြောင်းခြင်း၊ စာကြောင်း ခွဲခြင်း/ဖျက်ခြင်း၊ မသုံးမီ နားထောင်ကြည့်ခြင်း ပြုလုပ်နိုင်ပါသည်။ ထို့နောက် "Apply changes & re-render" ကို နှိပ်ပါ။ ပြင်ထားသော စာကြောင်းများကိုသာ အသံအသစ် ပြုလုပ်ပါသည်။'],
    ['Do edits use my credits?', 'ပြင်ဆင်ခြင်းက ခရက်ဒစ်တွေ သုံးသလား။',
      'The first 3 re-renders of each video are free. After that, a re-render uses 40% of the video\'s credits (at least 1 credit). The Apply button tells you before you press it.',
      'ဗီဒီယိုတစ်ခုစီအတွက် ပထမ re-render ၃ ကြိမ် အခမဲ့ဖြစ်ပါသည်။ ထို့နောက် re-render တစ်ကြိမ်လျှင် ဗီဒီယို၏ ခရက်ဒစ် ၄၀% (အနည်းဆုံး ၁ ခရက်ဒစ်) ကို သုံးပါသည်။ Apply ခလုတ်တွင် မနှိပ်မီ ကြိုပြပေးပါသည်။'],
    ['How do I hide the original subtitles or a watermark?', 'မူရင်းစာတန်း သို့မဟုတ် watermark ကို ဘယ်လိုဖျောက်ရမလဲ။',
      'Original subtitles are found and blurred automatically. In the editor, the Blur track lets you split or remove the blur where you do not need it. You can also draw blur boxes in the preview before generating, for example over a watermark.',
      'မူရင်းစာတန်းများကို အလိုအလျောက် ရှာပြီး ဝါးပေးပါသည်။ Editor ရှိ Blur track တွင် မလိုသောနေရာများ၌ blur ကို ခွဲ သို့မဟုတ် ဖယ်နိုင်ပါသည်။ ဗီဒီယို မပြုလုပ်မီ preview တွင် blur အကွက်များကို ကိုယ်တိုင် ဆွဲနိုင်ပါသည် (ဥပမာ watermark ပေါ်တွင်)။'],
    ['Can I change how the subtitles look?', 'စာတန်းထိုး ပုံစံကို ပြောင်းလို့ရသလား။',
      'Yes: font, size, colours, background box, outline and position (drag the sample line up or down in the preview). Choose it before generating or later in the editor. A subtitle is never more than 2 lines; long text gets a smaller font.',
      'ရပါသည်- font၊ အရွယ်အစား၊ အရောင်၊ နောက်ခံအကွက်၊ အနားသတ်လိုင်း နှင့် နေရာ (preview ရှိ နမူနာစာကြောင်းကို အပေါ်/အောက် ဆွဲရွှေ့ပါ)။ မပြုလုပ်မီ သို့မဟုတ် editor တွင် နောက်မှ ရွေးနိုင်ပါသည်။ စာတန်းတစ်ခုသည် ၂ ကြောင်းထက် မပိုပါ၊ စာရှည်ပါက font သေးသွားပါမည်။'],
  ]],
  ['Credits', 'ခရက်ဒစ်များ', [
    ['How are my credits counted?', 'ခရက်ဒစ်တွေကို ဘယ်လိုရေတွက်သလဲ။',
      'By the length of the video you upload (at most 10 minutes) and its voice, per minute: 2 credits with Hla Hla, Nwe Nwe, Zayar or Kaung (0 on an active Free plan), 3 with Moe Moe or Ko Ko, 4 with the natural voices, 8 with High quality, 1 for subtitles only (0 on an active Free plan). Plan credits come each month; see them in the menu and on the Profile page (tap "Usage details" for more). Bought or gift credits are kept separately and used only when the plan\'s credits are used up.',
      'ထည့်လိုက်သော ဗီဒီယို၏ အရှည် (အများဆုံး ၁၀ မိနစ်) နှင့် အသံအမျိုးအစားဖြင့် တစ်မိနစ်လျှင် ရေတွက်ပါသည် - လှလှ၊ နွယ်နွယ်၊ ဇေယျာ၊ ကောင်း ဖြင့် ၂ ခရက်ဒစ် (အသက်သွင်းထားသော Free plan တွင် ၀)၊ မိုးမိုး သို့မဟုတ် ကိုကို ဖြင့် ၃၊ သဘာဝအသံဖြင့် ၄၊ High quality ဖြင့် ၈၊ စာတန်းထိုးသာ ၁ (အသက်သွင်းထားသော Free plan တွင် ၀)။ Plan ခရက်ဒစ်များ လစဉ် ရပြီး menu နှင့် Profile စာမျက်နှာတွင် ကြည့်နိုင်ပါသည်။ ဝယ်ထားသော / လက်ဆောင် ခရက်ဒစ်များကို သီးခြား သိမ်းထားပြီး plan ခရက်ဒစ် ကုန်မှသာ သုံးပါသည်။'],
    ['What happens if a video fails or I cancel it?', 'ဗီဒီယို မအောင်မြင်ရင် သို့မဟုတ် ပယ်ဖျက်ရင် ဘာဖြစ်မလဲ။',
      'If it was still waiting in line, nothing is counted. Once it has started, the credits are used even if it fails or you cancel, because the work has already been done. After 5 failed or cancelled videos in a row, new uploads pause for a few hours; you can ask the admin to review it.',
      'တန်းစီစောင့်နေဆဲ ဖြစ်ပါက ဘာမှ မရေတွက်ပါ။ စတင်ပြီးပါက အလုပ်လုပ်ပြီး ဖြစ်သောကြောင့် မအောင်မြင်သော်လည်း သို့မဟုတ် ပယ်ဖျက်သော်လည်း ခရက်ဒစ်များကို သုံးပြီး ဖြစ်ပါသည်။ ဆက်တိုက် ၅ ကြိမ် မအောင်မြင်/ပယ်ဖျက်ပါက ဗီဒီယိုအသစ်တင်ခြင်းကို နာရီအနည်းငယ် ခေတ္တရပ်ထားပါမည်၊ admin ကို ပြန်လည်စစ်ဆေးရန် တောင်းဆိုနိုင်ပါသည်။'],
    ['How do I get more credits?', 'ခရက်ဒစ် ထပ်ဘယ်လို ရနိုင်သလဲ။',
      isNative
        ? 'Buy credits on our website (Top up), or contact the admin. Bought credits never expire.'
        : 'Open Top up, choose a pack, pay with the QR code and upload your payment slip. An admin checks it and adds the credits. Bought credits never expire.',
      isNative
        ? 'ကျွန်ုပ်တို့ website (Top up) တွင် ခရက်ဒစ်ဝယ်ပါ သို့မဟုတ် admin ကို ဆက်သွယ်ပါ။ ဝယ်ထားသော ခရက်ဒစ်များ သက်တမ်းမကုန်ပါ။'
        : 'Top up ကို ဖွင့်ပြီး package တစ်ခုရွေးကာ QR ဖြင့် ငွေပေးချေပြီး ငွေလွှဲ slip ကို တင်ပါ။ admin က စစ်ဆေးပြီး ခရက်ဒစ်များ ထည့်ပေးပါမည်။ ဝယ်ထားသော ခရက်ဒစ်များ သက်တမ်းမကုန်ပါ။'],
  ]],
  ['My videos & account', 'ကျွန်ုပ်၏ ဗီဒီယိုများ နှင့် အကောင့်', [
    ['How long are my videos kept?', 'ဗီဒီယိုတွေကို ဘယ်လောက်ကြာ သိမ်းထားသလဲ။',
      'Finished videos stay in My videos for 14 days, and can be edited during that time. Download the ones you want to keep.',
      'ပြီးဆုံးသော ဗီဒီယိုများကို My videos တွင် ၁၄ ရက် သိမ်းထားပြီး ထိုအချိန်အတွင်း ပြင်ဆင်နိုင်ပါသည်။ သိမ်းထားလိုသည်များကို download ဆွဲထားပါ။'],
    ['Who can see my videos?', 'ကျွန်ုပ်၏ ဗီဒီယိုတွေကို ဘယ်သူ မြင်နိုင်သလဲ။',
      'Only you. Download links are private and expire. Videos are deleted automatically after 14 days, or right away when you delete them.',
      'သင်တစ်ဦးတည်းသာ မြင်နိုင်ပါသည်။ Download link များသည် သီးသန့်ဖြစ်ပြီး သက်တမ်းကုန်ပါသည်။ ဗီဒီယိုများကို ၁၄ ရက်ပြည့်လျှင် အလိုအလျောက် ဖျက်ပြီး သင်ဖျက်လိုက်ပါက ချက်ချင်း ဖျက်ပါသည်။'],
    ['What is my invite code?', 'ကျွန်ုပ်၏ ဖိတ်ခေါ်ကုဒ် ဆိုတာ ဘာလဲ။',
      'In your account menu, tap "Get my invite code" and share it with friends. When they log in for the first time with your code, it counts as you bringing them; the menu shows how many joined.',
      'Account menu တွင် "Get my invite code" ကို နှိပ်ပြီး သူငယ်ချင်းများထံ မျှဝေပါ။ သူတို့ ပထမဆုံး ဝင်ရောက်ချိန်တွင် သင့်ကုဒ်ကို ထည့်ပါက သင်ခေါ်လာသူအဖြစ် ရေတွက်ပြီး ဝင်ရောက်လာသူ အရေအတွက်ကို menu တွင် ပြပါသည်။'],
    ['My account says it is suspended or has ended. What now?', 'အကောင့် ဆိုင်းငံ့ထားသည် / သက်တမ်းကုန်သည် ဟု ပြနေပါသည်။',
      'Plans are made for a number of months. A yellow notice appears 5 days before the end. When a Plus or Pro plan ends, your account becomes a Free account: nothing is deleted, and the plan credits you had left are kept on hold (you cannot use them, and they are not removed). When the admin activates your Free plan (500 THB a month: your Gemini key box opens and you get 10 credits) or renews your plan, the credits on hold can be used again. Bought credits are separate: they never expire and work at any time. A Free activation lasts one month; when it ends, your Gemini key is removed, the 10 activation credits expire and plan credits go back on hold. Contact the admin to renew or activate again. Only a trial login is closed at its end date.',
      'Plan များကို လအရေအတွက် သတ်မှတ်၍ ပြုလုပ်ပေးပါသည်။ သက်တမ်းမကုန်မီ ၅ ရက်အလိုတွင် အဝါရောင် သတိပေးချက် ပြပါမည်။ Plus သို့မဟုတ် Pro သက်တမ်းကုန်လျှင် အကောင့်သည် Free အကောင့် ဖြစ်သွားပါမည်။ ဘာမှ မဖျက်ပါ၊ ကျန်ရှိသော plan ခရက်ဒစ်ကို ခေတ္တ ရပ်ထားပါမည် (မသုံးနိုင်သော်လည်း မဖျက်ပါ)။ Admin က Free plan ကို အသက်သွင်းပေးလျှင် (တစ်လ ၅၀၀ ဘတ်- Gemini key ထည့်ရန်နေရာ ပွင့်ပြီး ခရက်ဒစ် ၁၀ ရပါမည်) သို့မဟုတ် သက်တမ်းတိုးပေးလျှင် ရပ်ထားသော ခရက်ဒစ်ကို ပြန်သုံးနိုင်ပါမည်။ ဝယ်ထားသော ခရက်ဒစ်သည် သီးခြားဖြစ်ပြီး သက်တမ်း မကုန်ဘဲ အချိန်မရွေး သုံးနိုင်ပါသည်။ Free အသက်သွင်းမှုသည် တစ်လသာ ခံပြီး လကုန်လျှင် Gemini key ကို ဖယ်ရှားကာ အသက်သွင်း ခရက်ဒစ် ၁၀ ကုန်ဆုံးပြီး plan ခရက်ဒစ်ကို ပြန်ရပ်ထားပါမည်။ သက်တမ်းတိုးရန် သို့မဟုတ် ထပ်မံ အသက်သွင်းရန် admin ကို ဆက်သွယ်ပါ။ Trial login သာ သက်တမ်းကုန်ရက်တွင် ပိတ်ပါသည်။'],
    ['How do I delete my account?', 'အကောင့်ကို ဘယ်လိုဖျက်ရမလဲ။',
      'Open the account menu, tap "Delete my account" and enter your password. Your videos and files are removed and any bought credits left are lost. This cannot be undone.',
      'Account menu ကို ဖွင့်ပြီး "Delete my account" ကို နှိပ်ကာ စကားဝှက် ထည့်ပါ။ ဗီဒီယိုများ နှင့် ဖိုင်များ ဖျက်သွားပြီး ကျန်ရှိသော ဝယ်ထားသည့် ခရက်ဒစ်များလည်း ဆုံးရှုံးပါမည်။ ပြန်ပြင်၍ မရပါ။'],
    ['I need more help. Who do I contact?', 'နောက်ထပ် အကူအညီ လိုပါသည်။ ဘယ်သူ့ကို ဆက်သွယ်ရမလဲ။',
      'Contact the admin who gave you your account, or write to info@trustedbrothers.co.',
      'သင့်ကို အကောင့်ပေးခဲ့သော admin ကို ဆက်သွယ်ပါ သို့မဟုတ် info@trustedbrothers.co သို့ ရေးပို့ပါ။'],
  ]],
];

export const FAQ_COUNT = FAQ.reduce((n, [, , items]) => n + items.length, 0);

function Item({ q, a, open, onToggle }) {
  return (
    <div className="rounded-2xl border border-violet-100 bg-white">
      <button type="button" onClick={onToggle} aria-expanded={open} className="flex w-full items-start justify-between gap-3 px-4 py-3 text-left">
        <span className="text-sm font-medium text-ink">{q}</span>
        <span className={`mt-0.5 shrink-0 text-violet-500 transition-transform ${open ? 'rotate-45' : ''}`} aria-hidden="true">+</span>
      </button>
      {open && <p className="px-4 pb-4 text-sm leading-relaxed text-ink-soft animate-rise">{a}</p>}
    </div>
  );
}

export default function FaqPage() {
  const { tr, lang } = useI18n();
  const my = lang === 'my';
  const [q, setQ] = useState('');
  const [open, setOpen] = useState(null);
  const groups = useMemo(() => {
    const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    return FAQ.map(([en, mm, items]) => [my ? mm : en,
      items.filter((it) => { const hay = it.join(' ').toLowerCase(); return words.every((w) => hay.includes(w)); })
        .map(([qe, qm, ae, am]) => ({ id: qe, q: my ? qm : qe, a: my ? am : ae }))])
      .filter(([, items]) => items.length);
  }, [q, my]);
  const searching = q.trim().length > 0;
  return (
    <div className="mx-auto max-w-2xl space-y-5 stagger">
      <div>
        <h1 className="text-2xl font-bold text-ink">{tr('Help & FAQ')}</h1>
        <p className="mt-1 text-sm text-ink-soft">{tr('Answers to common questions about Recat Studio.')}</p>
      </div>
      <input type="search" value={q} onChange={(e) => { setQ(e.target.value); setOpen(null); }} placeholder={tr('Search questions…')} aria-label={tr('Search questions…')}
        className="w-full rounded-2xl border border-violet-200 bg-white px-4 py-3 text-sm text-ink outline-none placeholder:text-ink-faint focus:border-violet-400 focus:shadow-[0_0_0_4px_rgba(139,92,246,0.15)]" />
      {groups.length === 0 && <p className="rounded-2xl bg-violet-50 px-4 py-6 text-center text-sm text-ink-soft">{tr('No questions match. Try other words, or contact the admin.')}</p>}
      {groups.map(([title, items]) => (
        <section key={title} className="space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wide text-ink-faint">{title}</h2>
          {items.map((it) => (
            <Item key={it.id} q={it.q} a={it.a} open={searching ? open !== `x:${it.id}` : open === it.id}
              onToggle={() => setOpen(searching ? (open === `x:${it.id}` ? null : `x:${it.id}`) : (open === it.id ? null : it.id))} />
          ))}
        </section>
      ))}
    </div>
  );
}
