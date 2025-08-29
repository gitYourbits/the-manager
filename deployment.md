## The Manager – Production Deployment Guide (GCP VM, Nginx, Docker Compose)

This guide explains how to deploy the existing repo to a single Ubuntu LTS VM on Google Compute Engine using Nginx (TLS termination + static frontend) and Docker Compose (backend, worker, beat, Redis, Postgres). It also covers updates, backups, and optional alternatives.

### What you’ll deploy
- Nginx serving the built frontend at `/` and reverse-proxying `/api/` to the backend.
- Backend stack in Docker: `backend` (Gunicorn), `worker` (Celery), `beat` (Celery Beat), `redis`, `postgres`.
- HTTPS via Let’s Encrypt (certbot) with auto-renew.

### Repo roles (as-is)
- `docker-compose.yml`: development-oriented (exposes DB/Redis, mounts code, runs frontend dev server). Keep for local/dev.
- Production will use a separate `docker-compose.prod.yml` you create on the server (no public DB/Redis, backend bound to localhost, no frontend container).
- `backend/Dockerfile`: production-ready (Gunicorn, static collect, OCR toggles).
- `frontend/`: built once, then Nginx serves from `/var/www/the-manager`.

## 1) Prerequisites
- Ubuntu 22.04/24.04 VM (static external IP) with your domain `A` record pointing to it.
- OpenAI API key.
- DNS: both `aiworldsystem.com` and `www.aiworldsystem.com` A-records → your VM IP if you want `www` to redirect.

Packages (already installed in your flow):
```bash
sudo apt update && sudo apt -y upgrade
sudo apt -y install git curl ufw nginx python3-certbot-nginx
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER   # log out/in after this
sudo apt -y install docker-compose-plugin
```

## 2) Clone repo and build frontend
Place the app under `/opt` (conventional for application code):
```bash
sudo mkdir -p /opt/the-manager && sudo chown $USER:$USER /opt/the-manager
cd /opt/the-manager
git clone https://your-repo.git .
```

Build the frontend and publish to Nginx doc root:
```bash
cd frontend
docker run --rm -e VITE_API_BASE_URL=https://aiworldsystem.com/api \
  -v $PWD:/app -w /app node:20 bash -lc "npm ci && npm run build"

sudo mkdir -p /var/www/the-manager
sudo rsync -a dist/ /var/www/the-manager/
```

Why: the SPA must call the backend at your domain over HTTPS.

## 3) Nginx configuration
Create `/etc/nginx/sites-available/the-manager` with http, https (main), and www redirect srever blocks
([impo]: complete configurations are on the server, **Update** it from there):
```nginx
# 1) Redirect www → apex (HTTP)
server {
    listen 80;
    server_name www.aiworldsystem.com;
    return 301 https://aiworldsystem.com$request_uri;
}

# 2) App site (HTTP) → certbot will convert to HTTPS and keep HTTP for ACME
server {
    listen 80;
    server_name aiworldsystem.com;
    client_max_body_size 100m;

    root /var/www/the-manager;
    index index.html;

    location /api/ {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300;
    }

    location / {
        try_files $uri /index.html;
    }
}
```

Enable the site and disable the default to avoid the Nginx welcome page:
```bash
sudo ln -s /etc/nginx/sites-available/the-manager /etc/nginx/sites-enabled/the-manager
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
```

Issue TLS certs for both apex and www (adds HTTPS blocks automatically and sets redirect):
```bash
# Recommended (with email for renewal notices)
sudo certbot --nginx -d aiworldsystem.com -d www.aiworldsystem.com \
  -m you@yourdomain.com --agree-tos --redirect --no-eff-email

# If you really don’t want to provide an email
# sudo certbot --nginx -d aiworldsystem.com -d www.aiworldsystem.com \
#   --register-unsafely-without-email --agree-tos --redirect
```

Verification:
```bash
curl -I https://aiworldsystem.com
curl -I https://www.aiworldsystem.com   # should 301 redirect to apex
```

WebSockets note: the current backend is HTTP/REST. If you later add WebSockets (Django Channels, etc.), add these lines to the `/api/` location:
```nginx
proxy_set_header Upgrade $http_upgrade;
proxy_set_header Connection "upgrade";
```

