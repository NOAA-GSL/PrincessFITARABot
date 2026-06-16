# NOAA Procurement Frontend Dockerfile
# Multi-stage: build the Vite/React app, then serve static files with nginx.

# ---- Build stage ----
# Node 22 (active LTS); satisfies Vite 8's engines requirement (^20.19 || >=22.12).
FROM node:22-alpine AS build

WORKDIR /app

COPY package.json ./
COPY package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

COPY . .

# Leave VITE_API_URL unset at build time so the bundled axios baseURL falls
# back to "/api" (a relative path). The browser then hits the same origin as
# the page (nginx in this container), which proxies /api/* to backend:8000.
# Override at build with --build-arg VITE_API_URL=https://prod.example.com/api
# only when the frontend needs to talk to a backend on a different host.
RUN npm run build

# ---- Runtime stage ----
FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -qO- http://localhost/ >/dev/null || exit 1

CMD ["nginx", "-g", "daemon off;"]
