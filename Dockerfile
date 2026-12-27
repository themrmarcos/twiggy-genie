# Build the existing Vite app for same-origin access through the gateway.
FROM node:22-bookworm-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ENV VITE_API_URL=/
RUN npm run build

# Python version matches the original project's reported Python major/minor.
# Validate the original pinned dependency lock on the selected host.
FROM python:3.15-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080 TWIGGY_DB_PATH=/var/lib/twiggy/twiggy.db
COPY backend/requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/requirements.txt
RUN groupadd --gid 10001 twiggy && useradd --uid 10001 --gid 10001 --create-home twiggy \
    && mkdir -p /var/lib/twiggy && chown 10001:10001 /var/lib/twiggy
COPY --chown=10001:10001 backend/ /app/backend/
COPY --chown=10001:10001 data/ /app/data/
COPY --from=frontend --chown=10001:10001 /build/frontend/dist/ /app/frontend/dist/
USER 10001:10001
WORKDIR /app/backend
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8080')+'/health', timeout=4).read()"
CMD ["python", "cloud_start.py"]
