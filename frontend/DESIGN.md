# Yardbird frontend design

Owner: Austin. Written 2026-10-12 for the 10/20 milestone. All seven steps of the build
order are done. Layout borrows from Luma
(screenshots in `frontend/inspiration/`, kept out of git).

This is the "sketches and field list" from the Pipeline doc. Sections 1 and 2 are the
screens. Section 3 maps every field on screen to where its data comes from. Section 4 is
the list of contract changes the design needs, which is the part Simon and Franco care
about. Section 6 is the build order.

## 1. Screens

Five routes plus a query parameter for the detail panel. Everything except sign in needs a token.

| Route | Screen | What it shows |
|---|---|---|
| `/login`, `/register` | Sign in | Centered card: email, password, one button, link to the other form. |
| `/` | Discover | Every upcoming event, in the order the backend returns it ("For you"), or with `?sort=date` grouped under a header per day, events still running from earlier days first under "Happening now". Two-column list of square thumbnails. |
| `/multi-day` | Multi-day | Exhibitions, festivals and conferences that run for days, which Discover does not show as tiles: "Happening now" (ending soonest first), then "Coming up". Same tiles and panel, and the same search, Type and Tags filters as Discover, counting multi-day events only. |
| `/chat` | Ask | A question in plain words. The answer, then the events it relied on as tiles (`POST /ask`, added 2026-10-19; section 9). |
| `/mine` | My list | Events the user marked **I'm Going** or **Maybe I'll Go**, soonest first. The same "By date" switch as Discover. |
| `/?event=<id>`, `/mine?event=<id>` | Event detail | Everything about one event plus the three decision buttons. On wide screens it slides in as a column to the right of the list, which stays visible and usable beside it; on phones (under 900px) it slides in over the list, full screen. The link is shareable and Back closes it. |

The going button reads **I'll Go!** until it is pressed, then **I'm Going!** (the status's name everywhere else). Every tile, on Discover and My list, marks an event on the user's list with an icon on the thumbnail's corner: a check on crimson for **I'm Going**, a star on amber for **Maybe I'll Go**, On the tile, **I'm Going** is a toggle to the right of the heart: outlined when off, solid crimson with a check when on, and pressing it again undoes it (the RSVP is removed; the heart is left alone). It keeps its width and place, so nothing shifts. A **Maybe I'll Go** status shows as a solid amber badge to the left of the heart; pressing it takes Maybe I'll Go back the same way. In the panel, I'm Going and Maybe I'll Go are both toggles: pressed again, each undoes itself. Setting I'm Going (tile or panel) sends a small burst of crimson and gold confetti from the button; Maybe I'll Go a smaller, softer amber one (`celebrate.js`; none with reduced motion). Every tile also has the **I'm interested** heart.

An event's place is a link wherever it shows (the tile's organizer line, the panel): a venue opens Google Maps, by its address when there is one, otherwise by its name near Harvard; an online event (tagged `virtual`, or a place that is a Zoom link) shows as **Online** and links to the event's page, where the join details are (`format.js eventPlace`).

Multi-day events are not tiles on Discover, where a months-long exhibition would sit at the top of every day. A **Multi-day** button above the list opens a short, scrollable menu of all of them, and in the By date view each day's header has one listing those running that day. Choosing one opens the panel; the menu links to the Multi-day page.

**Search** sits above the list on Discover: every word must appear somewhere in the event (title, description, place, organizer, category, tags), accents and case ignored. It is kept in the URL as `?q=`, narrows the tiles and the multi-day menus alike, and works with both orders, For you and By date. It filters the feed the browser already has, so no backend call is involved (`src/filters.js`).

**Jump to day** opens a month calendar beside the filters. Days with events show how many (after the current search and filters) in a small badge under the date and can be picked; the rest are dimmed, and today is outlined. Picking a day switches to By date, then glides to that day's header (or the next day with events) and flashes it.

**Type and tags are different words.** An event's *type* is its main kind, `category` in the API: Academic, Career, Social or Other (no category counts as Other). Its *tags* are the many finer labels from the extractor's vocabulary (ai, exhibition, free food). **Type** is a button beside the search: a short menu with one row per type and its count; each row offers **Only** (show just the types marked so, `?types=a,b`) and **Hide** (never show it, `?hide_types=`). Active types show as chips in their type's color, before the tag chips.

**Hiding.** Types and tags can be hidden as well as picked. The Tags menu starts with a **Show only | Hide** switch that decides what a pick does; hidden tags live in `?hide_tags=`. An event shows when it passes the search, has one of the Show only types and tags (when there are any), and has none of the hidden ones. A type or tag is never in both lists: picking one takes it out of the other. Hidden filters show as dashed, struck-through chips with an eye-off icon.

