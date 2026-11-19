# What the frontend needs from the backend

For the backend, cc the team. Written 2026-10-12 by Austin; the revamp's needs were added
2026-11-18, and the older sections below were brought up to date the same day.

`contracts/openapi.yaml` is the contract. **The mock is a working reference.** `src/mock.js`
answers every route the frontend calls, with the same names and arguments as `src/api.js`,
from the fixture events and this browser's localStorage; each of its functions is labeled
with the route it stands in for, and `src/mock.test.js` checks its behaviour. If this file
and the mock ever disagree, the mock is what the frontend was tested against. Building with
`VITE_USE_MOCK=false` is the only change needed to go live.

## Status

| Item | Status |
|---|---|
| Register, login, the token on every call, RSVPs, the per-user feed, interactions | **Done**, in main since October. |
| `location_address`, `source_url`, `tags`, `location_lat`/`lng` on `EventCard` | **Done.** |
| Ranked feed with `reason`/`reasons` | **Done** 2026-11-03 and 2026-11-05 (decision 0007). |
| The onboarding profile and `User.onboarded` | **Done** 2026-11-07; schema v2 (picks only, less_ twins) 2026-11-18. |
| Friends: search, requests, accept, remove (`/users/search`, `/friends*`) | **Done** (migration 0020). |
| The revamp: `score`/`match`/`personalized`, plans, `incoming_requests`, `GET /me/taste`, the assistant's `POST /ask`, daily picks | **Done** 2026-11-18 (contract, mock and backend together), below. |
| `organizer`, `audience`, `why_for_you` | Not planned. The mock used to fake them; it no longer does, and the UI falls back to the source's label. |

## The revamp (2026-11-18)

Four destinations: Discover `/` (the swipe deck), Catalog `/catalog` (list, and `?view=map`),
Social `/social` (plans and friends) and Chat `/chat` (the assistant), plus a daily picks
pop-up over any page (`?picks=1`). Two recommenders: Pecking Order (no model) orders the
feed; the assistant (the model) answers Chat and makes the daily picks. What each screen
needs:

### The feed: `score`, `match`, `personalized`, new reasons (`GET /feed`)

- Every card of `sort=recommended` carries `score`, the exact number the list sorts by
  (before the exploration pass moves a few cards), and `match`, its tier among the user's
  upcoming events (`top`, `good`, `fair`, `low`). Both are null on `sort=soonest` and on
  every other route, and `match` is null on every card while the user is not personalized.
  The UI reads personalization as `events.some((e) => e.match != null)`, so the shared
  `'feed'` list can stay an array.
- The tiers are cut over the user's whole upcoming feed, not the rows a tag filter left, so
  a card's tier does not change with the filters. Count the cut-offs in integers: in floats
  `0.35 * 20` is not 7. The undecided cards are placed by (match score, score), so equal
  fits go sooner first and a tier holds its share and no more; `low` is at most the worst
  25% (and below -0.20). Since 2026-11-18 (review round 1b). Since round 2 a card that
  carries one of the user's `less_` picks (unless their own hearts and saves are on such
  events), or that is aimed at families and kids for a user who said who they are, is
  never `top` or `good`; those tiers still hold their 10% and 35% of the feed, from the
  other cards.
- `FeedPage.personalized`: a profile pick, or an explicit decision (a heart, a save, a Not
  for me). Looks alone order a lurker's feed but earn no tiers (round 1b; it had been any
  explicit or implicit history).
