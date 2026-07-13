FROM python:3.12-alpine
WORKDIR /app
COPY server.py /app/server.py
COPY web /app/web
ENV WEB_ROOT=/app/web
ENV LISTEN_ADDR=:8080
ENV PYTHONDONTWRITEBYTECODE=1
EXPOSE 8080
USER nobody
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/api/health || exit 1
CMD ["python", "-u", "/app/server.py"]
