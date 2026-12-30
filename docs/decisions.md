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
| Meta uses lifetime budgets, one for each audience | Meta itself enforces the approved maximum | Moving money between audiences takes two calls: the first is lowered before the second is raised |
| Autopilot is one approval with written limits | The owner says yes once, and any change to the limits needs a new yes | New paid campaigns still wait for the owner |
| A post on request may pass the weekly number of posts, and gets no added link or hashtags when the words are the owner's | It is what they asked for, and they approve it | Such a post cannot be traced to enquiries through a link |
| Email requests follow fixed steps instead of the agent's free loop | The same checks always run in the same order, and an interrupted request carries on | It does one kind of job |
| An email draft with a figure or link the owner did not give is refused | An invented price or offer is a promise the business has to keep | Some requests need the exact wording |
| A repeating email reaches each person once, under one approval bound to its request, interval and limit | No one is worn out, and any change to the terms needs a new yes | A regular newsletter to the same people is not covered |
| Money a campaign has left at the end of a month counts in the next month | Otherwise two months of campaigns could spend at once | A long campaign leaves less room for new ones next month |
| An AI model makes the scene; GrowthOS draws the words, name and logo on top | Models misspell words and get logos wrong. New words on the same picture cost nothing | Text sits in a fixed place |
| One Google key for pictures and videos | One account and one bill for the owner. Video comes with sound | Depends on one provider. Without a key, posts use drawn designs |
| A post cannot be approved until its AI picture or video exists | The owner approves what they see, not a description | A plan with videos takes some minutes before it can be approved |
| Every AI picture and video says "Made with AI" | Meta and India's IT Rules ask for a label on realistic AI content, and customers should not mistake it for real work | The label cannot be switched off |
| Redis carries jobs, Postgres is the record | Losing Redis loses no work: a sweep queues it again | Up to a minute of delay after a loss |
| GrowthOS session after Supabase sign-in | Supabase tokens last an hour, and renewing needs a second secret in the browser | Disabling a user in Supabase takes effect when their session ends (12 hours at most) |
| Browser talks to one address only | Cookies stay first-party and no cross-origin rules are needed | A reverse proxy is required in production |
| Knowledge search without an API key matches words | The product works with no extra account | Set `VOYAGE_API_KEY` for matching by meaning |
