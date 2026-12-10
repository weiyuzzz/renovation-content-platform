FROM node:24-bookworm-slim

WORKDIR /srv/app
RUN chown node:node /srv/app
USER node

COPY --chown=node:node package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY --chown=node:node index.html tsconfig.json vite.config.ts ./
COPY --chown=node:node src ./src

EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
