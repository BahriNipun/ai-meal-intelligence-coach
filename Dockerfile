FROM python:3.11-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements-api.txt ./
RUN apk upgrade --no-cache \
    && python -m pip install --only-binary=:all: --no-cache-dir --disable-pip-version-check -r requirements-api.txt \
    && python -m pip check \
    && python -m pip uninstall -y setuptools wheel pip \
    && addgroup -g 10001 meal && adduser -D -H -u 10001 -G meal meal

COPY alembic.ini ./
COPY migrations/ migrations/
COPY src/ src/

USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "main:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
