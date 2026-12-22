# Job Tracker

A personal web app for tracking job applications across platforms like JobStreet, LinkedIn and Indeed.
Built with Django, PostgreSQL, HTMX and Tailwind CSS, and run with Docker.

## Features

- **Dashboard** with stats, applications per month, status breakdown, applications by platform (with reply rate),
  upcoming interviews and follow-ups that are due or overdue
- **Kanban board**: drag cards between status columns; card order is saved
- **Job list** with live search, platform and status filters, inline status change and pagination
- Per job: platform, status, applied date, follow-up date, location and work mode, salary range,
  recruiter contact, posting URL, notes and any number of interviews (date, type, link, notes)
- **Duplicate warning** when you add the same company and position twice
- Per-user data: every user only sees their own jobs
- Dark UI, including a matching Django admin

## Quick start

Requires [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
# 1. Create your local config and edit the values
cp .env.example .env        # on Windows PowerShell: Copy-Item .env.example .env

# 2. Generate a secret key and paste it into .env as SECRET_KEY
docker compose run --rm web python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"

# 3. Start the app and the database
docker compose up -d

# 4. Create the tables and your admin user
docker compose run --rm web python manage.py migrate
docker compose run --rm web python manage.py createsuperuser
```

Open <http://localhost:8000> and log in. The Django admin is at <http://localhost:8000/admin/>.

## Configuration

All settings come from environment variables, normally set in `.env` (which is git-ignored).

| Variable | Purpose | Default |
|---|---|---|
| `SECRET_KEY` | Django secret key. **Required** when `DEBUG=0`. | none |
| `DEBUG` | `1` for local development, `0` for anything public | `0` |
| `ALLOWED_HOSTS` | Comma-separated host names | `localhost,127.0.0.1` |
| `TIME_ZONE` | Used for interview times | `Asia/Kuala_Lumpur` |
| `DB_NAME`, `DB_USER` | PostgreSQL database and user | `jobtracker` |
| `DB_PASSWORD` | PostgreSQL password. **Required.** | none |

Changing `DB_PASSWORD` after the database has been created does not change the existing database's password.
To start over with a new one (this deletes your data): `docker compose down -v`.

## Everyday commands

```bash
docker compose up -d                                   # start
docker compose down                                    # stop
docker compose logs -f web                             # follow logs
docker compose run --rm web python manage.py <cmd>     # any manage.py command
docker compose run --rm web python manage.py makemigrations
```

## Project layout

```
config/          Django project (settings, root URLs)
jobs/            The app: models, views, forms, urls
jobs/templates/  Pages (base layout, dashboard, list, board, forms, HTMX partials)
templates/admin/ Django admin theme overrides
```

## Notes

- Tailwind CSS, HTMX, Chart.js and SortableJS are loaded from CDNs, so the pages need internet access.
  The Tailwind CDN script is meant for development; build a compiled stylesheet before deploying.
- This setup uses Django's development server. For production, use a real WSGI server
  (for example Gunicorn) behind HTTPS, set `DEBUG=0` and a strong `SECRET_KEY`, and review
  Django's [deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/).
