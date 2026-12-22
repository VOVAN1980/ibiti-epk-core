# EPK Watchtower: Python only, no packages. Build it from the repository root:
#   docker build -f watchtower/Dockerfile -t epk-watchtower .
FROM python:3.12-slim
RUN useradd --uid 10001 --create-home watchtower && mkdir /data && chown watchtower /data
COPY watchtower/epk_watchtower.py /app/epk_watchtower.py
USER watchtower
WORKDIR /data
VOLUME /data
HEALTHCHECK --interval=1m --timeout=10s --start-period=1m --retries=3 \
  CMD ["python", "/app/epk_watchtower.py", "--config", "/config/config.json", "--health"]
ENTRYPOINT ["python", "/app/epk_watchtower.py", "--config", "/config/config.json"]
