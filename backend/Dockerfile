FROM python:3.11-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Set work directory
WORKDIR /app

ARG INSTALL_OCR=true

# Install system dependencies (OCR can be toggled)
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        gcc \
        g++ \
        libpq-dev \
        build-essential \
        poppler-utils \
        libmagic1 \
        ${INSTALL_OCR:+tesseract-ocr libtesseract-dev} \
    && rm -rf /var/lib/apt/lists/*

# Create necessary directories with proper permissions
RUN mkdir -p /app/logs /app/media /app/static /app/staticfiles && \
    chmod 755 /app/logs /app/media /app/static /app/staticfiles

# Install Python dependencies
COPY requirements.txt .
ARG INSTALL_SPACY_MODEL=false
RUN python -m pip install --no-cache-dir --upgrade pip setuptools wheel && \
    python -m pip install --no-cache-dir -v --use-pep517 -r requirements.txt && \
    (if [ "$INSTALL_SPACY_MODEL" = "true" ]; then python -m spacy download en_core_web_lg; else echo "Skipping spaCy model download"; fi)

# Copy project
COPY . .

ENV DJANGO_SETTINGS_MODULE=manager_backend.settings

# Collect static assets at build time
RUN python manage.py collectstatic --noinput || true

# Expose port
EXPOSE 8000

# Use Gunicorn with standard settings for Compute Engine
CMD ["gunicorn", "manager_backend.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "300"]
