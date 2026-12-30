# API

The full reference with every field is generated from the code: open `/api/docs` on any running copy, or fetch
`/api/openapi.json`.

## Conventions

- **Sign in** with `POST /api/auth/login`. It sets an HttpOnly cookie. Requests that change data must also send
  `X-Requested-With: growthos`. With `AUTH_MODE=supabase` you can send `Authorization: Bearer <Supabase token>` instead.
- **Business**: requests act on the last business selected. Send `X-Org-Id` to choose one per request. You can only name
  businesses you belong to.
- **Errors** look like `{"error": {"code", "message", "retryable"}}`. The message is written for people.
- **Retries**: endpoints that send a message or book a visit take an id from you. Repeating a request with the same id returns
  the first result.
- **Live updates**: `GET /api/runs/{id}/events` is a server-sent event stream. Reconnecting with `Last-Event-ID` continues
  where it stopped.

## Areas

| Area | Paths | Role needed to change |
| --- | --- | --- |
| Account and team | `/auth/*`, `/orgs`, `/team` | Admin for the team |
| Business, knowledge, settings, integrations | `/profile`, `/knowledge`, `/settings`, `/integrations`, `/automation`, `/audit`, `/suppressions` | Varies, mostly admin |
| Agent and approvals | `/runs`, `/schedules`, `/approvals` | Marketer to run, admin to approve |
| Campaigns, pages, results | `/campaigns`, `/pages`, `/analytics`, `/recommendations`, `/areas` | Marketer |
| Facebook and Instagram | `/social/*` | Marketer to plan and edit, admin to connect and set autopilot. `POST /social/posts` turns one written instruction into one post that waits for approval |
| Email marketing | `/email/*` | Marketer to ask, admin to approve and to allow sending without asking. `POST /email/requests` turns one written instruction into one set of emails that waits for approval |
| Customers, conversations, visits | `/leads`, `/conversations`, `/appointments`, `/slots` | Sales |
| Public, no sign-in | `/public/*` | None. Limited by address |
| Webhooks | `/webhooks/meta`, `/webhooks/meta/deauthorize`, `/webhooks/meta/delete-data`, `/webhooks/email/{slug}` | Signature |
| Health | `/health`, `/ready` | None |
