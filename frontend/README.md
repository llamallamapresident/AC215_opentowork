# frontend/

The Yardbird web app: sign in, a Discover feed of upcoming events, an event panel with
the three decisions (I'm Going, Maybe I'll Go, Not for me), and My list. React + Vite,
JavaScript, plain CSS.

- [DESIGN.md](DESIGN.md): the screens, the three decisions, and why it is built this way.
- [BACKEND_NEEDS.md](BACKEND_NEEDS.md): everything the backend has to provide, in priority order.

## See it

From the repo root, with only Docker installed:

```bash
docker compose up --build
```

Open http://localhost:5173 and create an account with any email and a password of at
least 8 characters. Everything you do is stored by the backend. `Ctrl+C` stops it.

Without the backend, the frontend can run on its built-in mock (`src/mock.js`). Every
button still works, and saves are kept in your browser:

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

Accounts with the `admin` role get an **Admin** link in the top bar and the pages under
`/manage`. The frontend learns the role from `GET /me` after sign-in (and once more on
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

## Ask

`/chat` is a question box. The backend's `POST /ask` embeds the question, retrieves the
nearest event chunks from pgvector and has the model answer from those alone; the events
the answer relied on come back as EventCards and show as the usual tiles with the panel,
so I'm Going and the heart work there too. The page is `/chat` rather than `/ask` because
the Ingress gives the `/ask` prefix to the backend, like `/admin`. In mock mode the answer
is a keyword match over the fixture events. With llm-service in stub mode the real backend
answers 503 and the page shows that message; see `docs/decisions/0003-rag.md`.

## Layout

```
src/
  main.jsx            entry: router + auth provider + styles
  App.jsx             routes
  api.js              every backend call; swaps in mock.js when VITE_USE_MOCK=true
  mock.js             the backend's stand-in, and a working reference for it
  errors.js           ApiError, the one error type pages handle
  auth.js             token, email and role in localStorage
  AuthContext.jsx     session in React state; signIn / register / signOut; asks /me for the role
  decisions.js        mustGo / mightGo / notForMe / removeFromList
  format.js           dates, initials, maps and calendar links
  filters.js          search, type and tag filters for Discover (pure functions)
  useEventList.js     a page's events, remembered between tabs for the session
  useFilters.js       those filters in the URL (?q=, ?types=, ?tags=, ?hide_types=, ?hide_tags=),
                      one update per change
  styles.css          the theme (CSS variables) and every component's styles
  *.test.js           Vitest: format.js, filters.js, mock.js against the contract, the admin form's diff
  components/         Layout (top bar), RequireAuth, RequireAdmin, AdminNav, AuthForm, EventList, EventTile, Thumbnail, EventPanel,
                      Dropdown (animated menu), BackToTop, MultiDayMenu, SearchBar, TypeFilter, JumpToDay,
                      TagFilter, FilterChips, icons
  pages/              Login, Register, Discover, MultiDay, MyList, Ask (at /chat)
  pages/admin/        Events, EventDetail, NewEvent, Sources, Users; eventFields.js (the form's rules)
Dockerfile            Node builds the bundle, nginx serves it
nginx.conf            fallback to index.html for app routes, caching headers
```

## Checks

```bash
npm test
VITE_USE_MOCK=false npm run build      # the real-mode bundle; plain `npm run build` reads .env
```
