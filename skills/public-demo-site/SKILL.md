---
name: public-demo-site
description: Use when building a login-free public product demo.
---

# Public demo site for an authenticated product

Class of work: show a private, token-gated product to strangers (a link sent to prospects, a page behind an IP, a review build for a client) without exposing real accounts or opening a new anonymous API surface.

## Default architecture: one ordinary pre-registered account

- Create a normal user through the product's own signup path with an idempotent script (`ensure_demo_user.py`) that only creates/resets/enables that row. No special role, no allowlist, no “demo” branch in business logic.
- The frontend logs in through the **real** `/auth/login` endpoint and calls the **real** authenticated endpoints. Nothing server-side learns it is a demo.
- Credentials enter at build time via env (`VITE_DEMO_USER`, `VITE_DEMO_PASSWORD`) and never appear in source, committed docs, or test fixtures.

Why not an anonymous endpoint: an extra unauthenticated route is a permanent abuse surface (rate limits, moderation, billing) and needs its own prod-disabling gate. A pre-registered account reuses the whole security model. When the user pushes back on a “weird anonymous endpoint”, this is the alternative they mean.

## Interaction rules

- **Lazy auth**: first paint and the seeded sample interactions work with zero network. Log in only on the first action that truly needs a token (upload, save), so the “loads in 3 seconds” claim is not hostage to a login round-trip.
- Token in `sessionStorage`, never `localStorage`; on `401` clear it and retry the login **once**, then show an inline “temporarily unavailable” message. No login modal, no password field, no error dialog in a public demo.
- When credentials are absent, the feature flag (`FEATURE_UPLOAD = hasDemoCredentials()`) disables the action client-side and tests assert **no request is fired**.

## Known limitation to state out loud

A shared account on single-slot session tokens (one active token per user row) means concurrent visitors overwrite each other; the 401→re-login path keeps it working but thrashes under load. Acceptable for a demo link; for a public campaign either issue multiple tokens for that account or stand up real per-visitor accounts — do not silently imply it scales.

## Build-output verification (must run)

1. `npm run build`, then grep `dist/` for the demo password and a build-time sentinel you injected for the test: both must be **0 hits** in the no-credentials build.
2. Run the same grep for every redline term (client names, `官方`, owner phone numbers).
3. Confirm the demo entry actually emits (`dist/demo.html`) and the normal entry is unchanged.
4. End-to-end once against the live API: login → upload a real sample → assert a known result label, and assert `localStorage.length === 0`.

## Pitfalls

- Fixtures for the public page must be assets you own or licensed. Pulling them from an unlicensed scrape set turns the demo into an infringement exhibit; build fixtures by capturing **real** API responses, never hand-authored JSON.
- Password rotation = change env → rerun the ensure script (reset invalidates old sessions) → rebuild and replace the artifact. Document the order; a rebuild alone does not rotate the server-side password.
- Baked-in credentials are public by definition. Say that in the ops doc and keep rotation cheap.