## 4) Backend environment
Edit `/opt/the-manager/backend/.env` for production:
```
SECRET_KEY=change_this_to_a_long_random_value
DEBUG=false
ALLOWED_HOSTS=aiworldsystem.com
CORS_ALLOW_ALL=false
CORS_ALLOWED_ORIGINS=https://aiworldsystem.com

OPENAI_API_KEY=sk-...
EMBEDDING_MODEL=text-embedding-3-small
GEN_MODEL=gpt-4o
ASSISTANTS_MODEL=gpt-4o
RAG_PROVIDER=openai_file_search
OPENAI_VECTORSTORE_GLOBAL_ID=

AGENTIC_ENABLED=false
AGENTIC_THRESHOLD=75
MEMORY_ENABLED=true
MEMORY_ALPHA=0.5
MEMORY_BETA=0.3
MEMORY_GAMMA=0.2
MEMORY_SHORT_TERM_LIMIT=8
MEMORY_SHORT_TERM_CHAR_BUDGET=4000
MEMORY_PROMPT_CHAR_BUDGET=0

# Local Postgres/Redis (in Docker)
POSTGRES_DB=aimanager
POSTGRES_USER=aimanager
POSTGRES_PASSWORD=change_me
POSTGRES_HOST=postgres
POSTGRES_PORT=5432

REDIS_URL=redis://redis:6379/0
```

## 5) Production Compose file (no public DB/Redis; backend on localhost)
Create `/opt/the-manager/docker-compose.prod.yml`:
```yaml
services:
  backend:
    build:
      context: ./backend
      dockerfile: Dockerfile
    restart: always
    command: sh -c "python manage.py migrate --noinput && gunicorn manager_backend.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 300"
    ports:
      - "127.0.0.1:8080:8000"
    env_file:
      - ./backend/.env
    environment:
      DJANGO_SETTINGS_MODULE: manager_backend.settings
    depends_on:
      - postgres
      - redis
    volumes:
      - backend_media:/app/media
      - backend_logs:/app/logs
    healthcheck:
      test: ["CMD-SHELL", "curl -fsS http://localhost:8000/api/health | cat"]
      interval: 30s
      timeout: 10s
      retries: 5

  worker:
    build:
      context: ./backend
      dockerfile: Dockerfile
    restart: always
    command: celery -A manager_backend.celery_app worker -l info
    env_file:
      - ./backend/.env
    depends_on:
      - backend
      - postgres
      - redis
    volumes:
      - backend_logs:/app/logs

  beat:
    build:
      context: ./backend
      dockerfile: Dockerfile
    restart: always
    command: celery -A manager_backend.celery_app beat -l info
    env_file:
      - ./backend/.env
    depends_on:
      - backend
      - postgres
      - redis
    volumes:
      - backend_logs:/app/logs

  redis:
    image: redis:7-alpine
    command: ["redis-server", "--save", "", "--appendonly", "yes"]
    restart: always
    ports: []

  postgres:
    image: postgres:16
    restart: always
    environment:
      POSTGRES_DB: ${POSTGRES_DB:-aimanager}
      POSTGRES_USER: ${POSTGRES_USER:-aimanager}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-aimanager}
    volumes:
      - postgres_data:/var/lib/postgresql/data
    ports: []

volumes:
  backend_media:
  backend_logs:
  postgres_data:
```

Why a separate prod file: your existing `docker-compose.yml` is dev-oriented (exposes DB/Redis, mounts code, runs the frontend dev server). The prod file avoids those and binds the backend only to localhost for Nginx.

## 6) Start the stack
```bash
cd /opt/the-manager
docker compose -f docker-compose.prod.yml up -d --build
```
This builds the backend image and starts backend, worker, beat, redis, and postgres.

Initialize admin user (migrations already ran in the backend command):
```bash
docker compose -f docker-compose.prod.yml exec backend python manage.py createsuperuser
```

## 7) Firewall (UFW)
Allow only SSH and web traffic:
```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw --force enable
sudo ufw status
```

## 8) Verify end-to-end
```bash
curl -I https://aiworldsystem.com            # 200 with HTTPS
curl -I https://www.aiworldsystem.com        # 301 to apex
curl -I https://aiworldsystem.com/api/health # 200 if backend healthy
```
Visit https://aiworldsystem.com/admin and log in with the superuser created.

