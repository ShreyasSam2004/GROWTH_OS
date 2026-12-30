# Architecture

GrowthOS is one backend application (a modular monolith) with a web front end. The rule behind the design is that
**the AI plans and writes; ordinary code decides what is allowed and does it.**

```
Browser ──► Caddy ──► Next.js            pages, widget
              └─────► FastAPI            sign-in, permissions, validation
                        │
                        ├─ services      leads, campaigns, budget, messaging, appointments, analytics
                        ├─ Postgres      all state, row-level security, vectors
                        └─ Redis ──► Celery worker and scheduler
                                          │
                                          ├─ agent ──► Claude (live) or scripted model (demo)
                                          │    └─ tool registry ──► services
                                          └─ adapters ──► real providers (live) or simulators (demo)
```

## Backend modules (`apps/api/growthos`)

| Module | Responsibility |
| --- | --- |
| `routers` | HTTP only: identity, permission, input, output |
| `services` | Business rules. The API, the agent and the jobs all call the same functions |
| `agent` | The loop, the tools, the website and WhatsApp assistant, the model interface |
| `adapters` | One class per provider, real and simulated. `registry.get_adapter` is the only place that picks |
| `industries` | Industry profiles as data plus optional hooks. `solar` is a module; the core never imports it by name |
| `core` | Database sessions, encryption, safe HTTP, rate limits, errors |
| `worker` | Job definitions, schedule, recovery sweeps |

## An agent run

1. The owner's goal becomes an `agent_runs` row. The job is queued only after that row is committed.
2. Each model turn and each tool call is committed before the next step. If a worker dies, another takes over after five
   minutes without a heartbeat. Finished tool calls return their stored result and do not run twice.
3. Tools have typed inputs, a time limit, a retry limit and an access level (`read`, `write`, `external`). Invalid input
   goes back to the model as an error.
4. Before finishing, a rule-based check compares the work with the goal (strategy made, campaign drafted, approval asked)
   and sends the agent back once if something is missing.
5. Progress reaches the browser as server-sent events read from the `agent_events` table, so a reload loses nothing.

A run stops when the owner stops it, automation is paused, or it reaches its step, token or cost limit.

## Approval and money

- Nothing public, sent or paid happens without an approval. An approval stores a fingerprint of the exact content and
  budget. Any later edit makes it invalid.
- Launching reserves the campaign's budget in a ledger under a database lock, so two launches cannot pass the monthly
  limit together. Unspent money returns when a campaign ends.
- Money a campaign has not spent when a month ends counts against the next month's limit.
- An email request runs in fixed steps: read it, find and check businesses if new ones are wanted, choose people, write, ask. People
  without an address or permission, already in a conversation, or written to lately are left out and counted for the owner.
- Autopilot for Facebook and Instagram works under one standing approval with written limits: posts a week, how much may be
  added to successful campaigns in a month, the most a lead may cost. Before each action the code checks that the limits in
  force are the ones that were approved. New paid campaigns are only drafted.
- A post the owner asked for is one approval too. The model reads the instruction, and code works out the time and checks
  that wording called the owner's own really is. "Now" means on approval. A time the owner chose is never replaced: if it
  passes first, the post is not published and the owner is asked for a new time.
- A campaign is shown as live only after the provider reports it as live.
- Paid lookups and model calls count against a separate monthly limit and a limit per run.

## Messages

Every outgoing message passes one gate that checks opt-outs, consent, address quality and channel rules. Sending is
at most once: when the outcome is unknown, the message is marked failed and is not repeated. Follow-ups stop on a reply,
a booking or an opt-out.

## Data separation

Tenant tables have forced row-level security. Tenant requests run as a database role that does not own the tables, with
the business pinned for each transaction, so a missing filter in the code returns nothing instead of another business's
data. Sign-in, public keys and schedulers use a separate system session.

## Posts, reels and adverts

The model writes words and picks a layout. Ordinary code checks them against Meta's rules, draws the picture with Pillow and
the reel with ffmpeg, and stores both. The stored file is part of the approval, so what was approved is what is published.
A post becomes "published" only when Meta returns its ID. If an answer is lost, GrowthOS looks for the post before trying
again. Once a day each live campaign is compared with itself: clearly weak adverts are paused, money moves to the audience
with cheaper leads, and a campaign under the owner's cost for a lead may get more. Every change is kept with its figures.

## Outside text

Website text, customer messages and provider results are treated as untrusted. They are wrapped and defused before the
model sees them, and lines that look like instructions are flagged. The growth agent has no tool that can send, publish
or spend without an approval. The chat assistant can only answer in its own conversation, from approved knowledge, save
what the visitor told it, and book a free slot. Page fetches refuse private addresses, re-check every redirect and connect to the address they
checked.

## Property, person and intent

The solar module stores buildings and roof estimates with no personal identity. Fit score and stated interest are
separate fields. Consumers are never guessed from property data; they become leads only by contacting the business.
