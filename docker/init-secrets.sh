#!/bin/sh
# Creates a random secret for every one that the environment does not provide.
set -eu
for name in DJANGO_SECRET_KEY POSTGRES_PASSWORD PAYMENT_WEBHOOK_SECRET; do
  file="/secrets/$name"
  value=$(printenv "$name" || true)
  if [ -n "$value" ]; then
    printf '%s' "$value" > "$file"
  elif [ ! -s "$file" ]; then
    head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$file"
  fi
  chmod 644 "$file"
done
