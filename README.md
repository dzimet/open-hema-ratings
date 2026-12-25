# OpenHEMA

A self-hosted HEMA (Historical European Martial Arts) bout ratings site.
Organizers submit fight results; fighters get Glicko-2 ratings per weapon
category.

## Features

- **Glicko-2 ratings** per rating set (weapon × section), computed as a full
  idempotent recompute from bout history — ratings are always a pure function
  of the data, validated against Glickman's published worked example.
- **Win chances** stored per bout from pre-event ratings; per-fighter and
  per-bout win chance are clearly distinguished in the UI.
- **Draws / doubles** (`d` in submissions), scored 0.5.
- **CSV result submissions** with server-side validation (division, fighter
  names, club, winner), duplicate-bout detection, and a staff review flow
  (submit → validate → accept/reject).
- **Canonical bout identity**: fighter order normalized by key, reverse-order
  duplicates rejected at validation and at save time.
- **Audit trail & corrections**: every accept/edit/void is logged with
  actor and before/after snapshots; bouts are corrected append-only
  (void + replace), and profiles show recent corrections.
- **Duplicate-fighter merging**: staff UI with fuzzy candidate search,
  alias-aware submission matching, and one-click undo.
- **Per-fighter history**: rating trajectory rows written on every recompute.
- Public pages: rating tables (rank, weighted rating = score − 2·RD, RD and
  confidence), fighter/club/event profiles, methodology page.

## Setup

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py seed_demo          # optional sample data
.venv/bin/python manage.py createsuperuser
.venv/bin/python manage.py runserver
```

Environment variables (all optional in dev):

| var | default | notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | dev-only fallback | set a real one in production |
| `DJANGO_DEBUG` | `1` | set `0` outside local dev |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | comma-separated |

## Operations

```bash
.venv/bin/python manage.py recompute_ratings   # full recompute (idempotent)
.venv/bin/python manage.py test ratings        # test suite
```

## Methodology

Ratings use Glicko-2 (Glickman, 1999/2012). Within an event, all updates are
computed from a frozen pre-event rating snapshot (batch update), then applied
in one pass. `weighted = score − 2 × RD` is displayed as the confidence-
adjusted rating. See `/about/` in the running site for the user-facing
description.

## Status

Early-stage single-tenant app (SQLite is fine at this scale). Planned: more
organizer submission formats, public API, period snapshots — see the code for
current scope.

## License

MIT — see [LICENSE](LICENSE).