- `reasons[].kind` gains `profile` ("You asked for arts & culture events"; "You asked for
  fewer career events" with a negative weight; detail "From your profile"; it said "You
  picked Arts & Culture" until round 1b), `friends` ("@maya is going", "@maya and @sam are
  going", "@maya and 2 friends are going", as the card's own friends line writes
  usernames; `count` is how many) and `ai` (the assistant's sentence; the frontend may
  build one from a pick's `why`). The exploration pass's crowd pick is `popular`, "Popular
  on campus", with a null weight, only on an event at least three people saved (`count` is
  how many; detail "Saved by 4 people here. Moved up 6 places. …"). A term a `less_` pick
  lowers is always listed, first among what holds the card back ("You asked for fewer
  career events"), and "Aimed at families and kids" (kind `profile`, negative) says why
  such a card is held back. A for-you line whose tag the profile also picked says so in
  its detail ("From your profile and your hearts and saves."). The Gazette, which lists
  other schools' events, is never a reason. `soon` can hold a card back: an event more than a month
  away says "Starts in 6 weeks" with a negative weight. "You like" rests on hearts and
  saves, "You often pass on" on Not for me's and passes, and looks read "You've been
  looking at" or "You've scrolled past". The UI renders an unknown kind by its label.
- One card per event on every card list: an event listed twice (same start, titles that
  say the same thing) comes as the copy the user decided on, else the specific source over
  the Gazette. The deck's own `oneCopyEach` (title and start) stays as a guard.
- `friends_going` on every route that returns EventCards: feed, plans, rsvps, ask, picks.
- Catalog and Discover share one load of the ranked feed and sort and filter it
  client-side: date order, "For you" (tier, then score), the Match filter.
- Mock reference: `getFeed()`; mock.test.js "the feed (GET /feed)".

### Social: plans and the request badge

- `GET /me/plans` → `{events}`: the user's upcoming Going, Maybe and hearted events, soonest
  first. A hidden event leaves; one marked a duplicate stays (as on `GET /me/rsvps`).
- `GET /friends/plans` → `{events}`: upcoming, visible events an accepted friend is going to,
  soonest first, each with the caller's own state, leaving out events the caller turned down
  (latest interaction `dislike`), as the feed does. A friend's Maybe and hearts stay private;
  a pending request is not a friend. `plans` is a reserved username.
- `GET /me` gains `incoming_requests`, the Social tab's badge. Only `GET /me` sends it.
- 409 texts the page shows as they are: "You already asked them", "You're already friends".
- Implicit signals from Social's plans use surface `list`.
- Mock reference: `getMyPlans()`, `getFriendsPlans()`, `getMe()`; mock.test.js "decisions
  and the lists", "friends' plans (GET /friends/plans)".

### The profile v2 and the taste profile

- `PUT /me/profile` takes picks only: `categories`, `subcategories`, `tags`, `sources` and
  their `less_` twins (`contracts/profile.schema.json`). For one release the five retired
  text keys are dropped silently and the response is the profile as stored, without them.
- 422 `{path, message}` for a slug of the wrong kind for its field, and for a value in a
  field and its less_ twin, named at the less_ side
  (`{"path": ["less_categories", 0], "message": "'career' is in both categories and less_categories"}`),
  so the questionnaire's Skip can drop what a 422 names and retry once.
- `GET /me/taste` → TasteProfile: `summary`, the written profile the assistant reads, shown
  on `/profile` under "What Yardbird's assistant knows about you", reworded line by line to
  the user (the exact text folded beneath); `likes`, `passes` and `crowd`, each a TasteTerm
  with words, a signed taste at the size a score counts it (general tags and formats
  halved, since round 2), one to three dots and where it comes from (`stated`, `revealed`,
  `crowd`); `stated`; `activity`; `as_of`. Never the titles of saves. A profile pick of the
  Gazette is ignored, so the pickers leave it out.
- Mock reference: `putMyProfile()`, `getMyTaste()`; mock.test.js "profile (GET/PUT
  /me/profile, schema v2)", "taste (GET /me/taste)".

### Chat (`POST /ask`)

- Request `{question, history, previous_plan, replan}`. `history` is the last few turns,
  oldest first, an assistant turn with the `event_ids` it showed, so "the second one" can be
  resolved. `previous_plan` is the last answer's `plan`, sent back as it came; the server
  reads it leniently and never answers 422 for it. `replan: false` when the user removes a
  filter chip: the edited plan is the request, and the planner does not put the chip back.
