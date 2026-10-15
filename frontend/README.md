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

## Layout

```
src/
  main.jsx            entry: router + auth provider + styles
  App.jsx             routes
  api.js              every backend call; swaps in mock.js when VITE_USE_MOCK=true
  mock.js             the backend's stand-in, and a working reference for it
  errors.js           ApiError, the one error type pages handle
  auth.js             token + email in localStorage
  AuthContext.jsx     session in React state; signIn / register / signOut
  decisions.js        mustGo / mightGo / notForMe / removeFromList
  format.js           dates, initials, maps and calendar links
  filters.js          search, type and tag filters for Discover (pure functions)
  useEventList.js     a page's events, remembered between tabs for the session
  useFilters.js       those filters in the URL (?q=, ?types=, ?tags=, ?hide_types=, ?hide_tags=),
                      one update per change
  styles.css          the theme (CSS variables) and every component's styles
  *.test.js           Vitest: format.js, filters.js, and mock.js against the contract
  components/         Layout (top bar), RequireAuth, AuthForm, EventList, EventTile, Thumbnail, EventPanel,
                      Dropdown (animated menu), BackToTop, MultiDayMenu, SearchBar, TypeFilter, JumpToDay,
                      TagFilter, FilterChips, icons
  pages/              Login, Register, Discover, MultiDay, MyList
Dockerfile            Node builds the bundle, nginx serves it
nginx.conf            fallback to index.html for app routes, caching headers
```

## Checks

```bash
npm test
VITE_USE_MOCK=false npm run build      # the real-mode bundle; plain `npm run build` reads .env
```
