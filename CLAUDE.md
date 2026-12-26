# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Serena, the new media server for UC Berkeley's CollectionSpace museums (BAMPFA, the Botanical Garden, Cinefiles,
PAHMA, UCJEPS), replacing the legacy `imageserver` Django webapp in `cspace-webapps-common`. It serves the images and
documents that the museums' public portals (Glimmer, and any other client of the public Solr cores) link to, deciding
what may be served from the daily Solr ETL's output, and has an admin web app. It is being built one pull request
at a time, following the plan; the design is `docs/design.md`. `README.md` describes what it does.

## Rules that are not negotiable

- **Serena never reads CollectionSpace's Postgres.** Only the daily Solr ETL
  (`ets-berkeley-edu/cspace-solr-ucb`) does. Serena uses the CollectionSpace API, with a read-only service account
  per museum: HTTP Basic, its password a secret in AWS Secrets Manager, never stored anywhere else and never logged.
  Every call to CollectionSpace goes through the Media service, by Media CSID. Two exceptions read the Blobs service:
  a placeholder image an admin gives by its Blob CSID (D330, December 16, 2026), and, for a valid staff request only, an
  internal image whose Blob has no Media record (D342, December 25, 2026). For other internal images, a staff request
  finds the Media CSID by searching the Media service for the Blob.
- **The ETL's daily output is the first source of what may be served.** Each day the ETL job hands Serena, through
  Serena's ETL API, a servable list of every Blob in the museum's public Solr core (`blob_ss`, `card_ss`,
  the primary image field, the audio, video, 3D and 3D texture CSID fields, and `pdf_ss`) with its Media CSID, kind
  and access. A Blob CSID is servable only if that file lists it as public, its kind is one Serena serves, and its
  Media record has no active recall in Serena. Recalls are the only override. Anything else is internal: served only
  to staff, on the staff path (below), never on a public one. Serena never changes the ETL's output,
  and never reads Solr.
- **Serena depends on the public core, not on Glimmer.** Glimmer is one client of the public core; assume there are
  others. Changes on Glimmer's side follow Glimmer's own timeline.
