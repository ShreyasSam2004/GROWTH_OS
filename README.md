# GrowthOS

A growth department for small businesses, run by an AI agent. The owner describes the business, sets a budget and
gives a goal in plain words. The agent researches the market, finds prospects, drafts campaigns and asks for approval.
Once approved, GrowthOS launches them, answers enquiries, books visits, and reports cost, customers and revenue.

On Facebook and Instagram it also plans and publishes posts and reels, with pictures and videos made by AI, and improves adverts every day, inside limits
the owner sets once.

For email, the owner says who to write to and what about. The agent finds new businesses or picks people already on file,
writes to them after one approval, follows up, and stops when someone replies or opts out.

It works for any industry and keeps every business's data separate. The first module is rooftop solar, built around
Power World Solar in Chennai.

## Try it

You need Docker.

```
docker compose up --build
```

Open http://localhost:8080 and sign in with `demo@example.com` / `demo-growthos`. The demo business takes about half a
minute to appear on the first start.

Everything in a demo business is made up: companies, people, phone numbers, replies, ad results. Nothing is sent and no
money is spent, even if real accounts are configured on the server. **Skip to next day** moves the demo forward so you
can see replies, enquiries and results arrive.

A five-minute tour:

1. **AI Growth Agent → New goal.** Paste: *Find new residential and commercial solar customers in Chennai. My monthly
   marketing budget is ₹20,000. Prioritise qualified enquiries and booked site visits.*
2. Watch the steps, then open **See exactly what goes out** on each request and approve or decline it. Approve the web
   page first, because ads lead to it.
3. Open the published page from **Campaigns**, use the calculator and send an enquiry. Try the chat in English or Tamil.
4. Find the new customer in **CRM**, with the score, its reasons and the timeline. Take over the chat in **Conversations**.
5. Open **Facebook & Instagram**: results, the post calendar, and **Autopilot**, where the owner sets the limits. Under
   **Posts**, tell the agent what to post: *Post on Instagram tomorrow at 6 pm: We are closed for Pongal*.
6. Open **Email marketing** and tell the agent who to email: *Find 10 new hotels in Chennai and offer them a site visit*, or
   pick one of the ideas. Check the emails, approve, and optionally let it repeat every week.
7. Press **Skip to next day** a few times, then read **Analytics** and the recommendations on **Overview**.

To create a business of your own, sign up and choose demo or live. A live business uses only real services and says so
when one is not connected. It never falls back to made-up results.

## What is inside

| Folder | What it holds |
| --- | --- |
| `apps/web` | Next.js app: workspace, public pages, chat widget |
| `apps/api` | FastAPI backend, agent, provider adapters, background jobs, database migrations |
| `infra` | Reverse proxy and development services |
| `docs` | Everything below |

- [What works, what is simulated, known limits](docs/status.md)
- [Architecture](docs/architecture.md) and [decisions](docs/decisions.md)
- [Connecting real services](docs/integrations.md)
- [Deployment](docs/deployment.md)
- [Development and tests](docs/development.md)
- [API](docs/api.md)
