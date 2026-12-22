FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

# Tesseract (OCR), libmagic (file type verification) and antiword (legacy .doc)
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng libmagic1 antiword \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN SECRET_KEY=build-only DJANGO_SETTINGS_MODULE=config.settings.prod \
    python manage.py collectstatic --noinput \
    && chmod +x docker/entrypoint.sh

ENV PORT=8000 DJANGO_SETTINGS_MODULE=config.settings.prod
EXPOSE 8000
CMD ["docker/entrypoint.sh"]