- Response AskResult: `status` (`answered`, `nothing_fits`, `off_topic`, `no_model`),
  `answer`, `picks` (`{event, why, via}`, via `taste`, `question`, `both` or `shown`),
  `more` (each channel's other candidates, `{taste, question}`, with a why written in code),
  `events` (the picks' events), `plan` (the constraints asked for, the window searched in
  `start_after`/`start_before`, and what was `relaxed`), `follow_ups`, `candidates`.
- Since review round 2: `plan.friends`, `plan.friend_names` and `plan.popular` (optional,
  always sent; the chips "Friends going", "@maya's plans" and "Popular", each removable
  with `replan: false`), and `note`, the line under the chips written in code ("Only 2 in
  the evening, so I also looked at other times of day."; null when no pick shows a
  relaxation). `plan.relaxed` lists only the steps some pick breaks, so a struck chip is
  always true of the picks. With `plan.use_taste` false the taste channel is time order
  (Chat calls it "Coming up"); with `plan.popular` it is by how many are going.
- Never 502 or 503: with no model it answers `status: no_model`, `answer: ""`, and picks from
  the same two channels without the model's words. 429 after 20 questions in ten minutes
  ("You're asking quickly. Try again in a minute.").
- Chat sends no implicit signals; hearts and RSVPs from its cards go through the usual routes.
- Mock reference: `ask()`; mock.test.js "Chat (POST /ask)". `VITE_MOCK_MODEL=off`, or
  localStorage `yardbird.mockModel` set to `off` in a running demo, shows the no-model path.

### The daily picks (`GET`/`POST /me/picks`, `POST /me/picks/seen`)

- `GET` never calls the model: today's stored model-made set, re-filtered (nothing the user
  has decided on since, nothing started), `status: ready`; else `status: none`. Today is the
  America/New_York day.
- `POST {count?: 1..3 = 3, refresh?: false}` returns today's set cut to `count`, or makes it:
  the next seven days, nothing decided, no multi-day spans, nothing starting within the hour,
  nothing picked on the two days before, nothing matching a less_ pick, and for a
  personalized user nothing their ranking scores below zero or tiers low; a week with no
  top or good match reaches 14 days for one. A set may hold fewer than asked, often one or
  two, rather than a weak pick. `refresh: true`
  ("Get more picks") makes a new set with nothing picked earlier today, three times a day, then
  429 ("That's all the fresh picks for today. Come back tomorrow for more."). With no model,
  the feed's top as `mode: fallback`, not stored. A POST always answers `status: ready`.
- `POST /me/picks/seen` → 204, idempotent. `seen` comes back on GET and POST and survives a
  refresh, so the pop-up opens on its own at most once a day per account, on any device.
- `personalized: false` lets the pop-up say "Popular this week" instead of "Picked for you".
- No 422 for an empty profile.
- Mock reference: `getDailyPicks()`, `makeDailyPicks()`, `markDailyPicksSeen()`;
  mock.test.js "the daily picks (/me/picks)".

### Retired

- `POST /me/picks` no longer answers Scout's `{count: 1..10}` with ScoutPicks, and an empty
  profile is no longer a 422. The Scout and Ask pages are gone (`/recommendations` and
  `/scout` open the daily picks, `/chat` is Chat), and with them `api.scoutPicks` and the
  bare-string `api.ask(question)`.

## The mock's demo data

So the revamp can be seen with no backend, the mock dresses the fixtures (outside tests;
`VITE_MOCK_DEMO=true` turns this on in a test):

- **Live dates.** The fixtures (October and early November 2026) move forward by whole
  weeks, keeping weekday and wall-clock time, so every one is upcoming; the first is always
  within a week.
- **Real sources.** `career_center`, `cs_department` and `student_union` read as
  `harvard_ocs`, `harvard_seas` and `harvard_gazette`, so source labels, source picks and the
  Organizer filter work. Their example.edu images never load, so they are dropped and cards
  draw their own art.
- **Taxonomy tags.** Categories, subcategories, general tags (timing included) and keywords
  are derived the way `app/tagging.py` and the classifier would.
- **People.** Two demo accounts appear on first load: maya, every account's friend, is going
  to Fall Fest and Thursday's trivia night (her Maybe on the documentary night stays
  private), and theo's friend request waits on every account. Their decisions are the crowd.
- **A small Pecking Order.** Tastes from decisions (Going +2, Maybe +1, heart +1, Not for me
  -2) and stated picks (+1, less_ -1), shrunk toward the crowd; scores as sums of named
  terms (tastes, the clock with the horizon, friends), with the match tiers (placed by
  match score then score, low capped at the worst quarter), exploration slots and reasons
  of the contract, and one card per event listed twice (the backend's `db.twins` rule).
  Review round 2's rules too: general tags and format subcategories at half weight (and
  TasteTerms at that size), the Gazette out of every bag, "Aimed at families and kids",
  a card held by a less_ pick or that term never top or good, "Popular on campus" only on
  an event three people saved and the newcomer slot only for a category of three cards.
  It does not learn from implicit signals and has no neighbours term, so `personalized`
  is a pick or any decision there.
