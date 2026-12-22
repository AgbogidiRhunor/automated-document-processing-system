#!/bin/sh
# SERVICE_ROLE: web | worker | beat | all
set -e
CONC="${CELERY_CONCURRENCY:-2}"

case "${SERVICE_ROLE:-web}" in
  web)
    python manage.py migrate --noinput
    exec gunicorn config.wsgi:application -c gunicorn.conf.py
    ;;
  worker)
    exec celery -A config worker -l info -Q default,ocr --concurrency="$CONC"
    ;;
  beat)
    exec celery -A config beat -l info
    ;;
  all)
    # Single-container mode: web + worker + beat sharing one disk.
    python manage.py migrate --noinput
    celery -A config worker -B -l info -Q default,ocr --concurrency="$CONC" \
        --schedule=/tmp/celerybeat-schedule &
    exec gunicorn config.wsgi:application -c gunicorn.conf.py
    ;;
  *)
    echo "Unknown SERVICE_ROLE" >&2; exit 1 ;;
esac
