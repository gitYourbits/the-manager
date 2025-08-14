FROM python:3.11-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Set work directory
WORKDIR /app

# Install system dependencies
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        gcc \
        g++ \
        libpq-dev \
        build-essential \
        tesseract-ocr \
        libtesseract-dev \
        poppler-utils \
        libmagic1 \
    && rm -rf /var/lib/apt/lists/*

# Create necessary directories with proper permissions
RUN mkdir -p /app/logs /app/media /app/static && \
    chmod 755 /app/logs /app/media /app/static

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && \
    python -m spacy download en_core_web_lg || true

# Copy project
COPY . .

ENV DJANGO_SETTINGS_MODULE=manager_backend.settings

# Collect static assets at build time
RUN python manage.py collectstatic --noinput || true

# Expose port
EXPOSE 8000

# Use Gunicorn with standard settings for Compute Engine
CMD ["gunicorn", "manager_backend.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "300"]