- **The assistant.** A keyword planner and a deterministic composer ("Mock answer: …") in
  the backend's pipeline, word matching in place of retrieval, the backend's canned texts.
  Round 2's plan fields and line too: `friends` and `friend_names` (checked against the
  account's friends, with the backend's no-friends and stranger answers), `popular`, the
  `note` and `relaxed` as only the steps a pick breaks, and an event named by its title
  first.

## Implicit signals: what the frontend sends to `POST /signals` (2026-11-02)

Added with the Discover deck and the engagement model. `src/signals.js` batches and posts
`{signals: [{event_id, kind, ms?, surface, position?}]}`:

- **Flush timing**: every 5 s while anything is queued, and immediately (with fetch
  `keepalive: true`) when the tab hides or the page unloads. Batches are capped at 200.
- **Coalescing**: several `dwell` rows for the same (event, surface) inside one batch
  arrive summed as one row. Across batches the backend must sum them per pair itself.
- **Kinds**: `impression` once per (event, surface) per page load at ≥50% visible;
  `dwell` in genuine-attention ms (clock paused on hidden tab, ≥30 s idle, off-screen, or
  while a dialog covers the page, where an impression waits until the dialog closes; one
  continuous look capped at 120 s client-side — cap again server-side); `detail`
  on panel open or deck expand; `link` on source/map clicks; `pass` when a deck card
  was watched one to four seconds and flicked past with no action.
- **`position`** is the card's zero-based rank as rendered, for position-bias
  correction. **`surface`** is one of `deck, catalog, multiday, panel, list`: Discover's
  deck, Catalog's list (position = visible index), the event panel's opens and link clicks
  (`panel`), Social's plans (`list`). `multiday` is no longer sent (its page is gone) and
  stays in the enum for stored rows. The revamp adds no surface: Chat, the daily picks and
  map pins send no implicit signals. Since review round 2 (2026-11-18) an `impression` or
  `dwell` on a list surface (`catalog`, `multiday`, `list`) is logged but not evidence of
  taste: many tiles share the screen there, in an order the user did not pick. `detail`,
  `link` and `pass` count from any surface. Nothing for the frontend to change; keep
  sending them all.
- Best-effort: the frontend swallows every error and never retries a batch. Unknown
  event ids must be skipped by the backend (the feed may have changed), per the contract.

## Before any deployment

Both sides agreed to track these here. Tick them in the PR that does each one.

- [ ] **`ALLOW_ANONYMOUS` off, or the shim deleted.** With it on, anyone can read the feed
  and write interactions without an account. The frontend never relies on it. Compose sets
  it to false. **Still open:** the backend's own default is true, so a deployment that does
  not set the variable would have the shim on. Deleting the shim closes this for good.
- [ ] **`JWT_SECRET`: 32+ random bytes, from a GCP secret.** The value in
  `docker-compose.yml` is a 21-byte dev placeholder and must never be the deployed one.
- [x] **Frontend built with `VITE_USE_MOCK=false`.** The compose default is false.

## What each button does

