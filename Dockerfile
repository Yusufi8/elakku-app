# Elakku online version. Builds for x86 and ARM (e.g. Oracle Cloud Ampere).
FROM python:3.10-slim-bookworm

# WeasyPrint (PDF CVs), pdftotext (CV import and checks), LibreOffice Writer (cover-letter PDFs), rclone (off-site backups),
# tzdata (so TZ=Asia/Kolkata works).
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core fonts-liberation \
        poppler-utils libreoffice-writer-nogui rclone ca-certificates tini tzdata \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 elakku
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

ENV ELAKKU_HOSTED_ROOT=/srv/elakku \
    ELAKKU_RUN_DIR=/run/elakku \
    HOME=/home/elakku \
    PYTHONUNBUFFERED=1
RUN mkdir -p /srv/elakku /run/elakku && chown -R elakku /srv/elakku /run/elakku /app
USER elakku
EXPOSE 8080
ENTRYPOINT ["tini", "--"]
CMD ["python", "-m", "app.hosted", "serve", "--port", "8080"]
