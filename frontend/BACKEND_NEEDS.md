# What the frontend needs from the backend

For: Simon (backend), cc Russell. Contract items also concern Franco.
Written 2026-10-12 by Austin. Updated 2026-10-13: Simon's auth (PR 5) is merged, and
RSVPs and the per-user feed were added on `austin/frontend-mvp`, for Simon to review in
that branch's PR.

## Status

| # | Item | Status (2026-10-13, end of day) |
|---|---|---|
| 1 | Register | **Done**, merged to main in PR 5. Tested with the real frontend. |
| 2 | Login | **Done**, in main. Tested. |
| 3 | Token on every call | **Done**, in main, but the temporary `ALLOW_ANONYMOUS` shim is still on. See "Before any deployment". |
| 4 | RSVPs | **Done** on `austin/frontend-mvp`, waiting for that PR. Migration 0003, the three endpoints, 12 tests. |
| 5 | Per-user feed | **Done** on `austin/frontend-mvp`, except ranking: upcoming only, disliked events hidden, real `rsvp_status`, soonest first. |
| 6 | Interactions | **Done**, in main. Recorded for the real user, 404 for unknown events. |
| 7-9 | `location_address`, `source_url`, `tags` | **Done** 2026-10-15 on `franco/extractor`: returned on every `EventCard`, optional in `openapi.yaml`. Tags come from the extractor's controlled vocabulary. |
| 10-14 | Display fields, later items | Not started. Nothing breaks without them. |
| `/ask` | RAG question box | **Done** 2026-10-19 on `milestone2`: `POST /ask` returns `{answer, events}`, the frontend page is `/chat`. |

## Implicit signals: what the frontend now sends to `POST /signals` (2026-11-02)

Added with the Discover deck (`/discover`; called Flit before 2026-11-03) and the
engagement model. `src/signals.js` batches
and posts `{signals: [{event_id, kind, ms?, surface, position?}]}`:

- **Flush timing**: every 5 s while anything is queued, and immediately (with fetch
  `keepalive: true`) when the tab hides or the page unloads. Batches are capped at 200.
- **Coalescing**: several `dwell` rows for the same (event, surface) inside one batch
  arrive summed as one row. Across batches the backend must sum them per pair itself.
- **Kinds**: `impression` once per (event, surface) per page load at ≥50% visible;
  `dwell` in genuine-attention ms (clock paused on hidden tab, ≥30 s idle, off-screen;
  one continuous look capped at 120 s client-side — cap again server-side); `detail`
  on panel open or deck expand; `link` on source/map clicks; `pass` when a deck card (held one to four seconds with no action)
  was watched ≥1 s and flicked past with no action.
- **`position`** is the card's zero-based rank as rendered, for position-bias
  correction. **`surface`** is one of `deck, catalog, multiday, panel, list`
  (renamed 2026-11-03 with the pages: the deck is Discover, the grid is Catalog).
- Best-effort: the frontend swallows every error and never retries a batch. Unknown
  event ids must be skipped by the backend (the feed may have changed), per the contract.

## Before any deployment

Both sides agreed to track these here. Tick them in the PR that does each one.

- [ ] **`ALLOW_ANONYMOUS` off, or the shim deleted.** With it on, anyone can read the feed
  and write interactions without an account. The frontend never relies on it. Compose now
  sets it to false, and the run checks in CLAUDE.md and README.md use a token. **Still
  open:** the backend's own default is true, so a deployment that does not set the
  variable would have the shim on. Deleting the shim closes this for good.
- [ ] **`JWT_SECRET`: 32+ random bytes, from a GCP secret.** The value in
  `docker-compose.yml` is a 21-byte dev placeholder and must never be the deployed one.
- [x] **Frontend built with `VITE_USE_MOCK=false`.** The compose default is now false.

## Onboarding: the profile and `User.onboarded` (2026-11-07)

