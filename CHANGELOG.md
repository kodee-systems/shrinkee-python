# Changelog

## 1.0.1 — 2026-12-30

- The README writes the price in USD, so that no page reads it as a formula
- The README names 403, next to 401 and 402, among the answers that stop a run

## 1.0.0 — 2026-12-29, first public release

- Blocking and async clients for one image per request
- `process`, `optimize`, `resize`, and `whoami`
- `process_many` with a concurrency limit
- WebP, AVIF, JPEG, PNG, and JPEG XL
- Retries on 429 and 503, and an idempotency key on each call
