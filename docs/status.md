# Status

Updated 30 December 2026.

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
| Email marketing on request: finds new businesses or picks people on file, writes, asks once, sends, follows up | Works in demo. With Claude, Google Places and a real mailbox: built, not tried live |
| Repeating emails, with or without asking each time, inside written limits | Works in demo. Built, not tried live |
| Google search ads | Works in demo. Built, not tried live |
| Facebook and Instagram adverts: several audiences and versions, pictures made for you | Works in demo. Built, not tried live |
| Pictures and videos made by AI for posts, reels and adverts, seen before approval and labelled | The demo shows samples that are not AI. Real ones need a Google AI key: built, not tried live |
| Pausing weak adverts, moving budget, raising successful campaigns inside limits | Works in demo. Built, not tried live |
| Landing pages, enquiry form, referral links | Works |
| Facebook and Instagram posts and reels: written, designed, scheduled, published | Works in demo. Built, not tried live |
| One post on request: the owner's words or photo, place and time, checked and approved | Works in demo. Read by Claude for live businesses: built, not tried live |
| Connecting Meta accounts by signing in at Facebook | Built, not tried live. Tested against mocked replies |
| Facebook and Instagram results: reach, engagement, leads, sales, cost, return | Works in demo. Built, not tried live |
| Website chat in English and Tamil, booking, handover to a person | Works in demo. Claude's answers: built, not tried live |
| WhatsApp | Works in demo. Built, not tried live |
| Visits: free times, no double booking | Works. Google Calendar copy: built, not tried live |
| CRM table, board, timeline, consent, merge | Works |
| Monthly budget, per-run and data limits, pause everything | Works |
| Analytics, recommendations, comparisons, optional pause of ads that bring nothing | Works |
| Activity log, retention, erasure, do-not-contact list | Works |
| Docker setup, production mode with HTTPS | Works, checked locally with a self-signed certificate |
| GitHub Actions | Runs every check, including the containers, on each push. The Actions tab shows the latest result |

## Simulated in demo businesses

The AI model, AI pictures and videos (drawn samples, marked as such), business listings, contacts, websites, search volumes, ad accounts and results, publishing to Facebook and Instagram, email and WhatsApp delivery,
replies, the calendar, building outlines and roof data. Companies are fictional and addresses use reserved
`example.com` names. Scoring, approvals, budget, consent, booking, pages, chat and analytics are the same code that live
businesses use.

## Needs something from outside

Claude API key. Google AI key with billing, for pictures and videos. Google Cloud project with billing. Google Ads developer token approved by Google. Meta app review,
a Facebook page, an Instagram professional account, an ad account, a lead form and a public https address. Approved WhatsApp templates. Apollo and Hunter plans. A mailbox and domain with
SPF, DKIM and DMARC. A domain name and server.

## Known limits

- **Local sign-in** has no email verification and no password reset by email. Use Supabase on a public address.
- **Ad results** are read hourly. A Google campaign can pass its approved total by up to about an hour's spend, plus the
  day-to-day overspend Google itself allows. Meta enforces a lifetime maximum.
- **Google Ads** gets no conversion data back from GrowthOS yet, so Google cannot optimise for qualified customers.
- **Google Ads** runs one ad group for each campaign, with phrase-match keywords and one location.
- **AI pictures and videos** show the subject in general, never your real work, team or customers. Models make mistakes, so
  look closely before approving. Videos are one shot of 4 to 12 seconds, with music and natural sounds but no speech.
  Without a Google AI key, posts use designs made from your colours and words, and reels are silent videos of those words.
- **The AI label** is printed on every AI picture and video and cannot be switched off. GrowthOS also sets Meta's own label.
  Facebook takes it for a photo only after publishing. If it refuses, the post tells you to switch it on by hand.
- **Your own photos** are used as they are. They are not sent to the picture AI, and cannot go into a reel.
- **Posts on request** are one at a time, up to 90 days ahead, on Facebook and Instagram only. No stories. A photo is
  cropped to 4:5 with a strip for your name. The demo reads requests by fixed patterns: put the words after a colon or in
  quotation marks.
- **Email requests**: up to 40 new businesses or 300 people on file at a time, plain text only, no attachments. The agent
  works on one thing at a time. Emails above the daily limit go out on the following days. Opens are not tracked. The
  demo reads requests by fixed patterns: put your own words after a colon.
- **Private people** are never looked up. They are emailed only if they agreed or wrote first. On import you can state that
  everyone in the file agreed; GrowthOS records who said so and cannot check it.
- **Facebook reels**: their reach and engagement are not read back yet. Instagram reels are.
- **Meta lookups**: finding a post again after a lost answer and listing ad accounts could not be confirmed in Meta's public
  documentation. Check them first when you connect a real account.
- **Meta sign-in** lasts about 60 days for adverts. The owner has to sign in again after that.
- **Money** is in Indian rupees and phone numbers default to India. The time zone defaults to Asia/Kolkata.
- **Tamil** covers the chat, forms, calculator and public pages. The workspace itself is in English. The Tamil wording has
  not been reviewed by a native speaker.
- **Neighbourhood names** are known only for Chennai. Elsewhere, an unfamiliar area is marked "not sure" instead of outside.
- **Solar figures** (yield, tariff, price, subsidy) are planning values. Confirm them before showing customers.
- **Email replies** are checked hourly over IMAP. A relay can deliver them at once through the webhook.
- **Load** has not been measured beyond the concurrency tests for booking, budget and sending.
- **Accessibility** was built in (labels, keyboard, contrast) but has not been audited with a screen reader.