A new account answers a short questionnaire at `/welcome` before its first feed, and
`/profile` shows the same questions later. The answers are the profile in
`contracts/profile.schema.json`, extended on `austin/onboarding` with four pick lists next
to Scout's five text fields: `categories`, `subcategories` and `tags` hold taxonomy slugs,
`sources` holds `source_id` values. The frontend offers the whole vocabulary from the
contracts themselves (`src/profile.js` imports `taxonomy.json` and `targets.json`), so it
makes no `/tags` call for this. What it needs, as `openapi.yaml` now says:

- `GET /me/profile`: the saved profile, `{}` when there is none.
- `PUT /me/profile`: replaces the whole profile and returns it. 422, nothing stored, for a
  shape the schema rejects or a topic slug the taxonomy lacks; an unknown `sources` entry
  is kept, since targets come and go.
- `GET /me` gains `onboarded`: false until the first successful PUT, even of `{}` (that is
  what Skip sends), then true for good. The frontend sends an account with
  `onboarded: false` to `/welcome` and never anywhere else; a `/me` without the field
  never redirects, so a backend without it still works, it just never shows the questionnaire.
- The picks are slugs the ranking already scores on, so the PUT is the natural place to
  seed a new user's tastes. How much they weigh is the ranking's call (Russell).
- Mock reference: `getMyProfile()`, `putMyProfile()`; `mock.test.js` "profile and onboarding".

## Scout: `POST /me/picks` (2026-11-07)

The `/recommendations` page ("AI Recommendations"; code name Scout) asks for today's picks on open, with `{count}` of 3, 5 or 10 (default 5),
and shows each pick's `event` as a tile with its `reason` under it. What it expects:

- 200 `{picks: [{event: EventCard, reason}], requested, candidates, generated_at}`, best
  first, `picks` possibly shorter than `requested` (the page says so) or empty.
- 422 with an empty profile: the page sends the user to the questionnaire. 503 while no
  model is behind the gateway: the page shows the top `count` of `GET /feed` instead,
  labelled as the feed's top. Anything else is shown as an error.
- The backend serves one set per user per day from its cache, so reopening the page is
  free; a bigger `count` than the day's set asks the model again.
- Mock reference: `scoutPicks()`; `mock.test.js` "Scout picks".

## `/me` exists now (2026-10-18)

`GET /me` returns `{id, email, role}`. The frontend did not need it for the feed (it shows
the email it signed in with and learns that a token is bad from the next 401), but the
admin area needs `role` to decide whether to show itself. The backend enforces the role on
every `/admin/*` call regardless, answering **403** to a signed-in non-admin. 401 still
means "sign in again".

The frontend is finished against a local stand-in for the backend, `src/mock.js`. Every
item below is something the mock does today that the real backend does not yet. When
items 1 to 6 exist, the frontend switches over by building with `VITE_USE_MOCK=false`.
No frontend code changes.

**The mock is a working reference.** Each function in `src/mock.js` is labeled with
the endpoint it stands in for, and `src/mock.test.js` checks its behavior. If this file
and the mock ever disagree, the mock is what the frontend was tested against.

## What each button does

| User does | Frontend sends | Backend should change |
|---|---|---|
| Create account | `POST /auth/register` | New `users` row with a hashed password. Returns a token. |
| Sign in | `POST /auth/login` | Nothing stored. Returns a token. |
| Open Discover | `GET /feed` | Nothing. Read only. |
| **I'm Going** | `POST /events/{id}/rsvp` `{status: "going"}` and `POST /events/{id}/interaction` `{action: "like"}` | `rsvps` row set to going, one `interactions` row |
| **Maybe I'll Go** | `POST /events/{id}/rsvp` `{status: "interested"}` and the same like | `rsvps` row set to interested, one `interactions` row |
| **Not for me** | `POST /events/{id}/interaction` `{action: "dislike"}`, plus `DELETE /events/{id}/rsvp` if it was saved | One `interactions` row. The event stops appearing in this user's feed. |
| **Undo** Not for me | `POST /events/{id}/interaction` `{action: "like"}` (if it was hearted) or `"skip"`, plus `POST /events/{id}/rsvp` with its old status if it had one | One `interactions` row. The event is back in the feed: `/feed` hides an event only while the user's latest interaction with it is a dislike. |
| **I'm interested** (heart) | `POST /events/{id}/interaction` `{action: "like"}`; again: `{action: "skip"}` | One `interactions` row. `liked` on the card follows the latest one. |
| **I'm Going** pressed again (undo) | `DELETE /events/{id}/rsvp` | `rsvps` row deleted. No interaction is sent. |
| Open My list | `GET /me/rsvps` | Nothing. Read only. |
| **Remove** on My list | `DELETE /events/{id}/rsvp` | `rsvps` row deleted. No interaction is sent. |
| Sign out | Nothing | Nothing. The browser forgets the token. |
| Open an event, Copy link, Event page, Maps, Add to calendar | Nothing | Nothing. All done in the browser. |

