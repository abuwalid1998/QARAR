# QARAR single-image build: bilingual SPA + API + solvers. For air-gapped installs, push this image to the
# client's registry (Harbor) together with the SBOM produced in CI.
FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS api
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    QARAR_DATABASE_URL=sqlite:////data/qarar.db QARAR_SNAPSHOT_DIR=/data/snapshots
# libgomp1: LightGBM/OR-Tools; pango + harfbuzz: WeasyPrint PDF with Arabic shaping; dejavu: monospace in packs
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libpango-1.0-0 libpangoft2-1.0-0 \
        libharfbuzz-subset0 fonts-dejavu-core && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home qarar && mkdir -p /data && chown qarar /data
WORKDIR /app/backend
COPY backend/pyproject.toml ./
COPY backend/qarar ./qarar
RUN pip install --no-cache-dir ".[postgres]"
COPY --from=web /web/dist /app/frontend/dist
USER qarar
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "qarar.main:app", "--host", "0.0.0.0", "--port", "8000"]