**Tags** is the button beside the search. Its menu offers **Quick picks** at the top (always **free food**, with its count) and two ways to pick: type, and matching tag names come up as you type (most common first; arrows and Enter work), or tap a recommended tag. Recommended tags come from the events the user marked I'm Going, Maybe I'll Go or I'm interested (I'm Going weighs most); until there are any, the most common tags in the feed show instead, as "Popular right now". Selected tags show as removable chips under the toolbar and live in the URL as `?tags=a,b`; an event shows when it has any of them. They combine with the search.

Every tile's date line includes the end: a time range, "All day", a date range for a multi-day event, or "Ongoing · until <date>" once it has started. Multi-day events carry a "Multi-day · 4 days" badge on the tile and the panel. Tiles show as many tags as fit on one line.

Movement: opening, switching and closing an event, the By date switch, page changes, search and tag results, and a tile leaving the list all animate with the browser's View Transitions API. Page titles and the toolbar never redraw within a page: they hold still or glide. Between tabs, the old title drifts up and fades while the new one rises in, and each page shows its last list at once (remembered for the session, `src/useEventList.js`) while the fresh one loads, so a tab switch never flashes "Loading…". The top bar's highlight slides between links. Menus ease in and out, chips and status icons pop in, and the heart pops when filled. The tiles glide to their new places rather than jumping (`src/motion.js`, "View transitions" in `styles.css`). Browsers without it get a plain CSS slide for the panel, and reduced-motion settings turn all of it off.

Every signed-in screen has the same top bar: logo, Discover, Multi-day, My list, the user's email, Sign out. Once a page is scrolled most of a screen down, a crimson pill rises in at the bottom center of the list (over the list, not the panel, when one is open) and glides the page back up: **Back to today** in the By date view, **Back to top** otherwise.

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

### Discover

```
  (Y) Yardbird        Discover    My list                 austin@...   Sign out
  ------------------------------------------------------------------------------
  Discover
  Upcoming events, ranked for you.

  +--------+  Wed, Oct 14 - 11:00 AM          +--------+  Thu, Oct 16 - 1:00 PM
  | thumb  |  Fall Career Fair: Tech & Eng    | thumb  |  Resume Clinic: Drop-In
  |  1:1   |  Career Center - Ballroom        |  1:1   |  Career Center - Room 210
  +--------+  career   [ I'm Going ]            +--------+  career   [ I'm Going ]

  +--------+  Fri, Oct 17 - 7:00 PM           +--------+  ...
  | thumb  |  Fall Formal
  |  1:1   |  Student Union - Great Hall
  +--------+  social   [ I'm Going ]
```

One tile per event: square thumbnail, date line, title, organizer and place, category
badge, and a **I'm Going** shortcut. Clicking anywhere else on the tile opens the detail
panel. The thumbnail falls back to a colored square with the event's initials when
`image_url` is null or the image fails to load (the fixtures point at example.edu).

### Event detail

```
  +------------------------------------------------------------+
  |  < back                         Copy link    Event page ^  |
  |                 +--------------------+                     |
  |                 |      thumbnail     |                     |
  |                 +--------------------+                     |
  |  Fall Career Fair: Tech & Engineering                      |
  |  Career Center >                                 organizer |
  |                                                            |
  |  [cal]  Wednesday, October 14                              |
  |         11:00 AM - 3:00 PM                                 |
  |  [pin]  Student Center Ballroom                            |
  |         45 Campus Way, Cambridge, MA                       |
  |  #career-fair  #engineering  #recruiting                   |
  |                                                            |
  |  +------------------------------------------------------+  |
  |  |  Your call                                           |  |
  |  |  [ I'm Going! RSVP ^ ]   [ Maybe I'll Go ]   [ Not for me ] |  |
  |  |  RSVP required (or: Walk-ins welcome)                |  |
  |  +------------------------------------------------------+  |
  |                                                            |
  |  Why you should come                      (LLM, post-MVP)  |
  |  "You liked two Career Center events last month..."        |
  |                                                            |
  |  About                                                     |
  |  Meet recruiters from 60+ companies hiring for ...         |
  |                                                            |
  |  Who should come                        (hidden if empty)  |
  |  Anyone looking for internships or full-time roles.        |
  |                                                            |
  |  Friends going                              (placeholder)  |
  |  No friends on Yardbird yet.                               |
  |                                                            |
  |  Add to calendar  [G Google] [O Outlook] [ Apple / iOS]  |
  +------------------------------------------------------------+
```

### My list

```
  My list
  Events you saved. Soonest first.

  +--------+  Wed, Oct 14 - 11:00 AM     GOING
  | thumb  |  Fall Career Fair: Tech & Eng
  +--------+  Career Center                  [ Remove ]

  +--------+  Fri, Oct 17 - 7:00 PM          MAYBE
  | thumb  |  Fall Formal
  +--------+  Student Union                  [ Remove ]
```

Same tile as Discover, with a Remove button. Empty state: "Nothing saved
yet. Mark something I'm Going or Maybe I'll Go on Discover."

## 2. The three decisions

