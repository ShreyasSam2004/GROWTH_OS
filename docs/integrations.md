# Connecting real services

Only live businesses use these. Each business adds its own accounts in **Integrations**; credentials are encrypted before
they are stored and are never shown again. **Test** makes one real, harmless call and shows the provider's answer.

These connections were built from the providers' documentation and tested against recorded or mocked replies. They have
not been run against real accounts yet. Test each one with a small budget first.

## On the server

| What | Settings | Notes |
| --- | --- | --- |
| Claude | `ANTHROPIC_API_KEY` | Required for live businesses. The default model `claude-opus-5-6` needs 30-day data retention at Anthropic. Under zero data retention set `ANTHROPIC_MODEL=claude-opus-5-5` |
| Voyage | `VOYAGE_API_KEY` | Optional. Better knowledge search |
| Meta app | `META_APP_ID`, `META_APP_SECRET`, `META_VERIFY_TOKEN` | For Facebook and Instagram sign-in, WhatsApp messages and lead forms. One app serves all businesses |
| Google OAuth client | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | Optional. A business can use its own client |
| Email relay | `EMAIL_WEBHOOK_SECRET` | Only if replies arrive by webhook and not IMAP |

On your own machine, `ant auth login` also works for Claude in place of a key when the API runs outside Docker
(ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart).

## For each business

**Google Places**: business discovery. Enable *Places API (New)* and billing, create an API key and restrict it to that
API. Place details from Google are deleted after their permitted storage period; results show Google Maps attribution.

**Google AI (Gemini)**: makes the pictures and videos. Create an API key in Google AI Studio on a project with billing; these
models have no free tier. At the prices of December 2026 a picture costs about ₹4.44 and a video about ₹6.16 a second, so
about ₹49 for 8 seconds. Google bills you directly. GrowthOS counts each one towards the monthly data and AI limit and stops
at that limit. If an answer is lost, the order counts as paid and is not repeated until you ask. **Test** only looks up the two
models, which is free and does not prove that billing works. Descriptions are sent to Google; your photos and customer data
are not. The owner can switch pictures or videos off under **Facebook & Instagram → Brand and account**.

**Google Solar**: roof size and solar potential. Enable the *Solar API* on the same project. Many areas have no coverage.
GrowthOS then says so and lets you type the roof area.

**OpenStreetMap**: building outlines. No account needed. The public map and building servers are for light use; see
[deployment](deployment.md#map).

**Apollo**: decision-makers. Needs a master API key and credits. Search returns no emails, so each email costs a credit.

**Hunter**: finds and checks business emails. Any plan with an API key.

**Email**: your own mailbox over SMTP, and IMAP to notice replies and bounces. Use an app password. Set up SPF, DKIM and
DMARC for the domain, and check that your mailbox provider allows business outreach. A postal address is required and
appears under every outreach email with an unsubscribe link.

**Google Ads**: keyword research and search campaigns. Needs a developer token with approved access, the customer ID, a
refresh token with the `adwords` scope, and Google's location ID for your city, from Google's geo targets list. Add the manager account ID if you use one. Campaigns are created paused, switched on, then read back.

**Facebook and Instagram**: posts, reels, lead adverts and their results. The owner opens **Facebook & Instagram → Brand and
account**, signs in at Facebook, and chooses a page, its Instagram professional account and an ad account. GrowthOS never
sees the password. The lead form ID is typed by hand, from the form's page in Meta. The sign-in lasts about 60 days for
adverts, and GrowthOS shows when it ends. See [setting up the Meta app](#setting-up-the-meta-app). Without an app, paste a
system user token under **Integrations → Use a token**.

**WhatsApp Cloud API**: needs a system user token with `whatsapp_business_messaging` and the phone number ID. Free text is
allowed for 24 hours after the customer's last message. For later follow-ups, add an approved template that takes one
value, the customer's name.

**Google Calendar**: needs a refresh token with the `calendar.events` and `calendar.freebusy` scopes. If the calendar is
unreachable, the visit is still booked in GrowthOS and copied to the calendar later.

## Setting up the Meta app

1. Create a business app at developers.facebook.com and put its ID and secret in `META_APP_ID` and `META_APP_SECRET`.
2. Add Facebook Login with the redirect address `https://YOUR-ADDRESS/api/social/connect/callback`.
3. Set the deauthorise address to `https://YOUR-ADDRESS/api/webhooks/meta/deauthorize` and the data deletion address to
   `https://YOUR-ADDRESS/api/webhooks/meta/delete-data`.
4. Ask Meta to review the permissions listed under **Integrations → Facebook and Instagram**. Until they are approved, only
   people with a role in the app can connect.

Meta downloads each picture and reel from `https://YOUR-ADDRESS/api/public/media/…`, through a signed link. Publishing
therefore needs a public https address, and any firewall must let Meta's `facebookexternalhit` through.

Before the first campaign, set spending limits at Meta as well: an account spending limit in Ads Manager is a second lock.

## Webhooks

**Meta (WhatsApp and lead forms).** In the Meta app set the callback to `https://YOUR-ADDRESS/api/webhooks/meta` with your
`META_VERIFY_TOKEN`. Subscribe to `messages` on WhatsApp and `leadgen` on Page. Connecting by sign-in subscribes the chosen page. Every request must carry Meta's
signature. Repeats are ignored.

**Email relay.** Send `POST /api/webhooks/email/{business-slug}` with JSON
`{"id", "in_reply_to": [message ids], "sender", "text", "bounce", "auto_reply"}` and two headers: `X-Timestamp` (Unix
seconds) and `X-Signature`, the hex HMAC-SHA256 of `timestamp + "." + raw body` using `EMAIL_WEBHOOK_SECRET`. Requests
more than five minutes old are refused.

## Chat on your website

Copy the line from **Settings → Chat and visits** and paste it before `</body>`:

```html
<script src="https://YOUR-ADDRESS/embed.js" data-key="pk_…" defer></script>
```
