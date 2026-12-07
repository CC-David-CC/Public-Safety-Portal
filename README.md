# Public Safety Portal

Exercise-scoped public reporting, private receipts, follow-up, final public updates, and loopback producer intake for WebOS. This service is intended for the paired WebOS rehearsal stack; it has no public deployment configuration.

## Database

Apply the migration after Dispatch agency tables and Records release tables:

```sh
psql "$PORTAL_DSN" -X -1 -v ON_ERROR_STOP=1 \
  -f ../police-dispatch/schema.sql -f ../police-dispatch/agency.sql \
  -f ../police-records/schema.sql -f schema.sql -f ../police-records/records_ops.sql
psql "$PORTAL_DSN" -v ON_ERROR_STOP=1 \
  -v police_role=police_training_app -v portal_role=portal_app -f grants.psql
```

Apply the Portal migration after the base Records schema and before `records_ops.sql`, which adds the release workflow and references `police.intake`. Portal schema uses only `police.agency`-enrolled exercises and explicitly enabled `portal.destination` rows. Do not enroll legacy exercises. The Dispatch backend role reads follow-up and attachment metadata and reviews `police.intake`; column grants deny it raw attachment bytes. In the Dispatch **Provision an agency** form, explicitly check **Enable a public resident report destination** and set its label. Unchecked agencies remain private. For command-line provisioning use `publicIntake: true` and `intakeLabel` in the roster, or `python admin.py destination EXERCISE resident community --enable`.

## Gateway

The WebOS host calls `portal.portal(connection, authenticated_subject_or_none, operation, request)`. Registered calls use account-file context; guest calls are posted to the same-origin `/gateway/public-safety-portal`. The gateway must supply identity separately from JSON and allow only `destinations`, `submit`, `receipt`, `follow-up`, `review` for guests. Cap requests at 3 MiB. Intake attachments are JPEG, PNG, or PDF, at most 2 MiB; the backend verifies file signature and SHA-256, then stores immutable bytes. For Files picker submissions, include `sourcePath` and the matching `sourceSha256` only for a registered account whose file context verified the read.

A guest submission includes `exercise`, `destination`, `title`, `location`, `statement`, `mutation` (UUID), and a client-held random `receipt_code`. Keep the code in the current tab until a successful response so a network retry replays the same intake and code. Receipt and follow-up require both exercise and intake id plus the private code. Registered users use their authenticated subject and can call `my-intakes`.

## Producer intake

Provision a producer with `python admin.py producer EXERCISE kiosk "Campus kiosk"`; the bearer is printed once. The `source` slug must match the kiosk event producer. Keep it private. Start `python producer_service.py` with `PORTAL_DSN` set; it binds only to `127.0.0.1`. Producers POST to `http://127.0.0.1:8766/producer/intake` with `Authorization: Bearer TOKEN` and JSON `{ "source":"kiosk", "event_key":"stable-event-id", "title":"...", "location":"...", "statement":"..." }`. Event keys are stable across retries; changed payload under the same key returns 409. Each credential is tied to one exercise and source.

The public web app mounts via `mount(host)` and uses `window-content` as its root class. Build with `npm run build`; `dist/index.html` loads all local assets relatively.