| User does | Frontend sends | Backend should change |
|---|---|---|
| Create account | `POST /auth/register` | New `users` row with a hashed password. Returns a token. |
| Sign in | `POST /auth/login` | Nothing stored. Returns a token. |
| Answer the questionnaire, Skip it, or save `/profile` | `PUT /me/profile` | `users.profile` replaced; the first save marks the account onboarded. |
| Open Discover or Catalog | `GET /feed` | Nothing. Read only. |
| **I'll go** | `POST /events/{id}/rsvp` `{status: "going"}` and `POST /events/{id}/interaction` `{action: "like"}` | `rsvps` row set to going, one `interactions` row |
| **Maybe** | `POST /events/{id}/rsvp` `{status: "interested"}` and the same like | `rsvps` row set to interested, one `interactions` row |
| **Interested** (♥) | `POST /events/{id}/interaction` `{action: "like"}`; again: `{action: "skip"}` | One `interactions` row. `liked` on the card follows the latest one. |
| **Not for me** | `POST /events/{id}/interaction` `{action: "dislike"}`, plus `DELETE /events/{id}/rsvp` if it was saved | One `interactions` row. The event stops appearing in this user's feed. |
| **Undo** Not for me | `POST /events/{id}/interaction` `{action: "like"}` (if it was hearted) or `"skip"`, plus `POST /events/{id}/rsvp` with its old status if it had one | One `interactions` row. The event is back in the feed. |
| **I'll go** or **Maybe** pressed again (undo) | `DELETE /events/{id}/rsvp` | `rsvps` row deleted. No interaction is sent. |
| Open Social | `GET /me/plans`, `GET /friends/plans`, `GET /friends`, `GET /friends/requests` | Nothing. Read only. |
| Add, accept, decline, remove a friend | `POST`/`DELETE /friends/{username}` | The pair's `friendships` row. |
| Ask in Chat, remove a chip | `POST /ask` | Nothing stored (the per-user rate limit only). |
| The daily pop-up opens | `GET /me/picks`, then `POST /me/picks` if none, then `POST /me/picks/seen` | Today's `scout_picks` row; `seen_at` once. |
| "Get more picks" | `POST /me/picks` `{refresh: true}` | Today's set remade; `refreshes` + 1. |
| Open `/profile` | `GET /me/profile`, `GET /me/taste` | Nothing. Read only. |
| Sign out | Nothing | Nothing. The browser forgets the token. |
| Open an event, Copy link, Event page, Maps, Add to calendar | Nothing | Nothing. All done in the browser. |

Every request except register and login carries `Authorization: Bearer <token>`.
**Use 401 only for "who are you?"**: the frontend signs the user out on any 401 that comes
back for a request that carried a token. Use 403 for any other refusal.

## Why a card was recommended (`EventCard.reason` 2026-11-03; `reasons` 2026-11-05; new kinds 2026-11-18)

The recommended feed sets `reasons` on each card: the card's score, term by term, each a
`CardReason` with a `label` written for the user, a `detail` sentence, `tags`, `count` and a
signed `weight` (score points added or taken away; null for the exploration pass's entries).
Kinds: `for-you`, `profile`, `popular`, `held-back`, `soon`, `people-like-you`, `friends`,
`explore`, `ai`. Pulling terms come first, strongest first, then what holds the card back;
terms under a tenth of the strongest are left out. `reason` is the first entry that pulls
the card up. The deck shows that entry's words (`summary`, else `label`) as a small
footnote under the card's tags, with a mark for its kind (`whyHeadline`, `REASON_ICON` in
`Discover.jsx`); it passes over a `friends` term when the card's friends line already names
who is going. A tap opens "Why this is recommended": one line per term (+ or -, a mark for
its kind, its words with the `detail` sentence beneath, one to three dots for its weight
against the strongest). An unknown kind keeps the label the backend sent, never an error.
`sort=soonest` sends an empty list and `null`. See `docs/decisions/0007-reasons-and-streams.md`
and `0008-revamp.md`.

The deck hides cards the user has already decided on (`liked`, any `rsvp_status` but
`none`, or turned down), wherever the decision was made (the event bus); cards decided
during the visit stay in place. That is a frontend choice, not a feed change: Catalog still
lists everything, and Social's plans hold the decisions.

## Later, on both sides

- **One event by id.** There is no `GET /events/{id}`. A shared `/catalog?event=<id>` link
  to an event that is not in the viewer's feed (over, hidden, or turned down) cannot open.
- **Paging the ranked order.** `sort=soonest` pages with `limit` and an opaque `cursor`. The
  ranked feed the app uses is one response with `next_cursor` null, so the frontend needs no
  paging yet (recommender/PLAN.md v3).

## Already fine, please keep

- Errors as `{detail: "a sentence"}`, or a list of `{loc, msg}` or `{path, message}` that
  names the field. The frontend shows `detail` to the user word for word, so keep it a
  sentence a student can read; the pages replace a raw backend message where it would not be.
- CORS allows `http://localhost:5173` and the `Authorization` header.
- Timestamps in ISO 8601 with an offset. The frontend converts to the viewer's time zone.
- Event `id`s are stable integers. They appear in shareable links like `/catalog?event=14`.

## Trying the real backend

From the repo root:

```bash
docker compose up --build
```

Then open http://localhost:5173, create an account, and use the app. RSVPs and
interactions show up in Postgres:

```bash
docker compose exec postgres psql -U yardbird -c "select * from rsvps"
docker compose exec postgres psql -U yardbird -c "select * from interactions"
```