- **Serena keeps serving the legacy URLs its clients use**
  (`…/<tenant>/imageserver/blobs/<blob CSID>/derivatives/<size>/content`, `…/blobs/<blob CSID>/content`, and
  Cinefiles' PDF links with a `linked_pdf:` or `inline_pdf:` suffix). Anything Serena won't serve gets the museum's
  unavailable image (not to be confused with the placeholder image, a real Blob that Serena serves).
- **The light check on a cache miss.** GET the Media record (its Media CSID comes from the ETL's file) and fetch only
  if it exists and isn't soft-deleted; then fetch through the Media service, which returns the record's current file.
  Never compare the record's `blobCsid` with the Blob asked for. The one exception is an internal image, whose record
  must still name the Blob, checked before each fetch and once a day. If Serena knows a Blob had a Media record and none
  names it now, refuse it: never fetch it from the Blobs service.
- **Cached files are never deleted.** A recall stops serving them; it doesn't remove them.
- **UC Berkeley data only in UC Berkeley AWS accounts.** An environment with a real CollectionSpace (production or
  QA) never runs in a personal AWS account; `./serena aws deploy` asks the person deploying to confirm the account.
- **Never read `.env` files, and never put a login, token, key or personal data in the repo, a test or a chat.**
- **No personal data in logs.** The PDF link suffix carries a visitor's email address: strip it before anything is
  logged or recorded, and never forward it. Never log the signature on a signed PDF link, and don't log or record the
  reader's `uid` unless the design says so.
- **The ETL decides what is restricted, per museum.** Never put a museum's rule (an access code, a sensitivity flag)
  in Serena: it acts only on the daily file's listing and `access` value.
- **Restricted files only with a valid signed link,** for a kind the museum allows signed access to (see "Restricted
  files" in the design). Fail closed: a missing, malformed, expired or unmatched signature gets the unavailable image.
- **`…/<tenant>/staffimages/…` answers only a portal's staff link** (signature version 2, `staff_links.py`; "Internal
  images for signed-in staff" in the design, MON-129), with keys apart from version 1's, per museum and portal. The
  public paths never accept one. Every log line for it carries `staff: true`, never the signature or the `uid`, a code
  for a person. A museum with no staff key serves nothing there; never give one a key to try something out.
- **Internal files stay apart from public ones** (`internal_images.py`): objects under `internal/objects/`, cache index
  entries of their own, URLs good for five minutes, and never a cacheable answer. A public path never reads them.
- **Don't describe security weaknesses of the legacy imageserver in this repository** (it's public). Describe Serena's
  own rules instead.
- **Never commit to `main`.** Work on a feature branch and open a pull request. Before committing to a branch,
  `git fetch` and check whether it was already pushed or merged; never amend or rebase a pushed branch.
- The repository owner runs `git push`, `gh pr create` and every AWS command himself: give him the exact commands
  instead of running them.

## Commands

The code follows the BMU (`ets-berkeley-edu/cspace-bulk-media-uploader`): Python 3.11 (`.python-version`) in
`backend/`, the package `serena/` with its tests in `tests/`. Install only from the hash-pinned requirements files,
which `backend/pin-requirements.sh` generates from `backend/requirements.in`, `requirements-dev.in` and
`requirements-tools.in`; never edit them by hand. The dependencies are listed in those `.in` files, not in
`pyproject.toml`, so that Dependabot can regenerate the pinned files itself (decided October 21, 2026).

```sh
cd backend
pip install --require-hashes -r requirements-dev.txt
pip install --no-deps --no-build-isolation -e .
ruff check . && mypy && pytest -q          # what CI runs
pytest -q tests/test_logs.py               # one test file
python -m serena.etl_api --openapi > ../docs/api/etl-v1.json   # after changing the ETL API
python -m serena.worker                    # the worker (servable list check and servability update); same settings as the app
uvicorn fakecspace.app:app --port 8180    # the CollectionSpace simulator (synthetic files and account)
```

The local stack, from the repository's root (Docker only; never AWS or a real CollectionSpace):

```
./serena up            # app, worker, simulator and moto: http://localhost:8300
./serena etl pahma     # a daily refresh through the ETL API with the fake ETL (--failed, --rows N)
./serena failed-update pahma   # record a failed ETL list update, which the worker retries
./serena staff-link /pahma/staffimages/blobs/<blob CSID>/content   # a link signed as a portal's, good for a minute
./serena smoke         # a daily refresh, then one image fetched, stored and served (CI's `stack` job)
./serena logs worker   # follow a service's logs
./serena down          # stop; moto forgets everything
```

AWS (`deploy/README.md`): `./serena aws deploy | plan | status | logs | etl <museum> | replay | fill-cache | pause | resume |
cdn-key | confirm-alerts | destroy | rehearsal-vpc | settings push|set|pull|show|migrate|delete | pipeline | sim-secrets`
(`deploy/aws.sh`, Terraform in `deploy/terraform/`, the production image `deploy/Dockerfile`).
The person deploying runs them in their own AWS account (D277). In the UC Berkeley environments, only Richard runs
them; once an environment holds real data, the deploy pipeline deploys it (D268 to D276).
After changing a `.tf` file, `terraform fmt -recursive deploy/terraform`; after changing a table,
`python -m serena.tables > ../deploy/terraform/modules/core/tables.json` in `backend/` (`tests/test_deploy.py` checks both
the tables and that every `SERENA_` setting Terraform gives the app is one it reads). CI's `terraform` job runs
`fmt -check`, `validate` and `terraform test` with no AWS sign-in.

Local-only code (the seed step and the fake ETL) is in `backend/devtools/`. The simulator is the `fakecspace` package
(github.com/ets-berkeley-edu/cspace-fakecspace, shared with the BMU), pinned with its hash in
`backend/requirements-sim.in`; a change to it is a release of that package, then a new pin here. One store per
museum: in tests, `fakecspace.app.stores[<museum>]` (`store` is PAHMA's). Neither goes in the production image (an AWS environment with the simulator runs them from
the local stack's image). Serena refuses to create tables, or to serve files itself in place of CloudFront, without a
local DynamoDB endpoint.

To change a dependency, edit the `.in` file and run `pin-requirements.sh` with the tools installed
(`pip install --require-hashes -r requirements-tools.txt`). Each museum's configuration is
`backend/serena/museums/<tenant>.yaml`.

The admin app's UI mockup is `docs/mockup/serena-admin-mockup.html` (sample data only). It need not look like the
app, only have the same layout and functions: a change to a page's layout or functions goes into the mockup too. During
a UI review, change only the mockup until Richard says to carry the changes into the app.

The admin web app (Vue, TypeScript, Vuetify) is in `admin/` (the BMU's `frontend/` is the model), with npm
dependencies pinned by its lockfile and installed with `npm ci`. In `admin/`: `npm run lint`, `npm run typecheck`,
`npm test`, `npm run build`; CI's `admin` job runs all four, and `npm audit` runs on every pull request
(security.yml) and weekly, through `admin/scripts/audit.js`: it fails on any advisory not in
`admin/audit-allowlist.json`, on an entry past its review date, and on an entry no longer reported. Add an entry only
for an advisory with no usable fix, with the reason it can't reach production and a review date a month or so out.
Its API is `backend/serena/admin_api.py` (sign-in, the audit log and its export), `backend/serena/admin_settings.py`
(settings), `backend/serena/admin_refreshes.py` (refreshes, overrides, admin
refreshes, alerts), `backend/serena/admin_recalls.py` (recalls, their thumbnails, and Media look up, with
`recalls.py` and `lookup.py`; Media look up reads the Media record from CollectionSpace beside Serena's answer, which never
depends on it) and `backend/serena/admin_requests.py` (the Past requests page, which reads the log through
`backend/serena/requests_log.py`: CloudWatch Logs Insights in AWS, a local log file otherwise). The Selenium tests are in `serenade/`: `tests/` against the local stack only (`./serena test`, `./serena ui`), and `aws/` against a deployed environment (`./serena aws test`, which the person deploying runs, signed in, and in the UC Berkeley environments only Richard; never Claude or CI), and `qa/` on QA (`ucb-qa`; `ucb-stage2` until it's retired) against PAHMA QA's synthetic records (`./serena aws test --synthetic`, checklist section 63; only Richard runs it).

CI (`.github/workflows/ci.yml`) runs, in `backend/`, `ruff check .`, `mypy` and `pytest -q` (the `backend`
job), and a `dependencies` job: the requirements files are in step and `pip-audit` finds no known vulnerabilities.
`.github/workflows/audit.yml` repeats the audit every Monday. `.github/workflows/deploy.yml` is the deploy pipeline
(`deploy/README.md`, The deploy pipeline): started by hand, approved by a reviewer; never started or approved by
Claude.

A pull request that changes only documentation (`docs/`, `*.md`, `LICENSE`, issue/PR templates) skips `backend`;
the `changes` job decides, and a skipped job counts as passing. `dependencies` and
`.github/workflows/security.yml` (`gitleaks` over the whole history) run on every pull request and push, whatever
changed: never add a path filter or a docs-only condition to them. A gitleaks match that isn't a secret goes in
`.gitleaksignore`, by fingerprint, with a comment saying why. Actions are pinned by commit SHA with the version in a
comment; Dependabot (`.github/dependabot.yml`, weekly, grouped) moves both, and the Docker images too
(`backend/Dockerfile`, and moto's in `docker-compose.yml`, which moves with the moto the tests pin). The `stack` job
runs `./serena up` and `./serena smoke`; it isn't a required check.

While working, run only the test files a change affects. Run the full suite once before each commit.

## Documents kept in step with the code

- **Design document** — `docs/design.md`. Change it in the same pull request as the code it describes.
- **API documentation** — `docs/api/etl-v1.json`: the ETL API's OpenAPI description generated from the code; a test
  (so CI) fails when it isn't current.
- **Testing checklist** — `docs/testing-checklist.md`: the checks to do by hand. A pull request that needs checks
  by hand adds a section to it.
- **README.md** — what Serena does and the repository's layout.
- Update the documents once per pull request, not alongside each change.

### Keeping the design document current

- `docs/design.md` on `main` is the only current design. The earlier Google Drive proposals are history. If notes,
  memory or a conversation disagree with it, the document wins: point out the conflict instead of choosing.
- Before any work, `git fetch` and read the current `docs/design.md`. If the owner edited it, build on his version;
  never overwrite it.
- A decision made before there is code goes in on a docs-only branch once it's settled; small ones can be grouped.
  A code change updates the document in the same pull request.
- A settled open question moves out of "Open questions and findings" into the section it belongs in, with the date it
  was decided (for example "decided October 8, 2026").
- Before a pull request that includes code, check that the document matches the code, and list any differences in
  the pull request description.
- The repository is public: live security problems, hostnames, account details and anything else sensitive stay out
  of the document.

## License

Copyright ©2026 The Regents of the University of California. `LICENSE` is the same license as UC Berkeley RTL's
other applications (BOA, Damien, Diablo, the BMU): free to use, copy, modify and distribute for educational,
research and not-for-profit purposes; commercial use needs a license from UC Berkeley's Office of Technology
Licensing.

- Don't change `LICENSE`'s text. The README's License section refers to it (and so will `license` in
  `backend/pyproject.toml`); keep them in step if it ever changes.
- Source files carry no license header; don't add one.
- Don't copy code into the repo from a source whose license is incompatible (GPL and the like). A new package must
  have a permissive license (MIT, BSD, Apache 2.0, ISC or similar).
