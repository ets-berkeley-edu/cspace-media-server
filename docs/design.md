# Serena (the new CollectionSpace media server): Design

Richard Millet · started October 8, 2026 · for later changes see this file's history in git

> This file is the design document, and its only copy. It replaces the earlier proposals kept in Google Drive (see
> "How we got here"). Change it through pull requests, together with the code it describes.

## Summary

Serena serves the images and documents that the UC Berkeley museums' public portals show, at the URLs the legacy
`imageserver` uses today. It decides what it may serve from the daily Solr ETL's output, keeps its own private copy
of every file it has served, and hands browsers short-lived signed links to that copy.

It runs as an AWS service: a FastAPI app on ECS Fargate behind a load balancer (in QA and production a public one on a
campus domain; in personal environments and stage 1, CloudFront in front of an internal one), a worker that takes in each day's
ETL list, an admin web app, DynamoDB for its records, private S3 buckets for the files and CloudFront for delivery.

Key decisions:

- **Same URLs, keyed by Blob CSID.** Glimmer and any other client keep requesting
  `…/<tenant>/imageserver/blobs/<blob CSID>/derivatives/<size>/content` and `…/blobs/<blob CSID>/content`; nothing
  in Glimmer changes. A URL keyed by Media CSID is added for clients that want it.
- **The ETL decides what is public.** Each day, after it refreshes the public core, the ETL job makes an ETL list
  of every Blob in the live public core, with its Media CSID, kind and access, and hands it to Serena. Serena serves a
  Blob only if that list has it as public, in a kind Serena serves, and its Media record has no recall in Serena.
  Serena never reads Solr or CollectionSpace's Postgres.
- **The ETL and Serena move together.** The ETL job drives Serena's part of each daily refresh through Serena's ETL
  API, after the Solr refresh, so on a good day both describe the same data. If Serena's part fails, the ETL job
  carries on and an admin brings Serena up to date.
- **Checked on every request.** Every request, cache hit or miss, goes through the servability check.
- **Calls to CollectionSpace go through the Media service** (with two exceptions: a placeholder image an admin gives by
  its Blob CSID, D330, and an internal image with no Media record, for staff, D342). The recall form also searches the
  Media service, by Blob CSID and by identification number (MON-118; see Recalling), and staff requests search it for an
  internal image's record; no search ever decides what the public is served. On a cache miss Serena checks that the
  Media record exists and isn't deleted (the light check), then fetches the Media record's current file. For a public
  file it never compares Blob CSIDs.
- **Fill on demand, keep forever.** The first request for a file fetches it from CollectionSpace with a read-only
  service account and stores it in Serena's own private, KMS-encrypted S3 bucket, keyed by its content hash. Nothing
  is pre-warmed, and nothing cached is ever deleted: a recall stops serving it.
- **Signed links.** Serena answers a servable request with a 302 redirect to a CloudFront signed URL, issued in
  15-minute windows and valid for 15 to 30 minutes. Anything it won't serve gets a 302 to the museum's unavailable
  image, never an error.
- **Restricted files only with a portal's signature.** The ETL decides, with each museum's rules, which files are
  restricted; Serena serves a restricted file only with a valid link the portal signed, and only for kinds the museum
  allows (today Cinefiles' PDFs, signed by Glimmer). Decided October 9, 2026.
- **Internal images only for staff a portal vouches for.** Decided December 25, 2026 (D342 to D345, MON-129): images outside the
  public core, at an address of their own, with a link the portal signs for each image. Built, and turned on
  nowhere yet. See Internal images for signed-in staff.
- **Watermarks are made once.** For a museum that watermarks, Serena makes the watermarked copy the first time it's
  needed, stores it like any other file, and never serves an unwatermarked copy of a size it watermarks.
- **An admin web app from the start.** Museum and team admins see refreshes, alerts and why a file is or isn't served;
  they take files down, change settings and recover from failed refreshes.
- **No personal data in logs.** Which staff member was sent an internal image is kept apart (see The viewing record).

## Serena and its clients

Three things are easy to blur, and this design keeps them apart:

| Part | What it is | Reads | Produces |
| --- | --- | --- | --- |
| The ETL (`cspace-solr-ucb`) | A daily job per museum | CollectionSpace's Postgres | The public Solr core, and the ETL list for Serena |
| The public core | Data | n/a | What every client of the core sees |
| Glimmer, and other clients | Applications | The public core, live | Requests to Serena's URLs |
| Serena | The media server | The ETL list (never Solr) | Images and documents |

Glimmer is the client we know; others may read the public cores, and this design assumes they do. Serena depends
only on the public core, through the ETL list, never on Glimmer. Changes on Glimmer's side (new URL
shapes, a move to Media CSIDs) follow Glimmer's own timeline. The one planned exception is internal images for
signed-in staff, which aren't in the public core (D342).

Two rules follow (decided October 9, 2026):

- **Each refresh date:** the public core and Serena's records describe the same ETL job, except on a failed refresh (see
  The daily sequence).
- **Each release:** Serena serves every URL shape and kind its clients build.

## Background: the legacy imageserver

