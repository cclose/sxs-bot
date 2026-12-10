FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md CHANGELOG.md ./
COPY tournament_bot ./tournament_bot
RUN pip install --no-cache-dir .

ENV PYTHONUNBUFFERED=1 DATABASE_PATH=/data/sxs-bot.sqlite3
STOPSIGNAL SIGINT
ENTRYPOINT ["/usr/bin/tini", "-g", "--"]
CMD ["python", "-m", "tournament_bot.main"]
