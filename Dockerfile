# Stage 1: Build React/Vite UI
FROM node:20-slim AS frontend-builder
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: Runtime with Python 3.12 + GnuCOBOL + OpenJDK 21 + JaCoCo 0.8.12
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-pip \
    python3-venv \
    gnucobol \
    openjdk-21-jdk-headless \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r backend/requirements.txt

# Fetch official JaCoCo 0.8.12 runtime agent and CLI
RUN mkdir -p /app/backend/tools/jacoco \
    && curl -fsSL "https://repo1.maven.org/maven2/org/jacoco/org.jacoco.agent/0.8.12/org.jacoco.agent-0.8.12-runtime.jar" \
       -o /app/backend/tools/jacoco/org.jacoco.agent-0.8.12-runtime.jar \
    && curl -fsSL "https://repo1.maven.org/maven2/org/jacoco/org.jacoco.cli/0.8.12/org.jacoco.cli-0.8.12-nodeps.jar" \
       -o /app/backend/tools/jacoco/org.jacoco.cli-0.8.12-nodeps.jar

COPY backend/ ./backend/
COPY eval/ ./eval/
COPY fixtures/ ./fixtures/
COPY pytest.ini .env.example ./
COPY --from=frontend-builder /frontend/dist ./frontend/dist

RUN mkdir -p /app/passports /app/eval/reports \
    && chown -R 1000:1000 /app

USER 1000
ENV PATH="/opt/venv/bin:$PATH"

EXPOSE 7860

CMD ["sh", "-c", "uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
