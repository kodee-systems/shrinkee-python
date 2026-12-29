# Changelog

## 1.0.0 — 2026-12-29, first public release

- Blocking and async clients for one image per request
- `process`, `optimize`, `resize`, and `whoami`
- `process_many` with a concurrency limit
- WebP, AVIF, JPEG, PNG, and JPEG XL
- Retries on 429 and 503, and an idempotency key on each call
