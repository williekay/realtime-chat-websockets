# Realtime chat: from-scratch RFC 6455 WebSocket subset, rooms/presence/history, HTTP API. Stdlib only, so the image is just Python + source.
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    CHAT_HOST=0.0.0.0 \
    CHAT_PORT=8766 \
    CHAT_DB_PATH=/data/app.db
COPY pyproject.toml README.md ./
COPY src ./src
RUN useradd --create-home appuser && mkdir -p /data && chown appuser /data
RUN chmod -R a+rX /app
USER appuser
VOLUME ["/data"]
EXPOSE 8766
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:'+os.environ['CHAT_PORT']+'/health')"
CMD ["python", "-m", "realtime_chat_websockets", "serve"]