Every event gets exactly one of three answers from the user. The answer is the signal the
recommender learns from, and it decides which list the event sits in.

| Button | Means | Frontend does | API calls |
|---|---|---|---|
| **I'm Going! RSVP** | I'm going. Take me to sign up. | Opens `rsvp_url` in a new tab when there is one. Marks the event *going* and puts it on My list. | `POST /events/{id}/rsvp` `{status: "going"}` and `POST /events/{id}/interaction` `{action: "like"}` |
| **Maybe I'll Go** | Save it so I don't forget. | Marks the event *interested* and puts it on My list. Pressed again (or the tile's Maybe I'll Go badge), it comes off My list; the heart stays. | `POST /events/{id}/rsvp` `{status: "interested"}` and `POST /events/{id}/interaction` `{action: "like"}` |
| **Not for me** | Hide it. Show me less like this. | Marks the event but keeps it on screen, dimmed with **Undo**, until the user leaves the page; from then on it is gone from Discover (and from My list if it was there). Pressing it again, or Undo, takes it back and restores any I'm Going, Maybe I'll Go or heart it had. | `POST /events/{id}/interaction` `{action: "dislike"}`, plus `DELETE /events/{id}/rsvp` if it was saved. Undo: `{action: "like"}` if it was hearted, else `"skip"`, plus `POST /events/{id}/rsvp` with its old status |

In the panel, I'm Going and Maybe I'll Go sit on top; below them, one under the other, are the two
signals for the recommender, each with a short note: **I'm interested** ("More like this in
your feed") and **Not for me** with a thumb-down ("Hide it and see fewer like it").

Beside the three, every event has **I'm interested** (a heart on each tile, a button in the
panel): "show me more like this", with no commitment and nothing saved to My list. It sends
`{action: "like"}`; pressing it again sends `{action: "skip"}` to take it back. The card's
`liked` field (true while the latest interaction is a like) keeps the heart filled across
reloads. The recommender's use of it comes later.

Notes:

- The interaction row is the recommender's signal; the RSVP row is the user's list. Sending
  both keeps Simon's two tables independent. The alternative is for the backend to derive a
  like from every RSVP. Either works; decide with Simon.
- `skip` is sent only to take back I'm interested. Scrolling past an event is not recorded.
- The order of Discover is the backend's job (`GET /feed` ranks by the user's preferences;
  MVP weights by liked sources). The frontend never sorts Discover. My list is sorted by
  `start_time` on the client.

## 3. Field list

Everything the screens show, and where it comes from. "EventCard" is the object `GET /feed`
returns (see `contracts/openapi.yaml`). "Schema" is `contracts/event.schema.json`, what the
extractor produces.

| # | On screen | Data | Status |
|---|---|---|---|
| 1 | Thumbnail | `EventCard.image_url` | Have. Placeholder when null or broken. |
| 2 | Headline | `title` | Have. |
| 3 | Organizer | nothing | **Add** `organizer` (string, nullable) to the schema and EventCard. Until then show `source_id` prettified ("Career Center"). |
| 4 | Time | `start_time`, `end_time` | Have. |
| 5 | Place | `location_name`; address is in the schema but not EventCard | **Add** `location_address` to EventCard. |
| 6 | Link to the original page | `source_url` is in the schema but not EventCard | **Add** `source_url` to EventCard. |
| 7 | Link to RSVP | `rsvp_url` | Have. Null means walk-ins welcome. |
| 8 | Description | `description` | Have. |
| 9 | Who should come | nothing | **Add** `audience` (string, nullable) to the schema and EventCard. The extractor's LLM fills it when the page says. Section hidden when null. |
| 10 | Add to calendar | built on the client from title, time, place | Nothing to add. Google and Outlook links, and an .ics file for Apple Calendar and the rest. |
| 11 | Why I should come | nothing | Post-MVP. Needs the backend to produce a per-user sentence (`why_for_you` on EventCard, or a separate endpoint). Hidden when null. |
| 12 | Friends going | nothing | Placeholder section only. No data source planned. |
| 13 | Tags | `tags` is in the schema but not EventCard | **Add** `tags` to EventCard. |
| 14 | Category badge | `category` | Have. |
| 15 | Decision state | `rsvp_status` | **Change** enum from `none, going` to `none, interested, going`. |

## 4. What the backend has to provide

Moved to [BACKEND_NEEDS.md](BACKEND_NEEDS.md): every backend change the frontend needs,
in priority order, with the contract edits. That file is the one to keep up to date.

## 5. What the UI shows but does not compute

- **Feed order.** Backend. The recommender ranks; the frontend renders in that order.
- **Why you should come.** Backend LLM call with the user's history. Placeholder text in
  mock mode, hidden in real mode until the field exists.
- **Friends going.** Nobody. Empty section with a one-line message.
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
- Plain CSS in one file with custom properties (colors, spacing), dark theme like Luma.
  No Tailwind, so there is nothing to learn beyond CSS.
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
