// The few facts that live outside the page text. Edit here, rebuild, done.
export const SITE = {
  name: 'Recat Studio',
  // The app people log in to (the same one that runs on movie-recap.bronicon.co).
  appUrl: 'https://movie-recap.bronicon.co',
  // PUBLIC contact details. An empty value hides that channel on the Contact page.
  // The contact form opens the visitor's email app addressed to `email`; with no email set the form explains how to reach us instead.
  contact: {
    email: 'info@trustedbrothers.co',      // e.g. 'hello@yourdomain.com'
    telegram: '',   // e.g. 'https://t.me/yourname'
    facebook: '',   // e.g. 'https://facebook.com/yourpage'
    phone: '',      // e.g. '+66 00 000 0000'
    hours: '',      // e.g. 'Mon-Sat, 9:00-18:00 (Thailand time)'
  },
  // Shown on the Pricing page. Keep in sync with admin Settings -> Pricing (the app always shows the current price).
  // Monthly plans (owner, 2026-12-03). Keep in sync with admin Settings -> Pricing (plus_price_ks / pro_price_ks) and the minutes in plans.py.
  // multi: price for 2 / 3 months at once (owner, 2026-12-03); keep equal to admin Settings -> Pricing. A missing length is not shown.
  plans: { plusThb: 2500, proThb: 3000, plusCredits: 2000, proCredits: 2300, freeEntryThb: 500, freeDay: 10, multi: {} },
  pricePerMinuteTHB: 2,   // THB per credit (Starter rate); keep the packs equal to admin Settings -> Pricing
  packs: [75, 400, 550, 1500],
  packPrices: { 75: 150, 400: 750, 550: 1000, 1500: 2500 },
  maxVideoMinutes: 10,
  keepDays: 14,
  updated: '4 December 2026',
};
