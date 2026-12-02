# One image for both deployed parts. MONIVAHTI_COMMAND picks which: "run" (the default, for the
# scheduled job) or "serve" (the dashboard; with MONIVAHTI_HOST=0.0.0.0 to be reachable).
# Build: docker build -t monivahti .

# Stage 1: build the dashboard. Node is only needed here, not in the final image.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# Stage 2: the Python app, with the built dashboard copied in.
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
# Dependencies first: this layer is reused until requirements.txt changes.
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY monivahti/ monivahti/
COPY --from=web /web/dist web/dist
# Not root: if the app were ever tricked into running something, it can't change the image.
RUN useradd --create-home --uid 10001 monivahti
USER monivahti
EXPOSE 8000
# exec: Python replaces the shell, so it gets the platform's stop signal and shuts down cleanly.
CMD ["sh", "-c", "exec python -m monivahti \"${MONIVAHTI_COMMAND:-run}\""]
