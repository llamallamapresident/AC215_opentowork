# Yardbird frontend design

Owner: Austin. Written 2026-10-12 for the 10/20 milestone. All seven steps of the build
order are done. Layout borrows from Luma
(screenshots in `frontend/inspiration/`, kept out of git).

This is the "sketches and field list" from the Pipeline doc. Sections 1 and 2 are the
screens. Section 3 maps every field on screen to where its data comes from. Section 4 is
the list of contract changes the design needs, which is the part Simon and Franco care
about. Section 6 is the build order.

## 1. Screens

Five destinations since the 2026-11-18 revamp (section 10), plus the pages around them
and a query parameter for the detail panel. Everything except sign in needs a token.

| Route | Screen | What it shows |
|---|---|---|
| `/login`, `/register` | Sign in | Centered card: email, password (and a username to register), one button, link to the other form. After signing in, back to the page that asked for it, query and hash included. |
| `/welcome` | Questionnaire | A new account's first stop, full screen: two short steps of taps, what you're into and when you go (`pages/Onboarding.jsx`). |
| `/` | Discover | The swipe deck, one event at a time, in Pecking Order's order (`pages/Discover.jsx`). |
| `/catalog` | Catalog | Every upcoming event as a list by day, or ranked "For you"; `?view=map` shows the same filtered events on a map (`pages/Catalog.jsx`). |
| `/social` | Social | Friends' plans (the events friends are going to, by day, with the user's own state where they saved one too) and, with `?tab=friends`, Friends: search, requests, the friends themselves (section 10). |
| `/chat` | Chat | The assistant: questions in plain words, answered with event cards (`POST /ask`, `pages/Chat.jsx`). |
| `/saved` | Saved | The user's own plans: their Going, Maybe and Interested events by day, a Next up card, a filter with counts, each row's state a menu to change or remove (section 10, `pages/Saved.jsx`). |
| `/profile` | Profile | What Yardbird's assistant knows about the user, what shapes their feed, and their stated preferences (`pages/Profile.jsx`). Reached from Settings. |
| `/manage/*` | Admin | Section 8. Reached from Settings, for admins. |
| `?event=<id>` on any of them | Event detail | Everything about one event plus the decisions. Catalog shows it as a column beside the list on wide screens; Discover, Social and Chat as a sheet over the page (from the right, or from the bottom on phones). The link it copies is always `/catalog?event=<id>`. Back closes it. |
| `?picks=1` on any of them | Today's picks | The assistant's daily picks, one at a time over the page (`components/DailyPicks.jsx`, `PromoCard.jsx`): I'll go, ♥ Interested, Not for me (Undo for 5 s), Details in place, then a done card. It also opens by itself once a day at a calm moment on Discover, Catalog, Social or Saved, except in the visit that first finished the quiz; otherwise a "✦ Today's picks" pill in the top bar, left of Settings, offers it. Never on `/welcome` or `/manage`. |

Old addresses forward to their new homes with their query and hash: `/map` to
`/catalog?view=map`, `/multi-day` to `/catalog`, `/mine` and `/social?who=mine` to
`/saved`, `/people` to `/social?tab=friends`, `/recommendations` and `/scout` to `/?picks=1`, `/discover` and
`/flit` to `/`. Any other address shows "This page flew off" inside the app's frame,
with the five destinations to go on from.

