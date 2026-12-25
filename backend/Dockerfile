FROM python:3.13-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements.txt

FROM base AS test
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY . .
ENTRYPOINT ["sh", "/app/entrypoint.sh"]

FROM base AS runtime
COPY . .
RUN useradd --system app
USER app
ENTRYPOINT ["sh", "/app/entrypoint.sh"]
