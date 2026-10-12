# frontend/

The Yardbird web app: sign in, a Discover feed of upcoming events, an event panel with
the three decisions (Must go, Might go, Not for me), and My list. React + Vite,
JavaScript, plain CSS.

- [DESIGN.md](DESIGN.md): the screens, the three decisions, and why it is built this way.
- [BACKEND_NEEDS.md](BACKEND_NEEDS.md): everything the backend has to provide, in priority order.

## See it

From the repo root, with only Docker installed:

```bash
docker compose up --build --no-deps frontend
```

Open http://localhost:5173 and create an account with any email and a password of at
least 8 characters. The app runs on its built-in mock of the backend (`src/mock.js`), so
every button works and your saves survive a reload. `Ctrl+C` stops it.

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
| `VITE_USE_MOCK` | `true` answers every API call from `src/mock.js`. `false` calls the backend. | `true` in `.env.example` and in compose, until the backend is ready |

Vite bakes these into the bundle at **build** time. In Docker they are build args
(see `docker-compose.yml`), so changing one means rebuilding the image, not restarting it.

## The backend

Everything the app shows comes from the backend. The mock stands in for it today, and
switching is one flag, no code change:

```bash
VITE_USE_MOCK=false docker compose up --build
```

That works end to end once the backend implements items 1 to 6 of
[BACKEND_NEEDS.md](BACKEND_NEEDS.md): accounts, the token check, RSVPs, and a per-user
feed. Every backend call lives in `src/api.js`, one function per endpoint, matching
`contracts/openapi.yaml`.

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
  styles.css          the theme (CSS variables) and every component's styles
  *.test.js           Vitest: format.js, and mock.js against the contract
  components/         Layout (top bar), RequireAuth, AuthForm, EventTile, Thumbnail, EventPanel
  pages/              Login, Register, Discover, MyList
Dockerfile            Node builds the bundle, nginx serves it
nginx.conf            fallback to index.html for app routes, caching headers
```

## Checks

```bash
npm test
VITE_USE_MOCK=false npm run build      # the real-mode bundle; plain `npm run build` reads .env
```
