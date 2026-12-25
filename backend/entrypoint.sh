#!/bin/sh
set -eu

# A secret comes from the environment, or else from the generated secrets volume.
for name in DJANGO_SECRET_KEY POSTGRES_PASSWORD PAYMENT_WEBHOOK_SECRET; do
  file="/run/app-secrets/$name"
  if [ -z "$(printenv "$name" || true)" ] && [ -s "$file" ]; then
    export "$name=$(cat "$file")"
  fi
done

case "${1:-serve}" in
  serve)
    python manage.py migrate --noinput
    python manage.py seed
    exec uvicorn config.asgi:application --host 0.0.0.0 --port 8000 --workers 3
    ;;
  worker)
    exec celery -A config worker -B -s /tmp/celerybeat-schedule --concurrency 2 --loglevel info
    ;;
  test)
    shift
    exec pytest -n 4 "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
