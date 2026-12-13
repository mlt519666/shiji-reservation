FROM node:24-bookworm-slim AS node
FROM python:3.12-slim-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt libsql==0.1.11
COPY *.py *.js ./
COPY public ./public
COPY shop_reveals ./shop_reveals
ENV PYTHONUNBUFFERED=1 APP_EDGE=node APP_BIND=0.0.0.0 APP_PORT=8000
CMD ["python", "server.py"]