Every request except register and login carries `Authorization: Bearer <token>`.

## Blocking: real mode cannot work without these

### 1. `POST /auth/register`

- Body `{email, password}`. Password at least 8 characters.
- `201 {token}` on success. The token works immediately; the frontend does not log in again.
- `409 {detail: "An account with this email already exists."}` for a taken email.
- `422` for a bad email or short password. FastAPI's default list-shaped `detail` is fine.
- Needs a `password_hash` column on `users`. The seeded user 1 has no password, so it
  cannot sign in; keep or drop it as you like.
- Mock reference: `register()`.

### 2. `POST /auth/login`

- Body `{email, password}`. `200 {token}` on success.
- `401 {detail: "Invalid email or password"}` for an unknown email or a wrong password.
  Same message for both, so the response does not reveal which emails exist.
- Mock reference: `login()`.

### 3. The token on every other endpoint

- Read `Authorization: Bearer <token>` and act as that user, instead of user 1.
- `401` when the header is missing or the token is bad or expired.
- The token is a JWT signed with `JWT_SECRET`, which compose already sets. The frontend
  stores it as-is and never decodes it, so its contents and lifetime are your choice.
  There is no refresh flow: when it expires, the next call gets 401 and the user signs in again.
- **Use 401 only for "who are you?"** The frontend signs the user out on any 401 that
  comes back for a request that carried a token. Use 403 for any other refusal.

### 4. RSVPs, the user's private list

- New table: one row per user and event, holding a status of `going` or `interested`.
- `POST /events/{id}/rsvp` with body `{status: "going" | "interested"}`, default `going`.
  Creates the row or overwrites its status. `204`. `404` for an unknown event.
  **The `status` body is a contract change.** If it is ignored, every Maybe I'll Go is
  recorded as going and My list loses the difference between Going and Maybe.
- `DELETE /events/{id}/rsvp`. Deletes the row. `204` even if there was none.
- `GET /me/rsvps`. This user's saved events as a list of `EventCard`, both statuses,
  each with its `rsvp_status` filled in. Upcoming only. Order does not matter; the
  frontend sorts it soonest first.
- Mock reference: `setRsvp()`, `deleteRsvp()`, `getMyList()`.

### 5. `GET /feed` for the signed-in user

The skeleton returns every event, newest first, with `rsvp_status` always `none`. It needs:

- `rsvp_status` from this user's RSVP row, so tiles show Going or Maybe.
- No events this user disliked.
- Upcoming events only. An event that has started but not ended can stay.
- Ranked for this user. The MVP plan is to weight by the sources the user likes. The
  frontend shows the list in exactly the order received and never re-sorts, so until
  ranking exists, **soonest first** is the useful default. Newest first puts November
  above tomorrow.
- Saved events stay in the feed, with their badge.
- Mock reference: `getFeed()`. The mock skips the ranking and the upcoming filter.

### 6. `POST /events/{id}/interaction`

- Record it for the signed-in user instead of user 1.
- `404` for an unknown event. Today that is a 500 from the foreign key.
- The frontend sends `like` and `dislike`, and `skip` only to take back I'm interested.
- **Done 2026-10-15:** every `EventCard` carries `liked`, true while the user's latest
  interaction with the event is `like`. Optional in `openapi.yaml`.
