FROM node:22-alpine AS build
RUN corepack enable
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
# Map tiles are fetched by the browser, so this address is fixed when the image is built.
ARG NEXT_PUBLIC_MAP_TILES
ENV NEXT_TELEMETRY_DISABLED=1
RUN if [ -z "$NEXT_PUBLIC_MAP_TILES" ]; then unset NEXT_PUBLIC_MAP_TILES; fi; pnpm build

FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static .next/static
COPY --from=build --chown=node:node /app/public public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
