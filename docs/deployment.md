# Deployment

One server with Docker is enough to start: 2 CPUs and 4 GB of memory is a sensible first size. Only Caddy is reachable
from the network. It gets and renews the HTTPS certificate.

## First deployment

1. Point your domain at the server and open ports 80 and 443.
2. Copy `.env.example` to `.env` and set:

   ```
   ENVIRONMENT=production
   PUBLIC_WEB_URL=https://app.example.com
   SITE_ADDRESS=app.example.com
   HTTP_BIND=80
   HTTPS_BIND=443
   POSTGRES_PASSWORD=      # openssl rand -hex 24
   SESSION_SECRET=         # openssl rand -hex 32
   CREDENTIAL_ENCRYPTION_KEYS=   # openssl rand -base64 32 | tr '+/' '-_'
   ANTHROPIC_API_KEY=
   ```

3. Run `docker compose up -d --build`.
4. Check `https://app.example.com/api/ready`. It answers 200 when the database and the queue are reachable.
5. Sign up, create a **live** business and connect services as described in [integrations](integrations.md).

In production the app refuses to start with development secrets and never creates the demo accounts. Keep a copy of
`CREDENTIAL_ENCRYPTION_KEYS` somewhere safe: without it, stored provider credentials cannot be read.

## Sign-in

`AUTH_MODE=local`, the default, keeps accounts in this database. It does not verify email addresses and cannot send a
password reset, so it suits a server only your team can reach. For a public address use Supabase:

```
AUTH_MODE=supabase
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_PUBLISHABLE_KEY=…
```

Turn on email confirmation there. Choose the mode before creating accounts; existing local accounts are not moved.

## Supabase or another managed database

Set `DATABASE_URL=postgresql+psycopg://user:password@host:5432/postgres`. The bundled database then sits unused.

- Use the direct or session connection, not the transaction pooler.
- The user must be allowed to create roles and to bypass row-level security. Supabase's `postgres` user is. Elsewhere,
  also have an administrator run `CREATE EXTENSION vector` first.
- In Supabase, turn off the Data API for the `public` schema. GrowthOS does not use it.

## Updating

```
git pull && docker compose up -d --build
```

Migrations run before the new version starts. A run or message in progress is finished by the next worker.

## Backups

```
docker compose exec -T db pg_dump -U growthos -Fc growthos > growthos-$(date +%F).dump
```

Run it daily, store it on another machine, and try a restore with `pg_restore` before you depend on it. Redis needs no backup.

## Running it

- **Logs**: `docker compose logs -f api worker`. Every response carries `X-Request-ID`, which appears in the log.
- **More work**: raise `WORKER_CONCURRENCY` or run `docker compose up -d --scale worker=3`. Never run two `scheduler`s.
- **Emergency stop**: **Pause automation** in the app stops the agent, launches, emails and follow-ups for that business.
  Scheduled posts wait, and autopilot changes nothing. Ads already live continue at Google and Meta until you pause them in **Campaigns** or at the provider.
- **Changing the encryption key**: put the new key first, `new,old`, restart, and save each integration again before
  removing the old one.
- **Another proxy in front** (Cloudflare, a load balancer): Caddy replaces the visitor's address with the proxy's, so rate
  limits would treat everyone as one visitor. Add the proxy to Caddy's `trusted_proxies`, and set `TRUSTED_PROXIES` in
  `docker-compose.yml` to the number of proxies.

## Map

The map uses OpenStreetMap's public tile server, which is for light use. For a busy service, set `NEXT_PUBLIC_MAP_TILES`
to a commercial provider's address and rebuild the web image.

## Before real customers

- Read the [known limits](status.md#known-limits).
- Have the consent wording, privacy notice and cold-email practice checked for the countries you serve. In India that
  includes the Digital Personal Data Protection Act.
- Replace the solar calculator's planning figures with your own prices in **Settings → Scoring**.
- Test each connection, then launch one small campaign and compare its spend with the provider's own dashboard.
