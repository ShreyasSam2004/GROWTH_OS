# Decisions

| Decision | Why | Cost |
| --- | --- | --- |
| One backend application, one database | One transaction covers lead, consent, budget and queue. A small team can run it | Modules are separated by convention, not by a network |
| Own agent loop on the Messages API, not a hosted agent | Every step must be committed, resumable, budgeted and tied to our approvals | We maintain the loop |
| Demo or live is fixed per business | No screen can mix real and simulated results | Trying a real service needs a live business |
| Demo uses a scripted model | Works offline, free, repeatable, testable | Demo wording is simpler than Claude's |
| Rule-based scoring, AI explanation | The same lead always gets the same score and the reasons can be checked | Weights are judgement until there are sales to learn from |
| Unknown facts score 35%, not zero or average | Little data should neither sink nor lift a lead | Confidence has to be shown beside the score |
| Interest and fit kept apart | A suitable roof is not a buyer | Two numbers to understand |
| At-most-once sending | A missing email is better than a duplicate from your business | Uncertain sends need a person to look |
| Own mailbox for outreach, no bulk service | Bulk transactional services forbid cold email | Daily volume is limited |
| Meta uses a lifetime budget | Meta itself enforces the approved maximum | Budget changes need a new campaign |
| Redis carries jobs, Postgres is the record | Losing Redis loses no work: a sweep queues it again | Up to a minute of delay after a loss |
| GrowthOS session after Supabase sign-in | Supabase tokens last an hour, and renewing needs a second secret in the browser | Disabling a user in Supabase takes effect when their session ends (12 hours at most) |
| Browser talks to one address only | Cookies stay first-party and no cross-origin rules are needed | A reverse proxy is required in production |
| Knowledge search without an API key matches words | The product works with no extra account | Set `VOYAGE_API_KEY` for matching by meaning |
