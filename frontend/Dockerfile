FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

# Type-checks and builds the static assets that Vercel will serve later.
FROM deps AS build
COPY . .
RUN npm run build

FROM deps AS dev
COPY . .
# Vite writes a temporary file next to its config at startup.
RUN chown node:node /app
USER node
CMD ["npm", "run", "dev"]
