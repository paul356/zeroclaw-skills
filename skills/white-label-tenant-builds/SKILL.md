---
name: white-label-tenant-builds
description: "Use when building per-client white-label app packages."
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [White-Label, Multi-Tenant, Build, Packaging, Client-Delivery]
---

# White-label / per-tenant builds

Turning a single app into one branded, independently publiable artifact per client (a 白色标签 shell). The deliverable is always three things: a **tenant manifest format**, a **build script** producing `dist-tenant/<tenant_id>/`, and a **checklist** covering brand replacement, store-submission materials, and who provides each item.

## Design rule: parameterize at build, never fork

- One branch per client is the wrong shape — every upstream fix becomes an N-way merge. Keep `src/` tenant-agnostic and put all client variance in `tenants/<id>.json`; the build script copies the compiled output and rewrites only the copies.
- The build must be one command and idempotent: same manifest + same commit ⇒ byte-identical artifact. If the doc says "after building, hand-edit `dist-tenant/.../index.wxml`", the package is not reproducible and "one command per client" is false — replace that step with build-time injection.
- Inject brand strings through explicit placeholder markers and **throw when a marker is not found**. Keying replacement off a literal UI string (searching for the current title text) silently no-ops the first time the copy changes, and the artifact ships with the wrong brand.

## Two profiles, two rule sets

A single "no institution name anywhere" guard is the classic self-own: it blocks the paying client, because a white-label build's whole purpose is to carry *that* client's name.

| | `profile: demo` | `profile: production` |
|---|---|---|
| Client / institution name | **forbidden** | required, from the manifest |
| Authorization evidence | not needed | `authorization_ref` (contract no. / authorization-letter date) mandatory |
| Content source | debranded demo dataset | that client's own content library |
| Both | forbid `官方/指定/独家/唯一/认证/授权中心` claims; forbid pointing `content_dir` at the demo dataset | same |

Validation runs as `build-tenant --check --tenant <id>`: one `ERROR <manifest>: <reason>` line per problem and non-zero exit; `OK <id>` on success.

## Manifest validation worth writing on day one

- `tenant_id` matches `^[a-z0-9_-]+$`, equals the filename, contains no path separators or `..`; resolve the output path and refuse anything outside the output root.
- URLs non-empty ⇒ `https://`, and **reject `localhost`, `127.*`, `::1`, private ranges, and non-443 ports** — mini programs, store review, and domain verification will not fetch a dev host. A sample manifest containing `https://127.0.0.1:8000` teaches the reader to ship a broken build.
- Colors `^#[0-9a-fA-F]{6}$`; ids that index a backend (`museum_id`) must exist in the app's dataset registry — an id mismatch surfaces only at runtime.
- Required-vs-optional fields declared explicitly; a field optional in one profile and mandatory in the other belongs in the table, not in a comment.
- **Guard every manifest string that reaches the artifact, not every field that is *named* like copy.** `brand_short` becomes an in-app "current dataset: …" label and `brand_name` becomes the navigation-bar title; a check wired only to `brand_title`/`brand_subtitle` stays green while the shipped build still advertises a removed capability. Build one `BRAND_FIELDS` list by grepping the build script and templates for every `brand*` interpolation, then mutate **each field individually** — every single-field mutation must make `--check` exit non-zero and name the field.
- **Retired-capability terms belong in the manifest check *and* in the shared copy scanner.** After a capability is removed (search, name lookup, a second entry point), a manifest subtitle promising it is the classic stale artifact: `"photo or type a name"` ships in every tenant package. Reject those terms at build time (`Tenants still advertise a removed capability`), and put the same term list in the copy red-line scanner both clients share, so hardcoded UI strings are caught by the same vocabulary instead of by a second, divergent regex.
- **Writing an app-level config key does not change what the user reads; the page-level key wins.** Mini-program page JSON (`pages/<p>/<p>.json`) overrides `app.json` for the same field — a template that pins `"navigationBarTitleText": "展品查询"` leaves every tenant's home title unchanged no matter how correctly `brand_name` is injected into `app.json`, and the per-field mutations of the manifest check all go red while the artifact stays wrong. It protected a value nobody renders. After injecting, `grep -rn "navigationBarTitleText" <src>/pages` and either delete the page-level pin (so the app-level injection applies) or inject at page level too; verify against the **built artifact** by printing both scopes (`page: <x>` / `app : <y>`), not just the parsed manifest. Same trap for any per-page override of an injected value: `window`, `navigationStyle`, `usingComponents` defaults.

## Datasets: a debranding scrubber is not a production pipeline

A scrubber written for public demos deletes provenance, donor/accession text, and every sentence naming an institution. Running a paying client's content through it yields a quietly mutilated library — cards that lose their entire provenance section — and nobody notices until the client reads one.

- Keep two explicit pipelines: `build_demo_dataset` (lossy, debranded, logged) and the production content pipeline (published, reviewed, lossless). State in the doc that they are **not interchangeable**.
- A lossy demo builder must print what it dropped (cards losing provenance, facts removed) so the loss is a number, not a surprise.

## Runtime environment: inline it when the host has no `process`

Mini-program and sandbox runtimes expose no environment variables. Values injected only through `process.env` at compile time fall back to source defaults on-device — classically `http://127.0.0.1:8000`, so every request fails on a real phone while local tests pass.

- Read env at build, then **write the resolved values into the artifact** as a constant (e.g. `BUILD_ENV` in the copied `config/index.js`); the runtime reads that constant.
- Verify in the artifact, not the source: `grep` the built `config/index.js` for the tenant's API base URL and assert `process.env` appears **zero** times.

## The packaging doc is a script, not prose

Every command block in the delivery doc gets executed end-to-end by whoever writes it, in a fresh worktree, before the PR is reviewable.

- `python -m scripts.build_x` fails with `No module named scripts` when the directory has no `__init__.py` — invoke `python scripts/build_x.py`.
- Compile-time artifacts (audio manifests, generated registries) must be produced *before* the packaging step; put that in the step order, not a footnote.
- Name dependencies by artifact, not by "the audio PR": a mislabeled dependency sends the reader to the wrong branch and they "fix" an implementation that was never involved.

## Delivery checklists (the actual client-facing output)

- **Brand replacement table**: item · where it is changed · what it becomes · who provides it. Cover name, icon, splash, in-app copy, theme color, customer-service contact, privacy-policy URL, user agreement, share text.
- **Store-submission table**: appid, verified entity, category, privacy policy, filing/备案, brand assets, content final-approver (name + title), code package, content data, review-note template, rejection-response notes — each with a responsible party and a timing.
- **Non-removable items**: legally mandated disclosures (e.g. an "AI-generated content" label) are marked "must keep, not removable under white-label" so a client cannot ask them away.
- State plainly which responsibilities stay with the client: appid, entity, category, filing, privacy policy, and **content final sign-off** — the shell never ships under the vendor's own account.

## Verification before reporting done

1. Build a production-shaped tenant with a **fictional** client name; assert the artifact's title/config carry it.
2. Negative tests: demo profile rejects an institution name; production without `authorization_ref` fails; `content_dir` at the demo dataset fails; `localhost` URL fails; unmatched brand marker throws.
3. `grep` the built artifact for placeholder residue and for `process.env`.
4. Run the whole documented command sequence, including the dataset step, in a scratch output dir; report the real exit codes.
5. Diff the PR against its base and confirm it touches only manifest/build/script/doc/test files — no page logic, no vendored dataset.
