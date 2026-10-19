# Production image: build the static bundle with Node, then serve it with nginx.
#
# "Static" means the output is plain files (index.html, one JS bundle, one CSS file).
# Nothing runs server-side; the browser does all the work and calls the backend's JSON
# API directly. So the final image has no Node in it, just nginx and the files.
#
# Build context is the repo root (see docker-compose.yml), like backend and extractor,
# so the build stage can see contracts/, which the mock imports the fixtures from.
#
# For development with hot reload, do not use this image; run `npm run dev` locally
# (see frontend/README.md).

# ---- Stage 1: build -------------------------------------------------------------
FROM node:22-alpine AS build

# Vite bakes VITE_* variables into the bundle at build time, so they are build args
# here, not runtime environment. Change them and rebuild; restarting is not enough.
ARG VITE_API_BASE_URL=http://localhost:8000
ARG VITE_USE_MOCK=false
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL \
    VITE_USE_MOCK=$VITE_USE_MOCK

WORKDIR /app/frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY contracts /app/contracts
COPY frontend .
# a+rX: files copied from public/ keep their permissions from the build context, and a
# checkout in OneDrive is owner-only (rwx------). nginx runs as its own user and would
# answer 403 for them: the logo and the favicon did not render.
RUN npm run build && chmod -R a+rX dist

# ---- Stage 2: serve -------------------------------------------------------------
FROM nginx:1.27-alpine

COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/frontend/dist /usr/share/nginx/html

EXPOSE 80
