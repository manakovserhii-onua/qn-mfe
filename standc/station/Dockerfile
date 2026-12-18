FROM node:22-alpine
WORKDIR /app/station
COPY station/package.json station/package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund
COPY station/station_c.js ./
COPY config.json /app/config.json
ENV CONFIG=/app/config.json
CMD ["node", "station_c.js"]
