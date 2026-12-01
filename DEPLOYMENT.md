# Backend deployment

The API saves uploads under `/app/media`. When nginx runs on the host, both
processes must use the same files. The production Compose override binds
`/var/www/tour_guide/media` to `/app/media` for every service that uses media.
Set `MEDIA_HOST_PATH` in the deployment `.env` if nginx uses a different directory.

The `media_init` service repairs ownership of existing media before the API starts.
It grants the non-root `django` user write access and makes images readable by
nginx. The API itself continues to run as `django`.

## First deployment from the old named media volume

Run these steps on the deployment host, from the existing Compose project
directory. Keep the same project name used by the running deployment. Build first
to minimize downtime:

```sh
docker compose -f docker-compose.yml -f docker-compose.production.yml build web media_init cart_expiry
docker compose -f docker-compose.yml stop web cart_expiry celery_worker celery_beat
```

Before changing mounts, back up both the host media directory and the container's
media volume. For the default production path, with privileges to access it:

```sh
media_backup=$(mktemp -d /var/backups/tour-media.XXXXXX)
mkdir -p "$media_backup/host" "$media_backup/volume"
if [ -d /var/www/tour_guide/media ]; then
    cp -a /var/www/tour_guide/media/. "$media_backup/host/"
fi
docker cp django_web:/app/media/. "$media_backup/volume/"
mkdir -p /var/www/tour_guide/media
```

Use the configured host path instead of `/var/www/tour_guide/media` above if
`MEDIA_HOST_PATH` is set. Compare the two backups before merging. If the same
relative filename contains different bytes, check which picture the corresponding
database record should reference before choosing a version. Merge non-conflicting
volume files into the host directory; for example, with `rsync` installed:

```sh
rsync -a --ignore-existing "$media_backup/volume/" /var/www/tour_guide/media/
```

Keep the backups and the old named volume until public image URLs have been
verified. Start the repaired API and initializer using the override:

```sh
docker compose -f docker-compose.yml -f docker-compose.production.yml up -d web cart_expiry
docker compose -f docker-compose.yml -f docker-compose.production.yml logs media_init web
```

If Celery services were running before maintenance, rebuild and start those with
the same two Compose files so they also use the shared host directory. Use this
same file list for future production Compose commands. Local development can
continue using `docker-compose.yml` alone with its named media volume.

## nginx and verification

The API server block should serve the configured host media directory:

```nginx
location /media/ {
    alias /var/www/tour_guide/media/;
}
```

After applying any nginx configuration change, validate it with `nginx -t` before
reloading. Upload an image using `POST /api/v1/tour/image/`, attach its ID through
`PATCH /api/v1/tour/plan/<id>` with `image_ids`, and open the returned image URL to
verify that nginx serves the saved file.

To replace a tour picture safely, send a multipart `PATCH` containing `file` to
`/api/v1/tour/image/<image_id>`. This keeps the image ID and tour association; a
failed upload leaves the original database reference in place. Deleting the old
image and then uploading a replacement are separate requests and can lose the
association if the second request fails.

## Backend regression tests

```sh
python manage.py test core.tests tour_plan.tests --settings=tour_management.test_settings
```

These use an isolated SQLite database and temporary upload directories. They cover
upload/replacement, preservation after upload failure, traveler quantity changes,
capacity validation, blogs, contact fields, booking statuses, and prices for the
four active traveler categories. They do not
require a production database or change existing bookings.

The concurrency tests skip on SQLite. To run them, configure an isolated PostgreSQL
test server/account (with permission to create test databases) using
`TOUR_TEST_PG_HOST`, `TOUR_TEST_PG_PORT`, `TOUR_TEST_PG_USER`,
`TOUR_TEST_PG_PASSWORD`, and `TOUR_TEST_PG_DB`, then run:

```sh
python manage.py test core.tests tour_plan.tests --settings=tour_management.postgres_test_settings
```

## Required contact details for sign-up and booking

New sign-ups (`POST /api/v1/auth/register/register`) and new bookings
(`POST /api/v1/tour/booking/`) must include both contact fields alongside their
existing request fields:

```json
{
  "email": "traveler@example.com",
  "whatsapp": "+12025550123"
}
```

