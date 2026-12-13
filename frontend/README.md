# frontend/

**At a glance**

| | |
|---|---|
| **What it is** | The React website (Vite, JavaScript, plain CSS): Discover, Catalog with a map, Social, Chat, Saved, the quiz, Profile, admin |
| **Run it** | `docker compose up --build` → http://localhost:5173 · alone: `npm install && npm run dev` · no backend: `VITE_USE_MOCK=true npm run dev` |
| **Code** | `src/pages/` (one file per destination), `src/components/`, `src/*.js` (display rules as plain functions), `src/api.js` (every backend call), `src/mock.js` |
| **Configuration** | [`.env.example`](.env.example): `VITE_API_BASE_URL`, `VITE_USE_MOCK`, `VITE_MOCK_MODEL` |
| **Tests** | `npm test` (Vitest), `npm run coverage`, `npm run lint` (ESLint) · the whole stack: [`../e2e`](../e2e) |
| **Container** | [`Dockerfile`](Dockerfile): Vite build, served by nginx on :80 (:5173 outside) |

The Yardbird web app: five destinations behind a sign-in. **Discover** (`/`), a swipe deck
of upcoming events in Pecking Order's order; **Catalog** (`/catalog`), every upcoming
event as a list or a map, with filters; **Social** (`/social`), where the user's friends
are going, and the friends themselves; **Chat** (`/chat`), the assistant, which also
offers up to three picks a day in a pop-up over any page; **Saved** (`/saved`), the
user's own plans. Every event opens in one panel
with the same decisions (I'll go, Maybe, ♥ Interested, Not for me). React + Vite,
JavaScript, plain CSS.

- [DESIGN.md](DESIGN.md): the screens, the three decisions, and why it is built this way.
- [BACKEND_NEEDS.md](BACKEND_NEEDS.md): everything the backend has to provide, in priority order.

## See it

From the repo root, with only Docker installed:

```bash
docker compose up --build
```

Open http://localhost:5173 and create an account with any email, a username and a
password of at least 8 characters. Everything you do is stored by the backend. `Ctrl+C` stops it.

Without the backend, the frontend can run on its built-in mock (`src/mock.js`). Every
button still works and saves are kept in your browser. The fixture events are moved
forward to look upcoming, and two demo people (maya, a friend with plans, and theo, a
waiting request) give Social something to show:

```bash
VITE_USE_MOCK=true docker compose up --build --no-deps frontend
```

## Develop

```bash
cd frontend
cp .env.example .env        # VITE_USE_MOCK=true: no backend needed
npm install
npm run dev                 # http://localhost:5173, reloads on every save
npm test                    # Vitest
```

**The production image alone:**

```bash
docker build -f frontend/Dockerfile -t yardbird-frontend .      # from the repo root
docker run --rm -p 8080:80 yardbird-frontend                     # http://localhost:8080
```

## Configuration

| Variable | Meaning | Default |
|---|---|---|
| `VITE_API_BASE_URL` | Where the browser sends API calls. Host-visible, not a Docker service name. | `http://localhost:8000` |
| `VITE_USE_MOCK` | `true` answers every API call from `src/mock.js`. `false` calls the backend. | `false` in compose. `true` in `.env.example`, so `npm run dev` works without a backend |
| `VITE_MOCK_MODEL` | Mock mode only. `off` answers as if llm-service had no model: Chat's `no_model` answers, the daily picks' fallback. In a running demo, localStorage `yardbird.mockModel` = `off` does the same. Not a compose build arg. | unset |

Vite bakes these into the bundle at **build** time. In Docker they are build args
(see `docker-compose.yml`), so changing one means rebuilding the image, not restarting it.

## The backend

Everything the app shows comes from the backend. Every backend call lives in
`src/api.js`, one function per endpoint, matching `contracts/openapi.yaml`. The mock in
`src/mock.js` answers the same calls when `VITE_USE_MOCK=true`, so switching is one flag
and no code change. [BACKEND_NEEDS.md](BACKEND_NEEDS.md) tracks what the frontend has
asked of the backend and what is still open.

To develop against the real backend with hot reload, run the backend in compose and the
dev server with the mock off:

```bash
docker compose up -d --build postgres backend extractor
cd frontend && VITE_USE_MOCK=false npm run dev
```

## Admin area

Accounts with the `admin` role get an **Admin** item in the Settings menu (the avatar at the
right end of the top bar) and the pages under `/manage`. The frontend learns the role from `GET /me` after sign-in (and once more on
every reload); the backend checks it on every `/admin/*` call regardless and answers 403
to anyone else, so a signed-in user who types `/manage` sees "You need an admin account",
not the sign-in page.

The pages live under `/manage` rather than `/admin` because behind the single-origin
Kubernetes Ingress (`k8s/60-ingress.yaml`) the `/admin` prefix is routed to the backend's
API, so a page URL starting with `/admin` would never reach the app on a reload. The API
calls in `src/api.js` still go to `/admin/*`.

**How to become an admin**

- Real backend: put the address in `ADMIN_EMAILS` (comma-separated) before that account
  registers or next logs in, for example `ADMIN_EMAILS=you@college.edu docker compose up -d backend`.
  Once one admin exists, they can promote others on `/manage/users`.
- Mock (`VITE_USE_MOCK=true`): any account whose email starts with `admin`, such as
  `admin@college.edu`. Roles changed on `/manage/users` stick, in localStorage.

**What the pages do**

| Page | Does |
|---|---|
| `/manage` | Every stored event, soonest first, upcoming by default. Search, source, visibility, "include past" and "low confidence only" filters, kept in the URL. Badges for hidden, duplicate and edited events; like, dislike and RSVP counts. |
| `/manage/events/<id>` | Edit the twelve overridable fields. **Save** sends the fields that differ from the scraped values as the event's whole override set (`PUT /admin/events/{id}/overrides`), so typing a field back to its scraped value removes that override; edited fields show "Was: ...". **Reset to scraped** deletes every override. **Hide / Unhide** and **Duplicate of** are `PATCH` calls. Times are edited in your time zone. |
| `/manage/new` | Add an event by hand (`POST /admin/events`). Title, start and the event page URL are required. It is stored under the source `manual`, so no scraping run can touch it. |
| `/manage/sources` | One row per source: counts, last extraction time, average confidence. |
| `/manage/users` | Every account with a role select. Your own row is locked; the backend refuses an admin demoting themselves (409). |

In mock mode the same rules apply to the fixture events: hiding one or marking it a
duplicate takes it out of Discover, an override changes its tile, and an event added by
hand appears in the feed.

## Navigation

The five destinations (Discover, Catalog, Social, Chat, and last Saved with a bookmark,
where YouTube keeps "You" and TikTok its favorites) are tabs in the top bar on wide
screens and a tab bar at the bottom of the screen on phones (600px and under), where the top bar keeps the logo and Settings
(`components/Layout.jsx`, `src/shell.js`, `src/styles/shell.css`). The tab bar is
`--tabbar-h` tall (60px plus the home indicator's inset, 0 on wide screens), which every
fixed or full-height element measures against, and it slides away while a text field has
focus. The Social tab shows how many friend requests are waiting (`GET /me`
`incoming_requests`).

Settings holds the account (`@username`, the email in its tooltip), Dark | Light,
Profile, Retake the quiz (back to the page it was opened on), Admin for admins, and Sign
out; the daily picks' pill docks just left of it. Each page names the browser tab
("Catalog · Yardbird") and keeps its own scroll position. Back to top is a crimson pill on
wide screens: in the right margin from 1320px, centred over the one-column list beside
Catalog's panel, and at 601 to 1319px shown only while the user scrolls back up; on
phones a round button above the tab bar, also only while scrolling up. It hides while
Profile's save bar is up.

Some things look the same on every page. I'll go has one style (`styles.css .btn-go`:
crimson outline, solid with a check when Going; `.btn-go-lead`, solid while undecided,
for the daily pop-up's one primary action), and Maybe, when on, is amber (`.btn-maybe`).
An event already under way says so (`format.js underWay`: "Just started", "Started 25
min ago · until 8:30 PM", "Happening now"): in place of the date on tiles and Chat cards,
under the date in the panel, as a chip beside the date on the deck. A span of short
daily sessions (a run of gallery talks) is a Recurring series with "more dates until …",
not Multi-day (`eventSpan` `series`, `isRecurring`). Avatars show the username's initials
(`userInitials`). A refresh that fails over a remembered list shows "Couldn't refresh ·
Retry" (`useEventList` `refreshFailed`, `components/RefreshNotice.jsx`). Times are written one way by `format.js`
(`compactTimeRange`, `clockTime`: "7:30–9 PM", "19:30–21:00" on a 24-hour locale; short
dates "Fri Nov 20", the year only when it is not this year; a listing whose end is at or
before its start shows the start only, and 00:00–23:59 is All day), usernames carry their
@ ("@maya going"), the taxonomy's Virtual reads Online, and Not for me is the deck's ✕
(`icons.jsx NotForMeIcon`). An event's picture is one component everywhere
(`components/EventArt.jsx`, `art.js`): its photo whole over a blurred copy, or a poster
in its category's colors, pattern and icon, with its date and source where there is room.

Pages never share a first path segment with a backend route: the Kubernetes Ingress sends
`/auth /feed /events /me /admin /tags /health /signals /ask /friends /users` to the
backend, so a page there would get the API on a reload. Hence `/chat` (not `/ask`),
`/social` (not `/friends`) and `/manage` (not `/admin`); `/saved` is no backend prefix.
Old addresses forward with their query and hash: `/map` to `/catalog?view=map`,
`/multi-day` to `/catalog`, `/mine` and `/social?who=mine` (Social's old Mine filter) to
`/saved`, `/people` to `/social?tab=friends`, `/recommendations` and `/scout` to
`/?picks=1` (the daily picks), `/discover` and `/flit` to `/`.

## Discover

`/` is the deck (`pages/Discover.jsx`): one card at a time in Pecking Order's order, ✕
and ♥ in the middle (button, swipe or arrow key), details and the next card in the
corners, the first reason as a footnote under the tags and "Why this is recommended" a
tap away. It hides cards already decided anywhere. After decisions it asks for the feed
again and reorders only the cards past the one in view and the one sliding in
(`retune.js`): after a 2 s pause or, through a steady run, every 3 decisions or 5 s
(`retuneClock`). A failed background refresh shows the Retry notice in the toast band.

## Social

`/social` has two halves, switched with `?tab=friends`. **Friends' plans**: the upcoming
events a friend is going to (`GET /friends/plans`), by day, each with the friends going
and, when the user saved it too, their own state as a pill; a row opens the event panel
over the page; a waiting friend request shows as a note with Review. The user's own plans
are on Saved. **Friends**: the user's own username with **Copy invite** ("Add me on Yardbird: @you,
<site>/register"), search by username as you type, the requests waiting on the user,
their friends (each friend's "N plans" opens Friends' plans narrowed to them, `?friend=`;
Remove is behind a menu and a confirmation) and the requests they sent. In mock mode a friend, maya, is going to two events, and
theo's request is waiting.

## Saved

`/saved` (`pages/Saved.jsx`, `src/saved.js`, `styles/saved.css`) is the user's own plans:
the upcoming events they said I'll go, Maybe or ♥ Interested to (`GET /me/plans`), by day
(Today, Tomorrow, then dates). **All · Going · Maybe · Interested**, each with its count,
narrows it (`?show=going|maybe|interested`); over All and Going a **Next up** card holds
the soonest event they are going to that has not passed, with how soon ("Starts in 2
hours", or the under-way cue). A row has the event's art, its time (or "Started 25 min
ago · until 8 PM"), its place and the friends going; its state pill opens a menu to switch
to I'll go, Maybe or the heart alone, or **Remove from Saved** (the RSVP and the heart go,
with no Not for me), which leaves the row faded with **Undo**. Rows keep their place while
the user is on the page and settle when the filter changes or the page is shown again. A
row opens the event panel over the page (`?event=`), reports implicit signals as the
`list` surface, and follows decisions made anywhere (the event bus). Empty, it says how to
save things, with Discover, Catalog and Chat a tap away.

## Recap

`/recap` (`pages/Recap.jsx`, `src/recap.js`, `components/recap/`, `styles/recap.css`) is the
user's month on Yardbird, the way a music app does a year in review (`GET /me/recap`).
"Went" is an I'll go on an event that has started: Yardbird has no check-in. It opens on
the last finished month; the picker (`?period=2026-11`, or `2026` for the year) offers every
month since the user joined, then the years. **Play your story** (or `?play=1`) runs it as
a story (`RecapStory.jsx`, on Modal's fullscreen-mobile variant: a 9:16 card on wide
screens, the whole screen on phones), up to eleven slides with progress bars: the cover,
the count with the percentile, from screen to calendar (seen, hearted, went), the map, the
topics, the clock and the week, the calendar, friends, the bird, the badges, and "Beat
November in December" with three picks from the feed. A tap on the right two thirds goes
on, on the left third back; holding pauses; ←, → and Space work too. The map
(`JourneyMap.jsx`, Leaflet) flies the path from event to event in the order they happened:
each hop a curved line drawn with the Web Animations API, each pin popping up as the line
reaches it. The report below lays out the same things as cards: the numbers, the map (with
Replay), topics, the 24-hour clock and the weekdays, the month's calendar heatmap (or the
year's grid), the bird, friends, the funnel, the badges with their progress rings, every
event, and next month's goal bar. The charts (`RecapCharts.jsx`) are SVG with a table for
screen readers, and one emphasis color (`--recap-mark`) marks the thing to look at. The
story and the report's top card are dark in both themes. For a week after a month ends,
until it is opened, Saved shows "Your November recap is ready" (`recap.recapIsNew`);
Settings always has "Your recap".

## Catalog

`/catalog` lists every upcoming event by day (Date, the default) or by match (For you:
one section per tier, Top picks, then Good matches, then the rest, by score); `?view=map` shows the same
filtered events on a map (`pages/Catalog.jsx`, `components/catalog/`). The filters are
built on the taxonomy and applied in the browser over the loaded feed (`filters.js`), kept
in the URL with every default left out (`useFilters.js`, one update per change): `q` (each
word must start a word of the event), `when` (`2weeks` by default; `today`, `tomorrow`,
`weekend`, `week`, `month`, `any`, or one day `YYYY-MM-DD`), `types`, `time`, `format`,
`access`, `perks`, `audience`, `src`, `match` (`good` or `top`, once the feed carries
tiers), `saved=1`, `sort=match`, `view=map`; OR within a group, AND across. The Filters
sheet edits a draft whose counts apply every other group, and Reset puts the defaults back:
on wide screens "↺ Reset filters" sits on the results line after the count, with List |
Map at the line's end; on phones Reset comes second in the chip row, after the date chip,
and the floating List / Map pill slides away while the list scrolls down. Every count
(the presets, the calendar's days, the sheet, the results line) counts an event on each
day any part of it is on (`filters.eventsPerDay`). While searching, For you puts
whole-word title matches first, then whole words elsewhere, then word starts
(`filters.searchRank`). On phones a tile's organizer and place each get their own line.
Multi-day events sit in a collapsed "Ongoing & multi-day" strip above the list. The map
zooms with the wheel or a pinch while the pointer is over it (`PlaceMap gestures="greedy"`),
opens on campus with the notes' side kept clear (`fitPadding`), and refits only when the
filters change; places within 30px share one pin with a count (44px on touch screens,
where each pin also answers taps on a 44px disc); its tiles are drawn a pixel oversize so
no seams show between zoom levels. Catalog's event panel is a column beside the list from
900px, which then becomes one column, and a sheet over the page below; its own small map
is a still picture (`PlaceMap` without `onPick`: no zoom, dragging or Tab stops). As a
sheet, here and on every other page, the panel pins I'll go, Maybe and the heart to its
bottom edge while its own decision buttons are out of view (`EventPanel` `quickBar`). A bare `/catalog` restores the
session's last query.

## Chat

`/chat` is the assistant (`pages/Chat.jsx`, `components/chat/`, `chat.js`). Each question
is one `POST /ask` with `{question, history, previous_plan, replan}`: the last three
exchanges, each answer with the `event_ids` it showed, so "the second one" resolves. An
answer shows the model's intro, the plan it searched with as removable chips (removing one
asks again with that plan minus the chip and `replan: false`, under "Without “…”"; the
plan's friends read "Friends going" or "@maya's plans", a popularity search "Popular"),
what the search had to drop as struck-through chips (only those a pick breaks; two or more
subcategories, or three or more tags, fold into one chip, "Lecture + 4 more") with the
backend's line under them (`AskResult.note`, "Only 2 in the evening, so I also looked at
other times of day."), the picks with their why and where they came from (For you, Matches
your question, For you & your question, From your last answer; "Coming up" instead of For
you when the student asked to leave their taste out, "Popular" on a popularity search;
each chip's tooltip says more; `chat.viaChip`), then "More for you" ("More coming up",
"More popular events") and "More matching your question" (four cards each, then "Show N
more"), and follow-ups. A card under a category chip that is not its own category names
the one it matched first ("Academic · Career", `cardCategories`). An answer only about the
events the last one showed ("is the first one free?") lists them as compact rows, the place
on its own line, not cards again. With no model behind llm-service the backend
answers `status: no_model`, never 503, and the page says "AI is offline — closest matches
by keywords and your taste". Chat cards send no implicit signals. The conversation is kept
in sessionStorage per account. In mock mode a keyword planner and a deterministic composer
("Mock answer: …") stand in for the model.

## Today's picks

Once a New York day the assistant picks up to three events (`GET`/`POST /me/picks`), and
`components/DailyPicks.jsx` (mounted in Layout; its rules in `picks.js`) shows them one at
a time over the page (`PromoCard.jsx`): I'll go, ♥ Interested, Not for me (Undo for five
seconds), Details in place, a sideways swipe between picks on touch screens, then a done
card listing what was answered ("See your plans" when something went into them) with "Get
more picks" (no promised number: a refresh may bring one or two); "You're all caught up"
when every pick was answered, "That's everything for now" when a refresh finds nothing. A
pick's date poster shows at once, and its photo, preloaded with the picks (`preloadArt`),
fades in whole over a blurred copy of itself; on wide screens the dialog keeps one height, so
nothing moves between picks or when Details opens. It opens by itself only at a calm
moment: on Discover, Catalog or Social, with the picks in hand within 8 s of the page view
(`picks.CALM_WINDOW_MS`: a new account's picks take the model a few seconds), before the
user touched anything, with no dialog or event open and no text field focused, and then
waits up to 1.2 s for the first photo (`ART_WAIT_MS`); never in the visit that first
finished the quiz, which gets the pill (`picks.markFirstVisit`).
Otherwise a "✦ Today's picks" pill offers it, docked in the top bar left of Settings at
every width (Layout's slot): "Today's picks" from 960px, the mark and count at 601 to
959px, "Picks" on phones, and Settings only its gear beside it, so no tab is cut off;
not on Chat, whose header has its own button. Closing the
pop-up with picks unanswered leaves the pill until they are answered or it is waved away. `?picks=1` opens it
anywhere but `/welcome` and `/manage`. The server keeps that it was shown
(`POST /me/picks/seen`); this browser keeps, per account and day, that it was opened or
waved away. localStorage `yardbird.popup` = `off` stops it opening or offering itself
(`?picks=1` still works). Model-free picks and a new user's say "Popular this week".

## Profile and the questionnaire

A new account starts at `/welcome` (`pages/Onboarding.jsx`), two short steps of taps with
nothing to type: what you're into (six category cards, and "I'm a…"), then when and how you
like to go. The finer choices (specific kinds, Less of, schools) are on `/profile`, and a
retake keeps any the profile already holds. On `/profile` every kind
has a More of and a Less of list (`components/ProfileForm.jsx`; rules in `profile.js`,
whose `setPick` keeps a pick out of its `less_` twin), and a pick on in one shows disabled
in the other. Finish and Skip both `PUT /me/profile` (Skip saves what was picked so far);
a 422 drops the picks it names and retries once, and Skip lets the user through whatever
happens. The quiz keeps its draft in sessionStorage per account and run, so a reload
resumes it (`profile.loadQuizDraft`); a last step with nothing picked says the feed will
start with what's popular ("See what's popular", or "Save with no picks" on a retake).
The source pickers leave out the Gazette (`profile.AGGREGATOR_SOURCES`): it lists other
schools' events, and the ranking ignores a pick of it. `/profile` shows "What Yardbird's
assistant knows about you" (the written profile reworded to "you", `personaLinesForYou`,
with the exact text the model reads folded beneath), what shapes their feed (each taste
from the profile, "From what you did" or "From campus") and what is popular on campus
(`GET /me/taste`, `components/TasteSummary.jsx`), then the same pickers
with a sticky Save bar (on phones, each kind shows its More of or Less of list behind a
switch), the username, and "Retake the quiz" (`/welcome`, prefilled, with Cancel instead of
Skip and back to `/profile` on Finish). The pickers wait until the taste area has loaded,
or 1.5 s, so nothing shifts under the reader. The choices come from `contracts/taxonomy.json` and
`fixtures/targets.json`, never from `/tags`.

## Layout

```
src/
  main.jsx            entry: router + auth provider + the base stylesheet
  App.jsx             routes, redirects from old addresses, tab titles, scroll restoration
  shell.js            the five destinations and the shell's small rules (pure functions)
  api.js              every backend call; swaps in mock.js when VITE_USE_MOCK=true
  mock.js             the backend's stand-in, and a working reference for it
  errors.js           ApiError, the one error type pages handle
  auth.js             token, email, username, role and onboarding in localStorage
  AuthContext.jsx     session in React state; signIn / register / signOut; asks /me for the
                      role and the friend-request count
  decisions.js        I'll go, Maybe, the heart, Not for me, and their undos, each published
                      on the event bus
  eventBus.js         every decision, published to every list on screen or remembered
  format.js           names (sources, categories, tags), dates and spans (series), places,
                      calendar links, underWay, DECISION_LABELS (the decision words)
  social.js           Social's friends' plans, the day groups and row line Saved shares, and
                      the friends' wording (pure functions)
  saved.js            Saved's filter, counts, Next up, and the changes a row makes (pure
                      functions over decisions.js)
  filters.js          Catalog's filters and orders (pure functions)
  chat.js             Chat's rules: the request, plan chips, the dropped-constraints line,
                      the More rows, the conversation in sessionStorage (pure functions)
  recap.js            the recap's rules: the story's slides, its words, the clock, the
                      calendars, the flight path (pure functions over GET /me/recap)
  picks.js            the daily pop-up's rules: when it may open, what this browser
                      remembers (the day, the first visit), which picks are still open
  profile.js          the questionnaire's vocabulary, form rules and draft, the taste words,
                      the written profile worded to the user
  retune.js, art.js   the deck's re-ranking of the cards ahead and when to ask; the event
                      art's icons, colors and date (components/EventArt.jsx draws it)
  useEventList.js     a page's events, remembered between tabs and following the bus
                      (loadFeed() loads the shared 'feed' list), and a failed refresh
  useFilters.js       Catalog's filters in the URL, one update per change
  signals.js          implicit signals (impressions, dwell) batched to POST /signals
  theme.js, motion.js the theme in localStorage; view transitions
  styles.css          tokens (both themes, category colors, bar heights, the z-index
                      ladder) and shared primitives (buttons, chips, badges, state pills)
  styles/             one stylesheet per area with its own class prefix (shell, social,
                      saved, catalog, map, chat, promo, profile, discover, recap)
  *.test.js           Vitest
  components/         Layout (top bar, tab bar, Settings), Modal (center, sheet,
                      fullscreen-mobile), Segmented, Avatar, FriendsGoing, BrandMark,
                      EventPanel, EventTile, EventList, PlaceMap, Dropdown, BackToTop,
                      DailyPicks + PromoCard (the daily pop-up), ProfileForm, TasteSummary,
                      RefreshNotice, RequireAuth, RequireOnboarded, RequireAdmin, AdminNav, AuthForm, icons
  components/catalog/ Catalog's toolbar (FilterBar, WhenMenu, QuickChips, ActiveChips), the
                      filter sheet, the multi-day strip, the map view (CatalogMap, PlaceList)
  components/chat/    Chat's answer block, cards and composer
  components/recap/   the recap's story (RecapStory), charts (RecapCharts) and flight map
                      (JourneyMap)
  pages/              Login, Register, Onboarding, Discover, Catalog, Social, Chat, Saved,
                      Recap, Profile
  pages/admin/        Events, EventDetail, NewEvent, Sources, Users; eventFields.js (the form's rules)
Dockerfile            Node builds the bundle, nginx serves it
nginx.conf            fallback to index.html for app routes, caching headers
```

## Checks

```bash
npm test
VITE_USE_MOCK=false npm run build      # the real-mode bundle; plain `npm run build` reads .env
```
