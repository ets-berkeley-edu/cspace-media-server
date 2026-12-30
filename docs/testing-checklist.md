# Serena testing to do (checks by hand)

These are things Claude couldn't test, to be checked by hand. The list was started on October 8, 2026, when the
repository was set up. Tick an item when it's done, and note anything odd under it.

Change this file through pull requests, like `docs/design.md`. When a pull request needs checks by hand, add a
section here in the same pull request.

**Testing a pull request locally.** The checks and the code change together, so take both from the pull request's
branch, in the same clone:

```
git switch <the pull request's branch> && git pull && ./serena down && ./serena up
```

Then read this file in that clone (or on GitHub on that branch, never on `main`). `./serena up` prints the branch and
commit it built, and the admin app's header shows them beside "Local · simulator", for example
"Local · simulator · feature/x @ 1a2b3c4". If they don't name the pull request's branch and latest commit, you're
testing other code: run the line above again. "+ local changes" means the clone has changes not yet committed.

## 1. A replaced image is served on a cache miss (10 minutes, once Serena is in QA; steps 1 and 3 done November 7, 2026)

**Audit of December 7, 2026.** Steps 1 and 3 passed on ucb-stage2 on November 7, 2026, as section 63's tests: T125
(record 021, its image replaced and not cached, served the new image on a cache miss) and, after the next ETL run, T131
and T132 (021's old Blob not listed, its new Blob served). Step 2's look at the log for no request by the old Blob CSID
stays by hand, and no one has recorded it.

Replacing a Media record's image creates a new Blob. Until the next daily update, clients still request the old
Blob CSID. On a cache miss Serena checks only that the Media record exists and isn't deleted, then fetches through the
Media service, which returns the record's current image (decided October 9, 2026).

Set up, on a test tenant: pick a Blob CSID that the last updated servable list has as public and that isn't in
Serena's cache yet. After the daily update, replace the image on its Media record in CollectionSpace. Don't wait for
the next daily update.

- [x] Request the old Blob at its legacy URL (`…/<tenant>/imageserver/blobs/<blob CSID>/derivatives/<size>/content`).
  Expect the new image, not the old one and not an error.
- [ ] In Serena's log, expect the light check for that Media record, then a fetch through the Media service
  (`media/<media CSID>/blob/derivatives/<size>/content`), and no request by the old Blob CSID.
- [x] After the next daily update, expect the old Blob's URL to get the museum's unavailable image, and the new
  Blob's URL to get the new image.

## 2. A soft-deleted Media record isn't served on a cache miss (10 minutes, once Serena is in QA; done November 7, 2026)

**Audit of December 7, 2026.** Passed on ucb-stage2 on November 7, 2026, as section 63's T127 (record 025, soft-deleted
and not cached: the unavailable image twice, reason `media_deleted`, and no `fetched` entry, so nothing was stored).

The Media service returns soft-deleted Media records and their files, so Serena's light check must catch them.

Set up, on a test tenant: pick a Blob CSID that the last updated servable list lists as public and that isn't cached, and
soft-delete its Media record in CollectionSpace.

- [x] Request the Blob at its legacy URL. Expect the museum's unavailable image.
- [x] In Serena's log, expect the light check finding the record deleted, the reason `media_deleted`, and no fetch.
- [x] Expect nothing new in Serena's bucket for that Blob.

## 3. A Media record with no image gets the unavailable image (10 minutes, once Serena is in QA; done November 7, 2026)

**Audit of December 7, 2026.** Passed on ucb-stage2 on November 7, 2026, as section 63's T128 (record 028, its file
removed). PAHMA QA answers the Media service's fetch with an error other than 404, so the reason there is
`cspace_error`, not `no_file`. Step 2's second look led to pull request 202, which split `cspace_error` from
`cspace_refused` (design.md's reason table).

Set up, on a test tenant: pick a Blob CSID that the last updated servable list lists as public and that isn't cached, and
remove the image from its Media record in CollectionSpace.

- [x] Request the Blob at its legacy URL. Expect the museum's unavailable image, not an error.
- [x] In Serena's log, expect the light check to pass and the Media service's fetch to fail, with the reason
  `no_file`. Note the status CollectionSpace returned; if it isn't 404, the reason will be `cspace_error` (`cspace_refused` for 401 or 403), and the
  fetch's handling of that status needs a second look.

## 4. The ETL API with each museum's real token (15 minutes, once Serena is deployed to QA; steps 1 and 3 done for PAHMA, November 6, 2026)

**Audit of December 7, 2026.** For PAHMA only: PAHMA QA's nightly ETL job has pinged ucb-stage2, started refreshes and
uploaded real lists of about 969,000 rows since November 6, 2026, each received with the ETL's row count. No one checked
the stored lists' KMS key separately. Still to do: step 2 (needs a second museum's token), step 4 (rotation against the
real ETL's token file, with the ETL team; section 57 proved it only with the simulator) and step 5; and steps 1 and 3
for each museum added.

Serena's tests use tokens made up at run time and moto in place of AWS. These checks need the QA deployment, each
museum's token secret in Secrets Manager, and a call from the ETL server (the only place the load balancer accepts
`/etl/` from).

- [x] From the ETL server, `GET /etl/v1/ping` with each museum's token. Expect `200` and `{"museum": "<that museum>"}`.
- [ ] With one museum's token on another museum's path (`POST /etl/v1/museums/<other>/refreshes`), expect `403`.
- [x] Start a refresh, then upload a real day's servable list (gzip). Expect `received`, with the row count the ETL
  reports, and the file in the museum's bucket under `servable-list/<refresh ID>/`, encrypted with the museum's KMS key.
- [ ] Rotate one museum's token (new one in `current`, old one in `previous`). Within 5 minutes both work; after
  `previous` is cleared, only the new one.
- [ ] In CloudWatch, search Serena's logs for the tokens: expect no match.

## 5. A whole daily refresh through the worker, in QA (30 minutes, once Serena and the ETL change are in QA; steps 1, 3, 5 and 6 done for PAHMA, November 2026)

**Audit of December 7, 2026.** From PAHMA QA's real nightly refreshes on ucb-stage2 since November 6, 2026. Step 1: they
go from started to updated after the Solr refresh. Step 3: the update of about 969,000 rows takes 20 minutes or more,
and ran the worker out of memory until pull request 199 (section 61); no one wrote down the check's own time. Step 5: on
November 5 a worker stopped mid-update, and its replacement claimed the step again. Step 6: on November 5 a real list
failed its check on the delta threshold, though not with a file 10% smaller. Steps 2 and 4 have no record.

The tests run whole refreshes against moto with synthetic servable lists. These checks use a real servable list, DynamoDB and S3.

- [x] Run one museum's ETL job against QA. Expect the refresh to go `started`, `received`, `checking`,
  `updating`, `updated`, after the Solr refresh, and the servability table to hold exactly the servable list's rows for that museum.
- [ ] On the ETL server, compare the servable list's row count with the number of `blobmedia_ss` values in the
  museum's public core: expect them equal.
- [x] Note how long the servable list check and the servability update took for the largest museum (PAHMA), and the worker's memory.
- [ ] The next day, expect the servable list check's added, removed and changed counts to match a diff of the two files.
- [x] Stop the worker's task during a servability update; a new task starts. Expect the servability update to start again after about
  5 minutes and end `updated`, with the table matching the servable list.
- [x] Upload a file with 10% of the rows removed: expect `check_failed`, the delta as a percentage, and the table
  unchanged.

## 6. Alerts by email, in QA (15 minutes, once Serena and its SNS topic are in QA; step 5 done December 3, 2026)

**Audit of December 7, 2026.** Step 5: ucb-stage2's and ucb-prod's subscriptions are confirmed with authentication
(`ConfirmationWasAuthenticated` true, December 3, 2026), so unsubscribing needs an AWS sign-in. No one clicked the link
itself. Steps 1 to 4 have no record: alerts fired in QA (deadline alerts before November 10, a failed check and
overrides on November 5), but no one recorded the emails. Since pull request 257 they go to RTL Ops's list.

The tests use moto's SNS. These checks need the real topic and the team's mailing list subscribed to it.

- [ ] Set a museum's deadline a few minutes ahead in the admin app (or its Settings item) and start no refresh for it.
  Use a museum the ETL job doesn't refresh in that environment: a refresh that started since the previous day's
  deadline counts, so last night's ETL refresh would meet it (decided November 10, 2026, section 65).
  Expect one email to the mailing list within 5 minutes after the deadline, naming the museum, the refresh date and what
  to do, and one alert record. Expect no second email on the next passes.
- [ ] Make a servable list check fail (upload a servable list with a bad kind). Expect an email titled "A servable list check failed" with the refresh ID
  and the reason.
- [ ] Check the email has no personal data and no link with a token or signature in it.
- [ ] Make a servable list check fail only on the delta threshold, then override it in the admin app. Expect an email
  titled "An admin overrode the delta threshold" within 5 minutes (the web app records the alert; the worker sends it
  on its next pass), with the refresh ID and the reason. Do it again on a second refresh: expect a second email.
- [x] Try to unsubscribe from the email's link without signing in to AWS: expect it to be refused (the subscription
  requires authentication to unsubscribe).

## 7. Signed URLs through CloudFront, in QA (15 minutes, once Serena is in QA; steps 1, 2, 4 and 5 done by the AWS tests)

**Audit of December 7, 2026.** Steps 1, 2, 4 and 5 are the AWS tests T95 to T97, T103 and T104. They passed on stage 1
(October 26, 2026) and on personal-stage2 (November 1 and 2), on the same Terraform as ucb-stage2. On ucb-stage2 itself,
section 63's runs of November 7 got signed 302s with `private, max-age`, and T130 made a real recall. Steps 3 (after
`Expires`) and 6 (rotating the signing key, with Ops) have no record.

The tests check the signature against a key made at run time and serve files through the local stand-in.

- [x] Request a cached image at its legacy URL. Expect a 302 to `<CloudFront>/<tenant>/objects/<sha256>?Expires=…`,
  with `Cache-Control: private, max-age` of 15 to 30 minutes, and the image from CloudFront.
- [x] Request the same URL without its query string, and with a changed `Signature`. Expect 403 from CloudFront.
- [ ] Request it again after `Expires`. Expect 403.
- [x] Two requests in the same 15-minute window get the same URL; the second is served from CloudFront's edge cache
  (`X-Cache: Hit from cloudfront`), which checks that the signature's parameters are left out of the cache key.
- [x] Take the image's Media record down in the admin app. Expect the legacy URL to get the unavailable image at once,
  and the signed URL already handed out to stop working when it expires.
- [ ] Rotate the CloudFront signing key (new key in the key group and the secret). Within 5 minutes, new URLs use the
  new key pair ID and work.

## 8. Each museum's CollectionSpace service account (10 minutes per museum, once the accounts exist; steps 1 to 3 done for PAHMA)

**Audit of December 7, 2026.** For PAHMA only. QA's account: section 63's runs on ucb-stage2 (November 7, 2026) served
cache misses, gave 025 `media_deleted` and 027 `media_gone`, and fetched each kind of synthetic file. Production's
account: personal-prod fetched production images on October 25 and 26. No one noted the `workflowState` seen or the
content types of real 3D, audio and video files. Still to do: step 4 (a wrong password), and every step for each museum
added.

The tests run against the CollectionSpace simulator, which can't show whether a real tenant's account works, whether
its soft-delete states are the ones Serena looks for, or what a real Media service returns for each kind.

Set up: the museum's read-only service account exists, and its secret (`{"username": ..., "password": ...}`) is in
Secrets Manager. Run these from a shell with the AWS profile set, without printing the secret.

- [x] Light check on a public Media record. Expect it reported as existing.
- [x] Light check on a soft-deleted Media record, and on a made-up Media CSID. Expect deleted, then gone. Note the
  `workflowState` value the soft-deleted record shows.
- [x] Fetch a derivative and the original of an image, and a file of each other kind the museum has. Expect 200 and
  the content type for each; note any that differ from the kinds in the design.
- [ ] Change the secret's password to a wrong one for a moment, then back. Within 5 minutes expect a 401 that isn't
  retried, and nothing about the password in the log.

## 9. Cinefiles' restricted PDFs through Glimmer's signed links, in QA (20 minutes, once Glimmer signs its links in QA and Serena is in QA)

The tests check the signature with synthetic keys and links. This checks that Glimmer and Serena agree on real ones.

Set up: the QA signing key is in Serena's secret and Glimmer's credentials, with matching fingerprints (the
operations task). Pick a restricted PDF (a Cinefiles document whose access code isn't World) and a public one. Use a
test reader's Glimmer account.

- [ ] Signed in to Glimmer, open the restricted document's PDF ("view full size" and the embedded viewer). Expect the
  PDF, and the redirect sent with `Cache-Control: no-store`.
- [ ] Copy the PDF link, remove its query string, and open it in a private window. Expect the unavailable image.
- [ ] Change one digit of `uid` in the link. Expect the unavailable image; Serena records `signature_invalid`.
- [ ] Wait past the link's lifetime (or use a link from a page left open that long). Expect the unavailable image and
  `signature_expired`; reloading Glimmer's page gives a working link.
- [ ] Signed out, open the public document's PDF. Expect the PDF.
- [ ] Take the restricted PDF's Media record down in the admin app. Expect the unavailable image even with a fresh
  signed link; then unlock it.
- [ ] In Serena's log, find the served entry: it shows `signed` and the key ID, and no `uid`, `sig` or `exp`. In the
  webapps host's Apache access log, expect no `uid` or `sig` values.
- [ ] Rotate the QA key in the order the design gives. Links signed before and after the switch both work during the
  hour that follows.

## 10. Real files on a cache miss, in QA (30 minutes, once Serena is in QA; steps 1 and 4 to 7 done for PAHMA)

**Audit of December 7, 2026.** For PAHMA only. Step 1: production derivatives through personal-prod (October 25 and 26,
2026), and the synthetic records' originals in section 63. Step 4: PAHMA lists JPEG 2000 only as catalog cards; 040's
JP2 original gets `wrong_content_type` (T114). Step 5: a 192 MB TIFF was fetched in about 2 seconds on ucb-stage2
(November 5). Apache's proxy timeout no longer matters, since webapps redirects to Serena instead of proxying (D311,
section 75). Step 6: T120 (six requests at once). Within a task, simultaneous requests wait on one fetch, so with two
web tasks expect up to one `fetched` entry per task. Step 7: T121 and T127. Still to do: step 2 (real 3D files exist
only in production) and step 3 (Cinefiles isn't in any environment).

The tests use the simulator's small synthetic files. This checks what the museums' real files look like.

- [x] For each museum, request a derivative and (where served) the original of a few images that aren't cached.
  Expect each served, and a `fetched` log entry with its size and time.
- [ ] Request a 3D file at each museum that has them. Note the content type CollectionSpace sends (Serena's log shows
  it on a `wrong_content_type` refusal). If real 3D files arrive as a type Serena doesn't allow, such as
  `application/octet-stream`, stop and decide whether to allow it.
- [ ] Request a few Cinefiles public PDFs, old and new. Expect each served; any `wrong_content_type` means a PDF
  without `%PDF-` in its first 1024 bytes: note it.
- [x] Note whether any museum has JPEG 2000 (`image/jp2`) originals. Serena refuses them as `wrong_content_type`.
- [x] Request the largest original image you can find (a TIFF of several hundred MB). Note how long the first
  request takes. It must finish within the load balancer's 300 seconds and within the proxy timeout of Apache on the
  webapps host (Apache's own default is 60 seconds; DevOps raises it to match). The second request is a hit.
- [x] Request a file that isn't cached from two browsers at the same moment. Expect one `fetched` log entry, and both
  served.
- [x] Request a Blob whose Media record is soft-deleted, twice within 10 minutes. Expect one light check in
  CollectionSpace's access log, not two.

## 11. The local stack on a Mac (15 minutes, before merging pull request 10; done October 12, 2026)

**Audit of December 7, 2026.** Run by Richard before pull requests 19 and 20 merged: his run found the smoke test
failing after earlier nights, which 20 fixed. The base images' digests were noted on October 12 and 22, 2026, in the
team's notes; they aren't yet pinned in the Dockerfiles. Steps 2, 3 and 6 are also serenade's T1, T7, T9 and T17, which
passed in the full `./serena test` of November 16, 2026 (pull request 223). CI's `stack` job runs `up` and `smoke`.

CI's `stack` job runs the stack on Linux. This checks it where the team develops.

- [x] With Docker Desktop running, from the repository's root: `./serena up`. Expect "Serena (Local · simulator) is up"
  within a couple of minutes, and nothing else on ports 8300, 8380 or 9300. If the BMU's stack is running, both run.
- [x] `./serena etl pahma`. Expect `updated`, one servable list check warning (PAHMA's first servability update, so the delta threshold
  doesn't apply), and sample addresses for an image and a catalog card. Open the image one in a browser: expect a grey
  square. Open it again: expect the same, now from Serena's store (`./serena logs --no-follow web | grep '"fetched"'`
  shows one fetch).
- [x] `./serena etl cinefiles`. Open the `pdf` sample: expect a one-page PDF. Open the `pdf (restricted)` sample:
  expect the unavailable image (no signed link).
- [x] `./serena etl bampfa --failed`. Expect a note that Serena wasn't called, and no new BAMPFA refresh in Serena.
- [x] `./serena smoke`, after the refreshes above. Expect "Smoke test passed".
- [x] `./serena etl pahma --rows 3`. Expect `check_failed`, with the threshold explained: 17 of PAHMA's 21 rows (its 20
  plus the placeholder image) would be removed, 80.95%, more than its 5% threshold. This is the servable list check protecting the servability table, not a fault.
- [x] `./serena down`, then `./serena up` and `./serena etl pahma` again: everything starts afresh.
- [x] Note the digest of each base image under this item, so a later pull request can pin them by digest too:

  ```
  docker buildx imagetools inspect python:3.11-slim | grep -m1 Digest
  docker image inspect --format '{{index .RepoDigests 0}}' motoserver/moto:5.2.3
  docker image inspect --format '{{index .RepoDigests 0}}' node:22-alpine
  ```

  `python:3.11-slim` is the base of the image built from `backend/Dockerfile`; Docker Desktop keeps it as build cache,
  not as a named image, so its digest comes from Docker Hub (or `docker pull` it first and use `docker image inspect`).
  The other two are the `moto` and `admin` containers' images. Each line ends in `sha256:…`, the digest to pin.

## 12. The admin app, locally (15 minutes, before merging a pull request that changes the admin app's sign-in; done October 11, 2026)

**Audit of December 7, 2026.** Run by Richard (pull request 24 was made "from your checklist section 12 run"). T40 to
T46 automate steps 1 to 7 and passed on November 16, 2026. Step 8's first run failed, and pull request 24 fixed it. Its
rerun isn't recorded, but the same sign-in tests pass under `./serena test`, and `./serena ui` now runs more than 2
tests.

The unit tests stub the API, and CI doesn't run a browser. This checks the app in Chrome.

- [x] `./serena up`, then open http://localhost:5373/admin/. Expect the sign-in page with the five museums.
- [x] Sign in to PAHMA as `admin` (password `admin`). Expect PAHMA's overview, and the museum menu in the header.
- [x] Open "API documentation". Expect Swagger UI listing the ETL API's endpoints, with no "Try it out" button, and
  nothing in the browser's console about the Content-Security-Policy.
- [x] Open "Audit log". Expect the sign-in, with `admin` and the time.
- [x] From the museum menu, sign in to BAMPFA as well, as `admin`. Expect both in the menu, and switching between them.
- [x] Sign out of PAHMA. Expect BAMPFA still signed in.
- [x] Two sign-ins that must be refused. The simulator's accounts have their name as their password: `admin` is a
  Serena admin of every museum, `pahma-admin` of PAHMA only, and `viewer` of none. Go to
  http://localhost:5373/admin/sign-in and:
  - sign in to BAMPFA as `pahma-admin` (password `pahma-admin`). Expect it refused, with a message naming the
    `Serena_Admin` role;
  - sign in to PAHMA as `viewer` (password `viewer`). Expect the same.

  Expect the museum menu unchanged: BAMPFA still signed in as `admin`, and PAHMA not signed in.
- [x] `./serena ui`. Expect 2 passed (needs Chrome and python3.11).

## 13. Admin sign-in against a real museum, in QA (15 minutes per museum, once Serena is in QA; step 1 done for PAHMA, November 5, 2026)

**Audit of December 7, 2026.** Step 1: Richard signed in to ucb-stage2 with his own PAHMA QA account on November 5,
2026. The team's notes of November 5 and 6 recorded steps 2 to 5 as not done, with nothing since. Section 63's T109
checks the audit-log half of step 2.

Set up: the museum's CollectionSpace administrators have created the `Serena_Admin` role in QA and given it to you.

- [x] Sign in to the museum with your own QA account. Expect the overview.
- [ ] In Serena's log, find the sign-in: the museum, and no username or password. In the audit log, your username.
- [ ] Sign in with a wrong password. Expect "don't work", and nothing in the audit log.
- [ ] Have the role removed from your account, then sign everyone out from another admin's session. Expect your
  next request to need a new sign-in, which is refused with the role named.
- [ ] Check the cookies in the browser's developer tools: `serena_admin_<museum>`, HttpOnly, Secure, SameSite Strict,
  path `/admin`.

## 14. Refreshes and alerts in the admin app, locally (20 minutes, before merging a pull request that changes them; done October 12, 2026)

**Audit of December 7, 2026.** Run by Richard on October 11 and 12, 2026 (pull request 25: "Richard ran checklist
section 14 on his Mac"), and its wording was fixed from that run. T16 to T19, T23, T25 and T37 automate it and passed on
November 16, 2026; step 6 is now the dry-run Manual refresh, which T19 covers.

The API's tests cover each action, and the pages were checked in a headless browser in Claude's workspace. This
checks them in Chrome on a Mac. Start afresh: `./serena down && ./serena up`, then open http://localhost:5373/admin/
and sign in to PAHMA as `admin` (password `admin`).

About alerts: the watchdog runs in the worker every 5 minutes. Past 08:00 Pacific, its first pass raises "Today's refresh
isn't finished by the deadline" for every museum, because no refresh has started: acknowledge PAHMA's. A failed
servable list check raises its own alert at once, from the worker. The app checks for new alerts on every page change and
every minute, so an alert appears within a minute of being raised: the bell at the top right gets a red badge with the
number of unacknowledged alerts, and a one-line banner under the top bar names the newest one, with "Open alerts". Both
go once every alert is acknowledged on the Alerts page (the bell opens it).

- [x] In a terminal: `./serena etl pahma`. Expect `pahma-<today>-1: updated`, one servable list check warning
  (PAHMA's first servability update, so the delta threshold doesn't apply), and the counts: `servable list: 21 rows`
  (the 20 synthetic rows plus PAHMA's placeholder image) and `servability update: 21 written, 0 deleted, 0
  unchanged`. In the app, open "Past refreshes": expect that refresh, `Updated`, with 21 in the Rows column.
- [x] In a terminal: `./serena etl pahma --rows 3`. Expect `check_failed` and `servable list: 4 rows; 0 added, 17
  removed, 0 changed (80.95% of the last servability update's 21 rows)`. In the app, open "Past refreshes", then the
  refresh: expect "Servable list check failed", the problem (80.95% of the rows would change; the threshold is 5%), and
  a red button, "Override the delta threshold". Within a minute, expect the banner, and the Alerts page (the bell), to show
  "A servable list check failed" for that refresh.
- [x] Click that button. A dialog opens with a Reason box. Its red button, "Override the delta threshold", says "Give
  a reason first." under the Reason box if you click it without one (section 21). Type one and click it. Expect:
  - the banner, with "2 alerts: An admin overrode the delta threshold" ("A servable list check failed" stays until
    acknowledged), and the bell's badge showing 2 (or one more, if the deadline alert is still waiting);
  - after reloading the page, the same refresh `Updated by override`, with no red button, its reasons naming the override and
    its check's warnings saying the delta threshold was skipped.
- [x] Click "Open alerts" in the banner and acknowledge each alert. Expect the banner and the badge gone once none is
  left, and the alerts with your name and the time.
- [x] In a terminal: `./serena etl pahma`. Expect `pahma-<today>-3: check_failed` and `servable list: 21 rows; 17 added,
  0 removed, 0 changed (425.0% of the last servability update's 4 rows)`: after the override, Serena serves the
  3-row list (4 rows with the placeholder image), so the default 20 rows are far over the delta threshold. This is
  on purpose: leave the refresh `check_failed` (open), and the manual refresh below repairs it.
- [x] In a terminal: `./serena etl pahma --rows 3 --file-only > /tmp/pahma-servable-list.tsv` (the stand-in for running
  the ETL list script on the ETL server). In the app, open "Manual refresh" (in the Admin group) and choose
  "Upload a file". Choose the file (in the Mac file picker, press Cmd+Shift+G, type `/tmp/pahma-servable-list.tsv` and
  press Return). The refresh date starts as today, with a calendar picker; leave it. Type a reason, tick "This
  servable list was made from the live public core" and click "Check the servable list" (clicked too soon, it says
  what's missing under each field: section 21). Confirm closing the open `check_failed` refresh. Expect, on the page,
  "Your check:" with the new refresh, then "Waiting for the servability update"; click "Run the servability update"
  and expect `Updated`. On "Past refreshes", expect the `check_failed` refresh now `Abandoned`, its reasons naming the
  manual refresh, and the new one tagged "manual refresh · uploaded list".
- [x] Open "Audit log". Expect the override, each acknowledgement, the manual refresh and its "update run", each with
  `admin`. Expect the
  ETL's calls too, by `ETL (pahma)`, which key `current`: for each `./serena etl pahma`, an `etl_refresh_start`, an
  `etl_servable_list_upload` (with its rows) and an `etl_check_request`; and each refresh's outcome, by `refresh
  pahma-<today>-<n>`: `refresh_outcome` with `updated` or `check_failed`, and `abandoned` for the one the manual
  refresh closed. Nothing for the fake ETL's polls.
- [x] In a terminal: `./serena logs --no-follow web | grep threshold_overridden`. Expect the override's alert, logged
  once by the web app, which records it; the worker emails it, and locally there's no email topic. Then
  `./serena logs --no-follow worker | grep '"threshold_overridden": true'`: expect one line, the
  override's "servable list check done".

## 15. Settings, sorting and the audit log in the admin app, locally (20 minutes, before merging a pull request that changes them; done by November 16, 2026, by serenade)

**Audit of December 7, 2026.** No by-hand run is recorded. Serenade's T21, T29 to T33, T38, T48 and T87 to T89 automate
steps 1 to 9 and the export's file and audit entry, and passed in the full run of November 16, 2026 (pull request 223).
Not automated, and with no record: step 10's look at the CSV in Excel, and the Audit log's sorting.

The API's tests cover each setting, its bounds, the alerts, the export and the daily removal of old audit entries. This
checks the pages in Chrome. Start afresh from the pull request's branch (see the top of this file), open
http://localhost:5373/admin/ and sign in to PAHMA as `admin` (password `admin`).

- [x] Open Settings (the gear at the top right, left of the museum menu). Expect the title "PAHMA Settings", and six cards: Watchdog (deadline 08:00), The ETL job (poll
  interval 15, step timeout 1800), Servable list check (delta threshold 5), Size limits (image 500, catalog card 500, 3D
  model 1024, PDF 200), Audit log (90 days) and Placeholder image ("none: the generic picture"; section 22), each "default value".
- [x] Click "Change" beside the step timeout. Type `10` and a reason, and click "Save". Expect "Give a whole number
  from 60 to 7,200." under the field, the dialog still open (section 29); click "Cancel": the value unchanged. Click "Change" again, type `900` and a reason, and save. Expect 900, "changed; default value
  1800", and a "Use default" button.
- [x] Open "Audit log". Expect a "settings change" entry for `etl_step_timeout_seconds` with Before 1800, After 900 and
  your reason.
- [x] Back on "Settings", click "Use default" beside the step timeout, give a reason and confirm. Expect 1800 and
  "default value" again.
- [x] Change the delta threshold to `12.5`, with a reason. Within a minute, expect the banner: "An admin changed a
  setting", naming the delta threshold, from 5.0 to 12.5, and your reason. Set it back with "Use default"
  (another alert). Acknowledge both.
- [x] Change the audit log's retention: the choices are 90 days and 6, 12, 18, 24 and 36 months. Choose 6 months, give
  a reason and save. Expect "6 months" and an alert as above. (A fresh stack has no entries older than 90 days, so no
  warning about entries to be removed appears.)
- [x] In a terminal, make some refreshes: `for i in $(seq 30); do ./serena etl pahma > /dev/null; done` (about a minute).
  Open "Past refreshes". Expect 25 rows, newest first, and, at the foot of the table, "Items per page" (10, 25, 50, 100)
  and the pages. Click "Last change" in the header: expect the oldest refresh first, taken from all 30, not only the
  page on screen; click again for newest first, and a third time for oldest first again (a column is always sorted, one
  way or the other; there's no unsorted state). Choose 100 per page: expect all 30 on one page.
- [x] Expect every page's title but the Overview's to start with "PAHMA" (for example "PAHMA Past refreshes", "PAHMA
  Manual refresh", "PAHMA Media look up", "PAHMA refresh pahma-<today>-1").
- [x] Open Alerts (the bell) and "Audit log": expect the same sorting by any column's name (on the Audit log, every column but
  Details), and the same choice of page sizes.
- [x] On "Audit log", click "Export CSV". Expect a file `serena-audit-pahma-<today>.csv`. Open it in Excel: expect
  the columns time (UTC), admin, action, target and details, oldest first, and nothing run as a formula. Reload the
  page: expect an "audit export" entry at the top, with the number of entries.

## 16. The Past requests page, locally (15 minutes, before merging a pull request that changes it; done October 12, 2026)

**Audit of December 7, 2026.** Passed by hand on pull request 30 (pull request 31: "section 16 already passed on #30"),
on October 12, 2026. T8, T52 and T54 to T62 automate the steps and passed on November 16, 2026.

The API's tests cover the four queries, the museum filter, the one-minute cache, a slow or failed query and the CSV
export. Locally the page reads a log file inside the app's container in place of CloudWatch, so this checks the page
and the log lines; the CloudWatch queries themselves are checked once Serena is in QA (see design.md, Open questions).
Start afresh from the pull request's branch (see the top of this file).

- [x] In a terminal, in your clone, paste these lines as they are. They run the smoke test (a refresh, then one image
  fetched from the simulator: "served", cache miss), pick its image's path out of the last line, and ask for three more:
  the same image again ("served", cache hit), a CSID that isn't in PAHMA's servable list, and a bad CSID with a signed
  link's `uid` and `sig` (both "unserved", not listed):
  ```
  path="$(./serena smoke | sed -n 's|.*and \(/pahma/[^ ]*\) fetched.*|\1|p')" && [ -n "$path" ] && echo "Image: $path" &&
  curl -s -o /dev/null "http://localhost:8300$path" &&
  curl -s -o /dev/null http://localhost:8300/pahma/imageserver/blobs/0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b/content &&
  curl -s -o /dev/null "http://localhost:8300/pahma/imageserver/blobs/not-a-csid/content?uid=12345&sig=abc" &&
  echo "Done: 2 served, 2 unserved"
  ```
  Expect "Image: /pahma/imageserver/blobs/<CSID>/derivatives/Medium/content" and "Done: 2 served, 2 unserved". If
  neither appears, the smoke test failed (its message is above them): start afresh with `./serena down && ./serena up`.
- [x] Open http://localhost:5373/admin/ and sign in to PAHMA as `admin` (password `admin`). Open "Past requests" (in the menu,
  under Media records). Expect a spinner and "Reading Serena's log…" for a moment, then the title "PAHMA Past requests" and
  "Last 24 hours" chosen.
- [x] Under "By day", expect today with 2 served and 2 unserved ("not listed 2"). Under "Most requested", expect your
  path with 2 requests at the top.
- [x] In the table, expect four lines, newest first: two "unserved" with the reason "not listed" (their paths with no
  `?uid=…` or `sig=…`), then your path twice, "served", kind "image", cache "hit" (newer) and "miss" (older: the
  smoke test's first fetch).
- [x] Expect each path as its Blob CSID, shortened (`<first 8>…<last 6>`), with its size in the Size column. Hover
  over the CSID: expect the path.
- [x] Click "Time" in the header: expect the oldest first; click again for newest first.
- [x] Choose Outcome "Unserved": expect the two unserved lines. Choose Reason "not listed": still two. Choose Outcome
  "Served": expect your two lines, and the Reason filter cleared and greyed out.
- [x] With Outcome "Unserved", click "Export CSV". Expect a file `serena-requests-pahma-<today>.csv` with the columns
  time (UTC), outcome, reason, path, kind, cache, signed link, referring site, client and route (the last three since
  MON-73, section 91), and the two unserved lines only.
- [x] Click "Last hour", then "Last 7 days": each shows the spinner, then the same counts (everything happened today).
- [x] Open "Overview": expect "What Serena served and couldn't serve is on the Past requests page; "Media look up" says
  why for any one file."
- [x] Sign in to BAMPFA as well (the menu at the top, "Sign in to another museum") and open its "Past requests": expect "No
  requests in this range." under By day and Most requested, 0 served and 0 unserved, and "No requests match." in the
  table; PAHMA's requests never appear.

## 17. Recalls and Media look up, locally (25 minutes, before merging a pull request that changes them; done October 13, 2026)

**Audit of December 7, 2026.** Tested by Richard on October 13, 2026; his feedback became D146 to D153 (pull request
42). T1 to T5, T65, T74 and T76 to T81 automate the steps and passed in the full run of November 16, 2026. The optional
last step rests on the backend's fixed-clock tests (T82 is skipped as covered there).

The API's tests cover how Serena finds each CSID, CollectionSpace being unreachable, the summary, the recall, every
case of how a recall ends (too early, no longer listed, a new Blob, restricted, still public), Release, the
thumbnails and the lookup. This checks the pages in Chrome. Start afresh from the pull request's branch (see the top of
this file), open http://localhost:5373/admin/ and sign in to PAHMA as `admin` (password `admin`).

- [x] In a terminal, run `./serena etl pahma`. Among the files it prints, copy the image's URL (it ends
  `/derivatives/Medium/content`) and open it in Chrome: expect a synthetic grey image.
- [x] In the admin app, open "Media look up" (in the menu, under Media records). Expect the title "PAHMA Media look up".
  Paste the URL and click "Look up". Expect "Served", "Every check passes for the Medium size", and "Serena has a
  cached copy" (you opened it); at the foot, the refresh you just ran named as the last servability update. Open "In
  Serena" Details: expect "Media CSID" then "Blob CSID" (in that order, as in the "In CollectionSpace now" Details),
  and the checks In the servable list, Kind (image), Access (public) and Recall (No recall). Copy the Media CSID.
- [x] Paste the Media CSID alone and look it up again: expect a row for the original and each of PAHMA's sizes
  (Thumbnail, Small, Medium, FullHD, OriginalJpeg), each served "Yes"; Medium with a cached copy, the others "—".
- [x] Add a Media record to the simulator that isn't in PAHMA's servable list (a file not published yet; synthetic
  CSIDs):
  ```
  curl -s -X POST http://localhost:8380/_fake/media -H 'Content-Type: application/json' \
    -d '{"csid": "1a2b3c4d-0000-4000-8000-000000000001", "blob": "0f1e2d3c-0000-4000-8000-000000000001"}'
  ```
- [x] Open "Recalls". Expect the title "PAHMA Recalls", no active recalls, and nothing ended. Click "Recall…".
  In the box, paste four lines: your image's Blob CSID (from the URL in the first step), your image's Media CSID (you
  copied it in the second step), `0f1e2d3c-0000-4000-8000-000000000001` (the Blob of the Media record you just added)
  and `not-a-csid!`. Click "Preview recall". Expect two Media records:
  - yours, with both CSIDs under "You gave" (they're the same record), kind image, served today "yes", found in Serena;
  - `1a2b3c4d-0000-4000-8000-000000000001`, kind "not known", served today "no", found in "CollectionSpace (not served
    today)";

  each with a thumbnail. Below them, "Not recalled: not-a-csid!: Not a CSID." (Since MON-116, a CSID is
  one of CollectionSpace's two forms, so a word such as `cow` is "Not a CSID" too; anything with a slash is read as a
  path, section 21.)
- [x] Click your record's thumbnail: expect the full-size image in a window. Close it.
- [x] Click "Recall 2 Media records" without a reason: expect nothing recalled and "Give a reason first." under the
  Reason field (section 21). Type a reason and click it again. Expect both in
  "Active recalls", by `admin`, with your reason, and "Waiting for a later refresh". Within a minute, expect the
  bell's badge and the banner, "An admin recalled Media records"; click "Open alerts": expect the alert naming 2 and
  your reason.
- [x] Reload the image's URL in Chrome (a fresh tab, or after clearing the cache): expect the unavailable image.
  Look it up again: expect "Not served: recalled", with your name and reason, "Open Recalls", and every size served
  "No", why not "recalled".
- [x] Open "Audit log": expect two "recall" entries, one per Media record, each with your reason.
- [x] Click "Recall…" again, paste your Media CSID and click "Preview recall": expect it greyed, served
  today "already recalled", and no "Recall" button. Cancel.
- [x] In the box, paste 13 CSIDs (any text, one per line) and click "Preview recall": expect "More than
  12 CSIDs: use a text file instead." Save the same 13 lines as a `.txt` file, clear the box, choose the file and
  click again: expect the summary, every line "Not found" or "Not a CSID". Cancel.
- [x] **Today's refresh leaves the recalls alone.** Run `./serena etl pahma` again. Open "Recalls": expect both recalls
  still under "Active recalls", "Waiting for a later refresh", each with a "Cancel recall" button and no "Release"
  button. Open the alerts (the bell): expect no new alert.

  Why: a refresh can end a recall only when its refresh date is later than the recall's day. This refresh's date is
  today (Pacific), the same day as your recalls. Its servable list was made from CollectionSpace before staff could act
  on a recall, so Serena doesn't use it to end one.
- [x] **Cancel a recall made by mistake.** Click "Cancel recall" for the simulator's record
  (`1a2b3c4d-0000-4000-8000-000000000001`). Expect the dialog "Cancel a recall"; "Cancel recall" without a reason says "Give a
  reason first." under the Reason box. Type one and click "Cancel recall". Expect the record gone from "Active recalls" and listed under
  "Ended in the last 30 days" as "Cancelled", by `admin`, with your reason; within a minute, the alert "An admin
  cancelled a recall"; and on "Audit log", a `recall_cancel` entry. Your image's recall stays.
- [x] **Optional, tomorrow: a later refresh keeps your image's recall.** Leave the stack running overnight. Tomorrow
  (Pacific), run `./serena etl pahma` and open "Recalls". Expect:
  - **your image's record:** still under "Active recalls", now "Still public in CollectionSpace", with a "Release"
    button and no "Cancel recall". The servable list still lists your image as public; in a real museum, staff
    haven't hidden it in CollectionSpace yet;
  - **a new alert:** "Recalled in Serena, but still public in CollectionSpace".

  Click "Release" for your image, give a reason and confirm. Reload the image's URL in a fresh tab: expect the image,
  not the unavailable image. (The tests cover every way a recall ends, a refresh ending one included, so this step
  is optional.)

## 18. The admin app's layout and the recall words, locally (10 minutes, before merging a pull request that changes the layout; done October 13, 2026)

**Audit of December 7, 2026.** Tested by Richard on October 13, 2026. T23, T25, T48, T49 and T80 automate it and passed
on November 16, 2026. Since the ETL list words of October 28, the alert in steps 3 and 4 reads "An ETL list check
failed".

What it checks: the layout from the UI review (October 13, 2026, D134 to D138): the menu's three groups, the alert bell
and the one-line banner, the Settings gear, and "recall" in place of the old word. Run it on the pull request's branch,
after `./serena up --build` (or `./serena down` and `./serena up` if the stack was running).

- [x] Open http://localhost:5373/admin/ and sign in to PAHMA as `admin` (password `admin`). Expect the menu on the left
  in three groups, their headings in bold capitals: DAILY REFRESH (Overview, Past refreshes), MEDIA RECORDS (Past
  requests, Media look up, Recalls) and ADMIN (Manual refresh, Audit log, API documentation). Expect no Alerts or
  Settings in the menu.
- [x] Expect, at the top right, a bell, a gear, then "PAHMA · admin". Hover over the gear: expect "PAHMA settings".
  Click it: expect the title "PAHMA Settings".
- [x] If it's past 08:00 Pacific, the watchdog has raised "Today's refresh isn't finished by the deadline" within 5
  minutes of the stack starting: expect a red badge on the bell with 1, and under the top bar one line, "1 alert:
  Today's refresh isn't finished by the deadline", with "Open alerts". (Before 08:00, run `./serena etl pahma --rows 3`
  for a failed servable list check instead, and expect "A servable list check failed".)
- [x] Click "Open alerts": expect the title "PAHMA Alerts". Acknowledge the alert. Expect the badge and the banner gone
  (at once, or within a minute), and the bell still there; click it: expect the Alerts page again.
- [x] Open each page in the menu: expect the titles "PAHMA Past refreshes", "PAHMA Past requests", "PAHMA Media look up", "PAHMA Recalls", "PAHMA Manual refresh", "PAHMA Audit log" and "PAHMA ETL API documentation".
- [x] On "Recalls", expect "Recall…", "Active recalls" and "Ended in the last 30 days", and nowhere the word
  "takedown". Recall one of the simulator's Media records (section 17's steps), then open "Past requests" after
  requesting its image: expect the reason `recalled`. Open "Audit log": expect the action `recall`.

## 19. Media look up beside CollectionSpace, and the file dialogs, locally (20 minutes, before merging a pull request that changes them; done October 13, 2026)

**Audit of December 7, 2026.** Tested by Richard on October 13, 2026 (pull request 42). T6, T35, T63, T66 to T71 and T79
automate it and passed on November 16, 2026.

What it checks: Media look up's layout from the UI review (October 13, 2026, D139 to D145): Serena's answer beside
what CollectionSpace says now, last served and first cached, and the dialogs that open a file from Past requests and
Recalls. The API's tests cover each CollectionSpace case; this checks the pages in Chrome. Start afresh from the pull
request's branch, run `./serena etl pahma`, open http://localhost:5373/admin/ and sign in to PAHMA as `admin`
(password `admin`). The simulator's synthetic records are changed with `curl` against http://localhost:8380.

- [x] Open the image's Medium URL that `./serena etl pahma` printed, in Chrome, twice. In the admin app, open "Media
  look up" and look up that URL. Expect:
  - under the field, the heading "Media 2026.1.<n>" (the simulator's synthetic identification number) and, beside it,
    "Media CSID" with the record's CSID;
  - "Served", with "Serena has a cached copy";
  - under it, "Last served" and "First cached in Serena" with today's date, and in the sizes table the Medium row with
    its cached copy (image/png), Last served and First cached;
  - two panels on the left: "In Serena" with the cached Medium, and "In CollectionSpace now" with CollectionSpace's
    file, neither picture captioned (a caption appears only when there's no picture, saying why, or for a
    soft-deleted file); each with a collapsed "Details". Open both: In Serena lists Media CSID, Blob CSID, kind,
    access and the checks; In CollectionSpace now lists Media CSID, State "Exists", the same Blob CSID, "Approved for
    web: Yes" and Last changed;
  - "Serena and CollectionSpace": the Media CSID, Blob CSID, Access and As of rows, none marked "differs", and "What
    the next refresh will do: Nothing has changed in CollectionSpace since the last refresh."
- [x] Copy the page's address (it ends `?q=` and the URL) into a new tab: expect the same answer.
- [x] Take the record off the web in the simulator, with the Media CSID from the heading (`<media>` below; a Blob CSID
  gets a 404 that says so):
  `curl -s -X POST http://localhost:8380/_fake/approve/<media> -H 'Content-Type: application/json' -d '{"approved": false}'`.
  Look it up again: expect still "Served" (Serena's answer comes from the last refresh), "Approved for web: No", the As
  of row marked "differs", and "The Media record changed in CollectionSpace after the last refresh. The next refresh
  shows whether it's still public."
- [x] Replace its image: `curl -s -X POST http://localhost:8380/_fake/replace/<media>`. Look it up again: expect the
  Blob CSID row and the Blob CSID in "In CollectionSpace now" marked "differs", a darker picture there than Serena's
  cached copy, and "The Media record has a new Blob in CollectionSpace since the last refresh. The next refresh lists
  the new Blob and drops this one; …".
- [x] Soft-delete it: `curl -s -X POST http://localhost:8380/_fake/delete/<media>`. Look it up by its Media CSID:
  expect "Served (cached sizes only)", Medium served "Yes", every other size "No", why not "media deleted", State
  "Soft-deleted", "Soft-deleted in CollectionSpace" under its picture, and "The Media record is soft-deleted in
  CollectionSpace. The next refresh drops this Blob; …".
- [x] Put the record back as it was: `curl -s -X POST http://localhost:8380/_fake/undelete/<media>`,
  `curl -s -X POST http://localhost:8380/_fake/restore/<media>` (its file and Blob CSID before the replace) and the
  approve step above with `{"approved": true}`. Look it up again: expect "Served", every size served, and the Blob CSID
  row no longer marked "differs" (As of still differs: undoing a change is a change in CollectionSpace too).
- [x] Look up `9f9f9f9f-0000-4000-8000-000000000000` (synthetic, unknown): expect "Not served: not in the servable
  list", "Not in CollectionSpace", "CollectionSpace has no Blob or Media record with this CSID either.", and no
  heading. Look up PAHMA's placeholder image, `59a733dd-d641-4e1a-8552`: expect the heading "Placeholder image" and
  "Nothing to compare: this image has no Media record".
- [x] Switch on an outage in the simulator (its records are kept):
  `curl -s -X POST http://localhost:8380/_fake/unreachable -H 'Content-Type: application/json' -d '{"on": true}'`.
  Look up the URL again (it takes a few seconds: Serena retries CollectionSpace first): expect Serena's answer, the
  notice "CollectionSpace can't be reached, so there's nothing to compare with", "CollectionSpace can't be reached" in
  the right-hand panel, and the heading "Media <Media CSID>" (no identification number without CollectionSpace).
  Switch the outage off with `{"on": false}` in the same command.
- [x] Open "Past requests" with "Last hour". Hover over a Blob CSID: expect it underlined, as a link. Click your
  image's Medium request: expect a dialog with the path, the picture, "This request, <time>: served.", "Media look up"
  and "Dismiss". Click "Media look up": expect Media look up on that path. Back on Past requests, expect a bad CSID
  (if any) not to be a link.
- [x] On "Recalls", recall your image's Media record (with a reason). Open its row in "Active recalls" (▸): its Media
  CSID and Blob CSID, each followed by "View file". Click "View file" after the Blob CSID: expect the dialog, titled
  "Blob CSID", with the picture (admins see a recalled file), "Media look up" and "Dismiss"; click "Dismiss". Click
  "View file" after the Media CSID, then "Media look up": expect "Not served: recalled".

## 20. The UI review's changes, locally (20 minutes, before merging a pull request that changes them; done October 14, 2026)

**Audit of December 7, 2026.** Tested by Richard on October 14, 2026; his follow-ups became pull request 43. T5, T24,
T26, T38, T39, T45, T47, T50 to T53, T56, T64, T66, T68, T72, T75 and T79 automate it and passed on November 16, 2026.
The alert in step 5 now reads "An ETL list check failed". The optional step 6 rests on the backend's fixed-clock tests.

What it checks: the mockup review of October 13, 2026 (D154 to D165): copy buttons, column help, links, the Recalls
layout, the button rule, Media look up's sync heading and `/blobs/<CSID>` URLs, the file dialog's reasons, the Audit
log's "By", and what happens when a session ends; and Richard's review of October 14, 2026: Recalls by identification
number with rows that open, Past requests' shorter paths, "← Back to …", list pages that keep their place, and the
failed check's alert in words. The mockup, `docs/mockup/serena-admin-mockup.html`, shows the same pages. A few steps
were updated for Richard's later changes of October 14, 2026 (section 21): Past requests' Blob CSID and Size columns,
and no ⧉ on values shown whole. Start afresh from the pull request's branch, run `./serena etl pahma`, open the image's Medium URL
it printed once in Chrome, then open http://localhost:5373/admin/ and sign in to PAHMA as `admin` (password `admin`).

- [x] On "Overview", expect "Past requests" and "Media look up" in the sentence as links; click each.
- [x] On "Past requests", hover over a column's name (they have a dotted underline): expect a description, which
  stays while you move the pointer onto it and closes with Esc. Tab to one with the keyboard: expect the same. Expect
  each Blob path as its Blob CSID, shortened (for example `0f1e2d3c…3f4a5b`), with ⧉ at its end, and its size in the
  Size column; hover over the CSID: the path; click ⧉, expect "Copied" for a moment, and paste somewhere: expect the
  path. Expect no "Signed link" column (only Cinefiles has one), and the table within the window. Expect a time to
  break only between its date and its clock time when the window is narrow.
- [x] Recall your image's Media record on "Recalls": expect "Preview recall" and "Cancel" both as buttons with
  outlines ("Preview recall" filled blue), the summary's Media CSID and Blob CSID shortened with ⧉, and its thumbnail
  a fixed size. Click "Change CSIDs": expect the form again, with your CSID still in it; "Preview recall" again, then
  confirm with a reason ("Recall 1 Media record" is filled red). In "Active recalls", expect the first column,
  "Identification number", to show the record's number (`2026.1.<n>`) without ⧉, a blue tag "Waiting for a later
  refresh", and "Cancel recall…" in its own column at the right. Click the row's ▸: expect its Media CSID and Blob
  CSID, whole, each followed by "View file" (click it: its file), and "Media look up"; ▾ closes it. Click "Cancel recall…": expect
  "Keep the recall" outlined and "Cancel recall" filled red. Keep the recall.
- [x] Request the recalled image again in Chrome, then on "Past requests" expect its line's Kind "image" (an unserved
  line has the kind when Serena knows the file); an unknown file's Kind stays blank.
- [x] Make a refresh fail its check: run `./serena etl pahma --rows 3`. Then open "Alerts" and find the new alert,
  "A servable list check failed". Expect its text to say "Refresh <refresh ID> failed its servable list check: <n>
  problems in the servable list. Its page says more." (no "check_failed"), and:
  - the refresh ID in the alert's text (for example `pahma-2026-10-14-2`) shown as a link. Click it: it opens that
    refresh's page;
  - if the About column also shows a refresh ID, that's a link to the same page.
- [x] **Optional, tomorrow** (only a refresh on a later day decides a recall): after section 17's overnight step,
  expect on "Recalls" the tag "Still public in CollectionSpace", "kept by <refresh ID>" as a link to that refresh's
  page, and "Release…" in the right-hand column.
- [x] On "Audit log", expect the column "By": "admin", "ETL (pahma)" and "Serena" (the refresh's outcome). Expect a
  Media CSID target shortened with ⧉ (it opens Media look up), refresh IDs as links, an acknowledged alert's target
  linking to "Alerts", and the servable list upload's SHA-256 shortened with ⧉. "Export CSV": expect the column `by`.
- [x] On "Media look up", look up your image's Medium URL (the failed check above didn't change the simulator's records:
  it keeps a record it already has): expect "Serena and CollectionSpace ✓ (No differences)" in green, the
  identification number in the heading without ⧉, and the comparison's CSIDs shortened with ⧉. Take the
  record off the web (section 19's `curl`) and look it up again: expect "⚠ (1 difference: As of)" in amber.
- [x] Look up the same URL without `/derivatives/Medium/content` (it ends with the Blob CSID): expect "This URL isn't
  one Serena serves …", reason "unknown path", then the Blob's answer with every size.
- [x] On "Past requests", click a path whose file Serena can't show: look up `9f9f9f9f-0000-4000-8000-000000000000`
  first on Media look up, then request `/pahma/imageserver/blobs/9f9f9f9f-0000-4000-8000-000000000000/content` in
  Chrome and click its Blob CSID: expect "Nothing to show: Serena has no cached copy, and CollectionSpace has no file with
  this CSID." and no "Open it in a new tab". The dialog's path has ⧉.
- [x] **Keeping your place.** On "Past requests", choose "Last 7 days" and the outcome "Unserved", click "Reason" to
  sort by it, and scroll down. Expect the address to hold them (`?range=7d&outcome=unserved&sort=reason.asc`). Click a
  Blob CSID, then "Media look up" in its dialog: expect "← Back to Past requests" above the title. Click it: expect
  Past requests as you left it, the same range, filter, sort and scroll position, without the spinner. Open the file
  again, then use the browser's Back button instead: expect the same. Copy the address into a new tab: expect the same
  range, filter and sort.
- [x] From "Alerts", click a refresh ID: expect "← Back to Alerts" on the refresh's page. From the "Audit log", click a
  Media CSID target: expect "← Back to Audit log" on Media look up. Then open "Media look up" from the menu on the
  left: expect no "← Back to …" (the menu starts a new task).
- [x] Open the admin app in a second tab, and there click "Sign everyone out of PAHMA" on "Overview", then confirm. In
  the first tab, click "Audit log" (or reload): expect the sign-in page saying "Your PAHMA session ended …"; sign in:
  expect "Audit log" (the page you were going to), not the Overview.
- [x] Stop the backend (`docker compose -p serena stop web`), click "Sign everyone out of PAHMA" and confirm: expect
  the dialog to stay open and say why it failed. Start it again (`docker compose -p serena start web`).
- [x] Last (skip it if you'll do the optional step tomorrow, which needs the recall): on "Recalls", click "Cancel
  recall…" on your recall, give a reason and confirm. Expect it under "Ended in the last 30 days" by its
  identification number, "Cancelled", with ▸ for its CSIDs. Open "Alerts" and find "An admin cancelled a recall". Expect its
  About column to show the Media CSID shortened (`20349bfa…3f0b98`) with ⧉ beside it:
  - click ⧉, then paste somewhere: you get the whole CSID;
  - click the CSID: it opens Media look up for that record.

## 21. Richard's follow-ups of October 14, 2026, locally (25 minutes, before merging a pull request that changes them; done by November 16, 2026, by serenade)

**Audit of December 7, 2026.** No by-hand run is recorded. Serenade automates the steps (T5, T8, T10, T26, T34, T47,
T53, T55, T57 and T72 to T81), which passed on November 16, 2026. Step 7's Manual refresh half describes the page before
pull requests 118 and 135, which made Manual refresh a dry run and Apply (section 46); only its Settings half still
applies. The one-click selections in steps 6 and 8 aren't automated.

What it checks: the changes Richard asked for while testing section 20, as mockup version 36
(`docs/mockup/serena-admin-mockup.html`) shows them: Past requests' Blob CSID and Size columns and the served
requests by size; ⧉ only on shortened values; the Recalls page's "Recall…" button; paths and URLs in the recall form;
a recall alert that names its record; buttons that need a reason are never disabled; Media look up's forgiving paths,
folding sizes table and size links; errors that keep their code; and the plain "Not found.". Start afresh from the
pull request's branch, run `./serena etl pahma`, and open the image's Medium URL it printed once in Chrome. Then open
http://localhost:5373/admin/ and sign in to PAHMA as `admin` (password `admin`). Below, `<BLOB>` is that image's Blob
CSID (in its URL) and `<MEDIA>` its Media CSID (on Media look up).

- [x] In Chrome, also open the same URL with `Thumbnial` in place of `Medium`, and
  `http://localhost:8300/pahma/imageserver/media/<MEDIA>/content` (a /media/ shape Serena doesn't serve; section 23
  checks the ones it does).
- [x] On "Past requests", expect a "Served" card with a count and "by size: Medium 1", and an "Unserved" card with its
  reasons. In the table, expect the column "Blob CSID" (not "Path") with each Blob path's CSID shortened and ⧉, and a
  "Size" column: "Medium", and "Thumbnial (invalid)" with "(invalid)" in grey. The /media/ request shows its path,
  shortened in the middle, with ⧉ and "(not a Blob path)", and no size. Click "Size" to sort: expect Medium before
  Thumbnial (invalid), and the /media/ line last; hover over "Size": its help says what "(invalid)" means. Hover over
  "Blob CSID": its help says "path", not "whole path". "Most requested" has the same two columns.
- [x] On "Recalls", expect "Recall…" under the page's explanation, on the left, before the tables, outlined in red.
  Click it. Paste the image's whole Medium URL (with `http://localhost:8300`) into the box: expect it replaced by
  `<BLOB>` at once. Type, on a new line, `/cinefiles/imageserver/blobs/<BLOB>/content`, then click "Preview recall".
  Expect your image's record, "You gave" showing its path shortened in the middle, and under "Not recalled" the
  Cinefiles path with "That's a Cinefiles path; you're recalling PAHMA's files."
- [x] Click "Recall 1 Media record" without a reason: expect nothing recalled, "Give a reason first." under the Reason
  field, the cursor in it, and the hint "Required. Recorded in the audit log and the alert emailed to the team. No
  personal data, please." Give a reason and click it again: expect the recall.
- [x] Open "Alerts": expect "An admin recalled Media records" with the text "An admin recalled Media record 2026.1.<n>
  (<Media CSID start…end>) for PAHMA. Reason: …", and its About the shortened Media CSID with ⧉, which opens Media
  look up.
- [x] Back on "Recalls", expect the identification number without ⧉; click it once: the whole number is selected.
  Open the row (▸): expect its Media CSID and Blob CSID, whole, each followed by "View file"; click a CSID once: all of
  it is selected (not just the part between hyphens). Click "View file": its file. Click "Cancel recall…" and then
  "Cancel recall" without a reason: expect the same message under the field. Keep the recall.
- [x] On "Settings", click "Change" on any setting, then "Save" without a reason: expect "Give a reason first." and the
  cursor in the Reason field; click "Cancel". On "Manual refresh", click "Check the servable list" with nothing filled
  in: expect "Choose a list first." under the lists and a message under the Reason field; choose "Upload a file" and
  click it again: expect a message under the file and the confirmation, and nothing started.
- [x] On "Media look up", look up `<MEDIA>`: expect "Media 2026.1.<n>" with no ⧉ (one click selects the number; the
  Media CSID beside it too), and under the stamps one line, "Sizes (6): none served (recalled) · cached: Medium",
  closed. Open it: expect the sizes table. Click "Medium": expect its file in a dialog with its path and ⧉, "Dismiss"
  and no "Media look up" button; press Esc to close it. Look up another record and back: the box stays open.
- [x] Look up `pahma/imageserver/blobs/<BLOB>/derivatives/Medium/content` (no leading slash), then
  `blobs/<BLOB>/derivatives/Medium/content`: expect each looked up as `/pahma/imageserver/blobs/<BLOB>/derivatives/Medium/content`,
  with one size and no box. Look up `/cinefiles/imageserver/blobs/<BLOB>/content`: expect "That's a Cinefiles path;
  you're looking up PAHMA's files." Look up the /media/ URL you opened above: expect "This URL isn't one Serena serves
  (it needs /blob/content or /blob/derivatives/<size>/content) …", reason "unknown path", then the record's answer
  with every size.
- [x] Stop the backend (`docker compose -p serena stop web`), then click "Media look up" again: expect "Serena can't be
  reached right now. Try again in a minute. (502)" (or 503 or 504, from the dev server). Start it again (`docker
  compose -p serena start web`).
- [x] Open http://localhost:8300/nowhere and http://localhost:8300/local-cdn/pahma: expect the plain text "Not found."
  (not JSON). http://localhost:8300/admin/v1/nowhere still answers JSON.
- [x] Last: on "Recalls", cancel your recall with a reason.

## 22. The placeholder image's Media record, locally (15 minutes, before merging a pull request that changes it; done by November 16, 2026, by serenade)

**Audit of December 7, 2026.** No by-hand run is recorded. T29, T35 and T64 automate steps 1 to 6 and passed on November
16, 2026. Step 7's alert is covered by the backend's tests (T28 is skipped as covered there). Section 63's T122 and T132
checked the placeholder on ucb-stage2 on November 7.

**Since December 16, 2026 (MON-81)** the setting is called "Placeholder image", and its dialog first asks where the
picture comes from; section 89 checks all three sources. The steps below are as they were done, with the old name.

What it checks: decisions D166 to D173 of October 14, 2026. PAHMA's placeholder image comes from a Media record named
on the Settings page; until one is named, Serena serves its generic "Image restricted" picture. `./serena etl pahma`
lists the placeholder (Blob `59a733dd-d641-4e1a-8552`, no Media CSID) and adds a synthetic Media record holding it to
the simulator: `9e8d7c6b-5a49-4382-9170-6f5e4d3c2b1a`, identification number "Placeholder". Start afresh from the pull
request's branch, run `./serena etl pahma`, then open http://localhost:5373/admin/ and sign in to PAHMA as `admin`
(password `admin`).

- [x] In Chrome, open
  http://localhost:8300/pahma/imageserver/blobs/59a733dd-d641-4e1a-8552/derivatives/Medium/content: expect the generic
  picture (a lock and "Image restricted"), at `/placeholder.svg`. On "Past requests", expect the line unserved,
  reason "placeholder not set".
- [x] On "Media look up", look up `59a733dd-d641-4e1a-8552`: expect "Not served: Serena's generic picture instead",
  the Placeholder image check saying no Media record is named, and "Name the placeholder image's Media record on the
  Settings page."
- [x] On "Settings", expect a "Placeholder image" card, its help, and "Placeholder image (Media CSID)" as "none: the
  generic picture". Click "Change", type `9f9f9f9f-0000-4000-8000-000000000000` (synthetic, unknown), give a reason and
  save: expect "CollectionSpace has no Media record with this CSID." under the field, and the dialog still open.
- [x] Type `9e8d7c6b-5a49-4382-9170-6f5e4d3c2b1a` and save (it takes a few seconds: Serena fetches every size). Expect
  the row to show the CSID, "Media Placeholder" and a thumbnail, and "changed; default value none: the generic
  picture". On "Audit log", expect the settings change with the Media CSID before (none) and after, the
  identification number and the six sizes fetched.
- [x] Open the Medium URL above again: expect the simulator's picture now (a grey square), not the generic one. Media
  look up on `59a733dd-d641-4e1a-8552`: expect "Served" and every size cached.
- [x] Back on "Settings", click "Use default" on the row, give a reason and confirm: expect "none: the generic
  picture" again; within a minute, the Medium URL gives the generic picture again.
- [x] On "Alerts" (the watchdog runs every few minutes), expect one "The placeholder image isn't set", from before you
  named the record, naming the refresh and the Blob and saying the public sees the generic picture. Acknowledge it.
  It comes again only for a later refresh date while no record is named.

## 23. Media URLs, locally (15 minutes, before merging a pull request that changes them; done by November 16, 2026, by serenade)

**Audit of December 7, 2026.** No by-hand run is recorded. T14, T15, T58, T61, T63 and T72 automate steps 1 to 5, and
the backend's `tests/test_media_urls.py` covers step 6; they passed on November 16, 2026. Section 63's T118 checked
Media URLs on ucb-stage2 on November 7.

What it checks: decisions D174 to D180 of October 14, 2026. A request for `…/media/<Media CSID>/blob/content` or
`…/blob/derivatives/<size>/content` is answered as a request for the Media record's listed Blob, with the same checks,
shares that Blob's cache entries, serves public files only, and is logged as requested. Start afresh from the pull
request's branch, run `./serena etl pahma`, then open http://localhost:5373/admin/ and sign in to PAHMA as `admin`
(password `admin`). Below, `<BLOB>` is the image's Blob CSID (in the Medium URL `./serena etl pahma` printed) and
`<MEDIA>` its Media CSID (Media look up on `<BLOB>` shows it).

- [x] In Chrome, open http://localhost:8300/pahma/imageserver/media/<MEDIA>/blob/derivatives/Medium/content: expect
  the image. Then open the Blob's Medium URL: expect the same image. On "Media look up", look up `<BLOB>`: expect
  Medium cached once (one fetch for both URLs).
- [x] Open http://localhost:8300/pahma/imageserver/media/<MEDIA>/blob/content: expect the original file, or the
  unavailable image with reason "original not served" if PAHMA doesn't serve originals of its kind (as for the Blob URL).
- [x] Open the Medium URL with an unknown Media CSID, `9f9f9f9f-0000-4000-8000-000000000000` (synthetic): expect the
  unavailable image, and on "Past requests" reason "not listed".
- [x] On "Past requests", expect the Media URLs in the "Blob CSID" column as "Media <shortened Media CSID>" with ⧉,
  their sizes ("Medium", "original") in the "Size" column, and no "(not a Blob path)"; hover: the whole path as
  requested (`/media/…`, not rewritten to `/blobs/…`). Click "Media …" on the Medium line: expect the file in a
  dialog, titled "Medium", with the request's outcome. Export the CSV: the paths are as requested.
- [x] On "Media look up", paste the Media URL for Medium: expect it answered like the Blob's URL (one size, "Served"),
  with no note about /media/ URLs, and the Media record beside CollectionSpace.
- [x] On "Recalls", recall `<MEDIA>` with a reason. Open the Media Medium URL again: expect the unavailable image,
  and on "Past requests" reason "recalled". Cancel the recall with a reason; within a minute the URL serves again.

## 24. The first AWS environment, personal-dev with the simulator (about 1 hour, mostly waiting; before merging pull request 17)

What it checks: decisions D181 to D194. `./serena aws` deploys Serena to Richard's personal account with the
simulated CollectionSpace, the fake ETL runs a daily refresh inside the environment, and the address rules hold.
Image delivery waits for pull request 18 (D194), so a servable file is fetched and stored but not delivered.
From the pull request's branch on the Mac, signed in (`aws sso login --profile bmu-personal`):

Checked by Richard on October 19, 2026, at commit `3f12afd`.

*Automated since section 30* (`./serena aws test`): `status` (T90); the fake ETL's refreshes, again and
`--failed` (T92 to T94); the admin app's header and Refreshes (T100), Past requests (T101); a sample address
fetched and stored (T95, T96; delivered since pull request 18) and Media look up (T102); the recall and its
cancellation in the audit log (T103, T104); no `AccessDenied` (T105). Still by hand: the deploy, Settings saving a
change (it emails since pull request 18; T29 to T35 locally), the 403 from another network and `allow-my-ip`, pause
and resume.


- [x] `./serena aws deploy`: confirm the account, check the plan, type `yes`. Expect it to finish in about 15–25
  minutes and print the address; `<URL>/health` answers `ok`.
- [x] `./serena aws status`: expect web, worker and fakecspace "running 1 of 1", the image's tag ending in the
  commit, and for PAHMA its CollectionSpace account and ETL token "set".
- [x] `./serena aws etl pahma`: expect "updated" with its counts and sample addresses, in a minute or two. Run it
  again: "updated" with 0 written, 0 deleted.
- [x] `./serena aws etl pahma --failed`: expect "Failed refresh" and nothing sent to Serena.
  - Its repair hint named `./serena etl … --file-only` without saying it needs the local stack; in AWS it now says
    so (the file's CSIDs depend only on the museum and `--rows`, so it matches the environment's simulator).
- [x] In Chrome, open `<URL>/admin/` and sign in to PAHMA as `admin` (password `admin`): expect the header to show
  "AWS · personal dev · simulator" and the image tag. "Refreshes" lists the two updated refreshes; "Settings" saves
  a change; "Past requests" lists requests (it reads CloudWatch Logs Insights).
- [x] Open a sample address the fake ETL printed: expect a fetch (`./serena aws logs web` shows it stored in the
  museum's bucket) and, until pull request 18, the unavailable image, not an error page. On "Past requests", expect
  the reason "delivery not set up" (not "internal error"), and on "Media look up" the size cached.
- [x] Recall the sample's Media record on "Recalls", then cancel it: both are in the audit log.
- [x] From another network (a phone without Wi-Fi), open `<URL>/health` and `<URL>/admin/`: expect 403 "open only to
  listed addresses". On the Mac again, after `./serena aws allow-my-ip` from that network, both answer.
  - Both 403s seen from a phone. `allow-my-ip` from the phone's network was skipped: a carrier's address changes
    too often to be worth listing; `allow-my-ip` itself was checked on the Mac's two networks.
- [x] Note: the fake ETL calls the internal load balancer directly, not through CloudFront. Uploading a large
  servable list through CloudFront and WAF (D184, D186) is checked when the real ETL first calls the QA environment.
- [x] `./serena aws pause`: expect no running tasks and `<URL>/health` failing; `./serena aws resume` brings it back.
  Then `./serena aws etl pahma` again: "updated" (the simulator lost its records, the fake ETL adds them again).
- [x] Look for `AccessDenied` in `./serena aws logs web` and `worker`: there should be none. Note any for `iam.tf`.
  - None in the web, worker and devtools logs over the day of testing.
- [x] Moved to pull request 18: personal-dev is kept, paused between sessions (`./serena aws pause`), so pull
  request 18 can add image delivery to it. Its checks end with `./serena aws destroy` (section 25).

## 25. Image delivery, alerts and alarms, personal-dev with the simulator (about 1 hour; before merging pull request 18; done October 20, 2026)

**Audit of December 7, 2026.** Run by Richard in personal-dev with the simulator on October 20, 2026, and ended with
`./serena aws destroy` (pull request 67's description lists the fixes it found). The steps marked Automated were run
again as the AWS tests on October 21 (section 30), then on stage 1 and personal-stage2.

What it checks: decisions D195 to D206. personal-dev gets image delivery (signed URLs to files in the museums'
buckets, D195 to D200), the unavailable images from the static bucket, the alert email (D201) and the alarms. Each
step below says what to run, where, and what you should see. If you see something else, write it under the step.
Since section 30, the steps marked *Automated* are `./serena aws test`'s: after the deploy (step 1) and the alert
email (step 2), run it once in place of them, then do the rest by hand.

**Before you start** (once per terminal window, in the clone on the Mac):

1. Take the code and this checklist from pull request 18's branch:
   `git switch feature/deploy-delivery && git pull`.
2. Sign in to AWS: `aws sso login --profile bmu-personal`.
3. Open `deploy/environments/personal-dev.local.conf` (not committed) and check that it has the line
   `ALERT_EMAIL="<your address>"`. Add it if it's missing.
4. Set a shell variable for the address, which the commands below use: `URL="$(./serena aws url)"`.
   `echo "$URL"` should print `https://<something>.cloudfront.net`. If it says "isn't deployed", do step 1 below
   first, then set `URL` again.
5. Every plain `aws` command below has `--profile bmu-personal --region us-west-2`. Keep both: without them the AWS
   CLI may use a region named `default` and fail with "Could not connect to the endpoint URL:
   https://sns.default.amazonaws.com/". `./serena aws` commands set the profile and region themselves.

**The steps:**

- [x] **1. Deploy.** Run `./serena aws deploy`.
  1. The first time, it prints "Profile bmu-personal is signed in to AWS account …" and asks whether that's the
     account for personal-dev: check that it's your personal account and answer `y`. Later it checks the saved
     account number itself and doesn't ask.
  2. It builds and pushes two images, then shows Terraform's plan. Read the plan before typing `yes`:
     - The first time this branch is deployed onto section 24's environment, expect only additions ("will be
       created") and in-place changes ("will be updated in-place"): the static bucket and its files, the origin
       access control, the alert topic and its email subscription, the metric filters and alarms, the KMS key's
       policy as its own resource (`aws_kms_key_policy.main` created), the buckets' policies, the distribution and
       the ECS services.
     - **`aws_kms_key.main` must not be replaced.** If the plan says it "must be replaced", type `no` and stop:
       replacing the key would make the encrypted tables and files unreadable.
     - The only resources that may say "must be replaced" are the four task definitions (`web`, `worker`,
       `fakecspace`, `fake_etl`). That's normal: a new image means a new task definition.
     - On a later deploy of the same branch, expect a much smaller plan: the task definitions and anything changed
       since (for example a new address in the allowlist function).
  3. Type `yes`. The first time, it then prints "Image delivery: the first CloudFront signing key" and shows a
     second, smaller plan (the public key, the key group and the museum's file behavior). Type `yes` again.
  4. Expect it to end with "Checking `<URL>`/health", the address, and
     "Next: ./serena aws confirm-alerts". The first deploy takes 15–25 minutes (CloudFront); later ones about 5.

- [x] **2. Confirm the alert email.**
  1. Look in your inbox (and Spam) for an email from `no-reply@sns.amazonaws.com` with the subject
     "AWS Notification - Subscription Confirmation".
  2. **Don't click its link** (clicking would confirm it without requiring an AWS sign-in to unsubscribe). Right-click
     "Confirm subscription" and copy the link.
  3. Run `./serena aws confirm-alerts`, paste the link at "The link:" and press Return. Expect "Confirmed: alerts
     and alarms now go to `<your address>`; unsubscribing needs an AWS sign-in."
  - No email? AWS sends it only when the subscription is created, which may have been an earlier deploy, and the
    link expires after 3 days.
    1. Find the topic: in the deploy's output, `alert_topic_arn` (`arn:aws:sns:us-west-2:<account>:serena-dev-alerts`).
       Set it: `TOPIC="<that ARN>"`.
    2. See whether the subscription is confirmed:
       ```
       aws --profile bmu-personal --region us-west-2 sns list-subscriptions-by-topic --topic-arn "$TOPIC" \
         --query 'Subscriptions[].SubscriptionArn' --output text
       ```
       An ARN ending in a long ID means it's confirmed: tick this step. `PendingConfirmation` means it isn't.
    3. If it isn't, have AWS send a new email:
       ```
       aws --profile bmu-personal --region us-west-2 sns subscribe --topic-arn "$TOPIC" \
         --protocol email --notification-endpoint "<your address>"
       ```
       Then do 1 to 3 above with the new email.
  - The alerts recorded before there was a topic (the placeholder image's, the recalls') are sent on the worker's
    first pass, before you confirm, so they never arrive. That's expected.
  - If it's already confirmed, `confirm-alerts` says "Already confirmed: alerts and alarms go to `<your address>`"
    without asking for the link.
  - Note (October 20, 2026): `confirm-alerts` failed with "Invalid JSON received" on macOS; fixed in `e5b8297`. Run
    again on a confirmed subscription, it said "Not confirmed" (AWS refuses a link already used); fixed after.

- [x] **3. Check the status.** *Automated:* T90 (`./serena aws test`, section 30). Run `./serena aws status`. Expect, among its lines:
  - `web: running 1 of 1`, `worker: running 1 of 1`, `fakecspace: running 1 of 1`.
  - `Image delivery: on; signing keys trusted: serena-dev-<date and time> (the newest signs)`, with one key.
  - `Alert email: <your address>`, with no "NOT CONFIRMED".
  - `Alarms: on`, with no "firing:" after it.
  - If "Alarms: on; firing: serena-dev-web-down" (or `worker-down`) appears because the services restarted during
    the deploy: expect an ALARM email, then within 10 minutes an OK email, and `status` again shows no "firing:".

- [x] **4. Load the simulator's records.** *Automated:* T92 (`./serena aws test`, section 30). A deploy restarts the simulator, which loses its records. Run
  `./serena aws etl pahma`. Expect, in a minute or two, a line with "updated" and its counts, then sample
  addresses, one per kind of file, like
  `image   https://<…>.cloudfront.net/pahma/imageserver/blobs/<Blob CSID>/derivatives/Medium/content`.
  Copy the `image` line's address and set it in the terminal: `SAMPLE="<that address>"`.
  `./serena aws list pahma` lists every file Serena may serve for PAHMA, with its address (`--limit 0` for all).

- [x] **5. An image in the browser.** *Automated:* T96, T101 (`./serena aws test`, section 30). In Chrome, open the `$SAMPLE` address. Expect the image itself (not the "no
  image" picture, not an error). Then in the admin app (`<URL>/admin/`, sign in to PAHMA as `admin`, password
  `admin`), open "Past requests": expect the request listed as served, with cache "miss". Open the address again
  and reload "Past requests": the new line says cache "hit".

- [x] **6. The redirect and the signed address.** *Automated:* T95, T96 (`./serena aws test`, section 30).
  1. Run `curl -sI "$SAMPLE"`. Expect:
     - `HTTP/2 302`
     - `location: <URL>/pahma/objects/<64 hex characters>?Expires=<number>&Signature=<…>&Key-Pair-Id=<…>`
     - `cache-control: private, max-age=<a number from 900 to 1800>`
  2. Save the signed address, the file's SHA-256 (the 64 hex characters after `/objects/`) and the key's ID; steps
     7, 8, 10 and 11 use them:
     ```
     SIGNED="$(curl -sI "$SAMPLE" | awk 'tolower($1) == "location:" {print $2}' | tr -d '\r')"
     SHA="${SIGNED##*/objects/}"; SHA="${SHA%%\?*}"
     KEY_ID="${SIGNED##*Key-Pair-Id=}"
     echo "$SIGNED"; echo "$SHA"; echo "$KEY_ID"
     ```
     Expect the signed address, then 64 characters of 0–9 and a–f, then an ID like `K3EK0MNYL92FBO`.
  3. Run `curl -sI "$SIGNED"` twice. Expect both times `HTTP/2 200`, `content-type: image/png` and
     `cache-control: private, max-age=900`. Expect `x-cache: Miss from cloudfront` the first time and
     `x-cache: Hit from cloudfront` the second (the signature isn't part of the cache key, D197).
  - This also checks that CloudFront checks the signature against the address as requested, before its function
    removes `/pahma` from the path. If `$SIGNED` gets a 403 instead, write it here.

- [x] **7. A bad or missing signature is refused.** *Automated:* T97 (`./serena aws test`, section 30).
  1. Copy `$SIGNED`, change one character in the middle of the `Signature=` value, and run `curl -sI "<that>"`.
     Expect `HTTP/2 403`.
  2. Run `curl -sI "${SIGNED%%\?*}"` (the address without its query string). Expect `HTTP/2 403`.
  - Each 403 carries `cache-control: private, max-age=900` (the files' response headers policy applies to errors
    too). That's expected and harmless: see the design doc, Signed URLs (D198).

- [x] **8. The bucket can be reached only through CloudFront (D196).** *Automated:* T98 (`./serena aws test`, section 30).
  1. Find the bucket's name and set it:
     ```
     BUCKET="$(aws --profile bmu-personal --region us-west-2 s3api list-buckets \
       --query "Buckets[?starts_with(Name, 'serena-dev-pahma-')].Name" --output text)"
     ```
     `echo "$BUCKET"` should print `serena-dev-pahma-<account>-us-west-2`.
  2. Run `curl -sI "https://$BUCKET.s3.us-west-2.amazonaws.com/objects/$SHA"`. Expect
     `HTTP/1.1 403 Forbidden`.
  3. Run `curl -sI "$URL/pahma/servable-list/x"`. Expect no file: only `/pahma/objects/…` goes to the bucket, so
     this path goes to Serena, which doesn't serve it. Expect `HTTP/2 404` with `content-type: text/plain` and
     `cache-control: no-store` (Serena's answer; S3's would be `application/xml`). Seen on October 20, 2026.

- [x] **9. The unavailable image.** *Automated:* T99 (`./serena aws test`, section 30).
  1. Copy `$SAMPLE` and change one character of its Blob CSID (for example a `1` to a `2`), so it's a Blob CSID the
     fake ETL didn't list. Run `curl -sI "<that>"`. Expect `HTTP/2 302` with `location: <URL>/pahma/unavailable.svg`.
  2. Open that changed address in Chrome. Expect the "no image" picture.
  3. Run `curl -sI "$URL/pahma/unavailable.svg"` and `curl -sI "$URL/default/placeholder.svg"`. Expect each:
     `HTTP/2 200`, `content-type: image/svg+xml` and
     `content-security-policy: default-src 'none'; style-src 'unsafe-inline'`.

- [x] **10. A recall stops the old address at once, but not a signed address already handed out.** *Automated:* T103, T104 (`./serena aws test`, section 30).
  1. In the admin app, on "Recalls", start a recall and paste `$SAMPLE` (the form takes addresses as well as
     CSIDs). Check that the preview names one Media record, give any reason, and recall it.
  2. Run `curl -sI "$SAMPLE"`. Expect `HTTP/2 302` to `<URL>/pahma/unavailable.svg`.
  3. Run `curl -sI "$SIGNED"`. Expect `HTTP/2 200`: a signed address keeps working until its `Expires` (at most 30
     minutes after step 6). If step 6 was more than 30 minutes ago, expect 403 instead and note it.
  4. Cancel the recall on "Recalls". Run `curl -sI "$SAMPLE"` again: expect the 302 to a signed address again.

- [x] **11. A new CloudFront signing key.**
  1. Run `./serena aws cdn-key`. Expect "Making the CloudFront signing key serena-dev-<date and time>…", a small plan
     with one public key added (type `yes`), "Terraform now adds it to the key group CloudFront trusts", and a
     line saying Serena signs the museums' files with the new key within 5 minutes.
  2. Run `./serena aws status`. Expect "signing keys trusted:" to list two keys, the new one last.
  3. Wait 5 minutes, then run `curl -sI "$SAMPLE"`. Expect a `location` whose `Key-Pair-Id` differs from `$KEY_ID`
     (`echo "$KEY_ID"`), saved in step 6.
  4. Run `curl -sI "$SIGNED"` (signed with the old key). Expect `HTTP/2 200` until its `Expires`.

- [x] **12. An alert by email.**
  1. In the admin app, on "Settings", note PAHMA's delta threshold, change it, give a reason and save.
  2. Within 5 minutes expect an email whose subject is "An admin changed a setting" and whose text says which
     setting, from what to what (the worker sends it).
  3. Put the threshold back and save. (A second email for that change is expected.)

- [x] **13. An alarm by email.**
  1. Run:
     ```
     aws --profile bmu-personal --region us-west-2 cloudwatch set-alarm-state \
       --alarm-name serena-dev-cspace-refused --state-value ALARM --state-reason "testing by hand"
     ```
  2. Within a minute or two expect an email that says the alarm `serena-dev-cspace-refused` is in ALARM.
  3. Within about 15 minutes, when the alarm next looks at its numbers, expect a second email that it's OK again.

- [x] **14. Unsubscribing needs an AWS sign-in (D201).** In one of the alert emails from steps 12 or 13, click the
  "unsubscribe" link at the bottom, in a browser where you aren't signed in to AWS. Expect a page saying the request
  was refused (an error, not "You have been unsubscribed"). Then `./serena aws status` still shows
  `Alert email: <your address>`.

- [x] **15. Pausing turns the alarms off.**
  1. Run `./serena aws pause`. Expect "Paused: no tasks run".
  2. Run `./serena aws status`. Expect `Alarms: off while paused`.
  3. Wait 15 minutes. Expect no "web-down" or "worker-down" email.
  4. Run `./serena aws resume` (expect "Running: `<URL>`"), then `./serena aws etl pahma` (the simulator lost its
     records again): expect "updated".

- [x] **16. No permission errors in the logs.** *Automated:* T105 (`./serena aws test`, section 30). Run this once for each of `web`, `worker` and `devtools`
  (it searches the last 24 hours):
  ```
  aws --profile bmu-personal --region us-west-2 logs filter-log-events --log-group-name /serena/dev/web \
    --start-time $(( ($(date +%s) - 86400) * 1000 )) \
    --filter-pattern '?AccessDenied ?AccessDeniedException ?"not authorized"' \
    --query 'events[].message' --output text
  ```
  (Change `/serena/dev/web` to `/serena/dev/worker`, then `/serena/dev/devtools`.) Expect no output from each. If
  there is any, copy the line here: it means `iam.tf` is missing a permission.

- **17. Note for QA (D205), nothing to do here:** whether the portals' 3D and PDF viewers need CORS headers is
  checked in QA, with the real portals. (QA showed they do: section 76.)
  (Audit of December 7, 2026: Answered by section 76, nothing to do here.)

- [x] **18. Take personal-dev down** (moved here from section 24), when every step above is done:
  1. Run `./serena aws destroy`. When it asks, type `personal-dev`.
  2. Expect it to finish with everything destroyed. If it stops with an error about the VPC (its network
     interfaces take a few minutes to go away), run `./serena aws destroy` again.
  3. The next day, in the AWS console, open Billing and Cost Management → Cost Explorer for your personal account:
     expect no new costs for the day after the destroy.

## 26. Quieter plans (15 minutes, at the next personal-dev deploy; done October 20, 2026)

**Audit of December 7, 2026.** Checked by Richard in personal-dev on October 20, 2026 (pull request 68): after a fresh
deploy the second plan replaced only the web task definition, for its two new delivery settings; `./serena aws plan`
then said "No changes"; and `pause` and `resume` changed only `desired_count` and the alarms' actions. personal-dev was
paused afterwards.

What it checks: the task definitions write out what ECS fills in (`hostPort`, `mountPoints`, `volumesFrom`,
`systemControls`, and an empty `environment` or `portMappings` where there are none), so Terraform stops replacing
them when nothing in them changed. A deploy always builds a new image tag (the commit and the time), so a deploy still
replaces the task definitions; the commands that apply again with the running images (`plan`, `pause`, `resume`,
`allow-my-ip`, `cdn-key`) shouldn't. From this pull request's branch on the Mac, signed in
(`aws sso login --profile bmu-personal`):

- [x] **1. (Dropped.)** This pull request first moved `backend/Dockerfile`'s base image to ECR Public too. Checked
  by Richard on October 20, 2026, but CI's `stack` job then failed twice with `429 Too Many Requests - Data limit
  exceeded` from public.ecr.aws (GitHub's runners share addresses), so the change was taken out and the local stack
  and the devtools image stay on Docker Hub.
- [x] **2. Deploy.** Run `./serena aws deploy`. In the plan, the four task definitions "must be replaced" (a new
  image), and in each one's `container_definitions` the only changes are `image` and `SERENA_BUILD`: no
  `- hostPort`, `- mountPoints = []`, `- volumesFrom = []`, `- systemControls = []`, `- portMappings = []` or
  `- environment = []` lines. Type `yes`.
- [x] **3. A plan with the running images changes nothing.** Run `./serena aws plan`. Expect "No changes. Your
  infrastructure matches the configuration." If it still shows a task definition to replace, copy its
  `container_definitions` lines here.
- [x] **4. Pausing replaces no task definition.** Run `./serena aws pause`. Expect a plan with only the services'
  `desired_count` (and the alarms' actions) changing, and no task definition replaced. Type `yes`. Then
  `./serena aws resume`, the same, and `./serena aws etl pahma` (the simulator lost its records).
- [x] When done, `./serena aws destroy` (type `personal-dev`), or `./serena aws pause` if personal-dev is kept for
  the next pull request.

## 27. The devtools image's base from ECR Public in AWS only (10 minutes, at the next personal-dev deploy; done October 20, 2026)

**Audit of December 7, 2026.** Recorded as passed in the team's notes of October 20, 2026 (pull request 70's description
has no result). Step 3 is also the AWS test T92, which passed in section 30 on October 21.

What it checks: `./serena aws deploy` builds the simulator's and fake ETL's image (`backend/Dockerfile`) with its
Python base image from Amazon ECR Public, by a named build context, while the local stack and CI still build the
same file from Docker Hub (ECR Public refused CI's shared runners: section 26, step 1). From this pull request's
branch on the Mac, signed in (`aws sso login --profile bmu-personal`):

- [x] **1. The local stack is unchanged.** Run `./serena down && ./serena up`. Expect it to start as before, and the
  build's output to name `docker.io/library/python:3.11-slim` (not `public.ecr.aws`).
- [x] **2. The AWS build uses ECR Public.** Run `./serena aws deploy` (or `./serena aws resume` first if
  personal-dev is paused). Under "== 2/3 The simulator's and fake ETL's image", expect a line like
  `[context python:3.11-slim] load metadata for public.ecr.aws/docker/library/python:3.11-slim`, and no
  `docker.io/library/python`. Type `yes` at the plan.
- [x] **3. The devtools image still works.** *Automated:* T92 (`./serena aws test`, section 30). Run `./serena aws etl pahma`. Expect "updated" and sample addresses (the
  fake ETL runs from that image, and the simulator it fills does too).
- [x] When done, `./serena aws pause` (or `./serena aws destroy`, type `personal-dev`).

## 28. Acknowledge all, and finding the waiting alerts, locally (15 minutes, before merging the pull request that adds them; done October 20, 2026, by serenade)

**Audit of December 7, 2026.** Fully automated by T84, T85 and T87 to T89, which passed on Richard's Mac on October 20
and 21, 2026 (pull request 75) and again on November 16 (pull request 223).

What it checks: decisions D207 to D218 (October 20, 2026). On the Alerts page, "All · Waiting (<n>)" and a red bar on
waiting rows; the bell and the banner open Waiting; "Acknowledge all (<n>)" asks first, listing the alerts (each a link
to its row), and acknowledges exactly those. serenade's T84, T85 and T87 to T89 check the same on BAMPFA. On the
local stack, from this pull request's branch (see "Testing a pull request locally" above), signed in to PAHMA as
`admin` (password `admin`) at http://localhost:5373/admin/.

**Before you start:** make four alerts wait. On **Settings** (the gear), under "Servable list check", change "Delta
threshold (%)" (not another setting: only it and the audit retention raise an alert) to 12.5 (any
reason), then **Use default** (any reason): that's two "An admin changed a setting" alerts. Do the same once more for a
third and fourth. Leave any older alerts as they are.

- [x] **1. The bell and the banner open Waiting (D213).** Expect the bell's red badge to count the waiting alerts and
  the banner to name the newest. Click the banner's **Open alerts**. Expect the address to end with `?show=waiting`,
  **Waiting (<n>)** to be chosen, and the table to list only the waiting alerts, each with its Acknowledge button.
  Go to **Overview**, then click the bell: the same.
- [x] **2. All, and the waiting rows' bar (D212, D214).** Click **All**. Expect `show=waiting` to leave the address,
  every alert of the last 30 days listed, and each waiting alert's row to have a red bar down its left edge (the
  acknowledged ones none). Sort by **Acknowledged**, change "Items per page" to 10 and go to page 2: the choice of
  All stays. Open **Audit log** from the menu, then press the browser's Back: All again, on page 2, as it was (All and
  Waiting change the address in place, like sorting and paging, so Back right after one leaves Alerts). Click
  **Waiting**: back to page 1, only the waiting ones, the sort and "Items per page" kept.
- [x] **3. Opened another way, All (D213).** On the **Audit log**, click an "alert acknowledge" entry's target (an
  alert of the last 30 days): expect Alerts on **All**, not Waiting, even while alerts wait.
- [x] **4. Acknowledge all asks first (D207 to D209).** With 2 or more waiting, expect **Acknowledge all (<n>)** at
  the right, above the table (with only 1 waiting, there's none: its row's button does it). Click it. Expect
  "Acknowledge <n> alerts?", the alerts listed newest first, all of them even if they're on other pages of the table,
  and the reminder that a problem still there is raised again the next day; no reason field; **Cancel** and
  **Acknowledge <n>**. Each line reads like "An admin changed a setting · delta_threshold_percent · 22:45 UTC" (the
  date too for an alert not raised today) (D217). Make the window short enough that the list doesn't fit: only the
  list scrolls, and the title, the reminder and the buttons stay in view (D216). Click **Cancel**: nothing changes.
  (More than 500 waiting, D218, is checked by the admin app's tests: a local stack won't have that many.)
- [x] **5. A listed alert is a link (D215).** Click **All**, click the **Raised** header once (oldest first), and set
  "Items per page" to 10. The waiting alerts, the newest, are now on the last page; if All fits on one page, do "Before
  you start" again until it holds more than 10 alerts. Open **Acknowledge all** and click the first listed alert (the
  newest). Expect the dialog to close, the table to move to the page that holds it, that row marked (shaded) and in
  view, and nothing acknowledged (the badge's count unchanged).
- [x] **6. Acknowledge them (D207, D210, D211).** Open **Acknowledge all** again and click **Acknowledge <n>**. Expect
  every row acknowledged by "admin" with the time, the button, the badge and the banner gone, and **Waiting (0)**
  showing "No alerts waiting.". On the **Audit log**, expect one "alert acknowledge" entry per alert. The banner never
  had its own Acknowledge all (D211).
- [x] **7. One acknowledged meanwhile is skipped.** Make two alerts wait again (step "Before you start"). Open
  **Acknowledge all** and leave the dialog open; in a second tab, acknowledge one of them with its row's button. Back
  in the first tab, click **Acknowledge 2**: expect no error, both acknowledged (the second tab's by its own click),
  and one audit entry for each, not two for the one.

## 29. A setting's value checked on Save, locally (10 minutes, before merging the pull request that adds it; done October 21, 2026, by serenade)

**Audit of December 7, 2026.** T30, T31 and T86 and the admin app's `settings.test.ts` automate it, and passed on
October 21 and November 16, 2026. No one recorded step 1's look at every hint, which comes from the API's bounds.

What it checks: decisions D219 to D221 (October 20, 2026). The Settings page's Change dialog checks a value when you
click Save, before sending it, and says what's wrong under the field in words, with the dialog left open; a value
Serena refuses anyway is said the same way. serenade's T30 and T86 check the same on BAMPFA. On the local stack, from
this pull request's branch (see "Testing a pull request locally" above), signed in to PAHMA as `admin` (password
`admin`) at http://localhost:5373/admin/, on **Settings** (the gear).

- [x] **1. The hints.** Click **Change** beside each setting in turn (then **Cancel**). Expect the hint under the field:
  00:00 to 23:59, Pacific; 5 to 300; 60 to 7,200 (2 hours); 0.1 to 100; 1 to 2,048 for each size limit; and the
  placeholder's "The Media CSID of a record in this museum's CollectionSpace".
- [x] **2. Not a value (D219, D221).** Change **Delta threshold (%)** to `5d`, give a reason, click **Save**. Expect
  "Give a number from 0.1 to 100." in red under the field, the cursor in the field, the dialog open, and no red
  message on the page. Type `12.5` instead: the message goes as you type. **Cancel**.
- [x] **3. Out of bounds, and whole numbers.** The same with **ETL poll interval** `12.5` and `301` ("Give a whole
  number from 5 to 300."), **Largest PDF file fetched** `4096` ("… from 1 to 2,048."), and the **Deadline** `8am`
  ("Give a time as HH:MM, from 00:00 to 23:59."). The order doesn't matter: without a reason, a bad value is named
  first; with a good value and no reason, "Give a reason first.".
- [x] **4. Nothing was sent.** Open **Audit log**: no "settings change" entry from steps 2 and 3, and no alert on the
  bell.
- [x] **5. A good value still saves.** Change **ETL poll interval** to `30` with a reason: saved, "changed; default
  value 15". Then **Use default** (any reason).

## 30. The AWS tests, personal-dev with the simulator (about 30 minutes, mostly waiting; before merging the pull request that adds them)

What it checks: decisions D222 to D231 (October 21, 2026). `./serena aws test` runs serenade's AWS tests, T90 to
T105 (`serenade/aws/`), against personal-dev: the steps of sections 24, 25 and 27 marked *Automated*. You run it,
signed in; it changes only what it undoes (two fake ETL refreshes and a recall it cancels). From this pull request's
branch on the Mac (`git switch <the branch> && git pull`), signed in (`aws sso login --profile bmu-personal`), with
Chrome installed:

Checked by Richard on October 21, 2026: steps 1 to 4, 6 and 7 at commit `a856b05` (`16 passed` twice, in about 4
minutes each; step 4 by the second run, whose T103 could recall again only because T104 had cancelled the first
run's recall), and step 5 at `348b090`.

- [x] **1. Deploy this branch.** personal-dev is paused: `./serena aws resume`, then `./serena aws deploy` (T91
  checks the running image is this branch's commit). Type `yes` at the plan: expect only the four task definitions
  replaced.
- [x] **2. The fake ETL's summary as JSON.** Run `./serena aws etl pahma --json`. Expect "Running the fake ETL …" and
  the task's ID, then one line of JSON starting `{"refresh_id":` with `"state": "updated"`. Run
  `./serena aws etl pahma --json 2>/dev/null`: only the JSON line. `./serena aws etl pahma` without `--json` prints as
  before.
- [x] **3. The tests.** Run `./serena aws test`. Expect it to name the environment, its address, the image and
  "museum pahma", then pytest: `16 passed` in about 5 to 10 minutes (T101 waits for Logs Insights, up to 5
  minutes). A failed browser test's screenshot is in `serenade/.run/failures/`. If T90 fails with "firing:
  serena-dev-web-down" just after the deploy, wait 10 minutes and run it again.
- [x] **4. It leaves nothing behind.** In the admin app (`<URL>/admin/`, PAHMA, `admin`/`admin`), "Recalls" shows no
  active recall; "Ended" has "serenade T104: an AWS test cancel"; the Audit log has the recall and its
  cancellation. Run `./serena aws test` again: `16 passed`.
- [x] **5. One test.** `./serena aws test -k t99 --headed`: expect `1 passed, 15 deselected` in about a minute (it runs
  the fake ETL first, for its sample address; T99 needs no browser, so none opens). `./serena aws test -k t100
  --headed`: Chrome shows the sign-in and Past refreshes, and `1 passed`. A test that builds on an earlier one (T101
  to T104) is skipped when run alone, as in the local suite: give `-k` both, for example `-k "t96 or t101"`.
  - Note (October 21, 2026): T100 alone was skipped at `a856b05`, because it waited for T95 without needing it. At
    `1c4f2eb` it ran but failed: alone, it made its refresh after Past refreshes had loaded, so the list didn't show
    it. Both fixed after.
- [x] **6. Only through `./serena aws test`.** Run `serenade/.venv/bin/python -m pytest serenade/aws`. Expect "The AWS
  tests run only through ./serena aws test (SERENADE_AWS_ENV isn't set)." and no test run.
- [x] **7. Not while paused.** `./serena aws pause` (type `yes`), then `./serena aws test`. Expect "'personal-dev' is
  paused: ./serena aws resume first." and no test run. Leave personal-dev paused.

## 31. Stage 1 in the UC Berkeley account, with the simulator (about half a day, spread over a week; before stage 1 is destroyed; done October 31, 2026, but for steps 5 to 7, superseded)

**Audit of December 7, 2026.** From the team's stage 1 notes of October 27 and 31, 2026. Steps 1 to 4 and 8 passed on
October 26 (102 resources with no AccessDenied; the AWS tests, 16 passed). Step 9's replays measured CPU and memory, but
the task sizes were never changed from those figures: design.md's Compute still calls them starting values. Step 10's
cost is noted in the step. Step 11 destroyed stage 1 on October 31.

What it checks: that Serena deploys and runs in the UC Berkeley test account under the deployer role Ops created for
Jira CS-9523 (`deploy/iam/serena-deployer-policy-mvp.json`; see `deploy/iam/README.md`), that only campus networks and the
campus VPN reach it, and how big its tasks need to be (design.md, Compute). Stage 1 passes when every step below is
ticked; then it's destroyed (step 11) and stage 2 is asked for. The settings are in
`deploy/environments/ucb-stage1.conf`. Every `./serena aws` command here takes `--env ucb-stage1`.

**Public test sign-ins.** The simulator's admin sign-ins (`admin` / `admin` and the others) are in this public
repository, and stage 1 is open to all of campus and the VPN, so anyone there can sign in to its admin app. Accepted
on October 21, 2026, since stage 1 holds only synthetic data. Don't put anything but synthetic data in it.

**Before you start** (once):

1. From Ops (CS-9523): the account number and the deployer role (`SerenaStage1Deployer`, with
   `deploy/iam/serena-deployer-policy-mvp.json`), assumed from your existing cspace SSO profile; the campus network
   and campus VPN address ranges; any tags the account requires (D251); and whether Serena should create its own VPC
   (`10.41.0.0/16`, public subnets, no NAT gateway) or use the account's shared dev/QA VPC.
   Also from Ops: the service-linked roles, if the role can't create them (`AWSServiceRoleForECS`,
   `AWSServiceRoleForElasticLoadBalancing`, CloudFront's for VPC origins), and, if the account is new, whether AWS has
   verified it for CloudFront (if a deploy is refused for that, Ops opens the AWS Support case and step 1 waits).
2. Add the profile Ops gave in CS-9523 to `~/.aws/config`, named `serena-stage1-deploy`, with `source_profile` set
   to your existing cspace SSO profile. Sign in with `aws sso login --profile <your cspace profile>`, then check with
   `aws sts get-caller-identity --profile serena-stage1-deploy` (expect the `SerenaStage1Deployer` role). The role's
   sessions last an hour; the AWS CLI and Terraform should renew them from the SSO sign-in during a long run (if
   one stops with an expired-token error, sign in again and rerun it).
3. In the clone on the Mac, on `main` (`git switch main && git pull`), create
   `deploy/environments/ucb-stage1.local.conf` (not committed) with three lines:
   `ACCOUNT_ID="<account number>"`, `ALERT_EMAIL="<your address>"` and
   `ALLOWED_CIDRS="<campus ranges>,<VPN ranges>"` (comma-separated, IPv4 only).

**The steps:**

- [x] **1. Deploy under Ops's deployer role.** Run `./serena aws deploy --env ucb-stage1`. Confirm the account,
  check the plan, type `yes`. Expect it to finish in about 15–25 minutes and print the address; `<URL>/health`
  answers `ok`. If any step fails with `AccessDenied`, note the action and resource here: the role needs
  it, and so does the stage 2 policy (`deploy/iam/serena-deployer-policy.json`): change both files in one pull request.
- [x] **2. Confirm the alert email.** Run `./serena aws confirm-alerts --env ucb-stage1` and paste the link from
  AWS's "Subscription Confirmation" email (don't click it).
- [x] **3. Status.** Run `./serena aws status --env ucb-stage1`. Expect web "running 2 of 2", worker and fakecspace
  "running 1 of 1", the image's tag ending in `main`'s commit, the allowed addresses from your `.local.conf`, the alert
  email confirmed, and for PAHMA its CollectionSpace account and ETL token "set".
- [x] **4. The AWS tests.** Run `./serena aws test --env ucb-stage1`. Expect `16 passed` (section 30). In the admin
  app, the header shows "AWS · UC Berkeley stage 1 · simulator".
- **5. Campus and VPN only.**
  1. On a campus network (not the VPN): open `<URL>/health`, `<URL>/admin/` and a sample address the fake ETL
     printed (`./serena aws etl pahma --env ucb-stage1`). Expect `ok`, the sign-in page and the image.
  2. Off campus, on the campus VPN: the same three. Expect the same.
  3. Off campus without the VPN (a phone without Wi-Fi): the same three. Expect 403 "open only to listed addresses"
     for each.
  (Audit of December 7, 2026: Superseded: only the VPN part was recorded before stage 1 was destroyed. personal-stage2
  checked the off-network case (section 54, step 7). Since D311, image paths are open to anyone, so the off-campus 403
  no longer holds.)
- **6. Someone else.** Ask a colleague on campus or the VPN to open a sample address and the admin app's sign-in
  page. Expect both to work for them, with nothing set up on their side.
  (Audit of December 7, 2026: Superseded: not recorded before stage 1 was destroyed. Colleagues reach ucb-stage2 since
  sections 75 and 76.)
- **7. An alert and an alarm by email.** As section 25, steps 12 and 13, with the alarm
  `serena-stage1-cspace-refused` and `--profile serena-stage1-deploy`. Expect both emails at `ALERT_EMAIL`, and the
  alarm's "OK" email about 15 minutes later.
  (Audit of December 7, 2026: Superseded: the alert and the forced alarm were raised, but no one recorded the emails'
  arrival before stage 1 was destroyed. The same emails arrived in personal-dev (section 25, steps 12 and 13).)
- [x] **8. Two web tasks.** Run `./serena aws logs web --env ucb-stage1` while opening a few sample addresses. Expect
  requests answered by both tasks (two different task IDs in the log stream names), and no errors.
- [x] **9. Task sizes.** Replay the busiest hour and a typical hour of the cleaned access logs (`./serena aws replay`,
  section 32 and `serenade/README.md`;
  `LOG=~/dev/src/rtl/rtl-team-notes/monsoon-imageserver/tools/access-logs/out/clean/2026-09.tsv.gz`, or a later
  month). Each run ends with the web and worker services' CPU and memory; note them here, with the run's `sent`,
  `late` and `statuses`. Expect no 5xx answers other than a 504 on a first request whose fetch takes over 60
  seconds (D184), and few or no `late` requests (many means the Mac or the VPN couldn't keep up: note it). Expect
  few or no `no answer` (status 0) either. A request on a connection CloudFront had closed is now sent once more on a
  new one, and `retried` counts those (added November 3, 2026: the first busiest-hour run, before that, lost 653
  requests this way, all within 1.3 seconds, none of which reached Serena). Note `retried` with the other figures.
  1. The busiest hour, cold: `./serena aws replay --env ucb-stage1 --log $LOG --busiest hour --dry-run`, then the
     `./serena aws etl …` command it prints (override the delta threshold on that refresh if its check fails, as in
     section 32, step 3), then the same replay without `--dry-run` (about an hour). Expect `answers` all `served`.
  2. The same hour, warm and five times faster: add `--speed 5 --follow 100` (about 12 minutes; the followed ones
     answer 200).
  3. A typical hour, cold: `--from 2026-09-10T14:00 --minutes 60 --first-row 20000` (3,046 requests in September
     2026): its dry run, the `./serena aws etl … --first-row 20000` command it prints (its servable list check fails
     on the delta threshold, as every row is new: override the threshold on that refresh on the Refreshes page; don't
     run the fake ETL again), then the replay.
  4. Note the highest CPU and memory of each service at each run. The task sizes in design.md (Compute) and
     Terraform are then set from them, in their own pull request.
- [x] **10. Cost.** After about a week, in the AWS console, Billing and Cost Management → Cost Explorer, filtered by
  the tag `project = serena` (or ask Ops if the role can't see it): note the daily cost here. It helps
  size stage 2 (WAF on, two web tasks, all day).
  Noted October 31, 2026: the `project` tag wasn't active for cost allocation, so Cost Explorer couldn't filter by
  it. Compared service by service with the week before, ECS cost about $2.50 a day; with the load balancer and public
  addresses at list price, stage 1 cost about $3.60 a day (`deploy/README.md`, Cost). Ops is asked to activate the tag.
- [x] **11. Take stage 1 down**, when every step above is ticked and its notes are committed:
  1. Stage 1 was deployed before the Terraform split (D302), so its state is still the old `app.tfstate`, which
     `main`'s `./serena aws` refuses (it names the commit to use). Destroy it from that commit, in a worktree so your
     clone's branch stays as it is: `git worktree add ../serena-stage1-destroy f4cad43`, copy
     `deploy/environments/ucb-stage1.local.conf` into the worktree's `deploy/environments/`, and in the worktree run
     `./serena aws destroy --env ucb-stage1`. When it asks, type `ucb-stage1`. Afterwards,
     `git worktree remove --force ../serena-stage1-destroy`.
  2. Expect it to finish with everything destroyed. If it stops with an error about the VPC, run it again.
  3. Tell Ops on CS-9523 that stage 1 is done, and ask for stage 2.

## 32. The access-log replay, personal-dev with the simulator (about 1 hour; before merging the pull request that adds it)

What it checks: decisions D278 to D288 (October 22, 2026). `./serena aws replay` replays a slice of a cleaned access
log against personal-dev, after the fake ETL has made records with files of about the logged sizes (`--sizes`, D283),
and reads the services' CPU and memory from CloudWatch. From this pull request's branch on the Mac
(`git switch <the branch> && git pull`), signed in (`aws sso login --profile bmu-personal`), with
`LOG=~/dev/src/rtl/serena/tools/access-logs/out/clean/2026-09.tsv.gz`:

Checked by Richard on October 22, 2026, at commit `63f4f36`: every step, as noted under each. The report's `answers`
and `latency` fields, the fake ETL's override hint, and the override wording in steps 3 and 7 came after, from what
the run showed: at `63f4f36` the report had `first_requests` and `repeats` (first in that run, so a warm run's hits
were counted as first requests too), and a 302 to the unavailable image looked like a served one.

- [x] **1. Deploy this branch.** `./serena aws resume`, then `./serena aws deploy`. At the plan, expect the
  simulator's task definition replaced (`cpu` 512, `memory` 2048), with the four task definitions as usual.
- [x] **2. A dry run.** `./serena aws replay --log $LOG --busiest minute --dry-run`. Expect, with nothing sent and no
  AWS call: "Slice: 2026-09-18T13:40:00-07:00 for 1 minutes: 1128 requests for 1128 files
  (100KB:1069,1MB:17,5MB:41,20MB:1)" and "records it needs, first: ./serena aws etl pahma --env personal-dev --sizes
  100KB:1069,1MB:17,5MB:41,20MB:1".
- [x] **3. The records.** Run the printed `./serena aws etl …` command. After a refresh with other records (personal-dev's
  last had 21 rows), expect `check_failed` on the delta threshold, with the hint to override it. Override the delta
  threshold on that refresh on the admin app's Refreshes page, with a reason: it goes to `checking`, then `updated`
  (1,108 written). Don't run the fake ETL again: its records are already in the simulator. (A refresh with the same
  options as the last updated one passes without an override.)
  - `pahma-2026-10-22-1`: 1,129 rows, 1,108 added (5,276% of the last 21 rows); overridden, then updated.
- [x] **4. The busiest minute, cold.** `./serena aws replay --log $LOG --busiest minute`. Expect "Replaying against
  https://…", then a JSON summary: `sent` 1128, `late` 0 or close, `statuses` all `302`, `answers` all `served` (not
  `unavailable`: that would mean the records aren't servable, as when step 3's override wasn't done); then, after 3
  minutes, four lines of CPU and memory (web and worker). Count the files fetched; expect 1,128:
  `aws --profile bmu-personal --region us-west-2 logs filter-log-events --log-group-name /serena/dev/web --start-time "$(( $(date +%s) - 900 ))000" --filter-pattern '"fetched"' --query 'length(events)'`.
  - 1,128 sent in 60.2 seconds, none late, all 302; latency p50 0.107 s, p95 0.275, p99 0.683, max 1.315. Web CPU
    average 11.8%, busiest minute 18.9%, highest 33.6%; memory under 7%. Worker idle (CPU 0.1%, memory 6.2%).
    1,128 "fetched" lines.
- [x] **5. Warm, faster, following some redirects.** `./serena aws replay --follow 50 --speed 5 --busiest minute --log
  $LOG`. Expect the run in about 12 seconds, the latencies lower than in step 4 (every file is cached now), and 22
  `200`s among the `statuses` (one redirect in 50, delivered by CloudFront).
  - Without `--follow`: 12.1 seconds, none late, p50 0.040 s, max 0.568; web CPU busiest minute 3.4%, highest 10.2%.
    No new "fetched" lines (all hits). With `--follow 50`: 22 `200`s and 1,106 `302`s; web CPU busiest minute 15.4%,
    highest 46.2% (one short spike: the followed requests don't reach the task).
- [x] **6. Files of about the logged size.** No refusals and no files the simulator couldn't make, in the last hour:
  `aws --profile bmu-personal --region us-west-2 logs filter-log-events --log-group-name /serena/dev/web --start-time "$(( $(date +%s) - 3600 ))000" --filter-pattern '"refused"' --query 'length(events)'`
  and the same with `--log-group-name /serena/dev/devtools` and `--filter-pattern '"couldn"'`. Expect `0` from each.
  - `0` and `0`: the 1,128 fetches (41 of about 5 MB and one of about 20 MB among them) were all decoded and stored.
- [x] **7. A cold run again.** `./serena aws replay --log $LOG --busiest minute --first-row 10000 --dry-run`: expect
  the fake ETL command to end with `--first-row 10000`. Run it: expect `check_failed` on the delta threshold again
  (every row is new), and override it as in step 3. Then the replay with `--first-row 10000`: expect latencies like
  step 4's again, not step 5's, and `answers` all `served`.
  - `pahma-2026-10-22-2`: 1,128 added, 1,128 removed; overridden. The replay: none late, all 302, p50 0.113 s, p95
    0.284, max 1.367; web CPU average 13.1%, busiest minute 25.1%, highest 41.3%; memory 7.3%.
- [x] **8. Refused where it must be.** Add the line `OPEN_IMAGES=true` to `deploy/environments/personal-dev.local.conf`,
  run `./serena aws replay --log $LOG --busiest minute --dry-run`: expect "'personal-dev' isn't an environment with the
  simulator and closed images: the replay runs only against one (D279)." Remove the line. Then
  `serenade/.venv/bin/python -m serenade.load.replay --log $LOG --busiest minute --url https://example.invalid`:
  expect "The replay sends requests only through ./serena aws replay …" and nothing sent.
  - Both refused as expected; the line removed (`grep -c` printed 0).
- [x] **9. Pause.** `./serena aws pause` (type `yes`).

**After a replay, before `./serena aws test`** (added October 22, 2026, after the AWS tests failed following this
section): the replay leaves Serena's servable list on the replay's records, so the tests' fake ETL refresh (20 rows)
fails on the delta threshold and their sample file gets the unavailable image (T92, T95 to T98). Run
`./serena aws etl pahma`, then override the delta threshold on that refresh on the admin app's Refreshes page
(or override it on the tests' own failed refresh, then run the tests again). Also deploy the checked-out commit first:
T91 checks that the running image is it.

## 33. Daily request counts, personal-dev with the simulator (15 minutes, then 5 minutes the next day; before merging the pull request that adds them)

**Audit of December 7, 2026.** Steps 2 to 5 have no record. personal-dev and personal-prod are gone, so do them on
ucb-stage2 or ucb-prod. Step 2 can be done in production only while the logs of its first worker start (November 25,
2026) are kept: about 30 days, if production keeps the default retention.

What it checks: issue #96's daily counts of cache hits, misses and unserved requests, and their backfill from the
log. From this pull request's branch on the Mac, signed in (`aws sso login --profile bmu-personal`):

- **1. Deploy this branch.** `./serena aws resume`, then `./serena aws deploy`. At the plan, expect a new table
  `serena-dev-request-counts` (or your environment's prefix), the worker's policy with `request-counts` and two
  `RequestCount…` statements, and `SERENA_LOG_GROUP` and `SERENA_LOG_RETENTION_DAYS` in the worker's environment.
  (Audit of December 7, 2026: Superseded: the table has shipped to every environment, and CI's `terraform test` checks
  it.)
- [ ] **2. The backfill.** Within a minute of the worker starting, expect a "requests counted" line per museum in the
  worker's log, with `days` 28 (or fewer, if the worker has counted some days before):
  `aws --profile bmu-personal --region us-west-2 logs filter-log-events --log-group-name /serena/dev/worker --start-time "$(( $(date +%s) - 900 ))000" --filter-pattern '"requests counted"' --query 'events[].message' --output text | tr '\t' '\n'`.
  Expect no "requests not counted" line.
- [ ] **3. The counts match the log.** For a day with requests (the replay's, say, or `./serena aws test`'s), compare
  the stored item with the Past requests page's By day row for that day, with "Last 7 days":
  `aws --profile bmu-personal --region us-west-2 dynamodb get-item --table-name serena-dev-request-counts --key '{"pk":{"S":"pahma"},"sk":{"S":"<YYYY-MM-DD>"}}' --output json | jq '.Item | {hits, misses, unserved}'`.
  Expect hits + misses to equal the page's served count, and the unserved reasons to match.
- [ ] **4. The next day.** An hour or more after the next UTC midnight (5 p.m. or 6 p.m. Pacific), expect one more
  "requests counted" line per museum, with `days` 1, and an item for the day just ended.
- [ ] **5. A restart counts nothing again.** Stop the worker's task (the service starts another). Expect no
  "requests counted" line from the new task: every day is counted already.

## 34. From the cache or CollectionSpace on Past requests, in AWS (15 minutes, after section 33's backfill; before merging the pull request that adds it)

What it checks: issue #96's card and the Served card's split, against the stored counts. On personal-dev or
personal-prod, deployed from this pull request's branch (`./serena aws --env <env> deploy`; at the plan, expect the
web role's policy with a `RequestCountsRead` statement, and the task definitions replaced):

- [ ] **1. The Served card's split.** Open Past requests with "Last 24 hours". Under "by size", expect "from the cache
  <n> · from CollectionSpace <m>", the two adding up to the Served total.
- [ ] **2. Collapsed to start.** Below By day and Most requested, expect "▸ From the cache or CollectionSpace" and one
  line: "Since <the first day counted>: <n> served · from the cache … (…%) · from CollectionSpace … (…%) · unserved
  …", with a bar. No table, no Day / Week / Month / Year switch.
- [ ] **3. Opened.** Click the title. Expect the switch (Day selected) and a table, newest first: today's row first,
  "(today, so far)", then the stored days. Compare yesterday's row with the stored item (section 33, step 3): the
  same hits ("From the cache"), misses ("From CollectionSpace") and unserved count.
- [ ] **4. Week, Month, Year.** Click each. Expect weeks labelled "2026-W44 (Oct 26 – Nov 1)", the current one "(so
  far)", and the first one counted "(from <day>)" when counting began after its Monday; months as "October 2026";
  the address gains `counts=week` (and so on). Change the page's range: the card doesn't reload or change.
- [ ] **5. Remembered.** Reload the page: the card is still open. Collapse it and reload: collapsed.
- [ ] **6. Fresh requests.** Browse a few Thumbnails (some new, some seen before), wait a minute, reload. Expect
  today's row and the totals to have grown by those requests, new ones as "From CollectionSpace".

## 35. A refresh's state as a pill, on the local stack (5 minutes; before merging the pull request that adds it; steps 1 to 3 done October 27, 2026; step 4 waits for an accessibility pass)

**Audit of December 7, 2026.** Richard, October 27, 2026: every check passed but VoiceOver (step 4), which he postponed
to a dedicated accessibility effort. T135 automates steps 1 to 3 and passed on November 16.

**Automated** (`./serena test`; `serenade/tests/test_refresh_pages.py`, on the Botanical Garden): T135 checks steps 1
to 3, and that a pill's icon is hidden from screen readers, so only its words are read out. Step 4, with VoiceOver
itself, stays by hand.

What it checks: issue #107. With `./serena up`, run `./serena etl pahma`, then `./serena etl pahma --rows 3` (fewer rows
than the delta threshold allows, so its check fails; `--failed` doesn't call Serena at all), and sign in to PAHMA:

- [x] **1. Past refreshes.** Expect the failed refresh's State as a red pill, "Servable list check failed", with a
  failure icon before it; the other refresh's as a green "Updated" pill, with no icon.
- [x] **2. The refresh's page.** Open the failed refresh: expect the same red pill, with its icon, at the start of the
  state line.
- [x] **3. Overview.** Expect "Newest refresh:" followed by the newest refresh's ID and its pill.
- [ ] **4. A screen reader.** With VoiceOver on the failed row, expect only "Servable list check failed" read out for
  the State cell, not the icon.
## 36. An overridden delta threshold, on the local stack (10 minutes; before merging the pull request that adds it; done October 27, 2026, but for VoiceOver in step 4)

**Audit of December 7, 2026.** Richard, October 27, 2026: every step passed, as in pull request 111's run by hand. Step
4's VoiceOver words wait for the accessibility effort, with section 35's step 4. The state now reads "Checking the ETL
list" (pull request 133).

**Automated** (`./serena test`; `serenade/tests/test_refresh_pages.py`, on the Botanical Garden): T138 checks steps 1
and 3 (the banner, "Updated by override" without a reload, the check's heading and the line under it), and T140 the
orange pill on Past refreshes and Overview once it's updated (step 4). By hand: step 2, step 4's blue pill with the
shield while it checks, its hover and VoiceOver, and step 5.

What it checks: issues #108 and #110. With `./serena up`, run `./serena etl pahma`, then `./serena etl pahma --rows 3`
(its check fails on the delta threshold alone), and sign in to PAHMA:

- [x] **1. Override.** Open the failed refresh and click "Override the delta threshold". Give a reason and confirm.
  Expect a banner under the state line, in orange with a shield: "A safety check failed, and an admin overrode it",
  then how far the list went past the threshold ("The servable list changes <n>% of the rows, <m> times the 5%
  threshold: far past it.", since issue #120),
  then "Delta threshold overridden by <you> at <time> UTC.", then "Reason: <your reason>", then that Serena is
  checking the same list again. Expect your reason not to be under Reasons.
- [x] **2. While it checks.** If you catch it while the state is "Checking the servable list", expect "Servable list
  check: failed, overridden by admin" (no chip: the heading says it), and the threshold problem struck through with
  "(overridden)".
- [x] **3. It finishes by itself.** Without reloading, within about 10 seconds expect an orange pill with a shield,
  "Updated by override" (never a green "Updated"), "Servable list check: failed, overridden by admin" with no chip
  (never "passed" on its own), a line under it saying it passed without the delta threshold, the check's warning, and
  the servability update. The banner ends "and updated from it. The team was emailed."
- [x] **4. Past refreshes and Overview.** Expect the same orange "Updated by override" pill on both, and on Past
  refreshes an orange bar down the row's left edge. While it was still checking, expect its blue state pill with a
  shield after it instead: hover over the shield (or tab to it) for "Delta threshold overridden by <you> at <time>
  UTC". With VoiceOver, expect the same words read out.
- [x] **5. Not activity.** Before step 1, open the browser's developer tools on Network. Expect each GET of the refresh
  the page makes by itself while it checks to carry `X-Serena-Background: 1`, so an open tab still signs out when idle.

## 37. Refresh on Past requests (15 minutes: 5 on the local stack, 10 in AWS; before merging the pull request that adds it; done October 27, 2026)

**Audit of December 7, 2026.** Richard, October 27, 2026: every step passed, as in pull request 115's run by hand. That
statement is the only record of step 5 in AWS.

What it checks: issue #100. Serenade's T106 checks steps 1 to 3 on the local stack, where the log is a file and
Refresh finds a request at once. In AWS the log is Logs Insights, which takes up to about a minute to find a request.

- [x] **1. Read when.** With `./serena up` and `./serena etl pahma`, sign in to PAHMA and open Past requests. Beside
  the range, expect "Read <date> <time> UTC" and a Refresh button.
- [x] **2. Refresh.** In another tab, open a PAHMA file once
  (`http://localhost:8300/pahma/imageserver/blobs/<any CSID>/content`). Click Refresh: expect "Reading the log…"
  with a spinner where the time was, the numbers staying, then a later "Read …" time and that request in the table.
- [x] **3. The limit.** Click Refresh again at once. Expect, under the button, "Read again less than 10 seconds ago,
  so Serena gave the same numbers. Try again in <n> seconds." and the same read time. Wait 10 seconds: Refresh reads
  again.
- [x] **4. Coming back.** Leave Past requests for another page (Overview, say; nothing there is part of this step),
  and come back to it through the sidebar, not by reloading, within a minute of the read time: the same read time, no
  "Reading the log…". Leave it again, wait until the read time is over a minute old and come back: "Reading the
  log…" (locally it may only flash), then a new read time.
- [x] **5. In AWS.** On personal-dev, deployed from this branch: browse two Thumbnails, wait a minute, then click
  Refresh on Past requests with "Last hour". Expect them in the table and in "From the cache or CollectionSpace"'s
  today row. Click Refresh four times quickly: expect the try-again message. In the CloudWatch console, Logs Insights'
  History tab for the app's log group: expect six queries per fresh read (and two for the counts), and no more than
  one fresh read per web task in any 10 seconds.

## 38. Past refreshes and Overview update by themselves, on the local stack (10 minutes; before merging the pull request that adds it; done October 27, 2026)

**Audit of December 7, 2026.** Pull request 123: "Checked by hand: section 38 on the local stack, built from this branch
(cc22b11); every step passed."

What it checks: that Past refreshes and Overview load again by themselves while a refresh is checking or updating, as
a refresh's own page does (mockup version 48). The worker usually finishes in seconds, so these steps stop it to hold a
refresh at "Checking the servable list". With `./serena up`, run `./serena etl pahma`, then
`./serena etl pahma --rows 3` (its check fails on the delta threshold alone), and sign in to PAHMA:

- [x] **1. Hold it.** Stop the worker: `docker compose -p serena stop worker`. Open the failed refresh and override the
  delta threshold with a reason: its state is "Checking the servable list", and stays so.
- [x] **2. Past refreshes.** Open the browser's developer tools on Network, then Past refreshes: its row is the blue
  "Checking the servable list" pill with the shield after it. Expect a `refreshes` request every 5 seconds or so, each
  but the first with `X-Serena-Background: 1`.
- [x] **3. Away.** Open Recalls (any page but Past refreshes and Overview) and wait 15 seconds: no `refreshes`
  requests. Come back to Past refreshes through the sidebar: one request without the header, then every 5 seconds
  with it again.
- [x] **4. It finishes by itself.** Stay on Past refreshes and start the worker: `docker compose -p serena start
  worker`. Without reloading, within about 10 seconds expect the orange "Updated by override" pill, and no more
  `refreshes` requests after that.
- [x] **5. Overview.** With the worker running, make a new failed refresh with the full list, `./serena etl pahma`
  (not `--rows 3` again: step 4 left that list in place, so it would pass), then repeat steps 1 and 4 with it,
  watching Overview's "Newest refresh:" instead: `status` requests every 5 seconds while it checks, each but the first
  with the header, then "Updated by override" without a reload, and no more requests.
- [x] **6. Nothing working.** With no refresh checking or updating, leave Past refreshes or Overview open for a
  minute: no `refreshes` or `status` requests (the `alerts` banner's own checks carry on).

## 39. Manual refresh, on the local stack (20 minutes; before merging the pull request that adds it; superseded by section 46, not run)

**Audit of December 7, 2026.** Superseded by section 46: pull request 135 (October 28, 2026) made Manual refresh a dry
run and Apply, and the waiting state, "Run the servability update" and the closing dialog are gone. Nothing to run.

What it checks: issue #118 (decisions MR1 to MR15; mockup versions 49 and 50). With `./serena up`, run
`./serena etl pahma` twice (two ETL lists, the second the same as the first), and sign in to PAHMA:

- **1. Where it is.** Expect "Manual refresh" in the menu's ADMIN group, none in DAILY REFRESH, and on Overview
  "When a refresh failed, or its servable list didn't reach Serena: Manual refresh." The old address,
  `…/pahma/start-refresh`, opens Manual refresh.
- **2. The ETL's lists.** Expect "A recent list from the ETL" chosen, and a table of PAHMA's lists, newest first,
  "newest" on the first: refresh date, uploaded (UTC), rows, the refresh's outcome as a pill, a short SHA-256 with ⧉
  (copies all of it), and the refresh's ID as a link.
- **3. Too soon.** Click "Check the servable list": expect "Choose a list first." and "Give a reason first.", and
  focus on the first list. Nothing starts.
- **4. An older list.** Pick the second list: expect at once a warning that it isn't the newest, what that does,
  and that a new list from the ETL list script is better. Type a reason and click "Check the servable list":
  expect a dialog, "Check an older list?". Cancel.
- **5. The newest list, checked here.** Pick the newest list, give a reason and check it (no dialog: no open
  refresh, the newest list). Expect, at the top of the page, "Your check: pahma-<today>-3" with a blue pill, "With the
  ETL's list for <today> (from pahma-<today>-2)", and a spinner line; within about 10 seconds, without a reload,
  "Waiting for the servability update", the counts (21 rows; 0 added), "The check passed." and "Run the servability
  update". The address is still Manual refresh's.
- **6. Waiting means waiting.** Open the refresh's link: its page says "a manual refresh, with the ETL's list for
  <today>", that it waits for an admin, and has "Run the servability update". Click "← Back to Manual refresh":
  the page is as you left it. On Past refreshes, its Refresh date has "manual refresh · ETL list".
- **7. Run it.** Click "Run the servability update": expect "Updating servability" with a spinner, then
  "Updated" and the update's counts. On the Audit log: "manual refresh" (its details: from, refresh date, rows,
  SHA-256, reason) and "update run", both by `admin`.
- **8. An open refresh.** Run `./serena etl pahma --rows 3` (fails on the delta threshold; it stays open). Reload
  Manual refresh: a warning names it, "still open". Pick any list, give a reason and check: the dialog asks to close
  it. Confirm: the old refresh is Abandoned, its reasons saying "closed by the manual refresh pahma-<today>-<n>".
- **9. A waiting refresh is closed by the next.** Let the new one reach "Waiting for the servability update", don't
  run it, and run `./serena etl pahma`: the waiting one is Abandoned ("a later refresh started before the servability
  update ran"), and, once Manual refresh is shown again, its result says it was closed.
- **10. Override on the page.** Pick the list of the failed `--rows 3` refresh, check it (confirm closing the open
  one if asked): expect it to fail only on the delta threshold, with "Override the delta threshold". Override with a
  reason: expect "Delta threshold overridden by admin…", then "Waiting for the servability update" with "The check
  passed without the delta threshold", and an alert saying it waits for an admin. Run it, or leave it.
- **11. Busy.** With the worker stopped (`docker compose -p serena stop worker`), start any check; while it's
  "Checking the servable list", reload Manual refresh: the warning says it's being checked and to wait, and checking
  another list says so too, without a dialog. Start the worker again (`docker compose -p serena start worker`).
- **12. Upload.** Choose "Upload a file": the same fields as Start a refresh had (file, refresh date, the live
  public core checkbox). Upload `./serena etl pahma --file-only > /tmp/pahma.tsv`'s file with a reason: the result
  says "With an uploaded list for <today>", and Past refreshes' tag "manual refresh · uploaded list".

## 40. How far past the delta threshold, on the local stack (10 minutes; before merging the pull request that adds it; done November 16, 2026, by serenade)

**Audit of December 7, 2026.** T136, T138 and T145 automate it and passed on November 16, 2026 (pull request 223). No
one has looked at the percent's red by eye. Step 5's "confirm closing" comes from before the dry run (pull request 135).

**Automated** (`./serena test`; `serenade/tests/test_refresh_pages.py`, on the Botanical Garden, where the last ETL
list update had 20 rows): T136 checks steps 1 to 3 and 6, T138 step 4, and T145 step 5 with an uploaded list. The red
of the percent stays by hand (the tests check that it's marked).

What it checks: issue #120's first idea (mockup version 47; "far past" from 10 times the threshold, decided October
27, 2026). With `./serena up`, run `./serena etl pahma` (21 rows), then `./serena etl pahma --rows 18` (it fails on the
delta threshold alone, about 2 times past it), and sign in to PAHMA:

- [x] **1. Past it.** Open the failed refresh. Expect the check's line to end "(<n>% of the 21 rows of the last
  servability update; <m> times the 5% threshold)", with the percent in red, and no red note under it.
- [x] **2. The dialog.** Click "Override the delta threshold": expect "this list changes <n>% of the rows, <m> times
  the 5% threshold" in its first paragraph, the percent in red, and no "Far past" note. Cancel.
- [x] **3. Far past it.** Run `./serena etl pahma --rows 3` and open its refresh (the same one: the ETL job's next
  run takes up its pending refresh).
  Expect, under the check's line, a red note: "Far past the delta threshold. <n>% is <m> times the threshold: the last
  servability update had 21 rows, this list has 4. A change this large is usually a first load or the wrong file.
  Check that the file is the right one before you override." Open the dialog: the same note, and its first paragraph
  ends "threshold: far past it." Cancel.
- [x] **4. Overridden.** Override it with a reason. Expect the banner's line "The servable list changes <n>% of the
  rows, <m> times the 5% threshold: far past it.", and the red note under the check gone (the banner says it).
- [x] **5. Manual refresh.** On Manual refresh, pick the `--rows 3` list (confirm closing any open refresh) and check
  it. Expect the same counts line, the red note above "Override the delta threshold", and the note again in its
  dialog. Cancel.
- [x] **6. Within it.** Open the refresh from step 1's first `./serena etl pahma` (Updated): expect "the threshold is
  5%", not in red, and no note.

## 41. The Overridden filter on Past refreshes, on the local stack (5 minutes; before merging the pull request that adds it; done November 16, 2026, by serenade)

**Audit of December 7, 2026.** T137 and T140 automate it and passed on November 16, 2026 (pull request 223).

**Automated** (`./serena test`; `serenade/tests/test_refresh_pages.py`, on the Botanical Garden): T137 checks step 1,
and T140 steps 2 to 4.

What it checks: issue #120's third idea (mockup version 47). With `./serena up`, run `./serena etl pahma`, then
`./serena etl pahma --rows 3` (its check fails on the delta threshold), and sign in to PAHMA:

- [x] **1. None yet.** Open Past refreshes from the menu. Expect "All" chosen and "Overridden (0)" beside it, above the
  table. Click "Overridden (0)": expect "No overridden refreshes in the last 30 days."
- [x] **2. One.** Open the failed refresh and override it with a reason. Open Past refreshes from the menu: expect All
  again, "Overridden (1)", and every refresh listed, the overridden one with its orange bar.
- [x] **3. Overridden.** Click "Overridden (1)": expect only the overridden refresh, and `?show=overridden` in the
  address. Reload: still Overridden.
- [x] **4. Back and the menu.** Open the refresh and use the browser's Back: still Overridden. Click "Past refreshes"
  in the menu: All again.

## 42. Why the change is expected, on the local stack (10 minutes; before merging the pull request that adds it; done November 16, 2026, by serenade)

**Audit of December 7, 2026.** T138, T139, T141 and T145 automate it and passed on November 16, 2026 (pull request 223).
No one recorded step 4's email, whose text T139 checks in the alert.

**Automated** (`./serena test`; `serenade/tests/test_refresh_pages.py`, on the Botanical Garden): T138 checks steps 1
to 3, T139 step 4 (the email itself stays by hand), T145 step 5 with an uploaded list, and T141 step 6 for Retry the
ETL list update. A Recall's and a Settings change's reasons are T77's and T34's.

What it checks: issue #120's fourth idea (mockup version 47). With `./serena up`, run `./serena etl pahma`, then
`./serena etl pahma --rows 3` (its check fails on the delta threshold), and sign in to PAHMA:

- [x] **1. The dialog.** Open the failed refresh and click "Override the delta threshold". Expect "Why is the change
  expected? (required)" with First load, Known bulk change in CollectionSpace, Testing and Something else, none
  chosen, then the Reason field, its hint "Required, at least 20 characters: what changed, and how you know it's
  expected."
- [x] **2. Nothing chosen.** Type "too short" and click the button: expect "Choose why the change is expected." under
  the kinds, with focus on First load, and "Say a little more: at least 20 characters (9 so far)." under the reason.
  Nothing is sent: the refresh is still "Servable list check failed".
- [x] **3. Override.** Choose "Known bulk change in CollectionSpace": its message goes. Make the reason "PAHMA
  republished many images" and click the button. Expect the banner's "Reason: Known bulk change in CollectionSpace:
  PAHMA republished many images", and that line not under Reasons.
- [x] **4. The alert and the audit log.** On Alerts, expect the new alert's message to end "Reason: Known bulk change
  in CollectionSpace: PAHMA republished many images" (the email carries the same message). On the Audit log, the "threshold override" entry's details read
  "Reason: Known bulk change in CollectionSpace: PAHMA republished many images" and "Delta percent: …".
- [x] **5. Manual refresh.** Run `./serena etl pahma --rows 3` again. On Manual refresh, pick that list, check it
  (confirm closing any open refresh), click "Override the delta threshold": the same kinds and hint. Choose
  "Testing", give a reason of 20 characters or more, and confirm: expect "Reason: Testing: …" under the result.
- [x] **6. Other reasons.** Open a Recall, Retry the servability update or a Settings change: expect a plain reason,
  with no kinds and no 20-character minimum.

## 43. A refresh's reasons in two lists, on the local stack (10 minutes; before merging the pull request that adds it; done November 16, 2026, by serenade, but for step 5, superseded)

**Audit of December 7, 2026.** T135, T138 and T19 automate steps 1 to 4 and passed on November 16, 2026 (pull request
223). Since pull request 135, a failed pending refresh is "replaced by" the manual refresh, with no confirmation, rather
than "closed by" it.

**Automated** (`./serena test`; `serenade/tests/test_refresh_pages.py`, on the Botanical Garden): T135 checks steps 1
and 2, and T138 step 3. T19, on UCJEPS, checks step 4's two lines for a manual refresh and the refresh it replaced.
Step 5 stays by hand.

What it checks: issue #120's second idea (mockup version 47). With `./serena up`, run `./serena etl pahma`, and sign in
to PAHMA:

- [x] **1. None.** Open the updated refresh: expect "What went wrong" and "What admins did", each "None.", and no
  "Reasons" heading.
- [x] **2. What went wrong.** Run `./serena etl pahma --rows 3` and open its refresh: under What went wrong, "1 problem
  in the servable list"; What admins did, "None.".
- [x] **3. An override.** Override it with a kind and a reason. Expect under What admins did "Delta threshold
  overridden by admin at <time> UTC; its reason is in the banner above.", the reason only in the banner, and "1
  problem in the servable list" still under What went wrong.
- [x] **4. A manual refresh, and the refresh it closed.** Run `./serena etl pahma --rows 3` again (it fails and stays
  open). On Manual refresh, pick a list, give a reason and confirm closing the open refresh. Open the closed refresh:
  "closed by the manual refresh <id>" under What admins did, its "1 problem…" under What went wrong. Open the new one:
  "manual refresh with the ETL's servable list for …: <your reason>" under What admins did.
- **5. Abandoned by the ETL.** Leave the new one waiting, and run `./serena etl pahma`. Open it again: "a later
  refresh started before the servability update ran" under What went wrong.
  (Audit of December 7, 2026: Superseded by pull request 135: a manual refresh no longer waits for an admin, so nothing
  can be left waiting.)

## 44. "ETL list", waiting or working, and the current and pending refreshes, on the local stack (15 minutes; before merging the pull request that adds it; steps 1 and 4 to 6 done November 16, 2026, by serenade)

**Audit of December 7, 2026.** T134, T135 and T148 automate steps 1, 4, 5 and 6 and passed on November 16, 2026 (pull
request 223). Steps 2 and 3 stay by hand and have no record.

**Automated** (`./serena test`; `serenade/tests/test_refresh_pages.py`, on the Botanical Garden): T134 checks step 1,
T135 steps 4 and 5, and T148 step 6 (on Alerts, the failed check's alert and the override's). Steps 2 and 3 stay by
hand: a refresh is working for only a few seconds.

What it checks: mockup version 55's state pills, the "since" line, Overview's current and pending refreshes and a
pending refresh's four steps (decided October 28, 2026). With `./serena up`, sign in to PAHMA:

- [x] **1. None yet.** Before any refresh, Overview's Current refresh says "None yet: Serena hasn't had an ETL list
  update." and Pending refresh says "None" and "Nothing under way.".
- [ ] **2. Working.** Run `./serena etl pahma` and watch Overview while it runs: Pending refresh shows "Checking the
  ETL list" or "Applying the ETL list" in blue with a small spinner, and "Checking since <time> UTC (just now):
  usually a few minutes."; then Current refresh shows the new refresh, Updated, its rows and time, and Pending says
  "None".
- [ ] **3. Reduced motion.** Turn on Reduce motion (macOS: System Settings › Accessibility › Display) and repeat 2:
  the spinner shows but doesn't turn.
- [x] **4. Needs an admin.** Run `./serena etl pahma --rows 3`. Pending refresh is outlined in red, "Pending refresh:
  needs an admin", the pill "ETL list check failed" with the failure icon, and "Nothing changed. Fix the ETL list and
  rerun the ETL job, or apply another ETL list." (or, failed only on the delta threshold, "override it on its page…").
  Current refresh still shows the one from 2.
- [x] **5. Its steps.** Open the pending refresh: four steps under its state line: Started, ETL list received and ETL
  list checked… with the third in red ("ETL list check failed") and the fourth "Apply the ETL list" to come; under
  them the same words as on Overview, with "below" in place of "on its page". The updated refresh's page has no
  steps.
- [x] **6. The words.** On Past refreshes, a refresh's page, Settings ("ETL list check"), Media look up ("last ETL list
  update") and Alerts (a new "An ETL list check failed" alert from 4), no page says "servable list" or "servability
  update"; Manual refresh says "the ETL list script".
- **7. Past the deadline.** Since November 10, 2026 (section 65), a refresh is due by the first deadline at or
  after it starts, so a refresh started after a deadline already past today is due tomorrow and isn't late, and none
  on the local stack works long enough to pass a deadline. The backend's tests (`test_an_evening_refresh_is_due_the_next_morning`)
  and the admin app's (`states.test.ts`) check the line; section 65 checks it on ucb-stage2.
  (Audit of December 7, 2026: A pointer, nothing to do here: see section 65.)

## 45. A failed ETL list update, on the local stack (15 minutes; before merging the pull request that adds it; steps 1 to 4 done November 16, 2026, by serenade)

**Audit of December 7, 2026.** T141 to T143 automate steps 1 to 4 and passed on November 16, 2026 (pull request 223).
Steps 5 and 6 (Serena's own retry after 10 minutes, and its alert) stay by hand and have no record.

**Automated** (`./serena test`; `serenade/tests/test_refresh_pages.py`, on the Botanical Garden): T141 checks steps 1
and 2, T142 step 3, and T143 step 4, with two browsers. Steps 5 and 6 stay by hand: Serena's own retry comes after 10
minutes.

What it checks: the failed update's rules (decided October 28, 2026; mockup versions 55 and 56): Serena retries a
failed update by itself, an admin's retry, a retry that comes second, and "partly replaced". An update can't be made
to fail on the local stack, so `./serena failed-update` records one, repeating the museum's last updated ETL list.
With `./serena up`, run `./serena etl pahma`, then `./serena failed-update pahma`, and sign in to PAHMA:

- [x] **1. Overview.** Current refresh: the updated one, with "partly replaced" in the warning colour and "<pending
  refresh>'s update stopped partway, so Serena serves some of each ETL list, never a file either one restricts or
  drops. Serena tries the update again every 10 minutes, until HH:MM UTC." (6 hours from now). Pending refresh,
  outlined in red: "ETL list update failed", and "… Retry the ETL list update on its page to try now, or apply
  another ETL list."
- [x] **2. Its page.** The four steps, the last in red, and the same words with "below". "Retry the ETL list update"
  opens a dialog that says Serena runs the update again now, doing only what's left, and also tries again by itself
  every 10 minutes until HH:MM UTC.
- [x] **3. Retry it.** Give a reason and retry: the state goes to "Applying the ETL list", then Updated; Overview's
  current refresh is the retried one, with no "partly replaced", and Pending says "None". Under What admins did:
  "ETL list update retried by admin: <your reason>". The Audit log has "update retry".
- [x] **4. A retry that comes second.** Run `./serena failed-update pahma` again and open the new refresh in two
  tabs. Retry it in the first; in the second, open the dialog and retry: a red message "Not retried: admin retried it
  first, and Serena is applying the ETL list now. This page shows the refresh as it is.", and the page shows the
  refresh as it is, with no Retry button. The Audit log has one "update retry".
- [ ] **5. Serena retries it.** Run `./serena failed-update pahma` again and wait 10 minutes (or follow
  `./serena logs worker` for "ETL list update retried"): the refresh is Updated, with no admin's retry under What
  admins did.
- [ ] **6. The alert.** On Alerts, "An ETL list update failed" for the refresh from 5 says "Serena tries the update
  again every 10 minutes, until HH:MM UTC." (The alert after the last try, "Serena has stopped retrying it", is
  covered by the backend's tests: it would take 6 hours here.)

## 46. Manual refresh as a dry run and Apply, on the local stack (20 minutes; before merging the pull request that adds it; steps 1 to 7 done November 16, 2026, by serenade)

**Audit of December 7, 2026.** T19, T134 and T144 to T146 automate steps 1 to 7 and passed on November 16, 2026 (pull
request 223). They found step 3's bottom card not folding away, which pull request 224 fixed. Step 8 (rule D for a
failed update rather than a failed check) has no test and no record.

**Automated** (`./serena test`; `serenade/tests/test_refresh_pages.py`, on the Botanical Garden, unless said): T134
and T144 check steps 1 to 4; T19, on UCJEPS, step 5, and a pending refresh whose check failed replaced without a
confirmation (step 8's rule); T145 step 6; T146 step 7.

What it checks: Manual refresh reworked (decided October 28, 2026, mockup version 55); it replaces section 39 for
this page. With `./serena up`, run `./serena etl pahma` twice (two ETL lists to choose from), and sign in to PAHMA:

- [x] **1. The top card.** Manual refresh starts with "Current refresh:" (the newest, Updated, its rows, "Serena serves
  from it") and "Pending refresh: none.", then "Replace with:" and its two choices. No list, no check button yet.
- [x] **2. Choose from previous.** The bottom card "Previous ETL lists" shows the last lists, newest first. "Check the
  ETL list" shows only once one is picked; the top card says which.
- [x] **3. The dry run.** Pick the older list and check it: "The dry run passed", when, against which update, the
  counts, "Nothing has changed."; the bottom card folds away. Past refreshes and the Audit log have nothing new. Pick
  the other list: the result goes and the check shows again.
- [x] **4. Apply.** Check the older list again. Under "Apply it": the older-list warning. Press Apply refresh without
  a reason: "Give a reason first." Give one and apply: a dialog asks to confirm the older list; confirm. The summary
  says the refresh started, with which list and the reason, and points to Past refreshes and Overview. There the
  refresh checks and is Updated by itself, with no "Run the update". "Replace with another ETL list" starts over.
- [x] **5. An upload.** Run `./serena etl pahma --file-only > /tmp/list.tsv` (outside the repository), choose "Upload
  one", choose the file and check it. Apply without the live public core checkbox: it says so. Tick it, give a
  reason and apply: Updated by itself; Past refreshes tags it "manual refresh · uploaded list".
- [x] **6. Apply with override.** Make a list that changes too much (`./serena etl pahma --rows 3 --file-only >
  /tmp/three.tsv`), upload and check it: "The dry run failed only on the delta threshold", the far-past note if it
  applies, and "Apply with override" in red. Apply without a kind, then with a reason under 20 characters: each says
  what's missing. With both: the summary says the threshold is overridden; Alerts has "An admin overrode the delta
  threshold"; the refresh is Updated by override. (Run `./serena etl pahma` afterwards to go back to 20 rows.)
- [x] **7. Other problems.** Upload a file that isn't an ETL list: "The dry run found N problems", the table, no
  Apply; Cancel goes back to "Replace with:".
- [ ] **8. A pending refresh in the way (rule D).** Run `./serena failed-update pahma`: the top card says the pending
  refresh needs an admin, and the current one is partly replaced. Check and apply a list: no warning, no
  confirmation; the summary says it replaced the failed refresh, whose page says "replaced by the manual refresh
  <id>". A refresh waiting for the ETL job (the warning "is still under way … Applying your ETL list stops it", then
  a confirmation) and a busy one ("wait for it to finish") are covered by the app's and the backend's tests.

## 47. The personal root and its modules from scratch, personal-dev with the simulator (about 1 hour, mostly waiting; before merging the pull request that adds them; done October 29, 2026)

**Audit of December 7, 2026.** Step 5: personal-dev was paused afterwards (the team's notes of October 31, 2026).

What it checks: D302. The Terraform is now `deploy/terraform/personal` built from `deploy/terraform/modules/` (core,
files, simulator), with its state in `personal.tfstate`. personal-dev and personal-prod were destroyed before the
move, so personal-dev is deployed new: everything is created, nothing is moved. From this pull request's branch on the
Mac (`git switch <the branch> && git pull`), signed in (`aws sso login --profile bmu-personal`), with Chrome
installed. Every command takes `--env personal-dev` (the default).

Checked by Richard on October 29, 2026, at commit `ee4e81a` (after the merge): steps 1 to 4. In the first run of step
4, T96 failed ("Miss from cloudfront" on the repeat, minutes after the distribution was made; the code before the move
did the same); it passed alone a few minutes later, and a second full run gave `16 passed`. T96 now tries the repeat
for a minute.

- [x] **1. Deploy.** `./serena aws deploy`. Expect a plan that only creates: nothing changed or destroyed. Type
  `yes`. It takes about 15 to 25 minutes (CloudFront) and ends with the address and the simulator's
  admin sign-in.
- [x] **2. Status.** `./serena aws status`: the state path ends in `serena/dev/`; web, worker and fakecspace
  `running 1 of 1`; "Image delivery: on" with one signing key; the alert email as before.
- [x] **3. Nothing left to do.** `./serena aws plan`: "No changes."
- [x] **4. The AWS tests.** `./serena aws test`: `16 passed`. If T90 fails with "firing: serena-dev-web-down" just
  after the deploy, wait 10 minutes and run it again; if it fails with "no confirmed alert email", run
  `./serena aws confirm-alerts` first.
- [x] **5. Afterwards.** `./serena aws pause` to keep it, or `./serena aws destroy` (type `personal-dev`), then
  `./serena aws status`: "Not deployed".

## 48. UC Berkeley data only in UC Berkeley accounts (5 minutes; before merging the pull request that adds it; done October 31, 2026)

**Audit of December 7, 2026.** The team's notes of October 31, 2026: "Checklist section 48: all three steps pass."

What it checks: `./serena aws deploy` of an environment with a real CollectionSpace shows the rule and waits for the
account's number (decided October 29, 2026). Nothing is deployed in steps 1 and 2. From this pull request's branch on
the Mac, signed in (`aws sso login --profile bmu-personal`).

- [x] **1. A wrong answer stops it.** `./serena aws deploy --env personal-prod` (real CollectionSpace settings, in a
  personal account, destroyed). Expect "WARNING: 'personal-prod' uses a real CollectionSpace: pahma", the account,
  and the rule; press Enter without typing. Expect "Stopped; nothing was deployed." and `./serena aws status --env
  personal-prod`: "Not deployed".
- [x] **2. Only the exact number goes on.** Run it again and type the account's number with a digit changed: the same
  "Stopped". (Typing the right number would deploy, which must not happen in a personal account.)
- [x] **3. The simulator asks nothing.** `./serena aws plan --env personal-dev` and, if you're deploying anyway,
  `./serena aws deploy --env personal-dev`: no warning.

## 49. The shared root, before stage 2 (10 minutes; before merging the pull request that adds it; step 1 done October 29, 2026; steps 2 and 3 superseded)

**Audit of December 7, 2026.** Step 1: the team's notes say personal-dev was checked on each split pull request, and
that section 49 "checked only that the personal root was unchanged". Steps 2 and 3 have no record.

What it checks: the shared root for QA and production (D302, decisions TQ1 to TQ9) leaves the personal root as it
was, and `./serena aws` knows a shared environment. Stage 2 itself is checked in its own section, once Ops and DevOps
have given its VPC, subnets, domain and addresses (pull request 2b). From this pull request's branch on the Mac,
signed in (`aws sso login --profile bmu-personal`).

- [x] **1. personal-dev unchanged.** `./serena aws plan --env personal-dev` (deployed or paused): "No changes." (The
  WAF moved into a module, with `moved` blocks; personal-dev has WAF off.)
- **2. A shared environment needs its settings.** `./serena aws status --env ucb-stage2`, with no
  `ucb-stage2.local.conf`: "'ucb-stage2' is on the shared root: set VPC_ID in deploy/environments/ucb-stage2.local.conf".
  (Audit of December 7, 2026: Superseded: overtaken by real deploys of the shared root (section 54, ucb-stage2 and
  ucb-prod), whose settings now come from SSM (sections 55 and 71).)
- **3. allow-my-ip is for the personal root.** With dummy values in `ucb-stage2.local.conf` (`VPC_ID=vpc-0`,
  `APP_SUBNET_IDS=a,b`, `LB_SUBNET_IDS=c,d`, `DOMAIN_NAME=example.edu`), `./serena aws allow-my-ip --env ucb-stage2`:
  "'ucb-stage2' is on the shared root: its addresses are ADMIN_CIDRS …". Then delete `ucb-stage2.local.conf`.
  (Audit of December 7, 2026: Superseded, as step 2.)

## 50. Stage 2, the shared QA environment, with the simulator museum (about half a day; before stage 2 is given real records; steps 1 to 4 done November 5, 2026; overtaken when stage 2 moved to PAHMA QA)

**Audit of December 7, 2026.** Stage 2 was deployed on November 5, 2026, by hand and then by the pipeline, with no
AccessDenied; the fake ETL ran (21 rows), and the team's notes say only steps 5 and 8 were left when it moved to PAHMA
QA. No `aws test` output survives. ucb-stage2 has run ever since (step 9).

What it checks: the split in a UC Berkeley account, deployed from the shared root (D302) under the stage 2 deployer
policy (`deploy/iam/serena-deployer-policy.json`, D297, D305), with only the simulator museum until every AWS test
passes (D300, TQ8). Every `./serena aws` command here takes `--env ucb-stage2`. The settings are in
`deploy/environments/ucb-stage2.conf`.

**Public test sign-ins.** While stage 2 runs only the simulator museum, its admin app takes the simulator's sign-ins,
which are public in this repository, from anyone in `ADMIN_CIDRS` (campus and the VPN). Accepted as for stage 1
(section 31), since it holds only synthetic data until then.

**Before you start** (once):

1. From Ops: the account, the stage 2 deployer role or permission set with the policy above (Ops can check it first
   with `aws iam simulate-principal-policy`), the VPC and its subnets (private ones for the tasks, behind the NAT
   gateway, and public ones for the load balancer, two zones each), whether the VPC already has S3 and DynamoDB
   gateway endpoints, and the NAT gateway's outbound address (D303). From DevOps: the campus name for stage 2 (D293)
   and webapps-qa's Apache hosts' outbound addresses (D290).
2. Add the profile to `~/.aws/config` as `serena-stage2-deploy` and check it with
   `aws sts get-caller-identity --profile serena-stage2-deploy`.
3. Create `deploy/environments/ucb-stage2.local.conf` (not committed) as `ucb-stage2.conf`'s comments list: the
   account, `VPC_ID`, `APP_SUBNET_IDS`, `LB_SUBNET_IDS`, `CREATE_GATEWAY_ENDPOINTS`, `DOMAIN_NAME`, `APACHE_CIDRS`,
   `ETL_CIDRS` (with the NAT gateway's address, for the fake ETL), `ADMIN_CIDRS` (campus and VPN) and `ALERT_EMAIL`.

**The steps:**

- [x] **1. The certificate.** `./serena aws deploy`: the image repositories and the certificate are made, then it
  prints the certificate's DNS record and "Run ./serena aws deploy again once the record is in DNS". Give DevOps the
  record. Note any `AccessDenied` (action and resource): each changes the policy.
- [x] **2. The deploy.** Once ACM shows the certificate as issued, `./serena aws deploy` again. Expect a plan that only
  creates, then the load balancer's own name; give it to DevOps for the campus name's DNS record. Note any
  `AccessDenied`.
- [x] **3. Status and plan.** `./serena aws status`: web (2), worker and fakecspace running, image delivery on, the
  admitted address lists. `./serena aws confirm-alerts`. `./serena aws plan`: "No changes."
- [x] **4. The AWS tests, on campus or the VPN.** `./serena aws etl pahma`, then `./serena aws test`. Expect every
  test to pass but T108, which skips (your address is admitted). T106 checks HTTPS on the campus name and nothing on
  port 80; T107 that `/etl/` is refused from campus with the listener's 403.
- **5. Off campus and off the VPN** (a phone's hotspot): `./serena aws test -k t108`: `1 passed` (no connection at
  all). `curl -sS --max-time 10 https://<campus name>/health` times out.
  (Audit of December 7, 2026: Done from a phone hotspot in section 75, step 1 (December 7, 2026). Superseded since: D311
  opened the image paths and `/health` to anyone.)
- **6. From webapps-qa's Apache host** (with DevOps): its proxy to Serena's image paths returns the 302 to the
  files' CloudFront address; `curl -sS -o /dev/null -w '%{http_code}\n' https://<campus name>/admin/` from that host
  answers 403 ("Not from this address."), unless its address is also in `ADMIN_CIDRS`.
  (Audit of December 7, 2026: Superseded by D311: webapps-qa redirects to Serena with a 302 instead of proxying (section
  75, step 7).)
- **7. WAF limits each visitor, not the Apache host.** In the AWS console, WAF › Web ACLs (us-west-2) ›
  `serena-stage2` › Rules: `rate-limit-per-visitor-through-apache` aggregates on the forwarded IP. With DevOps, a
  burst of requests through Apache from one browser (above the rate limit within 5 minutes) is blocked for that
  visitor only; another visitor through the same Apache host still gets images.
  (Audit of December 7, 2026: Superseded by D311: visitors reach the load balancer from their own addresses, limited by
  `rate-limit-per-address`. The rule through Apache exists only with `APACHE_CIDRS`, which QA doesn't set.)
- **8. A slow first fetch is answered** (D295): `./serena aws etl pahma --sizes 100KB:20,100MB:1` adds a record 20,
  a catalog card with a 100 MB original (records 0 to 19 are the ones step 4 listed and cached, so one of them would be
  a hit). Then `curl -sS -o /dev/null -w '%{http_code} after %{time_total}s\n'
  https://<campus name>/pahma/imageserver/blobs/ef4acca9-f986-5c88-9c4d-b99289417c73/content` (PAHMA's record 20):
  a 302 after the fetch (seconds to tens of seconds), not a 504; again, at once.
  (Audit of December 7, 2026: Superseded: ucb-stage2 has no simulator since November 5. Section 54, step 8 checked it on
  the same shared root, and on November 5 a 192 MB original got its 302 on ucb-stage2.)
- [x] **9. Leave it running** for stage 2's next phase (PAHMA's QA records, with the pipeline, D268).

## 51. Make an ETL list from the simulator, on the local stack (10 minutes; before merging the pull request that adds it)

**Audit of December 7, 2026.** Step 3: T147 makes the list with one record soft-deleted meanwhile, and passed on
November 16, 2026 (pull request 223). Step 5 has no record: a look at Manual refresh on ucb-stage2, which runs without
the simulator, would settle it.

**Automated** (`./serena test`; `serenade/tests/test_refresh_pages.py`, on the Botanical Garden): T147 checks steps 1
to 4. A soft-deleted record is still counted among the records ("19 rows from 20 records; not listed: 1
soft-deleted").

What it checks: Manual refresh's "Make one from the simulator" (serena-fakecspace-questions F12, mockup version 57).
With `./serena up` (rebuilt: `SERENA_SIMULATED_CSPACE` is new) and `./serena etl pahma`, sign in to PAHMA:

- [x] **1. The choice.** Manual refresh's "Replace with:" has a third choice, "Make one from the simulator". Choose it:
  the bottom card "Make an ETL list from the simulator" has "Make the ETL list"; there's no check button yet.
- [x] **2. Make it.** Press it: "N rows from M records", and the top card names the list
  (`simulator-pahma-<time>.tsv`). The rows are the 20 records `./serena etl` added and the placeholder image.
- [x] **3. What's left out.** Soft-delete one of the records (`curl -s -X POST
  http://localhost:8380/_fake/delete/<Media CSID>`, a CSID from Media look up) and press "Make it again": one row fewer,
  and "not listed: 1 soft-deleted". The dry run's result, if there was one, is gone.
- [x] **4. Check and apply.** Check it: "The dry run passed" (or failed only on the delta threshold, with a small
  list). There's no live public core checkbox. Give a reason and apply: the summary says "made from the simulator";
  on Past refreshes the refresh is Updated by itself and its page's reasons say "… made from the simulator: <reason>".
- [ ] **5. Not elsewhere.** In personal-dev without the simulator, or in stage 2, the choice isn't there (the app's and
  backend's tests cover the 404 and the refused setting).

Checked by hand October 30, 2026, on `main` @ 9ce98b0 (with section 52): steps 1, 2 and 4. Steps 3 and 5 not
checked by hand; the backend's and the app's tests cover them.

## 52. The simulator from the fakecspace package, on the local stack (10 minutes; before merging the pull request that adds it)

What it checks: the local stack runs the shared simulator (fakecspace 0.2.0 from PyPI, F15 step 2) in place of
`backend/fakecspace`, with one store per museum. Rebuild first: `./serena down`, then `./serena up`.

- [x] **1. It starts.** `./serena logs fakecspace` shows Uvicorn on port 8180; Overview loads for PAHMA.
- [x] **2. Each museum's records.** `./serena etl pahma` and `./serena etl cinefiles`: both refreshes are Updated, and
  a PAHMA image and a CineFiles PDF from Media look up open.
- [x] **3. Make one from the simulator** (section 51) for CineFiles: its rows are CineFiles' records only (the
  restricted PDFs listed as restricted), none of PAHMA's.
- [x] **4. Sign in** as `admin`, `pahma-admin` and `viewer` as before (the simulator's accounts are the package's).

Checked by hand October 30, 2026, on `main` @ 9ce98b0 (after #148): all four steps passed.

## 53. Shared mode, on the local stack (15 minutes; before merging the pull request that adds it)

What it checks: `./serena up shared` (serena-fakecspace-questions F15 step 4) uses the simulator shared with the BMU.
It needs a clone of cspace-fakecspace's `main` beside this one, with `compose.shared.yml` (merged in its PR #6; `git
pull` first). Start from `./serena down`.

- [ ] **1. It starts the shared simulator.** `./serena up shared` says "Starting the shared simulator from
  ../cspace-fakecspace", then Serena is up. `docker compose -p fakecspace-shared ps` shows it healthy; `./serena
  status` has no `fakecspace` service.
- [ ] **2. Records go there.** `./serena etl pahma` is Updated, and `curl -s http://localhost:8680/_fake/media` lists
  its 20 records; `http://localhost:8380` doesn't answer.
- [ ] **3. Switching is refused.** `./serena up` says Serena is running with the shared simulator; `./serena down`
  says the shared simulator is still running.
- [ ] **4. Already running.** `./serena up shared` again says "The shared simulator is already running", and the
  records are still there.
- [ ] **5. With the BMU** (once the BMU has `./bmu up shared`): a BMU job for PAHMA with an image; then Manual refresh,
  "Make one from the simulator" for PAHMA lists that record, and after Apply its image comes out of Serena.
- [ ] **6. Back to its own.** `./serena down && ./serena up`: the stack has its own simulator again (port 8380).

## 54. Stage 2 rehearsed in a personal account, with the simulator museum (about half a day, mostly waiting; before section 50; done November 1, 2026)

**Audit of December 7, 2026.** Pull request 169's description gives each step's result: "No changes" in step 5, 18
passed and 1 skipped (T108) in step 6, T108 passed off the network in step 7, a 302 after 9.8 seconds in step 8, the
destroy as the deployer in step 11. Step 10's findings were fixed in the same pull request.

What it checks: section 50 in a personal account first, so that Ops gets a policy we've seen work. The shared root
(D302) is deployed by a role that has only the stage 2 deployer policy (`deploy/iam/serena-deployer-policy.json`, D297,
D305), in a VPC made like Ops's (D303), with only the simulator museum. Every command here takes
`--env personal-stage2` (`deploy/environments/personal-stage2.conf`; `deploy/README.md`, Rehearsing stage 2 in your own
account). Steps 6 and 7 of section 50 need DevOps's Apache hosts and aren't rehearsed. It costs about $5 a day while
it exists, so finish with step 11.

**Before you start** (once): a domain whose DNS is a Route 53 hosted zone in the account (a cheap one registered
through Route 53 does), Docker running, and `aws sso login --profile bmu-personal`.

- [x] **1. What Ops provides.** `./serena aws rehearsal-vpc --env personal-stage2`. The first time it asks you to confirm
  the account. Terraform's plan only creates: the VPC, four subnets, the internet and NAT gateways, two route tables,
  the role `rehearsal-stage2r-deployer` and three policies `rehearsal-stage2r-deployer-1` to `-3`; type `yes`. It
  saves `VPC_ID`, the subnets, `ETL_CIDRS` and `ADMIN_CIDRS` in `personal-stage2.local.conf` and prints a profile:
  add it to `~/.aws/config`. Then add `DOMAIN_NAME=stage2r.<your domain>` and `ALERT_EMAIL` to the `.local.conf`.
- [x] **2. The deployer is the role.** `aws sts get-caller-identity --profile serena-rehearsal-deploy`: an `Arn` with
  `assumed-role/rehearsal-stage2r-deployer/`. `aws ec2 create-vpc --cidr-block 10.99.0.0/16 --profile
  serena-rehearsal-deploy --region us-west-2`: `UnauthorizedOperation` (no VPC changes, D303).
- [x] **3. The certificate.** `./serena aws deploy --env personal-stage2`: the image repositories and the certificate,
  then its DNS record (CNAME, name, value) and "Run ./serena aws deploy again". Add the record in the hosted zone (Route
  53 › Hosted zones › your domain › Create record: the name without the domain, type CNAME, the value). Within a few
  minutes the certificate is issued (ACM in us-west-2). Note every `AccessDenied` below (action and resource).
- [x] **4. The deploy.** `./serena aws deploy --env personal-stage2` again: a plan that only creates (with two gateway
  endpoints, `CREATE_GATEWAY_ENDPOINTS=true`); `yes`. Note every `AccessDenied`. As soon as the load balancer
  `serena-stage2r` exists (a few minutes into the apply), add `stage2r` in the hosted zone: an alias A record to it.
  Added after the deploy's health check, your resolver may keep "no such name" for up to 15 minutes; on a Mac,
  `sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder` clears its own cache (a router that answers DNS
  itself may keep it longer).
- [x] **5. Section 50, step 3:** `status`, `confirm-alerts` and `plan` ("No changes."), with `--env personal-stage2`.
- [x] **6. Section 50, step 4,** from this computer (its address is `ADMIN_CIDRS`): `./serena aws etl pahma` and
  `./serena aws test`. Every test passes but T108, which skips.
- [x] **7. Section 50, step 5,** from a phone's hotspot (an address not in `ADMIN_CIDRS`): `./serena aws test -k t108`
  passes, and `curl -sS --max-time 10 https://<DOMAIN_NAME>/health` times out.
- [x] **8. Section 50, step 8:** a slow first fetch is answered, not a 504.
- [x] **9. Pause and resume** as the deployer: `./serena aws pause`, then `./serena aws resume`; no `AccessDenied`.
- [x] **10. The findings.** Each `AccessDenied` from steps 3 to 9 (and step 11's destroy) is fixed in
  `deploy/iam/serena-deployer-policy.json` and listed in the pull request, then `./serena aws rehearsal-vpc` again
  updates the role and the failed step is repeated. None left: the policy goes to Ops for section 50.
- [x] **11. Clean up.** Delete the `stage2r` record in the hosted zone. `./serena aws destroy --env personal-stage2`, as the deployer (no `AccessDenied`), then
  `./serena aws rehearsal-vpc --env personal-stage2 destroy`. `aws ec2 describe-nat-gateways --profile bmu-personal
  --region us-west-2 --filter Name=state,Values=available --query 'NatGateways[].NatGatewayId'`: `[]`. The hosted zone
  and the domain stay (about $0.50 a month and $3 a year).

## 55. Settings in SSM Parameter Store, on personal-stage2 (30 minutes; before merging the pull request that adds it)

**What this is about.** Until now, `./serena aws` has read an environment's settings from two files on the computer
you run it on: `deploy/environments/<env>.conf` (committed) and `<env>.local.conf` (not committed: the account number,
addresses, the alert email). The deploy pipeline won't have those files: it runs in AWS. So an environment can now keep
its settings in SSM Parameter Store, AWS's store for configuration values, in its own account (D273, DP10). Each
setting is one parameter, named `/serena-<SERENA_ENV_NAME>/settings/<SETTING>`: for personal-stage2,
`/serena-stage2r/settings/VPC_ID` and so on.

- `SETTINGS=ssm` in the environment's files switches it on. Then every `./serena aws` command reads the settings
  from SSM, not from the files. Only four stay in the files, since they say how to reach the account at all:
  `AWS_PROFILE`, `AWS_REGION`, `SERENA_ENV_NAME` and `ADMIN_PROFILE`.
- `./serena aws settings push` copies the files' settings into SSM. It lists what it would change and asks first.
  `settings show` lists what's in SSM. `settings delete` removes them all once the environment is gone.
- To change a setting: edit the file, then `settings push`.

This section tries all of it on personal-stage2, the stage 2 rehearsal's environment, in your personal account.
Nothing is deployed. Steps 3 to 5 make the rehearsal's VPC for a few minutes, which costs a few cents (its NAT gateway
bills by the hour).

**Before you start:**

- Sign in: `aws sso login --profile bmu-personal`.
- Run every command from the clone or worktree that has this pull request's branch: only it has
  `./serena aws settings`.
- That folder needs `deploy/environments/personal-stage2.local.conf`, the rehearsal's settings that aren't committed
  (the account number, `ADMIN_CIDRS`, `DOMAIN_NAME`, `ALERT_EMAIL`). Git ignores it, so a new clone or worktree doesn't
  have it: copy it from the folder section 54 ran in, for example
  `cp <that folder>/deploy/environments/personal-stage2.local.conf deploy/environments/`. Edit it with any editor; a
  Claude session never prints it (it holds the account number and an email address).

Two profiles take part. The `settings` and `rehearsal-vpc` commands run as `bmu-personal`, the account's
administrator (`ADMIN_PROFILE` in `personal-stage2.conf`), since they come before the deployer exists. Every
other command runs as `serena-rehearsal-deploy`, the deployer role with only the stage 2 policy, which `rehearsal-vpc`
makes.

**The steps:**

- [x] **1. Switch personal-stage2 to SSM; nothing is there yet.** Open `deploy/environments/personal-stage2.local.conf`
  in an editor and add a line `SETTINGS=ssm`. Then:

  ```
  ./serena aws settings show --env personal-stage2
  ```

  Expect `'personal-stage2' in SSM, account <your account>, /serena-stage2r/settings/:` and then `none yet`.

- [x] **2. Copy the settings into SSM.**

  ```
  ./serena aws settings push --env personal-stage2
  ```

  It lists every setting from the two files with a `+` (new in SSM): among them `TERRAFORM_ROOT=shared`, `WAF=true`,
  `WEB_COUNT=2`, your `DOMAIN_NAME` and `ALERT_EMAIL`. Then it asks `Write these to SSM? … [y/N]`. Answer `n`: it says
  `Stopped; nothing was changed.` Run it again and answer `y`: `Done.`

  Then `./serena aws settings show --env personal-stage2`: the same settings, one per line, with nothing after them in
  brackets (the files and SSM agree). Run `settings push` once more: `SSM already has these settings …`, and no
  question, since nothing would change.

- [x] **3. A command saves a setting in SSM.** `rehearsal-vpc` makes the VPC Ops would provide, and saves its IDs as
  settings. Now that personal-stage2 uses SSM, they should go to SSM (and to the `.local.conf`, so the files stay a
  whole copy).

  ```
  ./serena aws rehearsal-vpc --env personal-stage2
  ```

  Terraform shows a plan that only creates (the VPC, four subnets, the internet and NAT gateways, two route tables, the
  deployer role and three policies); type `yes`. It takes a few minutes and ends with
  `Saved in SSM (/serena-stage2r/settings/, …): VPC_ID, APP_SUBNET_IDS, LB_SUBNET_IDS, ETL_CIDRS …`.

  Then `settings show`: the list now has `VPC_ID`, `APP_SUBNET_IDS`, `LB_SUBNET_IDS` and `ETL_CIDRS`, again with
  nothing in brackets. `settings push`: `SSM already has these settings`.

- [x] **4. Other commands read SSM, as the deployer.** To see that the files no longer count, make them disagree with
  SSM: add a line `WEB_COUNT=3` to the `.local.conf` (SSM still has 2). Then:

  ```
  ./serena aws status --env personal-stage2
  ```

  This runs as the deployer role, so it also shows that the stage 2 policy is enough to read the settings. Expect:
  - first, `Note: the files on this computer differ from SSM in WEB_COUNT; SSM's are used …`;
  - then the `Environment:` line and `Settings: SSM, /serena-stage2r/settings/`;
  - then `Not deployed`;
  - and no `AccessDenied` anywhere.

  `settings show` marks the difference: `WEB_COUNT=2   (the files here: 3)`.

  Now push the change: `settings push` shows `~ WEB_COUNT=3 (was 2)` (`~`: changed); answer `y`. Then put it back:
  remove the `WEB_COUNT=3` line, `settings push` again, which shows `~ WEB_COUNT=2 (was 3)`; answer `y`.

- [x] **5. A command removes a setting from SSM.** Delete the rehearsal's VPC:

  ```
  ./serena aws rehearsal-vpc --env personal-stage2 destroy
  ```

  Type `yes` when Terraform asks. Then `settings show`: `VPC_ID`, the two subnet lists and `ETL_CIDRS` are gone. Check
  no NAT gateway is left (it would keep billing):

  ```
  aws ec2 describe-nat-gateways --profile bmu-personal --region us-west-2 --filter Name=state,Values=available --query 'NatGateways[].NatGatewayId'
  ```

  Expect `[]`.

- [x] **6. Delete the settings from SSM.**

  ```
  ./serena aws settings delete --env personal-stage2
  ```

  It says how many settings it would delete and asks you to type the environment's name. Type something else first:
  `Stopped; nothing was deleted.` Run it again and type `personal-stage2`: `Done.` Then `settings show`: `none yet`.

  Finally, remove the `SETTINGS=ssm` line from the `.local.conf`, so personal-stage2 reads its files again, as before
  this section.

- [x] **7. An environment without `SETTINGS=ssm` is unchanged.**

  ```
  ./serena aws status --env personal-dev
  ```

  This folder may have no `personal-dev.local.conf`, so it may first ask whether the account is the right one, and
  whether the environment already in it is yours; answer `y` to both (it saves the account in a new
  `personal-dev.local.conf` here). Then it answers as it did before this change: no `Settings:` line and no note
  about SSM.

## 56. The deploy pipeline, proven on personal-stage2 (about a day, mostly waiting; after merging its pull request)

**What this is about.** Until now every deploy ran `./serena aws deploy` on someone's computer. Stage 2 and production
will be deployed only by the deploy pipeline (D268 to D277, DP1 to DP17): someone starts the **Deploy** workflow in
GitHub Actions; its plan job starts a build in AWS CodeBuild, in the environment's own account, which builds the images
and makes Terraform's plan; a reviewer reads the plan in AWS and approves; then the apply job starts a second build,
which applies exactly that plan. Terraform never runs in GitHub, so the plans, which show the account number and
addresses, never reach this public repository's Actions logs.

This section proves the whole of it in your personal account, on personal-stage2 (the shared root, the rehearsal's
VPC, the simulator only), before stage 2 has real data (DP13, DP14). It is done **after** the pull request is merged:
GitHub runs a workflow started by hand only once it's on `main`. The one difference from the UC Berkeley environments:
you are the only reviewer, so "prevent self-review" is off here and you approve your own runs. When it's done, it is
all deleted again (step 14).

Who does what. Three AWS identities take part, as they will in the UC Berkeley account:

- `bmu-personal`, the account's administrator (`ADMIN_PROFILE` in `personal-stage2.conf`): the settings, the
  rehearsal's VPC and the pipeline itself, as Ops will in the UC Berkeley account.
- `serena-rehearsal-deploy`, the rehearsal's deployer role with only the stage 2 policy (`AWS_PROFILE`): the admin
  steps that set secrets (`sim-secrets`, `cdn-key`), `status`, `etl`, `test` and the final `destroy`.
- `pipeline-personal-stage2-build`, the build's role, with the same policy minus secret values: every deploy.

It costs about $5 a day while the VPC exists (its NAT gateway) plus cents for the builds, so do it in one or two
sittings and finish with step 14.

**Before you start:**

- The pull request is merged, and you work in a clone (or worktree) of `main` at or after the merge: `git switch
  main && git pull`.
- Sign in: `aws sso login --profile bmu-personal`. Docker isn't needed: the images are built in CodeBuild.
- `gh` (GitHub's CLI) is signed in as you, with admin rights on the repository: `gh auth status`.
- That folder has `deploy/environments/personal-stage2.local.conf` (copy it from the folder section 55 ran in, as
  there). It must not contain `REHEARSAL_ADMIN_PROFILE` (now `ADMIN_PROFILE`, which is in the committed `.conf`); a command
  says so if it does. A Claude session never prints this file.
- The domain and its Route 53 hosted zone from section 54 still exist, and `DOMAIN_NAME` (for example
  `stage2r.<your domain>`) and `ALERT_EMAIL` are in the `.local.conf`.

**The steps:**

- [x] **1. Settings in SSM.** The builds have no `.local.conf`: they read the environment's settings from SSM. Open
  `deploy/environments/personal-stage2.local.conf` in an editor and add a line `SETTINGS=ssm`. Then:

  ```
  ./serena aws settings push --env personal-stage2
  ```

  It lists the settings with a `+` each (as in section 55, step 2) and asks; answer `y`. Expect `Done.`

- [x] **2. What Ops provides: the VPC and the deployer.**

  ```
  ./serena aws rehearsal-vpc --env personal-stage2
  ```

  Terraform's plan only creates, 21 resources: the VPC, four subnets, the internet and NAT gateways and the NAT's
  address, two route tables and their four associations, the role `rehearsal-stage2r-deployer`, and three policies
  `rehearsal-stage2r-deployer-1` to `-3` with their three attachments. Type `yes`. It saves the VPC's IDs in SSM and
  in the `.local.conf` (`Saved in SSM …`). If the deployer's profile isn't in `~/.aws/config` yet, it prints the
  section to add, as in section 54. It ends with `Next: ./serena aws pipeline --env personal-stage2 …`: this section's
  step 4, after the GitHub environments.

- [x] **3. The GitHub environments.** The pipeline's roles trust two GitHub environments, so they must exist, with their
  rules, before the roles do: GitHub would otherwise make one without rules the first time a job names it. The plan
  environment takes deployments from `main` only:

  ```
  gh api --method PUT repos/ets-berkeley-edu/cspace-media-server/environments/personal-stage2-plan --input - <<'EOF'
  {"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
  EOF
  ```

  ```
  gh api --method POST repos/ets-berkeley-edu/cspace-media-server/environments/personal-stage2-plan/deployment-branch-policies -f name=main -f type=branch
  ```

  The apply environment also takes `main` only, and needs a reviewer: you, with self-review allowed, since you're the
  only one (in the UC Berkeley environments, `prevent_self_review` is `true` and there are two reviewers):

  ```
  gh api --method PUT repos/ets-berkeley-edu/cspace-media-server/environments/personal-stage2 --input - <<EOF
  {"reviewers": [{"type": "User", "id": $(gh api user -q .id)}], "prevent_self_review": false,
   "deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
  EOF
  ```

  ```
  gh api --method POST repos/ets-berkeley-edu/cspace-media-server/environments/personal-stage2/deployment-branch-policies -f name=main -f type=branch
  ```

  Check them in the repository's Settings › Environments: `personal-stage2-plan` with "Deployment branches: 1 branch"
  (`main`), and `personal-stage2` with the same and "Required reviewers: 1".

- [x] **4. The pipeline.** As the account's administrator:

  ```
  ./serena aws pipeline --env personal-stage2
  ```

  Expect, in order:
  - `note: self-review is allowed (only for an environment with the simulator, DP13)`: its check of the GitHub
    environments passed (if one isn't set up as in step 3, it stops and says what's missing);
  - `The roles trust GitHub's tokens for repo:ets-berkeley-edu@283538/cspace-media-server@1410958489:environment:…`,
    ending `personal-stage2-plan and :personal-stage2.`: the start of the tokens' subject, read from GitHub (the
    repository uses GitHub's immutable subjects, with the owner's and the repository's IDs);
  - `GitHub's OIDC provider: this pipeline makes (or keeps) it.` (or "the account's own", if your account already has
    one from something else: then this pipeline won't make or delete it);
  - Terraform's plan, which only creates, 22 resources (21 if the account already has the OIDC provider): the OIDC
    provider (if made here), the roles `pipeline-personal-stage2-plan`,
    `-apply` and `-build` with their policies (three `pipeline-personal-stage2-build-1` to `-3`, three attachments and
    three inline policies), the CodeBuild projects `pipeline-personal-stage2-plan` and `-apply`, the log group
    `/pipeline/personal-stage2` and the bucket `pipeline-personal-stage2-plans-…` with its five settings. Nothing is
    named `serena-…`. In each `aws_iam_role.github` the trust's `…:sub` ends `:environment:personal-stage2-plan` or
    `:environment:personal-stage2`. Type `yes`;
  - `Set them now with gh, signed in as you? [y/N]`: answer `y`. It sets each environment's secret `AWS_ROLE_ARN` and
    variable `AWS_REGION` (nothing is shown).

  In Settings › Environments, each of the two now has one secret and one variable.

- [x] **5. The roles can do only what they should.** IAM's policy simulator, as the administrator. First the ARNs:

  ```
  plan_role="$(aws iam get-role --role-name pipeline-personal-stage2-plan --profile bmu-personal --query Role.Arn --output text)"
  build_role="$(aws iam get-role --role-name pipeline-personal-stage2-build --profile bmu-personal --query Role.Arn --output text)"
  plan_project="$(aws codebuild batch-get-projects --names pipeline-personal-stage2-plan --profile bmu-personal --region us-west-2 --query 'projects[0].arn' --output text)"
  apply_project="$(aws codebuild batch-get-projects --names pipeline-personal-stage2-apply --profile bmu-personal --region us-west-2 --query 'projects[0].arn' --output text)"
  ```

  The plan role may start the plan build, and not the apply build:

  ```
  aws iam simulate-principal-policy --profile bmu-personal --policy-source-arn "$plan_role" --action-names codebuild:StartBuild --resource-arns "$plan_project" "$apply_project" --query 'EvaluationResults[].ResourceSpecificResults[].[EvalResourceName,EvalResourceDecision]' --output text
  ```

  Expect the plan project `allowed` and the apply project `implicitDeny`. (The simulator evaluates `StartBuild`
  against a build's ARN, so its overall `EvalDecision` is about that, not the projects: each project's answer is in
  `ResourceSpecificResults`.) The build role can't read or set a secret's
  value, or change a setting:

  ```
  aws iam simulate-principal-policy --profile bmu-personal --policy-source-arn "$build_role" --action-names secretsmanager:GetSecretValue secretsmanager:PutSecretValue ssm:PutParameter --query 'EvaluationResults[].[EvalActionName,EvalDecision]' --output text
  ```

  Expect `explicitDeny` for all three.

- [x] **6. The first run: the image repositories and the certificate.** In GitHub: Actions › Deploy › Run workflow,
  branch `main`, environment `personal-stage2`, Run workflow (or `gh workflow run deploy.yml --repo
  ets-berkeley-edu/cspace-media-server --ref main -f environment=personal-stage2`).

  The plan job takes a few minutes. Its summary (the run's page, below the jobs) shows a table: "Image repositories
  and certificate: 5 to add, 0 to change, 0 to destroy" (two repositories, their lifecycle policies and the
  certificate) and "Serena: not planned this run", and says only they change this time. Follow the
  summary's link to the build in the AWS console: its log shows Terraform's plan for the two image repositories, their
  lifecycle policies and the certificate. The link itself has no 12-digit number in it. Sign in to the console first,
  through the personal account's SSO access portal (the `sso_start_url` of the `bmu-personal` profile's
  `sso-session` in `~/.aws/config`), with AdministratorAccess; without a console session the link opens AWS's IAM
  sign-in page instead, which isn't the way in. A reviewer needs only to read CodeBuild and the log group
  `/pipeline/personal-stage2`; in the UC Berkeley account that is the read-only permission set from Ops (DP6).

  The apply job waits: "Review deployments" on the run's page, tick `personal-stage2`, Approve and deploy. The apply
  build applies the registry; its summary says "run the deploy again for the rest".

- [x] **7. The certificate's DNS record.** Run the workflow again (as in step 6). This time the summary says the
  certificate waits for its DNS validation record, and nothing to approve. The record (CNAME, name, value) is in the
  plan build's log, from the summary's link. Add it in the hosted zone (Route 53 › Hosted zones › your domain › Create
  record: the name without the domain, type CNAME, the value). Within a few minutes the certificate is issued:

  ```
  aws acm list-certificates --profile bmu-personal --region us-west-2 --query 'CertificateSummaryList[].[DomainName,Status]' --output text
  ```

  Expect your `DOMAIN_NAME` and `ISSUED`.

  If the hosted zone still has the validation record of an earlier certificate for the same name (section 54's, if its
  clean-up left the CNAME), ACM gives the new certificate the same record, and it is issued within a minute or two of
  step 6. Then this run already goes on to the deploy: its summary shows "Serena: N to add" and the apply job waits for
  approval, as in step 8. Carry on from step 8.

- [x] **8. The deploy.** Run the workflow again. The plan build now also builds the two images (about 10 minutes), and
  the summary shows "Serena: N to add, 0 to change, 0 to destroy". In the build's log, read the plan as a reviewer
  would: the load balancer `serena-stage2r`, the tables, the buckets, the services, two gateway endpoints and so on.
  Approve. The apply build takes about 20 minutes (CloudFront). As soon as the load balancer `serena-stage2r` exists (a
  few minutes in; EC2 › Load balancers), add `stage2r` in the hosted zone: an alias A record to it (section 54, step 4).
  The apply's summary says "Applied."; its log ends with the address, `DNS: <DOMAIN_NAME> must point at the load
  balancer …`, and "Next:" lines for `cdn-key` and `sim-secrets`. Don't go on without the alias record: the fake ETL
  calls Serena by that name from inside the VPC, and step 10's refresh fails with `Name or service not known` without
  it. If it was added late, a resolver may keep "no such name" for up to 15 minutes (section 54, step 4).

- [x] **9. What only an admin does: the simulator's secrets.** The build can't set a secret, so as the deployer:

  ```
  ./serena aws sim-secrets --env personal-stage2
  ```

  Expect `Done: …`. Then:

  ```
  ./serena aws status --env personal-stage2
  ```

  Expect `Settings: SSM, /serena-stage2r/settings/`, `Deployed by: its pipeline …`, the web, worker and fakecspace
  services running, `Image delivery: off (no signing key yet …)`, and every museum secret `set`.

- [x] **10. The first CloudFront signing key, in three steps.** First `cdn-key` makes it and stops:

  ```
  ./serena aws cdn-key --env personal-stage2
  ```

  Expect `Making the CloudFront signing key serena-stage2r-…` and `Next: run the deploy pipeline …`; no Terraform plan.
  Run the workflow again: the plan has "3 to add, 3 to change, 1 to destroy": the public key, the key group and a new
  web task definition with the app's delivery settings (a task definition can't be changed in place, so the old one is
  the one destroyed), the distribution's cache behaviors and the web service; `delivery` goes from `false` to `true`.
  Approve. While the key isn't finished, a file is answered with the unavailable image. Run a
  refresh and pick a file:

  ```
  ./serena aws etl pahma --env personal-stage2
  ./serena aws list pahma --env personal-stage2 --limit 1
  ```

  ```
  curl -sS -o /dev/null --max-time 15 -w '%{http_code} %{redirect_url}\n' <the address list printed>
  ```

  Expect `302` to `https://<…>.cloudfront.net/pahma/unavailable.svg`. Run this and step 11 from the address in
  `ADMIN_CIDRS` (off the campus network and the VPN): from any other, the load balancer drops the connection, and
  `curl` waits until `--max-time` with `000`. Then finish the key:

  ```
  ./serena aws cdn-key --env personal-stage2
  ```

  Expect `Serena signs the museums' files with serena-stage2r-… within 5 minutes.` Within 5 minutes (often at once)
  the same `curl` gives `302` to a CloudFront address with `Expires=`, `Signature=` and `Key-Pair-Id=` in it, and with
  `-L` added it gives `200` and an image type: CloudFront accepts the signature.

- [x] **11. The environment works.** As in section 54, steps 5 and 6: `./serena aws confirm-alerts --env
  personal-stage2` (paste the link from AWS's email), then `./serena aws test --env personal-stage2`. No deploy from
  this computer saved the environment's address, so the first run says `Saved https://… in
  deploy/environments/personal-stage2.url, from the state its pipeline applied.` Every test passes but T108, which
  skips; T91 accepts the pipeline's image tag (the commit's first 12 characters).

- [x] **12. Nothing to deploy, and nothing public.** Run the workflow once more. The summary says "No changes: the
  environment matches this commit", and the apply job is skipped (nothing to approve). Then check that no run's log has
  the account number or the plan's text. The run IDs are in `gh run list --repo ets-berkeley-edu/cspace-media-server
  --workflow deploy.yml`; for each run of this section:

  ```
  gh run view <run ID> --repo ets-berkeley-edu/cspace-media-server --log | grep -c -e "$(aws sts get-caller-identity --profile bmu-personal --query Account --output text)" -e 'will be created' -e 'arn:aws:'
  ```

  Expect `0` each time.

- [x] **13. Only main, and the laptop is break-glass.** A run from another branch doesn't reach AWS:

  ```
  gh workflow run deploy.yml --repo ets-berkeley-edu/cspace-media-server --ref feature/pipeline -f environment=personal-stage2
  ```

  (any branch that has `deploy.yml`). On its page both jobs are skipped. And from this computer, now that the pipeline
  deploys personal-stage2:

  ```
  ./serena aws pause --env personal-stage2
  ```

  Expect `'personal-stage2' has a deploy pipeline (pipeline-personal-stage2-…): it deploys it (DP13).` and `Type 'break
  glass' to go ahead:`; type `no`: `Stopped; nothing was deployed.`

- [x] **14. Clean up, in this order.** Delete the `stage2r` alias record and the certificate's CNAME in the hosted zone.
  Then the environment, as the deployer (deleting is part of what the policy must allow):

  ```
  ./serena aws destroy --env personal-stage2
  ```

  Type `personal-stage2` when asked (about 15 to 20 minutes). Then the pipeline, as the administrator:

  ```
  ./serena aws pipeline --env personal-stage2 destroy
  ```

  Terraform's plan only destroys; type `yes`. Then the VPC and the settings:

  ```
  ./serena aws rehearsal-vpc --env personal-stage2 destroy
  ./serena aws settings delete --env personal-stage2
  ```

  Remove the `SETTINGS=ssm` line from the `.local.conf`. Delete the two GitHub environments (their secrets go with
  them):

  ```
  gh api --method DELETE repos/ets-berkeley-edu/cspace-media-server/environments/personal-stage2-plan
  gh api --method DELETE repos/ets-berkeley-edu/cspace-media-server/environments/personal-stage2
  ```

  Check nothing is left: no NAT gateway, and no GitHub OIDC provider if step 4 made it:

  ```
  aws ec2 describe-nat-gateways --profile bmu-personal --region us-west-2 --filter Name=state,Values=available --query 'NatGateways[].NatGatewayId'
  aws iam list-open-id-connect-providers --profile bmu-personal --query 'OpenIDConnectProviderList[].Arn'
  ```

  Expect `[]` for the first, and no `token.actions.githubusercontent.com` in the second if step 4 made the provider. If
  step 4 said "the account's own", the provider was there before and stays (`pipeline destroy` plans 21 to destroy,
  not 22). The hosted zone, the domain and the state bucket stay.

- [x] **15. The findings.** Each `AccessDenied` in a build's log, and anything else that didn't go as written, is fixed
  in a follow-up pull request (the policy in `deploy/iam/serena-deployer-policy.json`, as in section 54, step 10), and
  the step is repeated. None left: the pipeline is ready for stage 2.

## 57. An ETL server's own role reads its token, on personal-stage2 (about half a day, mostly waiting; after merging its pull request)

**What this is about.** Today a museum's ETL token reaches the ETL by hand: `./serena aws etl-token <museum>` shows it
once and a person copies it into a token file on the ETL server (Jira CSW-1027). Where the ETL server has an IAM role,
it can instead read the token itself from Serena's Secrets Manager on each run, so no one sees or copies it and a
rotation needs nothing on the ETL server (D275, DP15). The setting `ETL_READER_ROLE_ARNS` names each museum's ETL
server's role, and a deploy gives that role exactly two permissions, both granted on Serena's side:

- the museum's `etl-tokens` secret gets a resource policy allowing the role `secretsmanager:GetSecretValue`, and
  nothing else;
- the KMS key's policy gets a statement allowing the role `kms:Decrypt`, only through Secrets Manager
  (`kms:ViaService`) and only for that secret (`kms:EncryptionContext:SecretARN`).

This section proves those two policies in one account, on personal-stage2, with a stand-in for the ETL server's role
that `rehearsal-vpc` now makes: `rehearsal-stage2r-etl-reader`. It has **no policy of its own**, so whatever it can
read, Serena's two policies granted. That is all Serena provides across accounts too (the ETL server's account adds
its role's own policy), but crossing accounts is proven only on stage 2, once Ops says which account the ETL server is
in: there's no second personal account for it.

**Why not through the pipeline.** The pipeline's build role and the rehearsal's deployer get the same managed policies
(`deploy/terraform/modules/deployer_policy`), and with `SETTINGS=ssm` a deploy from this computer reads the same
settings from SSM as a build. So a deploy as the deployer tries the new permissions (`PutResourcePolicy`,
`DeleteResourcePolicy`, `PutKeyPolicy`) exactly as a build would, without making the pipeline and its GitHub
environments again (section 56). The pipeline itself changes in nothing here.

Three AWS identities take part:

- `bmu-personal`, the account's administrator (`ADMIN_PROFILE`): the settings and the rehearsal's VPC and roles.
- `serena-rehearsal-deploy`, the deployer, with only the stage 2 policy (`AWS_PROFILE`): the deploys and `status`.
- `rehearsal-stage2r-etl-reader`, the stand-in for the ETL server's role, assumed from `bmu-personal`.

It costs about $5 a day while the VPC exists (its NAT gateway), so do it in one sitting and finish with step 13.

**Before you start:**

- Run every command from a clone of `main`, in one terminal window: some steps set shell variables that later steps
  use. Docker is running (the deploy builds the images here).
- Sign in: `aws sso login --profile bmu-personal`.
- If this folder has no `deploy/environments/personal-stage2.local.conf`, copy it from the folder section 56 ran in,
  for example `cp <that folder>/deploy/environments/personal-stage2.local.conf deploy/environments/`. A Claude
  session never prints it. It must have `DOMAIN_NAME` (`stage2r.<your domain>`) and `ALERT_EMAIL`, and the line
  `SETTINGS=ssm`; add that line if it isn't there.
- The domain and its Route 53 hosted zone from section 54 still exist.
- No token appears anywhere below: every read of the secret prints only its name.
- Don't pipe a command that asks a question (`settings push`, `deploy`, `destroy`, `rehearsal-vpc`), for example
  through `sed` to mask the account number: the question doesn't show, and the command seems to hang while it waits
  for an answer.

**The steps:**

- [x] **1. Settings in SSM.** As in section 56, step 1:

  ```
  ./serena aws settings push --env personal-stage2
  ```

  It lists the settings with a `+` each and asks; answer `y`. Expect `Done.` (If SSM still has them from before, it
  says `SSM already has these settings …`.)

- [x] **2. What Ops provides, and the stand-in.**

  ```
  ./serena aws rehearsal-vpc --env personal-stage2
  ```

  Terraform's plan only creates, 22 resources: section 56's 21 (the VPC, four subnets, the internet and NAT gateways and
  the NAT's address, two route tables and their four associations, the deployer role and its three policies and
  attachments) and the role `rehearsal-stage2r-etl-reader`, with no policy attached. Type `yes`. It saves the VPC's
  IDs in SSM and the `.local.conf`, then prints `The stand-in for an ETL server's role (checklist section 57) is
  arn:aws:iam::<account>:role/rehearsal-stage2r-etl-reader` and a profile section:

  ```
  [profile rehearsal-stage2r-etl-reader]
  role_arn = arn:aws:iam::<account>:role/rehearsal-stage2r-etl-reader
  source_profile = bmu-personal
  region = us-west-2
  ```

  Add it to `~/.aws/config` (and the deployer's, if it printed that too). Check the stand-in:

  ```
  aws sts get-caller-identity --profile rehearsal-stage2r-etl-reader --query Arn --output text
  aws iam list-attached-role-policies --role-name rehearsal-stage2r-etl-reader --profile bmu-personal
  aws iam list-role-policies --role-name rehearsal-stage2r-etl-reader --profile bmu-personal
  ```

  Expect an ARN with `assumed-role/rehearsal-stage2r-etl-reader/`, then `"AttachedPolicies": []` and
  `"PolicyNames": []`: the stand-in has no permissions of its own.

- [x] **3. Name the stand-in as pahma's ETL server's role.** Keep its ARN in a shell variable for later steps, and put
  it in the settings:

  ```
  ROLE=$(aws iam get-role --role-name rehearsal-stage2r-etl-reader --profile bmu-personal --query Role.Arn --output text)
  ```

  It's the ARN `rehearsal-vpc` printed. Add the setting to the `.local.conf`, and check it's there once:

  ```
  echo "ETL_READER_ROLE_ARNS=\"pahma=$ROLE\"" >> deploy/environments/personal-stage2.local.conf
  grep -c '^ETL_READER_ROLE_ARNS="pahma=arn:aws:iam::' deploy/environments/personal-stage2.local.conf
  ```

  Expect `1`. Then:

  ```
  ./serena aws settings push --env personal-stage2
  ```

  Expect one change, `+ ETL_READER_ROLE_ARNS=pahma=arn:aws:iam::<account>:role/rehearsal-stage2r-etl-reader`; answer
  `y`.

- [x] **4. The certificate.** As the deployer:

  ```
  ./serena aws deploy --env personal-stage2
  ```

  As in section 54, step 3: the image repositories and the certificate, then its DNS record and "Run ./serena aws deploy
  again". If the CNAME from an earlier certificate is still in the hosted zone, ACM issues the new one at once;
  otherwise add the record. Note any `AccessDenied`.

- [x] **5. The deploy.** Again:

  ```
  ./serena aws deploy --env personal-stage2
  ```

  Terraform's plan only creates (about 97 resources: section 56's 96 and one more). Before typing `yes`, find in it
  `module.core.aws_secretsmanager_secret_policy.etl_reader["pahma"]`, with `block_public_policy = true` and a policy
  whose one statement is `EtlServerReadsItsToken`: `Allow`, the principal `<the stand-in's ARN>`, the action
  `secretsmanager:GetSecretValue`, the resource `*` (in a secret's policy, `*` means that secret). The key's policy
  (`module.core.aws_kms_key_policy.main`) shows as `(known after apply)`: it names the token secret's ARN, which
  doesn't exist yet. Step 6 reads it once applied.

  Type `yes`. The first time, it then plans once more for the first CloudFront signing key ("3 to add, 3 to change, 1
  to destroy", as in section 56, step 10); type `yes` again.

  As soon as the load balancer `serena-stage2r` exists (a few minutes into the apply; EC2 › Load balancers), point
  `stage2r` at it, from a second terminal window in the same folder. `UPSERT` makes the alias A record, or replaces one
  left from an earlier rehearsal that points at a load balancer that's gone (then `/health` answers `000`):

  ```
  D=$(sed -n 's/^DOMAIN_NAME=//p' deploy/environments/personal-stage2.local.conf | tr -d '"')
  Z=$(aws route53 list-hosted-zones-by-name --dns-name "${D#*.}" --max-items 1 --profile bmu-personal --query 'HostedZones[0].Id' --output text)
  read -r LB LBZ <<< "$(aws elbv2 describe-load-balancers --names serena-stage2r --profile bmu-personal --region us-west-2 --query 'LoadBalancers[0].[DNSName,CanonicalHostedZoneId]' --output text)"
  aws route53 change-resource-record-sets --hosted-zone-id "$Z" --profile bmu-personal --query ChangeInfo.Status --output text --change-batch "{\"Changes\":[{\"Action\":\"UPSERT\",\"ResourceRecordSet\":{\"Name\":\"$D\",\"Type\":\"A\",\"AliasTarget\":{\"HostedZoneId\":\"$LBZ\",\"DNSName\":\"dualstack.$LB\",\"EvaluateTargetHealth\":false}}}]}"
  ```

  Expect `PENDING`. Expect the deploy to finish with no `AccessDenied` (the deployer was allowed to set the secret's
  policy and the key's) and `/health` answering. If the record came after the health check, the deploy notes that
  `/health` answers `000`; once the record is there, `curl -s -o /dev/null -w '%{http_code}\n' "https://$D/health"`
  prints `200` (section 54, step 4, if your resolver still remembers "no such name").

- [x] **6. What status says.**

  ```
  ./serena aws status --env personal-stage2
  ```

  Under `Museums:` › `pahma`, after the `ETL token: set …` line:

  ```
      ETL server's role: arn:aws:iam::<account>:role/rehearsal-stage2r-etl-reader reads the token itself
        its own policy: secretsmanager:GetSecretValue on arn:aws:secretsmanager:us-west-2:<account>:secret:serena-stage2r/pahma/etl-tokens-<6 characters>,
        kms:Decrypt on arn:aws:kms:us-west-2:<account>:key/<key ID>
  ```

  Those two ARNs are what an ETL server's role in another account needs in its own policy (`deploy/README.md`, The ETL
  reads its token with its own role). Then `./serena aws plan --env personal-stage2`: `No changes.`

  The two policies as AWS has them, as the administrator:

  ```
  aws secretsmanager get-resource-policy --secret-id serena-stage2r/pahma/etl-tokens --profile bmu-personal --region us-west-2 --query ResourcePolicy --output text | python3 -m json.tool
  KEY=$(aws kms describe-key --key-id alias/serena-stage2r --profile bmu-personal --region us-west-2 --query KeyMetadata.KeyId --output text)
  aws kms get-key-policy --key-id "$KEY" --policy-name default --profile bmu-personal --region us-west-2 --query Policy --output text | python3 -m json.tool
  ```

  The secret's: one statement, `EtlServerReadsItsToken`, as in step 5. The key's: the usual four statements
  (`AccountPoliciesControlUse`, `CloudWatchLogsForSerenasLogGroups`, `CloudFrontDecryptsForThisDistribution`,
  `CloudWatchAlarmsPublishToTheAlertTopic`) and a fifth, `EtlServerDecryptsItsTokenPahma`: `kms:Decrypt` for the
  stand-in's ARN, with `"StringEquals"` on `kms:ViaService` (`secretsmanager.us-west-2.amazonaws.com`) and on
  `kms:EncryptionContext:SecretARN` (the token secret's ARN, as `status` printed it).

- [x] **7. The stand-in reads pahma's token.** The read of the secret's value, printing only the secret's name:

  ```
  aws secretsmanager get-secret-value --secret-id serena-stage2r/pahma/etl-tokens --profile rehearsal-stage2r-etl-reader --query Name --output text
  ```

  Expect `serena-stage2r/pahma/etl-tokens`. This is the proof: a role with no permissions of its own read the token,
  and decrypted it with Serena's key, through the secret's policy and the key's policy alone.

- [x] **8. And nothing else.** Each of these, as the stand-in, ends with `An error occurred (AccessDeniedException)`:

  ```
  aws secretsmanager get-secret-value --secret-id serena-stage2r/pahma/cspace --profile rehearsal-stage2r-etl-reader --query Name --output text
  aws secretsmanager describe-secret --secret-id serena-stage2r/pahma/etl-tokens --profile rehearsal-stage2r-etl-reader --query Name --output text
  aws secretsmanager list-secret-version-ids --secret-id serena-stage2r/pahma/etl-tokens --profile rehearsal-stage2r-etl-reader --query Name --output text
  aws secretsmanager get-resource-policy --secret-id serena-stage2r/pahma/etl-tokens --profile rehearsal-stage2r-etl-reader --query Name --output text
  ```

  That is: not another secret (here the CollectionSpace account; with one simulator museum there's no other museum's
  token to try), and not even the token secret's description, versions or policy.

- [x] **9. The key only through Secrets Manager.** The key's statement lets the stand-in decrypt only when Secrets
  Manager asks on its behalf. To try a direct decrypt, the administrator encrypts a word with the key and the token
  secret's encryption context, as Secrets Manager does, and the stand-in tries to decrypt it itself:

  ```
  ARN=$(aws secretsmanager describe-secret --secret-id serena-stage2r/pahma/etl-tokens --profile bmu-personal --region us-west-2 --query ARN --output text)
  D=$(mktemp -d)
  printf proof > "$D/word"
  aws kms encrypt --key-id alias/serena-stage2r --plaintext "fileb://$D/word" --encryption-context "SecretARN=$ARN" --profile bmu-personal --region us-west-2 --query CiphertextBlob --output text | base64 -d > "$D/cipher"
  aws kms decrypt --ciphertext-blob "fileb://$D/cipher" --encryption-context "SecretARN=$ARN" --profile rehearsal-stage2r-etl-reader --query Plaintext --output text
  ```

  The last command ends with `An error occurred (AccessDeniedException)`: the right key and the right secret's
  context, but not through Secrets Manager. The same decrypt as the administrator shows the ciphertext itself is good:

  ```
  aws kms decrypt --ciphertext-blob "fileb://$D/cipher" --encryption-context "SecretARN=$ARN" --profile bmu-personal --region us-west-2 --query Plaintext --output text
  rm -r "$D"
  ```

  Expect `cHJvb2Y=` (`proof`, in base64).

- [x] **10. The deployer can't widen it.** The deployer may set the resource policy of an ETL token secret only, and
  only with Secrets Manager's check that it isn't public. Two tries, each with a harmless policy (the stand-in's own);
  each ends with `An error occurred (AccessDeniedException)`:

  ```
  P="{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Principal\":{\"AWS\":\"$ROLE\"},\"Action\":\"secretsmanager:GetSecretValue\",\"Resource\":\"*\"}]}"
  aws secretsmanager put-resource-policy --secret-id serena-stage2r/pahma/etl-tokens --resource-policy "$P" --no-block-public-policy --profile serena-rehearsal-deploy --region us-west-2
  aws secretsmanager put-resource-policy --secret-id serena-stage2r/pahma/cspace --resource-policy "$P" --block-public-policy --profile serena-rehearsal-deploy --region us-west-2
  ```

  The first is the token secret without the check; the second is the CollectionSpace account's secret, with it. If
  either succeeds instead, stop: it's a finding (step 14). Undo the second with `aws secretsmanager
  delete-resource-policy --secret-id serena-stage2r/pahma/cspace --profile bmu-personal` (the first only wrote the
  policy the deploy had set).

- [x] **11. A rotation, with nothing shown.**

  ```
  ./serena aws etl-token pahma --env personal-stage2
  ```

  Expect no token, and `pahma's new ETL token is stored in serena-stage2r/pahma/etl-tokens, and not shown: pahma's ETL
  server reads it itself, with the role arn:aws:iam::<account>:role/rehearsal-stage2r-etl-reader
  (ETL_READER_ROLE_ARNS).`, then how its previous token keeps working and how to check the ETL uses the new one. Step
  7's command again: `serena-stage2r/pahma/etl-tokens` (the stand-in reads the new version too). Wait 5 minutes for
  Serena to read the new token, then

  ```
  ./serena aws etl pahma --env personal-stage2
  ```

  ends with the refresh's result, as in section 54, step 6 (the fake ETL reads the token with its own role, which this
  pull request doesn't change). Then the fallback, for a token file:

  ```
  ./serena aws etl-token pahma --env personal-stage2 --show
  ```

  Expect `Note: pahma's ETL server can read its token itself, with the role …; this one is for a token file.` and the
  token, shown once (synthetic: the simulator's environment). `./serena aws etl-token pahma --env personal-stage2
  --shw` stops with `./serena aws etl-token MUSEUM [--show]`.

- [x] **12. Removing the role takes the read away.** Delete the `ETL_READER_ROLE_ARNS` line from the `.local.conf`,
  and push the settings:

  ```
  sed -i '' '/^ETL_READER_ROLE_ARNS=/d' deploy/environments/personal-stage2.local.conf
  ./serena aws settings push --env personal-stage2
  ```

  Expect `- ETL_READER_ROLE_ARNS (was pahma=…)`; answer `y`. `./serena aws status --env personal-stage2` now says,
  under pahma, `ETL server's role: arn:… no longer in the settings (deploy to remove it)`. Then:

  ```
  ./serena aws deploy --env personal-stage2
  ```

  The plan has, among anything else this deploy changes, `aws_secretsmanager_secret_policy.etl_reader["pahma"]`
  destroyed and `aws_kms_key_policy.main` updated in place, its `EtlServerDecryptsItsTokenPahma` statement removed (on
  November 3, 2026, after rebuilding the images: "4 to add, 4 to change, 5 to destroy"). Search the plan for
  `etl_reader` and `EtlServer` rather than a whole line. Type `yes`; no `AccessDenied` (the deployer removed the
  secret's policy). Step 6's `get-key-policy` now shows the four usual statements only, and the secret has no policy:

  ```
  aws secretsmanager get-resource-policy --secret-id serena-stage2r/pahma/etl-tokens --profile bmu-personal --region us-west-2 --query ResourcePolicy --output text
  ```

  prints `None`. Then step 7's command again ends with
  `AccessDeniedException`, and `status` has no `ETL server's role` line under pahma. `./serena aws etl-token pahma
  --env personal-stage2` shows the token again, as for any museum without a role.

- [x] **13. Clean up.** Delete the `stage2r` alias record in the hosted zone, as the record is (Route 53 deletes a
  record only when given all of it):

  ```
  D=$(sed -n 's/^DOMAIN_NAME=//p' deploy/environments/personal-stage2.local.conf | tr -d '"')
  Z=$(aws route53 list-hosted-zones-by-name --dns-name "${D#*.}" --max-items 1 --profile bmu-personal --query 'HostedZones[0].Id' --output text)
  REC=$(aws route53 list-resource-record-sets --hosted-zone-id "$Z" --profile bmu-personal --query "ResourceRecordSets[?Name=='$D.' && Type=='A'] | [0]" --output json)
  aws route53 change-resource-record-sets --hosted-zone-id "$Z" --profile bmu-personal --query ChangeInfo.Status --output text --change-batch "{\"Changes\":[{\"Action\":\"DELETE\",\"ResourceRecordSet\":$REC}]}"
  ```

  Expect `PENDING`. The certificate's CNAME stays: the next rehearsal's certificate reuses it. As the deployer:

  ```
  ./serena aws destroy --env personal-stage2
  ```

  Type `personal-stage2`; no `AccessDenied`. Then the VPC, the roles and the settings, as the administrator:

  ```
  ./serena aws rehearsal-vpc --env personal-stage2 destroy
  ./serena aws settings delete --env personal-stage2
  ```

  Terraform's plan destroys 22, the stand-in among them. Remove the `SETTINGS=ssm` line from the `.local.conf`:

  ```
  sed -i '' '/^SETTINGS=/d' deploy/environments/personal-stage2.local.conf
  ```

  and, in an editor, the `[profile rehearsal-stage2r-etl-reader]` section from `~/.aws/config` (keep
  `serena-rehearsal-deploy`: the next rehearsal reuses it). Check nothing is left that bills, and that the stand-in is
  gone:

  ```
  aws ec2 describe-nat-gateways --profile bmu-personal --region us-west-2 --filter Name=state,Values=available --query 'NatGateways[].NatGatewayId'
  aws elbv2 describe-load-balancers --profile bmu-personal --region us-west-2 --query "LoadBalancers[?LoadBalancerName=='serena-stage2r'].LoadBalancerName"
  aws iam get-role --role-name rehearsal-stage2r-etl-reader --profile bmu-personal --query Role.RoleName --output text 2>&1 | grep -oE '\(NoSuchEntity\)|^rehearsal-stage2r-etl-reader$'
  ```

  Expect `[]`, `[]` and `(NoSuchEntity)`. The hosted zone, the domain and the state bucket stay.

- [x] **14. The findings.** Each `AccessDenied` the deployer met (steps 4, 5, 12 and 13), and anything else that
  didn't go as written, is fixed in a follow-up pull request (the policy in `deploy/iam/serena-deployer-policy.json`,
  as in section 54, step 10), and the step is repeated. None left: the pull request can merge, and stage 2 proves the
  read across accounts once Ops says where the ETL server is.

## 58. The pipeline command keeps its own OIDC provider, on ucb-stage2 (10 minutes, with an Ops administrator; before merging the pull request that fixes it)

What it checks: `./serena aws pipeline` run again on an environment whose pipeline made GitHub's OIDC provider keeps
it. On November 5, 2026 it took that provider for the account's own and planned to destroy it ("Plan: 0 to add, 0 to
change, 1 to destroy"): `terraform state list | grep -q` failed under `pipefail` when grep stopped at its first match
(SIGPIPE). Nothing is applied here.

Since December 1, 2026 Ops owns the provider, outside both apps' Terraform, and `ucb-stage2`'s pipeline state no longer
holds it: a run now says "the account's own" and plans no change to it. This section is kept as a record.

- [x] **1. Run it from the pull request's branch,** as the account's administrator (`ADMIN_PROFILE`), in a clone of
  this repository: `git switch <the branch> && ./serena aws pipeline --env ucb-stage2`. Type the account's number when
  asked. Expect `GitHub's OIDC provider: this pipeline makes (or keeps) it.`, not "the account's own".
- [x] **2. The plan:** `No changes. Your infrastructure matches the configuration.` If it plans to destroy
  `aws_iam_openid_connect_provider.github`, answer `no` and stop. Decline setting the GitHub environments' secrets
  (they're set).

## 59. Self-review on ucb-stage2 (15 minutes; after merging the pull request that allows it; done December 1, 2026)

**Audit of December 7, 2026.** GitHub's `ucb-stage2` environment has Prevent self-review off, with required reviewers,
and every ucb-stage2 deploy since November 5, 2026 was started and approved by the same account (steps 1 and 2). An Ops
administrator ran `./serena aws pipeline --env ucb-stage2` on December 1 (section 74, step 5), which refuses an
environment that allows self-review unless `ALLOW_SELF_REVIEW` is set (step 3). No one recorded the note it prints.

What it checks: D308, decided November 5, 2026. QA and dev environments may let whoever starts a deploy approve it;
production never. `ucb-stage2.conf` says `ALLOW_SELF_REVIEW=true` (only the committed file may: `./serena aws` stops
if a `.local.conf` sets it).

- [x] **1. The GitHub setting.** The repository's Settings › Environments › `ucb-stage2` › Deployment protection
  rules: uncheck **Prevent self-review**, keep **Required reviewers** (you among them), and click **Save protection
  rules**. Leave `ucb-stage2-plan` as it is.
- [x] **2. A deploy you approve yourself.** Actions › Deploy › Run workflow, from `main`, with `ucb-stage2`. Once the
  plan job is done, read the plan in the AWS console, then Review deployments › `ucb-stage2` › Approve and deploy:
  GitHub accepts your approval, and the apply job runs.
- [x] **3. The pipeline command accepts it** (the next time an Ops administrator runs `./serena aws pipeline --env
  ucb-stage2`): expect `note: self-review is allowed (ALLOW_SELF_REVIEW=true in …; D308: QA and dev only)` and no
  "needs: Prevent self-review".

## 60. Manual refresh's dry run in AWS, on ucb-stage2 (10 minutes; after the Deploy that brings the fix; steps 1 and 2 done November 6, 2026)

**Audit of December 7, 2026.** The team's notes of November 5, 2026: "Section 60: steps 1 and 2 done; 3 (dry run of a
previous list) and 4 not done."

What it checks: the web task's role may read the stored ETL lists (`servable-list/*` in the museum's bucket). A dry
run compares the chosen ETL list with the last updated refresh's list, which it reads from there; without
`s3:GetObject` it ended in a 500 ("Serena gave an unexpected answer.") and, in `./serena aws logs web --env
ucb-stage2`, `ClientError: An error occurred (403) when calling the HeadObject operation: Forbidden`. The local stack
couldn't show it: moto doesn't enforce IAM. `tests/test_deploy.py` now checks the grant.

- [x] **1. The plan.** Actions › Deploy › Run workflow, from `main`, with `ucb-stage2`. GitHub shows only the plan's
  counts (D270); the plan itself is in the plan build's log in the AWS console: follow the link in the plan job's
  summary, signed in to the account as RTL-Developer (the deployer role can't read `/pipeline/ucb-stage2`). Expect
  `module.core.aws_iam_role_policy.web` updated in place, with `s3:GetObject` added and the `sid` changing from
  `ServableListUploads` to `ServableLists`; and, as on every run with a new commit, the web and worker task
  definitions replaced for the new image tag and their services updated in place. Nothing else changed or destroyed.
  Approve and deploy.
- [x] **2. A dry run of an upload.** In the admin app, signed in to PAHMA: Manual refresh › Upload one, choose an ETL
  list file and its refresh date, then **Check the ETL list**. Expect the dry run's result (passed, failed only on
  the delta threshold, or the problems it found), not "Serena gave an unexpected answer. (500)".
- [ ] **3. A dry run of a previous list.** Manual refresh › Choose from previous, pick a list, **Check the ETL list**.
  Expect its result, not a 500.
- [ ] **4. The log.** `cd /Users/remillet/dev/src/rtl/cspace-media-server && ./serena aws logs web --env ucb-stage2
  2>&1 | grep -iE "HeadObject|Forbidden"` (Ctrl+C after 10 seconds): expect nothing from after the Deploy.

## 61. A large ETL list's update, locally and on ucb-stage2 (about an hour, mostly waiting; locally before merging, ucb-stage2 after the Deploy that brings the fix; steps 2 to 4 done on ucb-stage2, November 6, 2026)

**Audit of December 7, 2026.** Pull request 199 was applied on ucb-stage2 on November 6, 2026, which has applied PAHMA
QA's list of about 969,000 rows every night since. No one recorded the progress line or the counts. Step 1 (local) has
no record. Step 5 is still open in the team's note on the worker's memory.

What it checks: an update of a large ETL list stays within the worker's memory and shows its progress. Before the fix,
PAHMA QA's first load (969,351 rows) ran the 1 GiB worker out of memory (exit code 137) within a minute, again each
time another worker claimed the stale step, and the refresh stayed "Applying the ETL list" with nothing written.

- [ ] **1. Locally.** `./serena down`, `./serena up` (moto forgets everything, so this is PAHMA's first load and the
  delta threshold doesn't apply; if the check still fails on it, override it on the refresh's page), then
  `./serena etl pahma --rows 300000`. In the admin app, PAHMA › Past refreshes › the new refresh: within a minute of
  "Applying the ETL list", the line under the state says "Applying since …: N of about 300,000 rows applied.", and N
  grows as the page reloads by itself. It ends Updated, with the counts written and unchanged. `docker stats --no-stream` while it applies:
  the worker's memory stays well under 1 GiB.
- [x] **2. Deploy.** Actions › Deploy › Run workflow, from `main`, with `ucb-stage2`. Expect the web and worker task
  definitions replaced for the new image tag, nothing else. Approve and deploy.
- [x] **3. The worker back.** It was scaled to 0 while PAHMA's refresh `pahma-2026-11-05-6` was stuck applying:
  `aws ecs update-service --cluster serena-stage2 --service worker --desired-count 1 --profile serena-stage2-deploy
  --region us-west-2`. Within 5 minutes the worker claims the refresh again (its heartbeat is stale).
- [x] **4. The progress.** The refresh's page shows "… rows applied" growing; expect it to take 20 minutes or more
  (one museum's writes are limited to about 1,000 a second). It ends Updated: written 969,351 (or the list's rows),
  unchanged 0, and the worker-down alarm clears.
- [ ] **5. No restarts.** `aws ecs list-tasks --cluster serena-stage2 --service-name worker --desired-status STOPPED
  --profile serena-stage2-deploy --region us-west-2`: no worker stopped since step 3. In CloudWatch, the worker
  service's MemoryUtilization stays under 50%.

## 62. PAHMA's Approved for web in Media look up, on ucb-stage2 (5 minutes; after the Deploy that brings the fix; step 1 done November 7, 2026)

**Audit of December 7, 2026.** Pull request 203 was applied on ucb-stage2 on November 7, 2026. Steps 2 to 4 have no
record.

What it checks: Media look up shows PAHMA's "Approved for web" from CollectionSpace. Before the fix, Serena asked for
the XML element `approvedforweb` (the ETL's Postgres column name). CollectionSpace names the element `approvedForWeb`,
so nothing matched and the "CollectionSpace now" column said "Approved for web: (empty)" for every record. It was
only a display problem: what Serena serves comes from the ETL's list, never from this field.

- [x] **1. Deploy.** Actions › Deploy › Run workflow, from `main`, with `ucb-stage2`. Expect the web and worker task
  definitions replaced for the new image tag, nothing else. Approve and deploy.
- [ ] **2. Ticked.** In the admin app, signed in to PAHMA: Media look up for record SERENA-TEST-020's Media CSID
  (`<020 media>`, from section 63's CSV: Media look up doesn't search by identification number). In the "CollectionSpace
  now" column, expect **Approved for web: Yes**, matching the ticked "Approved for public?" box on the Media record in
  PAHMA QA.
- [ ] **3. Unticked.** In PAHMA QA, untick "Approved for public?" on that Media record and save. Look it up again in
  Serena: expect **Approved for web: No**. Serena's own answer (whether it serves the file) doesn't change: that
  waits for the next ETL list.
- [ ] **4. Put it back.** Tick "Approved for public?" again in PAHMA QA and save, so the next ETL run lists the record
  as before. Look it up once more: **Yes**.

## 63. PAHMA QA's synthetic test records, on ucb-stage2 (about two days: 2 hours of checks around two nightly ETL runs; once SERENA-TEST-001 to -060 are in PAHMA QA; steps 1 to 24 done November 7, 2026, but for 9, 13 and 17; steps 26 to 31 done by hand December 8, 2026, but for 27, done by T150 on ucb-qa December 9)

**Audit of December 7, 2026.** Serenade's two runs on ucb-stage2 on November 7, 2026 (pull request 207 and the team's
notes). The first: 20 passed, 2 failed (T112 on record 037, a fault in the test data, issue 206; T115, whose outcome was
then pinned) and 3 skipped until the ETL ran. The second: all passed, with T123 to T130 skipped as already done. Step 9
changed with MON-60 (045 is now served) and hasn't run since. No one recorded step 13's alarm email or step 17's look at
the log. The records' files were uploaded again on December 7, with new Blob CSIDs, so a rerun after the next ETL run is
due.

What it checks: Serena serving and refusing real CollectionSpace files, chosen to cover what PAHMA's ETL lists and
each reason in Requests Serena doesn't serve that can be produced from outside (decided November 6, 2026). UC
Berkeley's QA instances keep production's Media records but not their files (a copied record's file answers 500), so
these tests use synthetic records whose files exist: Media records `SERENA-TEST-001` to `-060` (052 to 060 added December 8, 2026, from the MIME types of PAHMA
production's Blobs), each related both ways
to its own Object `SERENA-TEST-OBJ-nnn` with the PAHMA status "number not used", so that QA's nightly ETL lists them.
Generated files only: labelled gradients, a one-page PDF, an X3D cube, a WAV tone, an empty MP4, AAC tones, an
empty file, a JPEG of noise, random bytes. Nothing from the
collection, no personal data. The script that makes and changes them is kept in the team's notes, outside this
repository; its CSV of identification numbers and CSIDs stays there too, so this section names records by number only.

**Automated** (`./serena aws test --synthetic`, serenade/qa/, decided November 6, 2026): steps 1 to 24, each marked
below with its test, T109 to T132; T133 renews 021-032 for the next cycle; steps 26 to 31, for 052-060, are T149 to
T154. Step 25 and the alarm email in step 13 stay
by hand. Run it the day after the records are listed (or renewed), before 21:01: the look-only steps, the two
settings, and the changes (steps 15 to 22); then again the next morning, after the ETL run: the look-only steps again
and steps 23 and 24, then the renewal. Each part skips, saying why, when the records aren't ready for it, so the same
command does for both days. Richard runs it, signed in (D229):

```
cd <your cspace-media-server clone> && SERENADE_ADMIN_USER=<a PAHMA admin> \
  SERENADE_CSPACE_BASE=https://<PAHMA QA's host>/cspace-services SERENADE_CSPACE_USER=<the account> \
  SERENADE_TEST_MEDIA_SCRIPT=<absolute path to make-test-media.py> ./serena aws test --env ucb-stage2 --synthetic
```

It asks for both passwords (not shown or saved), and checks both accounts before any test. The outcomes this section
left open in steps 6, 7, 12 and 20 are pinned since the first run (November 7, 2026); what a test still only notes
(step 1's time, step 8 or 9 if CollectionSpace stores another type, step 13's email) is listed at the end, under
"noted".

To see where the records stand first, add `--check-records` after `--synthetic` (same settings, same two passwords).
It runs none of the tests and changes nothing: for every record (021-032: the copy in use) it reports, under
"dataset", what Media look up shows in Serena (listed or not, kind, the sizes stored, the last ETL run applied, the
placeholder setting) and what `make-test-media.py --check` finds in PAHMA QA (the Media record, its Blob,
approvedForWeb, the description, the Object, its statuses, the relations, an older copy still live), each against the
plan and the changes already made. A line marked PROBLEM is something that would make a step fail or skip for a reason
that isn't Serena's (the run then ends failed); NOTE is a listing the plan leaves to confirm, or a copy waiting for its
first ETL run. It takes about six minutes (one request a second to CollectionSpace).

**What PAHMA's ETL lists** (cspace-solr-ucb, `pahma/mediaAllImages.sql`, `pahma/basic_restricted.sql`,
`pahma/mergeObjectsAndMediaPAHMA.py`, `common/make_servable_list.py`), which decides every expectation below:

- A Media record is listed only through a relation **from** the Media record **to** an Object, with neither deleted,
  and only if the Object has one of the statuses the public core accepts ("number not used" is one; "missing" isn't).
- By the Blob's type: JPEG, PNG and TIFF are images; `audio/mpeg`, `audio/aac`, `audio/x-wav` audio; `video/mp4`
  video; the three X3D types 3D. GIF, PDF, JPEG 2000 and anything else are listed nowhere.
- A description containing "catalog card", "HSR Datasheet", "Index" or "Ledger" (any case, anywhere) makes the record
  a card, whatever its type.
- approvedForWeb anything but true (false or empty): an image or card is replaced by the placeholder Blob
  `59a733dd-d641-4e1a-8552`; audio, video and 3D are left out. An Object status containing "culturally" does the same
  to images, not cards.
- Every PAHMA row is public, so `restricted` can't happen here.

**The records:**

| Records | What they are | Listed as |
| --- | --- | --- |
| 001, 002, 006, 010, 020 | Public JPEGs | image |
| 003, 007 / 004, 008, 009 | Public PNGs / TIFFs (008 about 130 MB, 009 about 192 MB) | image |
| 005, 014 | GIFs, public and unapproved | nothing |
| 011-013, 015, 016 / 017 | Unapproved images / approvedForWeb empty | nothing (the placeholder instead) |
| 018, 019 | PDFs, public and unapproved | nothing |
| 021-032 | Public JPEGs labelled "v1", each changed once after an ETL run (below) | image, before the change |
| 033 | A PNG labelled "SERENA TEST: Image restricted", for the placeholder | image |
| 034 / 035 | Catalog card / unapproved catalog card | card / nothing (the placeholder becomes kind card) |
| 036 / 037 | Card / image on an Object also "culturally affiliated" | card / nothing |
| 038 / 040 | A PDF / a JPEG 2000 described as a catalog card | card |
| 039 | JPEG 2000 | nothing |
| 041 | A JPEG cut off halfway | image |
| 042 / 043 | X3D, public / unapproved | 3D / nothing |
| 044 | X3D (public) and `044-IMG`, an unapproved JPEG, on one Object | 3D; nothing for the JPEG |
| 045 / 047 | WAV, public / unapproved | audio / nothing |
| 046 | MP4 | video |
| 048 / 049 / 050 | A public JPEG with no Object / an Object only "missing" / a relation only from the Object | nothing |
| 051 | A public JPEG described "Serena test image, indexed" | card (the "Index" rule) |
| 052 / 053 | A 2-second AAC tone, `.aac` / `.m4a` sent as `audio/aac` (both stored as `audio/aac`) | audio |
| 054 | 90 seconds of WAV, about 15 MB (production's median WAV) | audio |
| 055 | An empty file, `.jpg` (stored as `image/jpeg`) | image |
| 056 | A JPEG whose file name has no extension | image |
| 057 | A JPEG catalog card uploaded as `.cr3` and `application/octet-stream` (CollectionSpace stored `image/jpeg`) | card |
| 058 | A GIF catalog card, 800 x 600 | card |
| 059 | A JPEG of noise, 19,500 x 19,500 pixels, about 362 MB (production's largest is 372 MB) | image |
| 060 | A catalog card of 64 KB of random bytes, uploaded as `.cr3` (stored as `application/octet-stream`) | card |

**Before you start:**

1. The records exist in PAHMA QA (001-020 made November 5 and 6, 2026; 021-051 November 6; 052-060 December 8), and the last refresh in
   the admin app (PAHMA › Past refreshes) is from an ETL run after they were made and shows Updated.
2. Media look up, given a record's Blob or Media CSID (from the script's CSV: it doesn't search by identification
   number), shows the record's identification number (`SERENA-TEST-001`), kind and whether it's listed. Below, `<001>` is record 001's Blob CSID, `<001 media>` its Media CSID.
3. In each new terminal, on campus or the VPN, set `S` to stage 2's PAHMA URL up to and including `/imageserver`, and
   use one request at a time, the redirect not followed:

   ```
   req() { curl -sS --connect-timeout 10 --max-time 330 -o /dev/null -D - -w 'time: %{time_total}s\n' "$S/$1" | tr -d '\r' | grep -iE '^(HTTP/|location:|cache-control:|content-type:|time:)'; }
   ```

   `req blobs/<001>/derivatives/Medium/content` for a size, `req blobs/<001>/content` for the original.
4. Read every outcome on Past requests (served or unserved, its reason, from the cache or CollectionSpace), and the
   fetches in `./serena aws logs web --env ucb-stage2`.

**What the answers look like.** Served: a 302 to a CloudFront signed URL, `Cache-Control: private, max-age=<seconds
to the URL's expiry>`. Not served: a 302 to PAHMA's `unavailable.svg`, `Cache-Control: no-store` (the placeholder
before a Media record is named: `placeholder.svg`, `no-store`). Both SVGs are on CloudFront; Serena's own host answers
404 for them.

**Order matters:** step 1 before 008's original is cached; step 27 before 054's original is cached; step 30 before
059 is requested at all; the changes (steps 15-16) only after the records' first
listing; steps 23-24 after the next ETL run.

### Records never changed (about 45 minutes)

- [x] **1. Over the size limit** (before 008's original is cached). *Automated:* T109. Settings: PAHMA's image size limit 100 MB, with
  a reason. `req blobs/<008>/content`: the unavailable image, `too_large`; then `req blobs/<008>/derivatives/Medium/content`:
  served. Set the limit back to 500 MB, with a reason; Audit log shows both changes. Note how long the refusal took:
  about a second when PAHMA QA sends a Content-Length (it did for 059's original, December 8, 2026), since Serena
  refuses before reading; otherwise only after reading up to the limit. Wait a minute after saving the limit before
  the request: each web task keeps a museum's settings for up to 60 seconds.
- [x] **2. Every size, twice.** *Automated:* T110. For 001: Thumbnail, Small, Medium, FullHD, OriginalJpeg and the original. First run:
  misses, each fetched; second run: hits, the same S3 names. Repeat Medium and the original for 002, 006, 010, 020.
- [x] **3. PNG and TIFF.** *Automated:* T111, without 008's original (kept uncached for step 1). Medium and the original of 003, 007 and 004: served. 008's original twice: fetched, then
  from the cache. 009's original: served (from the cache if it's been requested before). Each original's S3 name is
  the SHA-256 of the generated file.
- [x] **4. Not listed.** *Automated:* T112. Medium of 005, 011-017, 035, 037, 039, 048, 049, 050 and 044-IMG; the original of 018, 019,
  043 and 047: the unavailable image, `not_listed`, no call to CollectionSpace.
- [x] **5. Cards.** *Automated:* T113. Medium and the original of 034 and 036: served. Medium of 051: served, and Media look up shows
  kind card.
- [x] **6. Cards that aren't images.** *Automated:* T114. The original of 038 (PDF) and of 040 (JPEG 2000): `wrong_content_type`. Their
  Medium: served (CollectionSpace made a JPEG from each; first run, November 7, 2026).
- [x] **7. An image that doesn't decode.** *Automated:* T115. 041's original: `not_decodable`. Its Medium: served
  (CollectionSpace made one from the half it could read; first run, November 7, 2026).
- [x] **8. 3D.** *Automated:* T116. First check 042's kind in Media look up: if it isn't 3D, CollectionSpace stored another type; note
  it, expect `not_listed`, and skip the rest of this step. Otherwise 042's original: served; its Medium:
  `no_derivatives_for_kind`. 044's X3D original: served (its Object's unapproved JPEG doesn't bring the placeholder).
- [ ] **9. Audio and video.** *Automated:* T117. 045's original twice (audio, served since MON-60, section 78):
  fetched, then from the cache, its S3 name the SHA-256 of the generated WAV; 045's Medium: `no_derivatives_for_kind`,
  no call to CollectionSpace. 046's original: `kind_not_served`, no call to CollectionSpace. If either isn't listed
  (Media look up), note the type CollectionSpace stored.
- [x] **10. Media URLs.** *Automated:* T118. `req media/<001 media>/blob/derivatives/Medium/content`: served from 001's Blob's cache
  entry (the same S3 name), logged with the `/media/…` path. The same with a made-up Media CSID: `not_listed`.
- [x] **11. URLs Serena doesn't accept.** *Automated:* T119. 001 with derivative `Large`, and `medium`: `derivative_not_served`. A CSID
  with `_`: `bad_csid`. `…/derivatives/Medium/content/extra` and `media/<001 media>/content`: `unknown_path`. An
  unknown museum: the default unavailable image, `unknown_museum`. A query string on 001's Medium: served, and not
  logged.
- [x] **12. Two first requests at once.** *Automated:* T120, on the first size of 006, 002, 010 or 020 that step 2
  doesn't ask for and isn't cached yet, so it holds on every run. 006's FullHD, not yet cached, from six terminals at the same moment: all
  served, to the same S3 name. Expect at most one fetch per web task (two web tasks, two fetches), and one version of
  the object in the bucket, or one per fetch (`aws s3api list-object-versions`): Serena stores a file only if it isn't
  there, but two tasks fetching at once can both find it missing. First run, November 7, 2026: 2 fetches, 1 version.
- [ ] **13. A production-copied record.** *Automated:* T121. Medium of any listed Blob that isn't a SERENA-TEST record (its file isn't in
  QA), not cached: the unavailable image, `cspace_error` (CollectionSpace's 500, not retried); again within 10
  minutes: refused from memory, no call (on the same web task). Expect no `cspace-refused` alarm email. Before the
  Deploy that brings pull request 202, the reason is `cspace_refused` and that alarm emails.

### The placeholder image (10 minutes)

- [x] **14. Not set, then 033.** *Automated:* T122, T132 (the alert); a run that finds 033 named sets the placeholder
  back to not set first, and leaves 033 named. `req blobs/59a733dd-d641-4e1a-8552/derivatives/Medium/content` and `…/Thumbnail/…`:
  `placeholder.svg`, `placeholder_not_set`. Settings › Placeholder image › Change › A Media record: 033's Media CSID, with a reason.
  Expect the save to fetch every size and warn that 033's Blob isn't the configured placeholder Blob, then save;
  Audit log shows it. Both requests again: served, the 033 picture. The "placeholder image isn't set" alert doesn't
  come back with the next refresh.

### Records changed after an ETL run (about an hour)

Each of 021-032 can be used once. To run these again, renew them first (a fresh copy named `021B`, then `C`…, which
the next ETL run lists), and use the copies' numbers below.

- [x] **15. Before the changes.** *Automated:* T123. Each of 021-032 is listed as image (Media look up). Cache Medium of 022, 024 and
  026 (`req` each, a miss), and 029's Medium. **Don't** request 021, 023, 025, 027, 028, 030, 031 or 032.
- [x] **16. The changes** (*Automated:* T124), in PAHMA QA, noting the time: 021, 022, 023 image replaced (a new Blob, labelled "v2");
  023 and 024 approvedForWeb false; 025 and 026 Media soft-deleted; 027 Media deleted for good (only if the account
  may; otherwise skip 027); 028 its image removed (the record stays); 030 the Object soft-deleted; 031 both relations
  soft-deleted; 032's Object gets the status "culturally affiliated". Read each one back in CollectionSpace.
- [ ] **17. Replaced images** (the old Blob's Medium; *Automated:* T125, except the look at the log, which stays by hand):
  - 021 (not cached): served, the **v2** picture; the log shows the light check, then a fetch through
    `media/<csid>/blob/derivatives/Medium/content`, nothing by the old Blob CSID (section 1).
  - 022 (cached): served, the **v1** picture, from the cache.
  - 023 (not cached, now unapproved): served, the **v2** picture: the accepted window until the next ETL list.
- [x] **18. Unapproved after the run.** *Automated:* T126. 024's Medium (cached) and Small (not): both served; the light check doesn't
  read approval.
- [x] **19. Deleted.** *Automated:* T127. 025's Medium: the unavailable image, `media_deleted`, nothing stored; again within 10 minutes:
  no light check (section 2). 026's Medium (cached): served, from the cache. 027's Medium: `media_gone` (404 on the
  light check).
- [x] **20. No file.** *Automated:* T128. 028's Medium: the unavailable image, not an error page, `cspace_error`: PAHMA QA
  answers with an error other than 404 (which would be `no_file`), and Serena's log has the status beside it (first run,
  November 7, 2026; section 3).
- [x] **21. Only the Media record is checked.** *Automated:* T129. 030 (Object deleted), 031 (relations deleted), 032 ("culturally
  affiliated"), each Medium: served.
- [x] **22. A recall.** *Automated:* T130. Recalls: recall 029's Media record with a reason. Its Medium (cached) and Small (not): the
  unavailable image, `recalled`, nothing fetched. Cancel the recall with a reason; within a minute, Medium served from
  the cache and Small fetched.

### After the next ETL run (15 minutes, the next morning)

- [x] **23. What the ETL dropped.** *Automated:* T131. The new refresh is Updated. Each request below gets the unavailable image,
  `not_listed`: the old Blobs of 021, 022, 023; 024's Medium and Small; 025, 026, 027, 028, 030 and 031; 032.
- [x] **24. What it added.** *Automated:* T132. The new Blobs of 021 and 022 are listed as image and served, the v2 picture. 023's new
  Blob isn't listed (unapproved), and its Object brings the placeholder. Everything in steps 2-12 is unchanged.
- [ ] **25. Clean up, when the records are no longer needed.** Settings › Placeholder image back to its default, with
  a reason. Soft-delete every SERENA-TEST Media and Object record; after the next ETL run, none is listed.

### Records from production's Blob types: 052 to 060 (about 30 minutes; any time after they're listed)

What these check: the file types and sizes PAHMA production really has that 001-051 didn't cover (counted December 8,
2026: AAC audio, an empty JPEG, a file name with no extension, a GIF card, a JPEG as large as production's largest,
and files CollectionSpace can't identify). They're never changed, so they can be checked again on every run, except
step 27 (054's original must not be cached yet) and step 30's timing (059's original must not be cached yet). Use the
same `S` and `req` as above (Before you start, item 3), and read each reason on Past requests.

- [x] **26. AAC audio.** *Automated:* T149. 052 is an `.aac` file, 053 an `.m4a` file sent as `audio/aac`; Media look
  up shows both as kind audio. Request each original twice:

  ```
  req blobs/<052>/content
  req blobs/<052>/content
  req blobs/<053>/content
  req blobs/<053>/content
  ```

  Expect `302` to a CloudFront signed URL with `Cache-Control: private, max-age=…` each time. Past requests: the first
  of each "served, miss", the second "served, hit", the same S3 name. Then `req blobs/<052>/derivatives/Medium/content`
  and the same for 053: the unavailable image, `no_derivatives_for_kind`, answered in well under a second with no call
  to CollectionSpace. (December 8, 2026: as expected.)
- [x] **27. Audio over the size limit** (before 054's original is cached). *Automated:* T150, in
  `test_qa_settings.py`. In the admin app, PAHMA › Settings: set "Largest audio file fetched (MB)" to 10, with a reason
  such as "section 63 step 27". **Wait at least a minute** (each web task keeps a museum's settings for up to 60
  seconds), then:

  ```
  req blobs/<054>/content
  ```

  Expect the unavailable image, `no-store`; Past requests: `too_large`. Set the limit back to 500 with a reason; the
  Audit log shows both changes. December 8, 2026: 054 was requested 23 seconds after the change and served, because
  the task still had the old limit, so 054's original is cached and can't check the limit again. The same check
  passed for images with 059 under a 100 MB image limit (refused in about a second, from its Content-Length). Done
  December 9, 2026 on ucb-qa, whose cache started empty: T150 passed in the first `--synthetic` run there (054's
  original refused, `too_large`; the limit put back), so record 061 wasn't needed (MON-67). T150 uses 054 while its
  original isn't cached, otherwise a record 061 if one is ever made, and skips if neither can be refused: a rerun on
  ucb-qa needs a new WAV over 10 MB.
- [x] **28. An empty file.** *Automated:* T151. 055 is a 0-byte upload that CollectionSpace stored as `image/jpeg`.

  ```
  req blobs/<055>/content
  req blobs/<055>/derivatives/Medium/content
  ```

  Both: the unavailable image. Past requests: the original `not_decodable` (CollectionSpace answers 200 with no bytes,
  and Serena's decode check refuses them); Medium `no_file` (CollectionSpace answers 404: it made no Medium). Media
  look up shows the failures, remembered for 10 minutes. (December 8, 2026: as expected.)
- [x] **29. Names and types CollectionSpace doesn't use.** *Automated:* T152. For each of 056 (a JPEG named with no
  extension), 057 (a JPEG card named `.cr3`) and 058 (a GIF card), request the original and Medium:

  ```
  req blobs/<056>/content
  req blobs/<056>/derivatives/Medium/content
  ```

  All six served. 058's Medium is an 800 x 600 JPEG CollectionSpace made from the GIF. 057's Medium is the same file as
  its original (the same S3 name in the signed URL, and Past requests shows a miss for each): CollectionSpace made no
  derivatives for it and answers every size with the original, which Serena serves (design: Image fetch, What
  CollectionSpace answers for a size). (December 8, 2026: as expected.)
- [x] **30. A JPEG as large as production's largest** (its first request timed, before 059 is ever requested).
  *Automated:* T153. 059 is about 362 MB.

  ```
  req blobs/<059>/content
  ```

  Expect it served within the load balancer's 300 seconds; note the `time:` line. Request it again: served, from the
  cache, in under a second. Then `req blobs/<059>/derivatives/Medium/content`: served, and it's the same S3 name as the
  original (CollectionSpace made no derivatives for so large a JPEG), so a Medium request serves all 362 MB.
  December 8, 2026: the original in 9.2 s, then 0.25 s; Medium 8.1 s (a fetch of its own, stored once).
- [x] **31. A file CollectionSpace can't identify.** *Automated:* T154. 060 is a card whose file is random bytes,
  stored as `application/octet-stream`.

  ```
  req blobs/<060>/content
  req blobs/<060>/derivatives/Medium/content
  ```

  The original: the unavailable image, `wrong_content_type` (Serena never allows `application/octet-stream`). Medium:
  served, CollectionSpace's generic document icon (a 442 x 442 JPEG), since it can't render the file; Serena serves
  it like any JPEG (design: Image fetch, What CollectionSpace answers for a size). (December 8, 2026: as expected
  after the first run.)

Not covered here, and why: the US burial and funerary-object rule (needs Object data the synthetic records don't
have); a Blob shared by two Media records (CollectionSpace makes a new Blob on every upload); a skipped Solr refresh;
`restricted` (never at PAHMA; checked November 5, 2026 with a hand-made list); an image replaced between the light
check and the fetch, and CollectionSpace unavailable (simulator tests).

## 64. The sign-in hint names what signs in (2 minutes, on ucb-stage2's profile; from the pull request's branch)

What it checks: when `./serena aws` finds nobody signed in, the command it tells you to run works. It used to say
`aws sso login --profile <the environment's profile>`, which fails for a profile that takes a role from another
(`source_profile`), as `serena-stage2-deploy` does: "Missing the following required SSO configuration values:
sso_start_url, sso_region". It now follows `source_profile` to the profile the role is taken from and names that
profile's SSO session (`aws sso login --sso-session <session>`), or that profile itself
(`aws sso login --profile <profile>`) when it has SSO settings of its own. CI checks those cases against a made-up
configuration (`test_the_sign_in_hint_names_what_signs_in` in `backend/tests/test_deploy.py`); this checks it against
your own `~/.aws/config`. Nothing in AWS is changed: `status` only reads.

- [x] **1. Sign out.** Sign out of IAM Identity Center, which removes the cached sign-in for every profile:

  ```bash
  cd ~/dev/src/rtl/cspace-media-server && aws sso logout
  ```

  Expected: no output.
- [x] **2. Ask for ucb-stage2's status.**

  ```bash
  cd ~/dev/src/rtl/cspace-media-server && ./serena aws status --env ucb-stage2
  ```

  Expected: `Not signed in to AWS for 'ucb-stage2'. Run: aws sso login --sso-session berkeley`, not
  `--profile serena-stage2-deploy`. If it shows the environment's status instead, the AWS CLI still holds the role's
  credentials from before you signed out (they last up to an hour): try again once they have expired.
  (12 November 2026: passed: it named `aws sso login --sso-session berkeley`.)
- [x] **3. The named command works.** Run the command step 2 named, sign in in the browser it opens, then ask for the
  status again:

  ```bash
  cd ~/dev/src/rtl/cspace-media-server && aws sso login --sso-session berkeley && ./serena aws status --env ucb-stage2
  ```

  Expected: the environment's status, with no sign-in message.
  (12 November 2026: passed: it signed in, and ucb-stage2's status showed. Steps 1 to 3 run from `main` after the pull
  request was merged.)

## 65. The ETL job's evening refresh meets the next morning's deadline (on ucb-stage2: 5 minutes the morning after the Deploy that brings the fix, and 5 optional minutes during the evening's ETL run)

What it checks: the watchdog's deadline alert, "Today's refresh isn't finished by the deadline", no longer comes every
morning when the daily refresh succeeded. The ETL job starts at 21:01 Pacific, so its refresh is dated that evening
(for example `pahma-2026-11-09-1`, its list received at 22:02 Pacific on November 9). The watchdog used to look, at
08:00 Pacific, for a refresh dated that same day, which doesn't start until that evening, so it raised the alert every
morning. Now a refresh is due by the first deadline at or after it starts: the evening's refresh is due the next
morning at 08:00 (decided November 10, 2026). The same rule decides when a refresh's page says, in the warning colour,
"Past the 08:00 Pacific deadline". CI checks the rule with a made-up clock (`backend/tests/test_watchdog.py`,
`test_the_evenings_refresh_is_due_the_next_morning` and the tests after it); this checks it with the real ETL job.
Nothing is changed except acknowledging old alerts.

- [ ] **1. Acknowledge the old alerts.** After the Deploy, sign in to ucb-stage2's admin app as a PAHMA admin and
  open Alerts (the bell). Expect the waiting "Today's refresh isn't finished by the deadline" alerts from before the
  fix, one per morning. Check that each day's refresh on Past refreshes is Updated, then click **Acknowledge all**.
  Expected: the bell shows no number.
- [ ] **2. Optional, during the evening's ETL run (about 21:01 to 22:30 Pacific).** Open Overview while PAHMA's
  refresh is pending, then open the refresh. Expected: the "since" line ("Waiting since …", "Checking since …" or
  "Applying since …") is in the normal colour and doesn't say "Past the 08:00 Pacific deadline". Before the fix it did,
  because its deadline was 08:00 on its own date, already past.
- [ ] **3. The next morning, after 08:05 Pacific.** Open Past refreshes. Expected: last night's refresh, dated
  yesterday, is Updated. Open Alerts and choose **Waiting**. Expected: no new "Today's refresh isn't finished by the
  deadline" alert for today's date. If last night's refresh isn't Updated, expect that alert instead, its message
  naming the refresh and its state ("By 08:00 Pacific, the refresh due then isn't updated or abandoned:
  pahma-<yesterday>-1 is <state>."), or, if no refresh started, "no refresh started since 08:00 Pacific on
  <yesterday>": follow the runbook's entry for the alert.

## 66. A sign-out is caught before Terraform runs (3 minutes, on ucb-stage2's profile; from the pull request's branch)

What it checks: after `aws sso logout`, `./serena aws` says you aren't signed in, instead of failing in Terraform.
It used to check the sign-in only with `aws sts get-caller-identity`, which passes on the role credentials the AWS CLI
keeps in `~/.aws/cli/cache` for up to an hour after you take the role (`serena-stage2-deploy` takes one through
`source_profile`), even after a sign-out; Terraform doesn't read that cache, and stopped with "failed to read cached
SSO token file … no such file or directory". It now also checks that the IAM Identity Center sign-in Terraform reads is
there and unexpired. CI checks the cases against a made-up configuration
(`test_signing_in_needs_the_sso_token_terraform_reads` in `backend/tests/test_deploy.py`); this checks it against your
own `~/.aws/config`. Nothing in AWS is changed: `status` only reads.

Run the steps in a checkout of the pull request's branch that has your `deploy/environments/ucb-stage2.local.conf`
(it isn't committed: copy it into a worktree first), or `status` stops before the sign-in check. The commands below
assume that checkout is `~/dev/src/rtl/cspace-media-server`.

- [ ] **1. Sign in and take the role**, so that the AWS CLI caches the role's credentials:

  ```bash
  cd ~/dev/src/rtl/cspace-media-server && aws sso login --sso-session berkeley && ./serena aws status --env ucb-stage2
  ```

  Expected: the environment's status, with no sign-in message.
- [ ] **2. Sign out, with the role's credentials still cached.** Right away, within the hour:

  ```bash
  cd ~/dev/src/rtl/cspace-media-server && aws sso logout && aws sts get-caller-identity --profile serena-stage2-deploy --query Arn --output text
  ```

  Expected: `aws sso logout` prints nothing, and the second command still prints the role's ARN: the CLI's cache
  outlives the sign-out, which is the case this section is about.
- [ ] **3. Ask for ucb-stage2's status.**

  ```bash
  cd ~/dev/src/rtl/cspace-media-server && ./serena aws status --env ucb-stage2
  ```

  Expected: `Not signed in to AWS for 'ucb-stage2'. Run: aws sso login --sso-session berkeley`, and no Terraform
  output or "failed to read cached SSO token file" error.
- [ ] **4. Sign in again.** Run the command step 3 named, sign in in the browser it opens, then ask for the status:

  ```bash
  cd ~/dev/src/rtl/cspace-media-server && aws sso login --sso-session berkeley && ./serena aws status --env ucb-stage2
  ```

  Expected: the environment's status, with no sign-in message.

## 67. Production deploys only what QA deployed first (10 minutes; after merging the pull request that adds `ucb-prod`; done November 22, 2026)

What it checks: production's deploy pipeline takes only a commit that was already deployed to its pre-production
environment. `deploy/environments/ucb-prod.conf` names that environment, `PREPRODUCTION=ucb-stage2` (the QA
environment), and the Deploy workflow's first job, `preproduction`, refuses any other commit
(`deploy/pipeline/check-preproduction.sh`). That job names no GitHub environment and doesn't sign in to AWS, so a
refused run never reaches production. CI checks the job's logic against a fake GitHub API
(`test_production_takes_only_a_commit_deployed_to_pre_production` in `backend/tests/test_deploy.py`); this checks it
against GitHub's real deployments.

Only the refusal is checked here. **Don't start a `ucb-prod` deploy at a commit QA has deployed until production's
GitHub environments exist** (`ucb-prod-plan` and `ucb-prod`, with their rules): the check would pass, and GitHub would
create `ucb-prod-plan` with no rules when the plan job names it. The accepted case is checked at production's first
deploy.

You need the GitHub CLI (`gh`), signed in as a user who can run the repository's workflows. Nothing here uses AWS.
Run the commands from your clone of this repository, on `main`, after the pull request is merged and pulled.

- [x] **1. Run a production deploy at a commit QA hasn't deployed.** Right after the merge, `main`'s latest commit is
  the merge, which isn't on QA yet. Start the Deploy workflow for `ucb-prod`:

  ```bash
  cd <your clone> && git switch main && git pull && gh workflow run deploy.yml --ref main -f environment=ucb-prod
  ```

  Expected: `Created workflow_dispatch event for deploy.yml at main`.
- [x] **2. Watch it be refused.** Wait about a minute, then open the run:

  ```bash
  cd <your clone> && gh run list --workflow deploy.yml --limit 1
  ```

  Expected: the run's status is `failure`. Open it (Actions › Deploy, the latest run). The job `preproduction` failed
  with `Commit <the merge commit> hasn't been deployed to ucb-stage2 successfully (0 attempt(s) there).` and
  `Deploy it to ucb-stage2 first, then run this deploy again.`; the run's summary says
  ``Refused: commit `<first 12 characters>` hasn't been deployed to `ucb-stage2` first.``; the jobs `plan` and `apply`
  were skipped. (Refused at the merge of pull request 231, as expected.)
- [x] **3. No production GitHub environment was made.** Settings › Environments: there is no `ucb-prod-plan` and no
  `ucb-prod` (unless you created them yourself, with their rules, beforehand).
- [x] **4. QA isn't affected.** Deploy that commit to QA as usual (Actions › Deploy › Run workflow, `ucb-stage2`).
  Expected: the job `preproduction` passes with `ucb-stage2 has no pre-production environment: any commit on main may
  be deployed.`, and the plan and apply go on as before. (It passed, and the plan ran. The apply was held: the plan also
  turned HTTP/2 back on at the load balancer, which section 69 fixes.)

## 68. SSM is the settings' one copy: settings set and pull, on ucb-stage2 (not run: replaced by section 71)

**Audit of December 7, 2026.** Superseded by section 71: ucb-stage2's settings became one SSM document, so these steps
can't run.

Not run, and it can't be once section 71 has moved `ucb-stage2` to the settings document: its settings are then no
longer one parameter each, and step 3's push now adds what SSM doesn't have instead of refusing. Section 71 checks
show, pull and set against `ucb-stage2`'s document. Kept as written, for the record.

What it checks: Ops may now change a setting of a pipeline environment in SSM Parameter Store (in the AWS console)
without telling anyone (decided November 20, 2026). `./serena aws settings push` no longer copies a whole
`.local.conf` into SSM once SSM has the environment's settings, so an out-of-date copy can't undo their change.
Instead, `./serena aws settings set` changes one setting, and `./serena aws settings pull` brings your `.local.conf` up
to date with SSM. CI checks them against a stand-in SSM (`test_settings_set_changes_one_setting_and_leaves_the_others_alone`
and the tests around it in `backend/tests/test_deploy.py`); this checks them against ucb-stage2's real SSM. Nothing here
deploys anything: a setting changes the environment only at the next pipeline run, and step 5 puts back the one you
change. (Section 67 is on the `env/ucb-prod` branch; whichever merges second renumbers if needed.)

Run the commands from a checkout of the pull request's branch that has your `deploy/environments/ucb-stage2.local.conf`
(it isn't committed). Every command runs as the stage 2 deployer profile, `serena-stage2-deploy`, which may read and
write Serena's settings. Sign in first:

```bash
cd <your clone> && git switch deploy/settings-pull-set && git pull && aws sso login --sso-session berkeley
```

- **1. Show the settings.**

  ```bash
  cd <your clone> && ./serena aws settings show --env ucb-stage2
  ```

  Expected: `'ucb-stage2' in SSM, account …, /serena-stage2/settings/:` and one line per setting. Note `ENV_LABEL`'s
  value: step 5 puts it back. If any line ends `(the files here: …)`, the last line says `To bring the files here up to
  date: ./serena aws settings pull --env ucb-stage2`; run step 4 first, then come back.
- **2. Change a setting as Ops would,** straight in SSM: in the AWS console (us-west-2, Systems Manager › Parameter
  Store › `/serena-stage2/settings/ENV_LABEL` › Edit, adding ` (test)` at the end and saving), or:

  ```bash
  cd <your clone> && aws ssm put-parameter --name /serena-stage2/settings/ENV_LABEL --type String --overwrite --value "<the value from step 1> (test)" --profile serena-stage2-deploy --region us-west-2
  ```

  Expected: `{"Version": …, "Tier": "Standard"}`.
- **3. A push from your files is refused.**

  ```bash
  cd <your clone> && ./serena aws settings push --env ucb-stage2
  ```

  Expected: `SSM already has the settings of 'ucb-stage2' …`, naming `./serena aws settings set --env ucb-stage2
  SETTING VALUE` and `./serena aws settings pull --env ucb-stage2`. `settings show` still has the ` (test)` label.
- **4. Pull brings your file up to date.** Run it twice:

  ```bash
  cd <your clone> && ./serena aws settings pull --env ucb-stage2 && ./serena aws settings pull --env ucb-stage2
  ```

  Expected: the first lists `  ENV_LABEL=<the value from step 1> (test)   (was <the value from step 1>)` and
  `Updated 1 setting(s) in …/ucb-stage2.local.conf from SSM`; the second says `The files here already match SSM
  (/serena-stage2/settings/).` Your `.local.conf` now has that `ENV_LABEL` line; its other lines are unchanged.
- **5. Set puts it back, and changes only that setting.**

  ```bash
  cd <your clone> && ./serena aws settings set --env ucb-stage2 ENV_LABEL "<the value from step 1>"
  ```

  Expected: `  ~ ENV_LABEL=<the value from step 1> (was <the value from step 1> (test))` and `Write this to SSM? The
  next deploy uses it. [y/N]`; answer `y`. Then `Done.` Run step 1 again: the same settings as at first, and no line
  ends `(the files here: …)`.

## 69. HTTP/2 stays off at the load balancer, on ucb-stage2 (10 minutes; after merging the pull request; done November 22, 2026)

What it checks: `ucb-stage2`'s load balancer has HTTP/2 off, set outside Terraform, and `aws_lb.main` now says so
(`enable_http2 = false`, D309), so a deploy no longer turns it back on. CI's `terraform` job checks the setting in
the plan; this checks the real load balancer and a real deploy.

- [x] **1. The deploy changes nothing at the load balancer.** Start the Deploy workflow for `ucb-stage2`, from `main`:

  ```bash
  cd <your clone> && git switch main && git pull && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected: `Created workflow_dispatch event for deploy.yml at main`. Then, in the plan build's log (the plan job's
  summary links to it), no `aws_lb.main` and no `enable_http2`; only the task definitions replaced for the new image
  and the services updated. Approve the apply. (At the merge of pull request 232: 2 to add, 2 to change, 2 to destroy,
  all task definitions and services.)
- [x] **2. Browsers get HTTP/1.1.** Replace `<domain>` with `DOMAIN_NAME` (in `ucb-stage2.local.conf`), from campus or
  the VPN. The command offers HTTP/2 and prints the HTTP version the load balancer chose and the status of a GET
  (`/health` answers only GET: `curl -I` sends HEAD and gets 405):

  ```bash
  curl -s --http2 -o /dev/null -w '%{http_version} %{http_code}\n' https://<domain>/health
  ```

  Expected: `1.1 200` (with HTTP/2 on, it would be `2 200`).
- [x] **3. A deploy with no changes stays that way.** Run the Deploy workflow for `ucb-stage2` again:

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected: the plan job's summary says no changes, and the `apply` job is skipped, with nothing to approve.

## 70. Media look up says why audio and video aren't served, on ucb-stage2 (5 minutes; after merging the pull request; step 1 done November 23, 2026; steps 2 and 3 superseded by section 78)

**Audit of December 7, 2026.** Pull request 234 was applied on ucb-stage2 on November 23, 2026, with section 71's
deploy. Step 4 has no record; do it with section 78, step 2.

What it checks: for a refusal without a verdict of its own, Media look up's verdict says why in its second line,
instead of repeating "not served" (issue #208). Found on stage 2 with SERENA-TEST-046, a listed public MP4 (section
63's records: 045 is a public WAV, 046 the MP4). The tests check every reason's sentence; this checks the page on a
deployed environment.

- [x] **1. Deploy.** Start the Deploy workflow for `ucb-stage2`, from `main`:

  ```bash
  cd <your clone> && git switch main && git pull && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected: `Created workflow_dispatch event for deploy.yml at main`. In the plan build's log, only the task
  definitions replaced for the new image and the services updated. Approve the apply.
- **2. The video.** In the admin app, signed in to PAHMA: Media look up for `<046>` (record 046's Blob CSID, from
  section 63's CSV: Media look up doesn't search by identification number). Expected, in the
  verdict box: **Not served: kind not served**, then "Serena doesn't serve videos yet: a request gets the unavailable
  image." (before, the second line was "not served"). In the "In Serena" panel's Details, the Kind check is marked as
  failing, "video: not served".
  (Audit of December 7, 2026: Superseded by section 78, step 2, which checks the same verdict for 046.)
- **3. The audio file.** Media look up for `<045>`. Expected: **Not served: kind not served**, then
  "Serena doesn't serve audio files yet: a request gets the unavailable image." (once "audio files", never "audio
  file files"). Only before MON-60 is deployed: Serena serves audio since then, and section 78 checks 045 instead.
  (Audit of December 7, 2026: Superseded by MON-60 (pull request 275): audio is served now. Section 78, step 2 checks
  045.)
- [ ] **4. Nothing else changed.** Media look up for `<001>`, a public image. Expected: the same verdict as
  before this pull request (**Served**, or **Served (cached sizes only)**), with its second line unchanged.

## 71. The settings as one document, on ucb-stage2 (30 minutes, with Ops for step 3; after merging the pull request; done November 23, 2026, but for Ops' own edit in step 3)

What it checks: Ops mostly edit the settings' values and wanted to see and change them in one place, as they do now
for the BMU's QA (its checklist section 41, November 22, 2026). So `ucb-stage2`'s settings move from about 20 SSM
parameters into one, the settings document `/serena-stage2/settings/all`: one `NAME="value"` line per setting, with
comments, edited in the AWS console. `REAL_DATA_ACCOUNT` stays a parameter of its own. CI checks it against a
stand-in SSM (`backend/tests/test_deploy.py`, from `test_settings_push_writes_a_new_environments_settings_as_one_document`
on); this moves `ucb-stage2` itself and checks the whole round: an edit in the console, `show` and `pull`, a mistake
caught before Terraform, `set`, and a pipeline run reading the document. No IAM policy changes: the document's name
is under `settings/*`, which the deployer and the build already read. Production needs no move: its first
`settings push` writes the document.

Run it after merging, not from the branch: the pipeline builds `main`, and `main` before this pull request can't read
the document. Run the commands from a checkout of `main` that has your `deploy/environments/ucb-stage2.local.conf`.
They run as the stage 2 deployer profile, `serena-stage2-deploy`, which may read and write Serena's settings (or as
`ADMIN_PROFILE`, for `migrate` and `set`, if your `.local.conf` names one). Sign in first:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

- [x] **0. The old layout still deploys.** Before moving anything, start the Deploy workflow for `ucb-stage2`, from
  `main`:

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected: `Created workflow_dispatch event for deploy.yml at main`. The plan build reads the settings one parameter
  each, as before, and plans no changes from the settings (an image change only if `main` moved since the last
  deploy; approve it if so). (At the merge of pull request 239: 2 to add, 2 to change, 2 to destroy, the task
  definitions replaced for the new image and `SERENA_BUILD`, nothing else in them.)
- [x] **1. Before: one parameter per setting.**

  ```bash
  cd <your clone> && ./serena aws settings show --env ucb-stage2
  ```

  Expected: `'ucb-stage2' in SSM, account …, one parameter per setting under /serena-stage2/settings/`, then `(from
  before the settings document: ./serena aws settings migrate --env ucb-stage2 moves them into one):` and the
  settings, `REAL_DATA_ACCOUNT=…   (set by ./serena aws pipeline)` among them. Keep this output to compare in step 2,
  and note `ENV_LABEL`'s value. If any line ends `(the files here: …)`, run `./serena aws settings pull --env
  ucb-stage2` first.
- [x] **2. Move them into the document.**

  ```bash
  cd <your clone> && ./serena aws settings migrate --env ucb-stage2
  ```

  Expected: `This moves the settings of 'ucb-stage2' (account …) into one document, /serena-stage2/settings/all:`, the
  document (three comment lines starting `# Serena's settings for 'ucb-stage2'`, then one `NAME="value"` line per
  setting, the same values as step 1's), `Then it deletes the parameters they came from. REAL_DATA_ACCOUNT stays as it
  is.`, and `Go ahead? [y/N]`. Answer `y`: `Done. Edit it in the AWS console …`. Then run step 1's command again:
  `'ucb-stage2' in SSM, account …, the document /serena-stage2/settings/all (version 1):` and the same settings as
  before. In the console (us-west-2, Systems Manager › Parameter Store), under `/serena-stage2/settings/` there are now
  two parameters: `all` and `REAL_DATA_ACCOUNT`.
- [x] **3. Ops edit it in the console.** With Ops, as they would: open `/serena-stage2/settings/all` › Edit. Add a
  comment line at the end, `# Checklist 71: an Ops comment`, add ` (test)` at the end of `ENV_LABEL`'s value (inside
  the quotes), and Save changes. Expected: the History tab shows version 2, saved by the person who edited it.
  (November 23, 2026: Richard made the edit. Still to do: someone in Ops makes one, a comment line, signed in as
  themselves, to show that their console access can open and save the document.)
- [x] **4. Show and pull see the edit.**

  ```bash
  cd <your clone> && ./serena aws settings show --env ucb-stage2 && ./serena aws settings pull --env ucb-stage2
  ```

  Expected: `(version 2)`, `  ENV_LABEL=… (test)   (the files here: …)` and `To bring the files here up to date: …`;
  then pull lists `  ENV_LABEL=… (test)   (was …)` and `Updated 1 setting(s) in …/ucb-stage2.local.conf from SSM
  (/serena-stage2/settings/all).`
- [x] **5. A mistake stops before Terraform.** In the console, edit the document again and remove the closing `"`
  from `ENV_LABEL`'s value; save. Then:

  ```bash
  cd <your clone> && ./serena aws plan --env ucb-stage2
  ```

  Expected: ``Line <n> of /serena-stage2/settings/all in SSM: ENV_LABEL's value must be in double quotes, without " $
  ` or \ in it: …``, and no Terraform output. Put the `"` back in the console and save (version 4). Run the plan
  again: the only change is the admin app's label gaining ` (test)` in the task definitions, so the console's edit
  reaches Terraform; don't apply it. (Run it through `tfsummary` to read the plan: 2 to add, 2 to change, 2 to destroy,
  the label's value the only change in the task definitions when your checkout is at the deployed commit.)
- [x] **6. Set changes one line and keeps the comment.** Use `ENV_LABEL`'s value from step 1:

  ```bash
  cd <your clone> && ./serena aws settings set --env ucb-stage2 ENV_LABEL "<the value from step 1>"
  ```

  Expected: `In SSM, account …, the document /serena-stage2/settings/all:`, `  ~ ENV_LABEL=<the value from step 1>
  (was … (test))` and `Write this to SSM? The next deploy uses it. [y/N]`; answer `y`, then `Done. ./serena aws plan
  --env ucb-stage2 shows what it changes.` `set` writes your `ucb-stage2.local.conf` too, so `./serena aws settings
  pull --env ucb-stage2` now says `The files here already match SSM (/serena-stage2/settings/all).` Then
  `./serena aws plan --env ucb-stage2`: no changes. In the console, the document (version 5) still ends with
  `# Checklist 71: an Ops comment`. Remove that line there if you like (version 6).
- [x] **7. The pipeline reads the document.** Start the Deploy workflow for `ucb-stage2` again:

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected: the plan job ends with no changes from the settings (nothing to approve), so the build read the same
  values from the document as before. (November 23, 2026: the plan job ended with no changes and the apply job was
  skipped.)

## 72. Production uses DevOps's wildcard certificate (30 minutes over two pipeline runs, with Ops as reviewers; after merging the pull request; done November 25, 2026, and steps 1, 2 and 7 on December 1, 2026)

What it checks: with `CERTIFICATE_ARN` (D310), the load balancer takes a certificate DevOps already has in ACM, their
wildcard for the campus domain, instead of one Serena requests and DevOps validates with a DNS record. CI checks the
script's side against a stand-in AWS CLI (`backend/tests/test_deploy.py`, from
`test_the_certificate_must_cover_the_domain` on): the name check, a certificate that isn't issued, an ARN in another
region or account, and when Serena's own certificate is deleted. This checks it in production, where Serena's own
certificate was requested but never validated, so the first run deletes it and the second deploys with DevOps's.
Stage 2 keeps its own certificate: its `DOMAIN_NAME` isn't a name the wildcard covers. No IAM policy changes: the
deployer already reads every certificate (`acm:DescribeCertificate`), and deletes only those tagged `project=serena`.

Run the commands from a checkout of `main` that has your `deploy/environments/ucb-prod.local.conf`, signed in:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

- [x] **0. Stage 2 is unchanged.** Start the Deploy workflow for `ucb-stage2` from `main` (production deploys only a
  commit stage 2 has deployed):

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected: "Image repositories and certificate: no changes", and in Serena's plan only the image change (the task
  definitions, for the new commit), nothing on the load balancer's listener. Approve it. (November 25, 2026: as
  expected.)
- [x] **1. DevOps's certificate.** Ask Ops for the wildcard's ARN (or read production's `CERTIFICATE_ARN` with
  `./serena aws settings show --env ucb-prod`), then look at it:

  ```bash
  cd <your clone> && aws acm describe-certificate --profile serena-stage2-deploy --region us-west-2 --certificate-arn <the ARN> --query 'Certificate.[Status,Type,SubjectAlternativeNames]' --output text
  ```

  Expected: `ISSUED`, `AMAZON_ISSUED` (ACM renews it; `IMPORTED` would mean DevOps renew it by hand, so stop and ask
  them) and the wildcard for the campus domain production's `DOMAIN_NAME` is in. (December 1, 2026: `ISSUED`,
  `AMAZON_ISSUED`, the `*.cspace.berkeley.edu` wildcard.)
- [x] **2. A wrong value is refused.**

  ```bash
  cd <your clone> && ./serena aws settings set --env ucb-prod CERTIFICATE_ARN not-an-arn
  ```

  Expected: `CERTIFICATE_ARN must be a certificate's ARN in ACM (arn:aws:acm:<region>:<account>:certificate/<id>).`
  and nothing written. (December 1, 2026: as expected.)
- [x] **3. Set it.**

  ```bash
  cd <your clone> && ./serena aws settings set --env ucb-prod CERTIFICATE_ARN <the ARN>
  ```

  Expected: `  + CERTIFICATE_ARN=arn:aws:acm:us-west-2:…` and `Write this to SSM? The next deploy uses it. [y/N]`;
  answer `y`. Then `./serena aws settings show --env ucb-prod` lists it with no difference from the files here.
- [x] **4. The first run deletes Serena's own certificate.** Ops start the Deploy workflow for `ucb-prod` (from their
  computer or the GitHub page, as before). Expected: "Image repositories and certificate: 0 to add, 0 to change, 1 to
  destroy" (the certificate for production's campus name, still `PENDING_VALIDATION`, or failed if more than 72 hours
  old) and "Serena: not planned this run". A reviewer approves; the apply job ends "The registry is applied. Run the
  deploy again for the rest". (November 25, 2026: as expected.)
- [x] **5. The second run checks DevOps's certificate, and plans the rest.** Ops start the workflow again. Expected:
  "Image repositories and certificate: no changes", no "waits for its DNS validation record", and Serena's first full
  plan. In the plan, the HTTPS listener's `certificate_arn` is the ARN from step 1. A reviewer approves.
  (November 25, 2026: the plan was as expected, but the apply stopped partway, after creating most of the resources:
  WAF refused the parentheses in the Apache address list's description, which only an environment with
  `APACHE_CIDRS` creates, so stage 2 had never tried it. Pull request 248 changed the description and added a test
  that checks every WAF description against WAF's pattern. Production's pipeline then refused that commit until stage
  2 had deployed it, as it should. After stage 2's deploy, production's rerun created the rest, the WAF included.)
- [x] **6. HTTPS answers with the wildcard.** Once Ops have pointed the campus name's record at the load balancer
  (the apply prints its name), from a campus or VPN address:

  ```bash
  cd <your clone> && echo | openssl s_client -connect <production's campus name>:443 -servername <production's campus name> 2>/dev/null | openssl x509 -noout -subject -issuer
  ```

  Expected: the wildcard as the subject and `O=Amazon` in the issuer. Then `curl -s https://<production's campus
  name>/health` answers `ok`. (November 25, 2026: as expected. For about 15 minutes after Ops added the record, the
  campus DNS servers still answered that the name didn't exist, from a cached answer; until then, `curl --resolve
  <production's campus name>:443:<the load balancer's address>` checks the same thing.)
- [x] **7. Nothing left over.** `aws acm list-certificates --profile serena-stage2-deploy --region us-west-2 --query
  'CertificateSummaryList[].[DomainName,Status]' --output text` lists no certificate for production's campus name of
  its own, only stage 2's and DevOps's. (December 1, 2026: none for production's name; stage 2's and DevOps's
  wildcard are there, beside other teams' certificates in the account.)

## 73. A throttled ETL list update waits instead of failing, in production (10 minutes over two days; after merging the pull request)

What it checks: PAHMA's first ETL list update in production (975,167 rows, November 30, 2026) failed three times
with `ThrottlingException`, some 722,000 rows in. DynamoDB takes at most about 1,000 writes a second for one museum,
however the table is billed. The worker's retry finished the update 16 minutes later, but the ETL's Serena step had
already logged `FAILED` and mailed the ETL team. Now the update waits out throttling, up to 5 minutes a batch, and
slows down to what DynamoDB takes (design: The ETL list update, Throttling). The tests check the waits against a
stand-in DynamoDB (`backend/tests/test_servability_update.py`, from `test_waits_out_a_refused_batch` on); only a
large update in AWS throttles for real, so this checks the next one.

- [ ] **1. Deploy stage 2, then production.** Production deploys only a commit stage 2 has deployed. Start the
  Deploy workflow for `ucb-stage2` from `main`, approve it, then the same for `ucb-prod`:

  ```bash
  cd <your clone> && git switch main && git pull origin main && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-prod
  ```

  Expected for each: `Created workflow_dispatch event for deploy.yml at main`. In the plan build's log, only the task
  definitions replaced for the new image and the services updated. Approve the apply.
- [ ] **2. The next nightly run.** The morning after, in the admin app signed in to PAHMA: Past refreshes. Expected:
  that night's refresh **Updated**, and on its page no "What went wrong". On the production ETL server, as the ETL
  account, the last `Serena pahma` line in the museum's Serena step log (`pahma.serena.log`) is `Serena pahma:
  updated`, and the ETL team got no failure email.
- [ ] **3. The next large update.** The next update that writes some hundreds of thousands of rows (another museum's
  first ETL list, once its token is installed; or PAHMA's, if a change to the ETL rewrites most rows). Expected: the
  refresh **Updated**, with no "ETL list update failed" reason, and the ETL's Serena step logs `updated`, not
  `FAILED`. A slow update is fine: a million rows take at least some 17 minutes. If it does fail, the reason says
  which error: `Throttled` means one batch was throttled for more than 5 minutes; note the time and tell Richard.

## 74. The deployer reads the pipeline's plan with the CLI, on ucb-stage2 and ucb-prod (15 minutes, with Ops for step 1; after merging the pull request; done December 1, 2026, but for step 5 on ucb-prod)

What it checks: the plan a reviewer reads is in the plan build's log, in the log group `/pipeline/<env>`. Until now
only the AWS console could show it: the deployer's role got `AccessDenied` on `logs:FilterLogEvents`, and copying the
log from the console into a terminal can be blocked by macOS as a possible attack (the log holds the commands the
build ran). The deployer policy's new statement `PipelineLogsRead` lets it read, and only read, the two pipeline log
groups (`deploy/iam/README.md`, Reading the pipeline's build logs). The Terraform tests check the policy still splits
into three parts within IAM's limit; only the real permission set can show the read works.

- [x] **1. Ops adds the statement to the permission set.** Send Ops the `PipelineLogsRead` statement from
  `deploy/iam/serena-deployer-policy.json`. It belongs in the second of the three parts of the stage 2 deployer's
  permission set (the one with the `Logs` statement); no other statement moves. Expected: Ops says it's applied.
  (December 1, 2026: applied, Jira CS-9537.)
- [x] **2. Read a plan on ucb-stage2.** Find the ID of the latest plan build of ucb-stage2: the end of the console
  link in the plan job's summary, after `:`, or in the plan job's log (`Started the plan build
  pipeline-ucb-stage2-plan:<build ID>`). Sign in as the stage 2 deployer and read it:

  ```bash
  cd <your clone>
  ```

  ```bash
  set -o pipefail; aws logs filter-log-events --profile serena-stage2-deploy --region us-west-2 --log-group-name /pipeline/ucb-stage2 --log-stream-names plan/<build ID> --output json | jq -j '.events[].message' | perl -pe 's/\e\[[0-9;?]*[A-Za-z]//g' | tfsummary
  ```

  Expected: no `AccessDeniedException`; tfsummary shows the build's log, with `== Serena: the plan the reviewer
  reads` and its `Plan:` line (or `No changes`). (December 1, 2026: as expected, for the plan build of November 30's
  deploy of c6cf26a.)
- [x] **3. The same for ucb-prod.** As step 2, with `/pipeline/ucb-prod` and a ucb-prod plan build's ID, and the
  profile `ucb-prod.local.conf` sets (`AWS_PROFILE`). Expected: the same. (December 1, 2026: as expected, for the
  plan build of November 25's deploy of e8df611, read as the stage 2 deployer, the profile production uses until it has
  its own.)
- [x] **4. Still only read.** As the stage 2 deployer:

  ```bash
  aws logs put-retention-policy --profile serena-stage2-deploy --region us-west-2 --log-group-name /pipeline/ucb-stage2 --retention-in-days 365
  ```

  Expected: `AccessDeniedException` (the policy lets the deployer change only `/serena/*` log groups). The command
  sets the retention the group already has, so nothing changes if it is allowed by mistake; then tell Richard.
  (December 1, 2026: refused, `AccessDeniedException`.)
- [ ] **5. The build role's copy.** The pipeline's build role has the same policy, as managed policies made from this
  file. The next `./serena aws pipeline --env ucb-stage2` (and `--env ucb-prod`), run by an admin, updates its second
  part; until then it simply lacks this read, which no build uses. Expected, in its plan: one policy updated in place,
  `pipeline-ucb-stage2-build-2` (and `pipeline-ucb-prod-build-2`), adding `PipelineLogsRead`. (December 1, 2026, on
  ucb-stage2: an Ops administrator ran it; the plan was `0 to add, 1 to change, 0 to destroy`, that one policy, and was
  applied. It also said "GitHub's OIDC provider: the account's own", since Ops now owns the provider. Still to do:
  the same on ucb-prod.)

## 75. Image paths open to anyone, on ucb-stage2, then ucb-prod (30 minutes in each, with Ops as reviewers; after merging the pull request; steps 1 to 7 done on ucb-stage2 December 7, 2026; step 8's steps 1 to 6 on ucb-prod December 15, its step 7 waits for MON-33)

What it checks: with `OPEN_IMAGES=true` (D311), the shared root's load balancer admits anyone, so the webapps load
balancer can redirect a museum's legacy image paths to Serena with a `302` and the browser asks Serena itself. The
listener rules keep `/etl/` to `ETL_CIDRS` and `/admin` to `ADMIN_CIDRS`, so from an address no list has, `/health`
and the image paths answer and `/etl/` and `/admin` get the listener's 403. The Terraform tests check the plan
(`deploy/terraform/shared/tests/shared.tftest.hcl`, run `open_images`); only a deployed environment shows the rules
at work. Ucb-stage2 is the rehearsal for the redirect on webapps-qa; production follows only once it passes, and
production deploys only a commit ucb-stage2 has deployed. No IAM policy changes: the deployer already adds and removes
rules on Serena's security groups. Ops makes the redirect rules themselves, with a test header condition at first; that
is theirs to check, and step 7 is Serena's side of it.

Run the commands from a checkout of `main` that has your `deploy/environments/ucb-stage2.local.conf` (and, for
step 8, `ucb-prod.local.conf`), signed in:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

`./serena aws test` needs `SERENADE_ADMIN_USER` set to a PAHMA admin's username, and asks for the password, where the
CollectionSpace is real, even though the address-rule tests don't sign in:
`SERENADE_ADMIN_USER=<username> ./serena aws test …`. A second computer for the hotspot steps needs the same setup:
the stage 2 deployer's profile, Terraform (the tests read the environment's state), and a
`deploy/environments/ucb-stage2.local.conf` with the line `SETTINGS=ssm`, from which the rest comes from SSM.

- [x] **1. Closed, as before.** On campus or the VPN, the address-rule tests:

  ```bash
  cd <your clone> && ./serena aws test --env ucb-stage2 -k "t106 or t107 or t108"
  ```

  Expected: T106 and T107 pass and T108 skips (your address is admitted). Then from a phone's hotspot, off campus and
  off the VPN, `./serena aws test --env ucb-stage2 -k t108`: `1 passed` (no connection at all). This is the state
  step 3 changes. (December 7, 2026: on campus `2 passed, 1 skipped`; from the hotspot, on a second computer,
  `1 passed`.)
- [x] **2. The setting.** Open ucb-stage2's images in its settings in SSM:

  ```bash
  cd <your clone> && ./serena aws settings set --env ucb-stage2 OPEN_IMAGES true
  ```

  Expected: it shows the old value (`false`, or empty) and the new one, `true`, and asks before saving. Nothing changes
  in AWS until the next pipeline run. (December 7, 2026: set.)
- [x] **3. Deploy.** Start the Deploy workflow for `ucb-stage2` from `main`:

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected, in the plan the reviewer reads: on the load balancer's security group, one rule added,
  `alb_https["0.0.0.0/0"]` (HTTPS from `0.0.0.0/0`), and one destroyed for each address in `APACHE_CIDRS`,
  `ETL_CIDRS` and `ADMIN_CIDRS`; the security group itself, the load balancer and its listener rules unchanged.
  Anything else in the plan comes only from the new image. A reviewer approves it, and it's applied. A run still
  waiting for approval holds every later run for the same environment (one deploy at a time, DP17): cancel it first
  (`gh run cancel <run ID>`), which applies nothing. (December 7, 2026: a run from December 4, its plan waiting for
  approval, held the new one; both were cancelled, nothing applied. The next run, of 78b6753, planned `3 to add, 2 to
  change, 7 to destroy`: `alb_https["0.0.0.0/0"]` added and the five per-address rules destroyed, the web and worker
  task definitions replaced for the new image and the two services updated in place; nothing else. Approved and
  applied.)
- [x] **4. From anywhere.** From the phone's hotspot again, off campus and off the VPN:

  ```bash
  cd <your clone> && ./serena aws test --env ucb-stage2 -k t108
  ```

  Expected: `1 passed`: `/health` answers `ok`, and `/etl/v1/refreshes`, `/admin` and `/admin/` get `403` with
  `Not from this address.` Then `./serena aws status --env ucb-stage2` (from anywhere) prints `Open images: anyone
  reaches the image paths and /health (D311)` under the admitted addresses. (December 7, 2026: from the hotspot,
  `1 passed`, against the new image; `status` showed it, the web and worker services running, and the line.)
- [x] **5. An image path, from anywhere.** Still off campus, with record 001's Blob CSID (`<001>`, section 63: a
  public JPEG whose file is in PAHMA QA; a production Blob has no file there) and Serena QA's campus name
  (`DOMAIN_NAME` in `ucb-stage2.local.conf`), following the redirects:

  ```bash
  curl -sIL https://<Serena QA's campus name>/pahma/imageserver/blobs/<001>/derivatives/Medium/content | grep -iE '^HTTP|^location|^content-type'
  ```

  Expected: `HTTP/1.1 302 Found` with a `location:` on Serena QA's CloudFront address under `/pahma/objects/` (a
  signed address), then `200` with `content-type: image/jpeg`. The first request for a size not cached yet waits for
  Serena's fetch. (December 7, 2026, first try: a production PAHMA Blob CSID, which gets `…/pahma/unavailable.svg`
  on ucb-stage2; it showed the path open but not a file served. Then, with `<001>`, from campus: `302 Found` to a
  signed address under `/pahma/objects/`, then `HTTP/2 200`, `image/jpeg`. The caller's address matters only at the
  load balancer, which the hotspot tries and step 4 showed open; CloudFront has no address rule.)
- [x] **6. Still closed where it must be, on campus.** Back on campus or the VPN:

  ```bash
  cd <your clone> && ./serena aws test --env ucb-stage2
  ```

  Expected: every test passes but T108, which skips (your address is listed), and, on ucb-stage2 with PAHMA QA, T95
  to T98: their sample is the first public image in Serena's servable list, a real PAHMA QA Blob, and PAHMA QA's
  records have no files of their own, so it gets the unavailable image and those four fail at its redirect. Media look
  up for that Blob CSID says why. Serving a file on ucb-stage2 is section 63's run with QA-made records
  (`./serena aws test --env ucb-stage2 --synthetic`). In production every test passes but T108. (December 7, 2026:
  `7 passed, 8 skipped, 4 failed`, the four T95 to T98; Media look up for their sample said Served, every check
  passing, with no cached copy and no image in PAHMA QA, so its fetch finds no file. Step 5 with `<001>` shows a file
  served.)
- [x] **7. The webapps-qa redirect.** Once Ops has added the redirect rule on webapps-qa's load balancer (with its
  `X-Serena-Test: 1` condition), from off campus:

  ```bash
  curl -sIL -H 'X-Serena-Test: 1' https://<webapps-qa's address>/pahma/imageserver/blobs/<001>/derivatives/Medium/content | grep -iE '^HTTP|^location|^content-type'
  ```

  Expected, with record 001's Blob CSID (as in step 5): a `302` to the same path on Serena QA's campus name, a second
  `302` to a signed address under `/pahma/objects/` on Serena QA's CloudFront address, then `200` with
  `content-type: image/jpeg`. Without the header, or before the rule is in place: webapps-qa answers itself, `200`
  with `image/svg+xml`, the legacy imageserver's unavailable picture (on QA it fetches from production
  CollectionSpace, which has no SERENA-TEST records), until Ops removes the condition. (December 7, 2026, before
  Ops added the rule: that `200` and `image/svg+xml`, with the header too.) A request from
  the redirect shows on Serena QA's Past requests page like any other. (December 7, 2026: Richard added the rule,
  with Ops' agreement. With the header, as expected for 001 at Medium, Thumbnail and the original, 003 and 034:
  `200 image/jpeg`; 042: `200 model/x3d+xml`; 011 and 046: Serena's unavailable image, `image/svg+xml`. The query
  string is kept. Without the header: the legacy imageserver, as above. Then the condition was removed, and all of
  them answered the same without the header, while another museum's path stayed on the legacy imageserver.)
- [ ] **8. Production.** Once steps 1 to 7 pass and Richard says production is ready for PAHMA: steps 1 to 6 with
  `--env ucb-prod` (the settings are in SSM there too, so step 2 runs as `ADMIN_PROFILE`) and production's campus name,
  one of PAHMA's real Blob CSIDs in step 5 (expected: a `302` to the file on production's CloudFront address), and the
  Deploy workflow with `-f environment=ucb-prod`, approved by a reviewer from Ops who didn't start the run. Then step 7
  on webapps, with Ops's production rule.
  (December 15, 2026, steps 1 to 6 on ucb-prod, before Ops's redirect, so no visitor depended on the open path yet.
  Step 1: from the VPN `2 passed, 1 skipped` (T108 skipped); from off campus T108 `1 passed`, no connection at all.
  Step 2: set. Step 3: `main` at 6170206, docs only since f0ab6dc, first deployed to `ucb-qa` (the pre-production
  check refused it until then); production's plan, `3 to add, 2 to change, 6 to destroy`: `alb_https["0.0.0.0/0"]`
  added and the four per-address rules destroyed (three campus ranges and the webapps and ETL host), the web and worker
  task definitions replaced for the new build and the two services updated; nothing else. Ops read a summary of the
  load balancer change, approved, and it was applied. Step 4: `status` printed the "Open images" line; from off
  campus, `/health` `200` and `/etl/v1/refreshes`, `/admin` and `/admin/` the listener's `403`, and T108 `1 passed`.
  Step 5: T95 and T96 passed from off campus (a servable PAHMA Blob's signed `302`, then the file), and Blob
  `8a1da80a-cec3-45ec-b59d`'s Medium a `302`, then `200 image/jpeg`. Step 6: on the VPN, `13 passed, 6 skipped` (T92
  to T94, T103 and T104, which change data, skip against a real CollectionSpace; T108, an admitted address). Step 7
  waits for Ops's production rule, MON-33.)

## 76. CORS on the image paths, on ucb-stage2, then ucb-prod (20 minutes in each, with Ops as reviewers; after merging the pull request; steps 1 to 6 done on ucb-stage2 December 7, 2026)

What it checks: every answer on the image paths carries `Access-Control-Allow-Origin: *` (D205): Serena's `302`, and
CloudFront's file or unavailable image after it, so a viewer that reads a file from script (PAHMA's 3D viewer, x3dom)
gets it. Without the header on every hop the browser blocks the response, and the model never loads (MON-57). The unit
tests check Serena's answers and the local stand-in for CloudFront; the Terraform tests check that both response
headers policies have the setting; only a deployed environment shows CloudFront adding it. CloudFront adds CORS headers
only to a request that has an `Origin` header, as a browser's does, so the commands below send one (any origin will
do; `https://example.org` stands for a portal). Below, `<001>` is record 001's Blob CSID and `<044>` record 044's
(section 63; record 044 is the public X3D model).

Run the commands from a checkout of `main` that has your `deploy/environments/ucb-stage2.local.conf`, signed in:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

- [x] **1. Deploy.** Start the Deploy workflow for `ucb-stage2` from `main`:

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected, in the plan the reviewer reads: the two CloudFront response headers policies, `…-files` and `…-static`,
  updated in place, each gaining a `cors_config` (allow origins `*`, methods `GET` and `HEAD`, no credentials, origin
  override); anything else comes only from the new image. A reviewer approves it, and it's applied. (December 7,
  2026, at 8d1bce3: as expected, `Plan: 2 to add, 4 to change, 2 to destroy`: the two policies, and the web and worker
  task definitions and services for the new image; the load balancer, its rules and security groups unchanged.)
- [x] **2. A file.** From anywhere (with `OPEN_IMAGES`, section 75, the image paths answer everyone), with Serena QA's
  campus name (`DOMAIN_NAME` in `ucb-stage2.local.conf`):

  ```bash
  curl -sIL -H 'Origin: https://example.org' https://<Serena QA's campus name>/pahma/imageserver/blobs/<001>/derivatives/Medium/content | grep -iE '^HTTP|^location|^content-type|^access-control'
  ```

  Expected: `302` with `access-control-allow-origin: *` and a `location:` on Serena QA's CloudFront address, then
  `200`, `content-type: image/jpeg` and `access-control-allow-origin: *` again. If the `200` has no
  `access-control-allow-origin`, the response headers policy isn't applied yet: CloudFront takes a few minutes after a
  deploy; try again. (December 7, 2026: as expected, at the first try just after the deploy. Before it, neither answer
  had the header.)
- [x] **3. The 3D model.** The same with `<044>` and the original, `…/blobs/<044>/content` in place of
  `…/derivatives/Medium/content`. Expected: the same two answers, the `200` with `content-type: model/x3d+xml`.
  (December 7, 2026: as expected. CloudFront's `200` for the model also carried the header with `Origin: null`, what
  a browser sends after a cross-origin redirect, and not with no `Origin` at all.)
- [x] **4. The unavailable image.** The same with a Blob CSID no list has, `00000000-0000-0000-0000-000000000000`.
  Expected: `302` to `…/pahma/unavailable.svg`, then `200`, `content-type: image/svg+xml`, both with
  `access-control-allow-origin: *`. (December 7, 2026: as expected.)
- [x] **5. In a browser.** PAHMA's QA Glimmer links to the image server its `IMAGESERVER_URL` names, Serena QA or the
  production legacy imageserver, switched with Glimmer's `ucb_utils/imageserver-switch.sh` (on its server, as
  `ssm-user`). Check which it links to: in the page source of `SERENA-TEST-OBJ-044`'s record, the 3D viewer's
  `<inline url="…">` names Serena QA's campus name. If it names the legacy imageserver's host, switch it first with
  `imageserver-switch.sh new`, load any page, and check with `imageserver-switch.sh status`. Then open the record.
  Expected: the 3D viewer shows the model, a purple box, instead of spinning; x3dom's log on the page says
  `Inline: downloading …/blobs/<044>/content done.` Then, in the browser's developer tools (Console) on any portal
  page:

  ```js
  fetch('https://<Serena QA\'s campus name>/pahma/imageserver/blobs/<001>/derivatives/Medium/content').then(r => console.log(r.status, r.headers.get('content-type')))
  ```

  Expected: `200 image/jpeg`. Before this change it failed with "Failed to fetch" and a CORS error in the Console.
  (December 7, 2026: PAHMA's QA Glimmer linked to the legacy imageserver, so it was switched to Serena QA first. Then
  as expected: x3dom downloaded the model through Serena QA's redirect and drew the box; from the portal's page, a
  `fetch` and an `XMLHttpRequest` of the model both got `200 model/x3d+xml`, and the `fetch` above `200 image/jpeg`.)
- [x] **6. Through webapps-qa.** Once Ops has the redirect rule on webapps-qa's load balancer (section 75, step 7),
  step 2 through webapps-qa:

  ```bash
  curl -sIL -H 'X-Serena-Test: 1' -H 'Origin: https://example.org' https://<webapps-qa's address>/pahma/imageserver/blobs/<001>/derivatives/Medium/content | grep -iE '^HTTP|^location|^content-type|^access-control'
  ```

  Expected: three answers, the webapps load balancer's `302`, Serena's `302` and CloudFront's `200`, each with
  `access-control-allow-origin: *`. If the first has none, a viewer reading from script stops there: the webapps load
  balancer's listener has to add the header (D311, Routing), which is Ops' setting. Note what it shows here and in
  MON-34. PAHMA's QA Glimmer links to production's legacy imageserver or straight to Serena QA, never to webapps-qa,
  so this step is the `curl` check only. (December 7, 2026: Serena's `302` and CloudFront's `200` carried the
  header, the webapps load balancer's `302` none. The load balancer adds it only for a whole listener: turned on, it
  was on all three answers, but also on every other answer from webapps-qa, replacing the apps' own, so it was turned
  off again. See Routing in the design.)
- [ ] **7. Production.** With the next production deploy (the Deploy workflow with `-f environment=ucb-prod`,
  approved by a reviewer from Ops who didn't start the run): steps 1, 2 and 4 with `--env ucb-prod`, production's
  campus name and one of PAHMA's real public Blob CSIDs (Media look up shows one); step 3 with a real public X3D
  record, if PAHMA has one listed; step 5 on PAHMA's production portal once it points at Serena; step 6 on webapps
  with Ops' production rule.
  (December 15, 2026: step 1 was the deploy of December 12, at 38d42b8, which applied CORS. From the VPN with Blob
  `8a1da80a-cec3-45ec-b59d`: step 2, Serena's `302` and CloudFront's `200 image/jpeg`, both with
  `access-control-allow-origin: *`; step 3 with the same Blob's original (`…/content`, no public X3D record checked),
  the same two answers; step 4, the unavailable image's `302` and `200 image/svg+xml`, both with the header. Once
  images were open, step 2 again from off campus, the same. Steps 5 and 6 wait for MON-33.)

## 77. A line break in an image path gets the unavailable image, on ucb-stage2, then ucb-prod (10 minutes in each; after merging the pull request; steps 1 to 3 done on ucb-stage2 December 7, 2026)

What it checks: a path under `/<tenant>/imageserver/` with an encoded line break (`%0a`, alone or in `%0d%0a`) is
refused like any other path Serena doesn't serve: a `302` to the museum's unavailable image, logged as `unknown_path`
(or `bad_csid` when the line break is in the CSID). Before, it got Serena's plain-text `404 Not found.`, and a path
ending in a line break was handled as the path without it (MON-61). The unit tests check every case; this checks a
deployed environment, straight to Serena and through the webapps-qa redirect. Below, `<001>` is record 001's Blob CSID
(section 63).

- [x] **1. Deploy.** Start the Deploy workflow for `ucb-stage2` from `main`:

  ```bash
  cd <your clone> && git switch main && git pull origin main && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected, in the plan the reviewer reads: only the web and worker task definitions replaced for the new image and
  the two services updated. A reviewer approves it, and it's applied. (December 7, 2026: deployed together with audio,
  section 78, at a21dd18, and applied. A second run at the same commit planned no changes, so it had nothing to apply.)
- [x] **2. Straight to Serena QA.** From anywhere, with Serena QA's campus name (`DOMAIN_NAME` in
  `ucb-stage2.local.conf`):

  ```bash
  for p in 'content%0d%0aX:%201' 'content%0a' 'content'; do echo "== $p"; curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' "https://<Serena QA's campus name>/pahma/imageserver/blobs/<001>/$p" | sed -E 's/\?.*/?(signature removed)/'; done
  ```

  Expected: the first two, `302` to `…/pahma/unavailable.svg` on Serena QA's CloudFront address; the last, without a
  line break, `302` to a signed address under `/pahma/objects/`. Before this change the first got `404` and the second
  the signed address. (December 7, 2026: as expected, `302` to the unavailable image for both line breaks, and to a
  signed address under `/pahma/objects/` without one.)
- [x] **3. Through webapps-qa.** With the redirect rule in place (section 75, step 7):

  ```bash
  curl -sIL 'https://<webapps-qa's address>/pahma/imageserver/blobs/<001>/content%0d%0aX:%201' | grep -iE '^HTTP|^location|^content-type|^x:'
  ```

  Expected: the webapps load balancer's `302` to Serena QA, with the line break still encoded (`%0d%0a`) in its
  `location:`, Serena's `302` to `…/pahma/unavailable.svg`, then `200` with `content-type: image/svg+xml`. No line
  starts with `X:`: no answer gained a header from the path. (December 7, 2026: as expected, the three answers, the
  line break still `%0d%0a` in the first `location:`, and no `X:` line.)
- [ ] **4. Production.** With the next production deploy (the Deploy workflow with `-f environment=ucb-prod`,
  approved by a reviewer from Ops who didn't start the run): step 2 with production's campus name and one of PAHMA's
  real public Blob CSIDs (Media look up shows one), and step 3 on webapps once Ops' production rule is in place.
  (December 18, 2026, at 5a0eb77 (section 93, step 7): step 2 with Blob `5c085a4e-bfc7-4721-a1f6`, as expected: both
  line breaks a `302` to `…/pahma/unavailable.svg`, the plain path a `302` to a signed address under
  `/pahma/objects/`. Step 3 waits for MON-33.)

## 78. Audio served, on ucb-stage2, then ucb-prod (30 minutes in each, and an optional 35-minute wait; with Ops as reviewers; after merging the pull request; steps 1 to 8 done on ucb-stage2 December 7 and 8, 2026, step 9 on ucb-prod December 18 and 20)

What it checks: Serena serves audio files, as their original file only (design: Kinds, Audio; D312 to D315; MON-60).
Video is still refused. A browser's `<audio>` player fetches the file from the signed CloudFront address in Range
requests while it plays, which the legacy imageserver's logs never showed, so this section checks that CloudFront
answers them with `206` and the usual headers, and that the file plays. The unit tests check Serena's decisions, the
content types, the size limit and the local stand-in for CloudFront; only a deployed environment shows CloudFront's
answers and a real player. It uses section 63's records in PAHMA QA: `<045>` is record 045's Blob CSID (a public WAV,
listed as audio), `<046>` record 046's (a public MP4, listed as video) and `<047>` record 047's (a WAV whose Media
record isn't approved for web, so not listed). Take the CSIDs from section 63's CSV: Media look up doesn't search by
identification number, and given `SERENA-TEST-045` it answers "Not served: not in the ETL list", since no record has
that CSID.

Run the commands from a checkout of `main` that has your `deploy/environments/ucb-stage2.local.conf`, signed in:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

- [x] **1. Deploy.** Start the Deploy workflow for `ucb-stage2` from `main`:

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected: `Created workflow_dispatch event for deploy.yml at main`. In the plan the reviewer reads, only the web and
  worker task definitions replaced for the new image and their services updated: no Terraform change (the audio
  size limit is a starting value in each museum's configuration, in the image). A reviewer approves it, and it's
  applied. (December 7, 2026: approved and applied, with MON-61's fix in the same image. A second run a few hours
  later planned no changes, so its apply was skipped.)
- [x] **2. Media look up.** In the admin app, signed in to PAHMA, Media look up for `<045>`. Expected: the
  Kind check passes, "audio file"; the sizes table has only the original; the verdict is **Served**, with "Serena
  has no copy yet: the next request fetches it from CollectionSpace and caches it." if no one has asked for it yet.
  The "In Serena" panel has no picture ("No cached copy in Serena" now, "Serena's copy can't be shown" once it's
  cached), and the original's link in the sizes table opens a dialog that says "An audio file: no preview." Then
  `<046>`: **Not served: kind not served**,
  "Serena doesn't serve videos yet: a request gets the unavailable image.", and the Kind check failing, "video: not
  served". Then `<047>`: **Not served: not in the ETL list**. (December 8, 2026: as expected. 045's file was
  already cached, so its "In Serena" panel said "Serena's copy can't be shown", and the sizes table had the original
  only, `audio/x-wav`, 31 KB. 047's Details also showed Approved for web: No.)
- [x] **3. The audio file.** From anywhere (with `OPEN_IMAGES`, section 75, the image paths answer everyone), with
  Serena QA's campus name (`DOMAIN_NAME` in `ucb-stage2.local.conf`):

  ```bash
  curl -sIL -H 'Origin: https://example.org' https://<Serena QA's campus name>/pahma/imageserver/blobs/<045>/content | grep -iE '^HTTP|^location|^cache-control|^content-type|^content-length|^access-control'
  ```

  Expected: `302` with `cache-control: private, max-age=…` (at most 1800), `access-control-allow-origin: *` and a
  `location:` on Serena QA's CloudFront address; then `200` with `content-type: audio/x-wav` (or another type on the
  allowlist: note the one CollectionSpace stored), `content-length` the WAV's size, `cache-control: private,
  max-age=900` and `access-control-allow-origin: *`. The first request may take a few seconds: it's the miss that
  fetches the file. A second run gives the same answers at once. In the admin app's Past requests, the two requests
  show as served, the first from CollectionSpace and the second from the cache. (December 7, 2026: as expected,
  `audio/x-wav`, 32,044 bytes; the first request, the miss, took 0.89 s, the second 0.18 s. The first try that
  evening got the unavailable image, Past requests saying "cspace error": PAHMA QA's storage had lost every test
  record's file. They were uploaded again, which gave each a new Blob CSID. December 8, 2026: Past requests showed
  045's new Blob CSID fetched from CollectionSpace on its first request, then served from the cache.)
- [x] **4. A Range request.** The `206` an audio player gets. Take the signed address from Serena's `302` into a
  shell variable (it works for whoever holds it until it expires, so don't paste it into a ticket or a chat), then
  ask CloudFront for the first kilobyte:

  ```bash
  loc=$(curl -s -o /dev/null -w '%{redirect_url}' https://<Serena QA's campus name>/pahma/imageserver/blobs/<045>/content)
  ```

  ```bash
  curl -s -o /dev/null -D - -H 'Range: bytes=0-1023' -H 'Origin: https://example.org' "$loc" | grep -iE '^HTTP|^content-range|^content-length|^content-type|^cache-control|^access-control'
  ```

  Expected: `HTTP/2 206`, `content-range: bytes 0-1023/<the WAV's size>`, `content-length: 1024`, the same
  `content-type` as step 3, `cache-control: private, max-age=900` and `access-control-allow-origin: *`. Then the same
  with `-H 'Range: bytes=-100'` (the last 100 bytes): `206`, `content-range: bytes <size-100>-<size-1>/<size>`. Then
  `unset loc`. (December 7, 2026: as expected, `content-range: bytes 0-1023/32044`, then
  `bytes 31944-32043/32044`.)
- [x] **5. Refused.** Each of these, with the same `curl -sIL … | grep …` as step 3:
  - `…/blobs/<045>/derivatives/Medium/content` (a derivative of an audio file);
  - `…/blobs/<046>/content` (the video);
  - `…/blobs/<047>/content` (the unapproved WAV).

  Expected for each: `302` to `…/pahma/unavailable.svg` with `cache-control: no-store` and
  `access-control-allow-origin: *`, then `200`, `content-type: image/svg+xml`. In Past requests, Unserved, their
  reasons: no derivatives for kind, kind not served and not listed, in that order. (December 7, 2026: as expected.)
- [x] **6. Playback in a browser.** Make a local page that holds only a player for 045, a file named
  `audio-045.html` with this one line, and open it in Chrome (File › Open File…) with the developer tools' Network
  tab open. A local page is used because a tab at `about:blank` may refuse the player: in one Chrome it had a
  Content-Security-Policy (`media-src blob: data: 'self'`) and required Trusted Types for `innerHTML`.

  ```html
  <!DOCTYPE html><title>045</title><audio controls src="https://<Serena QA's campus name>/pahma/imageserver/blobs/<045>/content"></audio>
  ```

  Press play. Expected: the player shows the recording's length and plays it (record 045 is the generated WAV
  `make-test-media.py` uploaded: listen for what it made). In the Network tab: Serena's `302`, then CloudFront's
  `206`, whose request headers include `Range: bytes=0-`. Drag the player's position to the middle and play: it goes
  on from there (another `206` if the browser didn't have that part yet). Then the same in Safari, which plays media
  only from servers that answer Range requests: it should play too. Also open the address itself in a tab:
  Chrome's own player plays it. Note anything else that happens. (December 8, 2026: as expected in Chrome and
  Safari: a steady tone, 0:02 long, and seeking works; Chrome's Network tab showed Serena's `302`, then CloudFront's
  `206` for `Range: bytes=0-`; Chrome's own player played the address. The `about:blank` tab refused the player, as
  above, hence the local page.)
- [x] **7. After the signed address expires (optional, 35 minutes).** In the Chrome tab of step 6, pause the player,
  leave the tab open 35 minutes (a signed address lives 15 to 30 minutes), then drag the position back to the start
  and play. Expected: it plays; Chrome already has the whole file, which is small, so nothing is asked again. If the
  player shows an error instead, the Network tab shows CloudFront's `403` for a `206` asked after the address expired:
  that's the limit the design accepts for a large recording (D314); reloading the page plays it again. Note which
  happened, and the WAV's size. (December 8, 2026: it played, after more than 35 minutes paused, with no new request
  in the Network tab: Chrome already had the whole WAV, 32,044 bytes. No `403`.)
- [x] **8. Settings.** In the admin app, PAHMA's Settings. Expected: under Size limits, "Largest audio file fetched
  (MB)", 500, the default value. Any size limit an admin changed before this deploy still shows as changed, with its
  value (D315): if none was changed on ucb-stage2, say so here; the unit tests check it. (December 8, 2026: as
  expected. No size limit had been changed on ucb-stage2, only the placeholder image.)
- [x] **9. Production.** With the next production deploy (the Deploy workflow with `-f environment=ucb-prod`,
  approved by a reviewer from Ops who didn't start the run): step 1; steps 3, 4 and 6 with production's campus name
  and one of PAHMA's real public audio Blobs, which this lists (if it lists none, PAHMA has no public audio, and
  steps 3, 4 and 6 wait until it has):

  ```bash
  cd <your clone> && ./serena aws list pahma --env ucb-prod --kind audio --limit 5
  ```

  Then, a few days later, Past requests for PAHMA in production: any refusal of an audio file with "wrong content
  type" or "too large" names a type to add to the allowlist or a limit to raise; note it in MON-60.
  (December 18, 2026, at 5a0eb77 (section 93, step 7): the list showed five public audio Blobs, and more. With
  `6a7dbd1a-80a9-43b3-bbb1`: step 3, Serena's `302` with `cache-control: private, max-age=909` and the CORS header,
  then CloudFront's `200`, `content-type: audio/aac`, 2,681,663 bytes, `max-age=900`, the CORS header; step 4, `206`
  with `content-range: bytes 0-1023/2681663`, then `bytes 2681563-2681662/2681663`; step 6, it played to the end in
  Chrome (CloudFront's `206` in the Network tab) and in Safari. Chrome showed its length as 2:54, Safari as 2:40: a raw
  AAC file has no length in it, so each browser estimates it; the bytes were the same.
  Past requests, read December 21 at 05:09 UTC for the 7 days before: no request of any kind refused with "wrong
  content type" or "too large", so no type to add and no limit to raise. It doesn't count requests by kind, so how
  many audio files were asked for isn't known. MON-60 is resolved.)

## 79. Media look up says an unknown CSID once, locally, then on ucb-qa (10 minutes; before merging the pull request, then after the next deploy; step 3 done on ucb-qa December 9, 2026)

**December 9, 2026.** Step 3 done on ucb-qa (build a77eb976a63a), which took over QA from ucb-stage2 that day
(section 82). Steps 1 and 2 weren't done by hand: T71 and `recalls.test.ts` passed on December 8, before pull request
279 merged, and step 3 checks step 1's expectations on a deployed environment.

What it checks: Media look up, given a CSID that's neither in the ETL list nor in CollectionSpace, says so once and
says that it takes a CSID, a URL or a path, not an identification number. Found on ucb-stage2 on December 8, 2026,
looking up `SERENA-TEST-045` (an identification number, which Media look up reads as a CSID, since a CSID may be any
1 to 64 letters, digits and hyphens): the page said "CollectionSpace has no Blob or Media record with this CSID
either." twice, showed six sizes that all said "not listed" and "never", and a note about the Media record's fields
for a record that doesn't exist. Also, for any look up, the line under the verdict no longer repeats "What the next
refresh will do". serenade's T71 and the admin app's `recalls.test.ts` automate steps 1 and 2.

On the local stack, from this pull request's branch (see "Testing a pull request locally" above), after
`./serena etl pahma`, signed in to PAHMA as `admin` (password `admin`) at http://localhost:5373/admin/, on **Media look
up**:

- [ ] **1. An identification number.** Look up `SERENA-TEST-045`. Expected: **Not served: not in the ETL list**;
  under it, "Check what you looked up: Media look up takes a Blob CSID, a Media CSID, a URL or a path, not an
  identification number. A Media record's CSID is the last part of its address in CollectionSpace."; no Last served or
  First cached and no sizes; under **Serena and CollectionSpace**, only "CollectionSpace has no Blob or Media record
  with this CSID either.", once on the page, with no "What the next refresh will do" and no note about the Media
  record's fields; "Not in CollectionSpace" in the right-hand panel; and no heading under the field.
- [ ] **2. A file Serena lists.** Look up the image's Medium URL that `./serena etl pahma` printed. Expected: as
  before, **Served**, its sizes, the comparison table, "What the next refresh will do: Nothing has changed in
  CollectionSpace since the last refresh." and the note on the Media record's fields. The sentence after "What the
  next refresh will do" appears only once on the page.
- [x] **3. On ucb-qa.** After the next deploy to ucb-qa (ucb-stage2 until December 9, 2026), in the admin app signed in
  to PAHMA: Media look up for `SERENA-TEST-045`, as in step 1. Then for `<046 media>` (record 046's Media CSID,
  section 63; its Blob CSID changed when its file was uploaded again, and the page shows the listed one): **Not
  served: kind not served**, then "Serena doesn't serve videos yet: a request gets the unavailable image.", with no
  line under the verdict box, and "What the next refresh will do: …" once, under the comparison table.
  (December 9, 2026, on ucb-qa: as expected. For `SERENA-TEST-045`: "Not served: not in the ETL list" against refresh
  pahma-2026-12-09-1, the "Check what you looked up" line, no sizes or stamps, CollectionSpace's sentence once with
  no "What the next refresh will do" and no note on the fields, "Not in CollectionSpace", no heading. For record 046:
  the heading "Media SERENA-TEST-046", the verdict as above with no line under it, the Kind check "video: not served",
  "Sizes (6): none served (kind not served) · none cached", "✓ (No differences)", and "What the next refresh will do:
  Nothing has changed in CollectionSpace since the last refresh." once.)

## 80. Media look up says when a failed fetch holds a size back, locally, then on ucb-qa (20 minutes in each, and a 10-minute wait; before merging the pull request, then after the next deploy, with Ops as reviewers; steps 1 to 5 done locally December 8, 2026, steps 6 to 8 on ucb-qa December 9)

What it checks: when a fetch fails in a way that would repeat (cspace error, no file, wrong content type, too large,
not decodable, Media record gone or soft-deleted), the web task that tried remembers it for 10 minutes and answers
with the unavailable image without asking CollectionSpace again. Media look up said "Served… the next request fetches
it" all that time. Now each remembered failure is also written to a new table, fetch failures, and Media look up
reads it, whichever web task answers it: "Not served: <reason>", when the fetch failed, and when Serena asks
CollectionSpace again (design: Image fetch, Remembering a failure; Admin web app, Media look up; MON-64). Found on
ucb-stage2 on December 7, 2026 (section 78, step 3). The unit tests check the table, the look up and the page; only
the local stack and a deployed environment show the table created and the two working together across tasks.

On the local stack, from this pull request's branch (see "Testing a pull request locally" above), after
`./serena etl pahma`, signed in to PAHMA as `admin` (password `admin`) at http://localhost:5373/admin/:

- [x] **1. A file CollectionSpace can't return.** In **Media look up**, look up the image's Medium URL that
  `./serena etl pahma` printed, and note its Blob CSID (`<blob>`) and Media CSID (`<media>`) from the "In Serena"
  panel's Details. Expected: **Served**, "Serena has no copy yet…" (if it says it has a cached copy, pick another
  image from the ETL list). Then leave its Media record with no file in the simulator, and ask for a size Serena hasn't
  cached:

  ```bash
  curl -s -X POST http://localhost:8380/_fake/remove-file/<media>
  ```

  ```bash
  curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://localhost:8300/pahma/imageserver/blobs/<blob>/derivatives/Small/content
  ```

  Expected: `302` to `/unavailable/pahma.svg` (locally, Serena serves the unavailable image itself). (December 8,
  2026: as expected.)
- [x] **2. Media look up, one size.** Look up `/pahma/imageserver/blobs/<blob>/derivatives/Small/content`. Expected:
  **Not served: no file**; "Serena's last fetch of the Small size failed at <time> UTC: a request gets the unavailable
  image without asking CollectionSpace again."; under it, "Serena asks CollectionSpace again for a request after
  <time 10 minutes later> UTC. Past requests shows the failed request."; in the sizes table, Small's Why not is "no
  file, until <that time>". Past requests shows the request Unserved, "no file". (December 8, 2026: as expected,
  failed at 18:43:35 UTC, asked again after 18:53:35 UTC; Past requests had the request, Unserved, no file, Small,
  image.)
- [x] **3. Media look up, every size.** Look up `<blob>`. Expected: **Served, but a fetch failed**, "Serena's last fetch
  of Small failed (no file): a request for it gets the unavailable image. The other sizes are served.", and when
  Serena asks again. Sizes: Small "No", "no file, until …"; the others "Yes". (December 8, 2026: as expected, 5 of
  6 sizes served.)
- [x] **4. After 10 minutes.** Look up the Small path again. Expected: **Served**, "Serena has no copy yet: the next
  request fetches it…" (the memory has expired; the record still has no file, so a request would fail and be
  remembered again). (December 8, 2026: as expected, with no "until".)
- [x] **5. The table.** The app's log has nothing that says "fetch failure not recorded" or "not read":

  ```bash
  ./serena logs web 2>&1 | grep -E 'fetch failure not (recorded|read)'
  ```

  Expected: no lines (press Ctrl-C). (December 8, 2026: none.)

On ucb-qa, after the deploy (planned for ucb-stage2; they waited for ucb-qa, which replaced it, section 82):

- [x] **6. Deploy.** Start the Deploy workflow for `ucb-qa` from `main`:

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-qa
  ```

  Expected, in the plan the reviewer reads: a new DynamoDB table, `<name>-fetch-failures`, with TTL on `expires_at`,
  encrypted with Serena's key and without point-in-time recovery; the web task's policy changed to add the table to
  `TablesReadWrite`; the web and worker task definitions replaced for the new image, and their services updated.
  Nothing else. A reviewer from Ops approves it, and it's applied. (December 8, 2026: on ucb-stage2, at 112b6f9, as
  expected; steps 7 and 8 then waited for ucb-qa. December 9: not run on its own on ucb-qa, which was built from
  `main` after this pull request (section 82, step 4), so its first deploys made the fetch failures table with the
  rest of the environment.)
- [x] **7. A refused fetch, remembered.** Record 040 (section 63: a JPEG 2000 listed as a catalog card) has an original
  Serena always refuses, wrong content type. With its Blob CSID (`<040>`, from section 63's CSV) and Serena QA's
  campus name:

  ```bash
  curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' https://<Serena QA's campus name>/pahma/imageserver/blobs/<040>/content | sed -E 's/\?.*/?(signature removed)/'
  ```

  Expected: `302` to `…/pahma/unavailable.svg`. Then, in the admin app signed in to PAHMA, Media look up for
  `/pahma/imageserver/blobs/<040>/content`. Expected: **Not served: wrong content type**, when the fetch failed (the
  time of your `curl`), and "Serena asks CollectionSpace again for a request after <10 minutes later> UTC." Look it
  up two or three more times: the answer stays the same, whichever of the two web tasks answers it. (December 9,
  2026, on ucb-qa: `302` to `…/pahma/unavailable.svg` at 22:25:45 UTC. Media look up: **Not served: wrong content
  type**, failed at 22:25:45 UTC, asks again after 22:35:45 UTC; the original's Why not "wrong content type, until
  2026-12-09 22:35:45 UTC". The same on a second look up.)
- [x] **8. After 10 minutes.** Look it up again. Expected: no remembered failure; for 040's original, Media look up
  says it's served and the next request fetches it, which then fails again (the code can't tell a wrong content type
  before it asks). Note what it said. (December 9, 2026, after 22:35:45 UTC: **Served**, "Every check passes for the
  original size. Serena has no copy yet: the next request fetches it from CollectionSpace and caches it.", with no
  "until". Not requested again.)

## 81. Serena QA moves to its campus name under DevOps's wildcard, on ucb-stage2 (45 minutes, with Ops as reviewers and for the webapps-qa rule; after merging the pull request; steps 1 to 7 done December 8, 2026; step 8 held)

What it checks: stage 2 moves from the name it was first given to a campus name under DevOps's wildcard certificate,
the one production uses (D310): its load balancer takes the wildcard in place of Serena's own certificate, and the
registry keeps Serena's own certificate, under its old name, until a later deploy deletes it. The unit test checks
the name the registry keeps; only a deploy shows the plan. The load balancer takes one certificate, so the old name
stops working for HTTPS once the deploy applies: its three clients move to the new name right after it, in the same
sitting (steps 3 to 5). Below, `<old name>` is stage 2's present `DOMAIN_NAME`, `<new name>` the campus name, whose
DNS record already points at the load balancer (check with `dig +short <new name>`), and `<001>` record 001's Blob
CSID (section 63).

Run the commands from a checkout of `main` that has your `deploy/environments/ucb-stage2.local.conf`, signed in:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

- [x] **1. Settings.** Read production's `CERTIFICATE_ARN` (DevOps's wildcard, in the same account and region as
  stage 2), then give stage 2 that certificate and the new name, and bring `ucb-stage2.local.conf` up to date:

  ```bash
  cd <your clone> && ./serena aws settings show --env ucb-prod | grep CERTIFICATE_ARN
  ```

  ```bash
  cd <your clone> && ./serena aws settings set --env ucb-stage2 CERTIFICATE_ARN <production's CERTIFICATE_ARN>
  ```

  ```bash
  cd <your clone> && ./serena aws settings set --env ucb-stage2 DOMAIN_NAME <new name>
  ```

  ```bash
  cd <your clone> && ./serena aws settings pull --env ucb-stage2
  ```

  Expected: `settings show --env ucb-stage2` lists both. Nothing in AWS changes until the deploy. (December 8, 2026:
  as expected; the files here already matched SSM. The first two commands can be one, which copies the ARN without
  it being pasted:
  `./serena aws settings set --env ucb-stage2 CERTIFICATE_ARN "$(./serena aws settings show --env ucb-prod | sed -nE 's/^  CERTIFICATE_ARN=([^ ]+).*/\1/p')"`.)
- [x] **2. Deploy.** Start the Deploy workflow for `ucb-stage2` from `main`:

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-stage2
  ```

  Expected, in the plan the reviewer reads: the log says "the load balancer still uses Serena's own certificate. This
  deploy moves it to CERTIFICATE_ARN's"; the registry's certificate is unchanged (not replaced: a replacement means
  the registry was given the new name, and the apply would stop when ACM refuses to delete a certificate in use); the
  HTTPS listener updated in place, its `certificate_arn` changing to DevOps's; the `url` and `load_balancer_url`
  outputs changing to the new name; anything else comes only from a new image. A reviewer approves it, and it's
  applied. (December 8, 2026: as expected, at #284's merge. The registry had no changes, so it was one run, not a
  registry-only one; the plan was 2 to add, 3 to change, 2 to destroy: the listener's certificate, the web and
  worker services updated in place, and their two task definitions replaced for the new image. Applied.)
- [x] **3. The ETL.** On the QA ETL server, as `app_cspace`, in `~/pipeline-config.sh`, set
  `SERENA_BASE_URL="https://<new name>"` (as in `cspace-solr-ucb`'s `pipeline-config-qa.sh`), before the night's ETL
  run. Check with `grep SERENA_BASE_URL ~/pipeline-config.sh`. (December 8, 2026: done, with `sed -i.bak`
  replacing only the old host, before the night's run.)
- [x] **4. PAHMA's QA Glimmer.** On its server, in an SSM session (which starts with `sh` in the SSM agent's own
  folder, so use full paths), as root: in the vhost's active `SetEnv IMAGESERVER_URL` line (the one
  `imageserver-switch.sh status` shows), change `<old name>` to `<new name>`, keeping `/pahma/imageserver`, with
  `sed` after a backup of the vhost; `apache2ctl configtest`; reload Apache and restart the app as
  `imageserver-switch.sh` does (it only switches between the vhost's existing lines, so it can't change a host);
  load any page; and check with `status`: the running app's value names the new name. The script is in the
  deployed app's folder, `~app_cspace/projects/<release>.pahma/ucb_utils/imageserver-switch.sh`, and must run as
  root from that folder (`sudo sh -c 'cd ~app_cspace/projects/<release>.pahma && ucb_utils/imageserver-switch.sh
  status'`): as `app_cspace` it stops at a sudo password prompt. (December 8, 2026: done this way; `configtest`
  said Syntax OK, and `status` showed the restarted app with the new name.)
- [x] **5. The webapps-qa redirect.** Ops (or Richard, with Ops' agreement) changes the host in the action of the
  priority 10 rule on webapps-qa's load balancer (section 75, step 7; MON-34) from `<old name>` to `<new name>`.
  The stage 2 deployer can't: it may change rules only on `serena-*` load balancers. (December 8, 2026: Richard
  changed it with his own SSO profile: `aws elbv2 describe-rules` to save the rule's action to a file, `sed` on the
  host, then `aws elbv2 modify-rule --actions file://…`. Only the host changed; the protocol, port, path, query and
  `302` stayed. The saved action undoes it.)
- [x] **6. Checks.** From anywhere:

  ```bash
  cd <your clone> && curl -s https://<new name>/health; echo; curl -sS -o /dev/null https://<old name>/health
  ```

  Expected: `ok`, then curl refusing the old name with a certificate name error (exit code 60). Then
  through webapps-qa:

  ```bash
  cd <your clone> && curl -sIL https://<webapps-qa's address>/pahma/imageserver/blobs/<001>/derivatives/Medium/content | grep -iE '^HTTP|^location|^content-type'
  ```

  Expected: `302` to `https://<new name>/pahma/imageserver/…`, `302` to Serena QA's CloudFront address, `200`
  `image/jpeg`. In PAHMA's QA Glimmer, a record's images load, and the page source links to the new name. The next
  morning, on the QA ETL server, `grep 'Serena pahma' /cspace/solr_logs/pahma.serena.log | tail -3` shows `updated`
  for the night, and the admin app's Refreshes page shows the refresh. (December 8, 2026: the new name answered
  `ok`, and the old one failed with "no alternative certificate subject name matches", exit code 60. Through
  webapps-qa, with record 001's current Blob CSID (it changed after November 6: make-test-media.py's December 7
  file gives it): `302` to `https://<new name>:443/pahma/imageserver/…` (the `:443` comes from the rule's port, and
  is harmless), `302` to Serena QA's CloudFront address, `200` `image/jpeg`. PAHMA's QA Glimmer shows production
  records, whose Blobs aren't in Serena QA's ETL list: its image links name the new name, and get PAHMA's
  unavailable image (`302` to CloudFront's `unavailable.svg`, `200` `image/svg+xml`); the `200` through webapps-qa above shows a real
  file served. In place of the next morning's check, the night's ETL step was run by hand the same day, once the QA ETL
  configuration named the new name: on the QA ETL server, as the ETL's user, the same script the nightly job runs
  (`serena-refresh.sh pahma`, in the ETL's `common` folder). Its report said `updated`, with the list unchanged (a 0%
  change), and the admin app's Refreshes page showed it as the current refresh.)
- [x] **7. The old certificate.** Start the Deploy workflow for `ucb-stage2` again. Expected: the plan deletes only
  Serena's own certificate (the run that changes only the image repositories and certificate); approved and applied.
  `./serena aws status --env ucb-stage2` still answers on the new name. (December 8, 2026: the run changed only the
  registry, as expected: "Plan: 0 to add, 0 to change, 1 to destroy", the destroyed resource being
  `aws_acm_certificate.app[0]`, the certificate for `<old name>`, which the registry no longer asks for; the image
  repository and its lifecycle policy were unchanged. Approved and applied. The next run's registry plan said "No
  changes". Its plan for Serena replaced only the web and worker task definitions, for the new commit's image (`main`
  had gained this section's first results, a documentation change); approved and applied, and the run's closing
  lines said the environment was deployed at that commit, on `https://<new name>`.)
- [ ] **8. The old name's DNS record.** The new name is a CNAME to the old one. Ask DevOps to point it straight at the
  load balancer (the name ending in `elb.amazonaws.com` that `dig +short <old name>` shows) before the old record is
  removed: removing the old one first would take the new name with it. (December 8, 2026: held. The environment is
  to be rebuilt under a new name, with a new load balancer, so DevOps points the new name straight at that one, once,
  at the rebuild's cutover. December 9, 2026: still held. At the cutover (section 82 step 9) DevOps pointed the old
  name at the new load balancer instead, so the new name still goes through it, and the old name's record stays.)

## 82. Serena QA rebuilt as ucb-qa beside ucb-stage2, then the cutover (about 4 hours of work over a week or so, with Ops; after merging the pull request; steps 1 to 11 done December 8 and 9, 2026)

What it does: QA's environment was built as stage 2, `ucb-stage2`, with resources named `serena-stage2-…`. This section
builds it again as `ucb-qa` (`serena-qa-…`), the name of what it is, beside `ucb-stage2` in the same account and VPC,
carries over what matters by hand, and then moves QA's hostname to it (design: Deploys, QA's name). The hostname doesn't
change, so the ETL, PAHMA's QA portal and the webapps-qa redirect need nothing. `ucb-stage2` keeps serving QA until the
hostname moves, so QA isn't down at any point. Retiring `ucb-stage2` is a later step, about two weeks after the cutover,
with its own pull request.

Below, `<QA hostname>` is QA's campus name (stage 2's `DOMAIN_NAME`), `<qa load balancer>` is `serena-qa`'s load
balancer's DNS name (it ends in `elb.amazonaws.com`), and `<your clone>` a clone of this repository on `main`, after
this pull request is merged, that has your `deploy/environments/ucb-stage2.local.conf`. Run the commands signed in:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

Until Ops makes `rtl-SerenaQaDeployer` (step 3), every `./serena aws` command for `ucb-qa` runs as the stage 2 role
(`serena-stage2-deploy`), which may make `serena-*` resources of any name. Do steps 7 to 9 outside the ETL's nightly
list update (about 22:00 to 22:15 Pacific).

- [x] **1. The GitHub environments** (Settings › Environments; a repository admin): `ucb-qa-plan`, deployment branches
  `main` only, no reviewers; and `ucb-qa`, `main` only, required reviewers `rtl-developers` and `rtl-ops`, "Prevent
  self-review" unchecked (QA allows it, D308). The same rules as `ucb-stage2-plan` and `ucb-stage2`: compare them side
  by side. They come before Ops's step 3, which checks them. (December 8, 2026: made, and compared with stage 2's
  through GitHub's API: the same rules.)
- [x] **2. The settings in SSM.** Bring stage 2's files up to date from SSM, then make `ucb-qa`'s from them:

  ```bash
  cd <your clone> && ./serena aws settings pull --env ucb-stage2
  ```

  ```bash
  cd <your clone> && cp deploy/environments/ucb-stage2.local.conf deploy/environments/ucb-qa.local.conf
  ```

  In `ucb-qa.local.conf`, add the line `AWS_PROFILE=serena-stage2-deploy` (until step 3's role exists, as
  `ucb-prod.local.conf` did before production's role). Don't copy `ucb-stage2.url`: step 8 writes `ucb-qa.url`. Then:

  ```bash
  cd <your clone> && ./serena aws settings push --env ucb-qa
  ```

  Expected: it lists every setting it saves in `/serena-qa/settings/all`, the same values as `./serena aws settings show
  --env ucb-stage2` (`DOMAIN_NAME` is `<QA hostname>` and `CERTIFICATE_ARN` DevOps's wildcard, so there's no certificate
  to validate). `AccessDenied` means the stage 2 role may no longer make `serena-qa-*` names: ask Ops for step 3's role
  before going on. (December 8, 2026: pushed as the stage 2 role, version 1 of the document, the same values as stage
  2's.)
- [x] **3. Ops: the pipeline, and the role.** Ops runs `./serena aws pipeline --env ucb-qa` as the account's
  administrator; its plan adds only `pipeline-ucb-qa-*` resources. Later, whenever they can, Ops makes
  `rtl-SerenaQaDeployer`, a copy of the stage 2 role with `deploy/iam/serena-deployer-policy.json` from `main`, and puts
  the same policy on the stage 2 role (it adds `/pipeline/ucb-qa` to `PipelineLogsRead`). Then check that both GitHub
  environments have their secret and variable (names only):

  ```bash
  cd <your clone> && for e in ucb-qa-plan ucb-qa; do echo "== $e"; gh secret list --repo ets-berkeley-edu/cspace-media-server --env $e; gh variable list --repo ets-berkeley-edu/cspace-media-server --env $e; done
  ```

  Expected: `AWS_ROLE_ARN` and `AWS_REGION` under each. The pipeline command offers to set them with `gh` as whoever
  runs it; if they're missing, a repository admin sets them, each environment's `AWS_ROLE_ARN` the ARN of its role
  (`pipeline-ucb-qa-plan` for `ucb-qa-plan`, `pipeline-ucb-qa-apply` for `ucb-qa`; the pipeline's outputs), and
  `AWS_REGION` `us-west-2`. Without them, step 4's first run fails at the AWS sign-in. (December 9, 2026: Ops made the
  pipeline and answered yes to setting the GitHub secrets: both environments had `AWS_ROLE_ARN` and `AWS_REGION`. Ops
  also made `rtl-SerenaQaDeployer` (its policy split into three, for IAM's size limit), so step 11's profile came
  early. The policy on the stage 2 role is still to come; it's needed only to read `/pipeline/ucb-qa` as that role.)
- [x] **4. The first deploys.** Start the Deploy workflow for `ucb-qa` from `main`:

  ```bash
  cd <your clone> && gh workflow run deploy.yml --ref main -f environment=ucb-qa
  ```

  Expected: the first run makes only the registry (the image repository), as production's first did; start it again for
  the rest. In each plan a reviewer reads, everything is "to add" and nothing names `serena-stage2`. Self- review is
  allowed on QA. Then `./serena aws status --env ucb-qa` shows the web and worker tasks running, PAHMA's two secrets
  "NOT SET" (step 6), the alert email pending (step 10), and "Image delivery: off" (step 5). Nothing reaches the new
  environment yet: its load balancer has no name pointing at it. (December 9, 2026, at 15e67b4: the first run's plan
  was "2 to add, 0 to change, 0 to destroy", the image repository and its lifecycle policy; approved and applied. The
  second built the images and planned "82 to add, 0 to change, 0 to destroy", every name `serena-qa-…` or
  `/serena/qa/…` and none naming `serena-stage2`; approved and applied, and its closing lines named the load balancer
  for DevOps's record.)
- [x] **5. The CloudFront signing key**, in three steps, as on production:

  ```bash
  cd <your clone> && ./serena aws cdn-key --env ucb-qa
  ```

  Expected: "Making the CloudFront signing key …", then "The new signing key … isn't trusted by CloudFront yet: run the
  deploy pipeline for 'ucb-qa', then ./serena aws cdn-key --env ucb-qa again to finish." Run the Deploy workflow for
  `ucb-qa` again (its plan adds the key to the key group), then `cdn-key` again. `./serena aws status --env ucb-qa` then
  says "Image delivery: on; signing keys trusted: …". Until then every file gets the unavailable image. (December 9,
  2026: as expected. The deploy between the two added the public key and the key group, changed the distribution and
  the web service, and replaced the web task definition: "3 added, 2 changed, 1 destroyed", the destroyed one the old
  task definition revision. The second `cdn-key` said Serena signs with the new key within 5 minutes, and `status`
  then said "Image delivery: on; signing keys trusted: serena-qa-20261209160225 (the newest signs)".)
- [x] **6. The secrets**, copied from stage 2 value for value, never shown (PAHMA's CollectionSpace account and its ETL
  tokens, both the current and the previous one, so the ETL's token file doesn't change):

  ```bash
  cd <your clone> && for s in cspace etl-tokens; do aws secretsmanager get-secret-value --profile serena-stage2-deploy --region us-west-2 --secret-id "serena-stage2/pahma/$s" --query SecretString --output text | aws secretsmanager put-secret-value --profile serena-stage2-deploy --region us-west-2 --secret-id "serena-qa/pahma/$s" --secret-string file:///dev/stdin >/dev/null && echo "$s copied"; done
  ```

  Expected: `cspace copied`, `etl-tokens copied`. `./serena aws status --env ucb-qa` then shows no secret "NOT SET".
  (December 9, 2026: as expected; `status` showed both set, changed that day, with 2 web and 1 worker tasks running.)
- [x] **7. The ETL list.** On stage 2's admin app (still on `<QA hostname>`), Refreshes: note the current refresh's ID
  and its file's name. Copy that file from stage 2's bucket (the command finds the account number itself and doesn't
  print it):

  ```bash
  cd <your clone> && aws s3 cp --profile serena-stage2-deploy --region us-west-2 "s3://serena-stage2-pahma-$(aws sts get-caller-identity --profile serena-stage2-deploy --query Account --output text)-us-west-2/servable-list/<refresh ID>/<file name>.gz" ~/Downloads/
  ```

  Upload it as it is (gzipped) through Manual refresh in `serena-qa`'s admin app, reached through `/etc/hosts` as step 8
  explains. Its delta threshold stops it, since the list goes from nothing to about 970,000 rows: override it. Then look
  again at stage 2's Recalls page and Settings page: enter in `serena-qa` any active recall, and any setting changed
  from PAHMA's defaults (none on December 8, 2026). (December 9, 2026: the night's PAHMA ETL list uploaded through
  Manual refresh in `serena-qa`'s admin app that morning. DevOps moved the hostname the same morning (step 9), so the
  admin app was reached by name.)
- [x] **8. Check `serena-qa` before the hostname moves.** `<QA hostname>` still points at stage 2, so for this check
  point it at `serena-qa` on this computer only. Find the load balancer's addresses:

  ```bash
  cd <your clone> && dig +short "$(aws elbv2 describe-load-balancers --profile serena-stage2-deploy --region us-west-2 --names serena-qa --query 'LoadBalancers[0].DNSName' --output text)"
  ```

  Put one of them in `/etc/hosts` as `<address> <QA hostname>` (`sudo` to edit it). `dig` doesn't read `/etc/hosts`;
  macOS's own lookup does, after its cache is flushed:

  ```bash
  cd <your clone> && sudo killall -HUP mDNSResponder; dscacheutil -q host -a name <QA hostname>
  ```

  Expected: `ip_address: <address>`, the one you added. Then:

  ```bash
  cd <your clone> && ./serena aws test --env ucb-qa
  ```

  ```bash
  cd <your clone> && ./serena aws test --env ucb-qa --synthetic
  ```

  Expected: the first saves `<QA hostname>` in `ucb-qa.url` ("Saved … from the state its pipeline applied") and the AWS
  tests pass; the second runs section 63's tests on `ucb-qa`, as it did on `ucb-stage2`. Then sign in to the admin app,
  and open a few PAHMA records with images in PAHMA's QA portal: webapps-qa redirects the browser to `<QA hostname>`, so
  `/etc/hosts` applies there too. Remove the `/etc/hosts` line afterwards. (December 9, 2026, at a77eb97: run after
  the hostname had moved (step 9), so with no `/etc/hosts` line. The AWS tests, signed in to the admin app: 7 passed
  and 8 skipped; T95 to T98 failed as expected, since their sample is a production Blob, which has no file in PAHMA QA,
  so it got the unavailable image. `--synthetic`: 20 passed and 10 skipped; section 63's look up, types and settings
  steps (1 to 14 and 26 to 31) passed. T123 failed and the changes cycle (steps 15 to 25) skipped: 7 of records
  021B to 032B had already been requested on `ucb-qa` after the cutover, so the cycle needs renewed copies (021C …)
  before it can run there; the rename doesn't need it. By hand the same day: PAHMA's QA portal links its images to
  `<QA hostname>`; at 14:35, SERENA-TEST-001's Medium was served (`302` to CloudFront, then `200 image/jpeg`), and three
  ordinary PAHMA QA records got the unavailable image (`302` to `…/pahma/unavailable.svg`, `200 image/svg+xml`), as
  expected, since PAHMA QA's copies of production records have no files. No `serena-qa` alarm email after section 63
  step 13 (the RTL Ops list, checked December 9).)
- [x] **9. The cutover day.** First, export stage 2's audit log from its admin app and keep it with the Jira issue or in
  an RTL-only Drive folder, never in a repository: it names staff. Then Ops (DevOps) points `<QA hostname>` straight at
  `<qa load balancer>`, in place of its CNAME to the name in Ops's own zone (section 81 step 8). Check:

  ```bash
  cd <your clone> && dig +short <QA hostname>
  ```

  Expected: `<qa load balancer>`'s name, then its addresses, with no other name in between. Resolvers that cached the
  old record keep sending requests to stage 2 for up to that record's TTL (at least 7,960 seconds, about 2.2 hours), and
  stage 2 serves them, so its Past requests page goes quiet only after that. Then: a PAHMA image through PAHMA's QA
  portal; and the next morning, the night's ETL list update on `serena-qa`'s Refreshes page. (December 9, 2026: done
  by DevOps that morning, before steps 7 and 8, and differently: `<QA hostname>` is still a CNAME to the name in Ops's
  own zone, and DevOps pointed that name at `<qa load balancer>` (A records, TTL 60), so the change spread within
  minutes and a rollback is as quick. That name now stays, since `<QA hostname>` goes through it (section 81 step 8
  stays held). No audit log export: QA doesn't need it (decided December 9, 2026). Checked the same day: `<QA
  hostname>` answers with `<qa load balancer>`'s addresses, and served a synthetic record's image at 13:17. In place
  of waiting for the night's ETL list update, the ETL's Serena step was run by hand on QA's ETL server the same day at
  16:34, to `<QA hostname>`: refresh `pahma-2026-12-09-2`, 969,419 rows from 759,839 documents of the public core,
  check passed (0 added, removed or changed, delta 0%, 0 problems), updated, so it's the current refresh.)
- [x] **10. Alerts.** When Ops forwards the AWS confirmation email for `serena-qa-alerts` (without clicking it):

  ```bash
  cd <your clone> && ./serena aws confirm-alerts --env ucb-qa
  ```

  Expected: `./serena aws status --env ucb-qa` no longer says "NOT CONFIRMED". (December 9, 2026: not needed.
  `status` already showed the subscription confirmed after step 5: someone on the list confirmed it from the email.)
- [x] **11. After the cutover.** A pull request makes `PREPRODUCTION=ucb-qa` in `ucb-prod.conf`; deploy it to `ucb-qa`
  before any production deploy (until it's merged, production needs each commit deployed to `ucb-stage2` first). Once
  `rtl-SerenaQaDeployer` exists, add a `[profile serena-qa-deploy]` to `~/.aws/config` (a copy of
  `serena-stage2-deploy`'s, with the new role) and remove the `AWS_PROFILE` line from `ucb-qa.local.conf`; check with
  `./serena aws status --env ucb-qa`. (December 9, 2026: the profile came first, once Ops had made the role (step 3),
  and `status` and `settings show` worked as it. The pull request was #291, deployed to `ucb-qa` at a77eb97: the plan
  replaced only the web and worker task definitions, for the new image; approved and applied, and GitHub recorded the
  deployment's success, which production's deploys check. Production's local settings also use the new profile for
  now: `./serena aws status --env ucb-prod` worked as it.)

## 83. Ops's WAF rules in Serena's Terraform, on ucb-qa, then ucb-prod (40 minutes in each, with Ops for the deployer policy and as reviewers; after merging the pull request; MON-71; steps 2 and 3 done on ucb-qa December 10, 2026, step 4 but for its off-campus check, and step 5 December 11; step 4's off-campus check December 15; steps 6 to 9 on ucb-prod December 15, step 8's off-campus check once section 75's step 8 opened production's images; step 1 for both by December 15)

What it does: on December 10, 2026, Ops replaced the rules of QA's web ACL (`serena-qa`) in the console, and asked that
QA and production keep the same ones (D316). This pull request puts those rules in Serena's Terraform, so a deploy keeps
them instead of putting Serena's old ones back: Ops's IP sets (`ucb-ipv4`, `ucb-ipv6`, `cspace_servers`) allowed first,
AWS's six managed rule groups, and a block on any `Host` not ending in `berkeley.edu`. Serena's rate limit, Bot Control
and the Common rule set's body-size exception are dropped, as in Ops's rules. On QA the plan should change nothing in the
WAF, since Ops's console rules are already there; on production it replaces Serena's old rules.

Below, `<your clone>` is a clone of this repository on `main`, after this pull request is merged, with your
`deploy/environments/ucb-qa.local.conf` and `ucb-prod.local.conf`; `<QA hostname>` and `<production hostname>` are the
two campus names. Run the commands signed in:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

Deploy outside the ETL's nightly list update (about 22:00 to 22:15 Pacific).

- [x] **1. The deployer policy (Ops).** The deployer must be allowed to put Ops's IP sets in a web ACL (statement
  `WafOpsIpSets`, the policy's last, in its third part; `deploy/iam/README.md`). Ops updates the third managed policy
  of `rtl-SerenaQaDeployer` from `deploy/iam/serena-deployer-policy.json`, then, as the account's administrator, runs
  the pipeline's Terraform for both environments, so their build roles get it too:

  ```bash
  cd <your clone> && ./serena aws pipeline --env ucb-qa
  ```

  ```bash
  cd <your clone> && ./serena aws pipeline --env ucb-prod
  ```

  Expected: each plan changes only the build role's third deployer policy part (`…-3`), in place. Without this step,
  the deploy in step 7 fails with `AccessDeniedException` on `UpdateWebACL`. (December 10, 2026: not done yet, and not
  needed for `ucb-qa`: its web ACL didn't change (steps 2 and 3), so its deploy made no WAF call. It's needed before
  step 7, which rewrites production's web ACL.) (December 15, 2026: done for both, with MON-77's `Dashboard`
  statement, which is in the same third part. Ops updated `SerenaQaDeployerPolicy-3` and ran the pipeline's Terraform
  for both environments: QA's third part was already at 4,987 characters, and production's went from 4,801 to 4,987,
  in place. Production's `pipeline-ucb-prod-build-3`, read with `aws iam get-policy-version`, has both `WafOpsIpSets`
  and `Dashboard`, and step 7's apply updated the web ACL without an `AccessDeniedException`.)
- [x] **2. The plan on ucb-qa.**

  ```bash
  cd <your clone> && set -o pipefail; ./serena aws plan --env ucb-qa 2>&1 | tfsummary
  ```

  Expected: nothing about `module.waf[0]`, since Terraform now has the rules Ops set in the console. If the plan shows
  the web ACL changing, read its rules: Ops may have changed the console since December 10, 15:10 (`allow-uc` first,
  priorities 0 to 6 and 25). Stop and compare with Ops before deploying. (December 10, 2026, 15:45, from the pull
  request's branch at the same code: "No changes. Your infrastructure matches the configuration." Terraform read Ops's
  three IP sets by name and found the web ACL as it describes it.)
- [x] **3. Deploy ucb-qa.** Actions › Deploy › Run workflow, from `main`, with `ucb-qa`:

  ```bash
  cd <your clone> && ghwatch deploy.yml
  ```

  Expected: the plan job's plan (in the run's log) shows no WAF change, and the apply succeeds. (December 10, 2026, at
  18bf97d: the plan (read with `pipeline-log --env ucb-qa`) changed only the web and worker task definitions and
  services, for the new image; the web ACL appeared only in Terraform's "changed outside of Terraform" note, Ops's
  console edits now matching the code. Approved and applied: 2 added, 2 changed, 2 destroyed; the web service settled
  in 2m26s, the worker in 3m58s.)
- [x] **4. QA still serves, and the Host check works.**

  ```bash
  cd <your clone> && curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' https://<QA hostname>/pahma/imageserver/blobs/<record 001's Blob CSID>/derivatives/Medium/content
  ```

  Expected: `302` to the files' CloudFront address. Then the Host check, by the load balancer's own name:

  ```bash
  cd <your clone> && curl -sk -o /dev/null -w '%{http_code}\n' "https://$(aws elbv2 describe-load-balancers --profile serena-qa-deploy --region us-west-2 --names serena-qa --query 'LoadBalancers[0].DNSName' --output text)/health"
  ```

  Expected: `403`, from WAF (`block-bogus-host`), from off campus. From campus or the VPN, `allow-uc` comes first, so
  expect the app's answer instead (`200`). A timeout means the load balancer doesn't admit your address (`OPEN_IMAGES`
  off): try from campus, where only the `200` is expected. (December 10, 2026, 16:32, from campus: record 001's Medium
  `302` to the files' CloudFront address, signed; the load balancer's own name `200`, since `allow-uc` comes first
  for a campus address. The `403` from off campus, without the VPN, is still to check.) (December 15, 2026, off campus
  and off the VPN, with QA's `OPEN_IMAGES` on: the load balancer's own name `403`, from `block-bogus-host`; and
  `./serena aws test --env ucb-qa` T108 passed (`/health` `200`, `/etl/` and `/admin` the listener's `403`), as did T95
  and T96 (a servable PAHMA Blob's signed `302`, then the file) and T106 and T107. From AWS CloudShell, an AWS
  address, `/health` answered `200`: the anonymous IP list doesn't block AWS's own addresses.)
- [x] **5. The ETL's upload on ucb-qa.** The next morning, the Refreshes page in QA's admin app shows the night's list
  update for PAHMA, passed and updated. A failed upload with `403` in the ETL's mail means blacklight-qa's address is
  no longer in Ops's `cspace_servers`. (December 10, 2026, 16:17, before step 3 and under the same rules: the ETL's
  Serena step run by hand on its server uploaded PAHMA's whole list, 969,419 rows, far over the Common rule set's 8 KB
  body limit; refresh `pahma-2026-12-10-1` passed and updated. The night's run passed too: refresh `pahma-2026-12-10-2`, its list (969,419 rows, 64,368,356
  bytes) received 2026-12-11 06:06:34 UTC, check passed (nothing changed), updated.)
- [x] **6. The plan on ucb-prod.**

  ```bash
  cd <your clone> && set -o pipefail; ./serena aws plan --env ucb-prod 2>&1 | tfsummary
  ```

  Expected: `module.waf[0].aws_wafv2_web_acl.main` updated in place (Serena's old rules out, Ops's in; the same
  rules as QA's), and `module.waf[0].aws_wafv2_ip_set.apache[0]` no longer managed by Terraform but not destroyed
  ("will no longer be managed by Terraform", the old rate limit's list of the Apache hosts). Nothing else about the
  WAF. (The first production apply, December 12, 2026, at 38d42b8, tried to destroy that IP set before changing the
  web ACL, and AWS WAF refused: it stopped there with `WAFAssociatedItemException`, after the image, the new table,
  CORS and the alert subscription were applied, and with Serena's old WAF rules still in place. The `removed` block in
  `deploy/terraform/modules/waf/waf.tf` fixes it; the next plan has only the WAF's two lines above and the new image.)
  (December 15, 2026, at f0ab6dc, the plan job of the deploy pipeline's run: 4 to add, 3 to change, 2 to destroy. The
  web ACL updated in place to Ops's rules and the Apache IP set no longer managed, as expected; besides those and the
  new image (the web and worker task definitions replaced, their services updated), the alert email's subscription
  created, since the earlier one was no longer in AWS, and the new dashboard (`serena-prod`, D328). Before approving,
  the build role's third deployer policy part, `pipeline-ucb-prod-build-3`, was checked to have both `WafOpsIpSets`
  and `Dashboard`, so step 1 is done for production.)
- [x] **7. Deploy ucb-prod.** Only after step 3 (production takes only a commit already deployed to `ucb-qa`). Actions ›
  Deploy › Run workflow, from `main`, with `ucb-prod`, approved by Ops:

  ```bash
  cd <your clone> && ghwatch deploy.yml
  ```

  Expected: the same plan as step 6, applied. (December 15, 2026: approved and applied, the run's three jobs passing.
  Afterwards production's web ACL, read with `aws wafv2 get-web-acl`, was the same as QA's but for its name: the same
  rules in the same order, the same three Ops IP sets, a capacity of 1,280, and the URI path and query string
  redacted in its logs.)
- [x] **8. Production still serves.** Open a few PAHMA images in PAHMA's production portal, and from off campus:

  ```bash
  cd <your clone> && curl -s -o /dev/null -w '%{http_code}\n' https://<production hostname>/health
  ```

  Expected: `200`, and the portal's images load. Visitors off campus now meet the anonymous IP list: one on a
  commercial VPN or a cloud server gets a `403` from WAF instead of the image. WAF's sampled requests in the console
  (web ACL `serena-prod`, the rule `AWS-AWSManagedRulesAnonymousIpList`) show how many are blocked; tell Ops if it's
  more than a few.
  (December 15, 2026, from campus, after step 7: `/health` `200`; PAHMA Blob `8a1da80a-cec3-45ec-b59d`'s Medium a
  `302` to the files' CloudFront address, signed, and followed, `200 image/jpeg`, 93,216 bytes; a CSID that doesn't
  exist, the unavailable image, `image/svg+xml`, 1,312 bytes. From off campus `/health` timed out (`000`): production
  has `OPEN_IMAGES=false` until PAHMA's production redirect (MON-33), so the load balancer admits only its lists, all
  of them in Ops's IP sets, and `allow-uc` passes them before any other rule. The portal still shows the legacy
  imageserver's images, so it tells nothing about Serena yet. The off-campus check, and the anonymous IP list's effect
  on visitors, wait for `OPEN_IMAGES=true`.) (December 15, 2026, later, after section 75's step 8 opened production's
  images: from off campus `/health` `200`, `/etl/v1/refreshes`, `/admin` and `/admin/` `403`, T108, T95 and T96
  passed, and the load balancer's own name `403`, from `block-bogus-host`. QA's WAF logs for December 10 to 15, with
  its images open, showed the anonymous IP list blocking only its hosting-provider part (crawlers), none of its VPN
  and proxy part; production's, once PAHMA's visitors come through MON-33's redirect, are followed up in issue #329.)
- [x] **9. Delete the old Apache IP set.** Terraform left it in AWS (step 6). In the AWS console, signed in to
  production's account: **AWS WAF › IP sets**, region **US West (Oregon)**, open `serena-prod-apache`. Expected: its
  **Associated AWS resources** (or web ACLs) list is empty, since the web ACL now uses only Ops's IP sets. Then
  **Delete**, typing `delete` to confirm. If the list isn't empty, stop: the web ACL still has the old rules, so
  step 7 didn't apply them. Whoever deletes it needs `wafv2:DeleteIPSet` on it: the deployer role has it, Richard's
  profiles may not, so ask Ops if the console refuses.
  (December 15, 2026, with the CLI and the deployer's profile: `serena-prod`'s web ACL didn't refer to
  `serena-prod-apache`; `aws wafv2 delete-ip-set` deleted it, and `list-ip-sets` no longer lists it.)

## 84. The cspace-errors alarm only in production, on ucb-qa, then ucb-prod (20 minutes; after merging the pull request; D317, with MON-71; done December 15, 2026)

What it does: in QA, Serena's CollectionSpace is PAHMA QA, which lacks most of the production files QA's readers ask for,
so the `serena-qa-cspace-errors` alarm (20 or more `cspace_error` in 15 minutes) fired again and again on December 10,
2026 and emailed Ops about what is expected there. Its actions were turned off by hand that evening
(`aws cloudwatch disable-alarm-actions`). This pull request creates that alarm only where `CSPACE_ERRORS_ALARM=true`,
which only `ucb-prod.conf` sets (D317). Every environment keeps the metric (`Serena/<env>`, `CollectionSpaceErrors`).
Until this is deployed to QA, a QA deploy from an older commit turns the alarm's actions back on.

Below, `<your clone>` is a clone of this repository on `main`, after this pull request is merged, with your
`deploy/environments/ucb-qa.local.conf` and `ucb-prod.local.conf`. Run the commands signed in:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

- [x] **1. The plan on ucb-qa.**

  ```bash
  cd <your clone> && set -o pipefail; ./serena aws plan --env ucb-qa 2>&1 | tfsummary
  ```

  Expected: one destroy, `module.core.aws_cloudwatch_metric_alarm.unserved["cspace-errors"]`, and nothing else
  about alarms or metric filters (the metric filter `serena-qa-cspace-errors` stays). (December 11, 2026: the
  pipeline's plan for 6276088, approved and applied with step 2.)
- [x] **2. Deploy ucb-qa.** Actions › Deploy › Run workflow, from `main`, with `ucb-qa`:

  ```bash
  cd <your clone> && ghwatch deploy.yml
  ```

  Expected: the apply succeeds with that one destroy. (December 11, 2026, 05:12 UTC, at 6276088: the alarm destroyed,
  and the task definitions replaced for the new image; 2 added, 2 changed, 3 destroyed. Later QA deploys, 3f77ccc and
  840e922, had nothing more to do to alarms.)
- [x] **3. QA has no cspace-errors alarm, and its other alarms still email.**

  ```bash
  cd <your clone> && aws cloudwatch describe-alarms --profile serena-qa-deploy --region us-west-2 --alarm-name-prefix serena-qa --query 'MetricAlarms[].[AlarmName,ActionsEnabled]' --output text
  ```

  Expected: six alarms, none named `serena-qa-cspace-errors`, each `True`. (December 11, 2026, 20:33 UTC, at 840e922:
  `cspace-refused`, `cspace-unavailable`, `internal-errors`, `web-5xx`, `web-down` and `worker-down`, each `True`.)
- [x] **4. The plan on ucb-prod.**

  ```bash
  cd <your clone> && set -o pipefail; ./serena aws plan --env ucb-prod 2>&1 | tfsummary
  ```

  Expected: no change to `serena-prod-cspace-errors` or any other alarm. Production then takes the commit with its next
  pipeline deploy, as usual; nothing more to do there. (December 12 to 15, 2026: production's pipeline deploys, from
  38d42b8 on December 12 to 6170206 on December 15, changed no alarm; `serena-prod-cspace-errors` stays.)

## 85. The cspace error dialog on Past requests, locally, then on ucb-qa (30 minutes locally, 30 on ucb-qa; before merging the pull request, then after the next deploy; MON-74; steps 7 to 10 done on ucb-qa December 11, 2026, step 11 not reachable there yet)

What it checks: on Past requests, "cspace error" opens a dialog with what CollectionSpace answered (the call, its
status, how long it took, and the first line, type, length and fingerprint of its answer), where the request came from
(the referring site's host, the client's family, whether it came through a museum's Apache host or to Serena's own
address, the request ID, the build and the web task), what else the range's lines say about the file, and a button
that checks with CollectionSpace now (design: Admin web app, The Past requests page; D318 to D320). The unit tests
check each piece; only a deployed environment shows the load balancer's request ID, the web task and whether a
museum's Apache host passes the browser's `Referer` on.

On the local stack, from this pull request's branch (see "Testing a pull request locally" above), after
`./serena etl pahma`, signed in to PAHMA as `admin` (password `admin`) at http://localhost:5373/admin/:

- [ ] **1. A size CollectionSpace answers with a 500.** In **Media look up**, look up the image's Medium URL that
  `./serena etl pahma` printed, and note its Blob CSID (`<blob>`) and Media CSID (`<media>`) from the "In Serena"
  panel's Details. Then make the simulator answer that Media record's Medium with a 500 until told otherwise:

  ```bash
  curl -s -X POST http://localhost:8380/_fake/fail -H 'Content-Type: application/json' -d '{"path": "/media/<media>/blob/derivatives/Medium/content", "status": 500, "times": 0}'
  ```

  Ask for the Medium as a browser on a portal would, then for the Thumbnail, then for the Medium again:

  ```bash
  curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' -H 'Referer: https://portal.example.edu/search?q=findme' -A 'Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0' http://localhost:8300/pahma/imageserver/blobs/<blob>/derivatives/Medium/content
  ```

  ```bash
  curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8300/pahma/imageserver/blobs/<blob>/derivatives/Thumbnail/content
  ```

  ```bash
  curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' -A 'curl/8.7.1' http://localhost:8300/pahma/imageserver/blobs/<blob>/derivatives/Medium/content
  ```

  Expected: `302 /unavailable/pahma.svg` for each Medium, and `302` for the Thumbnail (served).
- [ ] **2. The request that asked CollectionSpace.** In **Past requests** (Refresh if the lines aren't there yet),
  hover over the older "cspace error": it reads as a link, like the Blob CSID beside it. Click it. Expected: a dialog
  titled "cspace error" with "from CollectionSpace"; under **What CollectionSpace answered**, "The file, after the
  Media record's check passed", `GET /cspace-services/media/<media>/blob/derivatives/Medium/content`, "500 Internal
  Server Error, after <a fraction of a second> s", "no content type, 0 bytes", First line "(empty)" (the simulator's
  500 has no body), no Fingerprint, "Tries 1", and "Remembered until" 10 minutes after the request, "(1 in this
  list)". Under **The request**: the time and "Medium", the path, the Media record, Linked from
  `https://portal.example.edu` (its host only: no `/search` or `findme`), Client "Firefox", Came in through "Serena's
  own address", and no Request ID or web task (local). Under **Around it**: "Thumbnail: served <time> (fetched from
  CollectionSpace)", and "This Media record: 2 in the last 24 hours (1 asked, 1 from memory)".
- [ ] **3. The remembered one.** Dismiss it, and open the newer "cspace error". Expected: "remembered"; "Serena didn't
  ask CollectionSpace this time…"; The failed request with the first request's time and **Open it**; "CollectionSpace
  answered then: 500 Internal Server Error for the file: (empty)"; Client "a script (curl)", "No referring site…".
  **Open it** shows step 2's dialog.
- [ ] **4. Check with CollectionSpace now.** Click **Check with CollectionSpace now**. Expected, in a moment: "Only
  Medium still fails, and the other sizes answer: CollectionSpace's Medium derivative of this file is probably missing
  or damaged. CollectionSpace staff can usually make it again."; Media record "200 OK: exists, not deleted; changed
  <time>"; Blob record "200 OK: exists"; Sizes with Medium **500** and the others 200. Click it again at once.
  Expected: "This file was just checked. Try again in <n> seconds." Then clear the simulator's failure:

  ```bash
  curl -s -X DELETE http://localhost:8380/_fake/fail
  ```

  Wait 10 seconds and click it again. Expected: "CollectionSpace answers everything now: the error has passed. Serena
  asks again on the first request after it stops remembering the failure." (or, after the 10 minutes, "…the next
  request is fetched."). Nothing new in the audit log.
- [ ] **5. Other reasons and the export.** On Past requests, no other reason is a link, and **Export CSV** has the same
  columns as before (time, outcome, reason, path, kind, cache, signed link).
- [ ] **6. Nothing personal in the log.** The search term and the whole User-Agent aren't in the app's log:

  ```bash
  ./serena logs web 2>&1 | grep -cE 'findme|Gecko/20100101'
  ```

  Expected: `0` (press Ctrl-C if it waits).

On ucb-qa, after the deploy that brings this pull request (PAHMA QA lacks most production files, so a real Blob from
the ETL list gets a cspace error there: section 63 and the PAHMA QA notes):

- [x] **7. A cspace error through the museum's webapps address.** In a browser, open a page of a PAHMA QA portal (or
  any page on another site), and from it open an image's URL on PAHMA QA's webapps address, so the browser sends a
  `Referer`; for example, in Chrome's console on the portal's page,
  `location.href = 'https://<webapps address>/pahma/imageserver/blobs/<Blob CSID>/derivatives/Small/content'` (a size
  not asked for in the last 10 minutes, so Serena asks CollectionSpace). Then, in the admin app signed in to PAHMA,
  Past requests, open that request's "cspace error". In QA and production the webapps load balancer redirects image
  URLs to Serena's campus name with a `302` (D311), and the browser then asks Serena itself. Expected: Came in through
  "Serena's own address"; Linked from the portal's host (scheme and host only), which the browser keeps across the
  redirect; a Request ID like `Root=1-…`; "web task <ID>, build <the deploy's build>". "A museum's Apache host (the
  legacy webapps address)" appears only where an Apache host reverse-proxies to Serena, which neither does; if it
  ever does, note whether Linked from survives it, for MON-73. (December 11, 2026, 20:51 UTC, at 840e922: from
  `portal-qa`'s page, a Small Blob the webapps address redirected; "Serena's own address", Linked from
  `https://portal-qa.hearstmuseum.berkeley.edu`, Chrome, a new request ID, build 840e922a5fac; "Around it" listed the
  Medium's cspace error a few minutes before, and the fingerprint 4 times in 24 hours.)
- [x] **8. The same through Serena's own address.** Open the same image's URL on Serena QA's campus name from a page
  that links to it. Expected: Came in through "Serena's own address", Linked from that page's host, a different
  Request ID. (December 11, 2026: a request from `portal-qa` at 14:06:40 UTC, build 3f77ccce1049, a Medium; a `500`
  after 0.558 s, "Index failed…", fingerprint `5ce12a82`; Linked from `https://portal-qa.hearstmuseum.berkeley.edu`,
  Chrome, "Serena's own address", web task and request ID shown.)
- [x] **9. Find the request in CloudWatch by its ID.** Copy the Request ID (⧉) and search the app's log group for it:

  ```bash
  cd <your clone> && aws logs filter-log-events --profile serena-qa-deploy --region us-west-2 --log-group-name <the app's log group> --start-time $(( ($(date +%s) - 3600) * 1000 )) --filter-pattern '"<request ID>"' --query 'events[].message' --output text | head
  ```

  Expected: the "unserved" line and the fetch's warning ("CollectionSpace answered the fetch with an error"), with the
  same `request_id`. QA's log group is `/serena/qa/web`. (December 11, 2026, step 8's request, searched between 14:00
  and
  14:15 UTC: both lines with its request ID; the "unserved" line with `referrer` (the host only), `client`, `route`
  `direct` and `build`; nothing personal.)
- [x] **10. Check with CollectionSpace now, on QA.** In the dialog, click **Check with CollectionSpace now**. Expected:
  for a file missing from QA's storage, "Every size still fails: the file itself is probably missing or damaged in
  CollectionSpace's storage." with each size's status. (December 11, 2026, 20:42 UTC, on step 8's request: "Every size
  still fails…"; the Media record and the Blob's record `200`; Thumbnail, Small, Medium, OriginalJpeg and original
  `500`, FullHD `404`.)
- [ ] **11. A cspace error logged before this deploy.** In Past requests, choose **Last 24 hours** (or **Last 7
  days**) and open a "cspace error" from before the deploy's time. Expected: the dialog's title says "logged before
  the details"; it says "This request was logged before Serena began recording what CollectionSpace answered and
  where a request came from, so only the request itself is known"; there's no **What CollectionSpace answered**
  section, and no Linked from, Client, Came in through or Request ID under **The request**, only the time, size and
  path, and "web task <ID>"; **Around it** has the other sizes and the museum's count; and **Check with CollectionSpace
  now** works as in step 10. A cspace error from after the deploy still opens the full dialog of step 7. (December 11,
  2026: not reachable on QA. The table lists the newest 10,000 lines of the range (D107), and at 14:06 UTC nearly 10,000
  cspace errors came from `portal-qa` within seconds, so even Last 7 days listed only lines logged after the details
  began (3f77ccc, 07:29 UTC). The unit tests of #304 cover it; try again once newer requests push that burst out.)

## 86. Past requests starts a new range or filter on the first page, on ucb-qa (5 minutes; after the next deploy; MON-75; done on ucb-qa December 11, 2026)

What it checks: on Past requests, choosing another range, Outcome or Reason returns the table to page 1, so a page kept
from a longer range can't show "No requests match" under counts that show requests. A Refresh keeps the page. The unit
test (`admin/src/__tests__/requests.test.ts`) checks each case; this checks it in QA's admin app, signed in to PAHMA.

- [x] **1. A new range.** In **Past requests**, choose **Last 7 days**, set **Items per page** to 100 and go to the
  last page (`>|`). Then choose **Last hour**. Expected: the pager starts at "1-…", and the table lists the last
  hour's requests (if the counts show any), or "No requests match" only when the counts show none. The address no
  longer has `page=`. (December 11, 2026, 22:36 UTC, at ccc879f: from page 100 of Last 7 days (9901-10000 of
  10000), Last hour went to page 1, `page=` gone; QA had no requests that hour (Served 0, Unserved 0), so "No requests
  match" was right. Again from page 100, **Last 24 hours** went to page 1 with requests listed (1-100 of 10000), `page=`
  gone. Opening an address with `page=100` still opened page 100.)
- [x] **2. A filter.** Go to page 2 or later of a range with more than one page, and choose an **Outcome** or a
  **Reason**. Expected: page 1 of the filtered lines. (December 11, 2026: on page 3 of Last 24 hours (201-300),
  Outcome **Unserved** went to page 1, 1-100 of 9987, `page=` gone.)
- [x] **3. Refresh keeps the page.** On page 2 or later, click **Refresh**. Expected: still that page, with the numbers
  read again. (December 11, 2026: on page 3 of Unserved, Refresh read the log again (Read 22:37:05 then 22:37:31 UTC)
  and stayed on page 3, 201-300 of 9987.)

## 87. The AWS tests serve a SERENA-TEST record on ucb-qa (10 minutes; after merging the pull request; done on ucb-qa December 15, 2026)

What it checks: on QA, T95 to T98 (a file request's signed address, its delivery and CloudFront's cache, a bad
signature refused, the bucket only through CloudFront), T101 (Past requests lists it as served, a cache hit) and T102
(Media look up says served and cached) take SERENA-TEST-001's Medium as their sample, not the first public image in
Serena's servable list: that is a production PAHMA QA Blob, which has no file in PAHMA QA, so they failed at its
redirect to the unavailable image (December 14, 2026, on ucb-qa at 6c2cbcc: `5 failed, 6 passed, 8 skipped`, T90 for
the alert email and T95 to T98; once T95 to T98 passed, T101 and T102 failed the same way). Elsewhere they keep the
servable list's sample. Nothing is deployed for this: the change is only in the tests.

- [x] **1. Without the script's path, the six skip.** Signed in to QA's AWS account (`aws sso login --sso-session
  berkeley`), from the repository:

  ```bash
  cd <your clone> && SERENADE_ADMIN_USER=<a PAHMA admin> ./serena aws test --env ucb-qa -rs -k "t95 or t96 or t97 or t98 or t101 or t102"
  ```

  Expected: `6 skipped`, each saying to set `SERENADE_TEST_MEDIA_SCRIPT`. (December 14, 2026: not run on ucb-qa; the
  fixture was called with QA's settings and no script path before the pull request, and it skipped with that reason.)
- [x] **2. With it, they pass.**

  ```bash
  cd <your clone> && SERENADE_ADMIN_USER=<a PAHMA admin> SERENADE_TEST_MEDIA_SCRIPT=<absolute path to make-test-media.py> ./serena aws test --env ucb-qa
  ```

  Expected: T95 to T98, T101 and T102 pass (T101 waits up to 5 minutes for Logs Insights). Every other test as
  before: T90 fails until the alert email is confirmed (`./serena aws confirm-alerts --env ucb-qa`). If T95 still gets
  `…/pahma/unavailable.svg`, look up `<001>` in **Media look up**: an uncached Medium whose file PAHMA QA lost (found
  December 7, 2026) gets `cspace error` until its file is uploaded again and the next ETL run lists it; the
  synthetic-record tests (section 63) need the same. (December 15, 2026, on ucb-qa at ac1838a, deployed by the
  pipeline: `15 passed, 4 skipped`. T95 to T98, T101 and T102 passed, and T90 too, the alert email confirmed (#317).
  The skips: T92 to T94, simulator only, and T108, run from the VPN. T101 and T102 had failed at sign-in earlier that
  day from an off-campus address, outside the admin app's allowed addresses; on campus they passed.)

## 88. The CloudWatch dashboard, on ucb-qa, then ucb-prod (30 minutes, plus Ops's policy update; after merging the pull request; MON-77)

What it does: each environment gets a CloudWatch dashboard, `serena-<env>` (D328). At the top, an alarm widget
shows the state of each of the environment's alarms (six in QA, seven in production, which also has `cspace-errors`).
Below it are graphs of the app's healthy tasks, its answers (requests, 4xx, 5xx), the app's and the worker's CPU, and
the unserved requests by reason. `./serena aws status` prints the dashboard's link. The dashboard only reads metrics
and sends nothing. The deployer needs a new statement, `Dashboard`, the policy's last, in its third part
(`deploy/iam/README.md`). Without it, the deploy fails to create the dashboard, and once the dashboard exists, a plan
fails to read it.

Below, `<your clone>` is a clone of this repository on `main`, after this pull request is merged, with your
`deploy/environments/ucb-qa.local.conf` and `ucb-prod.local.conf`. Run the commands signed in:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

- [ ] **1. The deployer policy (Ops).** Ops updates the third managed policy of `rtl-SerenaQaDeployer` (and of
  production's deployer permission set) from `deploy/iam/serena-deployer-policy.json`. This is the same part that
  section 83's step 1 changes (`WafOpsIpSets`), so a single update covers both. Then, as the account's administrator,
  Ops runs the pipeline's Terraform for both environments, so that their build roles get the statement too:

  ```bash
  cd <your clone> && ./serena aws pipeline --env ucb-qa
  ```

  ```bash
  cd <your clone> && ./serena aws pipeline --env ucb-prod
  ```

  Expected: each plan changes only the build role's third deployer policy part (`…-3`), in place.
- [ ] **2. The plan on ucb-qa.**

  ```bash
  cd <your clone> && set -o pipefail; ./serena aws plan --env ucb-qa 2>&1 | tfsummary
  ```

  Expected: one add, `module.core.aws_cloudwatch_dashboard.main`, and no change to any alarm. Other changes may come
  from commits merged since QA's last deploy.
- [ ] **3. Deploy ucb-qa.** Go to Actions › Deploy › Run workflow, choose `main` and `ucb-qa`, then watch the run:

  ```bash
  cd <your clone> && ghwatch deploy.yml
  ```

  Expected: the apply succeeds and creates the dashboard. If it fails with `AccessDenied` on `cloudwatch:PutDashboard`,
  the build role doesn't have step 1's statement yet.
- [ ] **4. The status prints the link.**

  ```bash
  cd <your clone> && ./serena aws status --env ucb-qa
  ```

  Expected: after the `Alarms:` line, a line
  `Dashboard: https://us-west-2.console.aws.amazon.com/cloudwatch/home?region=us-west-2#dashboards/dashboard/serena-qa`.
- [ ] **5. The dashboard shows the alarms and the graphs.** Open that link, signed in to QA's AWS account.

  Expected: the **Alarms** widget lists six alarms (`serena-qa-web-down`, `-worker-down`, `-web-5xx`,
  `-internal-errors`, `-cspace-refused`, `-cspace-unavailable`), each with its state (normally OK). Below it:
  - **Healthy app tasks** shows the app's task count (2 while QA runs).
  - **App answers** and **CPU (%)** show lines for the last few hours.
  - **Unserved requests, by reason** (renamed December 30, 2026: section 116) has four series. `cspace_error` usually has
    the most points in QA (PAHMA QA lacks most production files), and it has no alarm there (D317).

  A graph with no data in a quiet period is fine.
- [ ] **6. A plan reads the dashboard with your own sign-in.**

  ```bash
  cd <your clone> && set -o pipefail; ./serena aws plan --env ucb-qa 2>&1 | tfsummary
  ```

  Expected: no changes. An `AccessDenied` on `cloudwatch:GetDashboard` means your permission set doesn't have step 1's
  statement yet.
- [ ] **7. Production.** Run steps 2 to 6 with `ucb-prod`. The pipeline deploy of production is approved by a
  reviewer, as usual.

  Expected: the same results, with seven alarms in the widget (`serena-prod-cspace-errors` too), and the link ending
  in `serena-prod`.

## 89. The placeholder image from a Media record, a Blob or an upload (20 minutes locally before merging; then 30 on ucb-qa and 15 on ucb-prod; MON-81; steps 9 to 14 done on ucb-qa, 15 and 17 on ucb-prod and 16 on the QA portal December 16, 2026)

What it checks: decisions D329 to D333 of December 16, 2026. On Settings, an admin chooses where the museum's
placeholder image comes from: a Media record, a Blob, or an image they upload. One is in use at a time. A source that
won't do is refused, and the picture in use stays. The backend's `tests/test_placeholder.py`, the admin app's
`settings.test.ts` and serenade's T35, T156 and T157 check the same on every run; these steps are the look by eye.

**Before merging, locally.** `<your clone>` is a clone on the pull request's branch. Make a test image first: any JPEG
or PNG of your own with nothing personal in it, at least 2,000 pixels wide.

```bash
cd <your clone> && ./serena down && ./serena up && ./serena etl pahma
```

Open http://localhost:5373/admin/ and sign in to PAHMA as `admin` (password `admin`, the simulator's synthetic
account). Keep this address open in another tab, and reload it where a step says "the picture":
http://localhost:8300/pahma/imageserver/blobs/59a733dd-d641-4e1a-8552/derivatives/Medium/content

- [ ] **1. Nothing chosen yet.** Open **Settings** and scroll to **Placeholder image**. Expected: "none: the generic
  picture", "default value". The picture is the generic lock and "Image restricted".
- [ ] **2. A Blob.** Click **Change**, choose **A Blob in CollectionSpace**, type `59a733dd-d641-4e1a-8552` (the hint
  shows the same CSID), give a reason and click **Save**. Expected: the dialog closes, the row says "Blob" with the
  CSID and a grey thumbnail, with no warning. Reload the picture: the simulator's grey image.
- [ ] **3. An older Blob without every size.** Change it to the Blob `8d7c6b5a-4938-4271-8f6e`, which the simulator has
  without a Small or a FullHD. Expected: a blue note, "CollectionSpace has no Small or FullHD of this image, so Serena
  made them from the original.", and a warning that it isn't the Blob the ETL lists. In the picture's address, put
  `Small`, then `FullHD`, in place of `Medium`: each shows the image.
- [ ] **4. A Blob that isn't there.** Change it to the Blob `9f9f9f9f-0000-4000-8000-000000000000`. Expected:
  "CollectionSpace has no Blob with this CSID." under the field, and the dialog still open. Click **Cancel**: the row
  and the picture are as step 3 left them.
- [ ] **5. An upload.** Click **Change**, choose **An image I upload** and pick your test image. Expected: it's shown in
  the dialog before anything is sent. Give a reason and click **Save**. Expected: the row says "Uploaded image" with
  the file's name, type, size in pixels and KB or MB, the time, and its thumbnail. Reload the picture: your image.
- [ ] **6. Files it refuses.** Click **Change** and pick an SVG, or a text file renamed to `.png`. Expected: "Choose a
  JPEG or a PNG image." for the SVG at once; for the renamed file, on **Save**, "This file isn't a JPEG or a PNG
  image.". Click **Cancel**: your image is still in use.
- [ ] **7. A Media record.** Change it to the Media record `9e8d7c6b-5a49-4382-9170-6f5e4d3c2b1a`. Expected: the row
  says "Media record", the CSID and "Media Placeholder", and the picture is the grey one again.
- [ ] **8. Use default, and the audit log.** Click **Use default**, give a reason and confirm. Expected: "none: the
  generic picture", and within a minute the picture is the lock again. On **Audit log**, expect one `placeholder_image`
  line for each save (none for a refused one), with the source before and after, the reason, and for the upload its
  file name, type, size and SHA-256.

**On ucb-qa, after merging and deploying it.** The deploy also gives the app's role access to `placeholder/*` in each
museum's bucket. PAHMA QA has no files for production's Blobs, so this uses SERENA-TEST-033 (section 63): look up its
Media CSID on **Media look up** to find its Blob CSID. Sign in to QA's admin app, for PAHMA, from a campus address or
the VPN. "The picture" is now QA's URL for `59a733dd-d641-4e1a-8552`, in each of Thumbnail, Small, Medium and FullHD.

- [x] **9. Note what's there.** Write down the Placeholder image row as it is now. Expected: what was chosen last, and
  its picture still served. T122 (step 14) leaves "Media record" with 033's CSID; anything else was an admin's choice
  since. (December 16, 2026, at 0c0dfbc: an uploaded image, PAHMA's own "Image restricted" picture, chosen at 22:36 UTC
  after the deploy; before it, 033's Media record, kept by the deploy.)
- [x] **10. A Blob, so can Serena's account read Blobs?** Change it to 033's Blob CSID. Expected: it's saved, with a
  warning that it isn't the Blob the ETL lists, and every size shows 033's picture within a minute. (December 16, 2026:
  saved in about 3 seconds, with that warning; every size was 033's, byte for byte. Serena's account can read Blobs.)
  If the dialog says "CollectionSpace refused to let Serena's account read this Blob", the account's role lacks read
  access to Blobs: note it on MON-81, and use an upload instead.
- [x] **11. A Blob with no file.** Change it to `59a733dd-d641-4e1a-8552`. Expected: refused with the reason, since QA
  lacks the Blob or its file; the row still says 033's Blob. (December 16, 2026: "Its original file can't be served
  (cspace error), so the setting wasn't changed."; the row unchanged.)
- [x] **12. An upload through the load balancer.** Upload your test image (more than 8 KB). Expected: it's saved, and
  every size shows it within a minute. A 403 page instead means AWS WAF refused the body: your address isn't in Ops's
  IP sets (design, AWS WAF). Note the address's network, not the address, on MON-81. (December 16, 2026: a 119 KB JPEG,
  2,400 by 1,600 pixels, saved in about 3 seconds; every size showed it within a minute.)
- [x] **13. QA's own address.** Open QA's Medium URL for `59a733dd-d641-4e1a-8552` in a browser. Expected: your test
  image. The QA portal can't show it: since December 16, 2026 it loads its images from Serena production, so it shows
  production's placeholder (step 16). (December 16, 2026: QA's Medium URL showed the test image, 1,000 by 667 pixels.)
- [x] **14. Put it back.** Change it to 033's Media record, which T122 needs. Expected: its picture within a minute.
  If step 9 found something else, put that back after T122. Then run section 63's T122, which checks the setting by
  its new name:

  ```bash
  cd <your clone> && ./serena aws test --env ucb-qa --synthetic -k t122
  ```

  Expected: 1 passed. (December 16, 2026: every size was 033's again, byte for byte, and T122 passed at 0c0dfbc. The
  uploaded picture from step 9 wasn't put back, so QA stays on 033's Media record.)

**On ucb-prod, after the production deploy.** Sign in to production's admin app, for PAHMA. (December 16, 2026: the
Deploy workflow for `ucb-prod` at 0c0dfbc, the commit QA had. Its plan replaced the web and worker task definitions for
the new image, updated both services, and added one statement to the web role's policy, `UploadedPlaceholders`, for
`placeholder/*` in PAHMA's bucket only. Approved and applied at 00:34 UTC on December 17: 2 added, 3 changed,
2 destroyed, with no errors in the plan's or the apply's log.)

- [x] **15. PAHMA's own picture.** Change the Placeholder image to the Blob `59a733dd-d641-4e1a-8552`. Expected: it's
  saved, with the blue note that Serena made Small and FullHD, and no warning. If the account can't read Blobs, upload
  the museum's "Image restricted" picture instead. (December 16, 2026, after the production deploy of 0c0dfbc: the row
  says "Blob" with that CSID and the museum's picture as its thumbnail, and every size serves it.)
- [x] **16. The portal shows it.** On a PAHMA portal that loads its images from Serena production, open an Object
  whose image is restricted. Expected: the museum's "Image restricted" picture in the results and on the Object's page.
  The QA portal does since December 16, 2026. PAHMA's public portal still loads them from the legacy image server, so
  it shows Serena's picture only once it's switched to Serena. (December 16, 2026, on the QA portal: the picture, in
  the results and on an Object's page.)
- [x] **17. The alert.** On **Alerts**, acknowledge "The placeholder image isn't set" if it's there. Expected: it
  doesn't come back after the next day's refresh. (December 16, 2026: the 25 waiting, raised daily before the deploy,
  acknowledged after step 15. Production's next refresh, `pahma-2026-12-16-1`, in at 05:53 UTC on December 17, didn't
  raise it again: no alerts banner, so PAHMA has no unacknowledged alert.)

**If the version before this one must be deployed again:** first choose a Media record or **Use default** for every
museum. The older version can't read a Blob or an upload as the source, and while one is stored it ignores all of that
museum's changed settings.

## 90. The admin app says when a new version is deployed (10 minutes on ucb-qa, over two deploys; MON-92; done on ucb-qa December 18, 2026)

What it checks: decision D334 of December 16, 2026. An admin app tab opened before a deploy keeps running the old code
until it's reloaded. Now the page says that Serena admin has changed since it was loaded, with a Reload button. The
backend's `tests/test_admin.py` and the admin app's `version.test.ts` check the same on every run; these steps are the
look by eye, in a real deploy.

It takes two deploys: a tab opened before the first one has no code to notice it with. The second can be any later
deploy that changes something in `admin/`.

- [x] **1. Deploy this change to ucb-qa,** through the pipeline as usual. Expected: the plan changes only the new
  image's task definitions and what uses them. (December 18, 2026, 00:22 UTC: `deploy-run --env ucb-qa` deployed
  35a4723, with MON-73's #344 and #345; the apply was "2 added, 2 changed, 2 destroyed": the web and worker task
  definitions replaced and their services updated, nothing else.)
- [x] **2. Each answer names the app's script.**

  ```bash
  curl -sS -D - -o /dev/null https://<QA's address>/admin/v1/museums | grep -i x-serena-app
  curl -sS https://<QA's address>/admin/ | grep -o '/admin/assets/index-[^"]*\.js'
  ```

  `<QA's address>` is the host name of QA's admin app. Run it from a campus address or the VPN. Expected:
  `x-serena-app: /admin/assets/index-<hash>.js`, then the same path from the page. (December 18, 2026, 00:3x UTC, on
  ucb-qa, at 35a4723: `x-serena-app: /admin/assets/index-Co4qqRKm.js`, and the page's script the same path.)
- [x] **3. No notice on an up-to-date page.** Open QA's admin app in a new tab, sign in to PAHMA and open **Settings**.
  Expected: no line saying Serena admin has changed. Leave this tab open, and don't reload it, until the next deploy.
  (December 18, 2026, Past requests signed in to PAHMA QA: no notice. Step 4 needs a tab opened before the next deploy
  that changes `admin/`: open one again before that deploy if this one is gone.)
- [x] **4. The notice, after the next deploy that changes `admin/`.** Go back to the tab from step 3 (sign in again if it
  asks; don't reload). Expected: within a minute, a blue line under the app bar: "Serena admin has changed since this
  page was loaded. Reload the page to use the version Serena serves now. Anything you haven't saved will be lost.",
  with **Reload**. While the deploy is still replacing the web tasks, the line may come and go. (December 18, 2026,
  01:19 UTC, on ucb-qa: the tab opened at 00:57 UTC on PAHMA QA's Settings, running `index-Co4qqRKm.js`, showed the
  line with **Reload** once the deploy of 7ebf9b1 (#348, a one-line wording fix in the admin app) served
  `index-Bwz2EQR5.js`; still signed in.)
- [x] **5. Reload.** Click **Reload**. Expected: the same page loads again, still signed in, without the line. (December
  18, 2026: Settings again, signed in, no line; the page runs `index-Bwz2EQR5.js`, the script `x-serena-app` names,
  and the app bar reads 7ebf9b19fd88.)

## 91. Where Past requests come from: top referring sites and requests by client, locally, then on ucb-qa (15 minutes locally, 15 on ucb-qa; before merging the pull request, then after the next deploy; MON-73; done locally December 17 and on ucb-qa December 18, 2026, step 8's filter not reachable there)

What it checks: Past requests shows where the range's requests came from (design: Admin web app, The Past requests
page, Where requests come from; mockup version 72): **Top referring sites** and **Requests by client** cards below By
day and Most requested, a **From** column in the table, **Referring site** and **Client** filters, and the three origin
columns in the CSV export. The unit tests (`backend/tests/test_requests_log.py`, `admin/src/__tests__/requests.test.ts`)
check each piece with the local stand-in for Logs Insights; only a deployed environment runs the two new Logs Insights
queries (`ispresent(route)`, `isblank(referrer)`), so steps 7 and 8 matter most.

On the local stack, from this pull request's branch (see "Testing a pull request locally" above), after
`./serena etl pahma`, signed in to PAHMA as `admin` (password `admin`) at http://localhost:5373/admin/:

- [x] **1. Requests from a few places.** Take the Blob CSID (`<blob>`) of the image whose URL `./serena etl pahma`
  printed. Ask for its Thumbnail as a browser on a portal, as a browser on another site, as a crawler, and as a script,
  and for a Blob nobody has, from the portal:

  ```bash
  curl -s -o /dev/null -w '%{http_code}\n' -H 'Referer: https://portal.example.edu/search?q=findme' -A 'Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/131.0 Safari/537.36' http://localhost:8300/pahma/imageserver/blobs/<blob>/derivatives/Thumbnail/content
  ```

  ```bash
  curl -s -o /dev/null -w '%{http_code}\n' -H 'Referer: https://collections.example.org/item/1' -A 'Mozilla/5.0 (Macintosh; rv:133.0) Gecko/20100101 Firefox/133.0' http://localhost:8300/pahma/imageserver/blobs/<blob>/derivatives/Thumbnail/content
  ```

  ```bash
  curl -s -o /dev/null -w '%{http_code}\n' -A 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)' http://localhost:8300/pahma/imageserver/blobs/<blob>/derivatives/Thumbnail/content
  ```

  ```bash
  curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8300/pahma/imageserver/blobs/<blob>/derivatives/Thumbnail/content
  ```

  ```bash
  curl -s -o /dev/null -w '%{http_code}\n' -H 'Referer: https://portal.example.edu/' -A 'Mozilla/5.0 Chrome/131.0' http://localhost:8300/pahma/imageserver/blobs/00000000-0000-4000-8000-000000000000/derivatives/Medium/content
  ```

  Expected: `302` for each (the first four served, the last the unavailable image). (Done by Claude on the local stack
  from the pull request's branch, December 17, 2026, before merging #344: as written.)
- [x] **2. Top referring sites.** In **Past requests**, **Last hour** (Refresh if the requests aren't there yet).
  Expected: below By day and Most requested, **Top referring sites** lists `portal.example.edu` with 2 requests (1
  served, 1 unserved, "not listed 1"), `collections.example.org` with 1, and **No referring site** with 2 (the
  crawler and the script), each count higher by any requests of your own in the last hour. Hovering over
  `portal.example.edu` shows
  `https://portal.example.edu`; no site is a link; no `/search` or `findme` anywhere. The note under the table says
  these are requests that reached Serena, not page views. (Done by Claude on the local stack from the pull request's
  branch, December 17, 2026, before merging #344: as written: `portal.example.edu` 2, `collections.example.org` 1, No
  referring site 2; no link, no `findme`.)
- [x] **3. Requests by client.** Expected, beside it (or below it, on a narrow window): **Chrome** (Browser) with 2
  requests, 0 with no referring site; **Firefox** (Browser) 1; **Googlebot** (Crawler) 1, 1 with no referring site;
  **a script (curl)** (Script) 1, 1 with no referring site. Hovering over Chrome's Unserved count (1)
  shows "not listed 1". The Requests column of each card adds up to the Served and Unserved totals at the top. (Done
  by Claude on the local stack from the pull request's branch, December 17, 2026, before merging #344: as written:
  Chrome 2, Firefox 1, Googlebot 1, a script (curl) 1; the cards side by side only on a wide window.)
- [x] **4. The From column and the filters.** Expected: the table's **From** column shows each request's site (or "no
  referring site") with its client under it. Choose **Referring site** `https://portal.example.edu`. Expected: only
  the portal's two requests, and the address has `site=https%3A%2F%2Fportal.example.edu`. Choose **Client**
  `Chrome` too: the same two. Choose **Referring site** "No referring site" and **Client** "Any": the other requests.
  Then choose **Last 24 hours**. Expected: both filters back to "Any", the table on page 1. (Done by Claude on the
  local stack from the pull request's branch, December 17, 2026, before merging #344: as written; a new range cleared
  both filters.)
- [x] **5. The export.** Choose **Referring site** `https://portal.example.edu` again and click **Export CSV**.
  Expected: a file with the columns time (UTC), outcome, reason, path, kind, cache, signed link, referring site,
  client, route; two rows (the served Thumbnail and the unserved Medium), each with `https://portal.example.edu`,
  `Chrome` and `direct`. With no filter, the crawler's row has an empty referring site and `Googlebot`. (Done by
  Claude on the local stack from the pull request's branch, December 17, 2026, before merging #344: as written, read
  through the export's address with each filter.)
- [x] **6. Nothing personal in the log.** As in section 85 step 6:

  ```bash
  ./serena logs web 2>&1 | grep -cE 'findme|Gecko/20100101'
  ```

  Expected: `0` (press Ctrl-C if it waits). (Done by Claude on the local stack from the pull request's branch,
  December 17, 2026, before merging #344: as written: `0` in the web log and its log file.)

On ucb-qa, after the deploy that brings this pull request, signed in to PAHMA:

- [x] **7. The new queries in Logs Insights.** Open **Past requests**, **Last 24 hours**, then **Last 7 days**.
  Expected: each loads without an error (a failed query would say "A query of the log ended failed…"); **Top referring
  sites** lists the QA portals' hosts (for example `portal-qa.hearstmuseum.berkeley.edu`) and **No referring site**;
  **Requests by client** lists browsers and, most likely, crawlers or scripts, with types. In each card, the Requests
  column adds up to the Served and Unserved totals at the top. If it doesn't, the difference is probably how Logs
  Insights groups a line without a `referrer` or `client` field: note both totals. (December 18, 2026, 00:35 UTC, on
  ucb-qa, at 35a4723: Last 24 hours had no requests; Last 7 days loaded without an error, Top referring sites
  `portal-qa.hearstmuseum.berkeley.edu` 37,472, No referring site 230, Not recorded 539; Requests by client Chrome
  37,474 (2 with no referring site), a script (Python) 199, a script (curl) 29, Not recorded 539. Each card adds up to
  38,241, the Served 190 and Unserved 38,051 at the top; no link.)
- [ ] **8. Not recorded.** If the range reaches back before MON-74's deploy to QA (December 11, 2026, 07:29 UTC), each
  card ends with **Not recorded**, and those requests' From says "not recorded"; choosing **Client** "Not recorded"
  lists only them. If the range doesn't reach back that far, note that, and that every line has an origin. (December
  18, 2026: each card ended with Not recorded (539 in Last 7 days). The filter isn't reachable on QA, as in section 85
  step 11: the table's newest 10,000 lines all date from December 11, 14:07 UTC or later, so none is not recorded and
  the Client filter offers no Not recorded. The unit tests cover it.)
- [x] **9. A request of your own.** From a QA portal's page, open an image as in section 85 step 7, then Refresh
  Past requests (**Last hour**). Expected: the portal's host in Top referring sites and in that request's From, with
  your browser's family under it. (December 18, 2026, 00:36:32 UTC: from `portal-qa`'s home page, a Thumbnail of a
  SERENA-TEST record on Serena QA, served; after Refresh, Last hour listed it with From
  `portal-qa.hearstmuseum.berkeley.edu` / Chrome, in both cards and in today's row of Referring sites and clients.)

## 92. Referring sites and clients over time, locally, then on ucb-qa (10 minutes locally, 20 on ucb-qa; before merging the pull request, then after the next deploy; MON-73; done locally December 17 and on ucb-qa December 18, 2026)

What it checks: the second part of MON-73 (design: Daily request counts, Where requests came from, and Referring
sites and clients, on the page; mockup version 72). Each day's count now keeps the day's 20 referring sites with the
most requests (the rest as Other sites) and its requests by client. The worker adds them to days it counted before
this change while the log still holds them, and Past requests has a **Referring sites and clients** card below
**From the cache or CollectionSpace**. The unit tests (`backend/tests/test_request_counts.py`,
`admin/src/__tests__/originCounts.test.ts`) check the counting, the adding, the sums and the card. Only a deployed
environment runs the worker's two new Logs Insights queries and has days counted before this change, so steps 4 to 8
matter most.

On the local stack, from this pull request's branch (see "Testing a pull request locally" above), after
`./serena etl pahma` and section 91's step 1 (the requests from a portal, another site, a crawler and a script),
signed in to PAHMA as `admin` (password `admin`) at http://localhost:5373/admin/. Locally the worker can't read the
web container's log, so it stores nothing, and the card has only today's row, read from the log:

- [x] **1. Collapsed.** In **Past requests**, below **From the cache or CollectionSpace**, expect **Referring sites and
  clients**, collapsed, with one line: "Since <today>: <n> requests", "most from portal.example.edu (<share>)", "no
  referring site <share>", and "browser … · crawler … · script …". Hovering over `portal.example.edu` shows
  `https://portal.example.edu`; nothing in the card is a link. (Done by Claude on the local stack from the pull
  request's branch, December 17, 2026, before merging #345: as written: "Since Dec 17, 2026: 5 requests", most from
  portal.example.edu (40%), no referring site 40%, browser 60% · crawler 20% · script 20%.)
- [x] **2. Sites.** Click its title. Expect a **Sites** / **Clients** switch and a **Day** / **Week** / **Month** /
  **Year** switch, **Week** chosen, and one row, this week "(so far)": its requests, then `portal.example.edu`,
  `collections.example.org`, Other sites, and No referring site, each count with its share of the row. No Not
  recorded column (every line on the local stack has its origin). (Done by Claude on the local stack from the pull
  request's branch, December 17, 2026, before merging #345: as written.)
- [x] **3. Clients, and the address.** Click **Clients**, then **Day**. Expect the columns Browser, Crawler, Script,
  Other, None sent; "On this day: Chrome … · Firefox … · Googlebot … · a script (curl) …" under the table; and
  `origins_view=clients&origins=day` in the address. Reload: the card is still open, on Clients by day. Click
  **Refresh** at the top: the row reads again with the rest of the page. (Done by Claude on the local stack from the
  pull request's branch, December 17, 2026, before merging #345: as written: "On this day: Chrome 2 · a script (curl)
  1 · Firefox 1 · Googlebot 1"; still open on Clients by day after a reload; Refresh read the row again.)

On ucb-qa, after the deploy that brings this pull request, signed in to the QA deploy profile:

- [x] **4. The worker adds origins to the days it counted before.** Within a minute or two of the new worker task
  starting, expect one "requests counted" line per museum, with `days` 0 and `origins_added` 28, or 27 within the
  hour after midnight UTC (fewer for a museum whose days the old worker hadn't all counted, which then shows them under
  `days`):

  ```bash
  aws logs filter-log-events --profile serena-qa-deploy --region us-west-2 --log-group-name /serena/qa/worker --start-time "$(( $(date +%s) - 1800 ))000" --filter-pattern '"requests counted"' --query 'events[].message' --output text | tr '\t' '\n'
  ```

  Expect no "requests not counted" line. If there is one, its error says why (for example, a query Logs Insights
  refused): note it. (December 18, 2026, 00:19:47 UTC, the new worker's first loop: `"days": 0, "origins_added": 27,
  "first": "2026-11-20", "last": "2026-12-16"`, no "requests not counted". 27, not 28: within the hour after midnight
  UTC the day just ended isn't countable yet.)
- [x] **5. A day's item.** For a day after December 11, 2026 (when QA began recording where requests come from), with
  requests:

  ```bash
  aws dynamodb get-item --profile serena-qa-deploy --region us-west-2 --table-name serena-qa-request-counts --key '{"pk":{"S":"pahma"},"sk":{"S":"<YYYY-MM-DD>"}}' --output json | jq '.Item | {hits, misses, counted_at, origins_at, sites, clients}'
  ```

  Expect `counted_at` unchanged from before the deploy and `origins_at` the deploy's time, `sites` with the QA
  portals' hosts (at most 20 by name, then `(other sites)`, `(none)`) and `clients` with families. For a day before
  December 11, expect `(not recorded)` for most of the day's requests. (December 18, 2026, for 2026-12-11:
  `counted_at` 2026-12-12T01:00:02 as before, `origins_at` 2026-12-18T00:19:44; `sites` portal-qa 37,459, `(none)` 2,
  `(not recorded)` 560; `clients` Chrome 37,461, `(not recorded)` 560: both 38,021.)
- [x] **6. The card's weeks.** In **Past requests**, open **Referring sites and clients**, **Sites**, **Week**. Expect
  the weeks since the counts began, newest first; the weeks before December 11 mostly **Not recorded**; the weeks
  after with the QA portals' hosts as columns. The totals line starts "Since Dec 11, 2026" (or the first day QA
  recorded an origin), and "not recorded: …" counts the rest. (December 18, 2026: weeks W46 (from Nov 12) to W51, W46
  to W49 empty; W50 portal-qa 37,471 (97%), No referring site 2, Not recorded 1,216 (3%); W51 so far 229. Totals:
  "Since Dec 11, 2026: 37,702 requests", most from portal-qa (99%), not recorded 1,216. Clients by week: Chrome 37,474
  · a script (Python) 199 · a script (curl) 29.)
- [x] **7. The sums.** For the latest whole week, the row's Requests should equal the counts card's Served plus
  Unserved for the same week (**From the cache or CollectionSpace**, **Week**). A small difference means lines came
  in after the day was counted: note it. (December 18, 2026: W51 229 = 168 served + 61 unserved; W50 38,689 = 525 +
  38,164.)
- [x] **8. A restart adds nothing.** Stop the worker's task (the service starts another). Expect no "requests counted"
  line from the new task: every day has its count and its origins. (December 18, 2026: the worker restarted with `aws
  ecs update-service --force-new-deployment` at 00:38 UTC; the new task logged "worker started" at 00:40:15, and no
  "requests counted" by 00:45, when the log since 00:15 held only the deploy's worker start (00:19:44), its count
  (00:19:47) and the new start.)

## 93. PAHMA's production cutover: the checks before, the redirect, and the first day (about 2 hours over two days, with Ops for the redirect rule; MON-33)

What it checks: that production is ready to take PAHMA's image requests from the legacy imageserver, and then the
move itself (design: Migration, step 3; `deploy/README.md`, Adding a museum, steps 8 to 10; `docs/testing.md`, scheme
8). The move is MON-33: one redirect rule that Ops adds on the webapps host's load balancer, sending
`/pahma/imageserver/*` to the same path on Serena production with a `302`. It's the rule rehearsed on QA in section
75's step 7 (MON-34). Serena's side was opened to anyone in section 75's step 8 (December 15, 2026). Image URLs don't
change, and the other museums stay on the legacy imageserver, which keeps running. Going back is Ops deleting the rule.

Steps 1 to 8 change nothing a visitor sees. Do them on the day of the move or the day before, after the latest deploy of
production. Step 9 redirects only requests with a test header, so visitors don't notice it either. Step 10 is the first
that any visitor can notice (from then on, every PAHMA image request goes to Serena). Choose a time when Ops can delete
the rule quickly if needed: not late on a Friday, and not just before the campus winter closure.

Below, `<your clone>` is a clone of this repository on `main`, with your `deploy/environments/ucb-prod.local.conf`;
`<production's campus name>` is production's `DOMAIN_NAME`, and `<the webapps host>` is the public name that PAHMA's
portal links its images to. `./serena aws test` needs `SERENADE_ADMIN_USER` (section 75). Run the commands signed in:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

**Before the redirect: production itself.**

- [x] **1. Production runs main's latest build.**

  ```bash
  cd <your clone> && ./serena aws status --env ucb-prod
  ```

  Expected: `Image:` starts with the short commit `git log -1 --format=%h` gives on `main`; the web and worker
  services running; `Open images: anyone reaches the image paths and /health (D311)`; `Image delivery: on`; no
  secret `NOT SET` under PAHMA; and `Alarms: on`, with no `firing:`. If the image is older, deploy production first
  (`deploy-run --env ucb-qa`, then `--env ucb-prod`).
  (December 18, 2026: as expected, `Image: 5a0eb7726ccf`, the pipeline's deploy approved by Ops that morning (the
  latest commit with code; `main` was at f1f213b, which only added this section); web running 2 of 2, worker 1 of 1;
  open images, image delivery on, PAHMA's CollectionSpace account and ETL token set, `Alarms: on`, none firing.)
- [ ] **2. Alerts reach someone.** In the same output, expect `Alert email: <the Ops list>`, without `NOT CONFIRMED`.
  `none` or `NOT CONFIRMED` means nobody gets production's alarm emails (MON-76: Ops unsubscribed once because QA sent
  too many). Stop here until it's fixed: resubscribe with `./serena aws confirm-alerts --env ucb-prod` and the link
  from AWS's email, then check again. Ask Ops to confirm that their list still delivers the alerts to them, since after
  the move these alerts are the first sign that PAHMA's images are failing.
  (December 18, 2026: `Alert email:` the Ops list, without `NOT CONFIRMED`. Ops' confirmation that the list delivers
  to them is still to note.)
- [x] **3. Last night's ETL list update.** Sign in to production's admin app (`https://<production's campus
  name>/admin/`, from campus or the VPN) as a PAHMA admin. In **Past refreshes**, expect PAHMA's latest refresh from
  last night, **Updated**. On **Alerts**, expect none open (for example, no "The placeholder image isn't set"). Then:

  ```bash
  cd <your clone> && ./serena aws list pahma --env ucb-prod --kind image --limit 5
  ```

  Expected: five rows, `image` and `public`, each with an address on production's campus name.
  (December 18, 2026: five rows as expected, and more listed. Some of PAHMA's CSIDs are 23 characters, four groups,
  not a full UUID: older records' CSIDs, served like any other (step 6). Past refreshes: Updated. Alerts: none open.)
- [x] **4. PAHMA's settings.** In the admin app, open **Settings** and check PAHMA's size limits, its delta threshold
  and its placeholder image (`deploy/README.md`, Adding a museum, step 8). Note anything you change.
  (December 20, 2026, after the move: the size limits, the delta threshold (5%), the ETL's settings and the watchdog's
  deadline at their default values; the placeholder image is Blob `59a733dd-d641-4e1a-8552`, PAHMA's "Image
  restricted" picture. The audit log is kept 183 days instead of 90, changed by another of PAHMA's admins on December
  18, which raised the "An admin changed a setting" alert, as it should.)
- [ ] **5. The AWS tests, read-only.** On the VPN:

  ```bash
  cd <your clone> && ./serena aws test --env ucb-prod
  ```

  Expected: every test passes except those that change data, which skip against a real CollectionSpace (T92 to T94,
  T103 and T104), and T108, which skips because the VPN's address is admitted. On December 15, 2026, that was
  `13 passed, 6 skipped`. Then, from a phone's hotspot (off campus and off the VPN),
  `./serena aws test --env ucb-prod -k t108`: `1 passed`.
  (December 18, 2026: `1 failed, 12 passed, 6 skipped`, the six expected skips. The failure was T91's second check:
  the checkout was at f1f213b, which only added this section, and production ran 5a0eb77. Its first check, `/health`
  answering `200 ok`, passed. Run from a checkout of the commit production runs, T91 passes. The hotspot run of T108
  is still to do.)
- [x] **6. Side by side with the legacy imageserver.** Twenty of PAHMA's public images, each fetched from the legacy
  imageserver (`<the webapps host>`, before the redirect) and from Serena, comparing the answer, the content type
  and the picture's size in pixels:

  ```bash
  cd <your clone> && ./serena aws list pahma --env ucb-prod --kind image --limit 20 | awk '$1 == "image" && $2 == "public" {print $4}' > /tmp/serena-sample.txt && wc -l < /tmp/serena-sample.txt
  ```

  ```bash
  while read -r s; do l="https://<the webapps host>/${s#https://*/}"; a="$(curl -sL -o /tmp/legacy.img -w '%{http_code} %{content_type}' "$l") $(sips -g pixelWidth -g pixelHeight /tmp/legacy.img 2>/dev/null | awk '/pixel/ {printf "%s ", $2}')"; b="$(curl -sL -o /tmp/serena.img -w '%{http_code} %{content_type}' "$s") $(sips -g pixelWidth -g pixelHeight /tmp/serena.img 2>/dev/null | awk '/pixel/ {printf "%s ", $2}')"; [ "$a" = "$b" ] && r=same || r=DIFFERENT; echo "$r  legacy: $a  serena: $b  ${s##*/blobs/}"; done < /tmp/serena-sample.txt
  ```

  Expected: one line for each image, each `same`, both `200 image/jpeg` with the same width and height. Serena's
  first request for an image waits for its fetch from CollectionSpace, so the loop takes a minute or two. For a
  `DIFFERENT` line, look up its Blob CSID in the admin app's **Media look up**, which says why Serena answers as it
  does, and note it. If Serena gives its unavailable image (`image/svg+xml`) for images the legacy imageserver serves,
  stop: that's what PAHMA's visitors would see after step 9.
  (December 18, 2026: twenty lines, all `same`, each `200 image/jpeg` from both, sizes from 305 by 548 to 999 by 666
  pixels, including Blobs with 23-character CSIDs.)
- [x] **7. The production checks left open.** Do them now, from Serena's own address, and tick them in their own
  sections. Their steps on the webapps host wait for step 9:
  - Section 76, step 7: CORS (steps 1, 2 and 4 with `--env ucb-prod`).
  - Section 77, step 4: a line break in an image path (step 2).
  - Section 78, step 9: audio, if `./serena aws list pahma --env ucb-prod --kind audio --limit 5` lists any.
  - Section 88, step 7: the dashboard, which you'll watch in step 11.

  (December 18, 2026: section 76's checks from Serena's own address had passed on December 15; its steps 5 and 6 wait
  for step 9. Section 77's step 2 passed in production; its step 3 waits for step 9. PAHMA has public audio, and
  section 78's steps 3, 4 and 6 passed with it; Past requests showed no audio refused in the days after. The dashboard
  waits for step 11.)
- [ ] **8. Your decisions, noted here.**
  - **PAHMA's staff.** Send PAHMA's contact a few of their records' images at Serena's address (from step 3's list,
    or records they name), and note who checked them and when (scheme 8, step 3).
  - **The fetch rate with Lyrasis** (MON-43). The cache starts empty, so in the first days most requests are fetched
    from PAHMA's CollectionSpace, up to `SERENA_CSPACE_CONCURRENCY` (4) calls at a time per web task. Note whether
    you agreed a rate with Lyrasis, or are going ahead with the current limit.
  - **The time** of step 9, and who at Ops can delete the rule during the first day if needed.

**The redirect (MON-33's steps 2 to 6, with Ops).** `<a PAHMA Blob CSID>` is one of step 6's, served the same by both.

- [x] **9. The rule, for test requests only.** Tell Ops that production is ready (MON-33, step 2). Ops adds the rule
  with its `X-Serena-Test: 1` condition, so that only requests with that header are redirected. From anywhere:

  ```bash
  curl -sIL -H 'X-Serena-Test: 1' 'https://<the webapps host>/pahma/imageserver/blobs/<a PAHMA Blob CSID>/derivatives/Medium/content?x=1' | grep -iE '^HTTP|^location|^content-type'
  ```

  Expected: a `302` to the same path on production's campus name, with `?x=1` kept; a second `302` to a signed address
  under `/pahma/objects/` on production's CloudFront address; then `200` with `content-type: image/jpeg`. Without the
  header, the same command gives the legacy imageserver's answer: `200` and `image/jpeg`, with no `302`. With the
  header, another museum's image path on the webapps host (any one from its portal) is still answered there, with
  no `302`.
  (December 18, 2026: Ops added the rule on the load balancer's HTTPS:443 listener, priority 10, the same conditions
  and action as on QA (section 75, step 7): host, `/pahma/imageserver/*` and `X-Serena-Test: 1`; a `302` to
  production's campus name, port 443, `/#{path}`, `#{query}`. Checked with Blob `5c085a4e-bfc7-4721-a1f6`, as
  expected: with the header, the load balancer's `302` (`Server: awselb/2.0`) to production's campus name with
  `?x=1` kept, then Serena's `302` to a signed address under `/pahma/objects/`, then `200 image/jpeg`. The header's
  name matched in lower case too. The `location:` carries `:443`, from the rule's port, as on QA: harmless. Without
  the header, Apache's `200 image/jpeg`; a BAMPFA image path with the header, Apache's `200`, not redirected. A
  browser sends no such header, so in a browser PAHMA's images still come from the legacy imageserver until step 10.)
- [x] **10. The rule, for everyone.** Ops removes the `X-Serena-Test` condition (MON-33, step 5). Note the time. Then:
  - Step 9's command **without** the header gives step 9's three answers (`302`, `302`, `200`).
  - PAHMA's production portal: open a search with images, then an object's page. Expect the images as before. In the
    browser's developer tools (Network), an image's request gets a `302` to production's campus name.
  - In the admin app's **Past requests**, within a few minutes, requests from PAHMA's portal (its host under
    **Referring sites and clients**).
  - Another museum's portal still shows its images from the legacy imageserver.

  Going back, at any time: ask Ops to delete the rule (MON-33, step 6), then check that step 9's command without the
  header gives `200` from the webapps host again. Nothing else changes.

  (December 18, 2026: Ops removed the condition between 17:08 and 17:18 UTC, about 09:15 Pacific; Ops has the exact
  time. Without the header, step 9's Blob gets the load balancer's `302` to Serena, then `200 image/jpeg` in the end
  (checked again December 19). Past requests showed PAHMA's portal among the referring sites within minutes. December
  20: a BAMPFA image path is still answered by Apache, `200`, not redirected. The same
  day, in a browser: on PAHMA's portal, a search for "basket" showed all 10 images and its first object's page all 4;
  on BAMPFA's portal, a search showed all 10. The browser's tools didn't list the images' own requests, so `curl`
  followed each one: PAHMA's 13 different images all got `302`, `302`, `200 image/jpeg` through Serena and CloudFront,
  and BAMPFA's 10 a plain `200 image/jpeg`.)

**The first day.**

- [ ] **11. The first hour.** Keep the dashboard (the `Dashboard:` link in `status`) and **Past requests** open:
  - Every alarm stays **OK**. A firing `serena-prod-web-5xx`, `-web-down`, `-internal-errors` or `-cspace-refused`
    alarm is a reason to go back.
  - **From the cache or CollectionSpace**: mostly fetched from CollectionSpace at first (the cache is empty).
  - **Unserved requests, by reason**: a few `not_listed`, `restricted` and `unknown_path` are normal (links to
    images that aren't public, or broken paths). A steady stream of `cspace_error`, or `not_listed` for images that
    the portal shows, is not: look a few up in **Media look up**.

  Note the counts after an hour, and anything that made you consider going back.
  (The first hour's own counts weren't noted. From Past requests, read December 21 at 05:09 UTC, served and unserved by
  UTC day: December 18, 10,733 and 115; December 19, 68,957 and 147; December 20, 95,302 and 221. In the 7 days to then,
  523 unserved of 208,072 (0.25%): 398 `not_listed`, 100 `unknown_path`, 11 `placeholder_not_set` (all December 16,
  before the move), 8 `derivative_not_served`, 4 `bad_csid`, 1 `no_file`, 1 `recalled` (an admin's test); no
  `cspace_error`, `cspace_unavailable`, `cspace_refused`, `too_large`, `wrong_content_type`, `fetch_busy` or
  `internal_error`. 97 of the `unknown_path` came on December 20, probably from one Python script: still to look into.
  The cache answered about 10% on the first afternoon (a total since October 29) and 47% of the last 24 hours, when
  56,209 files were fetched from CollectionSpace, about 0.65 a second on average. The alarms' states are still to note.)
- [ ] **12. The next morning.** After the night's ETL run, **Past refreshes** shows PAHMA's refresh **Updated**;
  `./serena aws status --env ucb-prod` shows `Alarms: on` with nothing firing; and no alert email came overnight (or
  note those that did). Expect the cache's share of requests (hits) to be about a quarter in the first days, rising
  toward two-thirds over the first month (`docs/access-log-analysis.md`). Then update MON-33 with the time of step 10,
  and the design's Migration step 3 in a docs pull request.
  (PAHMA's refreshes of December 18 and 19, the first two nights after the move: both Updated, 975,064 rows, at 05:52
  UTC. No alert waiting on December 20. Still to note: `status`, and whether any alert email came.)

## 94. Past requests: a refused path's line break, and why a file has no preview (about 10 minutes; MON-105; steps 1 and 2 done on ucb-qa December 18, 2026)

What it checks: a path with an encoded line break shows it on Past requests (`…/content%0A`), instead of looking like
the Blob path without it, and the file dialog gives the one reason it has no picture. Both were found in the first
hours of PAHMA's cutover (section 93, step 11). The unit tests check every case; this checks a deployed environment.
Below, `<Serena QA's campus name>` is `DOMAIN_NAME` in `ucb-qa.local.conf`, and `<001>` record 001's Blob CSID (section
63).

- [x] **1. The line break.** After `ucb-qa` runs this change, from anywhere:

  ```bash
  curl -s -o /dev/null -w '%{http_code}\n' "https://<Serena QA's campus name>/pahma/imageserver/blobs/<001>/content%0a"
  ```

  Expected: `302`. Then, a minute or so later, in the admin app's **Past requests** for PAHMA, with Outcome
  **Unserved** and Reason **unknown path**: the request's path ends in `/content%0A`, with "(not a Blob path)", and
  it isn't a link. Requests logged before this deploy still show without the line break. (December 18, 2026, build
  `424769e`: `302` to the unavailable image; on Past requests as expected, seen in the unfiltered list.)
- [x] **2. A TIFF.** In **Media look up**, look up a Blob whose original is a TIFF, and click **original** in its sizes
  table. Expected: "The file is a TIFF, which this page can't preview. That doesn't affect whether Serena serves it."
  If QA has none with a file, do this step in production: `5c085a4e-bfc7-4721-a1f6` is one of PAHMA's.
  (December 18, 2026: record 004's TIFF gave that sentence.)
- [ ] **3. Production.** After the next production deploy: step 1 with production's campus name and the Blob in step 2,
  then step 2.

## 95. Memory and disk on the CloudWatch dashboard, on ucb-qa, then ucb-prod (30 minutes; after merging the pull request; MON-104; D336; steps 1 to 4 done on ucb-qa December 18, 2026)

What it does: the dashboard `serena-<env>` gets two more graphs. **Memory (%)** shows the app's and the worker's memory.
**App disk (%), at each fetch** shows how full the app tasks' own disk is, where fetched files are checked before they
go to S3. The app now logs that figure with each fetch, and a metric filter on its log makes the graph. **Unserved
requests, by reason** also counts `fetch_busy` (a file not fetched because the disk was too full). There are no new
alarms, and the deployer's policy already allows all of it, so Ops has nothing to change. The new metrics cost under $1
a month for each environment.

Below, `<your clone>` is a clone of this repository on `main`, after this pull request is merged, with your
`deploy/environments/ucb-qa.local.conf` and `ucb-prod.local.conf`. Sign in first:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

- [x] **1. The plan on ucb-qa.** It only reads.

  ```bash
  cd <your clone> && set -o pipefail; ./serena aws plan --env ucb-qa 2>&1 | tfsummary
  ```

  Expected: `module.core.aws_cloudwatch_dashboard.main` changed in place, and two adds,
  `module.core.aws_cloudwatch_log_metric_filter.disk_used` and
  `module.core.aws_cloudwatch_log_metric_filter.unserved["fetch-busy"]`. No alarm is added or changed. Other changes may
  come from the new image and from commits merged since QA's last deploy. (December 18, 2026, from the pipeline's plan:
  4 to add, 3 to change, 2 to destroy: these three, and the new image's two task definitions and their services.)
- [x] **2. Deploy ucb-qa.** Go to Actions › Deploy › Run workflow, choose `main` and `ucb-qa`, then watch the run:

  ```bash
  cd <your clone> && ghwatch deploy.yml
  ```

  Expected: the apply succeeds. (December 18, 2026: run 50412598544, `424769e`, started with `deploy-run`.)
- [x] **3. Make a fetch.** The disk graph has points only when the app fetches a file it doesn't have yet. QA's readers
  may already have caused some. If not, open an image in QA that Serena hasn't served before (one of the synthetic
  records' sizes, since most of PAHMA QA's real files are missing). In the admin app's **Past requests**, it shows as
  fetched from CollectionSpace. (December 18, 2026: five sizes of records 002, 007, 010 and 020, each a miss, at
  00:18 UTC.)
- [x] **4. The graphs.** Wait about 10 minutes after the fetch. Then get the dashboard's link:

  ```bash
  cd <your clone> && ./serena aws status --env ucb-qa
  ```

  Open the `Dashboard:` link, signed in to QA's AWS account. Expected, in one row under **Healthy app tasks** and
  **App answers**:
  - **CPU (%)**, as before.
  - **Memory (%)**: four lines, the app's and the worker's average and highest, with history from before the deploy
    (ECS already kept it).
  - **App disk (%), at each fetch**: **Highest** and **Lowest**, with points at the times of fetches, both low.
  - **Unserved requests, by reason**: `fetch_busy` is in the list, normally with no data.

  (December 18, 2026: as expected, with the six alarms OK. Memory: the app about 5%; the worker's highest about 14%
  before the deploy and 6% after it. Disk: one point, about 7%, at about 00:15 UTC. With one fetch time, Highest and
  Lowest are nearly the same, so only one dot shows. `fetch_busy` in the list, no data.)
- [ ] **5. The disk returns to its baseline.** After a few days with fetches, look at **App disk (%), at each fetch**
  over that time. Expected: **Lowest** stays level between deploys. If it keeps rising, fetched files are being left
  behind: note it. (December 23, 2026, on ucb-qa: not decided. From December 18 to 23 there was one reading, 6.3%, on
  December 18; the graph has points only at fetches. It needs fetches on more than one day.)
- [ ] **6. Production.** Do steps 1 to 5 with `ucb-prod`. The pipeline deploy of production is approved by a reviewer,
  as usual. Expected: the same results, on the dashboard `serena-prod`. The disk graph fills in once a portal sends its
  requests to production.

## 96. No 502s from idle connections, on ucb-qa, then ucb-prod (10 minutes, then a look a week later; after merging the pull request; MON-112)

What it does: the app now keeps an idle connection from the load balancer open for 310 seconds, longer than the load
balancer's 300. Before, it closed it after 5, and a request sent at that moment got a `502`. Only the image's start
command changes; the Terraform files change only in comments.

Below, `<your clone>` is a clone of this repository on `main`, after this pull request is merged. Sign in first:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

- [x] **1. Deploy ucb-qa.** Go to Actions › Deploy › Run workflow, choose `main` and `ucb-qa`, then watch the run:

  ```bash
  cd <your clone> && ghwatch deploy.yml
  ```

  Expected: the apply succeeds, and `./serena aws status --env ucb-qa` shows the new image, web running 2 of 2 and no
  alarm firing. (December 20, 2026: run 50736274660, `3c6dea4`, started with `deploy-run`: "2 added, 2 changed, 2
  destroyed", the web and worker task definitions and their services. Status: image `3c6dea4303d6`, web 2 of 2, worker
  1 of 1, no alarm named as firing.)
- [ ] **2. Deploy ucb-prod** the same way, approved by a reviewer. Expected: the same, with `--env ucb-prod`. Note the
  time.
- [ ] **3. A week later, production's 502s.** In CloudWatch › Metrics › ApplicationELB › Per AppELB Metrics, choose
  `HTTPCode_ELB_502_Count` for `serena-prod`, with the statistic Sum, from the time of step 2. Expected: no data, or
  none outside a deploy. Before the fix, production had 6 in its first day and a half with PAHMA's traffic.

## 97. Past requests: collapsible panes, locally, then on ucb-qa (5 minutes each; before merging the pull request, then after the next deploy; MON-113; done December 20, 2026)

What it checks: every pane on Past requests collapses to one line with a summary, the browser remembers each pane, and
"Expand all" / "Collapse all" does them all. The unit tests and the Selenium test T158 (`./serena test`) check the same
things against the simulator; this looks at the page with your own eyes, first on your local stack, then with a museum's
real requests. It changes nothing in Serena.

- [x] **1. Open the page on your local stack.** From the repository's root, on the pull request's branch:

  ```bash
  cd /Users/remillet/dev/src/rtl/cspace-media-server
  ```

  ```bash
  ./serena up
  ```

  Then, in a browser, open http://localhost:5373/admin/, sign in to PAHMA (the simulator's `admin`), and choose **Past
  requests**. If the page has no requests, open a few files first, for example with `./serena smoke`. Expected: every
  pane has a chevron before its name; all are open except **From the cache or CollectionSpace** and **Referring sites
  and clients**; and the button beside the page's explanation reads **Expand all**. (December 20, 2026, steps 1 to 6 by
  Claude in a browser, build `98abf2e`, with 600 made-up requests added to the local log: as expected.)
- [x] **2. Collapse some panes.** Click **By day**, **Most requested** and **Requests**. Expected: each becomes one line,
  its name with a summary under it: By day, how many days, served and unserved, and the newest day; Most requested, the
  top file (still a link that opens it), its size and its count; Requests, how many are in the range and the newest. With
  an Outcome or Reason chosen before collapsing it, Requests says how many match the filters. (December 20, 2026:
  "5 requests match the filters" for cspace error, the count in Unserved; the top file opened from its line.)
- [x] **3. The summaries follow the page.** With those panes still collapsed, click **Last 7 days**, then **Refresh**.
  Expected: the summaries change with the range, and the panes stay collapsed. (December 20, 2026: 176 requests became
  601, then 602 on Refresh after one new request.)
- [x] **4. Remembered.** Reload the page, then go to Overview and back. Expected: the same panes are collapsed.
- [x] **5. All at once.** Click **Expand all**. Expected: every pane opens, the two counts cards too, and the button
  reads **Collapse all**. Click it. Expected: every pane collapses, and the button reads **Expand all** again.
- [x] **6. By keyboard.** Press Tab to a pane's name and press Enter. Expected: it opens or collapses, and the focus
  stays on it.
- [x] **7. ucb-qa.** After the next deploy to `ucb-qa`, do steps 2 to 6 on its Past requests page for PAHMA. Expected:
  the same, with QA's own requests. (December 20, 2026, by Claude in a browser, on `3c6dea4`: as expected. Last 7 days
  changed 10 requests to 640, and "11 requests match the filters" for cspace error, the count in Unserved. One click on
  **Collapse all** did nothing, and the panes stayed open; nobody else was using the page. It worked every time after:
  10 clicks on QA, in the same conditions too, and 192 on the local stack. Not explained.)

## 98. Filling QA's cache with files production has served, and load-testing QA (about 15 minutes for the trial; D337, D338; done on ucb-qa December 20, 2026)

This copies real images into ucb-qa's cache from production's Serena, so that QA can be load-tested. It only reads from
production, and asks only for files production's log shows it has already served. The list of those files is outside the
repository.

- [x] **1. The trial: the 1,000 most requested files.** Signed in to QA's AWS account:

  ```bash
  cd <your clone>
  ```

  ```bash
  ./serena aws fill-cache pahma --env ucb-qa --list <the list> --source https://<production's Serena> --limit 1000
  ```

  It says what it will do and asks; answer `y`. Expected: a line of counts every 100 files, then `Done in … minutes`,
  with nearly all of them `stored`, a few `not servable in QA` (the placeholder image is one) and no failures. Note the
  minutes and the MB stored: they say how long and how large the whole list would be. (December 20, 2026: 976 stored,
  24 not servable, no failures, 109.7 MB in 3.3 minutes. These were all `Medium`; an `OriginalJpeg` averages about 2 MB.)
- [x] **2. QA serves them.** Take an image from the top of the list, and open its address on QA:
  `https://<QA's Serena>/pahma/imageserver/blobs/<Blob CSID>/derivatives/<size>/content`. Expected: the image, and in the
  admin app's **Past requests** a line saying it came from the cache. (December 20, 2026: 10 images, each with the
  right bytes; Past requests not looked at.)
- [x] **3. Production fetched nothing for it.** Look at production's log for the trial's minutes. Expected: the trial's
  requests are cache hits. A miss would mean production had to fetch that file from CollectionSpace: stop, and find out
  why before going on. (December 20, 2026: every one a cache hit.)
- [x] **4. More of the list.** Run step 1's command again with `--limit 20000` (about 16 GB, a little over an hour).
  Expected: the first 976 are `already cached`, then the rest are stored, and the command ends by naming the list of
  files QA has, `<the list>.cached.tsv`. Ctrl-C stops only the display (and then that list isn't saved: run the command
  again once the task has ended); the command prints how to stop the task. (December 20, 2026: 18,839 stored, 976 already
  cached, 185 not servable, no failures, 18.4 GB in 63 minutes. The task had started before the command saved the list of
  files QA has, so the list was made from QA's cache index instead.)
- [x] **5. The load test, planned.** Sends nothing:

  ```bash
  ./serena aws replay --env ucb-qa --events <production's log> --cached <the list>.cached.tsv --busiest hour --speed 20 --dry-run
  ```

  Expected: the slice, its number of requests, and how many a second they'd be.
- [x] **6. The load test.** The same command without `--dry-run`, first with `--speed 1` for a few minutes' slice
  (`--from … --minutes 5`), then with `--speed 20`. Expected: every answer `served`, few or none late, then the web
  tasks' CPU and memory. QA's alarms stay OK.

  December 20, 2026, on two web tasks of 1 vCPU and 2 GB: every answer `served`, none late, no alarm. The busiest hour
  was 2,994 requests. Response times are in seconds, measured from the Mac; the CPU is the web tasks' highest reading.

  | Speed | Requests a second | Median | 95% within | Slowest | Web CPU, highest | Web memory, highest |
  | --- | --- | --- | --- | --- | --- | --- |
  | 1 (5 minutes) | 0.7 | 0.14 | 0.22 | 0.49 | 48.5% | 5.5% |
  | 20 | 17 | 0.06 | 0.15 | 0.68 | 18.8% | 6.8% |
  | 50 | 42 | 0.06 | 0.25 | 0.65 | 25.6% | 7.3% |
  | 100 | 83 | 0.08 | 0.45 | 1.47 | 62.2% | 7.4% |

  QA's nightly refresh ran during the first (the worker at 100% CPU for its servable list check and servability update).
  These are cache hits only, in runs of 36 seconds to 5 minutes: they say nothing about fetching or about hours of load.

## 99. The worker's highest memory during PAHMA's nightly refresh, on ucb-qa (10 minutes, the day after a deploy; after merging the pull request; steps 1 to 3 done December 22, 2026)

What it checks: the worker now lets the previous ETL list go before it applies the new one, so its memory no longer
climbs through the update. Before, **Worker, highest** on QA's dashboard reached about 71% of the worker's 1 GB every
night (December 14 to 20, 2026). By minute on December 20, 2026: 6% before the refresh, 51% during the check, 65% then
71% during the update, and 17% after it. It changes nothing in Serena: the refresh runs by itself.

Below, `<your clone>` is a clone of this repository on `main`, after this pull request is merged, with your
`deploy/environments/ucb-qa.local.conf`. Sign in first:

```bash
cd <your clone> && git switch main && git pull origin main && aws sso login --sso-session berkeley
```

- [x] **1. Deploy ucb-qa.** Go to Actions › Deploy › Run workflow, choose `main` and `ucb-qa`, then watch the run:

  ```bash
  cd <your clone> && ghwatch deploy.yml
  ```

  Expected: the apply succeeds, and `./serena aws status --env ucb-qa` shows the new image and the worker running. Note
  the date and time.
  (December 22, 2026: run 51134651046, `48fb3b2`, 18:20 to 19:12 UTC, started with `deploy-run`: "2 to add, 6 to change, 2 to
  destroy", the web and worker task definitions, their services and section 100's four alarms. Status: image
  `48fb3b29aa17`, web 2 of 2, worker 1 of 1, no alarm firing.)
- [x] **2. The next day, the refresh.** In QA's admin app, open PAHMA's **Past refreshes** and the newest refresh. PAHMA's
  check ends at about 22:06 Pacific and its update about two minutes later. Expected: the refresh is **updated**, with
  about 969,000 rows, and no alert was raised. If it wasn't updated, or it ran before the deploy, wait for the next one.
  (December 22, 2026: `pahma-2026-12-22-1` updated at 22:08 Pacific, 969,421 rows, none changed, no alert.)
- [x] **3. The worker's memory.** Get the dashboard's link:

  ```bash
  cd <your clone> && ./serena aws status --env ucb-qa
  ```

  Open the `Dashboard:` link, signed in to QA's AWS account. On **Memory (%)**, choose a custom range from 21:55 to
  22:20 Pacific on the night of step 2, and a period of 1 minute. Look at **Worker, highest**. Expected: the highest
  point is clearly below 71%, and memory falls or stays level once the check is done, instead of climbing through the
  update. The measurement on a Mac put the new peak at about 64%, in the check, down from 76% there, so expect QA's to be
  about 60%. Write down the highest figure, its minute and the refresh's rows.
  (December 22, 2026, from CloudWatch by minute: 47.9% at 22:08 Pacific, 969,421 rows. 6% before the refresh, 45% to 47%
  at 22:06 and 22:07, and 17% from 22:09.)
- [ ] **4. A week later.** Look at the same graph over seven days. Expected: every night's peak is close to step 3's. If
  one is back near 71%, note its date and time, and that refresh's rows.

## 100. Alert emails name their environment, and the alarms stop flapping, on ucb-qa then ucb-prod (15 minutes on ucb-qa, 5 on ucb-prod; after each deploy of this pull request; MON-76; steps 1 to 3 done on ucb-qa December 22, 2026)

What it checks: MON-76's steps 3 and 4 (design: Watchdog and alerts, and Alarms; D335). Each alert email from the
worker now starts its subject with the environment, `Serena <env>: <museum>: <alert>`, and its body with
`Environment: <env>`, from the new `SERENA_ENV_NAME` setting that Terraform gives the worker. The five alarms that count
requests in a window (`web-5xx` and the four `unserved` ones) fire only when 2 of 3 windows in a row cross the threshold,
and send no email when they clear; `web-down` and `worker-down` are unchanged. The unit tests
(`backend/tests/test_watchdog.py`) check the subject and body; the Terraform tests (`personal.tftest.hcl`) check the
alarms' settings. Only a deployed environment shows the worker really gets the setting and the alarms really change.

On ucb-qa, after its deploy, signed in to AWS as the deployer (`serena-qa-deploy`), from the repository's root:

- [x] **1. The worker has the setting.** Run:

  ```
  aws --profile serena-qa-deploy --region us-west-2 ecs describe-task-definition --task-definition serena-qa-worker \
    --query "taskDefinition.containerDefinitions[0].environment[?name=='SERENA_ENV_NAME'].value" --output text
  ```

  Expect `qa`, the short name in the resource names (`serena-qa-…`), not the settings file's `ucb-qa`. (The web task
  doesn't get it: only the worker emails alerts.) (December 22, 2026: `qa`. This section said `ucb-qa` until then.)
- [x] **2. The alarms changed.** Run:

  ```
  aws --profile serena-qa-deploy --region us-west-2 cloudwatch describe-alarms --alarm-name-prefix serena-qa- \
    --query "MetricAlarms[].[AlarmName,DatapointsToAlarm,EvaluationPeriods,length(OKActions)]" --output text
  ```

  Expect `serena-qa-web-5xx`, `serena-qa-internal-errors`, `serena-qa-cspace-refused` and `serena-qa-cspace-unavailable`
  each with `2  3  0` (2 of 3 windows, no email when it clears); `serena-qa-web-down` with `None  5  1` and
  `serena-qa-worker-down` with `None  10  1` (unchanged: they still email when they clear). QA has no `cspace-errors`
  alarm (D317). (December 22, 2026: as expected.)
- [x] **3. An alert email names QA.** Run the AWS tests (`./serena aws test --env ucb-qa`): T103 recalls a Media record and
  T104 cancels the recall, and each raises an alert. Within a few minutes, expect two emails from AWS Notifications via
  the alert list, with the subjects `Serena qa: pahma: An admin recalled Media records` and `Serena qa: pahma: An
  admin cancelled a recall`, and each body's first line `Environment: qa`. Acknowledge both in the admin app.
  (December 22, 2026: 15 passed, 4 skipped. Both emails came within about a minute, with those subjects and first lines;
  both alerts acknowledged.)

On ucb-prod, after its deploy, the same way (no tests run there):

- [ ] **4. Production's worker and alarms.** Steps 1 and 2 with `serena-prod-worker` and `--alarm-name-prefix
  serena-prod-`. Expect `prod`, and the same alarm settings, `serena-prod-cspace-errors` too with `2  3  0`.
- [ ] **5. The next production alert names it.** Production raises no alert on demand. When the next one comes (for
  example "The placeholder image isn't set" while no Media record is named for it), expect its subject to start with
  `Serena prod:` and its body with `Environment: prod`. Note the date here.

## 101. CSIDs in CollectionSpace's two forms only, locally, then on ucb-qa and ucb-prod (5 minutes locally; then the morning after each deploy; MON-116; step 3 done on ucb-qa December 22, 2026)

What it checks: Serena now accepts a CSID only in one of CollectionSpace's two forms, lowercase: 23 characters
(8-4-4-4), as the services API makes them, or a whole UUID (8-4-4-4-12), as an import makes them. It used to accept any
1 to 64 letters, digits and hyphens. The ETL list check, paths, Media look up, the recall form, settings and each
museum's configuration all use the rule (`backend/serena/csid.py`), and the admin app uses the same one
(`admin/src/words.ts`). The unit tests check the rule itself. Only a real ETL list shows that every CSID a museum lists
still passes: PAHMA's production list did on December 21, 2026 (975,064 Blob CSIDs, all 23 characters; 975,063 Media
CSIDs, of both forms). If any row failed, the whole check would fail, the refresh would stop as "Check failed" and the
team would get an alert, so steps 3 and 4 matter.

Locally, from the repository's root:

- [x] **1. A daily refresh still passes.** Run `./serena up`, then `./serena smoke`. Expect it to end as it always
  does, with the image served. (The fake ETL lists the simulator's CSIDs, which have the 23-character form.) (December 21, 2026, by Claude, build
  `a225ab1`: "Smoke test passed", the refresh updated and the image fetched, stored and served.)
- [x] **2. An identification number isn't read as a CSID.** In the admin app at http://localhost:5373/admin/, signed
  in to PAHMA, open Media look up and look up `SERENA-TEST-045`. Expect "That isn't a CSID, a URL or a path." (before, it was
  looked up as a CSID and said "Not served: not in the ETL list"). Then open Recalls, click "Recall…", type `cow` on
  its own line and click "Preview recall". Expect "Not recalled: cow: Not a CSID." Click Cancel. (December 21, 2026, by
  Claude in a browser, the same build: both as expected, and a real 23-character Blob CSID still looked up as "Served".)

On ucb-qa, the morning after the deploy:

- [x] **3. QA's nightly refresh passed its check.** In QA's admin app, signed in to PAHMA, open Refreshes. Expect the
  newest refresh, from the night after the deploy, to be "Updated", with its check passed and no "isn't a CSID" among
  its problems. Open it and note its row count here. Then look up any Blob CSID from its ETL list in Media look up:
  expect the usual answer, not "That isn't a CSID". (December 22, 2026: `pahma-2026-12-22-1` updated, its check passed
  with no problems, 969,421 rows. A public Blob CSID looked up as "Served".)

On ucb-prod, the morning after the deploy:

- [ ] **4. Production's nightly refresh passed its check.** The same as step 3, in production's admin app. If it
  failed with "isn't a CSID", the previous day's list stays in use (nothing more is unserved), and the fix is to
  deploy the previous version until the rule is corrected.

## 102. UTC or local time, the time columns, and Past requests' new order, locally, then on ucb-qa (10 minutes each; before merging the pull request, then after the next deploy; D340, MON-117; done on ucb-qa December 22, 2026, but for three small parts of step 9)

What it checks: mockup version 77's changes to the admin app. The top bar's **UTC | Local** shows every time in UTC or
in your computer's time zone; each table's time column comes first and its width can be changed; Past requests has its
new order, its panes that start collapsed, and a Refresh in the Requests pane; and Active recalls' buttons stay in view.
The unit tests check the same things against made-up data; this looks at the pages with your own eyes, first on your
local stack, then with a museum's real data. It changes nothing in Serena, except the recall in step 8, made on your
local stack only.

- [x] **1. Open the app on your local stack.** From the repository's root, on the pull request's branch:

  ```bash
  cd /Users/remillet/dev/src/rtl/cspace-media-server
  ```

  ```bash
  ./serena up
  ```

  Then, in a browser, open http://localhost:5373/admin/, sign in to PAHMA (the simulator's `admin`), and choose **Past
  requests**. If the page has no requests, open a few files first, for example with `./serena smoke`. Expected: the top
  bar has **UTC | Local**, with **UTC** chosen; every time on the page ends in "UTC". (December 21, 2026, steps 1 to 8
  by Claude in a browser on the local stack, on MON-117's code: as expected after two fixes, below; not looked at: the Audit log in Local, and signing in again after signing
  out, which was seen to forget the widths. The Selenium
  suite, `./serena test`: 99 passed, before those two fixes.)
- [x] **2. Past requests' order.** Expected, from the top: **Served** and **Unserved** side by side, **From the cache or
  CollectionSpace**, **By day**, **Requests**, **Most requested**, **Top referring sites**, **Requests by
  client**, and **Referring sites and clients**. Served, Unserved, From the cache, By day and Referring sites and
  clients are collapsed; the others are open. Open Served and
  Unserved: they're the same height. Make the window narrow until the filters wrap: **Export CSV** stays at the right.
- [x] **3. Collapsed each time.** Open **By day**, click **Last 7 days**, then **Refresh**. Expected: By day stays open.
  Go to Overview and back, or reload the page. Expected: By day (and Served, Unserved, From the cache) is collapsed
  again, while a pane you collapsed among the others, for example **Most requested**, stays collapsed.
- [x] **4. The Requests pane's Refresh.** Click the circular arrow before **Outcome**. Expected: it turns while Serena
  reads, the "Read …" time beside the range changes, and the counts change with the table. Click it again at once.
  Expected: "Read again less than 10 seconds ago, so Serena gave the same numbers. Try again in … seconds." appears
  under the filters, not at the top of the page.
- [x] **5. UTC | Local.** Click **Local**. Expected: every time on the page now ends in your zone's name (PST in winter),
  hours moved by your offset from UTC; "Day (UTC)" and the day counts don't change; the lead says "Times are in your
  local time, but days are UTC days". Hover **Local**: it names your zone. Reload the page. Expected: still Local.
  Open **Alerts**, **Audit log**, **Recalls** and **Past refreshes**: their times are local too, each with its zone. Click
  **UTC** to go back. (December 21, 2026: the side not chosen was dark on the dark bar; now white.)
- [x] **6. The time columns.** On **Requests**, **Alerts**, **Audit log**, both **Recalls** tables and **Past
  refreshes**, the time column comes first and its heading has no "UTC". Each starts narrow, a date and "…"; hover a
  cut time to see it whole. Drag the double arrow at the right of its heading: the column widens up to a whole time, no
  further, and narrows down to a whole date, no further. Press Tab to the double arrow and press **End**, then
  **Home**, then → and ←. Expected: widest, narrowest, then 10 pixels wider and back. Reload the page: the width you
  left stays. Sign out and sign in again: every time column is narrow again.
- [x] **7. In Local, the widest fits.** Choose **Local**, then press **End** on a time column's double arrow. Expected:
  the whole local time shows, with its zone, and no "…".
- [x] **8. Active recalls' buttons.** On your local stack only, recall one of the simulator's Media records (**Recall…**
  on Recalls, with a reason), then make the window narrow until the Active recalls table scrolls sideways. Expected:
  **Release** or **Cancel recall** stays at the table's right edge, with a shadow on its left while other columns pass
  beneath it; scrolled all the way right, the shadow goes. Cancel the recall afterwards. (December 21, 2026: the shadow was missing when
  widening the time column was what made the table scroll; fixed, and seen to come and go with the width.)
- [x] **9. ucb-qa.** After the next deploy to `ucb-qa`, do steps 2 to 7 on its pages for PAHMA (not step 8: no recall on
  QA for this). Expected: the same, with QA's own requests and alerts.
  (December 22, 2026, by Claude in a browser, build `48fb3b29aa17`: as expected. Step 4's "Read again less than 10
  seconds ago" doesn't come on every second click: each of QA's two web tasks keeps its own 10 seconds, as the design
  says, so a click that reaches the other task reads the log again. With **Last 7 days**, Served and Unserved held too
  much text to fit side by side, even 1,700 pixels wide, so they were one above the other and Served was a little
  taller; side by side, with **Last 24 hours**, they were the same height. The widths were changed with the keyboard. Not
  tried: dragging with the mouse, a window narrow enough to wrap the filters, and the widths after signing out.)

## 103. Recalling by identification number, locally, then on ucb-qa (15 minutes locally, before merging the pull request; 10 minutes on ucb-qa, after the next deploy; MON-118; done on ucb-qa December 22, 2026)

What it checks: the recall form takes Media records' identification numbers as well as CSIDs and paths; when several
records have a number, you choose which to recall; what isn't recalled is listed with its reason, and recorded in the
Audit log; and nothing is recalled if CollectionSpace changed after the preview. The unit and Selenium tests (T159)
check the same with made-up data. Steps 1 to 7 are on your local stack only. (December 22, 2026: Claude tried steps
2, 3, 6 and 7 in a browser on the test stack, on MON-118's code before it was committed, and parts of 4 and 5: as
expected. Then steps
2 to 5 on Richard's local stack, with the mouse: as expected; the CSID links were checked in Chrome, since the Claude
app's side pane opened one in its own tab instead of a new one. Richard did step 6, and Claude finished step 7. The
Audit log's wording was changed after step 6, at Richard's request, so that recall's entry has the earlier words for the
email address; the new ones were checked by the unit and Selenium tests.)

- [x] **1. Start your local stack, and give the simulator records that share a number.** From the repository's root, on
  the pull request's branch:

  ```bash
  cd /Users/remillet/dev/src/rtl/cspace-media-server
  ```

  ```bash
  ./serena up
  ```

  This adds eight synthetic Media records with the number `9-31207`, and one whose number names two objects:

  ```bash
  for n in 1 2 3 4 5 6 7 8; do curl -s -o /dev/null -w "%{http_code}\n" -H 'content-type: application/json' -d "{\"csid\": \"7a2b3c4d-0000-4000-8000-00000008000$n\", \"kind\": \"image\", \"blob\": \"7b2b3c4d-0000-4000-8000-00000008000$n\", \"identification\": \"9-31207\"}" http://localhost:8380/_fake/media; done
  ```

  ```bash
  curl -s -o /dev/null -w "%{http_code}\n" -H 'content-type: application/json' -d '{"csid": "7a2b3c4d-0000-4000-8000-000000080010", "kind": "image", "blob": "7b2b3c4d-0000-4000-8000-000000080010", "identification": "4-8121, 4-8122"}' http://localhost:8380/_fake/media
  ```

  Expected: nine lines, each `200`. The simulator forgets them at `./serena down`.
- [x] **2. Preview a mixed list.** Open http://localhost:5373/admin/, sign in to PAHMA (the simulator's `admin`), then
  **Recalls**, **Recall…**, and paste:

  ```
  9-31207
  4-8121, 4-8122
  1-99999
  someone@example.edu
  7a2b3c4d-0000-4000-8000-000000080005
  ```

  Choose **Preview recall**. Expected, from the top: a red table, "2 entries won't be recalled", with `1-99999` ("Not
  found: no Media record has this identification number.") and the email address ("Looks like an email address: not
  searched."); a box, "8 Media records have the identification number 9-31207", showing three of them; then "2 Media
  records to recall", with `4-8121, 4-8122` as one entry, and the record given by its CSID, whose Identification
  number says `9-31207 (8)`. Beside the buttons: "Nothing chosen for 1 number: 9-31207".
- [x] **3. Choose all, some or none.** In the box, click **All**. Expected: "7 of 7 chosen" (the record given by its CSID
  says "already in the list below, by its CSID" and can't be chosen), "Show 5 more" has "of them chosen" beside it, and
  the list says "9 Media records to recall". Click **None**. Expected: 2 again. Click the arrow beside the box's
  heading, then tick two records. Expected: all eight show; the list says "4 Media records to recall", and scrolls to
  each one you tick.
- [x] **4. The list's handles and headings.** Drag the double arrow above the list up, then down. Expected: it grows to
  at most half the dialog, and never shows fewer than three and a half records; the reason and the buttons stay in sight.
  Press Tab to the double arrow, then **End** and **Home**: tallest, shortest. Drag the double arrow in the **You
  gave** heading: the column widens to its longest entry, no further. Click **Media CSID** three times. Expected:
  ascending, descending, then the order of your list.
- [x] **5. Links and pictures.** Click a Media CSID, in the box or in the list. Expected: Media look up opens in a new
  tab, for that CSID; the dialog is as you left it in the first tab. Click a thumbnail, then **Close**. Expected: the
  full size opens, then the preview is back with your choices, the box still open. Click **Change the list**.
  Expected: your entries are still there; **Preview recall** brings back the preview with your choices.
- [x] **6. CollectionSpace changes after the preview.** Leave the dialog open with two records ticked, type a reason,
  and add a ninth record with the number:

  ```bash
  curl -s -o /dev/null -w "%{http_code}\n" -H 'content-type: application/json' -d '{"csid": "7a2b3c4d-0000-4000-8000-000000080009", "kind": "image", "blob": "7b2b3c4d-0000-4000-8000-000000080009", "identification": "9-31207"}' http://localhost:8380/_fake/media
  ```

  Click **Recall 4 Media records**. Expected: nothing is recalled; a red message says "CollectionSpace changed since
  your preview: 9-31207 now has 9 Media records. Check your choices, then recall again."; the box has nine records;
  your two choices and the reason are still there. Click **Recall 4 Media records** again. Expected: the dialog closes,
  and Recalls says "Recalled 4 Media records. 2 entries you gave weren't recalled.", with a link to the Audit log.
- [x] **7. The Audit log.** Follow the link. Expected: a **recall** for each of the four, the two you ticked saying
  "Identification number: 9-31207 (given by the admin; 9 records have it, 2 chosen)"; and one **recall
  not recalled**, "2 entries", with "1-99999: not found" and "An entry that looks like an email
  address: not searched, and not kept in this log", each on its own line (never the address itself), and "With the
  recall of" 4 Media records. Then, on Recalls, cancel the four recalls.
- [x] **8. ucb-qa, the preview only.** After the next deploy to `ucb-qa`, sign in to PAHMA there and open **Recall…**.
  Preview `4-8454, 4-9029` (one record, naming two objects). Expected: one record to recall, that number whole. Then
  preview a number that 2 to 50 records share, and one that more than 50 share (from the counts you made on December
  21, 2026). Expected: a box with that many records, their titles, kinds and thumbnails, within a few seconds; and
  "… Media records have this identification number: too many to choose from here (at most 50)." under "Not recalled".
  Choose **Cancel** each time: nothing is recalled.
  (December 22, 2026, by Claude in a browser, build `48fb3b29aa17`: as expected, each in under a second and a half. `4-8454,
  4-9029`: one record, the number whole. `9-5178`: 8 records, the three shown with titles and thumbnails. `1-55479`: 4
  records, the three shown with no titles and "No preview", since PAHMA QA lacks the files. `6-14307`: "56 Media records have this identification number:
  too many to choose from here (at most 50)." None of the records shown is served, so each said "kind not known"; a
  kind for a shared number wasn't seen on QA.)
- [x] **9. ucb-qa, one recall.** Still in `ucb-qa`, never in production: recall one record of a shared number, with the
  reason "MON-118 test", then cancel the recall. Expected: only the record you ticked is on Recalls; its audit entry
  says how many records have the number, and that 1 was chosen; and an alert names the number.
  (December 22, 2026, by Claude in a browser, with Richard's go-ahead: Media record `e0c6df10-0df1-4202-ae5d`, one of the
  8 numbered `9-5178`, not served. Only it was on Recalls; its audit entry said "9-5178 (given by the admin; 8 records
  have it, 1 chosen)"; the alert said "An admin recalled Media record 9-5178". Cancelled half a minute later: no active
  recall left, and the cancellation has its own audit entry and alert.)

## 104. BAMPFA on ucb-qa: what it serves and refuses, and its redirect (about an hour over two days; after BAMPFA is turned on there; MON-122, MON-123; done on ucb-qa December 25, 2026, but for step 4's nightly list and step 13's portal)

What it checks: that Serena serves BAMPFA's public images on QA, in its two sizes only, and refuses everything else;
then the redirect from webapps-qa, and going back. BAMPFA is Serena's second museum. It has images only: no PDFs,
originals, watermarks, restricted files or placeholder image. Its ETL makes an image public unless its Media record's
Website display level is "No public display", and only for an Object whose legal status is permanent collection,
extended loan or UCBerkeley dispersed.

Before you start: BAMPFA is turned on in `ucb-qa` (`deploy/README.md`, Adding a museum, steps 1 to 5). BAMPFA QA has
copies of production's records but not their files, so the steps use synthetic records, 101 to 108, made by the team's
script for them (kept with make-test-media.py, outside this repository):

| Record | Website display level | Its Object's legal status | In the ETL list |
| --- | --- | --- | --- |
| 101 | Display larger size | permanent collection | yes |
| 102 | Display thumbnail only | permanent collection | yes |
| 103 | empty | permanent collection | yes |
| 104 | No public display | permanent collection | no |
| 105 | Display larger size | none | no |
| 106 | Display larger size | permanent collection; the Media record soft-deleted | no |
| 107 | Display larger size | extended loan | yes |
| 108 | Display larger size | permanent collection, but not related to the Media record | no |

Below, `<your clone>` is a clone of this repository on `main`, `<QA>` is QA's campus name, `<webapps-qa>` is the public
name BAMPFA QA's portal links its images to, and `<blob 101>` is record 101's Blob CSID, from the script's CSV.

**Day one.**

- [x] **1. The header.** Sign in to QA's admin app as a BAMPFA admin. Expected: the header says "AWS · UC Berkeley QA",
  naming no museum. If it still says "PAHMA QA", the setting in SSM wasn't changed:

  ```bash
  cd <your clone> && ./serena aws settings set --env ucb-qa ENV_LABEL "AWS · UC Berkeley QA"
  ```

  It takes effect with the next deploy.
- [x] **2. The AWS tests, for each museum.** On the VPN, with `SERENADE_ADMIN_USER` a BAMPFA admin:

  ```bash
  cd <your clone> && ./serena aws test --env ucb-qa --museum bampfa
  ```

  Expected: it says "museum bampfa"; nothing fails. T92 to T94, T103 and T104 skip (a real CollectionSpace other than
  PAHMA QA), and so do T95 to T98, T101 and T102 (they read PAHMA's records). Then run it without `--museum`, with
  `SERENADE_ADMIN_USER` a PAHMA admin. Expected: "museum pahma", and the same result as before BAMPFA was added.

  Result, December 24, 2026: BAMPFA 7 passed and 12 skipped; PAHMA 15 passed and 4 skipped, as before.
- [x] **3. Make the records,** with the team's script, before 21:01 Pacific. Expected: eight records, no WARNING.

**Day two, after the night's ETL run.** (On December 24, 2026, steps 5 to 8 were done the same evening, after a list
sent by hand.)

- [ ] **4. The ETL list.** In the admin app, **Past refreshes** for BAMPFA shows last night's as **Updated**. In **Media
  look up**, look up each record's Blob CSID. Expected: "In the ETL list" as the table above says for all eight.

  Result, December 24, 2026: Media look up is as the table says for all eight, from a list sent by hand (18,347 images,
  Updated). Left: the same after an automatic nightly run.
- [x] **5. Media look up's comparison.** For 101 to 104, the CollectionSpace side shows **Website display level** with the
  table's value, and nothing for 103. This is the check that the field's name is right on a real record.
- [x] **6. The two sizes.** For record 101:

  ```bash
  for s in derivatives/Medium/content derivatives/Thumbnail/content derivatives/Small/content derivatives/OriginalJpeg/content content; do echo "$s: $(curl -sL -o /dev/null -w '%{http_code} %{content_type}' "https://<QA>/bampfa/imageserver/blobs/<blob 101>/$s")"; done
  ```

  Expected: `200 image/jpeg` for Medium and Thumbnail, and `image/svg+xml` (the unavailable image) for the other three.
- [x] **7. Refused records.** The same Medium address for 104, 105, 106 and 108 gives `image/svg+xml`. For 102, 103 and
  107 it gives `image/jpeg`.
- [x] **8. A recall.** In the admin app, recall record 107 with the reason "Checklist 104", then request its Medium
  again. Expected: `image/svg+xml`. Cancel the recall. Expected: `image/jpeg`.

**The redirect, on webapps-qa's load balancer.** BAMPFA's rule is its own, separate from PAHMA's, so it can be removed
alone. It matches BAMPFA's image paths and not `/bampfa/staffimages/`.

- [x] **9. For test requests only.** With the rule's `X-Serena-Test: 1` condition:

  ```bash
  curl -sIL -H 'X-Serena-Test: 1' 'https://<webapps-qa>/bampfa/imageserver/blobs/<blob 101>/derivatives/Medium/content' | grep -iE '^HTTP|^location|^content-type'
  ```

  Expected: `302` to `<QA>`, `302` to a signed address under `/bampfa/objects/`, then `200` and `image/jpeg`. Without the
  header there's no redirect to `<QA>`. With the header, PAHMA's images go where they went before.
- [x] **10. For everyone, in a real browser.** First, BAMPFA QA's portal must link its images to `<webapps-qa>`: without
  an `IMAGESERVER_URL` of its own it links to production's address, which QA's rule can't affect. Then remove the header
  condition. With the browser's console open, on BAMPFA QA's portal: find record 101's Object, look at it in each of the
  results' views, and open its page. Expected: the image loads from `<QA>`, and the console shows no errors. The
  portal's images aren't links, so there's no image to click (HMP-532 was closed for that reason). Images copied from
  production show as unavailable: QA lacks their files.

  Result, December 24, 2026: passed, in all four views, the slideshow, the record page and the home page.
- [x] **11. Staff images.** Signed in to BAMPFA QA's internal portal, an image that isn't public shows, from an address
  with `/staffimages/`. In a private window, that address is refused. (After CSW-1066.) Use a record copied from
  production, not record 104: the webapps on QA don't have the synthetic records' files.

  Result, December 24, 2026: passed.
- [x] **12. A report.** Run BAMPFA QA's **Collections Worksheet** on record 101's Object, then on 104's, as a PDF and as
  Word (its default). Expected: 101's image prints, and 104 prints the gray unavailable image.

  Result, December 25, 2026: passed, in both formats.
- [ ] **13. PAHMA is unchanged.** On PAHMA QA's portal, a SERENA-TEST record's image shows, and 061's 3D model draws with
  its texture.

  So far, December 25, 2026: 001's image and 061's model and texture come through `<webapps-qa>` as before. Not yet seen
  in PAHMA QA's portal, which linked its images to production's Serena that day.
- [x] **14. Going back.** Remove BAMPFA's rule. Expected: step 9's command, without the header, is answered by the
  legacy imageserver, with no redirect; PAHMA's images still go to Serena. Then put the rule back.

  Result, December 25, 2026: passed, and the rule is back.

## 105. CollectionSpace reports with an image Serena won't serve, on ucb-qa, then on ucb-prod (10 minutes each, after each deploy)

What it checks: a CollectionSpace report finishes when one of its images isn't servable, and prints the unavailable
image in its place. Before this change the unavailable image had an element SVG doesn't define (`description`), and one
such image failed the whole report with a server error. (December 25, 2026: Claude drew the old and new files with
Batik 1.9.1 on Richard's Mac. The old one failed with the report's error; the new one was drawn.)

You need: a CollectionSpace account that may run reports. A read-only account may not: clicking a report's name does
nothing. Running a report changes no records.

- [x] **1. The file is the new one.**

  ```bash
  curl -sL "https://<QA>/pahma/imageserver/blobs/00000000-0000-0000-0000/derivatives/Medium/content" | grep -cE '<desc>'
  ```

  Expected: `1`. If it's `0` within five minutes of the deploy, wait: CloudFront keeps the old file that long. (The first
  deploy, on December 25, 2026, needed CloudFront's copies cleared by hand: until the files carried their own
  `Cache-Control`, CloudFront kept them for a day.)

  Result, December 25, 2026: the new file on ucb-qa and ucb-prod, after CloudFront's copies were cleared.
- [x] **2. On ucb-qa, a report with both kinds of image.** In PAHMA QA's CollectionSpace, use an existing group that has
  Objects whose primary image is servable and Objects whose primary image isn't. This report prints only an image marked
  as primary, and the SERENA-TEST records have none, so they can't be used. Open the group, then **Reports**, **Group
  Report with Images**, **Run**. Expected: a PDF, with pictures and, for the images Serena won't serve, the gray
  unavailable image. No "Error running report".

  Result, December 25, 2026: passed, on a group of 35 Objects: 8 pages, with both.
- [x] **3. On ucb-prod.** The same report, on an existing group that has an Object whose primary image isn't public.
  Don't create or change a group for this. Expected: as in step 2.

  Result, December 25, 2026: passed, on the group whose report had failed: 8 pages, with the unavailable image for the
  6 Objects whose image isn't public.

## 106. Staff links and the staff address, locally (10 minutes, before merging the pull request; MON-129)

What it checks: `/pahma/staffimages/…` serves a public image with a staff link, and nothing without a valid one. Nothing
to check on ucb-qa or ucb-prod yet: no museum has a staff key there, so every staff address gets the unavailable image.
The automated tests (`backend/tests/test_staff_links.py`) cover each kind of bad link, other museums' and portals' keys,
internal files, and what is logged.

Result, December 25, 2026: all five steps passed on the local stack, run by Claude from the pull request's branch before
it was merged.

Start the stack from this pull request's branch, with a daily refresh:

```bash
./serena down && ./serena up && ./serena etl pahma
```

- [x] **1. A staff link serves a public image.** Take the image's path from the refresh's output (it starts with
  `/pahma/imageserver/blobs/`), change `imageserver` to `staffimages`, and put it in place of `<path>`:

  ```bash
  curl -sI "$(./serena staff-link <path>)" | grep -iE '^(HTTP|location|cache-control)'
  ```

  Expected: `302`, a `location` under `/local-cdn/pahma/objects/`, and `cache-control: private, no-store`. In a browser,
  the link shows the image (the simulator's sample is 8 by 8 pixels, so it's a tiny gray square).
- [x] **2. The link expires.** Run `./serena staff-link <path>`, open the link, wait a little over two minutes (its
  minute, and the minute of clock difference allowed), and open the same link again. Expected: the gray unavailable
  image. Don't reload the page instead: the browser is then at the stored file's own address, which works for longer
  than the link, so a reload still shows the image.
- [x] **3. A changed link.** Make a new link, and change `Medium` in it to `Small` before opening it. Expected: the
  unavailable image.
- [x] **4. No link.** Open `http://localhost:8300<path>` with nothing after it. Expected: the unavailable image.
- [x] **5. The log.** Expected: step 1's line is `served`, the others are `unserved` with the reasons
  `signature_expired`, `signature_invalid` and `restricted`; each has `"staff": true`, and none has `sig=` or `uid=`.

  ```bash
  ./serena logs --no-follow web | grep staffimages
  ```

## 107. Internal images for staff, locally (10 minutes, before merging the pull request; MON-129)

What it checks: a staff link opens an image that isn't in the ETL list, the public address still refuses it, and it
stops when its Media record is deleted. Nothing to check on ucb-qa or ucb-prod yet: no museum has a staff key there. The
automated tests (`backend/tests/test_staff_links.py`) cover restricted and recalled files, replaced images, each kind of
file, and what happens when CollectionSpace doesn't answer.

Result, December 25, 2026: all five steps passed on the local stack, run by Claude from the pull request's branch before
it was merged.

Start the stack from this pull request's branch, with a daily refresh, then add a synthetic Media record that the
refresh doesn't list:

```bash
./serena down && ./serena up && ./serena etl pahma
```

```bash
curl -s localhost:8380/_fake/media --json '{"museum": "pahma", "csid": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d", "blob": "0a1b2c3d-1111-2222-3333-444455556666", "kind": "image"}'
```

- [x] **1. The public address refuses it.** Open
  `http://localhost:8300/pahma/imageserver/blobs/0a1b2c3d-1111-2222-3333-444455556666/derivatives/Medium/content`.
  Expected: the gray unavailable image.
- [x] **2. A staff link opens it.**

  ```bash
  curl -sI "$(./serena staff-link /pahma/staffimages/blobs/0a1b2c3d-1111-2222-3333-444455556666/derivatives/Medium/content)" | grep -iE '^(HTTP|location|cache-control)'
  ```

  Expected: `302`, a `location` under `/local-cdn/pahma/internal/objects/`, and `cache-control: private, no-store`. In a
  browser, a new link shows the image (a tiny gray square).
- [x] **3. The public address still refuses it,** now that Serena has a copy. Repeat step 1.
- [x] **4. Deleted in CollectionSpace.** (Since the third pull request, a stored image is checked once a day, so this
  step now shows the image; see section 108.) Soft-delete the record in the simulator, then repeat step 2. Expected: a
  `location` of `/unavailable/pahma.svg`.

  ```bash
  curl -s -X POST localhost:8380/_fake/delete/1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d
  ```
- [x] **5. The log.** Expected: step 2's line is `served` with `"staff": true` and `"internal": true`; steps 1 and 3 are
  `unserved` with `not_listed`, and step 4 with `media_deleted`. No line has `sig=` or `uid=`.

  ```bash
  ./serena logs --no-follow web | grep 0a1b2c3d-1111 | grep served
  ```

## 108. Internal images with no Media record, and the daily check, locally (10 minutes, before merging the pull request; MON-129)

What it checks: a staff link opens a file whose Blob has no Media record, the public address refuses it, and a deleted
record stops an image. Nothing to check on ucb-qa or ucb-prod yet: no museum has a staff key there. The automated tests
(`backend/tests/test_staff_links.py`) cover what can't be done by hand in ten minutes: the check after 24 hours, a
replaced image, and a Blob that gets a Media record later.

Result, December 25, 2026: all five steps passed on the local stack, run by Claude from the pull request's branch before
it was merged.

Start the stack from this pull request's branch, then add a synthetic Blob with no Media record, and a Media record that
the ETL list doesn't have:

```bash
./serena down && ./serena up && ./serena etl pahma
```

```bash
curl -s localhost:8380/_fake/blobs --json '{"museum": "pahma", "csid": "0a1b2c3d-1111-2222-3333-444455556677"}'
```

```bash
curl -s localhost:8380/_fake/media --json '{"museum": "pahma", "csid": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d", "blob": "0a1b2c3d-1111-2222-3333-444455556666", "kind": "image"}'
```

- [x] **1. A file with no Media record, for staff.**

  ```bash
  curl -sI "$(./serena staff-link /pahma/staffimages/blobs/0a1b2c3d-1111-2222-3333-444455556677/content)" | grep -iE '^(HTTP|location|cache-control)'
  ```

  Expected: `302`, a `location` under `/local-cdn/pahma/internal/objects/`, and `cache-control: private, no-store`. In a
  browser, a new link shows the image (a tiny gray square).
- [x] **2. The same file at the public address.** Open
  `http://localhost:8300/pahma/imageserver/blobs/0a1b2c3d-1111-2222-3333-444455556677/content`. Expected: the gray
  unavailable image.
- [x] **3. A stored image isn't checked again the same day.** Open the other file's Medium, soft-delete its record, then
  open Medium again:

  ```bash
  curl -sI "$(./serena staff-link /pahma/staffimages/blobs/0a1b2c3d-1111-2222-3333-444455556666/derivatives/Medium/content)" | grep -i '^location'
  ```

  ```bash
  curl -s -X POST localhost:8380/_fake/delete/1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d
  ```

  Expected: a `location` under `/local-cdn/pahma/internal/objects/` both times.
- [x] **4. A new size is checked, and stops them all.** Repeat step 3's first command with `Small` in place of `Medium`,
  then with `Medium`. Expected: `/unavailable/pahma.svg` both times.
- [x] **5. The log.** Expected: steps 1 and 3 are `served` with `"staff": true` and `"internal": true`, step 2 is
  `unserved` with `not_listed`, and step 4 is `unserved` with `media_deleted`, twice. No line has `sig=` or `uid=`.

  ```bash
  ./serena logs --no-follow web | grep 0a1b2c3d-1111 | grep served
  ```

## 109. Internal images for staff in AWS, on personal-dev (30 minutes, before a museum gets a staff key; MON-129)

What it checks: with the simulator, CloudFront delivers an internal file from its own path, only with a signed URL, and
never caches it. `terraform test` and `backend/tests/test_deploy.py` check the configuration, but not that AWS accepts
it. Nothing to check on ucb-qa or ucb-prod: with `STAFF_PORTALS` empty there, a deploy makes nothing for staff.

Result, December 25, 2026: steps 1 to 4 passed on personal-dev, run by Claude from the pull request's branch before it
was merged; the owner approved the deploy. The same signed URL opened twice also came from the bucket both times.

Result, December 26, 2026: step 5 passed on ucb-qa (run 52001858147, `f7e0768`), checked by Claude, reading only; the
owner started and approved the deploy. "5 added, 3 changed, 2 destroyed": it also made the viewing record's empty table,
its key and the key's alias (section 111), which every environment has, without a table policy or a reader's role. A
staff address gave the unavailable image, and images already stored were served as before.

Add `STAFF_PORTALS="pahma=webapps"` to `deploy/environments/personal-dev.local.conf`, then deploy and run an ETL:

```bash
./serena aws deploy && ./serena aws etl pahma
```

Take the address of an image from the ETL's output. Replace `imageserver` with `staffimages`, keep only the path (from
`/pahma/`), and recall that image in the admin app, so that it's internal.

- [x] **1. The plan and `status`.** Expected: the plan adds a secret, a response headers policy and a CloudFront path
  for `/pahma/internal/objects/*`, changes the bucket's and the app's policies, and destroys nothing but the old task
  definitions. `./serena aws status` shows
  `staff key, webapps: set` under PAHMA.
- [x] **2. The recalled image, for staff and for the public.**

  ```bash
  curl -sIL "$(./serena aws staff-link <path>)" | grep -iE '^(HTTP|location|cache-control|x-cache)'
  ```

  Expected: `302` to a CloudFront address under `/pahma/internal/objects/`, then `200` with
  `cache-control: private, no-store` and `x-cache: Miss from cloudfront`. The same path with `imageserver` gives the
  unavailable image.
- [x] **3. Never cached.** Run step 2's command again. Expected: `Miss from cloudfront` again, never `Hit`.
- [x] **4. Only with a signature.** Open step 2's `location` without its `?` and what follows. Expected: `403`.
- [x] **5. Not turned on elsewhere.** On ucb-qa, after its next deploy: `./serena aws status --env ucb-qa` shows no
  staff key. The pipeline's plan changes only CloudFront's function (it knows the internal files' address now) and the
  task definitions, and adds the viewing record's table, key and alias: no new secret, CloudFront path or bucket policy.

## 110. Staff requests and recalls in the admin app, locally (10 minutes, before merging the pull request; MON-129)

What it checks: Past requests marks staff requests, and Recalls says that staff still see a recalled image. The local
stack has staff keys; ucb-qa and ucb-prod have none, so there only the words "to the public" on Recalls and the CSV
export's three new columns change.

Result, December 25, 2026: all four steps passed on the local stack, run by Claude from the pull request's branch before
it was merged. The recall form also took a staff address, and a staff address without a signature showed "no valid link".

```bash
./serena down && ./serena up && ./serena etl pahma
```

- [x] **1. The recall wording.** In the admin app (`http://localhost:5373/admin/`), open Recalls. Expected: "to the
  public at once", and a second paragraph saying staff still see a recalled image. Recall
  `855049af-600c-5140-b50a-b429566c8278`. Expected: before you confirm, "This hides it from the public only."
- [x] **2. The Staff column.** Open each address in a browser: the staff link this prints, then the public one.

  ```bash
  ./serena staff-link /pahma/staffimages/blobs/855049af-600c-5140-b50a-b429566c8278/derivatives/Medium/content
  ```

  `http://localhost:8300/pahma/imageserver/blobs/855049af-600c-5140-b50a-b429566c8278/derivatives/Medium/content`

  Expected: the image, then the unavailable image. On Past requests, press Refresh. The first request says "webapps" and
  "internal image" under Staff, and "(staff)" after its Blob CSID; the second has nothing there, and is "recalled".
- [x] **3. Media look up from it.** Click the staff request's Blob CSID, then "Media look up". Expected: "Not served:
  recalled", as for the public address.
- [x] **4. Export CSV.** Expected: the staff request's last three columns are `yes`, `webapps` and `yes`.

## 111. The viewing record (10 minutes locally, before merging the pull request; 15 on personal-dev, before a museum gets a staff key; MON-129)

What it checks: each internal image sent to staff leaves one record, and in AWS only the people named may read it.

Result, December 25, 2026: steps 1 and 2 passed on the local stack, run by Claude with `curl` in place of a browser, from
the pull request's branch before it was merged. The person's code was in none of the app's log lines.

Result, December 26, 2026: steps 3 to 5 passed on personal-dev, run by Claude from the same branch; the owner approved
the deploy and the pause. The record was also found by the person's code, a public image left none, and the code was in
none of the app's log lines. An administrator's own sign-in was refused a scan, a query of the index and a delete.

**Locally:**

```bash
./serena down && ./serena up && ./serena etl pahma
```

- [x] **1. A record for an internal image only.** In the admin app (`http://localhost:5373/admin/`), recall
  `855049af-600c-5140-b50a-b429566c8278`. Open the staff link this prints, twice:

  ```bash
  ./serena staff-link /pahma/staffimages/blobs/855049af-600c-5140-b50a-b429566c8278/derivatives/Medium/content
  ```

  Then print one for `11c0c9f8-d80f-5d09-bcc4-5b0358de8503`, which is public, and open it once. Expected: all of them show
  the image, and

  ```bash
  ./serena viewing-record pahma --blob 855049af-600c-5140-b50a-b429566c8278
  ```

  lists two records, with the portal `webapps`, the size and a code for the person. The same for the public one says
  "No records."
- [x] **2. By person.** `./serena viewing-record pahma --person`, with the username `synthetic-staff-member` and the key
  `local-only-synthetic` (both made up, for the local stack). Expected: the same two records.

**On personal-dev,** with `STAFF_PORTALS="pahma=webapps"` and your own `Arn` in `VIEWING_RECORD_READERS`
(`deploy/README.md`, The viewing record), after a deploy and `./serena aws etl pahma`:

- [x] **3. AWS accepts it.** Expected: the plan adds the table, a key with its alias, the table's policy and the reader's
  role, and destroys only old task definitions. A staff link to a recalled image (section 109) shows it.
- [x] **4. You may read it, as the reader only.** `./serena aws viewing-record pahma --blob <CSID>` lists the record.
  `aws dynamodb scan --table-name serena-<env>-viewing-record --select COUNT`, with your own sign-in, is refused, with
  "explicit deny in a resource-based policy".
- [x] **5. Someone who isn't named may not.** In `VIEWING_RECORD_READERS`, change the name at the end of your `Arn` to a
  made-up one (an empty setting deletes the role, which proves less), then `./serena aws pause`, which applies the
  setting too. Expected: the plan changes the reader's role, and step 4's first command is refused at `AssumeRole`.
  Then empty the setting; the next deploy removes the role.

## 112. The Botanical Garden on ucb-qa: what it serves and refuses, its watermark, and its redirect (about an hour over two days; after the Garden is turned on there; MON-136, MON-139)

What it checks: that Serena serves the Garden's public images on QA, each with its watermark, and refuses everything
else; then the redirect from webapps-qa, and going back. The Garden has images only, in three sizes: no originals,
PDFs, restricted files or placeholder image. Its ETL makes an image public unless its Media record's Post to public is
"no", for living and dead accessions.

Before you start: watermarking (MON-52) is deployed to `ucb-qa` (until then every image is the unavailable one), and the Garden is turned on there (`deploy/README.md`, Adding a museum, steps 1 to 5). The
Garden's QA has copies of production's records but not their files, so the steps use synthetic records, made by the
team's script for them (`make-museum-test-media.py`, kept with make-test-media.py, outside this repository):

| Record | Post to public | Besides | In the ETL list |
| --- | --- | --- | --- |
| 201 | yes | 1,600 × 1,200 | yes |
| 202 | empty | | yes |
| 203 | no | | no |
| 204 | yes | the Media record soft-deleted | no |
| 205 | yes | not related to its accession | no |
| 206 | yes | a dead accession | yes |
| 207 | yes | tall: 1,000 × 2,400 | yes |
| 208 | yes | small: 400 × 300 | yes |

Below, `<your clone>` is a clone of this repository on `main`, `<QA>` is QA's campus name, `<webapps-qa>` is the public
name the Garden QA's portal links its images to, and `<blob 201>` is record 201's Blob CSID, from the script's CSV.

**Day one.**

- [ ] **1. The AWS tests.** On the VPN, with `SERENADE_ADMIN_USER` a Garden admin:

  ```bash
  cd <your clone> && ./serena aws test --env ucb-qa --museum botgarden
  ```

  Expected: it says "museum botgarden"; nothing fails. The tests that read PAHMA's records skip, as for BAMPFA (section
  104, step 2).
- [ ] **2. Make the records,** with the team's script, before 21:01 Pacific. Expected: eight records, no WARNING.

**Day two, after the night's ETL run.**

- [ ] **3. The ETL list.** In the admin app, **Past refreshes** for the Garden shows last night's as **Updated**. In
  **Media look up**, look up each record's Blob CSID. Expected: "In the ETL list" as the table says for all eight.
- [ ] **4. Media look up's comparison.** For 201 to 203, the CollectionSpace side shows **Post to public** with the
  table's value, and nothing for 202. This is the check that the field's name is right on a real record.
- [ ] **5. The three sizes, and nothing else.** For record 201:

  ```bash
  for s in derivatives/Medium/content derivatives/Thumbnail/content derivatives/OriginalJpeg/content derivatives/Small/content derivatives/FullHD/content content; do echo "$s: $(curl -sL -o /dev/null -w '%{http_code} %{content_type}' "https://<QA>/botgarden/imageserver/blobs/<blob 201>/$s")"; done
  ```

  Expected: `200 image/jpeg` for the first three, and `image/svg+xml` (the unavailable image) for the other three.
- [ ] **6. The watermark.** Open all three sizes of 201, 207 and 208 in a browser. Expected: every one has the
  watermark, whole and readable, on the tall and the small image too. **Stop if any image has none.**
- [ ] **7. Samples for the Garden.** The watermark is meant to look as it does today. Put each of 201, 207 and 208
  beside the same image watermarked by the legacy imageserver, and send the pairs to the Garden to approve.
- [ ] **8. Refused records.** The Medium address for 203, 204 and 205 gives `image/svg+xml`. For 202 and 206 it gives
  `image/jpeg`.
- [ ] **9. A recall.** In the admin app, recall record 206 with the reason "Checklist 112", then request its Medium
  again. Expected: `image/svg+xml`. Cancel the recall. Expected: `image/jpeg`, with its watermark.

**The redirect, on webapps-qa's load balancer.** The Garden's rule is its own, so it can be removed alone. It matches
the Garden's image paths and not `/botgarden/staffimages/`.

- [ ] **10. For test requests only.** With the rule's `X-Serena-Test: 1` condition:

  ```bash
  curl -sIL -H 'X-Serena-Test: 1' 'https://<webapps-qa>/botgarden/imageserver/blobs/<blob 201>/derivatives/Medium/content' | grep -iE '^HTTP|^location|^content-type'
  ```

  Expected: `302` to `<QA>`, `302` to a signed address under `/botgarden/objects/`, then `200` and `image/jpeg`. Without
  the header there's no redirect to `<QA>`. With the header, PAHMA's and BAMPFA's images go where they went before.
- [ ] **11. For everyone, in a real browser.** First check that the Garden QA's portal links its images to
  `<webapps-qa>`, not to production's address. Remove the header condition. With the browser's console open, find
  record 201's accession in the portal, in each of the results' views, and open its page. Expected: the image loads
  from `<QA>` with its watermark, and the console shows no errors. Images copied from production show as unavailable:
  QA lacks their files.
- [ ] **12. Going back.** Remove the Garden's rule. Expected: step 10's command, without the header, is answered by the
  legacy imageserver, with no redirect; PAHMA's and BAMPFA's images still go to Serena. Then put the rule back.

## 113. Cinefiles on ucb-qa: page images, public and restricted PDFs, and its redirect (about an hour and a half over two days; after Cinefiles is turned on there; MON-136, HMP-538)

What it checks: that Serena serves Cinefiles' page images and public PDFs on QA, and its restricted PDFs only with a link
the portal signed; then the redirect from webapps-qa, and going back. Every page image is public. A PDF is public only
if its document's access code is World. Section 9 checks the signed links themselves, on real ones: do it with this one.

Before you start: Cinefiles is turned on in `ucb-qa` (`deploy/README.md`, Adding a museum, steps 1 to 5), its portal
signing key is in Serena and in Glimmer QA, and Glimmer QA signs its links. The synthetic records are made by the team's
script (`make-museum-test-media.py cinefiles`). Their documents are numbered 990000301 to 990000308:

| Record | File | Its document's access code | Besides | In the ETL list |
| --- | --- | --- | --- | --- |
| 301 | page image | World | | public |
| 302 | page image | PFA Staff Only | | public |
| 303 | PDF | World | | public |
| 304 | PDF | PFA Staff Only | | restricted |
| 305 | PDF | Campus (UCB) | | restricted |
| 306 | PDF | empty, and no source | | public |
| 307 | PDF | World | the Media record soft-deleted | no |
| 308 | PDF | World | the document isn't approved | no |

The placeholders are section 112's, with `<blob 301>` and so on from the script's CSV.

**Day one.**

- [ ] **1. The AWS tests,** as section 112's step 1, with `--museum cinefiles` and a Cinefiles admin.
- [ ] **2. The PDF limit.** In the admin app, **Settings** for Cinefiles. Expected: under **Size limits**, 250 MB for
  PDFs; the other museums have 200 MB.
- [ ] **3. Make the records,** with the team's script, before 21:01 Pacific. Expected: eight records, no WARNING.

**Day two, after the night's ETL run.** The access codes come from tables that a separate job in CollectionSpace's
database rebuilds. If a document isn't in the public core the next morning, that job hasn't run since: wait for it, and
note how long it took.

- [ ] **4. The ETL list.** **Past refreshes** shows last night's as **Updated**, and **Media look up** shows each record
  as the table says, public and restricted included.
- [ ] **5. What's public.** Expected: `200 image/jpeg` for 301 and 302, and `200 application/pdf` for 303 and 306:

  ```bash
  for b in <blob 301> <blob 302>; do curl -sL -o /dev/null -w '%{http_code} %{content_type}\n' "https://<QA>/cinefiles/imageserver/blobs/$b/derivatives/Medium/content"; done
  for b in <blob 303> <blob 306>; do curl -sL -o /dev/null -w '%{http_code} %{content_type}\n' "https://<QA>/cinefiles/imageserver/blobs/$b/content"; done
  ```
- [ ] **6. What's refused without a signed link.** The same second line, for 304, 305, 307 and 308. Expected:
  `image/svg+xml` for all four. **Stop if any of them is a PDF.**
- [ ] **7. A signed link.** Signed in to Glimmer QA, open document 990000304 and its PDF, in the page and with "view
  full size". Expected: the PDF. Copy its address into a private window, without its query string. Expected: the
  unavailable image. Then do the rest of section 9 with 304 and 303.
- [ ] **8. A recall.** Recall record 304 with the reason "Checklist 113", then open its PDF from the portal again.
  Expected: the unavailable image, even with a fresh link. Cancel the recall. Expected: the PDF.

**The redirect, on webapps-qa's load balancer.** Cinefiles' rule is its own. It must keep the query string, which has the
signature, and the `linked_pdf:` or `inline_pdf:` suffix.

- [ ] **9. For test requests only,** as section 112's step 10, with record 301. Expected: the same, under
  `/cinefiles/objects/`.
- [ ] **10. For everyone, in a real browser.** First check that Glimmer QA links its images to `<webapps-qa>`. Remove the
  header condition. With the console open: signed out, documents 990000301 and 990000303 show their files, and
  990000304 doesn't offer its PDF. Signed in, 990000304's PDF opens, in the page and full size. Expected: no errors.
- [ ] **11. Nothing about the reader is logged.** In Serena's log, the entry for step 10's PDF shows `signed` and the key
  ID, and no `uid`, `sig`, `exp` or email address. Ask Ops to confirm the load balancer's own access log, if it keeps
  one, is treated as holding them, since it records the whole address asked for.
- [ ] **12. The record of who opened a PDF.** In Glimmer QA, step 10's openings by the signed-in reader are recorded as
  before Serena (HMP-537).
- [ ] **13. Going back,** as section 112's step 12. Expected: a signed link opened through the legacy imageserver works
  as it did before.
- [ ] **14. PDF links without their colon** (once this change is on QA; nothing to set up). Expected: `200
  application/pdf` twice for 303, then `200 image/svg+xml` twice for 304:

  ```bash
  for b in <blob 303> <blob 304>; do for t in linked_pdf inline_pdf; do curl -sL -o /dev/null -w '%{http_code} %{content_type}\n' "https://<QA>/cinefiles/imageserver/blobs/$b/content/$t"; done; done
  ```

## 114. UCJEPS on ucb-qa: specimens, the Media Portal, other sites, and its redirect (about an hour and a half over two days; after UCJEPS is turned on there; MON-136, MON-140)

What it checks: that Serena serves UCJEPS's public images on QA, those on specimens and those only in its Media Portal,
and refuses everything else; then the redirect from webapps-qa, in other institutions' pages too, and going back. UCJEPS
has images only: no PDFs, watermarks, restricted files or placeholder image. An image is public only if its Media
record's Post to public is "yes".

Before you start: UCJEPS is turned on in `ucb-qa` (`deploy/README.md`, Adding a museum, steps 1 to 5), and the ETL there
has CSW-1072, CSW-1083's specimen images query and CSW-1084. The synthetic records are made by the team's script
(`make-museum-test-media.py ucjeps`):

| Record | Post to public | Type | Its specimen | In the ETL list |
| --- | --- | --- | --- | --- |
| 401 | yes | Digital Image | public | yes |
| 402 | no | Digital Image | public | no |
| 403 | empty | Illustration | public | no |
| 404 | yes | Slide (Photograph) | none | yes |
| 405 | no | Slide (Photograph) | none | no |
| 406 | yes | Illustration | none | no |
| 407 | yes | Digital Image | public; the Media record soft-deleted | no |
| 408 | yes | Illustration | not public | no |

The placeholders are section 112's, with `<blob 401>` and so on from the script's CSV.

**Day one.**

- [ ] **1. The AWS tests,** as section 112's step 1, with `--museum ucjeps` and a UCJEPS admin.
- [ ] **2. Make the records,** with the team's script, before 21:01 Pacific. Expected: eight records, no WARNING.

**Day two, after the night's ETL run.**

- [ ] **3. The first list.** **Past refreshes** shows it as **Updated**, with some 850,000 rows. Note how long the update
  took: UCJEPS's step timeout starts at 3,600 seconds.
- [ ] **4. Each record.** **Media look up** shows each as the table says. For 401 to 403, the CollectionSpace side shows
  **Post to public** with the table's value, and nothing for 403.
- [ ] **5. The sizes.** Section 112's step 5 command, with `/ucjeps/` and `<blob 401>`. Expected: `200 image/jpeg` for all
  six, the last being the file itself.
- [ ] **6. Refused records.** The Medium address for 402, 403 and 405 to 408 gives `image/svg+xml`. For 404 it gives
  `image/jpeg`.
- [ ] **7. A recall.** As section 112's step 9, with record 404 and the reason "Checklist 114".

**The redirect, on webapps-qa's load balancer.** UCJEPS's rule is its own, and doesn't match `/ucjeps/staffimages/`.

- [ ] **8. For test requests only,** as section 112's step 10, with record 401. Expected: the same, under
  `/ucjeps/objects/`.
- [ ] **9. For everyone, in a real browser.** First check which address UCJEPS QA's pages link their images to. Remove
  the header condition. With the console open, find record 401's specimen in the public search, and 404 in the Media
  Portal. Expected: both images load from `<QA>`, and the console shows no errors.
- [ ] **10. Staff pages.** Compare what UCJEPS QA's signed-in pages show for 401, 402 and 404 before and after the
  redirect, and write down what's different, for UCJEPS (it asked for this).
- [ ] **11. In another site's page.** Other institutions' pages (CCH2, Pteridoportal, Calflora, African Plants) show
  UCJEPS's images. On a page at another address, put an `<img>` with 401's Medium address on `<webapps-qa>`, and a link
  to it. Expected: the image shows, and the link opens it.
- [ ] **12. An address with a second one after a bar.** Request 401's Medium address on `<webapps-qa>` with
  `%7Chttps://example.org/x` added to its end. Expected: `image/svg+xml`. These old addresses get the unavailable image
  after the move (decided December 27, 2026).
- [ ] **13. Going back,** as section 112's step 12.

## 115. The Garden's watermark for staff (10 minutes on ucb-qa, once the Garden has a staff key there; MON-138)

Staff see the Garden's watermark, as the public does (D347). Signed in to the Garden's webapps on QA as staff:

- [ ] **1. A public image.** Open one on an internal page. Expected: the watermark is top left, and the image is the same as
  on the public portal.
- [ ] **2. An internal image,** one that the public portal doesn't have. Expected: the watermark is there too.
- [ ] **3. Signed out,** open the internal image's address again. Expected: no image.

## 116. The dashboard's unserved graph (5 minutes on ucb-qa, then ucb-prod; after a deploy)

The graph covers only the five reasons that point to a problem in Serena or CollectionSpace. It has a new title, and
draws 0 when nothing happened, where it used to say "No data available".

- [ ] **1. The plan.** In the deploy's plan, expected for this change: `module.core.aws_cloudwatch_dashboard.main` changed in
  place, and no change to any alarm or metric filter.
- [ ] **2. The graph.** Open the `Dashboard:` link that `./serena aws status` prints, and choose **1w**. Expected: the last
  graph is **Unserved: Serena or CollectionSpace problems (15 minutes)**, with five series (`cspace_error`,
  `cspace_refused`, `cspace_unavailable`, `fetch_busy`, `internal_error`), each a line at 0 wherever nothing happened.
- [ ] **3. A real failure still shows,** in production only. Choose a custom range from December 21 to 24, 2026.
  Expected: `cspace_unavailable` rises late on December 22, Pacific time (early December 23, UTC), when PAHMA's
  CollectionSpace was down.
