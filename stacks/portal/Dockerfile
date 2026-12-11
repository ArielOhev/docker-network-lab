# Lab portal: our own image. A small static page served by nginx.
# Build: docker compose build   (or: docker build -t docker-network-lab/portal:1.0 .)

# 1. Start from a small, pinned base image (Alpine Linux + nginx).
FROM nginx:1.31.11-alpine

# 2. Metadata, visible with `docker inspect`.
LABEL org.opencontainers.image.title="docker-network-lab portal" \
      org.opencontainers.image.source="https://github.com/ArielOhev/docker-network-lab"

# 3. Our nginx site config replaces the default one. It serves the page and
#    proxies /kuma/ to Uptime Kuma, so the browser talks to one origin only.
COPY nginx.conf /etc/nginx/conf.d/default.conf

# 4. The website itself. Copied last: it changes most often, so only this
#    layer is rebuilt when you edit the page.
COPY site/ /usr/share/nginx/html/

# 5. Documentation: the container listens on port 80.
EXPOSE 80

# 6. Docker marks the container unhealthy if nginx stops answering.
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1

# The base image already sets the start command: nginx -g 'daemon off;'
