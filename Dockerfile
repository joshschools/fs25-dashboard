FROM python:3.12-alpine
WORKDIR /app
COPY server.py /app/server.py
COPY web /app/web
ENV WEB_ROOT=/app/web
ENV LISTEN_ADDR=:8080
EXPOSE 8080
USER nobody
CMD ["python", "-u", "/app/server.py"]