- Mock reference: `recordInteraction()`.

## Display fields: the UI hides a section until its field exists

Add these to `EventCard` as **optional** fields, so the current shape stays valid.

| # | Field | Shown as | Effort |
|---|---|---|---|
| 7 | `location_address` | Address line and map link in the panel | Already in the `events` table. Just return it. |
| 8 | `source_url` | The "Event page" button | Already in the table. Just return it. |
| 9 | `tags` | Tag chips in the panel | Already in the table. Just return it. |
| 10 | `organizer` | Organizer name on tiles and the panel | New column. Needs `event.schema.json` and the extractor first, which is Franco's side. Until then the frontend shows the source name, "Career Center". |
| 11 | `audience` | "Who should come" | Same as `organizer`. |
| 12 | `why_for_you` | "Why you should come" | Post-MVP. One sentence per user and event, from the LLM. |

## Later, on both sides

- **13. One event by id.** There is no `GET /events/{id}`. Without it, a shared link to an
  event that is not in the viewer's list shows "That event is not in this list."
- **14. Paging.** `sort=soonest` pages with `limit` and an opaque `cursor` (PR 10).
  The ranked feed the app uses is one response with `next_cursor` null, so the
  frontend needs no paging yet. Paging the ranked order is still open (recommender/PLAN.md v3).

## Contract edits to `contracts/openapi.yaml`

Proposed, not yet made. The repo rule is that a contract change lands in the same PR as
the code that uses it. The frontend already handles both the old and new shapes, so the
backend PR can carry these:

1. `EventCard`: add optional `location_address`, `source_url`, `tags`, `organizer`,
   `audience`, `why_for_you`. Do not add them to `required`.
2. `EventCard.rsvp_status`: enum becomes `none | interested | going`.
3. `POST /events/{id}/rsvp`: optional request body `{status: "going" | "interested"}`,
   default `going`.
4. `GET /me/rsvps`: description says it returns both statuses.
5. `GET /feed`: description says upcoming only and disliked events excluded.
6. Later: `GET /events/{id}` returning one `EventCard`.

And to `contracts/event.schema.json`, for Franco and Simon: optional `organizer` and
`audience`, both string or null. The schema rejects unknown fields, so the extractor
cannot send them until they are added.

## Already fine, please keep

- Errors as `{detail: "a sentence"}`. The frontend shows `detail` to the user word for word.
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

## Why a card was recommended (`EventCard.reason` landed 2026-11-03; `EventCard.reasons` 2026-11-05)

The recommended feed sets `reasons` on each card, strongest first, one `CardReason`
per stream of evidence that placed it: `for-you` (the tags the user's own history
favours and up to three events they saved that carry them), `people-like-you` (how
many people with similar tastes saved it), `popular` (the tags the crowd likes and
how many people on campus saved it), `soon` (within three days) and `explore` (the
variety pass pulled it up for a category the feed knows little about). Each has a
`label` written for the user, a `detail` sentence, `tags`, `events` and a `count`.
Since the same day the entries are the card's score, term by term, each with a
signed `weight` (score points added or taken away; null for `explore`) and kinds
`for-you`, `popular`, `held-back`, `soon`, `people-like-you`, `explore`. `reason` is
the first entry that pulls the card up. The deck shows that entry's `summary` as a
small muted footnote under the card's tags (`whyHeadline` in `Discover.jsx`); a tap
opens a small "Why this is recommended" box: one line per term (+ or -, its words, one
to three dots for its weight against the strongest), pulling terms first, closed by
its x, a tap outside, or Escape (`whyLines`, `whyGroups`, `whyDots`). `detail` is not
shown. `tags` are not shown. An unknown kind keeps
the label the backend sent, never an error.
`sort=soonest` sends an empty list and `null`. See `docs/decisions/0007-reasons-and-streams.md`.

The deck also hides cards the user has already decided on (`liked`, or any
`rsvp_status` but `none`) on load. That is a frontend choice, not a feed change:
Catalog still lists everything, My list holds the decisions.
