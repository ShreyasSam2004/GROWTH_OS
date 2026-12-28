# Status

Updated 28 December 2026.

| Label | Meaning |
| --- | --- |
| **Works** | Built and tested here |
| **Built, not tried live** | The real connection is written and tested against mocked replies. It has never run against a real account |
| **By hand** | GrowthOS prepares it and a person finishes it |

## Checklist

| Feature | State |
| --- | --- |
| Sign-up, several businesses, team roles, password change | Works |
| Sign-in through Supabase Auth | Works, checked against Supabase's own auth server running locally |
| Guided onboarding, editable profile, confirmation of facts | Works. Written by Claude for live businesses: built, not tried live |
| Agent: plan, steps, live progress, stop, resume, limits, schedules | Works with the scripted demo model. Claude: built, not tried live |
| Business discovery with evidence, sources and duplicate handling | Works in demo. Google Places, Apollo, Hunter: built, not tried live |
| Import and export of customers (CSV) | Works |
| Solar opportunity map, roof estimates, calculator, manual roof area | Works in demo. Google Solar, OpenStreetMap buildings: built, not tried live |
| Fit score with reasons, confidence, missing facts, editable weights | Works |
| Email outreach with previews, approval, follow-ups, opt-out | Works in demo. SMTP and IMAP: built, not tried live |
| Google search ads | Works in demo. Built, not tried live |
| Facebook and Instagram lead ads | Works in demo. Built, not tried live. The picture is uploaded by hand in Ads Manager |
| Landing pages, enquiry form, referral links | Works |
| Social posts | Written for you, posted by hand |
| Website chat in English and Tamil, booking, handover to a person | Works in demo. Claude's answers: built, not tried live |
| WhatsApp | Works in demo. Built, not tried live |
| Visits: free times, no double booking | Works. Google Calendar copy: built, not tried live |
| CRM table, board, timeline, consent, merge | Works |
| Monthly budget, per-run and data limits, pause everything | Works |
| Analytics, recommendations, comparisons, optional pause of ads that bring nothing | Works |
| Activity log, retention, erasure, do-not-contact list | Works |
| Docker setup, production mode with HTTPS | Works, checked locally with a self-signed certificate |
| GitHub Actions | Written. It has not run, because the project is not on GitHub |

## Simulated in demo businesses

The AI model, business listings, contacts, websites, search volumes, ad accounts and results, email and WhatsApp delivery,
replies, the calendar, building outlines and roof data. Companies are fictional and addresses use reserved
`example.com` names. Scoring, approvals, budget, consent, booking, pages, chat and analytics are the same code that live
businesses use.

## Needs something from outside

Claude API key. Google Cloud project with billing. Google Ads developer token approved by Google. Meta app review,
system user token, page and lead form. Approved WhatsApp templates. Apollo and Hunter plans. A mailbox and domain with
SPF, DKIM and DMARC. A domain name and server.

## Known limits

- **Local sign-in** has no email verification and no password reset by email. Use Supabase on a public address.
- **Ad results** are read hourly. A Google campaign can pass its approved total by up to about an hour's spend, plus the
  day-to-day overspend Google itself allows. Meta enforces a lifetime maximum.
- **Google Ads** gets no conversion data back from GrowthOS yet, so Google cannot optimise for qualified customers.
- **Google Ads** runs one ad group for each campaign, with phrase-match keywords and one location.
- **Money** is in Indian rupees and phone numbers default to India. The time zone defaults to Asia/Kolkata.
- **Tamil** covers the chat, forms, calculator and public pages. The workspace itself is in English. The Tamil wording has
  not been reviewed by a native speaker.
- **Neighbourhood names** are known only for Chennai. Elsewhere, an unfamiliar area is marked "not sure" instead of outside.
- **Solar figures** (yield, tariff, price, subsidy) are planning values. Confirm them before showing customers.
- **Email replies** are checked hourly over IMAP. A relay can deliver them at once through the webhook.
- **Load** has not been measured beyond the concurrency tests for booking, budget and sending.
- **Accessibility** was built in (labels, keyboard, contrast) but has not been audited with a screen reader.