`whatsapp` must be a valid international phone number including its country code.
Missing, blank, null, or invalid contact values return field-specific HTTP 400
errors. The separate `phone` field stays optional and does not substitute for
`whatsapp`. New bookings require these contacts even for authenticated users and
bookings made by an admin on a customer's behalf.

Sign-up saves WhatsApp to the user profile. Each booking saves its submitted email
and WhatsApp separately and includes them in booking responses, so later profile
changes do not change the checkout contact details. Format validation does not
verify that the number has a WhatsApp account.

Apply migration `0015_booking_contact_details` before serving the updated API:

```sh
python manage.py migrate
```

The Docker web entrypoint already runs migrations on startup. Existing bookings
keep empty contact fields and can still receive status updates without supplying
new contacts. Update booking and sign-up clients to send both fields when
deploying this API change.

## Inventory, expiry, blogs, and new tour fields (migration 0016)

Back up the database before this rollout. Build the new images first, then stop
all existing inventory writers while migrating. From the existing production
Compose project directory:

```sh
docker compose -f docker-compose.yml -f docker-compose.production.yml build web media_init cart_expiry
docker compose -f docker-compose.yml -f docker-compose.production.yml stop web cart_expiry celery_worker celery_beat
docker compose -f docker-compose.yml -f docker-compose.production.yml run --rm --no-deps --entrypoint python web manage.py migrate --noinput
```

Migration `0016_booking_inventory_blogs_and_tour_contacts` maps old booking
statuses to `processing`, `confirmed`, and `cancelled`. It reserves inventory for
valid, unexpired legacy carts in creation order and recalculates their prices
without Student EU. Expired, invalid, mismatched-tour, and unfulfillable old carts
are removed without returning stock that they never reserved. Existing booking
items keep their historical prices. The migration uses recorded availability; it
does not infer or repair historical manual stock adjustments.

Configure the API nginx proxy location with the headers in
`deploy/nginx/api-proxy-headers.conf`, overwriting a client-supplied protocol
header, and use the IPv4 loopback upstream:

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

Validate and reload nginx, then recreate the API and start the expiry worker:

```sh
sudo nginx -t && sudo systemctl reload nginx
docker compose -f docker-compose.yml -f docker-compose.production.yml up -d --force-recreate web cart_expiry
docker compose -f docker-compose.yml -f docker-compose.production.yml logs web cart_expiry
```

The API port is now published only on `127.0.0.1:8000` because Django trusts the
protocol header from the host nginx proxy. A container restart alone does not
apply a changed port binding; use recreation as above. Verify an uploaded image
and blog cover through their returned HTTPS URLs.

`cart_expiry` waits for migrations and sweeps every minute. It requires no Celery
broker or media volume. Cart responses include `expires_at` (`created_at` plus 30
minutes), and cart reads/checkout also clean up expired holds. For deployments
outside Compose, run `python manage.py expire_carts` every minute using cron or an
equivalent scheduler. Existing Celery services can be restarted separately if the
deployment uses them.

Clients keep the existing `/api/v1/tour/` prefix. The new blog endpoints are
`blog/` (list/create) and `blog/<slug-or-id>` (detail/PATCH/DELETE). Reads are
public for published blogs; draft reads and writes require an admin account.
Blog cover images use multipart uploads and share the configured media directory.

Tour responses/writes now include `contact_person_name`,
`contact_person_whatsapp`, and `contact_person_email`. Location names remain
`name`/`description`, and `location_ids: []` or an omitted list is accepted. Student
EU fields remain optional for older clients but do not affect new prices or
inventory. Active ticket categories are adults, youth, children, and infants;
each accepts 0–5 tickets, with at least one ticket in a reservation.

Booking mutation endpoints now require admin access (staff/superuser or the
existing ADMIN/SUPER_ADMIN roles). Item prices and booking totals are calculated
on the server. Cancellation releases tickets once; reopening reserves them again.
The submitted traveler array is retained in order, and cart items are transferred
to the booking in the supplied `cart_item_ids` order.

The dashboard repository is outside this backend checkout. Update
`tour-website-dashboard/app/lib/api.ts` as requested by the frontend contract:

```ts
BOOKING_STATUS_TO_API = {
  processing: 'processing',
  confirmed: 'confirmed',
  cancelled: 'cancelled',
};
```

The API accepts old status names on updates and filters during rollout, while all
new responses use canonical status names. Dashboard statistics retain the old
response keys, with completion and income metrics counting confirmed bookings.