The legacy `imageserver` is a Django view in
[cspace-webapps-common](https://github.com/cspace-deployment/cspace-webapps-common) (`imageserver/views.py`),
deployed per museum from [cspace-webapps-ucb](https://github.com/cspace-deployment/cspace-webapps-ucb).

- **Flow.** It fetches the requested file from the museum's CollectionSpace with a service account and returns the
  bytes. Every request goes to CollectionSpace: there is no caching anywhere.
- **Sizes.** A per-museum setting (`derivatives_served`) names the sizes it serves.
- **Watermarks.** A museum can turn on watermarking (today only the Botanical Garden does). The watermark is
  composited with ImageMagick on every request.
- **Failures.** Any error returns the museum's "image unavailable" picture (`404.svg`).

What Serena improves:

- **Speed and cost.** No caching, a new connection and login per request, whole files held in memory, and watermarks
  recomputed on every request. Crawlers walking the catalog make every request a slow trip to CollectionSpace.
  Serena fetches a file once and serves it from S3 through CloudFront.
- **Failures you can see.** Serena logs and counts each cause of a file not being served, and shows them in its admin
  app.

## CollectionSpace and ETL facts this design depends on

| Fact | Consequence for Serena |
| --- | --- |
| A Media record links to at most one Blob through its `blobCsid` field. A Blob has no field pointing back. | Serena needs the ETL to tell it each Blob's Media CSID (Jira CSW-1027). |
| Replacing a Media record's image always creates a new Blob record. The old Blob is left orphaned; CollectionSpace doesn't delete it. | A Blob CSID is never reused for different content. |
| The Media service serves a Media record's current file: `media/<csid>/blob/content` and `media/<csid>/blob/derivatives/<name>/content`. It also returns soft-deleted Media records and their files. | Serena fetches through the Media service, after checking the record isn't deleted. |
| Publication (`approvedforweb` / `postToPublic`), sensitivity (for PAHMA, the related Object's status) and access (for Cinefiles, the document's access code and record status) live on the Media, Object and Organization records, not on the Blob. | Serena doesn't evaluate them. The ETL does, per museum, in `cspace-solr-ucb`, and tells Serena the result (see Restricted files). |
| The public core lists Blob CSIDs in `blob_ss`, `card_ss`, the primary image field, the audio, video and 3D CSID fields, (PAHMA) the textures of its 3D models in `d3_texture_csid_ss`, and (Cinefiles) `pdf_ss`. At PAHMA, images that aren't public appear as its placeholder image; the other museums leave them out. Cinefiles documents carry an access code; only code 4 ("World") is public. | The ETL list mirrors these fields, with a kind and an access value per Blob. |
| Cinefiles staff set a document's access in CollectionSpace: "Access code override" on the document (Object) record, otherwise "Publication access code" on the Organization record named in its Source field. The values are PFA Staff Only, In House Only, Campus (UCB), Education (\*.edu) and World. A document's Record status must be approved for it to be in the public core. Cinefiles' ETL has no Media-level publish flag: every Media record of an included document is in the public core. | For Cinefiles, the access code restricts a PDF and the record status removes a whole document; unpublishing a Media record changes nothing. |
| Cinefiles' access code is computed into a table (`cinefiles_denorm.doclist_view`, column `code`) by a daily "denorm" job that Lyrasis runs, not RTL; the ETL reads that table. | Restriction for Cinefiles depends on that job having run. The ETL list script takes a PDF's access from `code_s` in the public core, so Glimmer and Serena agree. |
| The ETL runs daily: cron starts `one_job.sh` at 21:01 server time (`crontab.app_cspace.PROD`, Jira CSW-1029), and it runs the museums one after another (since CSW-865). It empties each core and reloads it in place (delete, commit, then the day's CSV posted to Solr 8 on the ETL server); if a load fails it posts the previous day's CSV again. There is no staging core. Its output is immutable. | New files appear, and CollectionSpace-driven recalls take effect, within about 24 hours. |
| CollectionSpace is hosted at Lyrasis. Designs assume only HTTP Basic authentication (newer CollectionSpace versions also have OAuth2, not checked for the hosted version). | Serena uses one read-only service account per museum, password in Secrets Manager. |
| CollectionSpace generates the image derivatives (Thumbnail, Small, Medium, FullHD, OriginalJpeg) itself. | Serena never resizes. It makes only watermarked copies. |
| Most CSIDs are UUIDs, but CollectionSpace doesn't require it: a record created by an import keeps the CSID it was given. PAHMA's placeholder image has the shorter CSID `59a733dd-d641-4e1a-8552`. | Serena doesn't require a CSID to be a UUID (see URLs). |

Museum users' tolerances: up to 24 hours for new content to appear; 1 to 2 hours for a recall. The 24-hour
recall window through CollectionSpace is accepted for now (October 8, 2026); the admin app's recall covers the
urgent case.

### The Media service's paths

Each path below names a record, and a `GET` returns that record's fields (XML), not a file; adding `/content` to a
Blob's path returns the file itself (Richard, October 24, 2026). The service names are lowercase.

| `GET /cspace-services/…` | Returns |
| --- | --- |
| `media/<media CSID>` | The Media record's fields, with its `blobCsid`; not its file |
| `media/<media CSID>/blob` | The fields of the Media record's Blob record; not its file |
| `media/<media CSID>/blob/content` | The original file (image or document) |
| `media/<media CSID>/blob/derivatives` | The list of the Blob's derivative Blob records |
| `media/<media CSID>/blob/derivatives/<derivative>` | The fields of one derivative's Blob record (for example `Medium`) |
| `media/<media CSID>/blob/derivatives/<derivative>/content` | That derivative's file |

Serena calls the first for its light check, and the third and last to fetch files (see Image fetch). On a museum's QA
instance, which holds a recent copy of production's records but not their files, a copied record's
`media/<media CSID>` answers normally and its `…/blob/content` answers 500.

## Goals, non-goals and constraints

Goals:

- Serve every URL shape and kind Serena's clients build today, unchanged, for all five museums.
- Serve the public only what the ETL lists as public and Serena hasn't recalled.
- Serve internal images to signed-in museum staff, and to no one else (planned, D342).
- Make a repeated request cheap: CollectionSpace is normally asked for a given file only once, ever.
- Watermark for any museum that wants it, now or later, at no per-request cost.
- Scale horizontally; keep all state outside the app's tasks, apart from short-lived caches and counts that a task
  can lose without harm (a museum's settings for a minute, the Past requests page's report for a minute).
- Show what's happening, to the team and to museum admins: requests, cache hits and misses, files not served and why,
  fetch times and errors, daily refreshes.

Non-goals:

- Deciding what is public. That stays in the ETL.
- Cleaning up orphaned Blobs in CollectionSpace. That belongs to whoever runs CollectionSpace.
- Any change to Lyrasis's buckets or configuration.
- Changes to Glimmer, apart from one: Glimmer signs the links it gives signed-in readers to restricted files (see
  Restricted files).

Constraints (also in `CLAUDE.md`):

- Serena never reads CollectionSpace's Postgres or Solr; only the ETL reads Postgres.
- The ETL's output is the first source of servability. Changes to the ETL for Serena must be additive and leave every
  reader of the public core working unchanged.
- Cached files are never deleted.
- No secret or personal data in the repository, a log or a test.

## Architecture overview

```mermaid
flowchart LR
  B[Browser on a portal page] -->|image or document URL| A[Front door: public load balancer + WAF in QA and production; CloudFront + internal load balancer elsewhere]
  A --> S[Serena app: FastAPI on ECS Fargate]
  S -->|servability, recalls, cache index| D[(DynamoDB)]
  S -->|on a miss: Media record, then file| C[CollectionSpace at Lyrasis]
  S -->|store by content hash| K[(S3: private, KMS)]
  S -.->|302 to signed URL| B
  B -->|signed URL| F[CloudFront]
  F -->|origin access control| K
  E[Daily ETL] -->|public core| P[(Solr)]
  P --> G[Glimmer and other clients]
  E -->|ETL API: ETL list| A
  W[Serena worker: ETL list check, ETL list update, watchdog] --> D
  W -->|alarms| N[SNS email]
  M[Admin web app] --> A
```

| Component | What it does |
| --- | --- |
| Serena app | Answers file requests (checks servability, finds or fetches the file, redirects); serves the ETL API and the admin app |
| Worker | Checks each day's ETL list and updates servability from it; runs the watchdog |
| DynamoDB | Servability records, recalls, refreshes, settings, alerts, the cache index, the audit log |
| S3 buckets | One private, KMS-encrypted bucket per museum, holding every file Serena has fetched or watermarked, and each ETL list it has updated from |
| CloudFront | Delivers files from S3 to browsers, only through signed URLs; serves the unavailable images and the generic placeholder picture without a signature |
| Admin web app | Refreshes and alerts, settings, what Serena served and couldn't serve, recalls, placeholder images, why a file is or isn't served |
| SNS | Emails alarms to the team's mailing list |
| CloudWatch Logs | The app's and worker's JSON logs; the admin app's Past requests page queries the app's log with Logs Insights |

## Serving a request

### URLs

Serena answers the paths its clients build today, under each museum's prefix:

- `…/<tenant>/imageserver/blobs/<blob CSID>/derivatives/<derivative>/content`
- `…/<tenant>/imageserver/blobs/<blob CSID>/content` (the original file)
- Cinefiles only: `…/cinefiles/imageserver/blobs/<blob CSID>/content/linked_pdf:<suffix>` and
  `…/content/inline_pdf:<suffix>`, which Glimmer builds for PDFs. The suffix is up to 512 characters with no slash
  (decided October 9, 2026); Serena accepts and ignores it, and never logs it, because it carries the signed-in
  visitor's email address. For a signed-in reader, Glimmer adds a signature as query parameters (see Restricted files).
  Both are also accepted with no colon and no suffix, by the same rules (December 29, 2026): some clients drop a colon
  at the end of an address.
- For clients that use Media CSIDs (pull request 15, decided October 14, 2026, D174 to D178):
  `…/<tenant>/imageserver/media/<media CSID>/blob/derivatives/<derivative>/content` and
  `…/media/<media CSID>/blob/content`. Such a request is answered as a request for the Media record's Blob in the
  ETL list of the last ETL list update (found through the `by_media` index), with every check a Blob request
  gets: listed, kind, access, recall, size. While a replaced image's old Blob is still listed beside the new one, the
  request is served if any of its listed Blobs passes, using the one listed most recently; when none passes, it gets
  the most recently listed Blob's reason, and `not_listed` when the record has none. Media URLs serve public files
  only: a restricted file, and the Cinefiles PDF link suffix, stay with the Blob URLs Glimmer signs. A Media URL uses
  its Blob's cache entries (see Storage), and its "served" and "unserved" lines keep the path as requested.

Anything else under `imageserver/` gets the unavailable image. Serena accepts only these shapes, with a CSID in
CollectionSpace's format and a derivative name from the museum's list, matched exactly. It answers `GET` and `HEAD`,
and ignores any query string apart from the signature parameters on a request for a restricted file (see Restricted
files). A request under a museum Serena doesn't serve gets the default unavailable image.

A CSID is in one of CollectionSpace's two forms, lowercase hexadecimal: 23 characters, 8-4-4-4, as the services API
makes them (PAHMA's placeholder image, `59a733dd-d641-4e1a-8552`), or a whole UUID, 8-4-4-4-12, as an import makes them
(decided December 21, 2026, MON-116, replacing October 9's 1 to 64 letters, digits and hyphens; see Open questions and
findings, CSID forms). The same rule applies to the CSIDs in the ETL list, in each museum's configuration and settings,
in Media look up and in the recall form; the admin app uses the same rule. It keeps malformed paths out; whether a Blob is served is decided only by the
ETL list.

Each museum's list of derivatives (decided October 9, 2026):

| Museum | Derivatives served | Original file of images and catalog cards (`/content`) |
| --- | --- | --- |
| BAMPFA | Thumbnail, Medium | No |
| Botanical Garden | Thumbnail, Medium, OriginalJpeg | No |
| Cinefiles | Thumbnail, Small, Medium, FullHD, OriginalJpeg | Yes |
| PAHMA | Thumbnail, Small, Medium, FullHD, OriginalJpeg | Yes |
| UCJEPS | Thumbnail, Small, Medium, FullHD, OriginalJpeg | Yes |

3D files, PDFs and audio files are served as their original file at every museum, whatever this table says (see Kinds). The lists
match what each museum's portal can request today. Each museum's exact list is to be revisited once
the access logs show which sizes are requested (see Open questions).

### Kinds

Each Blob in the ETL list has a kind (decided October 9, 2026):

| Kind | Served | As | Checks on fetch | Watermarked |
| --- | --- | --- | --- | --- |
| image, card | Yes | Derivatives, and the original where the museum allows it | Image content type, decodable, size limit | If the museum watermarks that size |
| 3D | Yes | The original file only | An allowlist of 3D content types, size limit | No |
| pdf | Yes if its access is public; if restricted, only with a valid signed link | The original file only | `application/pdf`, size limit | No |
| audio | Yes if its access is public (decided December 7, 2026, D312) | The original file only | An allowlist of audio content types, size limit | No |
| video | Not yet (see Open questions) | n/a | n/a | No |

A Blob of any kind whose `access` is restricted is served only as Restricted files says. A request for a derivative
of a 3D, PDF or audio Blob gets the unavailable image (reason "no derivatives for this kind").
Size limits are per museum, set in the admin app. The starting values are 500 MB for images and catalog cards, 1 GB for 3D
files, 200 MB for PDFs (decided October 9, 2026) and 500 MB for audio files (December 7, 2026, D313), for every
museum but Cinefiles, whose PDFs may be 250 MB (MON-136): one of them is 234 MB. The values for production are to be
confirmed (see Open questions).

#### Audio (decided December 7, 2026, D312 to D315; MON-60)

- **Served, as the original file only (D312).** Like a 3D file: a derivative gets `no_derivatives_for_kind`, and a
  Media URL's original (`…/media/<media CSID>/blob/content`) is served like the Blob's. At every museum, not switched on
  per museum: the ETL decides what is listed, and a museum that doesn't want its audio served doesn't list it. No
  museum allows signed access to audio, so a restricted audio Blob gets `restricted`. Video stays refused
  (`kind_not_served`; see Open questions).
- **What's checked on a miss (D313).** The content type, from an allowlist of formats browsers play (see Image
  fetch), and the museum's audio size limit, 500 MB to start, the same as images: the access logs show no whole file
  over 92 MB (`docs/access-log-analysis.md`), but an hour of CD-quality WAV is about 600 MB. Nothing checks the bytes
  themselves, as for 3D files.
- **Playback in a browser (D314).** An `<audio>` element fetches the file in Range requests while it plays, though
  the legacy logs show none. They go to the signed CloudFront URL Serena's `302` named: CloudFront answers a Range
  request from its edge cache or from S3, with a `206`, checking the signature each time, and its response headers
  policy (`Cache-Control`, CORS) applies to the `206` too. The signed URL's life stays 15 to 30 minutes, as for every
  kind: a player that asks for more of the file after its URL expired (it paused a large download and resumed, or the
  listener seeks into a part not yet downloaded) gets CloudFront's `403` and stops; reloading the page gets a new URL.
  The access logs show audio is small (PAHMA's whole-file answers: 99% under 13 MB, at most 55 MB), so a browser
  usually has the whole file within seconds. A longer life for audio alone was set aside: a recall would then take
  longer than the 1 to 2 hours it may (see Signed URLs). Testing checklist section 78 checks playback on ucb-stage2.
  CORS needs no change (D205): a plain `<audio>` element doesn't need it, and `<audio crossorigin>` gets it.
- **PAHMA's portal doesn't play audio through the imageserver (found December 8, 2026).** Glimmer's PAHMA pages play
  audio and video from the portal's own `/cspace-services/blobs/<blob CSID>/content` path (`render_audio_csid` and
  `render_video_csid` in Glimmer's PAHMA helpers), which goes to CollectionSpace without the legacy imageserver. That
  is why the access logs show no Range requests. So serving audio changes nothing on those pages until Glimmer links
  to the imageserver URLs (`…/pahma/imageserver/blobs/<blob CSID>/content`), on Glimmer's own timeline; Serena serves
  audio to any client that uses them.
- **An admin's size limits saved before audio was served (D315).** The Settings table keeps an admin's size limits
  as one set, by kind. A set saved before audio was served has no audio limit: the starting value fills it in, kind
  by kind, so the admin's other limits and settings still apply (without that, the whole set would fail its check and
  every one of the museum's settings would go back to its starting value).
- **In the admin app.** Settings has "Largest audio file fetched (MB)". Media look up names the kind "audio file",
  shows only its original size, and a derivative's refusal reads "An audio file is served only as its original file".
  The admin app shows no preview of an audio file the ETL lists (the admin API's 404 says "An audio file: no
  preview."), as for 3D, so it never asks CollectionSpace for such a file's derivative. A Blob the ETL doesn't list
  has no kind in Serena, so for it, as for any file of unknown kind, Media look up's "In CollectionSpace now" panel
  and file dialogs ask CollectionSpace for the record's largest size. The admin API passes the answer on only if it's
  a picture or a PDF within the size limit, so an unlisted audio file shows no picture, and the cost is one request
  to CollectionSpace per look up (decided December 8, 2026).

### Restricted files

Any museum may have images or documents that mustn't be public: PAHMA and Cinefiles do today. Which files are
restricted is decided by the ETL, with each museum's own rules; Serena never encodes a museum's rule (decided October
9, 2026). It sees only the result, per Blob, in the ETL list:

| In the ETL list | Meaning | Serena |
| --- | --- | --- |
| Not listed | Not in the public core | Never serves it to the public (`not_listed`); only to signed-in staff, where a museum has a staff key (D342) |
| `access` restricted | In the public core, but only for readers a portal vouches for | Serves it only with a valid signed link, for a kind the museum allows signed access to; otherwise never |
| `access` public | Public | Serves it to anyone |

What each museum's ETL does today:

| Museum | Withheld or restricted by the ETL |
| --- | --- |
| PAHMA | Images not approved for the web, or whose Object is sensitive: left out of the public core and shown as its placeholder image (see Placeholder image). |
| Cinefiles | Documents whose record status isn't approved: left out, with all their files. PDFs of documents whose access code isn't World: listed with `access` restricted; Glimmer shows them only to readers signed in to it, who have accepted Cinefiles' copyright terms. Page images of those documents: public, which Cinefiles staff accept (October 9, 2026). See The ETL list for the rule. |
| BAMPFA, Botanical Garden, UCJEPS | Files their ETL rules don't publish: left out. |

Signed access is part of each museum's configuration (its YAML file; not a setting admins change), listing the kinds
it applies to: Cinefiles allows it for `pdf`; no other museum allows it today, and no museum for `audio` (D312). A restricted Blob of any other kind,
or at a museum without signed access, is never served.

#### Signed links

A portal vouches for a reader by signing the link. Today that is Glimmer, for Cinefiles' PDFs: it adds four query
parameters to the PDF links it renders for a signed-in reader (decided October 9, 2026):

```
…/cinefiles/imageserver/blobs/<blob CSID>/content/linked_pdf:?exp=<exp>&uid=<uid>&kid=<kid>&sig=<sig>
```

- `exp`: the link's expiry, in Unix seconds (UTC): 1 to 11 digits. Glimmer sets it 15 minutes ahead.
- `uid`: the reader's account ID in the portal: 1 to 20 digits (Glimmer's `User#id`). Never an email address;
  anything but digits is refused as `signature_invalid` (decided October 9, 2026).
- `kid`: the ID of the key that signed it: 1 to 64 letters, digits, dots, hyphens and underscores.
- `sig`: HMAC-SHA256 of the string `v1`, `<tenant>`, `<blob CSID>`, `<exp>`, `<uid>`, joined by newlines (no
  trailing newline), in base64url without padding: exactly 43 characters.

Each parameter appears once; other query parameters are ignored, so one added by a browser or mail client doesn't
break a link (decided October 10, 2026). Serena accepts a signed link on any URL for the Blob's original file:
`…/content`, `…/content/linked_pdf:…` and `…/content/inline_pdf:…`.

Test vector, with an example key that isn't a secret:

```
key:     example-key-not-a-secret
string:  v1\ncinefiles\n0a1b2c3d-1111-2222-3333-444455556666\n1791590400\n12345
sig:     pZqh6CO0MnUTOb6m_KMQtytCwTauTCXr5ZZb-5aGDWg
```

**What Serena checks,** for a restricted Blob of a kind the museum allows signed access to, as part of step 2 of a
request (see The steps):

- the four parameters are present and well formed, and `kid` names one of the museum's keys (current, or previous during a rotation);
- the signature matches, recomputed over the tenant and Blob CSID in the path and compared in constant time;
- `exp` hasn't passed and is no more than 60 minutes ahead, with 60 seconds of clock difference allowed at both ends
  (decided October 10, 2026).

The signature is checked where a restricted Blob would otherwise be refused, after the Blob is found listed and of a
kind Serena serves; a valid one lets the rest of step 2 run, so a recall still wins and a derivative of a PDF is
still refused. On a public Blob a signature isn't checked (decided October 10, 2026).

If they pass, the request goes on like any other and gets a 302 to a CloudFront signed URL, with the usual 15-to-30
minute life (decided October 9, 2026); the 302 is sent with `Cache-Control: no-store`, so the browser asks Serena
again next time. Like any signed URL, the CloudFront URL works for whoever holds it until it expires, as Glimmer's
signed link does for its 15 minutes.

If they don't pass, the unavailable image, with the reason `restricted` (none of the four parameters, or a kind
without signed access), `signature_invalid` (some parameters missing, malformed or repeated, an unknown key ID, or a
signature that doesn't match) or `signature_expired`. If the museum allows signed access but Serena has no usable key
for it (no secret named for it, or a secret with no usable key: see Keys), a request with any of the four parameters
gets the unavailable image with `signing_not_set_up`, before the parameters are checked, and a warning naming the
museum, never the parameters, the `uid` or a key: a configuration problem in Serena, not the portal signing badly
(decided October 21, 2026, D239). A request with none of them is still `restricted`. If the museum's keys can't be
read, Serena fails closed: the unavailable image with `internal_error`, and a warning naming the museum (decided
October 10, 2026). A public Blob is served with or without a signature.

**Keys.** One per museum and environment, generated by the DevOps team from 32 random bytes in base64
(`openssl rand -base64 32`, 44 characters) and used as that string's UTF-8 bytes, as in the test vector; Serena
ignores a key shorter than 32 characters. Each has a key ID, which isn't secret. Serena's copy is one Secrets Manager
secret per museum, named in `SERENA_SIGNING_KEY_SECRET_IDS` and read through the 5-minute secret cache:
`{"current": {"kid": ..., "key": ...}, "previous": {"kid": ..., "key": ...} or null}` (decided October 10, 2026). The
portal keeps only the current key, in its own secret store (Glimmer: its Rails encrypted credentials). A rotation
needs no deploy: put the new key in `current` and the old one in `previous`; after 5 minutes switch the portal to the
new key; after at least 60 more minutes (the longest a link lives) set `previous` to null. A museum that allows
signed access needs a usable key: with no secret named for it, or with both entries malformed or shorter than 32
characters, its signed links get `signing_not_set_up` (decided October 21, 2026, D239), and at startup Serena warns
about a museum with signed access and no secret named.

**Logs.** The signature, `exp` and the keys are never logged. The reader's `uid` is neither logged nor recorded
unless a museum wants records of who read which file (F8). The log entry for a file served on a signed link records
that it was signed and the key ID, so the team can tell when a previous key is no longer used (decided October 10,
2026).

**Timeline.** Glimmer's change is a story in the HMP project. Cinefiles moves to Serena only once Glimmer signs its
links in production (see Migration).

### Internal images for signed-in staff (decided December 25, 2026, D342 to D345; MON-129)

**Built, and off.** It was built in six pull requests (the order approved by Richard, December 25, 2026), and none turned
it on: that takes a staff key, and no museum has one.

| | What | State |
| --- | --- | --- |
| 1 | The signature, the staff keys and the staff path, which serves only files listed as public and not recalled (step 1 of Finding the file) | Built |
| 2 | Internal images with a Media record: the search, their own storage and cache index entries, five-minute URLs, the staff share of the concurrency limit; recalled files served as internal | Built |
| 3 | The daily check, and files with no Media record | Built |
| 4 | AWS: the staff keys' secrets and the command that makes and rotates them, the CloudFront path, the bucket policy, the app's permission to store under `internal/objects/`, and the address rules | Built |
| 5 | The admin app's recall wording and staff mark in Past requests; tests that `fill-cache` and `replay` skip staff requests | Built |
| 6 | The viewing record (D345) | Built |

Museum staff use portals that also show files that aren't in the public core: the internal portals and PAHMA's 3D
viewer, both in the webapps. An **internal image** here means any file of a kind Serena serves that isn't listed as
public, 3D models included: not in the ETL list, listed as restricted, or recalled. Serena serves these to staff whom a
portal vouches for. The rules for the public don't change: the ETL list decides what is public, and a public address
never serves an internal image. Every signed-in staff user of a museum's portal may see every internal image of that
museum, so Serena has no permission to work out.

#### A staff request

1. The page asks the portal for `/<tenant>/staffimages/blobs/<blob CSID>/…`, the address the internal portals use
   today, so no page changes.
2. The portal checks the sign-in, on every image, and answers `302` to the same path on Serena, signed for one minute.
   Signing out therefore takes effect on the next image.
3. Serena checks the signature, finds the file, and answers `302` to a CloudFront signed URL good for five minutes.

The portal never carries the file. Serena doesn't know or care how the portal signs its staff in; it trusts only the
signature. A portal that anyone can make an account on must never hold a staff key, so a staff Glimmer would be a site
of its own, with staff-only sign-in and its own key.

**The path.** `…/<tenant>/staffimages/blobs/<blob CSID>/derivatives/<derivative>/content` and
`…/staffimages/blobs/<blob CSID>/content`. Originals are allowed at every museum, because the 3D viewer needs them, and
so is every derivative name in the Derivatives table under URLs, whatever the museum's own list. The path refuses
everything without a valid staff signature, and `imageserver/` never accepts one.

**Staff see a museum's watermark too (D347, December 28, 2026).** The Botanical Garden asked for this. For a size the
museum watermarks, staff get the public's watermarked copy of a public file. An internal file is watermarked before it's
stored, so Serena keeps no unwatermarked copy of that size under `internal/objects/` either (see Watermarks). Sizes the
museum doesn't watermark, the original among them, have no watermark for staff.

**The signature, version 2.** Like a signed link to a restricted file (see Signed links): HMAC-SHA256, the parameters
`exp`, `uid`, `kid` and `sig`, a current and a previous key. The differences:

| | Version 1, restricted files | Version 2, staff |
| --- | --- | --- |
| Signed text, joined by newlines | `v1`, tenant, Blob CSID, `exp`, `uid` | `v2`, `staff`, tenant, the path from `blobs/` on, `exp`, `uid` |
| Covers the size asked for | No | Yes |
| `uid` | The portal's account ID, digits | A code for the person (see The viewing record): 43 characters of base64url |
| Link's life | 15 minutes; Serena refuses over 60 | 1 minute; Serena refuses over 5 |
| Keys | One per museum | One per museum and portal, never shared with version 1 |

The clock difference allowed stays 60 seconds at both ends. A link of one version is never accepted as the other. Keys
are kept as version 1's are: a Secrets Manager secret on Serena's side, the portal's own secret store on the other. **A
museum with no staff key has no staff images,** which is how this is turned on, and off, for each museum.

Test vector, with an example key and an example person's code that belong to no one:

```
key:     example-key-not-a-secret
string:  v2\nstaff\npahma\nblobs/0a1b2c3d-1111-2222-3333-444455556666/derivatives/Medium/content\n1791590400\nZXhhbXBsZS1jb2RlLW5vdC1hLXJlYWwtcGVyc29uLTA
sig:     0frrTSzwlyjSYGu0VgH5LwfMrRTO5_17-Mx9fbqi2pQ
```

Each portal's keys are one secret, in the form of version 1's (`current` and `previous`), named in
`SERENA_STAFF_KEY_SECRET_IDS` by museum and portal: `{"pahma": {"webapps": "…"}}`. So a portal's key can be rotated or
withdrawn alone, and the key ID says which portal signed. Serena refuses to start if one secret is named twice, or is
also a version 1 secret. If two portals' keys have the same key ID, neither is used, with a warning. If one portal's
secret can't be read, only links that may need it are refused (`internal_error`); another portal's still work.

**What a refused link gets:** the unavailable image, with version 1's reasons: `restricted` with none of the four
parameters, `signature_invalid`, `signature_expired`, or `signing_not_set_up` at a museum with no usable staff key. The
path's shape is checked first (`unknown_path`, `bad_csid`, `derivative_not_served`).

**In AWS, two steps turn it on for a portal.** The setting `STAFF_PORTALS` names each museum's portals
(`pahma=webapps`); a deploy then makes an empty secret for each, `serena-<env>/<museum>/staff-key-<portal>`, and the
museum's CloudFront path and permissions. Then `./serena aws staff-key <museum> <portal>` puts in the first key, after
asking, and Serena starts accepting that portal's links. Until then a link gets `signing_not_set_up`. The same command
rotates the key; run twice, it retires the old one within five minutes, which is also the quickest way to turn a portal
off. With `STAFF_PORTALS` empty there is no secret, no path and no permission.

**No address rule for the staff path.** It is open to whoever can reach the public image paths: staff work from
anywhere, and the signature is what authorizes a request. In a personal environment the allowed addresses apply to it,
and to internal files, as to everything else.

#### Finding the file

The ETL list gives a Media CSID only for what is in the public core. For anything else, Serena asks CollectionSpace the
first time (D342). The steps for a valid staff request:

1. **Listed as public, and not recalled:** served as the public file, from the same stored copy. Most images on an
   internal portal are public too.
2. **Known as internal:** Serena has the file at this size, and checked its Blob in the last 24 hours. Served, without
   asking CollectionSpace.
3. **Otherwise, look it up.** Search the Media service for the record whose `blobCsid` is this Blob, as the recall form
   does. The record must exist, not be soft-deleted, and still name this Blob. Then fetch the file through the Media
   service, check it as in Image fetch, store it, and remember the pair and the time. If Serena already has the file,
   only the check is made.
4. **No Media record names the Blob:** check that the Blob exists and isn't deleted, then fetch the file from the Blobs
   service. In PAHMA QA more than half of the 3D models have no Media record (counted December 25, 2026), and staff
   see them today. This is the second exception to "every call goes through the Media service", after D330, and is for
   valid staff requests only. A Blob whose Media record is soft-deleted is refused, not served this way, and so is one
   that Serena knows had a Media record (below).

**What is remembered is per Blob, not per size:** the Media record that named it, or that none did, and when that was
checked. So a page that shows a thumbnail and then a larger size makes one check, and a "no" stops every size at once. A
size Serena doesn't have yet is always checked before it's fetched, whatever the time, since the Media service returns
the record's current file.

In step 3, a record Serena already knows of is asked first: the one that named the Blob last time, or the one the
ETL list gives for a restricted or recalled file. Only if it no longer names the Blob does Serena search. Naming the Blob
matters because the Media service returns the record's current file: without that check, staff asking for a recalled
image's old Blob would get its replacement. If several records name the Blob, any that isn't soft-deleted will do; if
all are soft-deleted, the answer is `media_deleted`.

**A replaced image** leaves its old Blob in CollectionSpace with no Media record naming it, just like a Blob that never
had one. Serena tells them apart by what it remembers and by the ETL list: if it knows of a record that had the Blob,
and none names it now, the answer is `no_media_record`, and step 4 isn't tried. An old Blob that Serena first hears of
after the replacement can't be told apart, and is served by step 4. The portals' pages link to a record's current Blob
once their index is refreshed, so after that staff would need the old Blob's address.

No list gives the kind of a file found by steps 3 and 4, so it comes from the file's content type, by the lists in Image
fetch; a type on none of them is refused (`wrong_content_type`), and so is a derivative that isn't an image
(`no_derivatives_for_kind`). The size limits are the museum's own, by kind. A failure that would repeat is remembered as
a public file's is, but apart from it, and isn't shown in Media look up.

**Why once a day.** No daily list says that an internal record was deleted or its image replaced. Checking again when 24
hours have passed limits how long staff could still see it to a day. If CollectionSpace doesn't answer when a check is
due, the image isn't served (`cspace_unavailable`); until it's due, an outage doesn't matter.

**The search is fast enough, in QA.** Timed on December 25, 2026 against PAHMA QA's 1.1 million Media records, with a
different Blob each time: 100 searches one at a time took 0.24 seconds at the median and 0.36 at most; 100 more, four at
once, took 0.51 and 0.65. Production wasn't timed.

**Staff browsing never holds up the public portals.** Staff requests that need CollectionSpace take at most 2 of the
museum's 4 simultaneous calls per task (`STAFF_CONCURRENCY`), as recalls do, and the two together at most 3, so one is
always left for the public. A public file that staff are the first to ask for counts too. Staff requests are also
answered on 16 threads of their own per task, so a page of images waiting for those calls doesn't hold the threads that
answer the public.

**Considered and not chosen:**

- **A second ETL list, made from the internal core.** It would need work at every museum's ETL and miss new uploads
  until the next day, as well as files in neither core. It's the fallback if the search proves too slow in production,
  behind the same address: it would fill in the pairs ahead of time.
- **One ETL list with internal files marked restricted.** One wrong field would make an internal image public.
- **A second Serena for staff.** Two of everything to run, for few users.

#### Keeping internal images out of public places

| Where | What keeps them out |
| --- | --- |
| Public addresses | They read only the ETL list. An internal image gets the same unavailable image as a CSID that doesn't exist |
| Storage | Their own prefix, `internal/objects/<sha256>`, and cache index entries of their own, `<tenant>#internal#<blob CSID>#<derivative>`, with what was last checked of the Blob in `<tenant>#internal#<blob CSID>#record`. A public request never reads them. A file that is both public and internal is stored twice, never shared. CloudFront may read this prefix, and the app write it, only in the bucket of a museum named in `STAFF_PORTALS` |
| CloudFront | Their own path, `/<tenant>/internal/objects/*`, with caching off and signed URLs good for five minutes from the request |
| Browsers | `Cache-Control: private, no-store` on both redirects and on the file: kept with the stored object, and set by CloudFront |
| Logs | The usual line, marked as a staff request (`staff: true`), with the portal and key ID of a valid link, and `internal: true` when the file served is internal: never the signature or the `uid` |
| QA | `fill-cache` and `replay` read production's log, and skip lines with either mark, whatever their path |

Staff answers carry `Access-Control-Allow-Origin: *`, as public ones do (D205), for the 3D viewer. It opens nothing:
the signature is what authorizes a file, and no cookie is sent. To test in a browser before the viewer moves.

Which bucket holds internal files is a setting per museum, the museum's own bucket at first. A separate bucket is a
later question; the prefix, the path and the setting keep it possible.

**When an image changes:**

- **It stops being public.** The next ETL list drops it, public addresses refuse it, and staff still see it.
- **It becomes public.** The next ETL list adds it, and it's fetched again as a public file.
- **It's recalled.** A recall is for the public only: staff still see the image, served as an internal one while the
  recall is active. The Recalls page and the recall form say so, at a museum with a portal in `STAFF_PORTALS`.
- **It's deleted in CollectionSpace.** Staff stop seeing it within a day. As with public files, Serena keeps its copy.
  There is no quicker way to hide an image from staff; a museum that needs one would need a new action.

#### The viewing record (D343, D345)

Serena records who was given which internal image. The portal knows the person but not whether the image is internal;
Serena knows the opposite, so the portal puts a code for the person in the signed link, and Serena writes the record.

- **One record for each internal image served:** the time, the museum, the portal, the person's code, the Media and
  Blob CSIDs and the size. A public image isn't recorded, unless it's recalled at the time.
- **The code** is the HMAC-SHA256 of the person's CollectionSpace username, in base64url, made by the portal. Serena
  never receives the username. A portal's own account number wouldn't do: a portal may number its accounts afresh, and
  the same number would then mean someone else. The key is separate from the signing keys and isn't rotated with them,
  since every code would change.
- **Reading it.** To see what a person opened, the DevOps team makes the code from the username. To see who opened an
  image, it makes the codes of the museum's users and compares.
- **No record, no image** (D345). The record is saved before the image's address is given. If it can't be saved, the
  staff member gets the unavailable image (`internal_error`), and the log says so, without the code. Public images don't
  need one.
- **Where** (D345). A DynamoDB table of its own, `serena-<env>-viewing-record`, apart from Serena's logs, which still
  hold no personal data. It has its own encryption key.
- **Kept 90 days** (D345; `SERENA_VIEWING_RECORD_DAYS`), then deleted by DynamoDB, which can take a few days more; the
  command below leaves out a record whose time is up. It has no point-in-time recovery, which could bring back deleted
  records for another 35 days.
- **Who may read it** (D345). Only the DevOps people named in the private setting `VIEWING_RECORD_READERS`, through an
  AWS role of its own, with `./serena aws viewing-record`. Nothing of it is in the admin app: a museum asks DevOps. The
  table's own policy refuses everyone else in the account, administrators and the deployer included: only that role
  reads, only the app adds, and nobody changes, deletes or copies a record. An administrator could remove that policy,
  or give themselves the role; CloudTrail records both, and each time the role is taken.
- **What it can't say.** It shows what a page asked for, thumbnails included, not what someone looked at, and nothing
  about images seen in CollectionSpace itself or through a link passed on within its few minutes.

These records are personal data about staff. Before they are turned on at any museum: tell the staff, and name the
readers (see Open questions and findings).

The table and its key are in every environment, so that taking a portal out of `STAFF_PORTALS` deletes no records. The
table's policy, and the app's permission to add, come with the first portal, and the role with the first reader.

### The steps

```mermaid
sequenceDiagram
  participant B as Browser
  participant S as Serena
  participant D as DynamoDB
  participant C as CollectionSpace
  participant K as S3
  B->>S: GET blobs/<blob>/derivatives/<size>/content
  S->>D: servability record for <blob>, recall for its Media
  alt not servable
    S-->>B: 302 to the unavailable image
  else servable
    S->>D: cache index for <blob, size, watermark>
    alt hit
      S-->>B: 302 to signed URL
    else miss
      S->>C: GET media/<media CSID>
      alt Media gone or soft-deleted
        S-->>B: 302 to the unavailable image
      else exists
        S->>C: GET media/<media CSID>/blob/derivatives/<size>/content
        S->>K: PUT objects/<sha256> (only the watermarked copy, for a size the museum watermarks)
        S->>D: write cache index
        S-->>B: 302 to signed URL
      end
    end
  end
```

1. **Parse.** Check the path's shape, the tenant, the CSID's format and the derivative name. If any fails: the
   unavailable image.
2. **Servability.** Read the servability record for `<tenant>#<blob CSID>`; it must exist, its kind must be one Serena
   serves, and its access must be public, or restricted with a valid signed link for a kind the museum allows signed
   access to (see Restricted files). The request must fit the kind: a derivative only of an image or catalog card, and an
   image's or catalog card's original file only where the museum serves originals. Then read the recall record for its Media
   CSID, strongly consistent, so a recall takes effect on the next request; an active recall means not servable. If
   not servable: the unavailable image, with the reason (see Requests Serena doesn't serve).
3. **Cache index.** Look up `<tenant>#<blob CSID>#<derivative>`, or for a watermarking museum the watermarked entry for
   the museum's current watermark settings (see Watermarks). On a hit, go to step 6.
4. **Light check (miss only).** GET the Media record named in the servability record. If it's gone or soft-deleted:
   the unavailable image, and nothing is fetched. Serena doesn't read the record's `blobCsid`.
5. **Fetch and store (miss only).** GET the file through the Media service, write it to the task's local disk while
   hashing it, check it for its kind (see Image fetch), upload it to S3 under its hash if not already there, and write
   the cache index. For a size the museum watermarks, make the watermarked copy on the local disk first, and store and
   index only that (see Watermarks).
6. **Redirect.** Answer 302 with a CloudFront signed URL for the object.

The museum's placeholder image is served the same way, but from the source an admin chooses for it: a Media record, a
Blob or an uploaded image (see Placeholder image). Until one is chosen, its requests get Serena's generic picture.

### After an image is replaced

Replacing a Media record's image creates a new Blob; the ETL job picks it up the next day. Until then, clients still
request the old Blob CSID (decided October 9, 2026):

- **Cache hit:** the old image, until the next daily update drops the old Blob.
- **Cache miss:** the Media service returns the Media record's current file, so the client gets the new image a day
  sooner. The old Blob's cache entry then points to the new file until the next daily update drops it; the bytes are
  stored once, by hash.
- **The old image's bytes are never fetched on a miss.** A deleted or soft-deleted Media record gets the unavailable
  image.

An image replaced with one that should be restricted, before the restriction reaches the public core, would be served
on a miss until the next daily update: the same 24-hour window as any recall through CollectionSpace. The admin
app's recall covers the urgent case.

### Responses

| Case | Response |
| --- | --- |
| Servable | 302 to a CloudFront signed URL; `Cache-Control: private, max-age` no longer than the URL's remaining life (a restricted file through a signed link: `no-store`, see Restricted files). On the staff path, every answer is `private, no-store` |
| Not servable, unknown path, bad CSID, size not allowed, kind not served | 302 to the museum's unavailable image; `Cache-Control: no-store`, so a later change takes effect at once |
| CollectionSpace failed or timed out on a miss | 302 to the unavailable image; `no-store`; counted and logged as an upstream error |
| Serena itself failing (DynamoDB unreachable and so on) | 302 to the unavailable image; logged as an internal error. Serena fails closed: when it can't check, it doesn't serve |

Serena never returns an error page or a stack trace to the browser. An address outside `imageserver/`, `staffimages/`,
the admin app and Serena's two APIs that matches nothing gets a short plain-text 404, "Not found.", with
`Cache-Control: no-store` (Richard, October 14, 2026): never JSON, and never a list of Serena's addresses. `/admin/v1/`
and `/etl/v1/` keep their JSON errors.

### Requests Serena doesn't serve

Every request answered with the unavailable image is logged with its reason (decided October 9, 2026). Each case has
its own reason, so the admin app can say why a file isn't served:

| Reason | When |
| --- | --- |
| `unknown_museum` | A museum Serena doesn't serve |
| `unknown_path` | Not one of the shapes in URLs |
| `bad_csid` | The CSID isn't in CollectionSpace's format |
| `derivative_not_served` | A derivative not on the museum's list |
| `not_listed` | The Blob isn't in the ETL list of the last ETL list update |
| `kind_not_served` | Video, for now (audio is served since December 7, 2026, D312) |
| `restricted` | A restricted Blob requested without a signed link, or of a kind the museum doesn't allow signed access to |
| `signature_invalid` | A signed link that is malformed (a `uid` that isn't digits included), has an unknown key ID or doesn't match |
| `signature_expired` | A signed link that has expired, or expires too far ahead |
| `no_derivatives_for_kind` | A derivative of a 3D, PDF or audio Blob |
| `original_not_served` | An image's or catalog card's original file, where the museum doesn't serve originals |
| `recalled` | The Media record has an active recall in Serena |
| `placeholder_not_set` | The museum's placeholder image while no picture is chosen for it: Serena's generic picture, not the unavailable image |
| `watermark_not_built` | Not given any more (D346, D347), but in earlier log lines: a size the museum watermarks, before Serena made those copies |
| `media_gone` | A miss: the Media record isn't in CollectionSpace (404 on the light check) |
| `media_deleted` | A miss: the Media record is soft-deleted. For an internal image, at the daily check too; if it has no Media record, the Blob is soft-deleted |
| `no_media_record` | A valid staff link for a file that isn't public: the Media record Serena knew of no longer names the Blob, and no other does (the image was replaced, or the record is gone) |
| `no_file` | A miss: the Media record exists, but CollectionSpace has no such file or size (404). For an internal image, also a Blob that isn't in CollectionSpace |
| `cspace_unavailable` | A miss: CollectionSpace didn't answer, or answered 429, 502, 503 or 504 after the retries, or the file broke off part-way or took longer than the limit on a whole fetch |
| `cspace_refused` | A miss: CollectionSpace answered 401 or 403, or Serena has no account for the museum, or no answer it can read: a problem with Serena's account or configuration |
| `cspace_error` | A miss: CollectionSpace answered any other unexpected status (a 500 included, which isn't retried): a problem with that record or file. In UC Berkeley's QA instances, a 500 for a file usually means its file isn't in QA's storage (seen November 5, 2026). Split from `cspace_refused` on November 6, 2026, so that its alarm stays for the account |
| `wrong_content_type` | A miss: a content type the kind doesn't allow, or a "PDF" without `%PDF-` in its first 1024 bytes |
| `too_large` | A miss: over the museum's size limit for the kind |
| `not_decodable` | A miss: an image or catalog card that doesn't decode |
| `watermark_failed` | A miss: the file was fetched, but its watermarked copy couldn't be made |
| `fetch_busy` | A miss: not enough local disk to fetch it now |
| `delivery_not_set_up` | Servable and stored, but Serena has no CloudFront signer to deliver it with: an AWS environment whose first signing key isn't made yet (`./serena aws deploy` makes it; decided October 19, 2026) |
| `signing_not_set_up` | A signed link at a museum that allows signed access, but Serena has no usable signing key for it (no secret in `SERENA_SIGNING_KEY_SECRET_IDS`, or none of its keys usable), or a staff link at a museum with no usable staff key: a configuration problem in Serena, not the portal (decided October 21, 2026, D239) |
| `internal_error` | Serena couldn't decide (for example, DynamoDB unreachable) |

The reasons for a miss were decided October 10, 2026 (see Image fetch). The "unserved" log line holds the museum, the
reason and the path, with the PDF link suffix removed, and where the request came from (D318); a `cspace_error` line
also holds what CollectionSpace answered (D319). Never an IP address, a query string or an email address. A
request under a museum Serena doesn't serve is logged with no museum, so no museum's admins see it. The admin app's
Past requests page reads these lines, with the "served" ones (see Admin web app, The Past requests page). Until October 12,
2026, each task also counted them in an Unserved requests table, for a page of its own; the Past requests page replaced
both (D102). A list of the files Serena knows it can't serve was planned too, and dropped (D115): the Past requests page
shows every unserved request by reason, and "Media look up" explains any one file.

### Signed URLs

- CloudFront signed URLs with a trusted key group, canned policy (an expiry only). The private key is in Secrets
  Manager, `{"key_pair_id": …, "private_key": "<PEM>"}` (RSA 2048, as CloudFront requires); only the app's task role
  can read it, and each task reads it again every 5 minutes, so a rotation needs no restart.
- **The signing key (decided October 20, 2026, D200).** `./serena aws` makes the key pair: the first deploy makes
  the first one and `./serena aws cdn-key` rotates. The private key goes straight from `openssl` into the secret, held
  in its `AWSPENDING` version until CloudFront trusts the new public key, then made current with its key ID. The
  public keys, the current one and the one before it, are in an SSM parameter (`/serena-<env>/cloudfront-public-keys`)
  that Terraform reads into the key group, so a URL signed with the previous key keeps working after a rotation (a
  URL lives at most 30 minutes; rotations are further apart). No private key is in Terraform's state or a file.
  Until the secret has a key ID, the app signs nothing and answers with the unavailable image ("delivery not set up"):
  in an environment with a pipeline, a first key that CloudFront trusts before `cdn-key` has finished it (DP12;
  decided November 2, 2026).
- One distribution per environment (`SERENA_CDN_BASE_URL` is its address): in personal environments and stage 1 the
  same one as the app's; in QA and production a distribution for the files and the unavailable images only, at its
  own `*.cloudfront.net` address, beside the app's load balancer (D289, D293, D301). A stored file's URL is
  `<base>/<tenant>/objects/<sha256>` (decided October 9, 2026). Each museum has a cache behavior,
  `/<tenant>/objects/*`, to its bucket; a CloudFront Function removes `/<tenant>` from the path, so the object's key
  stays `objects/<sha256>` (D195). In personal environments and stage 1 that function also applies the address rules;
  in QA and production it only rewrites the path, and the signature is the files' only gate (D307). These paths never clash with the
  legacy `/<tenant>/imageserver/…` paths, which go to the app.
- **Origin access control (D196).** Each bucket's policy lets only this distribution read, and only under
  `objects/` (never the ETL lists); the KMS key's policy lets CloudFront decrypt for this distribution only.
- The 302 to a signed URL carries `Cache-Control: private, max-age=<the URL's remaining life>`. The URL is never logged:
  the log line says only that the museum's file was served from the cache.
- 15-minute windows: a URL's expiry is the end of the 15-minute window after the current one, so every request for
  the same object in the same window gets the same URL (the browser can reuse it) and each URL lives between 15 and
  30 minutes.
- CloudFront adds `Cache-Control: private, max-age=900` to every delivered file (a response headers policy, whatever
  the object carries), so a browser doesn't keep using a file much past its URL's life (decided October 20, 2026,
  D198; the stored objects carry only their content type).
  - CloudFront adds it to its own error responses too, such as the 403 for an expired or badly signed URL: a
    response headers policy can't tell a 403 from a 200, and a viewer-response function doesn't run for 400 or
    higher. It's harmless: the browser keeps the 403 only for that exact URL, and a URL that failed never becomes
    valid later (an expired or bad signature stays so; Serena signs with a new key only after CloudFront trusts it).
    The alternatives, `Cache-Control` on each stored object or a Lambda@Edge function, cost more than the header
    does (seen in testing, October 20, 2026).
- **CORS (decided December 7, 2026, D205).** Every answer on the image paths carries `Access-Control-Allow-Origin: *`:
  Serena's `302`s (to a signed URL and to the unavailable image alike), and CloudFront's delivered files and
  unavailable images (a `cors_config` on both response headers policies: any origin, `GET` and `HEAD`, no
  credentials). A viewer that reads a file from script, such as PAHMA's 3D viewer (x3dom reads the model with
  `XMLHttpRequest`), needs every response in the redirect chain to carry it: QA showed the model never loading
  without it (MON-57). Any origin, not a list of the portals: after a cross-origin redirect the browser sends
  `Origin: null`, so no list could match at CloudFront, and the signed URL, not a cookie, is what authorizes a
  file, so no credentials are involved. The legacy imageserver sends the same. Only simple requests are expected
  (`GET` with no custom headers), so there is no preflight; the image paths don't answer `OPTIONS`. With the
  webapps load balancer's redirect (D311), its own `302` is the first hop and needs the header too (see Routing).
- CloudFront caches delivered files at its edges (AWS's CachingOptimized policy): it checks the signature first, and
  the signature's query parameters aren't in the cache key, so the edge cache works across windows. Files are
  content-addressed, so a cached copy is never stale (D197; checked by hand, testing checklist section 25).
- After a recall, no new URL is issued. A URL already handed out works until it expires (at most 30 minutes), and a
  browser may keep showing an image it already has for up to 15 minutes more: about 45 minutes in all, within the
  1 to 2 hour tolerance.
- **Single-use URLs: not adopted (assessed October 20, 2026).** A URL that works only for its first request was
  considered and set aside:
  - CloudFront can't do it: a signed URL's policy holds an expiry, an optional start time and an optional IP range,
    and it works for any number of requests within them; CloudFront keeps no record of which URLs were used. Single
    use would need Serena to send every file itself (no CDN, every byte through Fargate, PDFs up to 250 MB) or a
    Lambda@Edge check against DynamoDB on every request (a new part, in us-east-1, and latency on every image).
  - It would protect little. The public URLs (`/<tenant>/imageserver/…`, Blob and Media paths alike) don't change, and
    each request to one gets a fresh signed URL after Serena's checks, so a single-use signed URL stops no one who
    can ask again. The protection is that a restricted, recalled or unlisted file never gets a signed URL at all.
  - It would break ordinary use: PDF viewers and video players fetch a file in several range requests; browsers
    retry, prefetch and reload; link previewers (Slack, email scanners) would use the URL up before the person.
  - Cinefiles' restricted PDFs (see Signed links) are the one place Serena could do it, since it checks Glimmer's
    signature itself and could record each link's first use; previewers and reloads would still use links up, so a
    short expiry fits better there too.
  - If signed URLs are to be tightened, the cheaper ways are a shorter life (Serena redirects at once, so 1 to 2
    minutes would do instead of 15 to 30) and a custom policy tying each URL to the requester's IP address (a copied
    URL fails on another network; viewers whose address changes mid-session, on some mobile networks and VPNs, could
    see a failure). Not decided: see Open questions.
- Without CloudFront (local development only, `SERENA_LOCAL_CDN`, which needs a local DynamoDB endpoint), Serena signs with a key
  of its own, made when it starts, and serves the files itself at `/local-cdn/<tenant>/objects/<sha256>`, checking the
  signature and expiry, and answering one byte range with a `206` as CloudFront does, so audio plays on the local
  stack too (D314). In AWS that path answers 404. With neither, a servable file gets the unavailable image
  (`delivery_not_set_up`, decided October 19, 2026) and Serena logs a warning that no signer is configured.

### Unavailable images

Each museum has its unavailable image (today `404.svg`, the same file for every museum), which CloudFront serves
without a signature: `<base URL>/<tenant>/unavailable.svg`, where the base URL is a setting
(`SERENA_UNAVAILABLE_BASE_URL`, the distribution's address in AWS). A museum Serena doesn't serve gets
`<base URL>/default/unavailable.svg`. In AWS the files are in a small static bucket per environment (S3-managed
encryption, private, read through origin access control), which Terraform fills from `backend/serena/static/`; they
are served with a Content-Security-Policy that lets the SVG draw but never run a script or load anything (decided
October 20, 2026, D199). Without a base URL (local development and tests), Serena serves the file itself at
`/unavailable/<tenant>.svg`, with the same policy. Both carry `Access-Control-Allow-Origin: *` (D205), so a viewer
that reads from script gets the unavailable image rather than a CORS error. (Decided October 9, 2026.)

Browsers aren't the only readers of these files. CollectionSpace's reports ask for images at the legacy URLs too, and
their SVG reader (Batik) stops on an element SVG 1.1 doesn't define, which fails the whole report. So the static SVG
files hold only SVG 1.1 elements, and a test checks it (December 25, 2026).

Browsers and CloudFront keep the static files for five minutes, so a changed one is seen soon after a deploy. Each file
in the bucket carries `Cache-Control: public, max-age=300` itself: without it CloudFront keeps a file for a day, whatever
header it adds for browsers (December 25, 2026).

The unavailable image is distinct from the placeholder image, which is a real Blob in the public core that Serena
serves like any other (see Placeholder image). Beside the unavailable images, `<base URL>/default/placeholder.svg` is
Serena's generic "Image restricted" picture, for a placeholder image no picture is chosen for (locally,
`/placeholder.svg`). Whether museums want a different unavailable image
for "recalled" than for "not found" is an open question.

## Servability

### Terms

The words this document, the code, the ETL API and the admin app use for the daily work (agreed October 11 and 12,
2026):

| Term | Meaning |
| --- | --- |
| ETL job | The ETL's daily work for one museum (`cspace-solr-ucb`), from extracting the data to Serena's part |
| Solr refresh | The ETL job's step that replaces the public core's documents with the day's |
| ETL list | The list of the Blobs Serena may serve, made from the live public core (see The ETL list). Called the servable list until October 28, 2026 (Richard): the code, the ETL API, the tables, the S3 keys and the file's name keep "servable list" names until a later change |
| ETL list script | The ETL's script, on the ETL server, that makes a museum's ETL list from its live public core. Called the servable list script until October 28, 2026 (Richard); the ETL's own name for it changes on the ETL team's timeline |
| `blobmedia_ss` | The public core's field that pairs each Blob with its Media record: `<blob CSID>:<media CSID>` |
| Refresh | Serena's record of one museum's day: it takes an ETL list through the ETL list check and the ETL list update |
| Refresh date | The Pacific date a refresh started on; a refresh's ID is `<tenant>-<refresh date>-<n>` |
| Daily sequence | The steps the ETL job and Serena take each day (see The daily sequence) |
| ETL list check | The worker's checks of an uploaded ETL list, the delta threshold among them, before anything changes |
| Delta threshold | The largest share of rows, as a percentage, that may be added, removed or changed since the last ETL list update |
| ETL list update | The worker's update of the servability table from an ETL list that passed the check. Called the servability update until October 28, 2026; the code keeps that name. The admin app's state for it is "Applying the ETL list" |
| First ETL list update | A museum's first, which has nothing to compare with, so the delta threshold doesn't apply |
| Open and closed refresh | A refresh is closed once it is `updated` or `abandoned`, and open until then |
| Current refresh, pending refresh | The admin app's words (October 28, 2026): the current refresh is the newest `updated` one, which Serena serves from; the pending refresh is the open one, if any. The app never says "close" |
| Dry run | Manual refresh's check of an ETL list that changes nothing and makes no refresh |
| Failed refresh | A day when the public core was refreshed but Serena wasn't updated: its ETL list didn't arrive, failed the check, or its ETL list update failed. An admin repairs it |
| Retry the ETL list update | An admin action on a refresh whose ETL list update failed |
| Override the delta threshold | An admin action on a refresh that failed only on the delta threshold: its ETL list is checked again without it |
| Admin refresh | A refresh an admin starts in the admin app with an ETL list made by the ETL list script, to repair a failed refresh (`POST /admin/v1/museums/{tenant}/refreshes`) |
| Rerun the ETL job | The ETL team runs a museum's ETL job again, the same day |
| Recall | An admin's stop on serving a Media record's files, in Serena, until a refresh on a later day no longer lists them as public (see Recalls) |
| Recall ended | A refresh ended a recall: its ETL list no longer has the recalled Blob as public |
| Release | The admin action that ends a recall a refresh kept, when CollectionSpace is right |
| Cancel recall | The admin action that undoes a recall no refresh has decided yet (a mistake) |
| Media look up | The admin app's page that says why Serena serves a file or not |
| Past refreshes, Past requests | The admin app's pages of the last 30 days' refreshes, and of what Serena served and couldn't serve |

Retired words: run (now refresh), night (refresh date), nightly (daily), preflight (ETL list check), apply
(ETL list update; since October 28, 2026, Apply refresh is Manual refresh's last step), change threshold (delta threshold), partial night (failed refresh). Retired with what they
named (October 12, 2026): the Solr refresh status report (`solr-load`) and "Record the Solr refresh". Retired on
October 13, 2026, after the admin app's UI review (D134, D135): takedown, take down and taken down (now recall and
recalled, everywhere: the API, the recalls table, audit actions, alert kinds and the logged reason `recalled`), "Look up
a file" (Media look up), and the Refreshes and Requests pages' names (Past refreshes, Past requests). The decisions D114
to D131 are written with the new words.

### Records

One DynamoDB table each, named `<prefix>-<name>` (the prefix per environment), on-demand. Keys are a partition key and,
where the table is read as a list, a sort key:

| Table | Partition key | Sort key | Fields |
| --- | --- | --- | --- |
| Servability | `<tenant>#<blob CSID>` | | museum, Blob CSID, Media CSID, kind, access, and when the row was last written new or changed (`listed_at`, so a Media URL can pick the Blob listed most recently, D175); indexed by `<tenant>#<media CSID>` (`by_media`) and by museum (`by_tenant`, for the ETL list update) |
| Recalls | `<tenant>#<media CSID>` | | indexed by museum (`by_tenant`, for the Recalls page and the ETL list update); the Blob CSID the Media record had when it was recalled; who, when, why; and, once an ETL list update has kept it because the same Blob is still listed as public, which refresh kept it (D119). A recall that ends is deleted; its history is in the audit log (see How a recall ends) |
| Refreshes | `<tenant>` | `<refresh date>#<nnn>` (sorts by refresh date, then refresh) | refresh ID, refresh date, state, the upload (SHA-256, rows, size, S3 key), the ETL list check's result, the ETL list update's counts, an admin's override, a manual refresh's list (its refresh date, and the refresh an ETL list came with), the worker's claim (owner, heartbeat), an update's progress, timestamps, reasons |
| Settings | `<tenant>` | | an admin's values (as JSON) for the watchdog deadline, ETL poll interval and step timeout, delta threshold, size limits, audit retention and where the placeholder image comes from (a Media CSID, a Blob CSID, or what an uploaded image is and its hash; D169, D329), over the starting values in configuration, and a version (each change is a conditional write on it, so two admins can't undo each other's change); a value outside the allowed bounds is refused, and one that isn't valid is ignored; each task reads them again after a minute |
| Alerts | `<tenant>` | `<refresh date>#<kind>#<subject>` | kind, subject, message, created, emailed, acknowledged by and when; read by the admin app for its bell, banner and Alerts page |
| Cache index | see Storage | | |
| Audit log | `<tenant>` | `<time>#<admin>#<random>` (the random part keeps two actions in the same microsecond apart) | the admin action, its target, details (before and after, for a setting); kept for the museum's audit retention (90 days to start; an admin's setting: 90 days, or 6, 12, 18, 24 or 36 months), the worker removing older entries once a day by the setting then in force (decided October 12, 2026, D97, D98) |
| Admin sessions | SHA-256 of the session's token | | museum, admin, started, last seen; expire by TTL after 8 hours |
| Fetch failures | `<tenant>#<blob CSID>#<derivative>`, as the cache index | | the reason, when the fetch failed, and until when the task that tried won't ask CollectionSpace again; written by the fetcher, read by Media look up; expire by TTL (MON-64) |
| Viewing record | `<tenant>#<blob CSID>` | `<time>#<random>` | who was sent an internal image: the time, the portal, the person's code, the Media CSID and the size; indexed by person; deleted after 90 days; its own key, and locked to one reader's role (see The viewing record, MON-129) |
| Request counts | `<tenant>` | `<YYYY-MM-DD>` (a UTC day) | the day's served requests that were cache hits and misses, its unserved requests by reason, and when the worker counted them; kept for good (see The Past requests page, Daily request counts; issue #96) |

A Blob is servable when its servability record exists, its kind is served, its access is public (or restricted, with a
valid signed link where the museum allows it), and its Media CSID has no active recall. The table holds the Blobs in
the ETL list of the last ETL list update. The museum's placeholder image must be listed there too, like any other (decided
October 9, 2026).

### The ETL list

The list of the files Serena may serve: every Blob the public core links to, with the Media record to fetch it
through, its kind and who may see it. Serena checks it (the ETL list check) and updates its servability table
from it (the ETL list update). It was called the Blob-to-Media file until October 11, 2026.

Made each day per museum by the ETL list script, on the ETL server, from the museum's live public core, after the
Solr refresh (Jira CSW-1027; decided October 11 and 12, 2026, D68 and D84). The script is the ETL team's, in
`cspace-solr-ucb`: Serena never reads Solr. Made from the live core, the list matches what the public core's clients
see, even when the Solr refresh fell back to the previous day's data, and it can be made again at any time.

- Each public core document carries `blobmedia_ss`, one `<blob CSID>:<media CSID>` value per Blob in its image, card,
  audio, video, 3D and PDF fields, written by each museum's merge step (D69). The script takes Media CSIDs from it.
  The field is additive: Glimmer and other clients ignore fields they don't use. Media CSIDs are identifiers, not
  personal data.
- Tab-separated, UTF-8, header `blob_csid`, `media_csid`, `kind`, `access`; named
  `servable-list.<tenant>.<YYYY-MM-DD>.tsv` (Serena returns the name when a refresh starts).
- One row per Blob CSID in the public core's image, card, audio, video, 3D, 3D texture and PDF fields: no more and no
  fewer.
- **Textures of 3D models (decided December 23, 2026, D341; Jira MON-120 and CSW-1059).** A 3D model's color comes from
  a separate image, its texture, which the X3D file names by its image server address. PAHMA doesn't approve textures
  for the web, so that they don't appear among an object's images, and agreed that the textures of public models may be
  served. PAHMA's ETL finds them by reading each public model, and lists them in their own public core field,
  `d3_texture_csid_ss`, as kind image. It reads the models from Serena's public address, so a new model's texture is
  listed the day after the model. A texture is left out when the images of an object it belongs to are withheld. The
  rule is the ETL's; Serena treats a texture as any other image.
- `kind`: image, card, audio, video, 3D or pdf. A Blob in several fields takes the first that applies of pdf, 3D, card,
  image.
- `access`: public or restricted, set per row by the museum's own rules (see Restricted files). Today only Cinefiles
  has restricted rows:
  - kind pdf: public only if the document's `code_s` (the `code` from `cinefiles_denorm.doclist_view`) is 4, World;
    any other code, and no code at all, is restricted;
  - every other kind, a restricted document's page images included, is public (decided October 9, 2026).

  How `code` is computed (in the denorm job's `doclist_view.sql`): the document's Access code override if it has one;
  otherwise its Source's Publication access code; a document with neither an override nor a Source gets 4, World. A
  value the SQL doesn't recognize gives no code, so the PDF is restricted: today that includes
  "Education (\*.edu)", which CollectionSpace stores with an asterisk and the SQL doesn't. Only documents whose
  Record status is approved are in the table at all.
- Only the museum's placeholder image may have an empty `media_csid`.
- Immutable once uploaded: Serena keeps a copy of each ETL list it receives in S3. The ETL server doesn't need to
  keep them, since the script can make the list again (D76).

### The daily sequence

Per museum (decided October 11 and 12, 2026, D70, D71, D80 and D81):

1. Extract and merge, as today, writing `blobmedia_ss` too.
2. The Solr refresh, as today, with its fallback to the previous day's data if the load fails.
3. Run the ETL list script: it makes the ETL list from the live public core.
4. Start a refresh with Serena; it returns the ETL list's file name.
5. Upload the ETL list.
6. Ask Serena to check it. If the check passes, Serena does the ETL list update at once.
7. Poll until the refresh is `updated`, `check_failed` or `update_failed`, and report the outcome.

Serena's part never stops or undoes the Solr refresh (D71). If Serena can't be reached, a step doesn't finish within
Serena's timeout, the check fails or the ETL list update fails, the ETL job reports it and carries on: the public
core keeps the day's data, and Serena keeps its last ETL list update until an admin acts. That is a failed refresh.
Serena raises an alert for a failed check or ETL list update at once, and the deadline alert when the refresh due by
the next deadline isn't `updated` in time (see Watchdog and alerts). An admin brings Serena up to date (see Admin actions on refreshes):

- The check failed only on the delta threshold: override the delta threshold, after making sure the change is
  expected (for example a museum republished many images).
- The check failed otherwise (a malformed list): once the cause is fixed, the ETL team reruns the ETL job, or an admin
  runs the ETL list script again and starts a manual refresh.
- The ETL list update failed: retry the ETL list update once whatever stopped it is fixed.
- The ETL list never reached Serena: run the ETL list script on the ETL server, then start a manual refresh
  (or start one with one of the ETL's recent lists).
- Or wait: the next day's refresh catches up.

So on a failed refresh the public core and Serena can differ for up to a day. Version 1 accepts that; changing both or
neither is for later (D77; see Open questions and findings).

The principle (decided October 9, 2026): if the ETL job succeeded (a working public core and a valid servable
list), an admin can always bring Serena up to date. The steps are in the recovery runbook, `docs/runbook.md` (a draft,
to review with the DevOps team; F2).

### The ETL API

Under `/etl/v1/`, over HTTPS, through the front door like every other path but never cached, and accepted only from
the ETL server's address (`ETL_CIDRS`: checked by the CloudFront Function in personal environments and stage 1, D185;
by the load balancer's listener rules in QA and production, D291). Each museum has its own bearer
token, kept in Secrets Manager on Serena's side and in the ETL server's own secret store; during a rotation Serena
accepts the old and the new token. Errors are `application/problem+json` with reasons, never internals.

Tokens (decided October 9, 2026): one Secrets Manager secret per museum, `{"current": …, "previous": …}`, each token at
least 32 characters (a shorter one is never accepted). Each task reads it again every 5 minutes, so a rotation reaches
every task within 5 minutes without a restart: put the new token in `current` and the old one in `previous`, give the
ETL team the new token (or nothing, where the ETL server reads its token with its own role: Deploys, The ETL's token),
then clear `previous`. Tokens are compared in constant time and never logged; at any log level
the AWS libraries' own logging stays at warnings, since at debug it would log a secret's value.

| Method | Path | What it does |
| --- | --- | --- |
| `GET` | `/etl/v1/ping` | Checks connectivity and the token; answers with the museum the token belongs to, and nothing else |
| `POST` | `/etl/v1/museums/{tenant}/refreshes` | Starts a refresh: Serena assigns the refresh ID and refresh date, and returns the ETL list's file name, `poll_interval_seconds`, `step_timeout_seconds` and the links for the refresh's other calls. If a refresh for that museum and refresh date is still open, returns it |
| `GET` | `…/refreshes/{refresh_id}` | The refresh's status |
| `PUT` | `…/refreshes/{refresh_id}/servable-list` | Uploads the ETL list (`text/tab-separated-values`, gzip allowed), with `X-Row-Count` (data rows) and `X-Content-SHA256` (of the uncompressed file) |
| `POST` | `…/refreshes/{refresh_id}/check` | The ETL list check and, once it passes, the ETL list update (202; poll until `updated`, `check_failed` or `update_failed`). Allowed once an ETL list is received, and again after a failed check with a corrected ETL list |
| `GET` | `/etl/v1/museums/{tenant}` | The latest updated refresh (`404` if there is none yet) |

Refresh states: `started` → `received` → `checking` → `check_failed`, or `updating` → `updated` or `update_failed`.
A manual refresh goes through the same states and updates as soon as its check passes, as an ETL refresh does
(decided October 28, 2026, mockup version 55; before, its passed check waited in a `waiting` state for an admin to
run the update, MR9). An open refresh becomes `abandoned` when a later refresh date's refresh or a manual refresh
closes it. Rules:

- A call out of order gets `409`. Repeating a call is safe: starting a refresh returns the open refresh; asking for an ETL list check
  that is queued, running or done returns the refresh as it is (`202` while queued or running, `200` once done);
  uploading the same ETL list changes nothing; a corrected ETL list may replace the previous one while the
  refresh is `started`, `received`, `check_failed` or `update_failed` (so a rerun of the ETL job repairs either), and
  must then be checked again; asking for a check of a `check_failed` refresh without a corrected list returns it as
  it is.
- A refresh's refresh date is the Pacific date when it starts. A new refresh for the same refresh date is allowed once the
  previous one is closed (`updated` or `abandoned`): that is how the ETL brings Serena up to date again the same day,
  and the API has no "force" option (Richard, October 13, 2026, D149): the delta threshold guards against a broken ETL
  run, so only an admin overrides it, in the admin app. Starting a later refresh date's refresh, or a manual refresh,
  closes an earlier open refresh as `abandoned`, except one the worker is checking or updating, which is never abandoned.
- If the open refresh is one the worker is checking or updating, a later refresh date's refresh isn't started: `409`, and the
  ETL tries again until its step timeout, then carries on without Serena (decided October 9, 2026). So a museum has
  at most one open refresh, always its newest.
- A refresh's ID is `<tenant>-<refresh date>-<n>` (for example `pahma-2026-10-10-1`), `n` counting the refreshes started that day
  (up to 999).
- A refresh in `check_failed` or `update_failed` stays open until an admin acts on it, the ETL team reruns the ETL job,
  or the next day's refresh starts.
- Every refresh response carries `poll_interval_seconds` and `step_timeout_seconds` (15 and 1800 to start), which admins
  change per museum in the admin app. The ETL's own HTTP calls use a connect timeout of 10 seconds, a read timeout of
  60 seconds and up to 3 retries with backoff.
- The ETL can't override Serena's checks. Overriding the delta threshold for one refresh (for example after a museum
  republishes many images) and retrying an ETL list update are admin actions (see Admin actions on refreshes).
- Every state change is a conditional write on the refresh's current state, so two calls at once can't both succeed.

Uploads (decided October 9, 2026): the body is streamed to the task's disk while it's decompressed, hashed and
counted, then stored gzip-compressed in the museum's bucket at `servable-list/<refresh ID>/<file name>.gz`. At most 500 MB
uncompressed (a setting, `SERENA_UPLOAD_MAX_MB`). A gzip body is decompressed in bounded pieces, so a small body that
expands hugely is refused like a large one. The format is checked by the ETL list check, not here.

Answers: `200` or `201` (a refresh started), and these problems:

| Status | When |
| --- | --- |
| `400` | A header missing or malformed, or a body that isn't valid gzip |
| `401` | No token, or one Serena doesn't know |
| `403` | The token is for another museum (decided October 9, 2026) |
| `404` | A museum Serena doesn't serve, or no such refresh |
| `409` | A call out of order for the refresh's state, or a later refresh date while the worker is busy |
| `413` | A file larger than Serena accepts |
| `415` | A body that isn't `text/tab-separated-values`, or an encoding other than gzip |
| `422` | A file that doesn't match its `X-Row-Count` or `X-Content-SHA256` |
| `503` | Serena can't check right now (its tokens, its records or the museum's bucket unavailable or not configured); try again |
| `500` | Anything else unexpected; a reason, never internals; try again |

The API's OpenAPI description, with examples, is generated from the code. A copy is kept in the repository as
`docs/api/etl-v1.json`, and CI fails when the copy no longer matches the code, so the ETL team can read it on GitHub.
The admin app has a button that opens the same documentation.

### ETL list check and ETL list update

The worker (a separate process, as in the BMU: `python -m serena.worker`) does both, from work queued in the Refreshes
table, so a restart never loses a step.

- **Finding and holding work** (decided October 9, 2026): every 5 seconds the worker reads each museum's newest refresh
  (a museum has at most one open refresh, always its newest). A refresh in `checking` or `updating` is claimed with a
  conditional write that sets an owner and a heartbeat; the heartbeat is renewed every 30 seconds while the step
  runs. A step whose heartbeat is more than 5 minutes old was interrupted, and another pass claims it and starts it
  again; both steps are safe to repeat. One worker task to start.
- **The ETL list check** reads the uploaded ETL list and checks, failing on any of (decided October 9, 2026):
  - a header other than `blob_csid`, `media_csid`, `kind`, `access`, tab-separated; a missing header (empty file);
  - a line without exactly four fields; a line that isn't UTF-8; a line ending in CR (lines end in LF; the last may
    have no LF);
  - a Blob or Media CSID outside Serena's rule (see URLs); a kind or access value not in the file's lists;
  - an empty `media_csid`, except for the museum's placeholder image;
  - a Blob listed twice;
  - more change than the delta threshold allows (below).

  It warns, without failing, when the museum's placeholder image isn't listed and when one Media CSID is listed
  for several Blobs. The refresh shows the result: the rows, added, removed and changed counts, the delta as a percentage,
  the number of problems and the first 20, each with its line number, field and what is wrong, never the value. When
  the check passes, the refresh goes to `updating` at once and the worker does the ETL list update (D80).
- **The delta threshold** (decided October 9, 2026): the ETL list is compared with the last updated refresh's, as
  kept in S3. The added, removed and changed rows (a changed Media CSID, kind or access), as a percentage of that servable
  list's rows, may be at most the museum's delta threshold (5% to start, a per-museum setting). A museum's first
  ETL list update (no updated ETL list yet, or an empty one) has nothing to compare with, so the delta threshold
  doesn't apply to it; the refresh's warnings say so, and every other check still does. An admin can override the delta
  threshold for one refresh (below).
  Wherever a check's delta is past the threshold (the check, the override banner and the override dialog, on a
  refresh's page and on Manual refresh), the admin app shows the percent in red and how many times the threshold it is
  ("3.8 times the 5% threshold"). From 10 times the threshold, a red note under the check and in the dialog says the
  list is far past it, with the rows of the last ETL list update and of this list, and that a change this large is
  usually a first load or the wrong file; once the threshold is overridden, the banner says it instead (issue #120,
  decided October 27, 2026, mockup version 47). The 10 times is fixed, not a setting: the note changes neither what
  Serena serves nor whether an override is allowed.
- **The ETL list update** reads the museum's rows from the servability table itself, through its `by_tenant` index,
  so it is right even after an ETL list update that stopped partway (decided October 9, 2026). It writes the rows that
  tighten first, then those that publish (see Tighten first, publish last below), each new or changed row with the
  time it was written (`listed_at`); unchanged rows aren't touched. Writes are batched (25 at a time). A whole ETL
  list update that fails is tried twice more before the refresh ends `update_failed` with the reason. The refresh
  shows the counts: deleted, written, unchanged.
  **Throttling** (November 30, 2026, after PAHMA's first production load failed three times with
  `ThrottlingException`, some 722,000 rows in, and the worker's retry finished it 16 minutes later): throttling isn't
  a failure. A batch that DynamoDB throttles, whether it leaves some writes unprocessed or refuses the whole batch
  (`ThrottlingException`, `ProvisionedThroughputExceededException`, `RequestLimitExceeded`), is sent again after a
  wait that starts at 50 ms and doubles up to 10 seconds; only a batch still throttled after 5 minutes fails the
  update (the reason says `Throttled`). The wait carries over to the next batches, halved each time one goes
  through, so a throttled update slows to the rate DynamoDB takes instead of pressing on at full speed, and is back
  to full speed once DynamoDB keeps up. Any other error fails the update at once.
  **Memory** (November 5, 2026, after a first load of some 970,000 rows ran a 1 GiB worker out of memory, over and
  over: each new worker claimed the stale step and ran out again): the update holds the ETL list's rows (about 270 MB
  for a million) and, besides them, only the Blob CSIDs to write. It compares the table's rows a page at a time
  without keeping them, and makes each batch's requests just before sending it. `tests/test_servability_update.py`
  fails if an update of 200,000 rows uses more than 20 MB beside them.
  The check holds two ETL lists at once, the previous one and the new one. A passed check goes straight on to the
  update, which loads the new list again, so the worker lets the previous list go first (December 21, 2026: until then
  it stayed in memory through the update, which made the update the night's peak). Measured with two synthetic lists of
  969,400 rows, 98 rows apart, in a Linux container of 1 GiB, the worker's whole memory: 658 MB at most in the check,
  before and after the change; in the update, 777 MB before and 510 MB after. The check is now the peak, about 64% of
  the worker's 1 GiB instead of 76%, and it grows with the list. `tests/test_worker.py` fails if the previous list is
  still held when the update starts.
  **Progress** (November 5, 2026): once it knows what to write, the update counts its writes done and in all, and
  the worker sends them with each heartbeat; the refresh's page shows them while it applies (see Admin web app), and
  they're removed when the worker lets the refresh go. DynamoDB takes at most about 1,000 writes a second for one
  `by_tenant` key (one museum), so a first load of a million rows takes at least some 17 minutes, and a faster one is
  throttled (see Throttling above).
  **An update that failed partway** (decided October 28, 2026): the batches are not one all-or-nothing change, so
  what was done stays. Failing while deleting, some Blobs the new ETL list drops are no longer served; failing while
  writing, all of those are gone and some of the new and changed rows are written, the rest not. Serena then serves
  some of each ETL list, never a Blob the new one dropped. Retrying is always safe: each try reads the table again and
  does only what's left, and "Retry the update" or the next refresh finishes the job. A worker that dies mid-update
  doesn't cause this: its heartbeat goes stale and another pass finishes the step. Two rules keep the partial state
  harmless and short (Richard, October 28, 2026):
  - **Tighten first, publish last.** The order is by effect, not by kind of write: first the deletes of Blobs the new
    ETL list drops and every change that makes a file less available (public to restricted, a changed Media CSID or
    kind); then the new rows and every change that makes one more available. An update that stops partway then never
    serves a file it shouldn't: the worst is some newly listed files not served yet, which fails closed.
  - **Retry by itself.** The worker tries an `update_failed` refresh's update again every 10 minutes for up to 6 hours
    (starting values), so the partial state lasts minutes once its cause clears, not until an admin notices. While it
    retries, the alert, the refresh's page and the pending card say so ("Serena tries the update again every 10
    minutes, until <time>"); "Retry the update" still tries at once, and applying another ETL list still replaces
    it. The refresh keeps `retry_until`, set when its update fails straight after its check (6 hours on) and kept
    by every retry; a corrected ETL list from the ETL clears it. A retry that fails the same way adds nothing to the
    refresh's reasons. After the last try, a second alert says Serena has stopped retrying and an admin is needed.
    A failed update usually
    means DynamoDB is failing, and while it is Serena can't look a file up, so it serves the unavailable image
    anyway: the partial state shows only once DynamoDB answers again.

  The admin app flags the current refresh "partly replaced" while the pending refresh is `update_failed` (see Admin
  web app). A revert to the last updated ETL list isn't offered: that list is older than the public core the portals
  show, so it would serve files since dropped or restricted, and it is itself an update that can stop partway;
  Manual refresh can apply a previous ETL list if an admin chooses to, with the older-list warning. The worker raises the
  alert at once ("An ETL list update failed", emailed through SNS once it's recorded), audits the outcome, and logs a
  warning for each failed try. All but the log are stored in DynamoDB too, so during a DynamoDB outage they can wait:
  an alert that can't be recorded is raised again by the watchdog's later passes and emailed once DynamoDB answers,
  and a refresh that can't be marked `update_failed` stays `updating` until its stale heartbeat lets another pass try
  again. The team always hears, but in an outage the email can come after DynamoDB is back. The ETL job's polls read
  the refresh too, so in that case the job reports Serena unreachable or its step timeout, not the failed update; and
  Serena records no progress for a failed update, so neither the ETL nor the admin app can say how far it got (see
  Open questions).
- **Recalls, after the ETL list update.** Once the update has succeeded, the worker goes through the museum's
  recalls and ends the ones the new ETL list shows CollectionSpace has caught up with (see How a recall ends,
  D119). The refresh shows how many it removed and how many it kept.
### Admin actions on refreshes

Decided October 11, 2026 (settling F5), and revised October 12, 2026 (D73 to D75, D82, D83). Any admin of the museum
may take these actions; each needs a typed reason (up to 500 characters, no personal data), is recorded in the
refresh's reasons and the audit log, and is offered only on the museum's newest refresh, in the state it applies to
(a manual refresh starts a refresh of its own).

**A refresh's reasons in two lists** (issue #120, decided October 27, 2026, mockup version 47). Serena records each
reason with its kind (`reason_kinds`, one per reason, beside `reasons`, which stay plain strings for the ETL API, the
watchdog and the audit log): `problem` (a problem in the ETL list, a failed update, a refresh abandoned when a
later refresh started), `admin` (a retried update, a manual refresh, and the refresh a manual refresh replaced) or
`override`. The admin API returns `reason_kinds` with every refresh. A reason
recorded before has no kind and counts as `problem`; since every later reason has one, the kinds stored belong to the
newest reasons. A refresh's page shows **What went wrong** (`problem`) and **What admins did** (`admin` and
`override`), each "None." when empty, in place of Reasons. The override's line there says who and when ("Delta
threshold overridden by <admin> at <time>; its reason is in the banner above."); for a refresh from before, the line
Serena wrote for its override still counts as the override's. The app never guesses a list from a reason's words.
The actions:

- **Retry the ETL list update.** On an `update_failed` refresh: it goes back to `updating` and the worker does the
  ETL list update again, at once (the worker also retries by itself, see An update that failed partway).
  **Whoever comes second** (decided October 28, 2026, mockup version 56, Richard): a retry, an admin's or the
  worker's, moves the refresh to `updating` with a conditional write, only while it is still `update_failed` and the
  museum's newest refresh, so two retries never run at once and one never acts on a refresh another admin has
  replaced. An admin who comes second (another admin retried first, or applied an ETL list in Manual refresh, which
  replaced the failed refresh) gets `409` saying who or what got there first; nothing changes and their reason isn't
  recorded. The page says so in red above the steps ("Not retried: <admin> retried it first, and Serena is applying
  the ETL list now.") and reloads the refresh, so it shows its real state and no Retry button. A worker retry that
  comes second skips the refresh. An admin's retry is recorded in the refresh's reasons with who made it ("ETL list
  update retried by <admin>: <reason>"), which is how the `409` names them; the worker's adds none, and the `409`
  then says Serena retried it.
- **Override the delta threshold.** On a `check_failed` refresh whose only problem is the delta threshold: it goes
  back to `checking`, and the worker checks the same ETL list again, skipping only the delta threshold (every
  other check still applies); on a pass it does the ETL list update. The refresh's reasons and its check's warnings
  say so. Nothing is left armed, so there is nothing to expire or cancel, and an override only ever applies to a
  ETL list an admin has looked at. Each override raises an alert, so the team is emailed every time. The refresh
  keeps the override's time, admin, kind and reason (`override`: `at`, `by`, `kind`, `reason`; an override made before
  October 26, 2026 has only `at`, and one made before issue #120 no `kind`), and the admin API returns it with every
  refresh, in lists too (issue #108, decided October 26, 2026, mockup version 44). **Why the change is expected**
  (issue #120, decided October 27, 2026, mockup version 47): the override dialog asks first for its kind (`kind`:
  `first_load` "First load", `bulk_change` "Known bulk change in CollectionSpace", `testing` "Testing" or `other`
  "Something else"; required), then the reason in the admin's own words, at least 20 characters (spaces run together
  count once; "Say a little more: at least 20 characters (7 so far)."), so the audit log says why. Serena checks both
  (422 otherwise) and stores the kind beside the reason; the banner, the refresh's reasons, the alert email and the
  audit log give both, the kind's words first ("Known bulk change in CollectionSpace: …"). The other dialogs'
  reasons don't change. The refresh's page shows it in a banner under the state line, in the warning colour with a
  shield icon, and leaves the reason out of What admins did; while the worker checks again, the failed check's delta threshold
  problem is struck through with "(overridden)"; a re-check that fails on something else has a "Delta threshold
  overridden" chip by its heading. While a refresh is `checking` or `updating`, its page loads it again every 5
  seconds, as background requests (they don't count as activity); so do Past refreshes, while any refresh it lists is,
  and Overview, while its newest refresh is (decided October 27, 2026, mockup version 48), each until none is. Past
  refreshes, kept alive, stops while another page is shown. Past refreshes and Overview show a shield after the
  state, with who and when in a tooltip and for screen readers. So that an overridden refresh never reads like a
  healthy one (issue #110, decided October 26, 2026, mockup version 45): once it's updated, its state reads "Updated
  by override", in the warning colour with the shield, on its page, Past refreshes and Overview; the banner leads with
  "A safety check failed, and an admin overrode it" and how far the list went past the delta threshold; the check's
  heading reads "failed, overridden by admin" while the worker checks again and once the check passes, never "passed"
  on its own, with no chip, since the heading says it; and on Past refreshes an overridden refresh's row has a bar in
  the warning colour down its left edge. Above Past refreshes' table, "All · Overridden (<n>)" shows every refresh or only those an
  admin overrode, like Alerts' All and Waiting (issue #120, decided October 27, 2026, mockup version 47): All is the
  default, the choice is kept in the address as `show=overridden`, the menu opens the page on All, and "No overridden
  refreshes in the last 30 days." when there are none. It needs nothing new from Serena: it reads each refresh's
  `override`.
- **Manual refresh** (the admin app's Manual refresh page; issue #118, decided October 27, 2026, from MR1 to MR15 and
  mockup versions 49 and 50; reworked October 28, 2026, mockup version 55, Richard; called an admin refresh in D66,
  D75 and D82, and Start a refresh before). An admin replaces the current ETL list, when a refresh failed or its ETL
  list didn't reach Serena, with one from a previous refresh or one they upload. **A dry run first, then Apply.**
  The admin API: `POST …/servable-lists/{refresh ID}/dry-run` and `POST …/servable-lists/dry-run` (the upload as
  the body) answer with the check, when and against which update, and store and audit nothing; Apply is `POST
  …/refreshes/from-list` or `POST …/refreshes` (the upload again), with the override's kind when there is one
  (`kind`, `X-Override-Kind`) and the pending refresh the admin confirmed stopping (`open_refresh`,
  `X-Open-Refresh`).
  - **The choice.** "Replace with:" **Choose from previous** (one of the museum's 10 most recent ETL lists from the
    ETL, `GET …/servable-lists`: one per refresh, that refresh's last, whatever its outcome, never a manual refresh's;
    each with its refresh, refresh date, upload time, rows, SHA-256 and the refresh's state) or **Upload one** (an
    ETL list made with the ETL list script on the ETL server, plain or gzip, under the same size limit as the
    ETL's uploads, with the refresh date it is for, today to start). The table or the upload's fields appear only once
    one is chosen.
  - **Check the ETL list: a dry run.** It shows what applying it would change and changes nothing: Serena checks it
    against the last ETL list update, as the worker would, and keeps nothing. No refresh is made, so it never
    conflicts with one, and it needs no reason. The result says when it was checked and against which update, then
    the counts and the delta (with the far-past note), or the first 20 problems and their total, which can't be
    overridden. Choosing another ETL list drops the result. Serena answers within the request (decided October 28,
    2026): a check of a 187,000-row list against one as large took about 0.6 seconds on a laptop (0.2 to read the
    last updated list, 0.4 to check), so even a few times that on Fargate, with both lists read from S3, fits one
    request. An upload is sent with the dry run and again with Apply: nothing is stored in between.
  - **Apply refresh** is the last step, under a result that can be applied. It needs a reason (why now), for an
    upload the checkbox that the list was made from the live public core (D75), and, for an ETL list older than the
    newest, a confirmation (what it does to what Serena serves, and that a new list from the ETL list script is
    better, MR6). It starts an ordinary manual refresh (`201`) that checks the ETL list again, since the last update
    may have moved since the dry run, and, on a pass, updates by itself, as an ETL refresh does. A dry run that failed
    only on the delta threshold offers **Apply with override** instead: "Why is the change expected?" and a reason of
    at least 20 characters, and the refresh starts with the threshold overridden, which is emailed then. **Cancel**
    goes back to "Replace with:" with nothing chosen; nothing was made, so there's nothing to undo.
  - **A pending refresh in the way** (rule D, October 28, 2026; MR13 before). On its way and waiting (`started`,
    `received`): Apply says it stops it ("the ETL job's list won't be applied, and its run ends with an error") and
    asks to confirm; Serena then closes it as `abandoned` ("replaced by the manual refresh <refresh ID>", D82), only
    if it's the one the admin was shown (`open_refresh`, or the `X-Open-Refresh` header for an upload): otherwise
    `409`. Being checked or applied (`checking`, `updating`): Apply says to wait a few minutes; Serena refuses it
    meanwhile. Failed (`check_failed`, `update_failed`): no warning or confirmation, since applying another ETL list
    is one of its fixes; Serena closes it the same way.
  - **After Apply**, the page shows a summary (the refresh it started, with which ETL list, the reason or the
    override, the pending refresh it replaced) and points to Past refreshes and Overview to follow it; "Replace with
    another ETL list" starts over. The page doesn't follow the refresh. Audited as `admin_refresh` (shown as "manual
    refresh"), with the reason. The refresh's refresh date is today, as for every refresh; the ETL list's date is
    recorded with it and shown beside it.
  - **Gone** with this (from the October 27 flow): the `waiting` state, "Run the servability update" (`POST
    …/run-update`, audited as `update_run`), the check and its result followed on the page, and closing an open
    refresh when a check starts. The pages never say "close": a failed pending refresh gets a link to its page, one
    on its way "stops", and a busy one "wait". A refresh left `waiting` from before is still read (its page says
    so) and closed by the next refresh that starts; old `update_run` entries stay in the Audit log. The refresh a
    manual refresh replaces says "replaced by the manual refresh <refresh ID>" (it said "closed by" before).
  - **Make one from the simulator** (October 29, 2026; serena-fakecspace-questions F12; mockup version 57). Where
    every museum's server is the CollectionSpace simulator (`SERENA_SIMULATED_CSPACE`: the local stack, and the
    personal root with `simulated_cspace`; refused at start-up unless every museum's address is the simulator's, a
    host name with the label `fakecspace` or one under `.test`), "Replace with:" has a third choice. There's no ETL job
    there, so **Make the ETL list** asks Serena for one: `GET …/simulator/servable-list` reads the museum's records
    from the simulator's development hook (`GET /_fake/media`) and lists them as the ETL would, each with a file and
    a Blob that isn't soft-deleted and is approved for web (PAHMA's), the placeholder image's Blob without a Media
    CSID, and says why the rest weren't listed. Nothing is stored: the page checks and applies the list as an upload
    (the same dry run and Apply), so what's applied is what was checked, including records the BMU added to a shared
    simulator. Apply sends `X-Live-Core-Confirmed: simulator` in place of the live public core checkbox, accepted only
    with `SERENA_SIMULATED_CSPACE`; the refresh's reason says the list was made from the simulator. Elsewhere the
    choice doesn't appear and the endpoint answers `404`, so production never calls the simulator's hooks.

### Watchdog and alerts

The watchdog runs in the worker every 5 minutes, in Pacific time (daylight saving included). It alerts when:

- by the museum's deadline (08:00 to start; admins set it in the admin app), no refresh that started since the
  previous day's deadline has reached `updated` or `abandoned`, including when none started at all. This is how Serena
  notices a failed refresh. A refresh is due by the first deadline at or after it starts (decided November 10, 2026):
  the ETL job starts in the evening, Pacific, so its refresh, dated that evening, is due the next morning, and one that
  starts after midnight is due that same morning. A refresh that starts after the deadline (an admin's manual refresh,
  the ETL job run again) ends the alert once it is updated. Until then, the watchdog looked only for a refresh dated
  the deadline's own day, which an evening refresh never is, so it raised the alert every morning;
- a museum's newest refresh is `check_failed`, `update_failed` or `abandoned` (an abandoned refresh's reasons say whether
  a later refresh date's refresh or a manual refresh closed it). The worker raises the first two at once, when the
  step fails; the watchdog's later passes raise them again, which records and emails nothing more;
- Serena hasn't had an ETL list update for a museum in 24 hours. Only a museum that has had one can be late: before
  its first ETL list update there's nothing to compare with.

An alert counts on the admin app's bell and shows in its one-line banner (checked on every page change and every
minute; see Admin web app, Layout) until an admin acknowledges it on the Alerts page, which lists the last 30 days'
alerts, acknowledged or not (decided October 20, 2026, D207 to D218):

- **One at a time,** with its row's Acknowledge button, or **all those waiting at once** with "Acknowledge all (<n>)",
  shown above the table while two or more wait. It asks first, listing the alerts it will acknowledge (all of them,
  on every page of the table, newest first), and repeats that a problem still there is raised again the next day; no
  reason is asked, as for one alert. The app sends the keys of the alerts it listed
  (`POST /museums/<museum>/alerts/acknowledge-all`, at most 500), so an alert raised since is never acknowledged
  unseen; one acknowledged meanwhile, or not this museum's, is skipped. Each alert gets its own "alert acknowledge"
  entry in the audit log. Each listed alert is a link: it closes the dialog without acknowledging anything and shows
  that alert in the table, on the page that holds it in the current view and sort, marked and focused. Each line also
  says what the alert is about and when it was raised (its date too unless it's today), and only the list scrolls
  (about 12 lines), so the title, the reminder and the buttons stay in view (D216, D217). With more than 500 waiting,
  the dialog lists and acknowledges the newest 500 ("Acknowledge the newest 500 of <n> alerts?") and says to click
  again for the rest (D218). The banner keeps "Open alerts" only: alerts are acknowledged where they can be read.
- **Finding the waiting ones:** "All · Waiting (<n>)" above the table shows every alert or only those not yet
  acknowledged (All is the default; the choice is kept in the address as `show=waiting`, like sorting and paging;
  "No alerts waiting." when there are none). The bell's badge and the banner's "Open alerts" open Alerts on Waiting;
  every other way in (an Audit log target, the bell with nothing waiting, a typed address) on All. In All, a waiting alert's
  row has a red bar, the banner's colour, down its left edge.

An alert is logged, and is emailed by the worker through one Amazon SNS
topic per environment (`SERENA_ALERT_TOPIC_ARN`, encrypted with Serena's key) to the environment's alert address (in
QA and production, RTL Ops's mailing list from November 30, 2026, after Richard's own address from November 23; since
December 15, 2026, the CollectionSpace developers' list, after Operations unsubscribed, MON-76), the same
topic the alarms use (see Infrastructure and operations). The address is a deploy setting kept out of the repository,
and `./serena aws confirm-alerts` confirms the subscription (decided October 20, 2026, D201). Besides the watchdog's alerts, an admin's
override of the delta threshold raises one, and so does an admin's change to the delta threshold or the audit retention
("An admin changed a setting"), so the team hears of each. The subscription requires authentication to
unsubscribe. Each email's subject is `Serena <env>: <museum>: <alert>` and its body starts with the environment
(`SERENA_ENV_NAME`, the short name in the resource names: `qa` or `prod`; decided December 17, 2026, D335, MON-76), since
one address may get every environment's alerts. Without a topic (local development) alerts are recorded and logged, not
emailed.

Each alert is keyed by what it is about, `<refresh date>#<kind>#<subject>` (the subject is the refresh ID or the refresh date), so the
watchdog raises it on every pass while it holds but it is recorded, logged and emailed once (decided October 9,
2026). The 24-hour alert's refresh date is the day it is raised, so it comes again once a day until an ETL list update. An
alert whose email failed is sent again on the next pass. Alerts carry museum names, refresh dates, refresh IDs and reasons,
never personal data.

Recalls raise their own alerts (see How a recall ends): an admin's recall, a recall a refresh kept because
CollectionSpace still has the file as public, an admin's release, and a notice when a refresh ended recalls.

Once per refresh date, while the ETL list of the last ETL list update has a museum's placeholder image and no
picture is chosen for it (from any of the three sources, D329), the watchdog raises "The placeholder image isn't set": the public sees Serena's generic
picture (decided October 14, 2026, D173, replacing D127).

### Recalls

- **Through CollectionSpace:** unpublish the Media record, or mark its Object sensitive. The next ETL job drops the
  Blob from the public core; the next daily update stops Serena serving it. Within 24 hours.
- **Cinefiles, through CollectionSpace:** its ETL has no Media-level publish flag, so unpublishing a Media record
  changes nothing. Instead:
  - to restrict a PDF, staff set its document's Access code override (or its publication's Publication access code)
    to anything but World; after the next daily update only signed-in Glimmer readers get it;
  - to remove a whole document, its PDF and images included, staff set its Record status to anything but approved;
    after the next daily update it is gone from the public core and Serena serves none of its files (to confirm in
    QA, since Lyrasis runs the job that applies it).

  Both depend on Lyrasis's denorm job running before the ETL. To stop serving one file to everyone at once, an
  admin recalls its Media record in the admin app.
- **In Serena's admin app:** an admin recalls Media records at once, until CollectionSpace and the next refresh
  catch up (decided October 12, 2026, D116 to D120, D128 to D131). It takes effect on the next request. Nothing is
  deleted; the cached files stay in S3. Museum staff always change CollectionSpace as well: a successful refresh is the
  source of truth for what Serena serves, and a recall in Serena is a bridge until it agrees. See How a recall
  ends, below.
- **Optional, later:** CollectionSpace Listeners (custom Java, with retries, since CollectionSpace's framework has no
  outbound calls of its own) or an ETL-side poller of Postgres, either feeding the recall table. Listeners are
  optional in CollectionSpace, so Serena can't depend on them.

#### Recalling

- **What the admin gives.** Up to 12 entries in one box, or a plain-text file of up to 1,000, one per line, blank lines
  ignored. Each may be a Media CSID or a Blob CSID; a Media record has one Blob, so either names the same record. A
  Media CSID and its own Blob CSID listed together count once. An entry may also be a Media record's identification
  number (MON-118), which decides how a line is read (see Recalling by identification number, below).
- **Paths and URLs** (Richard, October 14, 2026). A file's path or URL works too, with Media look up's forgiving rules
  (see Admin web app): a Blob path gives its Blob CSID, a `/media/` path its Media CSID. The browser cuts a pasted path
  down to its CSID at once, and again on "Preview recall" (for typed text and a file), so the Cinefiles PDF link
  suffix, which carries a visitor's email address, never reaches Serena; the admin API accepts the same shapes and
  drops any suffix too. Another museum's path ("That's a Cinefiles path; you're recalling PAHMA's files.") or one
  without a valid CSID is listed under "Not recalled" with its reason. "You gave" shows the path a CSID came from,
  shortened in the middle.
- **How Serena finds each one.** First in its servability table: a Blob CSID is a record's key, which gives its Media
  CSID; a Media CSID is found through the `by_media` index, which gives its Blob (or Blobs, while a replaced image's
  old Blob is still listed). Only for CSIDs the table doesn't know (a file not yet published, or one the ETL withholds)
  does Serena ask CollectionSpace, with the museum's read-only account: `GET media/<csid>` (a Media record, with its
  Blob CSID), then `GET blobs/<csid>` and a search for the Media record whose `blobCsid` is that CSID. A CSID neither
  knows, or one the table doesn't know while CollectionSpace can't be reached, is listed as not found and isn't
  recalled: Serena serves none of them today, and storing a Blob CSID as if it were a Media CSID would do nothing while
  looking as if it worked (D117). Neither is the museum's placeholder image, which has no Media record. The rest of
  the list goes ahead.
- **The summary, before anything changes.** For each Media record: its Blob, kind, whether Serena serves it today,
  whether it's already recalled, and a thumbnail that opens to the full size (D129). Thumbnails and full-size views
  come only through the admin API, to signed-in admins, with `Cache-Control: no-store`, never through Serena's public
  serving or CloudFront: a file being recalled may be sensitive, and must still show here afterwards. Serena uses its
  cached copy if it has one, and otherwise asks CollectionSpace without storing what it gets. Images and catalog cards show
  their Thumbnail and open to the largest size the museum serves; a PDF shows CollectionSpace's thumbnail if there is
  one, or a PDF icon, and opens the document; a 3D file shows an icon, and an audio file "No preview". With neither a cached copy nor CollectionSpace,
  a placeholder.
- **Confirming.** The admin gives one reason for the whole list. Each Media record's recall stores its Media CSID, the
  Blob CSID it has, who, when and why, and is audited on its own (`recall`), so each record's history stands alone.
  The team gets one emailed alert per recall, "An admin recalled Media records" (D118). For one record it names the
  record, "An admin recalled Media record <identification number> (<shortened Media CSID>) for PAHMA", and is about
  its Media CSID, which opens Media look up; for several it names how many, and its About, "<n> Media records", opens
  Recalls (Richard, October 14, 2026).

#### Recalling by identification number

Decided December 21, 2026 (Richard; mockup version 77); built in MON-118, after MON-116 (Serena accepts only
CollectionSpace's two CSID forms), since the rule before it, 1 to 64 letters, digits and hyphens, would read most
identification numbers (`1-55479`, `414498`) as CSIDs. Staff know a Media record by its identification number, not its CSID, so the recall
form takes numbers too. CollectionSpace doesn't keep a number to one record, so a number may name several Media
records, and the admin chooses which.

- **Reading the list: one entry per line.** A line that holds a CSID (in one of CollectionSpace's two forms, under
  Open questions and findings, CSID forms) or a file's path or URL may hold several entries, separated by commas or
  spaces, as before. Any other line is one entry, whole: an identification number can have commas, spaces and slashes in it
  (`5-1234a,b`, and PAHMA QA has `4-8454, 4-9029`, one record naming two objects). A tab always separates entries (a row copied from a spreadsheet); no number has
  one. An entry is kept as typed, with only the spaces at its ends removed: never collapsed or otherwise changed,
  since the search is exact.
- **What each entry is.** A path or URL, as before; a CSID in one of CollectionSpace's two forms, found in Serena's
  table, then CollectionSpace, as before; anything else, an identification number. A path is an entry that starts with `/` or a
  scheme (`https://`), or has `imageserver/`, `blobs/`, `media/` or a PDF link suffix in it; a number can have slashes
  too. A number in a CSID's form would be read
  as a CSID; no museum is known to have one.
- **Refused without searching.** An entry with `@` in it ("Looks like an email address: not searched."), since an
  admin may paste something else by mistake and it mustn't reach CollectionSpace or a log; one over 100 characters;
  one with control characters; and one with a double quotation mark or a backslash ("Give the Media CSID: Serena
  can't search for this number."), since in PAHMA QA either one breaks the search or changes what it looks for
  (checked December 21, 2026). An apostrophe is searched as typed: it did neither. Each is listed under
  "Not recalled" with its reason.
- **How Serena finds the records.** One search of the Media service per number, with the museum's read-only account:
  `GET /cspace-services/media?as=media_common:identificationNumber="<number>"&pgSz=51` (encoded as the search by
  `blobCsid` is). Serena reads the total and each record's CSID, Blob CSID, workflow state, title and last change
  from the list, without a call per record. When more than 50 have the number, it asks once more for
  those not soft-deleted (`wf_deleted=false`), so deleted records alone don't refuse a number. The match is on the whole number, exactly as given. A soft-deleted record counts only while Serena's ETL
  list still lists its Blob, since a cached copy may still be served until the next refresh; otherwise it's left out.
  Serena's own tables have no identification numbers, so this needs CollectionSpace; a CSID found in Serena's table
  still doesn't.
- **What a number finds.**

  | CollectionSpace has | The preview shows |
  | --- | --- |
  | no record with it | under "Not recalled": "Not found: no Media record has this identification number." With a comma or space in it: "It's matched whole: if this line is more than one number, put each on its own line." With a letter in it: "Letters must be in the same case as in CollectionSpace." (the search is case-sensitive). (Part of a number, `4-8454` for `4-8454, 4-9029`, isn't found, and nothing can say so without a broader search.) |
  | one record | a row of the list to recall, as for a CSID, with the number under "You gave" |
  | one record, without a file | under "Not recalled": "Its Media record has no file: nothing to recall." |
  | 2 to 50 records | a box of them to choose from (below); none chosen at first |
  | more than 50 | under "Not recalled": "<n> Media records have this identification number: too many to choose from here (at most 50). Find the ones you mean in CollectionSpace, and give their Media CSIDs." <n> is the search's `totalItems`, so the count is exact although only 51 are read. |

- **Choosing.** Each box lists its records, those Serena serves today first, then the most recently changed, each with
  a checkbox, a thumbnail, its Media CSID, its title (decided December 21, 2026: the CSID alone doesn't tell records apart; the search returns it,
  so it costs nothing; PAHMA QA's titles are often a file name or "Media record"), its kind
  and whether Serena serves it today. One already recalled, or already in the list by its CSID, is shown but can't be
  chosen. The admin chooses all, some or none; with none, nothing is recalled for that number, and the rest of the list
  can still be recalled. The layout is under Admin web app, Recalls.
- **Confirming: found again, then checked against the preview.** As today, Serena reads the list again rather than
  trusting the page (D118). The request also carries, for each number that found records, the Media CSIDs the preview
  showed for it and those chosen (a number with one record: that record). Serena searches each number again, then:
  - **the same records:** recalls those chosen, and the records the number found alone;
  - **different records** (a record's number was changed, a record was added, deleted or soft-deleted, since the
    preview): nothing at all is recalled; the reply is a new preview, and the app shows it with "CollectionSpace changed
    since your preview: 3-23071 now has 3 Media records. Check your choices, then recall again.", keeping the
    reason and the choices of records still listed. A recall is urgent, but one that recalls records the admin didn't
    see, or not the ones they meant, is worse; the admin is one click from trying again;
  - **a chosen record that isn't among the number's records**, or a number that isn't in the list: refused (422), nothing
    recalled: the page is out of step or the request was changed;
  - **CollectionSpace can't be reached** (it answered for the preview): decided December 21, 2026, Serena recalls the records the preview
    found, by their Media CSIDs, as if the admin had given those, and the audit entry says the number wasn't checked
    again. So it does when CollectionSpace answers with any other error. Serena serves only records in its ETL list, and finds those without CollectionSpace, so the files that
    matter are recalled; a record recalled by mistake can be cancelled. Refusing would leave a file public that the
    admin was trying to take down.
- **Recalled meanwhile.** A record another admin recalled after the preview is skipped (recalls are stored only if
  there isn't one, as now), and the reply says so (decided December 21, 2026). The app closes the dialog and Recalls
  shows a note: "Recalled 4 Media records. 1 more you chose was recalled meanwhile by <admin>, so skipped (<Media
  CSID>). 5 entries you gave weren't recalled.", with a link to the Audit log; the skipped record is also in the
  `recall not recalled` audit entry ("recalled meanwhile by another admin"). A record cancelled or released meanwhile is simply recalled again: the
  emailed alerts tell the team both.
- **When CollectionSpace fails.** Each number on its own, the rest of the list going ahead:

  | What happened | Under "Not recalled" |
  | --- | --- |
  | no answer, or a transient error after the retries | "CollectionSpace didn't answer, so this number wasn't looked up. Try again, or give the Media CSID." |
  | CollectionSpace unreachable from the start (the first number, searched alone, gets no answer: the others aren't asked about) | each number: "CollectionSpace can't be reached, and only it knows identification numbers. Give the Media or Blob CSID instead, or try again later." CSIDs Serena knows still work. |
  | 401 or 403 | "CollectionSpace refused Serena's account, so numbers can't be looked up. Tell the team." Logged as a warning. |
  | 400, or an answer that isn't the list | "CollectionSpace couldn't search for this number. Give the Media CSID." Logged with the status, never the number. |

  After three numbers have gone unanswered, the rest aren't asked about and get the first message, so an outage
  partway through doesn't hold the admin up.

- **Staff changing CollectionSpace.** The preview is what CollectionSpace said when it was made; confirming checks
  again (above). After the recall, the record's number is kept with the recall as it was then (as for a recall by
  CSID), so a later change of number in CollectionSpace doesn't change the Recalls page. A replaced image is handled
  as for a CSID: the recall stores the record's current Blob, found again when confirming.
- **Limits and load.**
  - At most 50 records listed for one number (decided December 21, 2026, after counting PAHMA QA's numbers: 99.75% of
    shared numbers have 50 records or fewer; the 299 with more, up to 410 records, are refused as above).
  - At most 100 identification numbers in one recall (an entry tried as a number counts), checked before any search:
    "More than 100 identification numbers: give Media CSIDs for the rest, or recall them in parts." CSIDs keep the
    limit of 1,000. Numbers are searched for the preview and again when confirming.
  - The recall form's calls to CollectionSpace (searches, records and thumbnails) take at most 2 of the museum's 4
    simultaneous calls per task (`ADMIN_CONCURRENCY`), and with staff requests at most 3, so one is always left for
    public fetches: a big recall never holds back a visitor's image. Each search waits at most 15 seconds.
  - The limit of 100 numbers (decided December 21, 2026, as the starting value, to adjust after the search was timed in
    QA) stays: in PAHMA QA, against its copy of production's records, one search took 0.22 to 0.51 seconds (December
    21, 2026; once 1.2 seconds, the first search for the number with the most records), so 100 numbers at 2 at a time
    take about 15 seconds: within the admin API's request time, with a spinner in the preview. The records' own numbers and counts,
    beside the entries given by CSID, are read with one try of 5 seconds each: without an answer the row says "not
    read", and the recall doesn't wait for it.
  - A box's thumbnails load only as they're shown (a collapsed box loads its first three), through the admin API as
    now; the app keeps them while the admin chooses, since they come with `no-store` and a redrawn image would be
    fetched again.
- **Records and logs.** An entry is never logged unless it found a record; the audit log records the others only as
  below. Logs count the numbers searched,
  found once, shared, not found and failed, and the search's time. For each record recalled by number, the audit
  entry (`recall`) has its identification number, as now, and how it was given: `{"given_as": "identification
  number", "records_with_number": 3, "chosen": 2}`, or `"not_checked_again": true` (above). The emailed alert names
  the number, as now.
- **What wasn't recalled, in the audit log** (Richard, December 21, 2026; mockup version 77). When the admin recalls
  with entries under "Not recalled", the recall adds one more audit entry, `recall not recalled`, after the records'
  own `recall` entries: by the admin, its target "<n> entries", and its details each entry with a short reason (`not
  found`, `already recalled`, `too many records (368)`, `another museum's path`, `no file`, `the
  placeholder image`, `CollectionSpace unreachable`), then "With the recall of <n> Media records" and the recall's
  reason (`{"entries": [...], "with_the_recall_of": "4 Media records", "reason": ...}`). One entry
  however many were not recalled, so a long list of mistakes doesn't flood the log; none when every entry was
  recalled, and none when nothing is recalled (the recall doesn't happen). An entry refused before any search (one
  that looks like an email address, has a control character, a quotation mark or a backslash, or is over 100
  characters) is recorded by its kind only, never as typed: "An entry that looks like an email address: not searched, and not kept
  in this log" (worded so December 22, 2026, Richard); so is a path or URL without a valid CSID. The page shows each
  entry on its own line, the first 10, and the rest under "<n> more". A path is recorded up
  to its Blob CSID (`/cinefiles/imageserver/blobs/<CSID>/…`), so nothing after it in a pasted URL is kept. The entries
  come from the confirmed request, re-read by the server as the recall itself is (D118): the browser's list isn't
  trusted. Before December 21, 2026 the design recorded nothing an entry didn't find; the refusals keep its reason,
  that personal data typed by mistake is never recorded.
- **The admin API.** `POST /recalls/summary` returns, beside `records` and `not_found`, `shared`: each number that
  found 2 to 50 records, with its records (Media CSID, Blob CSIDs, kind, served today, recalled, already in the list,
  title, last change), and `not_found` has the reasons above. Each of `records` has its `identification_number`, how
  many records have it (`number_matches`), whether CollectionSpace answered (`number_read`), and the number the admin
  gave, if they gave one (`given_number`). `POST /recalls` takes the same `text`, the `reason`, `numbers` (for each
  number that found records, `shown` and `chosen`: Media CSIDs) and `to_recall`, the Media CSIDs on the page's list,
  so one recalled meanwhile can be named. It answers 409 with `detail` and a new `summary` when CollectionSpace
  changed, 422 when what was chosen doesn't match the list, and otherwise lists `recalled` and `recalled_meanwhile`
  (each `media_csid` and `by`). `GET /recalls` gives the limits (`max_in_box`, `max_in_file`, `max_numbers`).
- **Unchanged.** Media look up still takes CSIDs, paths and URLs only. How a recall ends, Cancel and Release are the
  same for a record recalled by number.

#### How a recall ends

A successful ETL refresh is the source of truth for what Serena serves (decided October 12, 2026, D119). So only a
successful ETL list update ends a recall, and only when the ETL list shows that CollectionSpace has caught up.
An admin can end a recall by hand in two narrow cases, below: Cancel recall, before a refresh has decided it, and
Release, once a refresh has kept it.

After each successful ETL list update, the worker looks at each of the museum's recalls:

1. **Too early: kept, silently.** The refresh's refresh date isn't after the day the recall was made (Pacific). The
   ETL job starts reading CollectionSpace at 21:01 server time and Serena gets a museum's list after that museum's Solr
   refresh, so a list for the same day may have been made before staff changed CollectionSpace.
2. **CollectionSpace has caught up: ended.** The new ETL list no longer lists the recalled Blob as public:
   - not listed at all: the Media record was unpublished, its Object marked sensitive, or (Cinefiles) its document's
     record status changed;
   - listed with a different Blob, the old one gone: staff replaced the image and made the record public again;
   - listed as restricted: (Cinefiles) the document's access code changed, so only signed-in Glimmer readers get it.

   The recall is deleted, the audit log records it (`recall_ended`, "ended by refresh pahma-2026-10-14-1: no
   longer listed as public"), and the team gets one notice per refresh that removed any, naming how many.
3. **Still public: kept, with an alert.** The new ETL list still lists the same Blob as public. Either staff
   haven't changed CollectionSpace (or the change hasn't reached the public core: at Cinefiles, unpublishing a Media
   record changes nothing, and Lyrasis's denorm job must run before the ETL), or the recall was a mistake. The list
   can't tell which, so Serena keeps serving the unavailable image and raises an alert, "Recalled in Serena, but
   still public in CollectionSpace", once per refresh date while it holds. The recall records which refresh kept it.

**Release.** The one admin action on a recall: only on a recall a refresh kept (case 3), an admin may release it,
saying CollectionSpace is right and the file should be served. It needs a reason, is audited (`recall_release`) and
raises an emailed alert, "An admin released a recall".

**Cancel recall** (Richard, October 13, 2026, D148). While a recall is "Waiting for a later refresh" (no refresh has
kept it yet), an admin may cancel it: a recall made by mistake (a wrong CSID, say) shouldn't stop serving until the
next refresh on a later day, which can be more than a day away if a refresh fails or over a weekend, so the window is
the state, not a clock. It needs a reason, is audited (`recall_cancel`, with who recalled it and when), raises an
emailed alert, "An admin cancelled a recall", and the file is served again at once; the Recalls page lists it under
"Ended" as "Cancelled". Once a refresh has kept the recall, Release is the action instead. These are the only ways to
end a recall by hand.

Examples, for one Media record recalled on October 14 at 10:00:

| What staff do in CollectionSpace | October 15's refresh lists | What happens |
| --- | --- | --- |
| Unpublish the Media record that day | nothing for that Blob | removed on October 15 |
| Replace its image and publish it again | the Media record with a new Blob | removed on October 15; the new Blob is served |
| Nothing (forgot, or the change didn't reach the core) | the same Blob, public | kept, with the alert, until a later refresh shows the change, or an admin releases it |
| Nothing: the recall was a mistake | the same Blob, public | kept, with the alert; an admin releases it (or cancels it before October 15's refresh) |

A recall made on October 15 at 03:15 is first looked at by October 16's refresh (case 1).

A recall of a file Serena doesn't serve yet (found through CollectionSpace) follows the same rules: if the next
refresh still doesn't list it as public, CollectionSpace hasn't published it, and the recall ends; if it lists
it as public, the recall is kept with the alert. So a recall can't hold back a future publication on its own:
staff must change CollectionSpace for that.

#### The Recalls page

Every active recall however old (the Media record's identification number, who, when, why, and its state: "Waiting
for a later refresh" with a "Cancel recall" button, or, for one a refresh kept, "Still public in CollectionSpace" with
a Release button), and the last 30 days' ended, released and cancelled recalls (by which refresh or admin, and why),
from the audit log. Sorted and paged like the other tables (D120). "Recall…", under the page's explanation and
before the tables, opens the form above; it's outlined red, since it only opens the form (Richard, October 14, 2026).
Each row opens to its Media CSID and Blob CSID, shown whole, each followed by "View file", which opens the file in a
dialog (the largest size the museum serves, through the admin API, never cached), with "Media look up" and "Dismiss"
(D145).

### Placeholder image

The placeholder image is what the public sees in place of an image the museum restricts: a real Blob in the museum's
CollectionSpace (at PAHMA, a picture saying "Image restricted"), which the ETL lists in place of each non-public image
(one of the ways a museum's ETL withholds a file; see Restricted files). It was called the restricted-image Blob until
October 12, 2026. Each museum's placeholder image's Blob CSID is in its configuration; only PAHMA's ETL uses one.
The other museums' ETL leaves non-public images out of the public core, so they have none, and Serena raises no alert
about it (decided October 9, 2026).

Its picture comes from one of three sources, which an admin of the museum chooses in the admin app (decided December
16, 2026, D329, MON-81): a Media record, a Blob or an image the admin uploads. From October 14 to December 16, 2026,
only a Media record could be named (D166 to D173, Richard's idea, in place of the upload decided in D124 to D127).
Those decisions still hold, for all three sources:
- **Every museum** can choose one (D167). It's served only for the Blob in the museum's configuration, when its
  ETL list lists it: today only PAHMA's ETL does. For another museum, a chosen picture is ready for when its ETL
  lists a placeholder.
- **Until one is chosen** (D168), a request for the placeholder gets Serena's generic "Image restricted" picture, the
  same for every museum and every size: a 302 with `no-store` to `<base URL>/default/placeholder.svg`, served by
  CloudFront without a signature beside the unavailable images (locally, Serena serves it at `/placeholder.svg`). It's
  logged as unserved, reason `placeholder_not_set`.
- **Where** (D169, D329): a setting on the Settings page, "Placeholder image" (`placeholder_image`). Change asks for the
  source, then for its CSID or file; one source is in use at a time, and choosing another replaces it. Changing it
  needs a reason and is audited, like every setting; "Use default" goes back to the generic picture. The page shows
  the source in use with a thumbnail of what's served: the CSID (and a Media record's identification number), or the
  uploaded file's name, type, size and date. A Media record named before December 2026 is kept as it is. The number is read from CollectionSpace when the setting is saved and
  kept with it, so the page never waits for CollectionSpace; if staff change it, it shows after the next save
  (Richard, October 14, 2026).
- **Checked when saved** (D170): Serena asks CollectionSpace about the record or the Blob first. It must exist, not be
  soft-deleted, and have a file; otherwise, or if CollectionSpace can't be reached, nothing is saved, the picture in
  use stays, and the admin is told why. An upload is checked too (D331).
- **Which Blob** (D171): Serena knows a request is for the placeholder by the Blob CSID in the museum's
  configuration (PAHMA's `59a733dd-d641-4e1a-8552`), which the ETL lists without a Media CSID; it serves the
  chosen picture. If the record's own Blob, or the Blob given, is a different one, the save says so but goes ahead.
- **Fetched when saved** (D172): saving the setting, with a new source or the same one again, fetches or makes every size
  the museum serves (each with the usual checks: an image type, it decodes, within the image size limit) and, only if
  every size passes, saves the setting and then points the cache index at the new copies. Old copies stay in S3;
  nothing is deleted. The audit entry records the source before and after, a record's identification number, the sizes
  stored and which of them Serena made; for an upload, the file's name, type, size and SHA-256, never its content. After
  staff change the picture in CollectionSpace, an admin saves the setting again, since the cache is keyed by the
  configured Blob CSID, which doesn't change.
- **From a Blob** (D330, decided December 16, 2026): a Blob may have no Media record, as PAHMA's own placeholder has
  none. So for this source alone, Serena calls the Blobs service: `GET blobs/<csid>` for the check, then
  `blobs/<csid>/content` and `blobs/<csid>/derivatives/<name>/content`. Only an admin's setting starts it, never a
  request's CSID. If CollectionSpace refuses Serena's account (401 or 403), the admin is told so.
- **From an upload** (D331): a JPEG or a PNG, judged by its first bytes and by decoding it, never by its name; at most
  20 MB and 8,000 pixels on a side. SVG is refused: it can carry script. Serena publishes only a copy it encodes
  itself, upright and in sRGB, with no metadata (no location or camera details); the JPEG sizes put any transparency
  on white. The call needs the same sign-in, role and request header as every other change.
- **An upload is kept** (D332) at `placeholder/<sha256>` in the museum's private, encrypted bucket, apart from the cached
  copies in `objects/`: CollectionSpace has no other copy, so a size whose cached copy is gone is made from it again.
  CloudFront can't read `placeholder/`.
- **Sizes CollectionSpace lacks** (D333): for a Media record or a Blob, Serena makes a derivative CollectionSpace doesn't
  have from the original, and says which. PAHMA's older images, its placeholder among them, have no Small or FullHD,
  so requiring every size from CollectionSpace would refuse them. Serena makes sizes as CollectionSpace does today,
  by the longest side: Thumbnail 100, Small 560, Medium 1,000 and FullHD 1,920 pixels, never larger than the original.
  This is only for the placeholder image; any other file's missing derivative still gets the unavailable image.
- **The alert** (D173): see Watchdog and alerts.

## Image fetch

- **Account.** One read-only CollectionSpace service account per museum, HTTP Basic, created in each museum's
  CollectionSpace by its administrators (or the team, if it has admin rights); no Lyrasis change is needed. Its
  username and password are a Secrets Manager secret, `{"username": ..., "password": ...}`, one per museum, named in
  `SERENA_CSPACE_SECRET_IDS`. Serena reads it through the same 5-minute secret cache as the ETL tokens, so a rotated
  password is picked up without a restart; it's held only in memory, never logged and never stored anywhere else.
- **Calls.** All through the Media service, by the Media CSID from the servability record (decided October 9, 2026),
  except for a placeholder image given by its Blob CSID (D330, see Placeholder image), an internal image's Media record,
  found by searching for its `blobCsid`, or its Blob if it has none (D342; see Internal images for signed-in staff), and
  the recall form's searches
  of the Media service (by `blobCsid`, and by `identificationNumber`, MON-118; see Recalling by
  identification number), which only find which records an admin means:
  `GET /cspace-services/media/<media CSID>` (the light check: exists, not soft-deleted), then
  `GET /cspace-services/media/<media CSID>/blob/derivatives/<derivative>/content` or `…/media/<media CSID>/blob/content`.
  A 404 on the light check means the record is gone. A record is soft-deleted when any of its `workflowState` values
  contains `deleted` (`deleted`, `locked_deleted`, `replicated_deleted`), since the Media service still returns it.
- **Connections.** One pooled HTTP session per museum per task, which doesn't follow redirects. It uses httpx
  0.28 (decided October 9, 2026): Starlette now suggests its successor, httpx2, whose maintainer isn't yet clear, so
  the move waits until it is. Timeouts:
  5 seconds to connect and 60 seconds between bytes (not for a whole file). Retries, 2 by default with backoff of 0.5
  and 1 second, are for transient failures only: no answer, 429, 502, 503 and 504. Any other status, a 401 included,
  isn't retried. After the last retry the call fails as CollectionSpace unavailable.
- **A limit on the whole fetch.** Since the read timeout counts only the wait between bytes, a file that arrives
  slowly but steadily is stopped once its fetch has run 600 seconds (`SERENA_CSPACE_FETCH_MAX_SECONDS`), so it can't
  hold one of the museum's CollectionSpace calls, local disk and the file's lock indefinitely. 600 seconds is twice
  the front door's 300, so a large original the visitor gave up on still finishes (see Waiting on a large fetch), and
  allows the largest size limit, 1 GB, at about 1.7 MB a second. The request gets `cspace_unavailable`, so it counts
  toward the CollectionSpace unavailable alarm and isn't remembered: the next request tries again. The log says
  `refused: too slow`, with the seconds and bytes so far, and the local file is deleted. (Decided December 12, 2026,
  MON-35.)
- **Concurrency limit.** A cap on simultaneous calls per museum, per task (`SERENA_CSPACE_CONCURRENCY`, 4 by default),
  with no shared state. Tasks times the cap
  stays within what Lyrasis agrees to (decided October 8, 2026). **Lyrasis agreed on December 25, 2026** (D344, MON-43)
  to up to eight calls at a time per museum in production, two web tasks at four each, and up to 16 during a deploy or
  a rollback, when the two new tasks start before the two old ones stop. Raising the cap, running more than two web
  tasks, or raising the web service's `deployment_maximum_percent` (200) needs asking Lyrasis again.
- **Duplicate first fetches.** Within a task, simultaneous requests for the same missing file wait on one fetch.
  Across tasks, duplicates can happen; they cost one extra fetch, store nothing twice (same hash), and are logged.
- **Checks.** The response must be 200, with a content type allowed for the Blob's kind, within the museum's size
  limit, and (for images) decodable. Anything else: the unavailable image, nothing stored, and the reason recorded
  (see Requests Serena doesn't serve). Decided October 10, 2026:
  - Content types (parameters such as `charset` ignored): images and catalog cards `image/jpeg`, `image/png`, `image/tiff`,
    `image/gif`, `image/webp`; 3D `model/x3d+xml`, `model/x3d-vrml`, `model/gltf-binary`, `model/gltf+json`,
    `model/obj`, `model/stl`, `model/vnd.collada+xml`, `model/ply`; PDFs `application/pdf`; audio (D313) `audio/mpeg`,
    `audio/mp4`, `audio/x-m4a`, `audio/aac`, `audio/wav`, `audio/x-wav`, `audio/wave`. Not
    `application/octet-stream`, which would let any bytes through. JPEG 2000 isn't allowed, since the bundled libvips
    can't decode it. A new type is a small code change; the testing checklist records the types the museums' files
    really have.
  - A PDF must have `%PDF-` within its first 1024 bytes, where PDF readers look for it.
  - An image is decodable when libvips (pyvips, with the libvips the `pyvips-binary` wheel bundles) decodes every
    pixel, reading the file sequentially from local disk, so a large TIFF needs little memory.
  - The size limit is checked against `Content-Length` before reading, and again while the file is read.
- **What CollectionSpace answers for a size.** Serena serves the file CollectionSpace answers for a size, after the
  checks above, without checking that it is really that size (decided December 8, 2026, from PAHMA QA's synthetic
  records 057, 059 and 060). For an image it made no derivatives for (a JPEG uploaded with a raw camera file's name,
  or one of about 360 MB), CollectionSpace answers every size with the original: the size's cached copy is then the
  original's, stored once. For a file it can't render (bytes it couldn't identify, listed as a catalog card), it
  answers a size with its generic document icon, a JPEG, which Serena serves. Which files are listed, and as what
  kind, is the ETL's decision.
- **Remembering a failure.** A failure that would repeat (every reason above but `cspace_unavailable` and
  `fetch_busy`) is remembered by the task for 10 minutes (`SERENA_FETCH_FAILURE_MEMORY_SECONDS`), so a crawler asking
  again and again doesn't call CollectionSpace each time. Step 2 runs first, so a recall still applies (decided
  October 10, 2026). Serving reads only the task's own memory. The task also writes each failure it remembers to
  the fetch failures table, for Media look up, which may run in the other task (decided December 8, 2026, MON-64); a
  write that fails is logged and the request is answered as before.
- **HEAD.** A HEAD request is answered like a GET, so a miss fetches and stores the file (decided October 10, 2026).
- **Local disk, then S3.** The hash, and so the S3 key, is known only after the whole file is read, and an image must
  be read whole to check that it decodes. So each fetched file is written to the task's local disk (Fargate ephemeral
  storage) while it's hashed, checked, then uploaded to `objects/<sha256>` (multipart for large originals) unless the
  same bytes are already stored. Nothing is held whole in memory, and nothing in S3 ever needs deleting. (Decided
  October 8, 2026.) The local file is deleted as soon as it's stored or refused. Before a fetch, Serena checks the free
  space: below the kind's size limit plus 1 GB (`SERENA_FETCH_FREE_MARGIN_MB`), the request gets `fetch_busy` and
  nothing is fetched. Each task has 50 GB of ephemeral storage (decided October 10, 2026).
- **Waiting on a large fetch.** A miss answers the 302 only once the file is stored. The load balancer's idle timeout
  is 300 seconds, for large originals; a fetch the browser gave up on still finishes, so the next request is a hit
  (decided October 10, 2026). In QA and production nothing else limits the wait: Apache's proxy timeout for Serena's
  paths is at least 300 seconds too, so a first request for a very large original gets the image (D295). In personal
  environments and stage 1, CloudFront, in front of the load balancer, waits 60 seconds; a longer first fetch gets a
  504 there, and the next request is a hit (D184). No CloudFront timeout quota increase is needed.
- **Idle connections.** The load balancer keeps its connections to the app open between requests, to reuse them. The app
  keeps an idle one for 310 seconds, longer than the load balancer's 300, so the load balancer always closes it first
  (decided December 19, 2026, MON-112). Until then the app closed it after 5 seconds, uvicorn's default, and a request
  sent at that moment was lost: the load balancer answered `502` to 6 of production's first 82,000 or so requests.

## Storage

- **Buckets.** One per museum, private, Block Public Access on, encrypted with a customer-managed KMS key, readable
  only by CloudFront's origin access control and the app's task role. Versioning on; no lifecycle rule deletes
  anything. S3 Intelligent-Tiering for cost.
- **Keys.** `objects/<sha256>`, like Nuxeo's content-addressed store, so identical bytes are stored once. The object
  records its content type. Internal images are apart, at `internal/objects/<sha256>` (see Internal images for signed-in
  staff).
- **Cache index.** `<tenant>#<blob CSID>#<derivative>` (`original` for the original file) → hash, content type,
  size, fetched-at, and last served, to the day (D142; see Admin web app, Media look up). A watermarked
  copy's entry also has the fingerprint of the watermark settings it was made with:
  `<tenant>#<blob CSID>#<derivative>#wm-<fingerprint>` (D346, see Watermarks). Files served by Media CSID share
  their Blob's entries (the Blob listed for the Media record in the ETL list of the last ETL list update, D176),
  so a file requested both ways is fetched and stored once, and a replaced image, which gets a new Blob in the next
  ETL list, is fetched again after the next daily update. The placeholder image's copies, from any source,
  are indexed under the Blob CSID in the museum's configuration (D172).
- **An uploaded placeholder image** is kept at `placeholder/<sha256>` in the same bucket (D332, see Placeholder image).
- **Never deleted.** A recall leaves objects and index entries in place. When it ends (see How a recall ends), they
  are served again without another fetch.

## Watermarks

- Per museum: on or off, the watermark image, transparency, size (as a share of the image's longer side), position,
  JPEG quality and the list of sizes to watermark. Any museum may turn watermarking on, now or later.
- The Botanical Garden (decided October 9, 2026): watermark `botgarden_watermark_288x288_trans_white.png`,
  transparency 0.50, size 0.25, top-left, JPEG quality 90, on Thumbnail, Medium and OriginalJpeg.
- The watermarked copy is made once, with pyvips, on a cache miss: the file is fetched from CollectionSpace to the
  task's local disk, watermarked there, and only the watermarked copy is stored and indexed.
- **Keyed by a fingerprint of the settings (D346, December 28, 2026; MON-44).** The fingerprint is a hash of everything
  that decides how the copy looks: the watermark image's bytes, transparency, size, position, JPEG quality, and a number
  in the code, raised when Serena changes how it draws a watermark. A changed setting changes the fingerprint, so the old
  copies are no longer found and new ones are made on demand. Going back to earlier settings finds the earlier copies
  again. A version number was the alternative; forgetting to raise it would leave old copies served.
- **The unwatermarked copy is never stored (D346).** With no clean copy of a watermarked size in Serena, a bug or a wrong
  setting has none to serve. The cost is one more fetch from CollectionSpace per image and size after a settings change;
  if CollectionSpace is down then, an image not yet made again gets the unavailable image. Until D346 the design made
  the watermarked copy from a stored unwatermarked one.
- **If a museum starts watermarking a size it already served,** the unwatermarked copies stored before stay (Serena
  deletes nothing), but requests for that size look up only watermarked entries, so they aren't served.
- If a watermarked copy can't be made, the request gets the unavailable image, never the unwatermarked file.
- A recall covers watermarked copies too: it's checked before the cache index, by Media CSID (see Recalls).
- Only images are watermarked. For a size it watermarks, Serena never issues a signed URL for an unwatermarked copy, to
  the public or to staff (D347).
- **How it looks (MON-52).** As the legacy imageserver draws it: the watermark's own transparency less the setting, scaled
  by the picture's longer side. Three differences: a picture stored sideways is turned upright first, so the watermark is
  always in the corner the visitor sees; every copy is a JPEG in sRGB, at the museum's quality; and the size isn't cut to
  a whole percentage, so on a thumbnail the watermark is a few pixels larger. A picture
  of 80 megapixels takes about a second and 0.2 GB of memory, or 0.5 GB if it's turned.
- The settings are in the museum's configuration file, with the watermark image beside it (`backend/serena/museums/`).
  A wrong one stops the app from starting. The admin app doesn't change them.

## Admin web app

Required from the start (decided October 9, 2026). Built as in the BMU: Vue, TypeScript and Vuetify, served by
Serena's FastAPI app under `/admin`, with its API under `/admin/v1`, and only from campus networks (`ADMIN_CIDRS`). In
personal environments and stage 1 it is reached through CloudFront, which caches only its built files (D183), and the
CloudFront Function checks the address (D185). In QA and production it is reached through the load balancer, whose
listener rules check the address (D291), and the app serves the built files itself with a long `Cache-Control` on
their hashed names, with no CDN (D296).

- **Sign-in.** With the admin's own CollectionSpace account, plus a CollectionSpace role that marks a Serena admin, per
  museum. Serena never stores the password. The app shows only the museums where the signed-in user has the role;
  team members hold the role in each museum. Decided October 10, 2026:
  - The role is `Serena_Admin` (each museum's YAML names it), created by the museum's CollectionSpace administrators.
    It carries no permissions in CollectionSpace. Serena reads the account's roles with `GET
    accounts/0/accountroles`, with the admin's own credentials, once, at sign-in (CollectionSpace stores the role as
    `ROLE_<tenantId>_SERENA_ADMIN`).
  - The admin picks a museum and signs in to it; the password goes only to that museum's CollectionSpace. To work on
    another museum, they sign in to it too: the app keeps a session per museum and switches between them.
  - Sessions: a random token in an HttpOnly, Secure, SameSite=Strict cookie per museum (`serena_admin_<museum>`, path
    `/admin`); the session record is keyed by the token's SHA-256. Signed out after 30 minutes without activity and
    after 8 hours at most. The app's own background requests (the alert banner's checks, and a refresh's page, Past
    refreshes and Overview loading again while a refresh is checking or updating, marked `X-Serena-Background: 1`)
    don't count as activity, so a tab left open still signs out. Without a stored password
    the role is checked only at sign-in, so a role removed in CollectionSpace takes effect at the next sign-in, within
    8 hours; "sign everyone out" ends every session for a museum at once.
  - Every request that changes something carries `X-Serena-Admin: 1`, which a cross-site form can't send; without it
    the API answers 403. The app and its API share an origin, with no CORS.
  - A failed sign-in is logged without the username (it may be anyone's, or a mistyped password) and isn't audited.
- **Pages.** Served by the app with a Content-Security-Policy that allows scripts only from Serena (no CDN). Every page's
  title but the Overview's starts with the museum's name, for example "PAHMA Settings".
- **Layout** (the UI review, October 13, 2026, D136 to D138). The app bar has the environment and build, the alert
  bell, the Settings gear and the museum menu. The left-hand menu has three groups: Daily refresh (Overview, Past
  refreshes), Media records (Past requests, Media look up, Recalls) and Admin (Manual refresh, Audit log, API
  documentation; Manual refresh replaced Start a refresh in the Daily refresh group, issue #118). Overview links to
  Manual refresh. The bell opens the Alerts page; while alerts wait to be acknowledged it carries a red badge with
  their number (99+ above 99), and a one-line banner under the app bar names the newest one, with "Open alerts". While
  alerts wait, the bell and "Open alerts" open the page showing only those (D213; see Watchdog and alerts). The
  bell and the banner share one request, made on every page change and every minute while the tab is visible. The
  gear, labelled "<museum> settings", opens Settings. Page paths stay short (`/refreshes`, `/requests`, `/lookup`,
  `/recalls`).
- **UTC or local time, and the time columns** (D340, Richard, December 21, 2026, MON-117; mockup version 77).
  - **UTC | Local**, in the app bar on every page, left of the bell. Every time the app shows names its zone
    ("2026-10-13 17:04:05 UTC"); with Local, it's in the time zone of the admin's computer, as it was on that date
    ("2026-10-13 10:04:05 PDT"). It starts as UTC and is remembered in the browser (local storage), not in the
    address. What it doesn't change: a day's counts are of UTC days, and their column still says "Day (UTC)"; refresh
    dates and the watchdog's 08:00 deadline are Pacific; an alert's own text, which is also emailed, and Export CSV,
    which Serena writes, stay in UTC. Nothing changes in the admin API, which sends every time in UTC.
  - **The time column comes first** in Requests, Alerts (Raised), the Audit log (When), both Recalls tables
    (Recalled, Ended) and Past refreshes (Last change), and its heading no longer says UTC, since each time names its
    zone. Its width is the admin's: a double arrow at the right of its heading (a separator whose value is its width
    in pixels) drags it, or, selected, ← and → move it 10 pixels and Home and End take it to its narrowest and widest.
    At its narrowest it holds a whole date; at its widest, the longest time there can be in the zone shown, summer or
    winter, measured in the table's own font. It starts at its narrowest, and each table's width is kept for the
    browser session (session storage), through a reload, until the admin signs out of a museum or every session ends.
    A time cut short ends in "…", with the whole time on hover. The page's other times (in sentences, dialogs and
    Media look up) aren't in a column and show whole.
  - **Active recalls' buttons** (Release, Cancel recall) stay at the table's right edge when the table is wider than
    the window, with a shadow while columns pass beneath them.
- **A new version** (decided December 16, 2026, D334, MON-92). A page loads the app's script once, so a tab open since
  before a deploy keeps the old one, even through a sign-in, and may misread what the new API answers (after MON-81's
  deploy, an old Settings page showed the placeholder image as "[object Object]"). Every answer the admin API writes
  names the script Serena's page loads now, in `X-Serena-App` (an unhandled error's 500 doesn't, and the page ignores an
  answer without it); when it isn't the one the page is running, a line under the app bar, on the sign-in page too, says
  that Serena admin has changed since the page was loaded, with a Reload button:
  - It takes no request of its own: any answer tells, the alert banner's check each minute included, so it doesn't
    keep a session from timing out.
  - The script's name has a hash of its contents, so a deploy that doesn't change the app shows nothing. The app bar's
    build is the server's, not the page's.
  - The app never reloads by itself: the admin may be in the middle of a form.
  - The latest answer decides, so while a deploy replaces the web tasks the line may come and go.
  - It says the app has changed, not that there is a newer one: mid-deploy, or after a rollback, the script Serena
    serves may be older than the page's.
- **CSID labels** (Richard, October 13, 2026): a CSID shown next to a label is labelled "Media CSID" or "Blob CSID",
  never "Media record" or "Blob" alone; where both are listed, the Media CSID comes first (a Media record holds its
  Blob). This covers both Details panes on Media look up, its comparison rows, the Recalls tables and the file dialogs'
  titles.
- **Media look up's pictures** (Richard, October 13, 2026): a picture that shows has no caption, since the panel's
  title says whose it is; a caption appears only when there's no picture, saying why (no cached copy in Serena, no
  Media record, CollectionSpace can't be reached, not in CollectionSpace), or under a soft-deleted file.
- **Words** (Richard, October 13, 2026, D146, D147, D151, D152):
  - "Cached copy" is the admin app's word for Serena's copy of a file it fetched from CollectionSpace (stored by hash
    and listed in the cache index; a cache hit serves it): "Cached copy", "First cached", "cached sizes". The
    placeholder image's files are cached copies too, of the picture chosen for it. The design's own text still says where and how copies are
    stored (S3, `objects/<sha256>`).
  - The recall dialog's first button is "Preview recall".
  - Where Serena knows a file's kind, the app names it: image "image", card "catalog card", pdf "PDF", 3D "3D model",
    audio "audio file", video "video"; "file" only when the kind isn't known (not listed).
  - Past requests shows each request on one line: a Blob path as its Blob CSID and size, in their own columns, and
    any other path shortened in the middle (October 14, 2026, below); the path is on hover and in the file dialog,
    and the CSV export keeps whole paths.
  - "Path" means a request's URL without its host (`/pahma/imageserver/blobs/…/content`): ⧉ copies the path, not a
    full URL (Richard, October 14, 2026: no configured public address).
- **The UI review's rules** (Richard, October 13, 2026, D154 to D165, and his follow-ups of October 14, 2026). The
  mockup, `docs/mockup/serena-admin-mockup.html` (version 37), shows the app's pages as they are; its "Mockup settings"
  panel is the mockup's own:
  - **Copy buttons** (D154; Richard, October 14, 2026, which replaces D165). Every value the app shortens with an
    ellipsis (a CSID, a path, the Audit log's SHA-256) has ⧉ beside it, on the same line, which copies the whole value
    and says "Copied" for a moment; the whole value is also on hover. Always shown, not only on hover, so it works with
    a keyboard and a touch screen. A shortened CSID keeps its first 8 and last 6 characters. A value shown whole (an
    identification number, the whole CSIDs in an opened Recalls row, Media look up's heading and Details) has no ⧉:
    one click selects all of it (`user-select: all`), so a CSID isn't copied in pieces at its hyphens. So that the
    click selects rather than opens, an opened Recalls row's CSIDs are plain text, each followed by "View file".
    Refresh IDs, short and shown whole, are links.
  - **Buttons** (D156). A dialog's or page's main action is filled: blue, or red when it changes what the public
    sees or who is signed in (Recall, Release, Cancel recall, Override the delta threshold, Sign everyone out). Every
    other button is outlined,
    Cancel and Back included. Plain text is only for links. Recalls' "Recall…" is outlined red: it only opens the
    form, whose "Recall <n> Media records" is the filled red one (Richard, October 14, 2026).
  - **A reason is never a disabled button** (Richard, October 14, 2026, for accessibility). In every dialog that needs
    a reason (Recall, Release, Cancel recall, a Settings change, Retry the ETL list update, Override the delta
    threshold, Manual refresh), the action's button stays enabled. Pressed without a reason, it sends nothing, says
    "Give a reason first." under the Reason field and moves focus there; a hint under the field says it's required
    and where it's recorded. An override also says "Choose why the change is expected." under its kinds, with focus
    on the first, and a reason under 20 characters says how many it has (issue #120). Manual refresh does the same for its choice,
    its ETL list or file, its refresh date, its confirmation and Apply's reason, and a Settings change for its value.
    A button that can't act yet is hidden until it can, never disabled: Manual refresh's "Check the ETL list" shows
    once an ETL list is chosen (Richard, October 28, 2026).
  - **Column help** (D164). A column's name with a dotted underline has a description, shown on hover or keyboard
    focus (a Vuetify tooltip): every column of the Past refreshes, Alerts, Past requests, Recalls and Audit log
    tables.
  - **A refresh's state is a pill** (issue #107, as the mockup's version 43), the same on Past refreshes, the
    refresh's page, Overview and Manual refresh: Updated in green; a failed state (ETL list check failed, ETL list
    update failed) in red, with a failure icon so the cue isn't colour alone; a refresh under way in blue; Abandoned
    in grey. The label is what a screen reader reads; the icon is hidden from it. **Waiting or working** (decided
    October 28, 2026, mockup version 55): a refresh under way says whether Serena is waiting for the ETL job's next
    call, with a clock ("Waiting for the ETL list" for `started`; "ETL list received" for `received`, until the ETL
    job asks for the check), or working, with a small spinner, still for those who ask for reduced motion
    ("Checking the ETL list", "Applying the ETL list" for `updating`). Where there's room (a refresh's page, Manual
    refresh), a line says how long and what's normal ("Checking since 16:57 UTC (3 min): usually a few minutes."; an
    update, once the worker has counted its writes, says how far it has got instead: "Applying since 16:57 UTC
    (12 min): 120,000 of 969,351 rows applied.", mockup version 59), and,
    for an ETL refresh past the watchdog's deadline, says so in the warning colour, adding, while it still waits for
    its ETL list, that the ETL job may have failed.
  - **The current refresh and the pending one** (decided October 28, 2026, mockup version 55). The **current
    refresh** is the museum's newest `updated` refresh: the ETL list Serena serves from. The **pending refresh** is
    its newest refresh while it's open (in Serena's words; the app says "pending"): four states on their way, in blue,
    and two that need an admin, in red with what to do (override or retry on its page, or apply another ETL list). A
    museum has at most one. **Overview** shows them side by side, "Current refresh (Serena serves from it)" and
    "Pending refresh" (or "None"), in place of the "Last refresh" card, and Manual refresh's card starts with the
    same two; the pending refresh links to its page. While the pending refresh is `update_failed`, the current one is
    flagged **partly replaced**, with when Serena tries the update again (see An update that failed partway). **A pending refresh's page** shows its four
    steps under the state line (Started, ETL list received, ETL list checked, ETL list applied): done ones ticked in
    green, the current one in blue with its clock or spinner, or, failed, in red with what to do, and the rest to
    come. The admin API's museum status returns both (`current`, `pending`), and a refresh's page and the pending refresh carry `deadline_at`, when the watchdog's deadline for an ETL refresh passes (the first deadline at or after it started, so the next morning for the ETL job's evening refresh; see Watchdog and alerts), in UTC, for the line that says it's late. On Past refreshes a manual refresh's Refresh date has a tag in the info colour saying where its
    list came from and, when it isn't the refresh's own day, the list's date: "manual refresh · ETL list for
    2026-10-09" or "manual refresh · uploaded list" (issue #116, folded into #118).
  - **Links** (D157, D158). A refresh ID opens that refresh's page wherever it appears: in an alert's text and its
    About, in the Audit log, under "kept by" on Recalls and in "Ended by refresh" there. An Audit log target that's a
    Media CSID opens Media look up; a setting, the Settings page; an acknowledged alert, the Alerts page, but only for
    alerts of the last 30 days (that page's range), so no link lands on a page without the thing. The Overview's
    sentence links "Past requests" and "Media look up". Records a link points to aren't deleted: refreshes are kept,
    and Media look up answers for any CSID.
  - **"By"** (D155). The Audit log's column is "By", not "Admin": an admin, the ETL ("ETL (<museum>)") or Serena. A
    refresh's own entries (its outcome, a recall it ended) are stored with the refresh as the actor and shown, in the
    page and the CSV export, as by Serena, with the refresh as the target or in the details. Recalls says the same.
  - **A recall's details in the Audit log** (Richard, December 22, 2026). The page words them for people: "Blob CSID"
    ("Blob CSIDs" for several, separated by commas), "Found in: Serena" or "CollectionSpace (not served that day)", and,
    for one given by its identification number, one line, "Identification number: 9-31207 (given by the admin; 9
    records have it, 2 chosen)", with "not checked again when confirming" when it wasn't. What's stored and the CSV
    export keep each field as it is.
  - **Recalls** (D155). The state is a tag (Waiting for a later refresh; Still public in CollectionSpace, kept by
    <refresh>), and the one action a recall allows ("Cancel recall…" or "Release…") has its own column at the right.
    The record is named by its identification number (below). The recall summary's thumbnails are all one size.
  - **Times** (D160). A time in a table breaks only between its date and its clock time.
  - **A session that ended** (D161). When the admin API answers 401 for a museum the app thinks it's signed in to (the
    session timed out, or everyone was signed out), the app drops that museum and goes to the sign-in page, which
    says the session ended and why, then returns to the page the admin was on (only a page of the museum signed in
    to). "Sign everyone out" says why when it fails, and keeps its dialog open.
  - **Media look up** (D162, D163). "Serena and CollectionSpace" says "✓ (No differences)" in green, or "⚠ (2
    differences: Access, As of)" in amber, naming the highlighted rows. A Blob's URL with nothing after its CSID
    (`…/blobs/<CSID>`, no `/content`) isn't one Serena serves: the page says so, with the reason a request gets
    ("unknown path"), then looks the Blob up anyway, every size. A `/media/` URL in a shape Serena serves is
    looked up like its Blob's URL: the verdict for that size, and the Media record beside CollectionSpace (pull
    request 15, D180). One in another shape (`…/media/<CSID>/content`) gets the same note as a bare Blob URL, then its
    Media record, every size.
  - **Recalls by identification number** (Richard, October 14, 2026). The Recalls tables' first column is the Media
    record's identification number, read from CollectionSpace (one call per record, four at a time, for at most 100
    records of a recall) when it's recalled and kept with the recall and its audit entries, so the page doesn't call
    CollectionSpace for every row; a record without one shows its shortened Media CSID. Each row opens (▸, a button
    with aria-expanded) to its Media CSID and Blob CSID, whole (one click selects each), each followed by "View
    file", and "Media look up". The recall dialog's second step offers "Change the list" (the form again, with the
    entries kept; "Change CSIDs" until mockup version 77) beside "Cancel".
  - **The recall preview** (Richard, December 21, 2026; mockup version 77; built in MON-118). The form asks for
    "Identification numbers, CSIDs, paths or URLs", one record per line. The preview has three parts:
    - **At the top, a container that scrolls** with "Not recalled" first, then a box for each number that more than
      one record has. "Not recalled" (Richard chose it December 21, 2026, from three styles in the mockup) is a table,
      "You gave" and "Why it isn't recalled", under a red heading, "! 5 entries won't be recalled", with a red border
      and the reasons in red: each entry and why, a record already recalled included. Each box has its own All, None and count
      ("1 of 8 chosen", or "None chosen: nothing is recalled for this number"). A box of more than three records has an
      arrow (a button with aria-expanded) and starts collapsed to the first three, with "Show 5 more" (and "1 of them
      chosen" when chosen records are hidden) under them; All and None act on all of its records. A box stays open or
      closed while the admin chooses, views a file or changes the list; a new recall starts with every box collapsed.
    - **Below it, fixed, the list of what will be recalled:** "<n> Media records to recall", with "! <n> not
      recalled", a red pill that scrolls the container to that table, and the table ("You gave" first, beside the thumbnail). "You gave" is what
      the admin typed for the record, as typed: an identification number, a CSID, or a path shortened in the middle.
      When several entries name the same record (its number and its Blob CSID, say), the row shows each, one per line,
      from the summary's `entered`; until version 77 the mockup showed only the first. Its width is the admin's: the time
      columns' handle (the double arrow at its heading's right; a separator with its width as its value) drags it,
      ← and → move it, Home and End go to the narrowest and widest. It's never narrower than 10 characters, nor wider
      than its longest entry, and starts at its narrowest each time the dialog opens; left at its widest, it stays
      widest as longer entries join. Each entry is one line, cut short with "…" when the column is narrower, the whole
      on hover (and in ⧉ for a CSID or path); when no entry is longer than 10 characters it has no handle. Beside it,
      "Identification number": the record's number from CollectionSpace (one click selects it), with " (n)" after it,
      lighter, when n Media records in the museum have that number (counted by the number search, so not soft-deleted
      ones), however the admin named the record; "none" when the record has no number. The summary carries each row's
      `identification_number` and that count (`number_matches`), from the same search when the admin gave the number
      and from the Media record and one search otherwise; "not read" when CollectionSpace didn't answer. The table's columns are the thumbnail, "You gave", "Identification
      number", "Media CSID", "Blob CSID" and "Kind" ("Served today" and "Found in" were taken out in version 77: whether
      a record is served today is in its number's box, and everything in the list is recalled either way). Every
      Media and Blob CSID in the dialog links to Media look up for it: in the numbers' boxes (the whole Media CSID; the
      checkbox is named "Recall <Media CSID>" for screen readers, since the CSID is no longer its label), under "You
      gave", in the list's Media CSID and Blob CSID columns, and an already recalled one under "Not recalled" (a CSID
      not found, and a path, aren't links). The link opens Media look up in a new tab (`target="_blank"`, the CSID in
      its address as `/lookup?q=<CSID>`, which Media look up already reads), so the recall in progress, its choices and reason, stays open in this one; ⧉ stays beside each. The
      mockup, a single page, goes to Media look up instead, with "← Back to the recall" reopening the dialog as it was. Every heading but the
      thumbnail's sorts the table (a button, with aria-sort on its heading): ascending, then descending, then back to
      the order of the list as given, with the records chosen for a number after the rest. "You gave" sorts by its first
      entry, and identification numbers and CSIDs sort as people read them (1-9 before 1-10); equal values
      keep the list's order. The sort is the browser's alone (the summary isn't asked for again), and lasts until the
      dialog is opened again; a record just chosen is scrolled into view wherever it sorts. It shows three and
      a half records, scrolling when there are more, with its column headings in place; with numbers to choose for,
      it's that height even when empty, so nothing moves as records are chosen. A handle above it (the double arrow of the time columns, turned upright; a separator with its height
      as its value) drags it taller, to at most half the dialog, and never shorter than three and a half records; in a
      short window, only as tall as keeps the reason and the buttons in sight. Arrow keys, Page Up and Page Down move
      it, Home and End go to the shortest and tallest, and a double-click switches between them. The height lasts until
      the dialog is opened again.
    - **At the bottom, fixed:** the reason, and the buttons. With entries not recalled, "5 entries won't be recalled"
      is beside the buttons, in red, with "; they'll be in the audit log" (decided December 21, 2026), so it's in sight
      when confirming; it doesn't stop the recall, and each is in the
      audit log (What wasn't recalled, under Recalling by identification number). While a number has nothing chosen, its name is beside the
      buttons ("Nothing chosen for 2 numbers: 3-23071; 9-31207"); it doesn't stop the recall. With numbers to
      choose for, "Recall 0 Media records" shows, disabled, until one is chosen.

    The preview, buttons and all, fits a phone and a short window, where the whole body scrolls. When CollectionSpace changed
    since the preview, the new preview opens in its place under a red message, with the reason and the choices of
    records still listed. Viewing a file from the preview returns to it with the choices, the reason and where each part was scrolled.
  - **Past requests' Blob CSID and Size columns** (Richard, October 14, 2026). A Blob path in a shape Serena serves,
    with a CSID in Serena's format, shows only what differs from row to row: its Blob CSID, shortened, in the "Blob
    CSID" column, and its size in its own "Size" column (both tables); the path is on hover, in ⧉, in the file dialog
    and in the CSV export. A Media URL in a shape Serena serves shows
    "Media <shortened Media CSID>" in the Blob CSID column, with its size, and opens its file the same way (pull
    request 15, D179). Any other path (a bare `/blobs/<CSID>`) shows the path itself, shortened
    in the middle to its first 26 and last 14 characters, with "(not a Blob path)" and no size; ⧉ only when it's
    shortened. A line break or other control character in a path is logged percent-encoded (`…/content%0A`), so such a
    path shows as one of these, not as the Blob path without it (December 18, 2026; lines logged before don't have
    it). In a path with anything like the PDF link suffix, it's dropped instead, so it can't hide the suffix. The Size
    column sorts by size, smallest to largest: the museum's derivatives in their configured order, then the
    original file, then anything else. A size that isn't
    one of the museum's shows the name asked for and a muted "(invalid)" (a mistake, or a size only other museums
    serve), and sorts last. The "Signed link" column appears only for a museum with signed access (Cinefiles), which
    the report says (`signed_links`).
  - **Past requests' Staff column** (MON-129, mockup version 78) appears when a listed request is a staff one (see
    Internal images for signed-in staff): the portal, or "no valid link", and for a served one "internal image" or
    "public image". Its path shows as a Blob path does, with "(staff)", so that Most requested tells it from the same
    file's public path. The CSV export has the same in its last three columns (staff, portal, internal). A staff link
    isn't counted as a "Signed link", which is a reader's. The counts include staff requests. A staff path given to Media look up
    or the recall form is read as the same file's public path, so Media look up says what the public gets.
  - **Media look up forgives a path's shape** (Richard, October 14, 2026), as the recall form does: a URL or a path,
    with or without its leading slash (`pahma/imageserver/…`), or with no museum (`imageserver/blobs/…`,
    `blobs/<CSID>/…`), read as the signed-in museum's. Another museum's path says which museum it is: "That's a
    Cinefiles path; you're looking up PAHMA's files."
  - **Media look up's sizes** (Richard, October 14, 2026). The sizes table folds away under one line that says what its
    rows would, "Sizes (6): none served (recalled) · cached: Medium". It starts open only when the sizes differ (some
    served, some not), then stays as the admin leaves it, like Details; a path's look up (one size) shows its row with
    no box. Each size is a link that opens that size's file in the file dialog, without the dialog's "Media look up"
    button (this is that page).
  - **Errors without Serena's explanation** (Richard, October 14, 2026). When the admin API's answer has no
    explanation of its own (a proxy's error page, say), the app says what it means and keeps the code: 502, 503 or
    504, "Serena can't be reached right now. Try again in a minute. (502)"; any other code, "Serena gave an unexpected
    answer. (<code>)".
  - **Keeping an admin's place** (Richard, October 14, 2026). Manual refresh is kept alive too (issue #118), so coming
    back from a refresh's page finds the ETL list chosen, what was typed and the dry run's result. The list pages (Past
    requests, Recalls, Alerts, the Audit log, Past refreshes) keep their filters and each table's sort, page and page size in the address, defaults
    left out, and are kept alive (one per museum), so Back, "← Back to …" or a shared address finds the same view,
    scrolled where it was; coming back reloads Alerts, Recalls, the Audit log and Past refreshes, and Past requests
    once the numbers it shows are more than a minute old, through Serena's minute (issue #100). A page reached through a link in the app (a path, a CSID, a refresh ID, a
    target) starts with "← Back to <page>", which returns there (the browser's Back when that's the entry before);
    a page opened from the menu, the bell, the gear, the banner, a bookmark or a shared address has none. Each browser
    history entry keeps its own, so Back and Forward show the right one.
  - **Tooltips and screen readers.** Column help stays open while the pointer moves onto it and closes with Esc
    (WCAG 1.4.13); a shortened CSID carries the whole CSID for a screen reader, and a path's link names the whole
    path.
  - **The file dialog** says the one reason there's no picture: a PDF (with "Open it in a new tab"), a 3D model, an
    audio file, a file of a type this page can't preview (a TIFF, say, which Serena may still serve), a file over the
    size limit, or nothing to show because Serena has no cached copy and CollectionSpace has no such file, answered
    with an error or can't be reached. The admin API's 404 for a preview carries that sentence (one reason each since
    December 18, 2026).
- **First-release features:**
  - alerts: the bell, the banner, the Alerts page and acknowledging there, one at a time or all at once (see Watchdog
    and alerts);
  - refreshes: history, status, reasons and the ETL list check's problems; the actions in Admin actions on refreshes;
  - the Past refreshes, Alerts and Audit log pages show the last 30 days, newest first; the browser sorts all 30 days by a
    column's name (each click switches between ascending and descending; a table is always sorted) and pages them, 25 rows to start (10, 25, 50 or 100) (decided October 12, 2026, D91 to D94);
  - per-museum settings, on a Settings page (D86 to D90, D95): the watchdog deadline (one time a day, HH:MM Pacific),
    the ETL's poll interval (5 to 300 seconds) and step timeout (60 to 7,200 seconds), the delta threshold (0.1 to
    100%), the size limits by kind (1 to 2,048 MB), the audit retention (D97) and where the placeholder image
    comes from (D169, D329). Any admin of the museum may change
    one, with a reason; the audit log records the value before and after; a change to the delta threshold or the
    audit retention raises an emailed alert. Each setting shows its default value (the starting value in
    configuration), and "Use default" removes the admin's value. For the audit retention, the page says how many entries a shorter period would remove
    at the next daily removal. Serena sends what each value must be (a whole number or a number with its bounds, a
    time, a choice or a Media CSID, the bounds read from the settings' own model so they can't drift); the Change
    dialog shows it as the field's hint and checks the value on Save, before sending it, saying what's wrong under the
    field in words ("Give a number from 0.1 to 100.") with the dialog left open. A value Serena refuses anyway is said
    there too, for every setting as for the placeholder image (D170), and Serena says it in the same words, never
    its validation library's (decided October 20, 2026, D219 to D221);
  - the audit log's CSV export: every entry the museum keeps, oldest first (time, by, action, target, details),
    with any cell a spreadsheet could run as a formula made safe (D96); the export is audited;
  - where the placeholder image comes from, a setting (see Placeholder image);
  - recalls: the Recalls page, recalling by Media or Blob CSID, and Release (see Recalls);
  - the Past requests page: what Serena served and couldn't serve (see The Past requests page, below);
  - "Media look up": why a file is or isn't served (see below);
  - an "API documentation" button: Swagger UI, bundled with the app (no CDN), read-only, showing the ETL API's
    description generated from the code (decided October 10, 2026);
  - an audit log of every admin action: sign-in, sign-out, signing everyone out, recall, release, cancel, a settings change
    (before and after), a retried ETL list update, an override of the delta threshold, an acknowledged alert, a
    manual refresh (stored as `admin_refresh`, shown as "manual refresh", with Apply's reason; until the October 28,
    2026 flow is built, also a manual refresh's update run, `update_run`) and an audit export (choosing the placeholder image is a settings change), each
    with the admin's username and its target; never a password, token or file's content (decided October 10, 2026).
    The ETL's calls that change something are there too (Richard, October 13, 2026, D150): starting a refresh,
    uploading an ETL list and asking for the check, by "ETL (<museum>)", with which of the museum's two tokens it
    used (`which_key`: current or previous, never the token, so a rotation's progress shows), and each refresh's
    outcome (updated, check_failed, update_failed, abandoned) by the refresh. Not the ETL's polls, `GET`s or ping, which
    it makes every few seconds while Serena checks.
    A refresh ending a recall is in it too, with the refresh as its actor (D119), shown as by Serena (D155).
- **Media look up** (decided October 12, 2026, D121 to D123; redesigned October 13, 2026, D139 to D145, from the UI
  review's layout C). An admin gives a file's URL or path (any shape Serena serves), a Blob CSID or a Media CSID (which
  shows its Blob or Blobs, one at a time). The page's address carries what was looked up (`?q=`), so the file dialogs
  can open it and an admin can share it. It isn't audited (a read, like the Past requests page).
  - **Which Media record** (Richard, October 13, 2026, D153). Under the field, a heading names the record as staff know
    it: "Media <identification number>" (media_common's `identificationNumber`, read in the same call to
    CollectionSpace), with the Media CSID beside it. Without a number (none, CollectionSpace can't be reached, or no
    such record): "Media <Media CSID>". The placeholder image: "Placeholder image". A file with no Media record at all
    (an unknown CSID) has no heading.
  - **Serena's answer.** The verdict first (served; served only on a signed link; or the one reason it isn't, with a
    sentence saying why, from the Blob's kind and access and the size looked up, or else the failing check's outcome;
    issue #208), what to do next, then each size: served or why not, the cached copy (content type, size), when Serena last served it and
    when it first cached it. Each step of the servability check, in order, is in the "In Serena" panel's Details: in
    the ETL list (and the refresh it came from), kind, access and signed access, recall, derivative allowed,
    watermarked size.
  - **A fetch that failed** (decided December 8, 2026, MON-64). A size without a cached copy whose last fetch failed
    in a way a web task remembers (see Image fetch, Remembering a failure) is shown as refused, with that reason, when
    the fetch failed and when Serena asks CollectionSpace again ("Not served: cspace error", or "Served, but a fetch
    failed" when other sizes are served). Each task's memory is its own, and look up runs in whichever task answers
    it, so the fetcher also writes each failure it remembers to the fetch failures table, which look up reads. The
    other task may ask CollectionSpace sooner; if its fetch works, the size is cached and shown as served. Before
    this, look up said "Serena has no copy yet: the next request fetches it" while every request got the unavailable
    image (found on ucb-stage2, December 7, 2026, when PAHMA QA's storage had lost the test records' files).
  - **First cached and last served** (D142, D143). First cached is the cache index's fetched-at. Last served is the
    cache index's `last_served`, to the day: written when a copy is fetched, then on a request that finds it only if
    the time recorded is more than a day old (a conditional update, so tasks don't race; a failure is logged and never
    fails the request). A file requested months apart still shows when, without a write on every request.
  - **Beside it, CollectionSpace now** (D139, reversing D122). One read of the Media record (for a Blob Serena doesn't
    list, the Media search by Blob CSID first), through the same client and service account as a fetch, with its
    timeouts and retries; nothing is stored. It shows whether the record exists or is soft-deleted, its Blob (marked
    when it differs from Serena's), when it last changed, and the museum's lookup fields (D140: configured per museum,
    `lookup_fields`; PAHMA shows "Approved for web", `media_pahma`'s `approvedForWeb` (the XML element; the ETL's SQL reads it as column `approvedforweb`),
    and BAMPFA "Website display level", `media_bampfa`'s `websiteDisplayLevel` (MON-122); the Garden and UCJEPS show
    "Post to public", `postToPublic`; Cinefiles shows none, since its access code is on the Object record (MON-136); a
    vocabulary term shows by its display name, a boolean as Yes or No). Serena never decides from them:
    the ETL's rules do, partly from the Object record, which isn't shown. A size without a cached copy of a record
    that is soft-deleted or gone is shown as refused, since its fetch would be. If CollectionSpace can't be reached,
    the page says so and Serena's answer stands.
  - **What the next refresh will do** (D141). One sentence from what Serena can tell for any museum: the record is
    deleted or gone (the next refresh drops the Blob); it has another Blob (replaced since the last refresh: the next
    refresh lists the new one; otherwise the list still has both); it changed since the last refresh (the next refresh
    shows whether it's still public, and ends a recall if it isn't); or nothing changed (with what happens to a recall).
    It's said once, under the comparison: the line under the verdict says what to do, and never repeats it (decided
    December 8, 2026). The note that these are the Media record's fields only shows when there is a Media record.
  - **An unknown CSID** (decided December 8, 2026). A CSID neither in the ETL list nor in CollectionSpace (in a CSID's
    form; since MON-116, an identification number such as `SERENA-TEST-045` isn't a CSID, and Media look up answers
    "That isn't a CSID, a URL or a path.") gets "Not served: not in the ETL list", then "Check what you looked up: Media look up takes a
    Blob CSID, a Media CSID, a URL or a path, not an identification number…", and under "Serena and CollectionSpace"
    only "CollectionSpace has no Blob or Media record with this CSID either.". It has no sizes and no last served or
    first cached, unless Serena has a copy cached from when it was listed.
  - **Pictures** (D144). "In Serena" shows the largest cached copy; "In CollectionSpace now" the record's current
    largest size, never stored. Both come through the admin API with `no-store`; admins see recalled and restricted
    files too.
- **The Past requests page** (decided October 12, 2026, D100 to D113). What Serena served and couldn't serve for the
  museum, from the app's log:
  - **Lines.** The app logs one line per request (D103): "served", with the path, the size (a derivative, or
    `original`; October 14, 2026), the kind, the cache (`hit`, or `miss` when the file was just fetched) and whether a
    signed link was used; or "unserved", with the reason, the
    path and, when Serena found the Blob in its ETL list (a recalled or restricted file, say), the kind, so the
    Kind column is blank only for a file Serena doesn't know (see Requests Serena doesn't serve). Paths come without the PDF link suffix or a query string; no line holds
    an IP address, a signed link's `uid` or `sig`, or an email address. The page reads these two lines only, not the
    fetch lines: a failed fetch ends in an unserved request with its reason (D104).
  - **Where a request came from** (decided December 10, 2026, D318, MON-74). Every line logged while answering a
    file request, these two and the fetch's included, holds `request_id`, the load balancer's `X-Amzn-Trace-Id`, which
    every request has in AWS, so the lines of one request can be found together (CloudFront's request ID isn't used:
    QA and production have no CloudFront in front of the app). Both lines also hold `referrer`, the `Referer` header cut to its scheme and host (never its path or query string, which can
    hold a search; a host that is an IP address is logged as "(an IP address)"; empty without one); `client`, a short
    family from `User-Agent` ("Chrome", "Googlebot", "a script (curl)", "other"; never the whole string); and `route`,
    `apache` for a request a museum's Apache host reverse-proxied (it adds `X-Forwarded-Host` or `X-Forwarded-Server`,
    which the load balancer doesn't) or `direct` (Serena's own address, a redirect from the webapps load balancer
    included, D311). Whatever arrives is logged: a browser may send no `Referer`, or only its origin. In QA and
    production the webapps load balancer redirects rather than an Apache host proxying, and the browser keeps its
    `Referer` across the redirect (testing checklist section 85, December 11, 2026); where an Apache host proxies,
    whether it passes the `Referer` on is still to check. The page shows them in totals for the range and on each line
    (see Where requests come from, below), and keeps them past the log's 30 days with the daily request counts
    (MON-73).
  - **Layout** (D105; its order since D340, MON-117, mockup version 77). At the top, the range's totals: "Served",
    with the served requests by size, smallest to largest ("by size: Thumbnail 9 · Medium 4 · original 1"; Richard,
    October 14, 2026), and "Unserved", with its reasons, side by side and the same height while both are open; then
    "From the cache or CollectionSpace"; then counts by day (served; unserved by reason); then Requests, a table of
    lines, newest first, sorted by a column's name and paged like the other tables, filtered by outcome, by reason, and
    by referring site and client; then the 10 most-requested paths; then Top referring sites and Requests by client
    (MON-73); then "Referring sites and clients". By day, Requests and Most requested are the page's full width. A new
    range, outcome, reason, site or client starts the table on its first page, and a Refresh keeps the page (MON-75,
    December 11, 2026). Times are UTC or local, as the app bar says (D340); Export CSV stays at the right of the
    filters, even when they wrap. A Blob CSID (in the table and the most-requested list) reads as text until hovered or focused, then as a link
    that opens that size of the file in a dialog, with the request's outcome, "Media look up" (on that path) and
    "Dismiss"; a path whose CSID isn't one CollectionSpace makes stays text (D145).
  - **The cspace error dialog** (decided December 10, 2026, D319, D320, MON-72 and MON-74; mockup versions 65 and
    66). On a `cspace_error` line, the reason reads as text until hovered or focused, then as a link, like the Blob
    CSID, that opens a dialog. Only that reason has one (the others say enough, and Media look up says more), and the
    CSV export is unchanged.
    - **What CollectionSpace answered** (D319). The `cspace_error` line holds, besides the request's origin:
      `cspace_step` (`record`, the light check, or `file`, the fetch), `cspace_status`, `cspace_seconds` (how long
      CollectionSpace took), `media` (the Media CSID, from the ETL list), `failed_at`, and what Serena keeps of the
      error answer: `cspace_type`, `cspace_length`, `cspace_first_line` (its first line, or an HTML page's title, with
      the markup and control characters removed, scrubbed like every log line, at most 300 characters) and
      `cspace_print` (the first 8 hex digits of the SHA-256 of its first 64 KB, so matching errors can be counted
      without keeping their text). The rest of the answer isn't read or kept. A request answered from a remembered
      failure (see Image fetch) has `remembered` and that failure's details, so the dialog says when it failed and
      opens that request when it's in the list. With the line come the build (`SERENA_BUILD`) and, in AWS, the web
      task that answered, from the line's log stream.
      A `cspace_error` line logged before the build that records these details (decided December 11, 2026; mockup
      version 68) has none of them, nor the request's origin: in AWS, only the web task. Its dialog says it was
      logged before the details and shows only the request, the web task, Around it and the check: it leaves out the
      answer and the origin rather than show empty or guessed values.
    - **Around it.** From the lines the page already has (the range's, at most 10,000): the same file's other sizes
      (the newest request for each), how many cspace errors the Media record had (asked, and answered from memory),
      how many had the same fingerprint, and the museum's cspace errors in the range.
    - **Check with CollectionSpace now** (D320). `GET /admin/v1/museums/<museum>/requests/cspace-check?path=<logged
      path>` asks CollectionSpace, now, for the Media record (its state and when it changed), the Blob's own record and
      every size the kind has, the way a fetch asks (through the Media service, by Media CSID) but reading only each
      answer's status, type and length; nothing is served, stored or remembered. The Media CSID and Blob come from the
      ETL list, never from the admin. The answer says whether every size passes (the error has passed), every size
      fails (the file is probably missing or damaged in CollectionSpace's storage) or only some fail (those
      derivatives, which CollectionSpace staff can usually make again). A read, like Media look up, so not audited;
      each web task allows one check per file every 10 seconds (429 inside that), and CollectionSpace unreachable is a
      503 that says so.
  - **Where requests come from** (decided December 16, 2026, MON-73; mockup version 72). From each line's `referrer`,
    `client` and `route` (D318), for the range:
    - **Top referring sites**: the 10 sites with the most requests, then the rest counted together as Other sites
      (with how many), then No referring site (none sent) and Not recorded, each with its requests, served, unserved
      and unserved by reason. A site is shown as text, without `https://` (its whole origin on hover), never as a link,
      since the sender sets it.
    - **Requests by client**: each client family, most requests first, with its type (browser, crawler, script,
      other, or none for no `User-Agent`; the types are Serena's, `request_origin.CLIENT_TYPES`), served, unserved
      (its reasons on hover), and how many of its requests sent no referrer, so crawlers and scripts can be told from
      browsers; then No User-Agent and Not recorded.
    - **The table** has a From column (the site, and the client under it) and Referring site and Client filters (in
      the address, `site=` and `client=`; a site or client, `(none)` or `(not recorded)`), which a new range clears.
    - **Not recorded.** A line logged before MON-74's build has no origin; it's counted and shown as Not recorded,
      never as none. A line has its origin when it has a `route`, which every line since that build has (a request
      always comes in by one route), while a referrer or client the request didn't send is logged as "".
    - **Over time.** Referring sites and clients, a card kept with the daily request counts (see Daily request
      counts, below).
    - **Privacy.** Host and client family only, as logged: the page still holds no personal data, so reading it stays
      unaudited (D111). The counts are of requests that reached Serena, not page views: a browser that already has
      the file doesn't ask again, and the page says so.
  - **Range** (D106). The last hour, 24 hours or 7 days; 24 hours to start.
  - **More than 10,000 lines** (D107). A Logs Insights query returns at most 10,000 rows: the table lists the newest
    10,000 and says so; the counts and the most-requested paths cover every request.
  - **Queries** (D108). The admin API runs eight fixed queries (lines, with a cspace error's details and the log stream (D319), served by day, unserved by day and reason, most
    requested, served by size, from the "served" line's size, served by cache, hit or miss, issue #96, and requests
    by referrer and by client, each with its outcome and reason and whether the line has a route, the client's also
    whether it sent no referrer, MON-73) with CloudWatch Logs Insights on the app's log group, at the same time, and waits for them, polling
    every second, for up to 30 seconds; past that it stops them and asks the admin for a shorter range (504). Each
    report is kept a minute per museum and range, so reloads don't start new queries. The page shows a spinner while
    it waits. Logs Insights can't limit a query to one museum: every query filters on the signed-in museum, which comes
    from Serena's list of museums and is checked to be lowercase letters before it goes into the query, so nothing an
    admin types reaches a query.
  - **Refresh** (issue #100, decided October 26, 2026, mockup version 46). Beside the range, "Read <time> UTC" says
    when Serena read the log for the numbers shown (`read_at`: up to a minute ago, as above), and Refresh reads it
    again now for the whole page: `fresh=1` on `GET …/requests` and `GET …/requests/counts` skips the kept answer and
    replaces it (the counts' stored days don't change). While it reads, the numbers stay and "Reading the log…" with
    a spinner takes the time's place. To keep repeated clicks from flooding Logs Insights (eight queries a report, two
    for the counts), each web task allows one fresh read per museum every 10 seconds; inside that, it returns the
    kept answer with `try_again_in` (whole seconds), and the page says "Read again less than 10 seconds ago, so Serena
    gave the same numbers. Try again in <n> seconds." Requests has its own Refresh too (D340, MON-117), a circular
    arrow before the Outcome filter that turns while Serena reads: it does what the page's Refresh does, so the counts
    and the table always come from the same read, and its "Try again" line is below the filters rather than at the top.
    The limit, like the minute, is kept in each task's memory, so
    with two web tasks a museum gets at most two fresh reads every 10 seconds. A request still needs up to about a
    minute to be searchable in Logs Insights, whatever Refresh does. The page doesn't poll.
  - **Locally** (D109). With `SERENA_LOG_FILE` (allowed only with a local DynamoDB endpoint), the app also writes its
    log lines to that file (20 MB and one rotated copy), and the admin API runs the same eight queries in Python over
    it, in place of CloudWatch. Tests use the same stand-in; a separate test checks the Logs Insights query text.
  - **Who** (D111). Any admin of the museum; reading the page isn't audited (it holds no personal data).
  - **CSV export** (D112, D113). "Export CSV" saves the lines matching the page's range and filters (outcome,
    reason, and since MON-73 site and client; at most 10,000), newest first (time, outcome, reason, path, kind, cache,
    signed link, and since MON-73 referring site, client and route: blank when the request sent none, "not recorded"
    for a line logged before MON-74's build), formula-safe like the audit log's export:
    `serena-requests-<museum>-<date>.csv`.
  - **Daily request counts** (decided October 26, 2026, issue #96). The log is kept only 30 days, so for counts over
    weeks, months and years the worker counts each museum's requests per UTC day and keeps them in the Request counts
    table for good: served requests that were cache hits (answered from the cache) and misses (fetched from
    CollectionSpace), and unserved requests by reason. The hit rate is hits / served. Weeks (ISO, starting Monday),
    months and years are sums of days, all in UTC.
    - **When.** A day is counted an hour after it ends (so the log has all its lines); the worker looks once a UTC day,
      and again an hour later for a museum whose count failed. Each time, it counts every day still wholly in the
      log (the last `log_retention_days` less 2: 28 days in AWS) that has no count yet: its first run backfills those
      days, and a day missed while the worker was down is counted on its next run. A stored day is never counted
      again (a conditional write), so lines logged after its count are left out. A day with no requests is stored
      with zeros; so is a day before the environment existed, within those 28.
    - **How.** Four Logs Insights queries per museum, however many days are missing: served requests by day and
      cache, unserved requests by day and reason, and (MON-73) requests by day and referrer and by day and client,
      each with whether the line has a route, on the app's log group, with the page's museum filter. The worker waits
      up to 5 minutes for them. Locally, the worker can't read the web container's log file, so it counts nothing;
      tests count from a log file.
    - **Where requests came from** (decided December 17, 2026, MON-73; mockup version 72). Each day's item also
      keeps the day's 20 referring sites with the most requests by name, the rest together as Other sites, those
      with no referrer, and its requests by client family (and with no `User-Agent`), with a line without a route
      counted as not recorded, as on the rest of the page; `origins_at` says when. So a site outside a day's 20
      reads a little low over a week, month or year. The sites query sorts by requests, so a 10,000-row answer
      leaves out only the least-requested sites; Other sites is at least what the named sites, none and not recorded
      leave of the day's requests. A day counted before MON-73 has none: while the log still holds it, the worker's
      next count adds them (a conditional write, once; the count itself stays), and the worker counts on its first
      loop after a deploy. Its requests are not recorded once the log no longer holds it.
    - **On the page** (mockup version 43, Richard, October 26, 2026). A card below By day and Most requested, "From
      the cache or CollectionSpace", collapsed to start: one line of totals since the first day counted ("Since Apr
      14, 2026: 6,858 served · from the cache 5,493 (80%) · from CollectionSpace 1,365 (20%) · unserved 126") and a
      bar of the two. Opened (remembered in the browser), it adds a Day / Week / Month / Year switch (in the address,
      `counts=`) and a table, newest first: the last 31 days, 13 weeks, 12 months or 10 years, each with served, from
      the cache, from CollectionSpace, the share from the cache, a bar, and unserved. Today's row (and yesterday's,
      until the worker has counted it) is read from the log as the page asks, marked "today, so far"; the first week,
      month or year counted says when counting began ("from Apr 14"). It doesn't follow the page's range. The admin
      API's `GET /admin/v1/museums/<museum>/requests/counts?by=day|week|month|year` serves it, each museum's answer
      kept a minute; when the log can't be read, the stored counts still come, with why today's are missing. The
      Served card at the top splits the range's served requests the same way ("from the cache 15 · from
      CollectionSpace 7"), from a sixth query of the report.
    - **Referring sites and clients, on the page** (MON-73, mockup version 72). A second card below it, collapsed
      to start like it: one line of totals since the first day with a recorded origin (requests, the site with the
      most and its share, no referring site, and the shares from browsers, crawlers and scripts), and the requests
      not recorded. Opened (remembered in the browser), a Sites / Clients switch (`origins_view=`) and a Day / Week /
      Month / Year switch (`origins=`, week to start), and a table, newest first, as many rows as the counts card:
      Sites shows the 5 sites with the most requests over the rows shown, Other sites, No referring site and Not
      recorded; Clients shows browser, crawler, script, other and none sent, Not recorded, and each family's
      requests under the table; each count with its share of the row's requests. Sites are text, never links. The
      admin API's `GET /admin/v1/museums/<museum>/requests/origins?by=day|week|month|year` serves it from the same
      days as `/requests/counts`, read once for both cards and kept a minute.
  - **Collapsible panes** (D339, Richard, December 20, 2026, MON-113; mockup version 76). Every pane of the page
    collapses to one line, its name and a summary: Served, Unserved, By day, Most requested, Top referring sites,
    Requests by client, and Requests, which holds the filters, Export CSV and the table; the two counts cards above
    already did. The new panes start open and the counts cards collapsed; each one's state is remembered in the browser
    (local storage, a key per pane), not in the address. Since D340 (MON-117, mockup version 77), Served, Unserved,
    "From the cache or CollectionSpace" and By day start collapsed each time the page opens, and aren't remembered;
    a new range or a Refresh leaves them as they are. A collapsed pane's summary follows the range, the filters
    and Refresh as its contents would. "Expand all" opens every pane, the counts cards too, and reads "Collapse all"
    only while every pane is open. Nothing changes in the admin API.
- **Browser tests.** `serenade/`, written as the team writes them for BOA, Damien and Diablo (pytest and page
  objects), run with `./serena ui` against the local stack and the simulator's synthetic accounts (decided October
  10, 2026). Not in CI yet. A second set, `serenade/aws/`, checks a deployed environment after a deploy or resume
  (`./serena aws test`, D222 to D231): what Serena serves through CloudFront, the admin app, a recall it cancels and
  the logs' permission errors; against a real CollectionSpace only the tests that look, for the museum
  `--museum` names, or PAHMA (MON-122), except on QA against PAHMA
  QA, where the recall and its cancellation run too, on SERENA-TEST-001 (decided December 15, 2026). Run by hand, signed in, never
  in CI. A third, `serenade/qa/`, automates the testing checklist's section 63 on QA (`ucb-qa`; `ucb-stage2` until it's
  retired) against PAHMA QA's
  synthetic records (`./serena aws test --synthetic`, decided November 6, 2026): unlike the AWS tests it changes
  those records through the team's make-test-media.py (kept outside this repository, which names no test record's
  CSID), two of PAHMA's settings and a recall, each put back where it can be.

## Infrastructure and operations

- **Compute.** FastAPI on Uvicorn, one process per ECS Fargate task (so in-task state such as the shared first fetch
  and the concurrency cap holds per task). Fargate rather than Lambda: no cold starts for pyvips, and warm connection
  pools for crawler bursts. The worker is a second ECS service from the same image (`deploy/Dockerfile`: the app and
  the built admin app, D190). Both run on ARM: the app with 1 vCPU, 2 GB and 50 GB of ephemeral storage for fetches,
  one task in personal-dev and two elsewhere; the worker with 0.5 vCPU and 1 GB, the old one stopped before the new
  one starts. A deploy that doesn't start rolls back (D188).
  - **Fargate rather than EC2 (decided October 22, 2026).** The legacy imageserver's access logs (January 2025 to
    October 2026, all five museums; `docs/access-log-analysis.md`) show a small, bursty load: 0.45 requests a second on
    average, 6 at the 99th percentile second, 200 at the busiest, the busiest minutes almost always one crawler fetching
    in bulk. Serena's tasks carry far less of it than the legacy server did: the bytes (16.9 TB over the period) go from
    S3 through CloudFront and never through a task, a hit is a table lookup and a redirect, and misses are limited by
    the fetch rate agreed with Lyrasis and the concurrency cap, not by CPU. EC2's lower price per unit of compute pays
    off only on instances kept busy; here it would buy idle instances in two zones, plus the patching, instance images
    and capacity planning that Fargate leaves to AWS.
  - **When to revisit:** sustained heavy load (every museum moved, with crawler traffic far above today's), a need for a
    large local disk cache shared by tasks, or host-level agents that campus security requires. Moving would change the
    Terraform's ECS capacity, not the containers or the rest of the design.
  - **Task sizes are starting values.** 1 vCPU and 2 GB for the app allows for fetching large files (up to 234 MB in
    the logs, a PDF; 161 MB for an image) and for watermarking; the CPU may be more than needed. They are to be measured in stage 1 (the simulator
    in the UC Berkeley account) by replaying a slice of the access logs, and set from what CloudWatch reports.
  - **The replay (decided October 22, 2026, D278 to D288).** `./serena aws replay` (`serenade/load/replay.py`) sends a
    slice of a cleaned monthly access log (the busiest hour or minute, or a time and length; the logs stay on the
    Mac, never in the repository) from the Mac, through CloudFront, in its real order and spacing, at a chosen speed.
    Every request goes to one simulated museum, and each logged file becomes one of the simulator's records, the same
    file always the same record, so Serena's hits and misses follow the real pattern. The fake ETL makes the records
    first, with files of about the logged sizes (`--sizes`, which the replay prints; see The simulator in AWS).
    Redirects aren't followed, except one in `--follow`. A request that fails before any answer on a connection that
    has already had one is sent once more on a new connection, since CloudFront closes idle keep-alive connections
    (November 3, 2026). A first replay over a set of records is cold, a repeat warm;
    `--first-row` maps onto new records for another cold one. It runs only against an environment with the simulator
    and closed image paths, so a miss never reaches a museum's CollectionSpace, and it ends with the web and worker
    services' CPU and memory from CloudWatch for the run.
  - **Filling QA's cache (decided December 20, 2026, D337).** PAHMA QA's CollectionSpace has production's records but not
    their files, so QA can't be tried with many real images by asking it for them. `./serena aws fill-cache`
    (`serenade/load/cache_fill.py`) copies files into QA's cache from production's Serena instead, by asking it for them
    as a visitor would. It asks only for files on a list made from that Serena's own log (`serenade/load/served_list.py`:
    public files it served), which it therefore has in its cache already, so it fetches and stores nothing new. It
    copies only what QA itself would serve the public, stores each file as a fetch does (`objects/<sha256>`, then the
    cache index), and only if the bytes have the hash in the signed URL. It never calls CollectionSpace. It runs as one
    task made from the web app's task definition, so nothing is deployed and it isn't part of Serena, and both the
    command and the script refuse any environment but QA. It doesn't try Serena's own fetch path: the replay, with the
    simulator, does. The list and the log stay out of the repository.
  - **Load-testing QA with production's requests (decided December 20, 2026, D338).** `./serena aws replay --events`
    (`serenade/load/replay_served.py`) sends QA the requests in production's log, in their order and spacing and at a
    chosen speed, for the files QA has cached only (the list the fill saves). So none is a miss, and none reaches PAHMA
    QA's CollectionSpace. It stops if more than 2 answers in 100 aren't a stored file, refuses any environment but QA,
    and ends with the services' CPU and memory, as the other replay does.
- **Front door in QA and production: the split (decided October 23 to 28, 2026, D289 to D301, D306, D307; WAF rules December 10, 2026, D316).**
  Operations chose this design on October 27, 2026 (D301), over sending browsers to S3 presigned URLs: CloudFront's
  URLs are the same for every web task within a window, so browsers reuse images; it serves HTTP/2 and HTTP/3; viewers'
  addresses never reach S3's logs and links don't show the account ID; and there is one signing path.
  - **The app** is behind an internet-facing load balancer on a campus domain from DevOps, one per environment, with
    an ACM certificate that AWS renews: its own, validated by DNS (D293, D294), or one DevOps already has in ACM
    (D310). Apache on the museums' webapps hosts
    reverse-proxies the legacy paths to it over HTTPS, so the URLs and the portals don't change (D290).
  - **Address rules** are at the load balancer: its security group admits only the Apache hosts, the ETL server and
    campus and VPN ranges; listener rules with source-address conditions send `/etl/` only from `ETL_CIDRS` and
    `/admin` only from `ADMIN_CIDRS` to the app and answer anything else with a fixed 403. Terraform generates as many
    rules as the address lists need (D291). With `OPEN_IMAGES=true` (D311, decided December 7, 2026), the security
    group admits anyone instead, so anyone reaches the image paths and `/health`, and the listener rules keep `/etl/`
    and `/admin` to their lists as before (the load balancer normalizes a request's path before it matches them).
    Visitors' requests then come straight from their own addresses (the WAF's rate limit counted them by source
    address, D306, until D316 dropped it). The security group keeps its description, which no longer lists everyone it admits: a new one
    would replace the group.
  - **AWS WAF** is a regional web ACL on the load balancer, and none on CloudFront (D292). Its rules are UC Berkeley
    Operations' (D316, decided December 10, 2026): Ops set them on QA's web ACL in the console, and QA and production
    keep the same ones, in Serena's Terraform so a deploy keeps them. In order: Ops's own IP sets (the campus ranges and
    the CollectionSpace servers, the ETL's among them) allowed before any other rule; AWS's managed rule groups, each
    blocking what it matches (known bad inputs, the Common rule set, the Linux and Unix rule sets, the IP reputation
    list and the anonymous IP list); and last, a block on any `Host` header not ending in the campus domain. The ETL's
    servable lists, Manual refresh's uploads and an uploaded placeholder image are over the Common rule set's 8 KB body limit, so they pass only
    because their senders are in Ops's IP sets. The IP sets are Ops's: Serena's Terraform reads them by name
    (`WAF_ALLOW_IP_SETS`, with `WAF_HOST_SUFFIX` in the committed settings file only, as D308's), and the deployer may
    put them in a web ACL but not change them. This replaced Serena's earlier rules, which had a rate limit per address
    (by `X-Forwarded-For` for the Apache hosts' requests, D306), Bot Control counting and the Common rule set's body-size
    rule counting; there is no rate limit since. A direct path for the ETL that skips the WAF was postponed until after
    production (MON-70). The Apache hosts' IP set that the earlier rules allowed (`<name>-apache`, D290) isn't deleted
    by the deploy that changes the rules: Terraform would delete it before changing the web ACL that still uses it,
    which AWS WAF refuses (production's first apply, December 12, 2026). Terraform forgets it instead (a `removed`
    block), and it is deleted by hand once the web ACL no longer refers to it (`deploy/README.md`).
  - **The certificate** is requested by `deploy/terraform/registry` (applied first by `./serena aws deploy`), which
    prints its DNS validation record and stops while it isn't issued; once DevOps has added the record, the next deploy
    goes on (TQ4). With `CERTIFICATE_ARN` (D310, decided November 25, 2026), the load balancer takes instead a
    certificate already in ACM, in the environment's region and account: DevOps's wildcard for the campus domain,
    which covers both QA's and production's campus names and saves a validation record per environment. Then the
    registry requests none, and the deploy goes on only if that certificate is issued and names `DOMAIN_NAME`, exactly
    or as a wildcard for it (one label). Serena never changes or deletes it: the deployer's ACM writes need the
    `project=serena` tag, which it doesn't have. A certificate Serena had requested before is deleted once the load
    balancer no longer uses it (ACM refuses to delete one in use): the deploy that moves the listener keeps it, under
    the name it was issued for even when `DOMAIN_NAME` changes in the same deploy, and the next one deletes it. QA
    moved that way from its first name to a campus name the wildcard covers (decided December 8, 2026). DevOps's certificate must be one ACM issued, not one imported, which ACM doesn't renew. The
    load balancer takes HTTPS only (TQ5), and HTTP/1.1 only (D309, decided November 22, 2026):
    HTTP/2 had been turned off on `ucb-stage2`'s load balancer outside Terraform, as UC Berkeley's Operations did on
    the BMU's, and the next deploy planned to turn it back on; `enable_http2 = false` keeps it off in every shared
    environment. Apache and CloudFront speak HTTP/1.1 to it anyway. Anyone its security group admits (the Apache hosts,
    `APACHE_CIDRS`; the ETL servers; campus and VPN; with `OPEN_IMAGES`, anyone) reaches the image paths and
    `/health` (TQ6, D311).
  - **The files and the unavailable images** stay on CloudFront: a distribution with only the file and SVG paths,
    signed URLs, origin access control and the static bucket, at its own `*.cloudfront.net` address (D293). It has no
    address rule and no web ACL; a file needs a fresh signature from Serena, which is issued only through the load
    balancer and its WAF. Its function only rewrites the path (D307). See Signed URLs and Unavailable images.
  - **Timeouts.** See Image fetch (D295).
- **Front door in personal environments and stage 1 (decided October 14, 2026, D183 to D186).** CloudFront, at
  its own `*.cloudfront.net` address for HTTPS until there is a domain (then an alternate name and a certificate on the same distribution), in front of an
  internal load balancer through a VPC origin, as in the BMU; the load balancer is never on the internet, and its
  idle timeout is 300 seconds. CloudFront waits at most 60 seconds for an answer (180 with a quota increase, not
  needed, since QA and production don't use this front door): a first request whose fetch takes longer gets a 504, the fetch finishes, and the next
  request is a hit (D184). Of the app's answers, only the admin app's built files are cached there; the same
  distribution delivers the museums' files and the unavailable images (see Signed URLs and Unavailable images). A CloudFront Function checks the
  visitor's address (D185): `/etl/` only from the ETL servers, `/admin` only from campus networks, the image paths
  and `/health` from anywhere where images are open (`open_images`), otherwise only from listed addresses. AWS WAF on the
  distribution, where it's switched on (D186): AWS's managed rule groups as in QA and production (D316), without
  Ops's IP sets or the `Host` check, and with the Common rule set's body-size rule counting, not blocking, so a ETL
  list can be uploaded. (Until December 10, 2026, it also had a rate limit per address and Bot Control in count mode.)
- **Network (D187).** The BMU's: a VPC across two zones, the tasks in public subnets with public addresses and no
  NAT gateway (their security groups take traffic only from the load balancer), the load balancer in private
  subnets, and gateway endpoints for S3 and DynamoDB. No fixed outbound addresses: Lyrasis doesn't restrict callers
  by address. That is the personal root's network. In QA and production Serena uses a VPC Operations provides
  (D303): for QA, its development and QA VPC; for production, its production VPC, the one the production webapps
  host is in (decided November 24, 2026). That VPC had only public subnets, so Operations adds two private subnets in
  two zones, a NAT gateway and a route table for them, as the QA VPC has. The environment's settings name the VPC and
  its subnets (`VPC_ID`, `APP_SUBNET_IDS`, `LB_SUBNET_IDS`), and Terraform checks that the subnets are in the VPC: the
  tasks run in the private subnets behind the NAT gateway, the load balancer is in the public subnets. With
  `CREATE_GATEWAY_ENDPOINTS=true`, Terraform adds S3 and DynamoDB gateway endpoints to the private subnets' route
  tables; with `false`, it adds none and uses the VPC's own where they're on those route tables (stage 2), and
  traffic to a service with none goes through the NAT gateway, which charges for it by the gigabyte. The setting
  covers both services, and a route table can have only one endpoint route per service, so where the VPC has an
  endpoint for one of the two but not the other, either Serena makes both and the VPC's own stays off the private
  subnets' route table, or Operations adds the missing one. Production's VPC had one for S3 only, and Operations added
  one for DynamoDB on the private subnets' route table, so production uses `false`, as stage 2 does (November 25,
  2026). Serena's deployer then needs no VPC, subnet, route or gateway changes (D303).
  - **The webapps host in the same VPC.** The production webapps host, which runs both the Apache that proxies the
    image paths and the ETL, is in a public subnet of Serena's VPC with a fixed public address of its own. It calls
    Serena by its campus name, which resolves to the internet-facing load balancer, so its requests arrive from that
    public address, not through the NAT gateway: that address is what `APACHE_CIDRS` and `ETL_CIDRS` list. The NAT
    gateway carries only Serena's own outbound calls (CollectionSpace, and AWS services without a gateway endpoint).
- **Routing.** The legacy imageserver's paths on each museum's webapps host are sent on to Serena, one museum at a
  time: reverse-proxied by Apache to the load balancer in QA and production (D290), or, from December 7, 2026
  (D311), redirected with a `302` by a listener rule on the webapps host's own load balancer to the same path on
  Serena's campus name, so the browser asks Serena itself and Apache and the legacy imageserver are left out. A
  redirect needs Serena's image paths open to anyone (`OPEN_IMAGES=true`); it is a `302`, never a `301`, which
  browsers keep, so deleting the rule goes back. Operations makes the rule, at first with a test header condition
  so only test requests match it, then without; each museum moves by adding its path to the rule. QA rehearses it
  first. A viewer that reads files from script (D205) follows the redirect only if the webapps load balancer's own
  `302` carries `Access-Control-Allow-Origin`, as Serena's answers do; that is the webapps load balancer's setting,
  Operations' to make. It can only be set for a whole listener, so every answer from the webapps host would carry
  it, replacing the apps' own; QA tried it and turned it off (December 7, 2026). Plain image links don't need it, and
  a client that reads files from script can link to Serena's own address, whose answers carry it.
- **Infrastructure as code.** Terraform, in `deploy/terraform/` (the image repositories, then the app), with state
  in an S3 bucket in each account, applied by `./serena aws` (`deploy/aws.sh`, modeled on the BMU's; D181); who
  runs it, and where, is under Deploys. CI checks the Terraform code and that its tables and settings match the app, with no
  AWS credentials. No secrets in Terraform files or state: Terraform creates each secret empty, and `./serena aws`
  sets it (D191): a museum's CollectionSpace account as typed, a random ETL token or portal signing key shown once
  for the ETL or the portal, the old one kept as "previous". The first environment is personal-dev, in Richard's
  personal account (D182); QA and production follow in the UC Berkeley account. `deploy/README.md` has the commands.
  - **Two roots (decided October 28, 2026, D302).** `deploy/terraform/personal` for personal environments and stage 1
    (CloudFront in front of everything) and `deploy/terraform/shared` for QA and production (the split), built from
    three modules in `deploy/terraform/modules/`:
    - `core`: Serena's own resources, the same everywhere: the tables, the museums' buckets, the KMS key, the secrets,
      the app's and the worker's roles, tasks and services, and the alert topic and alarms. The root gives it the
      subnets, security groups and the load balancer's target group.
    - `files`: the distribution, origin access control, the signing keys' key group, the response headers policies and
      the static bucket. A root may give it the app as a second origin (the personal root does, D183); without one,
      the distribution serves only the files and the unavailable images. The root gives it the function run on every
      request: the personal root's applies the address rules and removes `/<museum>` from a file's path; the shared
      root's only removes `/<museum>` (D307).
    - `simulator`: the simulated CollectionSpace and the fake ETL, where `SIMULATED_CSPACE` is on (D189).
    - `waf`: the web ACL and its logs, for CloudFront (the personal root, where it's switched on) or for the load
      balancer (the shared root), with Ops's rules (D316).

    Each root keeps its own network, load balancer and security groups. Each root's state is
    `serena/<env>/<root>.tfstate`; the personal environments were destroyed before the move, so it needed no `moved`
    blocks.
  - **CI.** `terraform test` against the mock provider runs for each root. The shared root's asserts the
    internet-facing load balancer, its HTTPS listener and per-path listener rules, the certificate, the regional web
    ACL, and a CloudFront distribution with only the file paths: no VPC origin, a function that only rewrites the
    path, no CloudFront web ACL (D298).
  - **Budget.** One AWS budget per account, in `deploy/terraform/registry`, filtered by the project's cost allocation
    tag and alerting the alert address. Which tag key it uses waits on Operations' tagging conventions (D304).
- **Deploys (decided October 22, 2026, D268 to D277).** An environment with real data (stage 2, pre-production, then
  production) is deployed only by a pipeline, never from someone's laptop (D268; D193 now covers only personal-dev).
  - **How it runs.** Someone starts the deploy workflow by hand from `main`, choosing the environment (decided
    November 2, 2026, DP8). Its plan job signs in to AWS through OIDC as `pipeline-<env>-plan`, whose trust policy
    accepts only tokens for `…:environment:<env>-plan` from this repository (never `pull_request_target`, so
    fork pull requests can't assume it), and starts the environment's plan build in AWS CodeBuild. After the approval,
    the apply job signs in as `pipeline-<env>-apply`, which accepts only `…:environment:<env>`, and starts the apply
    build. Each role can only start its own CodeBuild project and read its builds' status, not their logs (D271,
    amended November 2, 2026, DP3): with one role, the job that runs before the approval could start an apply.
    Terraform's plan and apply run in CodeBuild, so the plan, which shows the account ID, ARNs and allowed addresses,
    stays in CloudWatch in that account and never reaches the public repository's Actions logs (D270).
  - **What the pipeline is (DP1, DP2, DP4, DP5).** A Terraform root of its own, `deploy/terraform/pipeline` (state
    `serena/<env>/pipeline.tfstate`), applied once per environment by the account's administrator with
    `./serena aws pipeline`, never by the deployer, since it makes the deployer's role. It holds the GitHub OIDC
    provider (made only where the account has none: there can be one per account; in the cspace account Ops owns it,
    outside both apps' Terraform, since December 1, 2026, decided November 30, 2026: `ucb-stage2`'s pipeline made it
    on November 5 and Ops took it out of that pipeline's state, so no app's pipeline can delete it), the two OIDC
    roles, the plan and apply CodeBuild projects, the build's role, its log group and a private, encrypted bucket for
    saved plans. The builds run on ARM Linux, with Docker, outside any VPC; each checks out the public repository at
    the commit being deployed, with no connection or token, and refuses a commit that isn't on `main`. The build's
    role (`pipeline-<env>-build`) has the stage 2 deployer policy, split into managed policies as for the rehearsal,
    plus reading the environment's settings, the plan bucket and its own logs, and an explicit deny of reading or
    setting a secret's value. None of the pipeline's roles is named `serena-…`, since the deployer policy may change
    `serena-*` roles.
  - **As built (PR 3, November 2026).** The pipeline's resources are named after the `./serena aws` environment, which
    is also its GitHub environments' name: `pipeline-<environment>-plan`, `-apply` and `-build`, the log group
    `/pipeline/<environment>` (kept a year) and the bucket `pipeline-<environment>-plans-<account>-<region>` (SSE-S3,
    TLS only, plans deleted after 7 days). Nothing in the root is named `serena-…` or tagged `project=serena`, both of
    which the deployer policy may change. The split of the deployer policy into managed policies is a module,
    `deploy/terraform/modules/deployer_policy`, which the rehearsal's deployer and the build role both use. Besides
    DP5's deny of secret values, the build role is denied changing any SSM parameter (its settings, the real-data
    confirmation below and the CloudFront public keys are an admin's) and writing the pipeline's and the rehearsal's
    Terraform state. The builds use the CodeBuild image `aws/codebuild/amazonlinux-aarch64-standard:3.0`, small, one
    build at a time per project. `./serena aws pipeline` runs as the environment's `ADMIN_PROFILE` (the account's
    administrator; it replaced `REHEARSAL_ADMIN_PROFILE`). It refuses an environment without `SETTINGS=ssm`, and
    checks GitHub's API before applying: both GitHub environments exist and take only `main`, and `<env>` has a
    required reviewer (with "prevent self-review" where there is real data, unless the environment's committed
    settings file says `ALLOW_SELF_REVIEW=true`, D308). It makes GitHub's OIDC provider only if
    its own state already holds it or the account has none. Before the root's first apply there is no state, which
    holds nothing; a state that can't be read, or providers that can't be listed, stop it before it plans anything
    (fixed November 16, 2026, before a first run in a new account; the BMU's pipeline found it). Then it offers to set the environments' `AWS_ROLE_ARN`
    secrets and `AWS_REGION` variables with `gh`. Once an environment has a pipeline, `./serena aws deploy`, `pause`
    and `resume` from a laptop are break-glass (typing "break glass"), and `status` says the pipeline deploys it.
    The roles' trust takes the start of the tokens' `sub` claim from GitHub's API when `./serena aws pipeline` runs
    (decided November 2, 2026, while proving the pipeline): the repository uses GitHub's immutable subjects,
    `repo:ets-berkeley-edu@<owner ID>/cspace-media-server@<repository ID>:environment:<name>`, which a repository
    made again under the same name wouldn't match; one without them gets `repo:<owner>/<name>:…`. A repository with
    its own claim keys isn't supported: the command stops.
  - **The builds (DP6, DP7, DP11, DP17).** Both run `deploy/aws.sh` (`pipeline-plan`, `pipeline-apply`: no prompts, the
    build's own credentials, the settings from SSM), so the pipeline and a break-glass deploy do the same steps. The
    plan build builds and pushes the images, tagged with the commit (skipped if already pushed; nothing runs them
    yet), plans the registry root and then the environment's root, writes the plans' text to its log and saves the
    plan files. The apply build applies exactly those files: the same commit, at most 24 hours old, and Terraform
    refuses one made against a state that has changed since. If the registry's plan has changes, the apply applies
    only the registry and asks for the deploy to be run again, since the root's plan was made before them. The
    buildspecs install Terraform at CI's version, checked against its SHA256; one deploy at a time per environment.
    The workflow's jobs run `deploy/pipeline/run-build.sh`, which starts the build at the run's commit, polls its
    status and reads only its exported variables: the plan's status (`changes`, `no-changes`, `registry-only` or
    `certificate-pending`), the counts for each root, any museum the plan removes (shown as a caution) and the plan's
    ID, which the apply job passes to the apply build. The apply job runs only when there is something to apply, so a
    run with no changes is the check that an environment matches `main` (D276). Images are tagged with the commit's
    first 12 characters. A museum's removal is approved with the plan, and Terraform still refuses it where
    `PROTECT_DATA` is on. The build's address isn't one the load balancer admits, so the apply build doesn't check
    `/health` as a deploy from a laptop does; its log ends with the DNS record the environment's name needs. Since no
    deploy from a laptop saves a pipeline environment's address, `./serena aws test` saves it from the Terraform state
    the pipeline applied (D225), and T91 accepts either image tag. Proven on personal-stage2, November 2, 2026
    (checklist section 56).
  - **Approval.** GitHub environments with protection rules, two per AWS environment (D272, amended November 2, 2026,
    DP9): `<env>-plan`, deployments from `main` only, no reviewer; and `<env>`, from `main` only, with required
    reviewers (Richard and one other person; for production, someone from Ops, decided November 23, 2026) and
    "prevent self-review", so whoever started the deploy can't approve
    it. QA and dev environments may allow self-review (D308, decided November 5, 2026): `ALLOW_SELF_REVIEW=true` in
    the environment's committed settings file (never its `.local.conf`, so allowing it is a reviewed change), and
    "Prevent self-review" unchecked on `<env>`. Production never allows it. The plan job's summary in Actions shows only the counts (to add, change and destroy) and a link to the build
    in the AWS console, which has no account number in it; the reviewer signs in to AWS and reads the plan there before
    approving (DP6). The roles' ARNs are environment secrets, so the account number is masked in the logs. Production
    takes only a commit already deployed to pre-production: its workflow checks GitHub's deployments first. As built
    (November 20, 2026): production (`ucb-prod`) names its pre-production environment with `PREPRODUCTION` in its
    committed settings file (`ucb-qa`, the QA environment, since December 9, 2026; `ucb-stage2` before it; never in a
    `.local.conf`, so changing it is a reviewed change), and the workflow's first job, with no GitHub environment and
    no AWS sign-in, refuses a commit with no deployment there whose latest status is success
    (`deploy/pipeline/check-preproduction.sh`). GitHub records that deployment when the pre-production run's approved apply job ends. GitHub
    makes an environment without rules the first time a job names it, so an environment's rules are set before the
    administrator applies its pipeline root, whose roles are what let a job into AWS.
  - **Settings and secrets.** An environment's non-secret settings (the museums, `ALLOWED_CIDRS`, `ETL_CIDRS`,
    `ADMIN_CIDRS`, `ALERT_EMAIL`, `WEB_COUNT` …) are in SSM Parameter Store in its account, not in the public
    repository; changing one is an admin action that the next deploy picks up (D273). At first one parameter per
    setting, under `/serena-<env>/settings/` (DP10); now one document (below): `./serena aws settings push` writes a new environment's from the `.conf`
    and `.local.conf` on the admin's computer, showing them and asking first, `settings show` lists them and marks
    those the files there disagree with, and `settings delete` removes them once the environment is destroyed.
    **SSM is the one copy** (decided November 20, 2026): Ops wants to change a setting in the AWS console without
    telling every developer, and a push from out-of-date files would undo it. So `settings push` refuses once SSM
    has the environment's settings; `./serena aws settings set SETTING [VALUE]` changes one setting in SSM and in the
    `.local.conf` here, and nothing else; `./serena aws settings pull` brings the `.local.conf` here up to date with
    SSM. `pull` and `show` run as the deployer, which only reads; `push`, `set` and `delete` as `ADMIN_PROFILE` where
    the environment has one (checklist section 68). **One document** (decided November 22, 2026, as the BMU's of
    November 21, which Ops tried on its QA and were happy with): Ops mostly edit the values and want to see them
    together, so the settings are one String parameter, `/serena-<env>/settings/all`, with one `NAME="value"` line per
    setting and comments, edited in the AWS console; SSM keeps its versions and CloudTrail who saved them, and a
    change still reaches AWS only through an approved pipeline run, whose plan is the review (why not SOPS, which Ops
    first suggested: `deploy/ssm-not-sops.md`). It is read line by line
    as data, never sourced (Ops's text would otherwise run in the pipeline's build), and a line that isn't a known
    setting's `NAME="value"`, or a value with `"`, `$`, `` ` `` or `\`, stops every command with the line's number;
    a read that AWS refuses or throttles stops the command too, never counting as "no settings". `settings push` only
    adds what SSM doesn't have; `set` rewrites one line, keeping the rest, and stops if the document's version
    changed while it worked; `REAL_DATA_ACCOUNT` stays a parameter of its own. `settings migrate` moves an
    environment from one parameter per setting (`ucb-stage2`), from SSM's values, deleting the old parameters only
    once the document reads back. The name is under `settings/*`, so no IAM policy changes (checklist section 71).
    An environment
    with `SETTINGS=ssm` (every pipeline environment says so in its `.conf`) has `./serena aws` read every setting
    from SSM but the profile, a rehearsal's administrator profile, the region and the name, in the build, a
    break-glass deploy and `status` alike; its files are then only a copy, which `settings pull` updates. Reading them needs only
    the deployer's existing SSM permissions. The values are private but not secret (addresses, the
    team's list, Ops's VPC). For an environment with real data, `./serena aws pipeline` asks the administrator to type
    the account's number and records it, and the build refuses real data without it (UC Berkeley data only in UC
    Berkeley accounts, below). It is the SSM setting `REAL_DATA_ACCOUNT`, which only `./serena aws pipeline`
    writes: `settings push` and `set` leave it alone, and the build can't change it. Secret values never pass through the pipeline: Terraform creates each secret empty, and
    an admin sets it with `./serena aws cspace-secret`, `etl-token`, `portal-key`, `staff-key` or `cdn-key`, signed in with their
    own SSO, from any machine; CloudTrail records it (D274). So in a pipeline environment two steps that make secret
    values stay with an admin (DP12): `./serena aws sim-secrets` after the first deploy with the simulator, and the
    CloudFront signing key, which `cdn-key` makes and stops; the next pipeline run trusts it, and `cdn-key` again
    finishes the rotation.
  - **The ETL's token.** Where the ETL server has an EC2 instance role, the ETL reads its museum's token from Serena's
    Secrets Manager on each run (cross-account through the secret's resource policy and the KMS key's policy,
    read-only, that one secret), so no person sees or copies it and a rotation needs no change on the ETL server; a
    token file stays the fallback (D275). The ETL's side is decided in the CSpace ETL Process project (Jira CSW-1027).
    As built (November 23, 2026), the ETL reads only a token file, so QA and production use one until the ETL can
    read with its role. Production's ETL server is in Serena's AWS account, so its role would need no cross-account
    access.
    Serena's side (decided November 2 and 3, 2026, DP15): on the shared root, the setting `ETL_READER_ROLE_ARNS`
    (SSM, like `CSPACE_TENANTS`: `"pahma=arn:aws:iam::<account>:role/<name> …"`) names each museum's ETL server's
    role, in Serena's account or another. For each museum named, its `etl-tokens` secret gets a resource policy
    allowing that role `secretsmanager:GetSecretValue` and nothing else, which Secrets Manager checks isn't public;
    and the KMS key's policy gets a statement for that museum letting the role `kms:Decrypt` only through Secrets
    Manager (`kms:ViaService`) and only for that secret (`kms:EncryptionContext:SecretARN`). Each statement is part
    of the one policy document Terraform writes, so the key's other statements stay. Another museum's token, the
    CollectionSpace accounts and every change stay out of reach. In another account the role needs its own policy
    for the same two actions too; `./serena aws status` prints the ARNs it names. The deployer may set or remove the
    resource policy of an ETL token secret only, and only one that isn't public. While a museum's ETL server reads
    with its role, `./serena aws etl-token` rotates the token without showing it (`--show` shows it, for a token
    file), so a rotation reaches the ETL with no one seeing the token; its next run's calls, `which_key` current in
    the audit log, show it did. Proven in one account on personal-stage2 with a stand-in role that has no policy
    of its own, so only the secret's and the key's policies grant the read (`docs/testing-checklist.md`, section 57);
    across accounts once Ops says where the ETL server is, on stage 2.
  - **Proving it (DP13, DP14).** GitHub runs a workflow started by hand only once it's on `main`, so the pipeline's
    pull request merges first, inert: no job can reach AWS until an administrator applies a pipeline root. It is then
    proven in a personal account on `personal-stage2` (the shared root, the rehearsal's VPC, the simulator only), with
    GitHub environments `personal-stage2-plan` and `personal-stage2` and Richard the only reviewer, self-review
    allowed: the one difference from the UC Berkeley environments. The build's role, with only the stage 2 policy,
    takes the rehearsal deployer's place. Afterwards the environment and its pipeline root are destroyed and the two
    GitHub environments deleted (`docs/testing-checklist.md`, section 56). Then stage 2.
  - **Break-glass.** If the pipeline is broken when a deploy is urgent, a named admin runs `./serena aws`, signed in
    through a separate, time-limited break-glass permission set (audited in CloudTrail) and following the recovery
    runbook (`docs/runbook.md`, Break-glass deploy); the next pipeline run confirms the environment matches `main` (D276).
  - **When.** Stage 1 (Jira CS-9523: the simulator, throwaway) is deployed with `./serena aws`, with no pipeline.
    The pipeline is built before stage 2 holds real data, and proven there, so production's first deploy isn't the
    pipeline's first run (D269, amended October 29, 2026, TQ8): `./serena aws` deploys a shared environment only while
    it uses only the simulator (stage 2's first phase, D300). With real data it refuses, unless the deploy is a
    break-glass one (D276): the person deploying types "break glass", then confirms the account is UC Berkeley's.
  - **personal-dev** and each developer's own account are unchanged: `./serena aws` from the developer's own
    machine, the simulator and the fake ETL only (D182, D193, D277). A developer may deploy their own environments in
    any AWS account they can sign in to: a UC Berkeley sandbox account for Serena development or their own (decided
    October 29, 2026, EN2).
  - **UC Berkeley data only in UC Berkeley accounts (decided October 29, 2026).** An environment with a real
    CollectionSpace, production or QA (Lyrasis's QA tenants hold a copy of production's database), copies the
    museums' files into its account, so it may run only in a UC Berkeley AWS account, never a personal one. Every
    `./serena aws deploy` of such an environment says so and waits for the person deploying to type the account's
    number; with the simulator it asks nothing.
  - **The deployer's permissions** (`deploy/iam/`). Stage 1 keeps its own policy. QA and production's allows only what
    the shared root builds: the internet-facing load balancer and its listeners, rules and target groups; ACM
    certificates; a regional web ACL and its logging; for the files, CloudFront distributions, origin access control,
    key groups, public keys, response headers policies and the path-rewrite function; and the services stage 1 uses.
    No CloudFront VPC origin, no CloudFront web ACL in us-east-1, and no VPC, subnet, route or gateway changes (D297,
    D303). Writes to security groups, the load balancer, target groups, listeners, CloudFront distributions and the
    web ACL are limited to resources tagged `project=serena` wherever AWS allows it, since production workloads share
    the account (D305). It may also read, not change, the pipeline's build logs of ucb-qa, ucb-stage2 (until it's retired) and ucb-prod, named
    one by one, so the plan can be read with the CLI as well as in the console (decided November 30, 2026). Before
    stage 2, the policy is rehearsed in a personal account: the shared root, with only the
    simulator, deployed by a role that has only that policy, in a VPC made like Operations' (`deploy/terraform/rehearsal`,
    `./serena aws rehearsal-vpc`; decided November 1, 2026).
  - **QA's name: `ucb-qa` (decided December 8, 2026).** The QA environment was first built as stage 2 (`ucb-stage2`,
    resources `serena-stage2-…`), named for the stage that built it. It takes the name of what it is, as production's
    and the BMU's do: the environment `ucb-qa`, `SERENA_ENV_NAME=qa` (resources `serena-qa-…`, state `serena/qa/`),
    the GitHub environments `ucb-qa-plan` and `ucb-qa`, the pipeline `pipeline-ucb-qa-…`, and the deployer profile
    `serena-qa-deploy`. Most of the resources can't be renamed in place, so `ucb-qa` is a new environment, deployed by
    the pipeline beside `ucb-stage2` in the same account and VPC. Nothing is copied from table to table (the deployer
    can't scan or write the tables, by design): the CollectionSpace account's and the ETL tokens' secrets are copied
    value for value, without being shown; the latest ETL list is uploaded through Manual refresh, with its delta
    threshold overridden; and recalls and changed settings, if any, are entered again. The audit log isn't carried
    over: QA doesn't need it (decided December 9, 2026), so `ucb-qa`'s starts empty. The cached files aren't copied:
    each is fetched again on its first request. Then QA's hostname is pointed at `ucb-qa`'s load balancer. The
    hostname doesn't change, so the ETL, the museums' portals and the webapps redirect need nothing. `ucb-stage2` keeps serving until that change
    has spread, and is destroyed about two weeks later. Until then both are in this repository: the deploy workflow
    offers both and `./serena aws test --synthetic` takes either. `ucb-qa` has served QA since December 9, 2026, and
    production's `PREPRODUCTION` was changed to `ucb-qa` then.
- **Protecting data (D192).** Where the data matters (QA, production), tables can't be deleted, a destroy won't
  empty the buckets, and deleted secrets and the key wait 30 days; personal-dev can be thrown away. Everywhere:
  point-in-time recovery on every table but the admin sessions, the fetch failures and the viewing record, bucket versioning, no
  lifecycle rule that deletes,
  and key rotation.
- **The simulator in AWS (D189).** An environment can run the CollectionSpace simulator instead of a real one
  (never where data matters): every museum's server is the simulator under the museum's name, and
  `./serena aws etl <museum>` runs the fake ETL once inside the VPC. The fake ETL refuses to run anywhere else. For
  the replay, its `--sizes` gives records size bands (100 KB, 1, 5, 20 or 100 MB, D283): their originals are JPEGs of
  about that size, their other derivatives about a real one's, made once per simulator start from blurred noise (about
  a photograph's pixels for its size), each record's file made different by a comment, as Serena stores by content
  hash. The simulator's task has half a vCPU and 2 GB for them.
- **Least privilege.** The app's task role can read the servability table; read and write the recall and settings
  tables (the admin app's recalls and settings are served by the app), the cache index (its `last_served` too, D142),
  the fetch failures (MON-64), refreshes, alerts,
  audit log and admin sessions; read and put objects (reading is needed for the admin app's previews) and the
  uploaded ETL lists (put by the ETL API; read by Manual refresh's dry run, which compares with the last updated
  refresh's list; fixed November 5, 2026, when the first dry run in AWS was refused); use the KMS key; read its own secrets (the CollectionSpace accounts included, for the light
  check, fetches, the recall form's lookups and thumbnails, and Media look up's read of the Media record, and the
  CloudFront signing key); and run Logs Insights queries on its own log group
  only (`logs:StartQuery`, `logs:GetQueryResults`, `logs:StopQuery`), for the Past requests page (D110), and read
  the request counts (issue #96). The worker's role can read and write
  servability (deleting rows included, for an ETL list update), refreshes and alerts, read the settings, read and
  update and delete recalls (D119), read, put and delete audit entries (the entries for ended recalls, and the daily removal,
  D98), read and write the request counts and run Logs Insights queries on the app's log group, for the daily request
  counts (issue #96), read and put the ETL lists in S3, and publish to the alert topic. Neither can delete S3
  objects or create or delete tables. With the simulator, the fake ETL's role reads its museums' ETL tokens and
  nothing else. A museum's ETL server's role, where `ETL_READER_ROLE_ARNS` names one, may read that museum's ETL token
  and nothing else, through the secret's and the key's policies (Deploys, The ETL's token).
- **Logs and metrics.** Structured JSON logs to CloudWatch (one log group each for the app and the worker, kept 30
  days and encrypted with the KMS key, D110). For now the alarms' numbers come from CloudWatch Logs metric filters on
  those lines (decided October 20, 2026, D203); embedded metrics (requests, hits, misses, unserved requests by reason,
  fetch time, upstream errors by cause, duplicate fetches, refresh outcomes) are to come in a later pull request. No passwords, tokens,
  signed URLs or personal data in logs: the PDF link suffix is removed before anything is logged, and the query
  string (where a signed link's `uid` and `sig` are) is never logged. Uvicorn's access log is off, since it would log
  the raw request; Serena logs requests itself. As a backstop, every log field and traceback is scrubbed of
  credentials, tokens, signed-URL signatures, the PDF link suffix, a signed link's `sig` and `uid`, and email
  addresses. Along the way to Serena and after it (decided October 9, 2026):
  - **Load balancer:** access logs off.
  - **WAF:** logging on, with the URI path and the query string redacted, so its logs show request volumes and
    blocked requests but no paths. Its console keeps a few hours of sampled requests unredacted, visible to anyone
    with access to it.
  - **CloudFront:** access logs off; if they are ever needed, without the query string (its `Signature`).
  - **Apache on the museums' webapps hosts,** which routes the legacy paths to Serena: outside Serena. Its access logs
    record the full request, with the email address after `linked_pdf:` and a signed link's `uid` and `sig`. The DevOps
    team is to keep them out of those logs (a sub-task of Glimmer's story).
- **Alarms (decided October 20, 2026, D202 to D204).** CloudWatch alarms email the alert topic: no healthy app task
  for 5 minutes; the worker not running for 10 minutes (no CPU figure from ECS
  for its service; the watchdog runs in the worker, so it can't report this itself); 5 or more 5xx answers from the
  app in 5 minutes; and, from metric filters on the app's `unserved` log lines, 5 or more `internal_error` in 15
  minutes, any `cspace_refused` (most often a changed service-account password), 20 or more `cspace_error` in 15
  minutes, and 20 or more `cspace_unavailable` in 15 minutes. `cspace_error` was split from `cspace_refused` on
  November 6, 2026: in QA, a reader asking for a record whose file isn't in QA's storage tripped the account's alarm,
  and raising that alarm's threshold would have delayed it for a changed password (Richard). The `cspace_error` alarm
  is production's only (D317, decided December 10, 2026; `CSPACE_ERRORS_ALARM` in `ucb-prod.conf`): QA's
  CollectionSpace (PAHMA QA) lacks most of the production files QA's readers ask for, so in QA it fired again and again
  and emailed Operations about what is expected there. QA and the personal environments keep its metric. The
  thresholds are starting values, to tune in QA. The two "down" alarms email when they fire and when they clear. The
  alarms that count requests in a window (the 5xx one and the four `unserved` ones) fire only when 2 of 3 windows in a
  row cross the threshold, and send no email when they clear (decided December 17, 2026, D335, MON-76): with one window
  and both emails, a busy quarter-hour in QA sent two emails at a time, again and again, and Operations unsubscribed.
  An alarm's email names its environment, since the alarm's name starts with `serena-<env>-`. CloudFront's own
  metrics (only in us-east-1) aren't alarmed for now. While an environment is paused, the alarms send nothing.
- **Dashboard (decided December 14, 2026, D328).** Each environment has a CloudWatch dashboard, `serena-<env>`, made
  by Terraform: the alarms' states at the top, then the app's healthy tasks, its answers (requests, 4xx, 5xx), the
  app's and the worker's CPU and memory, the app's disk, and the unserved requests whose reason points to a problem in
  Serena or CollectionSpace (the five with a metric, `cspace_error` too where it has no alarm). It sends nothing.
  `./serena aws status` prints its link.
  That last graph's title says it isn't every unserved request (those are on the Past requests page), and it draws 0
  when nothing happened, so that a quiet week isn't "No data available" (decided December 30, 2026).
  Memory, disk and `fetch_busy` were added on December 18, 2026 (D336). Memory shows the average and the highest
  figure, since a task that reaches its limit is stopped. Disk is the app tasks' own (see Local disk, then S3), not S3:
  the app logs how full it is (`disk_used_percent`) with each fetch, while the file is still on it, and with each fetch
  refused for lack of disk, and a metric filter makes the graph. With no fetches there are no points, and the worker's
  disk isn't measured. ECS Container Insights would measure both, but was set aside: about $18 a month for each
  environment, against under $1. None of the three has an alarm.
  The deployer may write only dashboards named `serena-*`.
- **Configuration.** Settings come from environment variables prefixed `SERENA_` (never a secret: those are in Secrets
  Manager). Each museum has a YAML file in `backend/serena/museums/`: its derivatives, whether it serves the original
  file, its placeholder image's Blob CSID, the sizes it watermarks, the kinds it allows signed access to (its signing keys
  and their IDs are in Secrets Manager), and the starting values of its settings (watchdog deadline, the
  ETL's poll interval and step timeout, the delta threshold and size limits), which an admin's values override.
- **Health check.** `GET /health` answers `ok` with `Cache-Control: no-store`, for the load balancer, and says
  nothing else about Serena.
- **Local development.** Docker Compose (`docker-compose.yml`, driven by `./serena`), as in the BMU: the app, the
  worker, the CollectionSpace simulator, and moto standing in for DynamoDB, S3 and Secrets Manager, the same library
  and version the tests use (decided October 10, 2026). A seed step makes each museum's bucket and the secrets in moto
  at start-up: random ETL tokens and signing keys, and the simulator's synthetic account; nothing secret is in the
  repository, and moto forgets it all when the stack stops. A fake ETL (`./serena etl <museum>`) runs a whole daily
  refresh through the ETL API, after adding the refresh's synthetic Media records to the simulator (the stand-in for
  the Solr refresh), and prints its counts; `--failed` makes the ETL list but never calls Serena (D85).
  `./serena smoke` runs a daily refresh and fetches, stores and serves one of its images; CI runs it on every code
  change. **Shared mode** (serena-fakecspace-questions F6, F7, F17; October 30, 2026): `./serena up shared` runs the
  stack without its own simulator (`docker-compose.shared.yml`): the app and the worker join the Docker network
  `fakecspace-shared` of the one simulator Serena and the BMU share, cspace-fakecspace's `compose.shared.yml`, started
  from a clone beside this one if it isn't running. Each museum's host name there is the same (`pahma.fakecspace`),
  so `SERENA_TENANTS` doesn't change. Records the BMU makes in PAHMA's store then reach Serena through "Make one from
  the simulator". Local only: each AWS environment keeps its own simulator. `./serena up` prints the clone's branch and commit, and the admin app shows them beside the environment
  (`SERENA_BUILD`), so a tester sees at once which code the stack runs. The app also writes its log lines to a file
  inside its container (`SERENA_LOG_FILE`), which the Past requests page reads in place of CloudWatch (D109). The stack talks only to the simulator: there is no local mode against a real
  CollectionSpace, which would need a museum's service-account password on a laptop; real-tenant checks happen in
  the AWS QA environment (decided October 10, 2026). The admin app runs on Vite's development server
  (http://localhost:5373/admin/), forwarding `/admin/v1` to the app. The simulator (the `fakecspace` package, shared with the BMU since October 30, 2026; pinned in
  `backend/requirements-sim.in`, one store per museum) answers the three
  Media-service calls above with synthetic files (PNG images, a PDF and an X3D model, made in code) and HTTP Basic auth
  with a synthetic account, and the recall form's two lookups: `blobs/<csid>` and the search for the Media record
  whose `blobCsid` is a given Blob CSID (D130). Tests and developers drive it through `/_fake/` routes: add, soft-delete or replace a
  record and undo either (undelete; restore the file and Blob it had before), remove its file, inject failures, switch an outage on or off (`/_fake/unreachable`: every call answers 503,
  the records kept), and list the calls it received. An unknown CSID gets a 404 that says why (a Blob CSID given for a
  Media record's is named as one). Each record has a synthetic identification number (`2026.1.<n>` unless given). It also answers `accounts/0/accountroles`
  for three synthetic admin accounts (`admin`, with the role in every museum; `pahma-admin`, in PAHMA only;
  `viewer`, in none; each password is its username), telling museums apart by host name (`pahma.fakecspace`, as each
  museum has its own CollectionSpace).

## Migration

1. Build Serena and deploy it beside the legacy imageserver.
2. Get the ETL change (CSW-1027) in for every museum, calling Serena's ETL API.
3. Route PAHMA's `imageserver` paths to Serena first, and compare with the legacy imageserver (decided October 24,
   2026, D255): PAHMA's QA records are the only ones Serena will have been tested against before production, and
   going back is one Apache change. The order of the other museums is decided later.
4. Move the other museums one at a time. Cinefiles moves once Glimmer signs its PDF links in production (see
   Restricted files) and its staff have confirmed the rest of F8; the Botanical Garden once its
   watermarked copies are deployed and it has approved samples of them (MON-52).
   The steps for each museum, in QA and then production, are in `deploy/README.md`, Adding a museum.
5. Move the staff address, one museum at a time, once internal images are built (D342).
6. Decommission the legacy imageserver and remove it from cspace-webapps-common.

## How we got here

The design went through several versions in Google Drive before this file:

1. **A caching proxy keyed by Blob CSID (July 2026).** CloudFront, Flask on Fargate, S3 as a permanent store,
   DynamoDB checked on every request, a daily Servability Sync, and CollectionSpace Listeners for recalls.
2. **The same, keyed by Media CSID (August 3, 2026).** One DynamoDB record per Media CSID and three required
   Listeners. It changed the portals' URLs to Media CSIDs.
3. **Copy Lyrasis's bucket (September 2026).** Sync Lyrasis's S3 bucket into ours with AWS DataSync, to avoid the
   CollectionSpace API.
4. **Serve from Lyrasis's buckets through CloudFront (October 1, 2026).** Signed URLs straight to the museums'
   Lyrasis-hosted buckets.
5. **Our own buckets, filled from the API (October 8, 2026).** After an update from Lyrasis, Serena won't sync with
   or serve from Lyrasis's buckets. Instead it fetches each image from CollectionSpace's API the first time it's
   asked for, and keeps it in its own empty-at-start buckets. Listeners became optional. By then the design had also
   gone back to the legacy Blob CSID URLs, because changing Glimmer wasn't acceptable, with the ETL's public core, the
   same source Glimmer uses, as the list of what may be served.
6. **The implementation decisions (October 9, 2026).** FastAPI instead of Flask. Every call to CollectionSpace goes
   through the Media service, and the cache-miss check became a light check that never compares Blob CSIDs. The ETL
   and Serena coordinate through Serena's ETL API, replacing the scheduled Sync. Serena serves 3D files and public
   PDFs as well as images, by kind. The admin web app is required from the start. The public core and its clients
   (Glimmer among them) are kept apart.
7. **The daily refresh (October 11 and 12, 2026).** The ETL list is made from the live public core after the
   Solr refresh, with Media CSIDs from a new `blobmedia_ss` field. Serena's part comes after the Solr refresh and never
   stops or undoes it; an admin repairs Serena when it fails. The Solr refresh status report and "Record the Solr
   refresh" went away, and an override checks the failed refresh's own ETL list again. The agreed terms
   (refresh, refresh date, ETL list check, ETL list update) replaced run, night, preflight and apply.
8. **The split front door (October 23 to 28, 2026).** Operations saw no need for CloudFront in front of the app in QA
   and production. The app moved behind a public load balancer with a campus domain, and the files stayed on
   CloudFront (D289 to D300). Dropping CloudFront for the files too, with S3 presigned URLs, was reviewed and not
   adopted (D301). Terraform became two roots, personal and shared (D302 to D307).

## Open questions and findings

The F numbers follow the team's list of follow-ups.

- **F2. Recovery runbook.** Drafted in `docs/runbook.md` (November 1, 2026; brought up to date with the deploy
  pipeline, settings in SSM and the ETL's token read on November 3, 2026; the ETL's token file and who is told on
  November 23, 2026): what an admin does for each alert, each alarm, a failed refresh, a missing or refused ETL token,
  a failed deploy and the break-glass deploy. Still open: its review with the DevOps team and Operations (F7), and
  links to it from the admin app's alerts.
- **F3. "Fetch again now".** Whether the admin app could pick up a Media record's current image at once, and whether
  the rules deciding what is restricted could live in one place shared by Serena and the ETL. Possibly a dead end.
- **CSID forms** (found December 21, 2026, from CollectionSpace's source and technical documents). A CSID is the
  name of its Nuxeo document, and CollectionSpace makes it in one of two forms:
  1. **23 characters, `xxxxxxxx-xxxx-xxxx-xxxx`** (lowercase hexadecimal, groups of 8, 4, 4 and 4): every record and
     Blob created through the services API. `NuxeoRepositoryClientImpl.create` names the document
     `IdUtils.generateId(UUID.randomUUID().toString(), "-", true, 24)`, and Nuxeo's `generateId` keeps whole groups
     while they fit in 24 characters, so the last group of 12 is dropped. PAHMA's placeholder image
     (`59a733dd-d641-4e1a-8552`) and every real CSID in this repository's documents have this form.
  2. **36 characters, a version 4 UUID, `xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`**: a record loaded through the Import
     service without a CSID of its own, which names it `UUID.randomUUID().toString()`.

  CollectionSpace's technical documents say the same: the page "CollectionSpace ID (CSID)" names these two formats,
  and "Import Service RESTful API" says a CSID given in an import "must be a Type 4 UUID". The Import service doesn't
  check that in code, so only a malformed import could make any other. The decision of October 9, 2026 (a CSID is 1
  to 64 letters, digits and hyphens, under URLs) was made for CSIDs that "aren't UUIDs, such as PAHMA's placeholder
  image", which is the first form. Decided December 21, 2026 (Richard; MON-116, to build before recalling by
  identification number): a CSID is one of the two forms, lowercase hexadecimal only, without requiring the version 4
  digits (an import's own example CSID doesn't have them). Uppercase isn't accepted: CollectionSpace makes only
  lowercase, and a name with uppercase is a different document. It keeps more malformed paths out, and it lets the
  recall form tell an identification number from a CSID. It applies everywhere the rule is used (the ETL list check,
  paths, Media look up, settings and museum configuration). Checked in PAHMA's production ETL list (December 21, 2026: all 975,064
  Blob CSIDs have the 23-character form; of its 975,063 Media CSIDs, 535,905 have the 23-character form and 439,158
  the 36-character one, so PAHMA's imports used the second; none has another form or uppercase, and all have version
  4's digits). The other four museums' lists weren't checked: only PAHMA is on Serena, and Richard is confident they
  use the same two forms; before a museum moves to Serena, its first ETL list check would fail on any other form, naming the
  line ("isn't a CSID"), so it would be found before anything is served.
- **Recalling by identification number** (Richard, December 21, 2026; mockup version 77; see Recalls, Recalling by
  identification number). Decided December 21, 2026, as proposed, and built in MON-118: the search by `identificationNumber`, beside the
  recall form's search by `blobCsid` (it only finds which records the admin means; what is served still comes from the
  ETL list); with CollectionSpace unreachable when confirming, the preview's records are recalled by Media CSID; a
  change in CollectionSpace since the preview stops the whole recall; 100 numbers in one recall to start, 50 records
  for one number; each record's title in the boxes; the note after a recall naming records recalled meanwhile. Timed in
  PAHMA QA, the limit of 100 stays. Later, perhaps: identification numbers in the ETL list, so a number could be found without CollectionSpace (but
     only among published records, which could hide that a number is shared); and Media look up by number.

  PAHMA QA's numbers, sampled December 21, 2026 (1,893 of its 1,133,493 Media records not deleted, from 10 pages of 200
  spread across the list; read only): all but one have a number. 60% are digits, hyphen, digits (`1-55479`), 32% digits
  only, 4% letters and digits with hyphens (`MH-CSC-380-2026-1218-0001`); the rest have `.`, `_`, spaces or
  parentheses. One real number has a comma (`4-8454, 4-9029`); the spaces are nearly all in test records. None has a
  quote, a backslash, a non-ASCII character or spaces at its ends; the longest is 69 characters (the limit is 100). A
  quarter of the records read shared their number with another in the sample (166 numbers, 458 records), and one
  number appeared 48 times in one page of 200. The mockup's sample numbers have these shapes, made up.

  Every PAHMA QA number counted, December 21, 2026 (Richard, one read-only SQL query on PAHMA QA's database, which
  gave the same 1,133,493 Media records not deleted as the API; a one-time count for this decision, not something
  Serena does): 807,765 numbers on 1,130,205 records (3,288 have none). 688,190 numbers have one record; 119,575 are
  shared, by 442,015 records (39%): 104,539 numbers have 2 to 5 records, 13,799 have 6 to 20, 938 have 21 to 50, 214
  have 51 to 100, 85 have 101 to 500, and none more than 500. So the limit of 50 refuses 299 numbers (0.04% of
  numbers, but 28,048 records, 2.5%), and the most any number has is 410 (`2-12921`; then `2-7263`, 383, and many
  `9-29xx` and `9-30xx` numbers, 165 to 368 each). So 50 was kept (decided December 21, 2026): the 299 are refused with
  their count and a suggestion to give Media CSIDs found in CollectionSpace.

  Already seen in PAHMA QA (December 21, 2026): each list item carries the CSID, identification number, Blob CSID,
  workflow state and title; `wf_deleted=false` leaves soft-deleted records out (its total, 1,133,493, is the same as
  the database's count of records not deleted). Checked in PAHMA QA (December 21, 2026, a read-only script of 21
  searches, each asking for at most 51 records): the search matches the whole number exactly. A prefix (`2-1292`), a
  `%`, a space before or after, part of a number with a comma (`4-8454` of `4-8454, 4-9029`) and a lowercase
  `mh-csc-…` for a number stored in capitals all found nothing, so Serena trims what's typed and leaves the case as
  typed. `totalItems` is the full count when the page is smaller (56 and 410 for two numbers), which is all the
  more-than-50 message needs. A double quotation mark or a backslash makes the search fail or changes what it looks
  for, so both are refused (above); an apostrophe is harmless. One search took about a third of a second (see Limits
  and load).
- **F6. API documentation.** Whether the admin API is documented the same way as the ETL API.
- **F7. Review with DevOps.** Failed refreshes, the ETL list rules and the refresh rules, to be documented and reviewed by the
  DevOps team.
- **Both or neither (after version 1; D77).** The goal: the public core and Serena change together or not at all, so
  the public core's other clients see no change unless Serena can be updated too. Version 1 accepts a difference of up
  to a day on a failed refresh (see The daily sequence). The approach for later: the ETL loads a staging core, makes
  the ETL list from it, and Serena checks it; only then does the ETL swap the staging core for the public one
  (Solr's core SWAP) and Serena do its ETL list update. What `cspace-solr-ucb` shows today (commit 610e50c): Solr
  8, standalone, on the ETL server (localhost:8983); each public core loaded in place (delete, commit, then the day's
  CSV posted), with a fallback that posts the previous day's CSV again; cron runs `one_job.sh` at 03:01; Cinefiles is
  loaded from two files. So the ETL would need a staging core per museum and a swap step.
- **F8. Cinefiles PDFs.** Settled October 9, 2026: restricted PDFs are served only with a link Glimmer signs (see
  Restricted files), and restricted documents' page images stay public. Still to confirm with Cinefiles staff: that code
  4 alone means public; what PFA Staff Only and In House Only should mean (served to signed-in readers like the other
  restricted codes, or never), and if they differ, whether the ETL list should carry the access code itself;
  whether records of who read which PDF are wanted (Serena would record `uid`); whether the email address can come out
  of Glimmer's PDF links; whether documents with several PDFs should show them all; whether the unavailable image is
  acceptable where a portal embeds a restricted PDF whose link has expired; whether documents with neither an access
  code override nor a Source should be public, as they are today. And with Lyrasis: whether their denorm job runs the
  repository's `doclist_view.sql` unchanged, when it runs relative to the ETL, and who is told when it fails.
- **Video.** Whether Serena serves video files, as kind video; to be settled from the access logs and whether
  clients other than Glimmer request them. The ETL list lists them either way, and they get `kind_not_served`. The
  logs (November 3, 2026; `docs/access-log-analysis.md`) bound audio and video together: whole files only, no range
  requests, and at most 0.28% of requests (the `/content` requests, mostly PAHMA's, none over 92 MB); splitting
  those by kind needs a real ETL list. Audio was settled December 7, 2026: served, as its original file (see Kinds,
  Audio). Video would bring larger files and players that depend on Range requests, so its signed URLs' life would
  need the same look. Found December 8, 2026: PAHMA's portal plays video (and audio) through its own
  `/cspace-services/…` path, not the imageserver (see Kinds, Audio), and that path answers Range requests: a film there
  of 51 minutes and 191 MB can be played from any point. So none of Glimmer's video playback reaches the imageserver
  today, and serving video matters only for a client that links to the imageserver URLs (Glimmer, if it moves to
  them). Before serving it: the signed URL's life (15 to 30 minutes, shorter than such a film, so a seek after it
  expires gets CloudFront's `403`), the wait on a miss (the `302` comes only once the whole file is stored; see Image
  fetch), and a size limit for video.
- **URL forms in use.** Confirm from the access logs which URL shapes and derivative names are requested, and which
  clients use the legacy imageserver. This sets each museum's exact list of sizes. The logs (November 3, 2026;
  `docs/access-log-analysis.md`): Small and FullHD are unused at every museum, and UCJEPS and the Botanical Garden
  never request the file itself; other spellings of the names got no file from the legacy imageserver either, so
  exact matching stays; UCJEPS' images are embedded in other sites (the Symbiota portals, Calflora). Whether to
  trim the lists is for the museums.
- **Size limits.** Confirm with the museums and the DevOps team the size limits for production (starting values in
  Kinds). The logs (November 3, 2026; `docs/access-log-analysis.md`): one Cinefiles PDF is 234 MB, so
  Cinefiles' PDF limit is 250 MB (MON-136); images reach 161 MB, under their 500 MB limit; nothing comes near the 3D
  limit.
- **Image validation.** Which further checks to run on a fetched file (dimensions, a refusal size for very large
  originals).
- **Sensitive derivatives.** Check that the ETL treats every derivative of a sensitive image as sensitive, and that
  catalog cards (`card_ss`) are handled as each museum expects.
- **Internal images for staff** (D342 to D345). Before it's turned on at any museum: who is in `VIEWING_RECORD_READERS`;
  telling the museum's staff about the viewing record; and adding `ViewingRecordLock` to the pipeline's build role (the
  account's administrator) and the deployer's (Operations), without which a deploy that names a portal fails
  (`deploy/iam/README.md`). How fast the search by Blob CSID is in production.
- **Unavailable images.** One per museum, or different ones for "recalled" and "not found"?
- **Tighter signed URLs.** Single-use URLs were assessed and not adopted (October 20, 2026; see Signed URLs).
  Whether to shorten a signed URL's life (15 to 30 minutes today) and whether to tie it to the requester's IP
  address: to decide, weighing viewers whose address changes and the browser reuse that the 15-minute windows allow.
- **How far a failed update got.** Serena records an update's counts only when it succeeds. Recording its progress as
  it goes ("deleted 120 of 120, written 9,000 of 27,341") would let a refresh's page and the ETL's report say how
  much of the new ETL list is served after an `update_failed` (October 28, 2026).
- **The ETL confirming what Serena applied.** Serena's final answer could echo the SHA-256 and rows of the ETL list it
  applied, for the ETL job to compare with what it sent, catching a wrong-file or partial-apply bug a bare `updated`
  would hide; the job would report a mismatch, never fail or undo the Solr refresh (D71). To agree with the ETL team.
  An end-to-end check (a few public and restricted files fetched after each update) is better as Serena's own
  monitoring than the ETL's (October 28, 2026).
- **How the ETL job tells admins.** The daily sequence says the job "reports the outcome", but not where. Proposed:
  the job's own log and email for everything, with Serena's alert address copied (it works when Serena is
  down), and an ETL API call that raises an alert in Serena for what only the ETL can see (a mismatch above). To
  agree with the ETL team (October 28, 2026).
- **ETL-side names.** With "ETL list" and "ETL list script" in the admin app and this document (the script's name
  decided October 28, 2026, Richard), proposed for the ETL team, on their timeline: the same name for the script in
  the ETL's own repository, and the file as `etl-list.<tenant>.<YYYY-MM-DD>.tsv`.
  The file's name is part of the ETL API (Serena returns it when a refresh starts), so Serena would accept both for a
  while; the stored audit action `etl_servable_list_upload` would be read under both names, old entries keeping theirs
  (October 28, 2026).
- **The Media record behind a Blob.** Confirm against a real museum's CollectionSpace how the recall form finds the
  Media record whose `blobCsid` is a given Blob CSID (a search on the Media service), and whether CollectionSpace makes
  a thumbnail for a PDF.
- **Past requests page queries in AWS.** The Logs Insights query text is tested only as text: run the eight queries
  and the daily counts' four against the QA environment's log group before production, to confirm the JSON fields
  (`message`, `logger`, `size`, `museum`, `referrer`, `client`, `route`), `datefloor`, `ispresent` and `isblank`
  behave as expected (MON-73 added the last two; testing checklist sections 91 and 92).
- **The ETL's schedule.** Since CSW-1029 (October 2026) the ETL job starts at 21:01 server time, not 03:01. In QA,
  PAHMA's ETL list for 2026-11-09 arrived at 22:02 Pacific, which fits a Pacific clock. To confirm with the ETL
  team for production: the server's clock, and whether a later museum's refresh can start after midnight Pacific,
  which gives it the next refresh date and the ETL list's name. The watchdog's deadline no longer depends on the
  refresh date: a refresh is due by the first deadline after it starts (decided November 10, 2026, see Watchdog and
  alerts).
- **Deploy pipeline prerequisites (D268 to D277).** From Ops: the break-glass permission set (D276); a read-only
  permission set with which the second reviewer reads the plan's build log (DP6); and who from Ops is production's
  second reviewer (D272).
- **Audit retention policy (D99).** Before production, ask the campus information security office (and records
  management, if needed) whether 90 days is long enough for an admin audit log; if not, raise the default and the
  lowest choice to match.

Settled since October 8 and recorded above: the placeholder image (from a Media record, a Blob or an upload, chosen in the admin app), 3D files (served),
audio files (served, December 7, 2026),
the delta threshold (5%, counting changed rows), admin sign-in (CollectionSpace account and role), restricted
Cinefiles PDFs (signed links), admin actions on refreshes (F5), images beyond the public core (for signed-in staff,
December 25, 2026, D342) and the fetch rate agreed with Lyrasis (December 25, 2026, D344).

## Testing

Unit and integration tests run in CI against the CollectionSpace simulator and local stand-ins for AWS; the admin app
has its own unit tests and Selenium tests. Checks that need a real CollectionSpace tenant or AWS are in
`docs/testing-checklist.md`. `docs/testing.md` describes every testing scheme, from CI to a museum's cutover: what each
sets up, its steps in order, and what it proves.

The split (QA and production) is tested as follows (decided October 28, 2026):

- **The AWS tests** (`serenade/aws`) take a file URL (the CloudFront address) beside the app URL, so the tests of the
  302 and the unavailable image work whether the files are on the app's host or not; new read-only tests check the
  address rules (T106 to T108: HTTPS on the campus name and nothing on port 80; `/etl/` refused with a 403 from an
  address the load balancer admits but `ETL_CIDRS` doesn't list; no connection at all from an address it doesn't
  admit, or, with `OPEN_IMAGES`, `/health` answering and `/etl/` and `/admin` refused with a 403, D311). Tests that change data run only against a simulator museum (D299). The address-rule tests run from the
  developer's computer and check only what its address allows: on campus or the VPN, T106 and T107; once off both,
  T108 (decided October 29, 2026); the checks from the Apache hosts are in the stage 2 checklist section.
- **End to end in stage 2 itself:** deployed from the shared root with only the simulator museum until every AWS test
  passes, then given PAHMA's QA records; later changes to the load balancer, WAF or files distribution are tested on
  its simulator museum (D300). A stage 2 section of the testing checklist covers what the tests can't check from one
  place: access from the Apache hosts, campus, the VPN and off campus; WAF limiting per visitor, not per Apache host;
  a slow first fetch answered rather than cut off.