Check logs:
```bash
docker compose -f docker-compose.prod.yml logs -f backend | cat
sudo tail -f /var/log/nginx/access.log
sudo tail -f /var/log/nginx/error.log
```

## 9) Functional checklist
- Auth: register/login works from the frontend.
- Documents: upload (personal/global), reindex, delete; confirm status in Django admin and via diagnostics endpoint.
- Queries: personal/global/blended; answers show up in UI; `RetrievalLog` and memories populate.
- Conversations: create/select/delete; messages persist across refresh.
- Logging: `backend/logs/ai_manager.log` contains retrieval/memory traces (persisted via `backend_logs` volume).

## 10) Updating in the future

### Backend updates after pulling changes

Fresh build and restart:
```bash
cd /opt/the-manager
docker compose -f docker-compose.prod.yml build backend worker beat
docker compose -f docker-compose.prod.yml up -d backend worker beat
```

Simple start/stop (up/down) containers:
```bash
sudo systemctl restart/stop the-manager.service
```

### Frontend updates after pulling changes
```bash
cd /opt/the-manager

# Build fresh assets
docker run --rm -v "$PWD/frontend:/app" -w /app node:20 bash -lc "npm ci && npm run build"

# Deploy to Nginx doc root
sudo rsync -a --delete frontend/dist/ /var/www/the-manager/

# Reload Nginx
sudo nginx -t && sudo systemctl reload nginx
```

## 11) Backups and restore

Database dump:
```bash
docker compose -f docker-compose.prod.yml exec postgres \
  pg_dump -U ${POSTGRES_USER:-aimanager} -d ${POSTGRES_DB:-aimanager} | gzip > /opt/the-manager/backup-$(date +%F).sql.gz
```

Media files: stored in the `backend_media` volume. To back up, either mount it to a host path in the compose file or copy the volume directory under `/var/lib/docker/volumes/`.

Restore (example):
```bash
gzip -dc /opt/the-manager/backup-YYYY-MM-DD.sql.gz | \
  docker compose -f docker-compose.prod.yml exec -T postgres \
  psql -U ${POSTGRES_USER:-aimanager} -d ${POSTGRES_DB:-aimanager}
```

## 12) Production-readiness explained
- TLS via certbot (HTTPS + auto-renew). Nginx handles redirects and static serving.
- Backend bound to localhost; only Nginx is internet-facing.
- DB/Redis not exposed publicly; only reachable by containers.
- Healthcheck on backend; logs available via Docker and Nginx.
- Firewalled VM (22/80/443 only). No 5432/6379 exposure.
- No WebSockets currently required; if added later, enable upgrade headers as shown.
- Clear update and backup procedures.

## 13) Alternatives (optional)
- Managed Postgres (Cloud SQL) with Private IP: more cost, less ops. Replace the `postgres` service with Cloud SQL settings in `backend/.env` and remove the service from prod compose.
- Managed Redis (Memorystore). Replace the `redis` service and set `REDIS_URL` accordingly.

## 14) Troubleshooting
- Seeing Nginx default page: disable the default site (`/etc/nginx/sites-enabled/default`), ensure DNS A-records point to your VM, and that your site is enabled and reloaded.
- SPA calls localhost: ensure you rebuilt frontend with `VITE_API_BASE_URL=https://aiworldsystem.com/api`.
- Certbot fails: DNS must be correct and ports 80/443 open; rerun with `--nginx`.
- 502/504 from `/api/`: check `docker compose ... logs backend` and `/var/log/nginx/error.log`.

Where are logs in production?
- Using prod compose, logs are in the named volume mounted at /app/logs inside the container (not in your repo folder).

Check/view logs:
```bash
cd /opt/the-manager
docker compose -f docker-compose.prod.yml exec backend sh -lc 'ls -la /app/logs && tail -n 100 /app/logs/ai_manager.log | cat'
```

If you prefer logs on the host filesystem, change the prod compose volumes to:
- backend/worker/beat: - ./backend/logs:/app/logs (then docker compose -f docker-compose.prod.yml up -d)

Dev note:
- In dev compose, /app is bind‑mounted, so logs appear on host at backend/logs/ai_manager.log.