**Discover** (`/`, `pages/Discover.jsx`). One card at a time in Pecking Order's order,
cards already decided anywhere left out: art, date, title, place, tags, the first reason
as a muted footnote (a tap opens "Why this is recommended"), ✕ and ♥ in the middle
(button, swipe or arrow key; both move on, with a toast offering I'll go or Undo),
details and the next card in the corners. A card already under way carries a crimson
"Started 25 min ago" chip beside its date. After the user's decisions the deck asks for
the feed again and lets the new order rearrange only the cards past the one in view and
the one that may be sliding in, so nothing changes under the thumb (`retune.js`): after a
2 s pause, or through a steady run of decisions at least every 3 decisions or 5 s
(`retuneClock`); its "tuned" cue shows at most once every 90 s.

**Catalog** (`/catalog`, redesigned 2026-11-18: `pages/Catalog.jsx`, `components/catalog/`).
The toolbar has Search (each word must start a word of the event; accents and case
ignored), When (presets with their counts plus a month calendar with per-day counts; the
default is the next 2 weeks), Filters (n) and List | Map at the end of the row
(decluttered 2026-12-12: two rows of controls, not three). Filters opens a sheet with
Match, Type, Time of day, Format, Cost & access, Perks, Audience and Organizer (the date
window is the toolbar's When, not repeated in the sheet; the sheet's Reset leaves it);
each choice shows its count with every other group applied, "Show N events" applies the
sheet, and closing it any other way discards it. Sort is Date (day groups under sticky
headers, "Happening now" first) or For you (by match tier, then score; while searching,
whole-word title matches first, then whole words elsewhere, then word starts,
`filters.searchRank`). Quick chips (Top picks, Free, Food provided, This weekend, Saved;
In person and Evenings only while on, since the sheet has them) and the chips of other
active filters sit under the toolbar. The results line under them gives the count, then
"↺ Reset filters" whenever anything differs from the defaults, then "Sort: Date ▾" at its
end, so neither can wrap onto a row of its own.
On phones the controls take two rows: Search with a Filters button, then one scrolling
chip row that starts with the date and, second, a dashed Reset whenever it applies, so it
is always in view; Sort sits in the results line and the sheet, and List / Map is a
floating pill that slides away while the list scrolls down and returns on any scroll up.
Every count (presets, the calendar's days, the sheet, the results line) counts an event
on each day any part of it is on (`filters.eventsPerDay`; the calendar's footnote reads
"Numbers: events on that day"). The match badges (Top
pick, Good match), the Top picks chip and the Match ladder appear once the feed carries
tiers (a stated pick, or a heart, a save or a Not for me); until then Match says "Rate a few events on
Discover to unlock matches". When the date window hides events, the list ends with "N
more after <date> · Show all dates". All of it filters the feed the browser already has,
kept in the URL (`filters.js`, `useFilters.js`), so no backend call is involved.

A tile is one row (2026-12-12; one column of rows, about twice the events per screen of
the old two-column cards): a 64px square of art, then the date line (under a day header
the time alone, `EventTile.tileWhen`; the day header no longer counts its events) with
its match badge, the title, organizer and place, then one line of the friends going, the
category's name and color and its taxonomy tags (as many as fit), and at the row's right
end (under it, right-aligned, on phones) **I'll go**
as a toggle beside the ♥ **Interested** heart: outlined when off, solid crimson with a
check when on (**Going**), and pressed again it undoes itself (the RSVP is removed; the
heart is left alone). That is the one I'll go style everywhere (`styles.css .btn-go`; the
daily pop-up's, its one primary action, is solid while undecided, `.btn-go-lead`). A
**Maybe** shows as an amber badge that takes it back the same way. In the panel, I'll go
and Maybe are both toggles, Maybe amber when on (`.btn-maybe`). An event already under
way replaces the tile's date line with "Started 25 min ago · until 8:30 PM" or
"Happening now" in green with a pulsing dot (`format.js underWay`, `.live`); the panel
adds it under the date. On phones the organizer and the place each get their own line
(the place alone when its name holds the organizer's). Setting Going sends a small burst
of crimson and gold confetti from the button; Maybe, and the deck's heart, a softer amber
one (`celebrate.js`; none with reduced motion).

An event's place is a link wherever it shows (the tile's organizer line, the panel): a venue opens Google Maps, by its address when there is one, otherwise by its name near Harvard; an online event (tagged `virtual`, or a place that is a Zoom link) shows as **Online** and links to the event's page, where the join details are (`format.js eventPlace`).

Multi-day events are not tiles, where a months-long exhibition would sit at the top of
every day: they sit in a collapsed "Ongoing & multi-day (N)" strip above the list (those
that pass the filters and touch the date window, running ones first; it starts open when
nothing else matches), and are ordinary pins on the map. Every date line includes the
end: a time range, "All day", a date range, or "Ongoing · until <date>" once a multi-day
event has started. A span whose daily window is 1 to 90 minutes (a run of 30-minute
gallery talks merged into one listing, a webinar series) is not multi-day but a series:
an ordinary tile with a Recurring tag first, "Thu Nov 19 · 12:30–1 PM", and in the panel
"12:30–1 PM · more dates until Wed Dec 2"; once the listed session is over, "More dates
until Wed Dec 2" (`format.js eventSpan` `series`, `until`; `isRecurring`).

**The map** (`?view=map`) is as tall as the screen and never scrolls the page. While the
pointer is over it the wheel zooms around the pointer and a trackpad pinch follows the
fingers (Google Maps' "greedy" gestures); the panel's small map leaves both to the page.
It opens on campus (the pins within 2 km of Harvard Yard, with "N more outside this view
· Fit all") and refits only when the filters change, never on a decision. Pins take their
category's color (a mixed place is neutral, ringed with each category's share) and a
popup lists the place's next five events. A slim bar counts the online and unlocated
events and opens them as a list. On the map the event panel is a sheet over it. Tiles are
drawn a pixel oversize, so no seams show between quarter zoom levels.

When a background refresh fails over a list the page still shows, a small pill sticks
under the top bar, "Couldn't refresh. This is the list from earlier. · Retry · ×" (the
short form on phones; `components/RefreshNotice.jsx`), so the user knows what they see
may be out of date; Discover shows it in the deck's toast band.

Movement: opening, switching and closing an event, the Date / For you switch, page changes, search and filter results, and a tile leaving the list all animate with the browser's View Transitions API. Page titles and the toolbar never redraw within a page: they hold still or glide. Between tabs, the old title drifts up and fades while the new one rises in, and each page shows its last list at once (remembered for the session, `src/useEventList.js`) while the fresh one loads, so a tab switch never flashes "Loading…". The nav highlight slides between tabs (in the top bar, or the phone's tab bar). Menus ease in and out, chips and status icons pop in, and the heart pops when filled. The tiles glide to their new places rather than jumping (`src/motion.js`, "View transitions" in `styles.css`). Browsers without it get a plain CSS slide for the panel, and reduced-motion settings turn all of it off, except that dialogs (`Modal.jsx`) still fade briefly in and out.

Every signed-in screen has the same frame (section 10): the top bar with the logo, the five destinations and Settings, or on a phone the logo and Settings on top and the destinations in a tab bar at the bottom. Once a page is scrolled most of a screen down, a crimson pill offers to glide the page back up: **Back to today** on Catalog's list by date, **Back to top** elsewhere, and none on Discover (the deck scrolls inside itself, and on phones the pill would sit on its corner ↓ button), Chat or the map. Where it sits is section 10.

### Sign in

```
              +----------------------------------+
              |  (perch logo)                    |
              |  Welcome to Yardbird             |
              |  Sign in to see your feed.       |
              |                                  |
              |  Email                           |
              |  [ you@college.edu            ]  |
              |  Password                        |
              |  [ ********                   ]  |
              |                                  |
              |  [          Sign in           ]  |
              |  New here? Create an account     |
              +----------------------------------+
```

Register is the same card with the button reading "Create account" and the link flipped.
Errors from the API (`{detail: ...}`) show in red under the button.

### Catalog

```
  (Y) Yardbird     Discover   Catalog   Social   Chat                 Settings
  ------------------------------------------------------------------------------
  Catalog
  Every upcoming event around campus.
  [ Search events         ] [ Next 2 weeks v ] [ Filters (1) ] [Date|For you]
  (Top picks) (Free) (Food provided) (In person) (Evenings) (This weekend) (Saved) [ Arts x ]
  128 events · next 2 weeks   ↺ Reset filters                             [List|Map]
  > Ongoing & multi-day (4)

  Today  Wednesday, November 18
  +--------+  Wed Nov 18 · 4–7 PM             +--------+  Wed Nov 18 · 7 PM
  | thumb  |  Fall Fest on the Quad           | thumb  |  Film night: Casablanca
  |  1:1   |  Harvard Yard                    |  1:1   |  Harvard Film Archive
  +--------+  Social  (M) @maya going         +--------+  Arts & Culture
              Top pick     [ ♥ ] [ I'll go ]              Good match  [ ♥ ] [ I'll go ]
```

One tile per event: square thumbnail, date line, title, organizer and place, category
badge, tags, and the heart and **I'll go** shortcuts. Clicking anywhere else on the tile
opens the detail panel. The thumbnail is the event's art (below).

Every surface draws an event's picture with one component, `components/EventArt.jsx`
(`Thumbnail.jsx` sizes it as a square or the panel's banner): Catalog's tiles, the panel,
the deck, Chat's cards and More rows, the daily pop-up and its receipt, Saved's rows, and
the map's popups (`art.js artTileHtml`, the same markup as HTML). A photo, once loaded, is
shown whole over a blurred copy of itself (cropped to fill only in small squares). Most
events have none, and then the art is a poster of its own, never a blank: the category's
`--cat-<slug>-solid` color as a deep gradient with a glow in an upper corner, the
category's pattern (pinstripes, graph paper, confetti, waves, bubbles, cross-stitch, dots)
and its icon (`art.js CATEGORY_ICONS`). Container queries pick what fits: a tile shows the
icon; a wide strip (a chat card, the panel's banner) "21 | FRI · NOV / 12–1 PM" with the
big icon behind; a poster (the deck, the pop-up, Chat's hero) the date large ("UNTIL · DEC
/ 17 / On now" for an exhibition under way) with the source at its foot. It is the same in
both themes, decorative (aria-hidden), and CSS and SVG only, with no request of its own.

### Event detail

```
  +------------------------------------------------------------+
  |  < Close                              Event page ^   [...] |
  |  +------+  Career                                          |
  |  | art  |  Fall Career Fair: Tech & Engineering            |
  |  +------+  Career Center                                   |
  |                                                            |
  |  [cal]  Wednesday, October 14                              |
  |         11 AM–3 PM                                         |
  |  [pin]  Student Center Ballroom                            |
  |         45 Campus Way, Cambridge, MA                       |
  |  +------------------------------------------------------+  |
  |  |  [ I'll go · RSVP ^ ] [ Maybe ] (♥)       x Not for me |  |
  |  |  RSVP required. I'll go opens the sign-up page ...   |  |
  |  +------------------------------------------------------+  |
  |                                                            |
  |  About                                                     |
  |  Meet recruiters from 60+ companies hiring for ...         |
  |                                                            |
  |  [ppl]  42 people going, including you                     |
  |         (M)(S)(J) @maya and 2 friends going                |
  |  [ small map ]                                             |
  |  Career fairs   Free   Registration required               |
  |  Listed by Harvard Career Services ^ · ocs...              |
  +------------------------------------------------------------+
  [...] menu: Copy link · Add to calendar: Google Calendar, Outlook, Apple / iOS (.ics)
```

Decluttered 2026-12-12: the decisions come right after when and where, in one row (the
heart as a round icon, Not for me as a quiet link at the row's end; what each does is in
its tooltip, no notes under them), then About, then who is going, the map, the tags and
one line naming the listing. The art is a small square beside the title rather than a
banner that printed the date a second time. Copy link and the calendars sit in the bar's
⋯ menu (`Dropdown`; Copy link keeps it open to say Copied).
The friends going sit in the headcount line (nothing when no friend is going); there is no
separate Friends going section. As a sheet (phones, tablets, and over Discover, Social and
Chat) the panel pins a bar of **I'll go**, **Maybe** and the heart, 44px each, to its
bottom edge while the panel's own decision buttons are out of view, so the decision is a
thumb away on first open; it steps aside once they scroll in (`EventPanel` `quickBar`).
The buttons have no heading (each says what it does); their box is a group named "Your
plans for this event" for screen readers. "Why you should come" and "Who should come" show only when
a card carries `why_for_you` or `audience`, which no backend sends. The ⋯ menu's Copy link
always copies `/catalog?event=<id>`; outside Catalog's list the panel opens as a sheet over
the page.

### Social

```
  Social
  See where your friends are going.
  [  Friends' plans  |  Friends (1)  ]

  Today  Wednesday, November 18
  +------+--------------------------------------------+-----------------+
  | NOV  | Fall Fest on the Quad                      |       [ Going ] |
  |  18  | 4–7 PM · Harvard Yard                      | (M) @maya going |
  +------+--------------------------------------------+-----------------+
  Tomorrow  Thursday, November 19
  +------+--------------------------------------------+-----------------+
  | NOV  | Trivia night                               |                 |
  |  19  | 8–10 PM · Pub                              | (B) @ben going  |
  +------+--------------------------------------------+-----------------+
```

Replaced My list on 2026-11-18; the user's own plans moved to Saved the same day. The date
block takes the event's category colors; the avatars are the friends going; the pill, on a
friend's plan the user saved too, is the user's own state. Anywhere on a row opens the
event panel. Section 10 has the rest.

### Saved

```
  Saved
  Your plans: what you said I'll go, Maybe or ♥ to.

  +--------+------------------------------------------------+
  | [art]  | NEXT UP  Starts in 2 hours                     |
  |        | Fall Fest on the Quad                        > |
  |        | Today · 4 PM · Harvard Yard   (M) @maya going  |
  +--------+------------------------------------------------+
  [  All 9  |  Going 3  |  Maybe 3  |  Interested 3  ]

  Today  Wednesday, November 18
  +--------+--------------------------------------------+-------------+
  | [art]  | Fall Fest on the Quad                      | [Going v]   |
  |        | 4–7 PM · Harvard Yard   (M) @maya going    |             |
  +--------+--------------------------------------------+-------------+
  Friday, November 20
  +--------+--------------------------------------------+-------------+
  | [art]  | Trivia night                               | [Removed]   |
  |        | 8–10 PM · Pub                              |   Undo      |
  +--------+--------------------------------------------+-------------+
```

Split out of Social on 2026-11-18, at the user's request, as its own destination at the
end of the nav, the way YouTube's "You" and TikTok's favorites give saved things a home.
Section 10 has the rest.

## 2. The three decisions

Every event gets exactly one of three answers from the user. The answer is the signal the
recommender learns from, and it decides whether the event is among the user's plans
(Social). The words are the same on every surface (`format.js DECISION_LABELS`; renamed
2026-11-18 from I'm Going! RSVP, Maybe I'll Go and I'm interested).

| Button | Means | Frontend does | API calls |
|---|---|---|---|
| **I'll go** (state **Going**; **I'll go · RSVP ↗** when there is a sign-up page) | I'm going. Take me to sign up. | Opens `rsvp_url` in a new tab when there is one. Marks the event *going*, which puts it among the user's plans. Pressed again, it comes off them; the heart stays. | `POST /events/{id}/rsvp` `{status: "going"}` and `POST /events/{id}/interaction` `{action: "like"}`; again: `DELETE /events/{id}/rsvp` |
| **Maybe** | Save it so I don't forget. | Marks the event *interested* (among the plans; a friend never sees it). Pressed again (or the tile's Maybe badge), it comes off the plans; the heart stays. | `POST /events/{id}/rsvp` `{status: "interested"}` and `POST /events/{id}/interaction` `{action: "like"}`; again: `DELETE /events/{id}/rsvp` |
| **Not for me** | Hide it. Show me less like this. | Marks the event but keeps it on screen, dimmed with **Undo**, until the user leaves the page; from then on it is gone from the feed (and from the plans if it was there). Pressing it again, or Undo, takes it back and restores any Going, Maybe or heart it had. | `POST /events/{id}/interaction` `{action: "dislike"}`, plus `DELETE /events/{id}/rsvp` if it was saved. Undo: `{action: "like"}` if it was hearted, else `"skip"`, plus `POST /events/{id}/rsvp` with its old status |

In the panel, I'll go and Maybe sit on top; below them, one under the other, are the two
signals for the recommender, each with a short note: **♥ Interested** ("More like this in
your feed") and **Not for me** with the deck's ✕ (`icons.jsx NotForMeIcon`, one mark for
Not for me everywhere: the deck, the panel, the daily picks) ("Hide it and see fewer like it").

Beside the three, every event has **♥ Interested** (a heart on each tile and card, a
button in the panel): "show me more like this", with no commitment; it counts among the
user's plans but tells no friend. It sends `{action: "like"}`; pressing it again sends
`{action: "skip"}` to take it back. The card's `liked` field (true while the latest
interaction is a like) keeps the heart filled across reloads. On the deck ✕ and ♥ both
move on to the next card.

Every decision goes through `decisions.js` and is published on the event bus
(`eventBus.js`) once its calls succeed, so every list on screen or remembered (the deck,
Catalog, Social's plans, Chat's cards, the daily picks) shows it at once.

Notes:

- The interaction row is the recommender's signal; the RSVP row is the user's plan.
  Sending both keeps the two tables independent.
- `skip` is sent only to take back the heart (or to undo a Not for me that had no heart).
  Scrolling past an event is not an interaction; it is an implicit signal (`signals.js`).
- The feed's order is the backend's job (Pecking Order, `GET /feed`). Discover keeps it;
  Catalog sorts the same feed by date, or by match tier and score for For you. Social's
  plans come soonest first from the backend.

## 3. Field list

Everything the screens show, and where it comes from. "EventCard" is the object `GET /feed`
returns (see `contracts/openapi.yaml`). "Schema" is `contracts/event.schema.json`, what the
extractor produces.

| # | On screen | Data | Status |
|---|---|---|---|
| 1 | Thumbnail | `EventCard.image_url` | Have. Placeholder when null or broken. |
| 2 | Headline | `title` | Have. |
| 3 | Organizer | `source_id` | Have: the source's `label` from `contracts/fixtures/targets.json` (`format.js sourceLabel`, "Harvard Career Services"). No `organizer` field is planned. |
| 4 | Time | `start_time`, `end_time` | Have. Written one way everywhere (`format.js compactTimeRange`, `clockTime`): "7:30–9 PM", "9 AM–2 PM", "19:30–21:00" on a 24-hour locale; short dates "Fri Nov 20", with the year only when it is not this year. An end at or before the start shows the start only; 00:00–23:59 is All day. |
| 5 | Place | `location_name`, `location_address`, `location_lat`/`lng` | Have. |
| 6 | Link to the original page | `source_url` | Have. |
| 7 | Link to RSVP | `rsvp_url` | Have. Null means walk-ins welcome. |
| 8 | Description | `description` | Have. |
| 9 | Who should come | nothing | Not planned (the audience tags say it). Section hidden when null. |
| 10 | Add to calendar | built on the client from title, time, place | Nothing to add. Google and Outlook links, and an .ics file for Apple Calendar and the rest. |
| 11 | Why I should come | `reasons` on the ranked feed; an assistant pick's `why` | The deck's footnote and why box, and the pick's sentence in Chat and the daily picks. `why_for_you` is not planned; the panel's section stays hidden. |
| 12 | Friends going | `friends_going` (accepted friends with a Going RSVP; a Maybe stays private) | Have, on every endpoint that returns cards. Shown as avatars and "@maya going", "@maya and @sam going", "@maya and 2 friends going" (`FriendsGoing.jsx`, `format.js friendsGoingText`); the deck's friends reason says it the backend's way, "@maya is going". |
| 13 | Tags | `subcategories`, `general_tags` (taxonomy), else `tags` (the extractor's) | Have. |
| 14 | Category badge | `category` | Have: the taxonomy's label in the category's color. |
| 15 | Decision state | `rsvp_status` (`none, interested, going`), `liked` | Have. |

## 4. What the backend has to provide

Moved to [BACKEND_NEEDS.md](BACKEND_NEEDS.md): every backend change the frontend needs,
in priority order, with the contract edits. That file is the one to keep up to date.

## 5. What the UI shows but does not compute

- **Feed order.** Backend. The recommender ranks; the frontend renders in that order.
- **Why this card.** Backend: `reasons` on the ranked feed (Pecking Order, worded by the
  backend) and the assistant's `why` on each of its picks.
- **Friends going.** Backend: `friends_going` on every card, from accepted friends' Going RSVPs.
- **Add to calendar.** Client-side link, no backend. Not for 10/20.

## 6. Build order

Each step ends with something you can click on. Status as of 2026-10-12.

1. **Skeleton (done).** React Router, the top bar, four empty routes, one `styles.css` with the
   dark theme, and `src/api.js` with a mock switch. The mock reshapes
   `contracts/fixtures/events.json` into EventCards the same way the backend does.
2. **Sign in and register (done).** Token in localStorage, a wrapper that redirects signed-out
   users to `/login`, Sign out.
3. **Discover (done).** The tile component, the two-column grid, the image placeholder, the
   I'm Going shortcut.
4. **Event detail (done).** The panel, all sections from the wireframe, the three decisions
   working against the mock.
5. **My list (done).** Filter, badge, Remove, empty state.
6. **Static build (done).** Multi-stage Dockerfile (Node build, nginx serve, `try_files`
   fallback), `docker-compose.yml` update, `frontend/README.md`.
7. **Real mode (done).** Flip the mock off against Simon's backend, fix what breaks, open the PR.

## 7. Technical choices

- JavaScript, not TypeScript (team decision in CLAUDE.md).
- `react-router-dom` for routes. No state library; one React context holds the token.
- Plain CSS with custom properties (colors, spacing, the bars' heights), dark theme like
  Luma. `styles.css` holds the tokens, the base and the shared pieces; each newer area has
  its own `styles/<area>.css` with its own class prefix (`.tabbar-`, `.social-`, ...),
  imported by the area's component. No Tailwind, so there is nothing to learn beyond CSS.
- `VITE_API_BASE_URL` (already exists) and a new `VITE_USE_MOCK=true|false`.
- Production image serves the `dist/` folder from nginx. The API URL is baked in at build
  time, so compose passes it as a build arg.

## 8. Admin area (added 2026-10-18)

Five more routes under `/manage` (not `/admin`: the Ingress gives that prefix to the
backend API), under the same top bar, for accounts with the `admin` role (`GET /me`
reports it; the backend answers 403 to anyone else, so hiding the link is a courtesy).
Each one is a thin screen over a `/admin/*` endpoint in `contracts/openapi.yaml`.

| Route | Screen | What it does |
|---|---|---|
| `/manage` | Events | Every stored event, soonest first, with search, source, visibility, past and low-confidence filters in the URL query string, Prev/Next paging, moderation badges (hidden, duplicate, edited) and like / dislike / RSVP counts. |
| `/manage/events/:id` | Event | A form over the twelve overridable fields. Save sends the fields that differ from the scraped values as the whole override set (`PUT .../overrides`); Reset drops them (`DELETE`). Hide / Unhide and Duplicate of are `PATCH` calls. Read-only facts and links on the side. |
| `/manage/new` | Add event | The same form, empty, posting a `ManualEvent`. Lands on the new event's page. |
| `/manage/sources` | Sources | One row per `source_id`: counts and when it last delivered. |
| `/manage/users` | Users | Every account with a role select. Your own row is locked (the backend answers 409). |

A non-admin who opens `/manage` sees "You need an admin account" and a link back, not a
sign-in page: 401 means sign in again, 403 means not allowed.

## 9. Ask (added 2026-10-19)

Superseded on 2026-11-18 by Chat, the assistant at the same address (section 11). Kept for the history.

```
  Ask
  A question in your own words, answered from the upcoming events.

  +--------------------------------------------------------------+ [ Ask ]
  | Any machine learning talks next week?                        |
  +--------------------------------------------------------------+
  ( Any machine learning talks next week? ) ( Something social on Friday ... )

  +--------------------------------------------------------------+
  | You asked: any machine learning talks next week?             |
  | Two fit. The CS Colloquium on Tuesday in Maxwell Dworkin ...  |
  | Based on these 2 events:                                     |
  +--------------------------------------------------------------+
  +--------+  Tue, Oct 27 - 4:00 PM        +--------+  Thu, Oct 29 - 12:00 PM
  | thumb  |  CS Colloquium: ...           | thumb  |  Industry Talk: ...
  +--------+  academic   [ I'll Go! ]      +--------+  career   [ I'll Go! ]
```

One text box, Enter sends (Shift+Enter for a new line), three example questions until
the first answer. The answer card shows the question it answers, the model's text, and
how many events it relied on; those events are ordinary tiles, with the panel, so every
decision works from here. `POST /ask` returns `{answer, events}`; the backend retrieves
the nearest event chunks (pgvector) and the model answers from those only, citing ids,
so a card never appears under an answer that did not use it. Mock mode answers with a
keyword match over the fixtures. The route is `/chat` because the Ingress routes `/ask`
to the backend.

## 10. Navigation and Social (revamp, 2026-11-18)

**Five destinations.** Discover `/`, Catalog `/catalog`, Social `/social`, Chat `/chat`,
and last Saved `/saved` with a bookmark (`shell.js DESTINATIONS`). Saved was split out of
Social the same day, at the user's request: the user's own plans get a home of their own
at the end of the nav, as YouTube's "You" and TikTok's favorites do, and Social is about
friends. On wide screens they are tabs in the top bar, between the
logo and Settings, each with a small icon; the active tab's highlight is one element
(`nav-pill`) that slides from tab to tab. On phones (600px and under) they move to a tab
bar fixed to the bottom of the screen: five equal columns (70px each at 360px), icon over label, the highlight
a pill behind the active icon, 60px tall plus the home indicator's inset (`--tabbar-h`,
which every fixed or full-height element measures against). The top bar keeps the logo
and Settings. Only one of the two is ever rendered, so the highlight is unique. The tab
bar lives outside the top bar (whose blur would trap anything fixed inside it) and slides
away while a text field has focus, when the keyboard needs the room; `--tabbar-h` is 0
meanwhile, so a composer pinned above it sits on the keyboard.

**Settings** is one menu at the right end of the top bar, behind the user's avatar and a
small chevron (2026-12-12: the same button on every page and width, where it used to be
a gear that grew or lost a "Settings" label): the avatar and `@username` (the email in its
tooltip), Dark | Light, Profile & preferences, Notifications (`/profile#notifications`),
Admin (admins only) and Sign out. The recap is reached from Saved and "Retake the quiz"
from Profile, each in one place. The button is lit
while Profile or the admin pages are shown, since no tab is. The daily picks' pill docks
just left of it (section 11). Catalog's and Saved's titles stand alone, with no subtitle under
them (Social keeps "See where your friends are going."), and Chat's title sits on the
same left edge as the others.

**Back to top** is a crimson pill on wide screens, placed so it never rests on a tile's
buttons: from 1320px it sits in the right margin, clear of every tile, whenever the page
is scrolled down; beside Catalog's panel it is centred over the list, which is one column
then, so it covers the middle of a tile and never its right-hand buttons; anywhere else
(601 to 1319px) it is centred and shows only while the user scrolls back up. On phones it
is a round 44px button at the bottom right above the tab bar, its words for screen readers
only, and it too shows only while the user scrolls back up: scrolling down to read, it
would sit on the content under the thumb. While Profile's save bar is up it is hidden.

**Touch sizes.** Touch screens get 44px tap areas on every small control (chips, buttons,
segments, the map's pins and popup ×, text links that act as buttons, the deck's why
line, Chat's plan chips), most as an invisible ring around a smaller drawing. Tablets with a coarse pointer (601px and up) get
larger controls: top-bar tabs, Settings and search 44px, chips and small buttons 40px,
small segments 36px.

**The request badge.** The Social tab carries how many friend requests wait on the user
(`GET /me` `incoming_requests`; crimson, "9+" past nine), refreshed by Social after
every friends action and when the user comes back to the browser tab after a while.

**Titles and scroll.** The browser tab says where the user is ("Catalog · Yardbird",
"Map · Yardbird"). Each destination keeps its own scroll position: a tab opens at the
top, or where it was left on Back, and filters or the panel within a page never move it.

**Social** (`pages/Social.jsx`, `social.js`). A title, then **Friends' plans | Friends**
(`?tab=friends`; the Friends segment carries the badge).

- **Friends' plans**: the upcoming events a friend is going to (`GET /friends/plans`), by
  day (Happening now, Today, Tomorrow, then dates). A row: a date block in the event's
  category colors, the title, the time and place, the friends going, and the user's own
  state pill when they saved it too. A tap opens the panel over the page. A decision made
  anywhere (the deck, Chat, the panel) shows at once (the event bus). A friend's plan the
  user says Not for me to keeps its row, pill and Undo for the visit, and the next load
  leaves it out (`GET /friends/plans` skips events the user turned down). Rows send
  impressions and dwell as the `list` surface. A friend request waiting on the user shows
  as a note above the plans ("@cleo wants to be friends." with Review). With
  `?friend=<username>` (a friend's "N plans" on Friends) the plans are that friend's,
  under a removable "@ben" chip with its own empty state. Empty: "See where your friends
  are going" (or "No plans from your friends yet") with **Add friends** and **Your saved
  events**, since the user's own plans are on Saved. `?who=mine` (the old Mine filter)
  goes to Saved.
- **Friends**: first the user's own username row with **Copy invite** ("Add me on
  Yardbird: @russ, <site>/register": the share sheet on a phone, the clipboard
  elsewhere), where people are found; then a search box that searches as the user types (a quarter second after the
  last key; results replace the lists while it holds a query), the privacy line
  "Friends see events you're going to. Maybe stays private.", the requests waiting on
  the user (Accept, Decline), the friends with how many plans each has, and the sent
  requests folded under **Sent requests (n)**. Removing a friend is behind the row's
  menu and a confirmation. Errors are worded for people ("You already asked them.",
  "There's no one called @x anymore."), never the backend's text.

**Saved** (`pages/Saved.jsx`, `saved.js`, `styles/saved.css`). The user's own plans:
the upcoming events they said I'll go, Maybe or ♥ Interested to (`GET /me/plans`).

- **Next up**, over All and Going: the soonest event they are going to that has not
  passed (one under way counts; a multi-day event already running does not), with how
  soon ("Starts in 2 hours", "In 3 days", or the under-way cue in green), the art, the day
  and time, the place and the friends going. The card opens the panel.
- **All · Going · Maybe · Interested** (Segmented, each with its count; `?show=going |
  maybe | interested`). On phones the filter spans the screen with each count under its
  word. A brand-new account sees no filter, only the empty state.
- The list by day (the day groups and each row's line are Social's): the event's art
  (`Thumbnail`), the title, the time (or "Started 25 min ago · until 8 PM"), the place,
  the friends going, and the user's state as a pill with a chevron. The pill opens a
  menu: **I'll go** (with "· RSVP ↗" when the event has a sign-up page, which it opens),
  **Maybe**, **Interested** (the heart alone), and **Remove from Saved**, which drops the
  RSVP and the heart without telling the recommender Not for me (a skip). A removed row
  stays, faded, with **Undo** (I'll go again without reopening the sign-up page), and a
  row switched to another kind stays under the filter it was in: rows settle when the
  filter changes or the page is shown again, as a reload would have them. Not for me from
  the panel shows the same way, with its own Undo.
- A tap opens the panel over the page (`?event=`). Rows send impressions and dwell as
  the `list` surface (Next up sends none, being the same event twice). A decision made
  anywhere shows at once, and something saved over the page (the daily picks) joins the
  list (the event bus).
- Loading: a skeleton the size of the rows. A failed load: "We couldn't load your saved
  events." in plain words with Try again. Empty: per filter ("Nothing saved yet: tap ♥
  or I'll go on an event in Discover, Catalog or Chat", with the three a tap away; "No
  hearted events", "Nothing on Maybe", "You're not going to anything yet", each with
  **Show all saved**).

## 11. Chat, the daily picks and Profile (revamp, 2026-11-18)

```
  Chat                                          [ Today's picks ]  [ New chat ]

                                  ( Anything with free food this weekend? )
  (bird)  Two fit: a pizza study break on Saturday and a Sunday brunch talk.
          [ This weekend x ] [ Food provided x ]  ~Evening~
          Nothing in the evening, so I looked at other times of day.
          +-------------------------+  +-----------------------+
          | art                     |  | art                   |
          | Social                  |  | Academic              |
          | Pizza study break       |  | Brunch & the brain    |
          | Sat Nov 21 · 2 PM       |  | Sun Nov 22 · 11 AM    |
          | For you & your question |  | For you               |
          | One sentence why.       |  | One sentence why.     |
          | [♥] [ I'll go ] [i]     |  | [♥] [ I'll go ] [i]   |
          +-------------------------+  +-----------------------+
          > More for you (4)    > More matching your question (3)
          ( Anything tonight? ) ( Only free events )
  [ Ask about events on campus…                                      ] [ Send ]
```

**Chat** (`pages/Chat.jsx`, `components/chat/`, `chat.js`) is full height: the transcript
scrolls and the composer stays at the bottom (on phones it rides the keyboard, since the
tab bar steps aside while typing). Empty, it greets the user with five suggestions and the
line "Answers use your Yardbird taste profile." Each answer: the intro; the plan it
searched with as chips (removing one asks again without it, `replan: false`, as a new
block headed "Without “This weekend”"; two or more subcategories, or three or more tags,
fold into one chip, "Lecture + 4 more", with every name in its tooltip, removed together;
a search of friends' plans reads "Friends going" or one "@maya's plans" chip per friend
named, a popularity search "Popular"); what the search had to drop, struck through, only
where a pick breaks it, with the backend's line under the chips (`AskResult.note`: how
many fit what was asked and what the search did instead; none when nothing fits and the
answer says so); the picks laid out by how many (one hero with its art; two to six as a
list of rows, one under the other, on every width: a date tile in the category's colors,
then a small line with the category in its color and where the pick came from, the
title, one plain line "Sat Dec 19 · 12 PM · Union Plaza" with no clock or pin icons, the
friends going and the why, and I'll go with a round heart at the row's end, under the
words on phones; the whole row opens the details, 2026-12-12), each with its provenance (For you,
Matches your question, For you & your question, From your last answer; "Coming up" in
place of For you when the student asked to leave their taste out, "Popular" on a
popularity search for an event at least two people are going to; each with a tooltip;
`chat.viaChip`) and its why; the rest of each channel under "More for you" ("More coming
up", "More popular events") and "More matching your question" ("Closest we found" when
nothing fits), four cards each and then "Show N more"; follow-up chips on the latest
answer. Under a category chip a card whose own category is another names the one it
matched first ("Academic · Career", `cardCategories`), and an event already under way
reads "Started 25 min ago · until 8:30 PM" in place of its start. An answer only about
events the last one showed ("is the first one free?") lists them as compact rows, the
place on its own line under the time, the sentence on two lines with the heart and
Details, not as full cards again. A new answer scrolls to its
question, with the answer under it. Without a model the answer says "AI
is offline — closest matches by keywords and your taste"; a 429 says "You're asking
quickly — try again in a minute." Cards send no implicit signals and open the panel as a
sheet.

**Today's picks** (`components/DailyPicks.jsx`, `PromoCard.jsx`, `picks.js`): up to three
of the assistant's picks a day, one at a time, in a dialog (full screen on phones): art,
"✦ Picked for you today" (or "Popular this week" for the model-free fallback or a user
with nothing to go on), the pager ("1 of 3", then ‹, a dot per pick and **Next ›**: labelled
buttons, disabled at the first and last pick, focus staying on them so Next can be pressed
again; ← → and a sideways swipe move the same way and stop at the ends too; the faint dots
alone read as decoration, so nobody found the second pick without answering the first),
the date and how soon, the title (a tap opens Details
in place: the description, organizer, place, event page, "Open in Catalog"), friends or
headcount, the why, then **I'll go**, **♥ Interested** and **Not for me** ("Hidden",
with Undo for 5 s; I'll go is solid crimson here, the one primary action). Each answer
moves to the next; after the last, a done card lists what was answered (each pick's art,
title and state, and "See your plans →" when something went into them) and offers "Get
more picks" (three times a day; no number promised, since a fresh set may hold one or
two) and "Ask for more in Chat". Reopened after every pick was answered it reads "You're
all caught up", still with Get more picks; a refresh that finds nothing reads "That's
everything for now". On wide screens the dialog keeps one height for every pick, the
loading card and the done card (up to 700px), titles clamp at three lines until Details
opens, and the answers sit in a sticky dock, so the controls never move; on phones the
done card's art takes about a third of the screen. It opens by itself at most once a
day, only at a calm moment: on Discover, Catalog or Social, the picks in hand within 8 s
of the page view (`picks.CALM_WINDOW_MS`; a new account's picks take the model a few
seconds), nothing touched since, no dialog or event open, no text field focused; then it
waits up to 1.2 s for the first photo (`ART_WAIT_MS`), which started loading with the
picks (`preloadArt`). The visit that first finishes the quiz never gets it by itself, only
the pill: a new user sees the deck first (`picks.markFirstVisit`).
Otherwise a pill offers it, docked in the top bar left of Settings at every width:
"✦ Today's picks" from 960px (the bar's full width), the mark and count at 601 to 959px,
"Picks" on phones; while it is there Settings shows only its gear, so the five tabs keep
their room at every width; never on Chat, whose header has its own button.
Closing the dialog with picks unanswered leaves the pill. Every pick shows its date as a
poster ("THU · NOV / 19 / 9 AM–2 PM") over the art at once, so the dialog never opens on
a blank band; a photo fades in over it once loaded, whole (never cropped) over a blurred
copy of itself. The arrows and, on touch screens, a sideways swipe move between picks;
vertical scrolling and pinch-zoom still work.

**Profile** (`pages/Profile.jsx`): "What Yardbird's assistant knows about you" ("Chat and
your daily picks start from this. It comes from your picks and what you do here, never
from anything you type."; the written profile from `GET /me/taste`, line by line, worded
to the user: "You are", "You're into", "You want less of", "Your activity",
`profile.personaLinesForYou`; the exact text the assistant reads one tap away under "The
exact text the assistant reads"), "What shapes your feed" (likes and passes as bars at
the size a score counts them, with one to three dots and where each comes from: "From
your profile", "From what you did", "From campus"; `components/TasteSummary.jsx`),
"Popular on campus", then "Your preferences" (the
questionnaire's pickers, all on one page, with a sticky Save bar while anything changed
and a guard against leaving unsaved; each kind shows its More of or Less of list behind
a switch that counts both sides, on every screen since 2026-12-12), the notifications,
the username, and "Retake the quiz". Since 2026-12-12 the page shows one section at a
time from a short menu beside it (a scrolling row above it on phones): Your taste,
Preferences, Notifications, Account, named in the hash (`#preferences`,
`#notifications`, `#account`) so the email's link and Settings open the right one; the
others stay mounted, hidden, so unsaved edits survive a switch, and Preferences carries a
dot while they are unsaved. On Your taste the preferences and the account appear once the
taste area has loaded or failed, or after 1.5 s; opened by their own hash, at once. The
questionnaire (`/welcome`, `pages/Onboarding.jsx`) is two short screens of taps, nothing
to type: what you're into (six category cards, and "I'm a…"), then when and how you like
to go (2026-12-08: students found the four-step version, with subcategories, Less of and
schools, too long). Those finer choices are `/profile`'s, where every kind has a More of
and a Less of list of plain chips (`components/ProfileForm.jsx`); a chip on in one shows
disabled in the other ("In your More of list"). On a first run every step has a Skip, and Skip never fails; a
retake (from Profile) has Cancel instead, which saves nothing, and its Finish
reads "Save my answers". The draft (picks and step) survives a reload (sessionStorage,
per account and run); a last step with nothing picked says "Nothing picked yet: your feed
will start with what's popular on campus." and its button reads "See what's popular"
("Save with no picks" on a retake). The organizer pickers on `/profile` leave out the
Gazette, which lists other schools' events and is not a taste.
