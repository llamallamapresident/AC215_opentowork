# Runs the Vite dev server. Fine for the walking skeleton; the real deployment
# should `npm run build` and serve the static bundle (see k8s/README.md).
FROM node:22-alpine

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

EXPOSE 5173
CMD ["npm", "run", "dev"]
