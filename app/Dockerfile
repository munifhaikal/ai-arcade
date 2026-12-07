FROM node:22-alpine AS build

WORKDIR /src
COPY app/package.json app/package-lock.json ./
RUN npm ci

COPY app/ ./
RUN npm run build

FROM node:22-alpine

WORKDIR /app
ENV NODE_ENV=production \
    PORT=3100 \
    HOST=0.0.0.0 \
    NITRO_PORT=3100 \
    NITRO_HOST=0.0.0.0

COPY --from=build /src/.output /app/.output
RUN chown -R node:node /app
USER node

EXPOSE 3100

CMD ["node", ".output/server/index.mjs"]
