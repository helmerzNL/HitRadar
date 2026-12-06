FROM python:3.15.2-slim-trixie AS dependencies
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_NO_CACHE=1
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --compile-bytecode

FROM python:3.15.2-slim-trixie
ARG GIT_COMMIT
ARG BUILD_TAG=latest
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HITRADAR_DATA_DIR=/data HITRADAR_TAG="$BUILD_TAG" HITRADAR_COMMIT="$GIT_COMMIT"
WORKDIR /app
COPY --from=dependencies /app/.venv .venv
COPY app.py artists.py auth.py auth_methods.py backups.py charts.py library_index.py library_vectors.py analyses.py chart_statistics.py sources.py import_jobs.py updates.py mcp.py mcp_http.py oauth.py messages.json chart_messages.json account_messages.json analysis_messages.json statistics_messages.json backup_messages.json mcp_messages.json VERSION ./
COPY static ./static
COPY templates ./templates
COPY scripts/backup.py ./scripts/backup.py
RUN python -m compileall -q app.py artists.py auth.py auth_methods.py backups.py charts.py library_index.py library_vectors.py analyses.py chart_statistics.py sources.py import_jobs.py updates.py mcp.py mcp_http.py oauth.py \
    && python -c "import app" \
    && install -d -o 10001 -g 10001 /data
USER 10001:10001
EXPOSE 7272
HEALTHCHECK --interval=10s --timeout=3s --start-period=600s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:7272/healthz', timeout=2).close()"]
CMD ["hypercorn", "--bind", "0.0.0.0:7272", "--workers", "0", "app:app"]
