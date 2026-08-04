# concert-notifier 共用映像:三個 service(discord-bot / line-webhook / scraper)
# 以不同 command 啟動同一映像。
FROM python:3.12-slim

RUN useradd --create-home --uid 1000 notifier
WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

COPY pyproject.toml ./
COPY src ./src
RUN uv pip install --system --no-cache . && chown -R notifier:notifier /app

USER notifier
ENV PYTHONUNBUFFERED=1

# 預設跑監控迴圈;docker-compose 會為各 service 覆寫 command
CMD ["python", "-m", "notifier.scraper.main"]
