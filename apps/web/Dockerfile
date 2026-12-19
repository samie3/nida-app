# Nida web app (Next.js standalone). Multi-arch: node:22-alpine exists for amd64 + arm64.
# --- deps ---
FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

# --- build ---
FROM node:22-alpine AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
# Public site address, baked into canonical links / sitemap at build time (.env NEXT_PUBLIC_SITE_URL).
ARG NEXT_PUBLIC_SITE_URL=http://localhost:3000
ENV NEXT_PUBLIC_SITE_URL=$NEXT_PUBLIC_SITE_URL
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

# --- run (small standalone server, no node_modules from the build) ---
FROM node:22-alpine AS run
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
RUN addgroup -S -g 10001 nida && adduser -S -u 10001 -G nida -h /app nida
COPY --from=build /app/public ./public
COPY --from=build --chown=nida:nida /app/.next/standalone ./
COPY --from=build --chown=nida:nida /app/.next/static ./.next/static
USER nida
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=8 \
  CMD ["node", "-e", "fetch('http://127.0.0.1:3000/ar/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]
CMD ["node", "server.js"]
