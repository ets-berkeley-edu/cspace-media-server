#!/usr/bin/env bash
# ./serena aws — deploy Serena to AWS and look after it (D181-D194). Run through ./serena (./serena aws help).
#
#   ./serena aws deploy        build the images, push them, then show Terraform's plan and apply it; prints the address
#   ./serena aws plan          show what a deploy of the running image would change, without changing anything
#   ./serena aws status        the services' tasks, the image they run, the allowed addresses, the museums and secrets
#   ./serena aws url           the address
#   ./serena aws logs web|worker|devtools   follow a service's logs (the last 30 minutes first)
#   ./serena aws pause         stop every service to save money (the data stays); ./serena aws resume starts them
#   ./serena aws allow-my-ip   add this computer's current address to the allowlist
#   ./serena aws etl MUSEUM [--rows N | --sizes BAND:COUNT,...] [--failed] [--json]   with the simulator: a whole daily refresh by the fake
#                              ETL, run once inside the environment; prints the refresh's result and sample image
#                              addresses (--json: only its summary, as JSON, for ./serena aws test)
#   ./serena aws list MUSEUM [--limit N] [--kind KIND]   what Serena may serve for a museum (its servability table),
#                              each with its address: the first 25, or N (0 for all)
#   ./serena aws test [--museum MUSEUM] [pytest options]   the AWS tests (serenade/aws/) against this running
#                              environment, for one museum (PAHMA, or the first where PAHMA isn't served): what
#                              Serena serves through CloudFront, the admin app, a recall that's cancelled, the logs
#                              (D222-D231); only the tests that look against a real CollectionSpace
#   ./serena aws test --synthetic [pytest options]   QA only (ucb-qa; ucb-stage2 until it's retired): checklist
#                              section 63 on PAHMA QA's synthetic records (serenade/qa/), which changes them,
#                              two settings and a recall;
#                              with --check-records, only a report on those records' state (reads only, no tests)
#   ./serena aws replay --log MONTH.tsv.gz (--busiest hour|minute | --from TIME [--minutes N]) [--speed X]
#                              [--concurrency N] [--follow N] [--dry-run]   with the simulator only: replay a slice of
#                              the cleaned access logs (serenade/load/replay.py, D278-D288), then the web and worker
#                              services' CPU and memory from CloudWatch for the run. --dry-run prints the slice and
#                              the ./serena aws etl --sizes command to run first, sending nothing
#   ./serena aws replay --events EVENTS.json --cached CACHED.tsv (--busiest hour | --from TIME [--minutes N])
#                              [--speed X] [--concurrency N] [--follow N] [--dry-run]   ucb-qa only: replay another
#                              Serena's requests, for the files fill-cache put in QA (D338)
#   ./serena aws fill-cache MUSEUM --list FILE --source URL [--limit N] [--per-second N]   ucb-qa only: fill QA's cache
#                              with files another Serena has already served (serenade/load/cache_fill.py, D337), as
#                              one task in QA; asks first. Run again, it carries on where it stopped
#   ./serena aws cspace-secret MUSEUM   set a museum's read-only CollectionSpace account (asks; nothing is shown or saved)
#   ./serena aws etl-token MUSEUM [--show]   make a museum's new ETL token (the old one keeps working until the
#                              next); shows it once, for the ETL's token file. Where the museum's ETL server reads it
#                              with its own role (ETL_READER_ROLE_ARNS), it isn't shown unless --show
#   ./serena aws portal-key MUSEUM      make a new signing key for a museum's signed links (the old one keeps working
#                              until the next); shows it once, for the portal
#   ./serena aws staff-key MUSEUM PORTAL   make a new key for a portal (one in STAFF_PORTALS) to sign staff links with
#                              (the old one keeps working until the next); shows it once, for the portal. A portal's
#                              first key turns internal images on for its signed-in staff, so it asks first
#   ./serena aws staff-link PATH   with the simulator only: a staff link to PATH (/<museum>/staffimages/blobs/...),
#                              good for a minute, to try internal images by hand
#   ./serena aws viewing-record MUSEUM --blob CSID [--people FILE] | --person | --code CODE   [--profile NAME]
#                              who was sent an internal image, or which ones a person was sent, in the last 90 days
#                              (MON-129). Only for the people in VIEWING_RECORD_READERS, as themselves (--profile)
#   ./serena aws cdn-key       make a new CloudFront signing key for the museums' files (the first deploy makes the
#                              first one); the old one stays trusted until the next. Nothing is shown
#   ./serena aws confirm-alerts   confirm the alert email's subscription (paste the link from AWS's email; don't click
#                              it), so that unsubscribing needs an AWS sign-in
#   ./serena aws destroy       delete everything in AWS for this environment, data included (asks first)
#   ./serena aws init          point Terraform at this environment's state, to run terraform commands yourself
#   ./serena aws rehearsal-vpc [destroy]   for a stage 2 rehearsal in your own account (REHEARSAL=true): make (or,
#                              once the environment is destroyed, delete) what Ops provides for stage 2, a VPC and a
#                              deployer role with only the stage 2 policy, as ADMIN_PROFILE
#   ./serena aws settings push|set|pull|show|migrate|delete   for an environment with SETTINGS=ssm (D273), where one
#                              SSM parameter, the settings document /serena-<name>/settings/all, holds the settings
#                              (Ops may edit it in the AWS console) and the files are only this computer's copy: push
#                              adds the settings SSM doesn't have yet from the files; set KEY [VALUE] changes one (no
#                              VALUE removes it) in SSM and in the files here; pull brings the files here up to date;
#                              show lists them; migrate moves an environment from one parameter per setting into the
#                              document; delete removes them once the environment is destroyed. push, set, migrate
#                              and delete run as ADMIN_PROFILE where the environment has one; pull and show as the
#                              deployer
#   ./serena aws pipeline [destroy]   as the account's administrator (ADMIN_PROFILE): make (or delete) the environment's
#                              deploy pipeline (deploy/terraform/pipeline, DP1): GitHub's OIDC provider if the account
#                              has none, the roles the deploy workflow assumes, the CodeBuild projects and their role
#   ./serena aws sim-secrets   with the simulator, in a pipeline environment: set the secrets a deploy from here sets
#                              itself (the simulator's account, random ETL tokens and portal keys; DP12)
#   ./serena aws pipeline-plan | pipeline-apply   only in the pipeline's builds (deploy/pipeline/): no questions, the
#                              build's own role, the settings from SSM (DP11)
#
# Which environment: --env NAME or SERENA_AWS_ENV (default personal-dev). Its settings are in
# deploy/environments/NAME.conf; NAME.local.conf (not committed) holds the account number and allowed addresses.
# With SETTINGS=ssm (D273, DP10), every setting but AWS_PROFILE, AWS_REGION, SERENA_ENV_NAME and
# ADMIN_PROFILE is read from SSM Parameter Store in the account instead (the settings document,
# /serena-<name>/settings/all), their one copy: anyone with access may change one there (Ops too, in the AWS console),
# so nobody has to tell anyone. ./serena aws settings push puts a new environment's there from the files (only
# adding); then settings set changes one, and settings pull brings the files here up to date.
# TERRAFORM_ROOT says which Terraform builds it (D302): personal (the default: personal environments and stage 1,
# CloudFront in front of everything) or shared (QA and production, the split). A shared environment also needs
# VPC_ID, APP_SUBNET_IDS, LB_SUBNET_IDS, DOMAIN_NAME, ETL_CIDRS, ADMIN_CIDRS and APACHE_CIDRS, and is deployed here
# only while it uses only the simulator; otherwise by the pipeline, or as a break-glass deploy (D276, TQ8). Once an
# environment has a pipeline (./serena aws pipeline), a deploy, pause or resume from here is a break-glass one too.
# CSPACE_TENANTS lists the museums the environment serves, each with its CollectionSpace server
# ("pahma=https://... cinefiles=https://..."). On the shared root, ETL_READER_ROLE_ARNS names the IAM role with which a
# museum's ETL server reads its token itself, in this account or another ("pahma=arn:aws:iam::...:role/... ..."; D275,
# DP15): the deploy lets that role read that museum's token secret, and nothing else.
# STAFF_PORTALS names the portals that may ask for a museum's internal images for signed-in staff, and so may have a
# staff key ("pahma=webapps", or "pahma=webapps,other cinefiles=webapps"; MON-129). Empty: none.
# VIEWING_RECORD_READERS names the people who may read the viewing record, who was sent which internal image (MON-129):
# each one's Arn from aws sts get-caller-identity, separated by spaces. Never committed. Empty: nobody.
# With SIMULATED_CSPACE=true the environment runs the simulated CollectionSpace instead, for the museums in
# SIMULATED_MUSEUMS, and ./serena aws etl runs the fake ETL; deploy then sets every secret itself (the simulator's
# account, random ETL tokens and portal keys). Never with data that matters.
# Sign in first with aws sso login: for a profile that takes a role from another (source_profile, as in UC Berkeley's
# account), through that profile's SSO session (sign_in_hint names it). Nothing here handles a password, token or key
# except cspace-secret, etl-token, portal-key, staff-key and cdn-key, which pass them straight to AWS Secrets Manager.
# ALERT_EMAIL (in NAME.local.conf, never committed) is where alerts and alarms are emailed (D201).
# Terraform (deploy/terraform) creates everything; its state is in an S3 bucket in the same account, which the first
# deploy creates. SERENA_AWS_YES=1 skips Terraform's "yes" prompt. Works with the macOS bash (3.2) and needs python3.
# A deployed museum's CollectionSpace server never changes (check_museums). Deploying one with a real CollectionSpace
# asks the person deploying to confirm the account is UC Berkeley's (acknowledge_real_data). Modeled on the BMU's
# deploy/aws.sh.
set -euo pipefail
cd "$(dirname "$0")/.."

ENV_DIR=deploy/environments
TF_DIR=deploy/terraform

die() { echo "$*" >&2; exit 1; }

# ---- arguments ---------------------------------------------------------------------------------------------------
ENV="${SERENA_AWS_ENV:-personal-dev}"
ARGS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --env) [ $# -ge 2 ] || die "--env needs a name"; ENV="$2"; shift 2 ;;
    --env=*) ENV="${1#--env=}"; shift ;;
    *) ARGS+=("$1"); shift ;;
  esac
done
set -- ${ARGS[@]+"${ARGS[@]}"}
CMD="${1:-help}"; shift || true

# ---- settings -----------------------------------------------------------------------------------------------------
load_env() {
  CONF="$ENV_DIR/$ENV.conf"
  LOCAL="$ENV_DIR/$ENV.local.conf"
  URL_FILE="$ENV_DIR/$ENV.url"
  [ -f "$CONF" ] || die "No settings for environment '$ENV' ($CONF). Environments: $(ls "$ENV_DIR" | sed -n 's/\.conf$//p' | grep -v '\.local$' | tr '\n' ' ')"
  ACCOUNT_ID="" ALLOWED_CIDRS="" ETL_CIDRS="" ADMIN_CIDRS="" SIMULATED_CSPACE="" SIMULATED_MUSEUMS="" ENV_LABEL=""
  CSPACE_TENANTS="" OPEN_IMAGES="" WAF="" PROTECT_DATA="" WEB_COUNT="" ALERT_EMAIL=""
  TERRAFORM_ROOT="" APACHE_CIDRS="" VPC_ID="" APP_SUBNET_IDS="" LB_SUBNET_IDS="" CREATE_GATEWAY_ENDPOINTS="" DOMAIN_NAME=""
  CERTIFICATE_ARN="" REHEARSAL="" ADMIN_PROFILE="" SETTINGS="" REAL_DATA_ACCOUNT="" ETL_READER_ROLE_ARNS="" ALLOW_SELF_REVIEW=""
  PREPRODUCTION="" WAF_ALLOW_IP_SETS="" WAF_HOST_SUFFIX="" CSPACE_ERRORS_ALARM="" STAFF_PORTALS=""
  VIEWING_RECORD_READERS=""
  # shellcheck disable=SC1090
  . "$CONF"
  # shellcheck disable=SC1090
  [ -f "$LOCAL" ] && . "$LOCAL"
  # D308: only the committed settings file may allow self-review, so allowing it is a reviewed change. The same for
  # PREPRODUCTION, which the deploy workflow reads from the committed file, for the WAF's rules from Ops (D316), and
  # for CSPACE_ERRORS_ALARM, production's only (D317).
  local only_committed
  for only_committed in ALLOW_SELF_REVIEW PREPRODUCTION WAF_ALLOW_IP_SETS WAF_HOST_SUFFIX CSPACE_ERRORS_ALARM; do
    if [ -f "$LOCAL" ] && grep -q "^[[:space:]]*$only_committed=" "$LOCAL"; then
      die "$only_committed goes only in $CONF, the committed file: remove it from $LOCAL."
    fi
  done
  case "${ALLOW_SELF_REVIEW:=false}" in true|false) ;; *) die "ALLOW_SELF_REVIEW must be true or false ($CONF)." ;; esac
  case "${CSPACE_ERRORS_ALARM:=false}" in true|false) ;; *) die "CSPACE_ERRORS_ALARM must be true or false ($CONF)." ;; esac
  local ip_sets_re='^([A-Za-z0-9_-]+(, *[A-Za-z0-9_-]+)*)?$' host_re='^(([a-z0-9-]+\.)*[a-z0-9-]+)?$'
  [[ "$WAF_ALLOW_IP_SETS" =~ $ip_sets_re ]] ||
    die "WAF_ALLOW_IP_SETS in $CONF must be WAF IP set names separated by commas."
  [[ "$WAF_HOST_SUFFIX" =~ $host_re ]] ||
    die "WAF_HOST_SUFFIX in $CONF must be a domain name, such as berkeley.edu."
  if [ -n "$PREPRODUCTION" ]; then
    [ "$PREPRODUCTION" != "$ENV" ] && [ -f "$ENV_DIR/$PREPRODUCTION.conf" ] ||
      die "PREPRODUCTION in $CONF must name another environment in $ENV_DIR, not '$PREPRODUCTION'."
  fi
  : "${AWS_PROFILE:?set AWS_PROFILE in $CONF}" "${AWS_REGION:?set AWS_REGION in $CONF}" "${SERENA_ENV_NAME:?set SERENA_ENV_NAME in $CONF}"
  [ -z "${REHEARSAL_ADMIN_PROFILE:-}" ] || die "REHEARSAL_ADMIN_PROFILE is now ADMIN_PROFILE: rename it in $CONF or $LOCAL."
  NAME="serena-$SERENA_ENV_NAME"   # the cluster's name and the prefix of every resource
  # The settings, a rehearsal's VPC and the pipeline are the account administrator's to make (they come before the
  # deployer role exists, or make it).
  DEPLOYER_PROFILE="$AWS_PROFILE"
  # settings pull and show only read, which the deployer may.
  case "$CMD:${SETTINGS_SUB:-}" in settings:pull|settings:show) ;;
    settings:*|rehearsal-vpc:*|pipeline:*) [ -z "$ADMIN_PROFILE" ] || AWS_PROFILE="$ADMIN_PROFILE" ;; esac
  # The pipeline's builds (DP11) sign in as the build's own role, and always read the settings from SSM.
  IN_BUILD=false
  case "$CMD" in pipeline-plan|pipeline-apply)
    [ -n "${CODEBUILD_BUILD_ID:-}" ] || die "./serena aws $CMD runs only in the pipeline's builds (deploy/pipeline/)."
    IN_BUILD=true SETTINGS=ssm; unset AWS_PROFILE ;;
  esac
  case "${SETTINGS:=files}" in files|ssm) ;; *) die "SETTINGS must be files or ssm ($CONF, $LOCAL)." ;; esac
  [ "$SETTINGS" = files ] || [ "$CMD" = settings ] || from_ssm   # settings compares the files with SSM itself
  ROOT="${TERRAFORM_ROOT:-personal}"
  case "$ROOT" in
    personal) [ -z "$CERTIFICATE_ARN" ] || die "CERTIFICATE_ARN is only for the shared root: remove it from $(settings_home)." ;;
    shared)
      local need needs="VPC_ID APP_SUBNET_IDS LB_SUBNET_IDS DOMAIN_NAME"
      # rehearsal-vpc makes the VPC and the subnets, and saves them; the settings commands may come before it
      [ "$CMD" != rehearsal-vpc ] && [ "$CMD" != settings ] || needs=""
      for need in $needs; do
        [ -n "$(eval echo "\$$need")" ] || die "'$ENV' is on the shared root: set $need in $(settings_home) (D303, D293)."
      done
      check_certificate_arn ;;
    *) die "TERRAFORM_ROOT must be personal or shared ($CONF)." ;;
  esac
  [ "$ROOT" = shared ] && : "${WAF:=true}"
  local flag
  for flag in SIMULATED_CSPACE OPEN_IMAGES WAF PROTECT_DATA CREATE_GATEWAY_ENDPOINTS; do
    eval ": \"\${$flag:=false}\""
    case "$(eval echo "\$$flag")" in true|false) ;; *) die "$flag must be true or false ($CONF, $LOCAL)." ;; esac
  done
  if [ "$SIMULATED_CSPACE" = true ]; then
    [ "$PROTECT_DATA" != true ] ||
      die "SIMULATED_CSPACE=true can't be used with PROTECT_DATA=true: the simulator's data is synthetic and lost on every restart."
    local museum
    MUSEUMS=""
    for museum in ${SIMULATED_MUSEUMS:-pahma}; do
      check_museum_name "$museum"
      MUSEUMS="${MUSEUMS:+$MUSEUMS }$museum=$(sim_url)/$museum"   # CSPACE_TENANTS is ignored
    done
    [ -n "$ENV_LABEL" ] || ENV_LABEL="AWS · $ENV · simulator"
  else
    read_museums
  fi
  [ -n "$ENV_LABEL" ] || ENV_LABEL="AWS · $ENV"
  read_etl_readers
  read_staff_portals
  check_viewing_readers
  case "${WEB_COUNT:=1}" in [1-9]|[1-9][0-9]) ;; *) die "WEB_COUNT must be a number of web tasks, such as 2 ($CONF, $LOCAL)." ;; esac
  command -v python3 >/dev/null || die "python3 isn't installed (it comes with the Xcode command line tools on a Mac)."
  export AWS_PAGER="" AWS_REGION
  [ "$IN_BUILD" = true ] || export AWS_PROFILE   # Terraform signs in with the same profile
  # Keys in the shell would win over the profile in Terraform (though not in "aws --profile"): never use them here.
  unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
  export TF_IN_AUTOMATION=1
}

aws_() {  # the AWS CLI with the environment's profile; in the pipeline's builds, the build's role
  if [ -n "${AWS_PROFILE:-}" ]; then aws --profile "$AWS_PROFILE" --region "$AWS_REGION" "$@"
  else aws --region "$AWS_REGION" "$@"
  fi
}

signed_in_as() {  # who the AWS calls are made as, for messages
  if [ -n "${AWS_PROFILE:-}" ]; then echo "Profile $AWS_PROFILE"; else echo "The build's role"; fi
}

# The profile AWS_PROFILE signs in through: itself, or the profile at the end of its source_profile chain.
sso_profile() {
  local profile="$AWS_PROFILE" source hops=0
  while source="$(aws configure get source_profile --profile "$profile" 2>/dev/null)" && [ -n "$source" ] && [ "$hops" -lt 5 ]; do
    profile="$source"; hops=$((hops + 1))
  done
  echo "$profile"
}

# The command that signs in for AWS_PROFILE. aws sso login --profile works only for a profile with SSO settings of its
# own: a profile that takes a role (source_profile) signs in through the profile it takes it from, and a profile on an
# SSO session through that session (--sso-session), as for the UC Berkeley environments.
sign_in_hint() {
  local profile session
  if [ -z "${AWS_PROFILE:-}" ]; then echo "aws sso login --profile <profile>"; return 0; fi
  profile="$(sso_profile)"
  session="$(aws configure get sso_session --profile "$profile" 2>/dev/null)" || session=""
  if [ -n "$session" ]; then
    echo "aws sso login --sso-session $session"
  else
    echo "aws sso login --profile $profile"
  fi
}

# Whether the IAM Identity Center sign-in that Terraform needs is there and unexpired. The AWS CLI keeps a role's
# credentials (source_profile) in ~/.aws/cli/cache for up to an hour, even after aws sso logout, so aws sts
# get-caller-identity can pass while Terraform, which reads only the SSO token, fails. The token is the file the SDKs'
# SSO token provider reads: ~/.aws/sso/cache/<sha1 of the session name, or of the start URL for a profile with SSO
# settings of its own>.json, with its expiresAt. Only expiresAt is read; the token is never printed. A profile without
# SSO settings (keys, or the pipeline's builds) has nothing to check.
sso_token_valid() {
  local profile session key
  [ -n "${AWS_PROFILE:-}" ] || return 0
  profile="$(sso_profile)"
  session="$(aws configure get sso_session --profile "$profile" 2>/dev/null)" || session=""
  if [ -n "$session" ]; then key="$session"
  else
    key="$(aws configure get sso_start_url --profile "$profile" 2>/dev/null)" || key=""
    [ -n "$key" ] || return 0
  fi
  python3 - "$key" "$HOME/.aws/sso/cache" <<'PY'
import datetime, hashlib, json, os, sys
path = os.path.join(sys.argv[2], hashlib.sha1(sys.argv[1].encode()).hexdigest() + ".json")
try:
    with open(path) as f:
        expires = json.load(f)["expiresAt"]
    when = datetime.datetime.fromisoformat(expires.replace("Z", "+00:00").replace("UTC", "+00:00"))
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
except Exception:
    sys.exit(1)
sys.exit(0 if when > datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=1) else 1)
PY
}

# The account the AWS calls are made in, or a "Not signed in" stop with the command that signs in.
signed_in_account() {
  local who
  who="$(aws_ sts get-caller-identity --query Account --output text 2>/dev/null)" && sso_token_valid ||
    die "Not signed in to AWS for '$ENV'. Run: $(sign_in_hint)"
  echo "$who"
}

# ---- the museums ----------------------------------------------------------------------------------------------------
check_museum_name() {
  [ -f "backend/serena/museums/$1.yaml" ] ||
    die "Serena has no configuration for the museum '$1' (backend/serena/museums/$1.yaml)."
}

# MUSEUMS is "museum=server museum=server", each server without a trailing /.
read_museums() {
  local entry museum url seen=" "
  [ -n "$CSPACE_TENANTS" ] || die "No museums: set CSPACE_TENANTS=\"pahma=https://...\" in $CONF or $LOCAL (or SIMULATED_CSPACE=true)."
  MUSEUMS=""
  for entry in $CSPACE_TENANTS; do
    museum="${entry%%=*}" url="${entry#*=}"
    url="${url%/}"
    [ "$museum" != "$entry" ] || die "CSPACE_TENANTS: '$entry' isn't museum=server."
    echo "$url" | grep -Eq '^https?://[A-Za-z0-9.-]+(:[0-9]+)?$' ||
      die "CSPACE_TENANTS: $museum's server '$url' must be an address alone, such as https://pahma.qa.collectionspace.org."
    check_museum_name "$museum"
    case "$seen" in *" $museum "*) die "CSPACE_TENANTS lists $museum twice." ;; esac
    seen="$seen$museum "
    MUSEUMS="${MUSEUMS:+$MUSEUMS }$museum=$url"
  done
}

museum_names() {  # museum_names [LIST]: the museums of a list (default MUSEUMS), one per line
  local entry
  for entry in ${1-$MUSEUMS}; do echo "${entry%%=*}"; done
}

server_of() {  # server_of MUSEUM [LIST]: the museum's server in a list (default MUSEUMS); fails if it isn't listed
  local entry
  for entry in ${2-$MUSEUMS}; do [ "${entry%%=*}" != "$1" ] || { echo "${entry#*=}"; return 0; }; done
  return 1
}

need_museum() {  # need_museum MUSEUM COMMAND
  [ -n "$1" ] || die "Which museum? ./serena aws $2 <museum>, one of: $(museum_names | tr '\n' ' ')"
  server_of "$1" >/dev/null || die "'$ENV' doesn't serve a museum '$1'. Its museums: $(museum_names | tr '\n' ' ')"
}

# ETL_READERS is "museum=role-ARN museum=role-ARN": the museums whose ETL server reads its token with its own role.
read_etl_readers() {
  local entry museum arn seen=" "
  ETL_READERS=""
  [ -n "$ETL_READER_ROLE_ARNS" ] || return 0
  [ "$ROOT" = shared ] ||
    die "ETL_READER_ROLE_ARNS is for the shared root only (QA and production); '$ENV' is on the $ROOT root."
  for entry in $ETL_READER_ROLE_ARNS; do
    museum="${entry%%=*}" arn="${entry#*=}"
    [ "$museum" != "$entry" ] || die "ETL_READER_ROLE_ARNS: '$entry' isn't museum=role-ARN."
    server_of "$museum" >/dev/null ||
      die "ETL_READER_ROLE_ARNS names $museum, which '$ENV' doesn't serve. Its museums: $(museum_names | tr '\n' ' ')"
    echo "$arn" | grep -Eq '^arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]+$' ||
      die "ETL_READER_ROLE_ARNS: $museum's '$arn' must be an IAM role's ARN, arn:aws:iam::<account>:role/<name>."
    case "$seen" in *" $museum "*) die "ETL_READER_ROLE_ARNS lists $museum twice." ;; esac
    seen="$seen$museum "
    ETL_READERS="${ETL_READERS:+$ETL_READERS }$museum=$arn"
  done
}

# STAFF_KEYS is "museum/portal museum/portal": the portals that may have a staff key (MON-129).
read_staff_portals() {
  local entry museum portal portals seen=" "
  STAFF_KEYS=""
  for entry in $STAFF_PORTALS; do
    museum="${entry%%=*}" portals="${entry#*=}"
    [ "$museum" != "$entry" ] && [ -n "$portals" ] || die "STAFF_PORTALS: '$entry' isn't museum=portal or museum=portal,portal."
    server_of "$museum" >/dev/null ||
      die "STAFF_PORTALS names $museum, which '$ENV' doesn't serve. Its museums: $(museum_names | tr '\n' ' ')"
    for portal in $(printf '%s' "$portals" | tr ',' ' '); do
      [[ "$portal" =~ ^[a-z][a-z0-9-]{0,31}$ ]] ||
        die "STAFF_PORTALS: '$portal' isn't a portal's name (lowercase letters, digits and hyphens, at most 32)."
      case "$seen" in *" $museum/$portal "*) die "STAFF_PORTALS lists $museum's $portal twice." ;; esac
      seen="$seen$museum/$portal "
      STAFF_KEYS="${STAFF_KEYS:+$STAFF_KEYS }$museum/$portal"
    done
  done
}

portals_of() {  # portals_of MUSEUM: its portals that may have a staff key, one per line
  local entry
  for entry in $STAFF_KEYS; do [ "${entry%%/*}" != "$1" ] || echo "${entry#*/}"; done
}

# Who may read the viewing record (MON-129): people, never a whole role or account. The setting is private.
check_viewing_readers() {
  local arn
  for arn in $VIEWING_RECORD_READERS; do
    echo "$arn" | grep -Eq '^arn:aws:(iam::[0-9]{12}:user/[A-Za-z0-9+=,.@_/-]+|sts::[0-9]{12}:assumed-role/[A-Za-z0-9+=,.@_-]+/[A-Za-z0-9+=,.@_-]+)$' ||
      die "VIEWING_RECORD_READERS: each must be one person, an IAM user's ARN or the Arn that aws sts get-caller-identity shows them ($(settings_home))."
  done
}

viewing_record() {  # viewing_record MUSEUM [--profile NAME] --blob CSID [--people FILE] | --person | --code CODE
  local profile="${AWS_PROFILE:-}" args=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --profile) [ $# -ge 2 ] || die "--profile needs a name"; profile="$2"; shift 2 ;;
      *) args+=("$1"); shift ;;
    esac
  done
  python3 deploy/viewing_record.py "${args[@]}" --table "$NAME-viewing-record" --region "$AWS_REGION" \
    --profile "$profile" --role-arn "arn:aws:iam::$ACCOUNT_ID:role/$NAME-viewing-record-reader"
}

staff_portals_var() {  # STAFF_KEYS as a Terraform map: {"pahma"=["webapps"]}
  local museum out=""
  for museum in $(museum_names); do
    [ -z "$(portals_of "$museum")" ] ||
      out="${out:+$out,}\"$museum\"=$(cidr_list "$(portals_of "$museum" | paste -sd, -)")"
  done
  printf '{%s}' "$out"
}

tenants_var() {  # MUSEUMS as a Terraform map: {"pahma"="https://..."}
  local entry out=""
  for entry in $MUSEUMS; do out="${out:+$out,}\"${entry%%=*}\"=\"${entry#*=}\""; done
  printf '{%s}' "$out"
}

etl_readers_var() {  # ETL_READERS as a Terraform map: {"pahma"="arn:aws:iam::...:role/..."}
  local entry out=""
  for entry in $ETL_READERS; do out="${out:+$out,}\"${entry%%=*}\"=\"${entry#*=}\""; done
  printf '{%s}' "$out"
}

# The simulator's address in the VPC (Cloud Map): local.simulator_url in deploy/terraform/modules/simulator/devtools.tf.
sim_url() { echo "http://fakecspace.$NAME.internal:8180"; }

signed_museum() {  # signed_museum MUSEUM: whether its configuration allows signed access (it then has a portal key;
  # local.signed_museums in deploy/terraform/modules/core/versions.tf)
  grep -Eq '^signed_access_kinds: *\[ *[A-Za-z0-9]' "backend/serena/museums/$1.yaml"
}

# With SETTINGS=ssm, a setting saved (or removed) by a command goes to SSM, which the commands read, and to the
# .local.conf as well, so that the files here stay a whole copy.
save_local() {  # save_local KEY VALUE: set one setting in the environment's .local.conf (and SSM, SETTINGS=ssm)
  local key="$1" value="$2" tmp
  # The .local.conf is sourced: a value with " $ ` \ or a line break in it could run as a command there.
  case "$value" in *[\"\$\`\\]*|*$'\n'*) die "$key's value can't have \" \$ \` \\ or a line break in it: not saved in $LOCAL." ;; esac
  if [ "$SETTINGS" = ssm ] && [ "$CMD" != settings ] && is_ssm_setting "$key"; then put_setting "$key" "$value"; fi
  tmp="$(mktemp)"
  { [ -f "$LOCAL" ] && grep -v "^$key=" "$LOCAL" || echo "# ./serena aws settings for '$ENV' on this computer only (not committed)."; } > "$tmp"
  echo "$key=\"$value\"" >> "$tmp"
  mv "$tmp" "$LOCAL"
}

remove_local() {  # remove_local KEY: remove one setting from the environment's .local.conf (and SSM, SETTINGS=ssm)
  if [ "$SETTINGS" = ssm ] && [ "$CMD" != settings ] && is_ssm_setting "$1"; then put_setting "$1" ""; fi
  [ -f "$LOCAL" ] || return 0
  local tmp
  tmp="$(mktemp)"
  grep -v "^$1=" "$LOCAL" > "$tmp" || true
  mv "$tmp" "$LOCAL"
}

# ---- settings in SSM Parameter Store (SETTINGS=ssm; D273, DP10) ------------------------------------------------------
# One String parameter, the settings document /serena-<name>/settings/all, in the environment's account, so that the
# pipeline's build and an admin's ./serena aws read the same values: one NAME="value" line per setting, with comments,
# which Ops can edit in the AWS console (decided November 22, 2026, as the BMU's of November 21). REAL_DATA_ACCOUNT
# stays a parameter of its own beside it (/serena-<name>/settings/REAL_DATA_ACCOUNT), so that editing the document
# can't change it. The values are private (addresses, the team's list, Ops's VPC) but not secret. The document is
# data, never run: settings_doc_lines reads it line by line. ./serena aws settings push adds a new environment's
# settings from the files, and settings set changes one; reading them needs only ssm:DescribeParameters and
# ssm:GetParameters, which the deployer policies have. An environment whose settings are still one parameter each
# (before the document) is read as before; settings migrate moves it.
SSM_SETTINGS="ACCOUNT_ID ALLOWED_CIDRS ETL_CIDRS ADMIN_CIDRS SIMULATED_CSPACE SIMULATED_MUSEUMS ENV_LABEL CSPACE_TENANTS
  OPEN_IMAGES WAF PROTECT_DATA WEB_COUNT ALERT_EMAIL TERRAFORM_ROOT APACHE_CIDRS VPC_ID APP_SUBNET_IDS LB_SUBNET_IDS
  CREATE_GATEWAY_ENDPOINTS DOMAIN_NAME CERTIFICATE_ARN REHEARSAL ETL_READER_ROLE_ARNS STAFF_PORTALS
  VIEWING_RECORD_READERS"
# Always from the files: what says how to reach the account, and SETTINGS itself.
FILE_SETTINGS="AWS_PROFILE AWS_REGION SERENA_ENV_NAME ADMIN_PROFILE SETTINGS ALLOW_SELF_REVIEW PREPRODUCTION
  WAF_ALLOW_IP_SETS WAF_HOST_SUFFIX CSPACE_ERRORS_ALARM"
# In SSM only, a parameter of its own beside the document, written by ./serena aws pipeline (never by settings push,
# never by the build): the account the administrator typed for an environment with real data (DP11).
PIPELINE_SETTINGS="REAL_DATA_ACCOUNT"

is_ssm_setting() { case " $(echo $SSM_SETTINGS) " in *" $1 "*) true ;; *) false ;; esac; }
is_pipeline_setting() { case " $PIPELINE_SETTINGS " in *" $1 "*) true ;; *) false ;; esac; }
settings_path() { echo "/$NAME/settings"; }
settings_doc() { echo "$(settings_path)/all"; }
settings_home() { [ "$SETTINGS" = ssm ] && echo "SSM ($(settings_doc), ./serena aws settings set)" || echo "$LOCAL"; }
SETTINGS_DOC_MAX=4096   # a standard parameter's limit, in bytes

ssm_param_names() {  # every parameter under settings_path, one name per line
  local names
  names="$(aws_ ssm describe-parameters --parameter-filters "Key=Path,Option=OneLevel,Values=$(settings_path)" \
    --query 'Parameters[].Name' --output text)" || die "Couldn't list $(settings_path)/ in SSM (see above)."
  [ "$names" != None ] || names=""
  # shellcheck disable=SC2086
  printf '%s\n' $names | grep . || true
}

not_pipeline_params() {  # not_pipeline_params NAMES: ssm_param_names' NAMES, less the parameters beside the document
  local key args=()
  for key in $PIPELINE_SETTINGS; do args+=(-e "$(settings_path)/$key"); done
  grep -v -x "${args[@]}" <<<"$1" || true
}

# How the environment's settings are kept in SSM: document (settings_doc), parameters (one per setting, before the
# document; settings migrate moves them) or none.
settings_store() {
  local names; names="$(ssm_param_names)" || exit 1
  if grep -qx "$(settings_doc)" <<<"$names"; then echo document
  elif [ -n "$(not_pipeline_params "$names")" ]; then echo parameters
  else echo none
  fi
}

# Where the settings are, for messages: the document's name, or the parameters' path.
settings_where() {
  local store; store="$(settings_store)" || exit 1
  case "$store" in document) settings_doc ;; *) echo "$(settings_path)/" ;; esac
}

read_settings_doc() {  # the document's text; nothing if there's none
  local text
  text="$(aws_ ssm get-parameters --names "$(settings_doc)" --query 'Parameters[0].Value' --output text)" ||
    die "Couldn't read $(settings_doc) in SSM (see above)."
  [ "$text" = None ] || printf '%s\n' "$text"
}

settings_doc_version() {  # the document's version number; None if there's none
  aws_ ssm get-parameters --names "$(settings_doc)" --query 'Parameters[0].Version' --output text ||
    die "Couldn't read $(settings_doc) in SSM (see above)."
}

# The document's settings, one "SETTING<tab>VALUE" line each; stops at the first line that isn't a comment, a blank or
# NAME="value" for a setting ./serena aws keeps here, naming the line. A value is taken as written, never run: no " $ `
# or \ in it (a value goes into an admin's .local.conf, which is sourced). An empty value is kept, as set to nothing:
# settings push doesn't fill it in.
settings_doc_lines() {  # settings_doc_lines TEXT
  local n=0 line key rest value seen=" "
  local name_re='^[[:space:]]*([A-Z][A-Z0-9_]*)=(.*)$'
  local quoted_re='^"([^"$`\\]*)"([[:space:]]+#.*)?[[:space:]]*$' bare_re="^([^\"\$\`\\\\#'[:space:]]*)([[:space:]]+#.*)?[[:space:]]*\$"
  local where; where="of $(settings_doc) in SSM"
  while IFS= read -r line || [ -n "$line" ]; do
    n=$((n + 1)); line="${line%$'\r'}"
    [[ "$line" =~ ^[[:space:]]*(#.*)?$ ]] && continue
    [[ "$line" =~ $name_re ]] || die "Line $n $where isn't NAME=\"value\": $line"
    key="${BASH_REMATCH[1]}" rest="${BASH_REMATCH[2]}"
    is_pipeline_setting "$key" &&
      die "Line $n $where: $key isn't kept in the document (./serena aws pipeline sets it). Remove the line."
    # shellcheck disable=SC2086
    is_ssm_setting "$key" || die "Line $n $where: $key isn't a setting ./serena aws reads. They are: $(echo $SSM_SETTINGS)"
    case "$seen" in *" $key "*) die "Line $n $where: $key is set twice." ;; esac
    seen="$seen$key "
    if [[ "$rest" =~ $quoted_re ]] || [[ "$rest" =~ $bare_re ]]; then value="${BASH_REMATCH[1]}"
    else die "Line $n $where: $key's value must be in double quotes, without \" \$ \` or \\ in it: $line"
    fi
    case "$value" in *“*|*”*|*‘*|*’*) die "Line $n $where: $key's value has a curly quote in it (copied from a document?): use straight double quotes: $line" ;; esac
    printf '%s\t%s\n' "$key" "$value"   # an empty value too: the line is there, set to nothing
  done <<<"$1"
}

# One parameter's value ("" if it doesn't exist), read on its own so that a line break in it can't pass for another
# setting's line.
read_param() {  # read_param NAME
  local value
  value="$(aws_ ssm get-parameters --names "$1" --query 'Parameters[0].Value' --output text)" ||
    die "Couldn't read $1 in SSM (see above)."
  [ "$value" = None ] || printf '%s' "$value"
}

# REAL_DATA_ACCOUNT, the parameter beside the document, checked: an account number.
pipeline_settings_lines() {  # pipeline_settings_lines NAMES (ssm_param_names' output)
  local key value
  for key in $PIPELINE_SETTINGS; do
    grep -qx "$(settings_path)/$key" <<<"$1" || continue
    value="$(read_param "$(settings_path)/$key")" || exit 1
    [[ "$value" =~ ^[0-9]{12}$ ]] || die "$(settings_path)/$key in SSM isn't an account number."
    printf '%s\t%s\n' "$key" "$value"
  done
}

ssm_settings() {  # the environment's settings in SSM, one "SETTING<tab>VALUE" line each, sorted; nothing if none
  local names text out="" line
  names="$(ssm_param_names)" || exit 1
  [ -n "$names" ] || return 0
  if grep -qx "$(settings_doc)" <<<"$names"; then
    text="$(read_settings_doc)" || exit 1
    out="$(settings_doc_lines "$text")" || exit 1
  else   # one parameter per setting, from before the document: each line must be one of them
    # shellcheck disable=SC2046
    set -- $(not_pipeline_params "$names")
    while [ $# -gt 0 ]; do   # GetParameters takes at most 10 names
      text="$(aws_ ssm get-parameters --names "${@:1:10}" --query 'Parameters[].[Name,Value]' --output text)" ||
        die "Couldn't read $(settings_path)/ in SSM (see above)."
      while IFS= read -r line; do
        [ -n "$line" ] || continue
        [[ "$line" =~ ^$(settings_path)/[A-Za-z0-9_.-]+$'\t' ]] ||
          die "A value under $(settings_path)/ in SSM has a line break in it. Fix it in SSM first."
        out+="${line#"$(settings_path)/"}"$'\n'
      done <<<"$text"
      shift $(( $# < 10 ? $# : 10 ))
    done
  fi
  line="$(pipeline_settings_lines "$names")" || exit 1
  printf '%s\n%s\n' "$out" "$line" | grep . | sort || true
}

setting_in() {  # setting_in SETTING LINES: its value in ssm_settings' LINES; empty if it isn't there
  printf '%s\n' "$2" | awk -F'\t' -v k="$1" '$1 == k { print substr($0, length(k) + 2); exit }'
}

has_line() {  # has_line SETTING LINES: whether ssm_settings' LINES have SETTING, even set to nothing
  case $'\n'"$2"$'\n' in *$'\n'"$1"$'\t'*) true ;; *) false ;; esac
}

write_settings_doc() {  # write_settings_doc TEXT: the whole document, after checking it reads back
  local text="$1"
  settings_doc_lines "$text" >/dev/null || exit 1
  [ "$(printf '%s' "$text" | wc -c)" -le "$SETTINGS_DOC_MAX" ] ||
    die "The settings document would be over $SETTINGS_DOC_MAX bytes, a standard parameter's limit."
  aws_ ssm put-parameter --name "$(settings_doc)" --type String --value "$text" --overwrite >/dev/null ||
    die "Couldn't write $(settings_doc) in SSM (see above)."
  aws_ ssm add-tags-to-resource --resource-type Parameter --resource-id "$(settings_doc)" --tags Key=project,Value=serena
}

settings_doc_header() {
  cat <<EOF
# Serena's settings for '$ENV' (account $ACCOUNT_ID). One setting per line: NAME="value". Lines starting with # are
# comments. A change applies at the next deploy (with a pipeline: Actions › Deploy). Not here: REAL_DATA_ACCOUNT,
# which ./serena aws pipeline sets. The settings: deploy/README.md in the repository.
EOF
}

# One setting in the document: its line is replaced (or added, or, with no VALUE, removed); every other line,
# comments included, stays as it is. Made against the version it read: if someone saved the document in between, it
# stops rather than undo their change.
set_in_settings_doc() {  # set_in_settings_doc SETTING VALUE
  local key="$1" value="$2" text version out="" line found=false
  case "$value" in *[\"\$\`\\]*|*$'\n'*) die "A setting's value can't have \" \$ \` \\ or a line break in it." ;; esac
  version="$(settings_doc_version)" || exit 1
  text="$(read_settings_doc)" || exit 1
  [ -n "$text" ] || text="$(settings_doc_header)"
  while IFS= read -r line || [ -n "$line" ]; do
    if [[ "$line" =~ ^[[:space:]]*$key= ]]; then
      [ "$found" = true ] || [ -z "$value" ] || out+="$key=\"$value\""$'\n'
      found=true
    else out+="$line"$'\n'
    fi
  done <<<"$text"
  [ "$found" = true ] || [ -z "$value" ] || out+="$key=\"$value\""$'\n'
  [ "$(settings_doc_version)" = "$version" ] ||
    die "Someone saved $(settings_doc) just now. Nothing was changed: run the command again."
  write_settings_doc "${out%$'\n'}"
}

not_migrated() {
  die "'$ENV' keeps its settings one parameter each, from before the settings document. Move them first: ./serena aws settings migrate --env $ENV"
}

put_setting() {  # put_setting SETTING VALUE: in SSM; an empty VALUE removes it (SSM has no empty values)
  local name store
  if is_pipeline_setting "$1"; then   # a parameter of its own, beside the document
    name="$(settings_path)/$1"
    if [ -z "$2" ]; then aws_ ssm delete-parameter --name "$name" >/dev/null 2>&1 || true; return 0; fi
    aws_ ssm put-parameter --name "$name" --type String --value "$2" --overwrite >/dev/null
    aws_ ssm add-tags-to-resource --resource-type Parameter --resource-id "$name" --tags Key=project,Value=serena
    return 0
  fi
  store="$(settings_store)" || exit 1
  [ "$store" != parameters ] || not_migrated
  set_in_settings_doc "$1" "$2"
}

# The settings from SSM in place of the files' (load_env). The account is checked first, against this computer's
# ACCOUNT_ID if it has one; then SSM's ACCOUNT_ID must be the account it was read from.
from_ssm() {
  local who lines key value file_values="" differ=""
  export AWS_PAGER=""
  who="$(signed_in_account)" || exit 1
  [ -z "$ACCOUNT_ID" ] || [ "$ACCOUNT_ID" = "$who" ] ||
    die "$(signed_in_as) is signed in to account $who, but '$ENV' is account $ACCOUNT_ID ($LOCAL). Stopped."
  lines="$(ssm_settings)" || exit 1
  [ -n "$lines" ] || die "'$ENV' keeps its settings in SSM (SETTINGS=ssm), and account $who has none under $(settings_path)/.
Put them there from $CONF and $LOCAL: ./serena aws settings push --env $ENV"
  for key in $SSM_SETTINGS; do
    file_values="$file_values$key	${!key}
"
    printf -v "$key" '%s' "$(setting_in "$key" "$lines")"
  done
  for key in $PIPELINE_SETTINGS; do printf -v "$key" '%s' "$(setting_in "$key" "$lines")"; done
  [ "$ACCOUNT_ID" = "$who" ] ||
    die "SSM's ACCOUNT_ID for '$ENV' (${ACCOUNT_ID:-none}) isn't the account it is in ($who). Stopped: check the account the profile signs in to."
  while IFS='	' read -r key value; do   # only before the document, which refuses a setting it doesn't know
    [ -n "$key" ] || continue
    is_ssm_setting "$key" || is_pipeline_setting "$key" ||
      echo "Note: $(settings_path)/$key in SSM isn't a setting ./serena aws reads; ignored." >&2
  done <<EOF
$lines
EOF
  for key in $SSM_SETTINGS; do
    value="$(setting_in "$key" "$file_values")"
    [ -z "$value" ] || [ "$value" = "${!key}" ] || differ="$differ $key"
  done
  [ -z "$differ" ] ||
    echo "Note: the files on this computer differ from SSM in$differ; SSM's are used (./serena aws settings pull brings the files up to date)." >&2
}

# ./serena aws settings push|set|pull|show|migrate|delete (SETTINGS=ssm). The account is this computer's ACCOUNT_ID,
# asked the first time as for a deploy; push, set, migrate and delete run as the environment's ADMIN_PROFILE, if it
# has one, pull and show as the deployer (load_env).
settings() {
  SETTINGS_SUB="${1:-}"
  load_env
  [ "$SETTINGS" = ssm ] || die "'$ENV' keeps its settings in $CONF and $LOCAL. To keep them in SSM Parameter Store instead
(D273), add SETTINGS=ssm to $LOCAL, then: ./serena aws settings push --env $ENV"
  check_account
  case "${1:-}" in
    push) settings_push ;;
    set) [ $# -ge 2 ] && [ $# -le 3 ] || die "./serena aws settings set --env $ENV SETTING [VALUE] (no VALUE removes it)"
      settings_set "$2" "${3:-}" ;;
    pull) settings_pull ;;
    show) settings_show ;;
    migrate) settings_migrate ;;
    delete) settings_delete ;;
    *) die "./serena aws settings push|set|pull|show|migrate|delete" ;;
  esac
}

# A new environment's settings, from the files (after load_env's defaults) to SSM. It only adds: a setting SSM already
# has stays as SSM has it, since SSM is their one copy, which anyone with access may change (Ops too, in the console),
# and the files here may be out of date. Always asks, even with SERENA_AWS_YES=1.
settings_push() {
  local lines key value old adds="" kept="" ok store text
  store="$(settings_store)" || exit 1
  [ "$store" != parameters ] || not_migrated
  lines="$(ssm_settings)" || exit 1
  for key in $SSM_SETTINGS; do
    value="${!key}"; old="$(setting_in "$key" "$lines")"
    [ "$value" != "$old" ] || continue
    if [ -z "$old" ] && ! has_line "$key" "$lines"; then   # a line SSM has, even set to nothing, stays as it is
      case "$value" in *[\"\$\`\\]*|*$'\n'*) die "$key's value can't have \" \$ \` \\ or a line break in it ($CONF, $LOCAL)." ;; esac
      adds="$adds$key "
    else kept="$kept  $key=$old   (the files here: ${value:-not set})
"
    fi
  done
  if [ -n "$kept" ]; then
    echo "SSM already has these, and they stay as SSM has them (change one with ./serena aws settings set --env $ENV;"
    echo "bring the files here up to date with ./serena aws settings pull --env $ENV):"
    printf '%s' "$kept"
  fi
  if [ -z "$adds" ]; then
    echo "Nothing to add to $(settings_doc) (account $ACCOUNT_ID)."
    return 0
  fi
  echo "From $CONF and $LOCAL to $(settings_doc), account $ACCOUNT_ID:"
  for key in $adds; do echo "  + $key=${!key}"; done
  read -r -p "Write these to SSM? The next deploy uses them. [y/N] " ok
  case "$ok" in y|Y|yes) ;; *) die "Stopped; nothing was changed." ;; esac
  if [ "$store" = none ]; then   # the whole document at once
    text="$(settings_doc_header)"
    for key in $adds; do text+=$'\n'"$key=\"${!key}\""; done
    write_settings_doc "$text"
  else
    for key in $adds; do set_in_settings_doc "$key" "${!key}"; done
  fi
  echo "Done. ./serena aws plan --env $ENV shows what they change."
}

# An environment from before the settings document (one parameter per setting) moved into it: the document is written
# from SSM's values (never the files'), read back, and only then are the old parameters deleted. REAL_DATA_ACCOUNT
# stays a parameter of its own. Always asks, even with SERENA_AWS_YES=1.
settings_migrate() {
  local store lines key value text other="" ok
  store="$(settings_store)" || exit 1
  case "$store" in
    document) echo "'$ENV' already keeps its settings in one document, $(settings_doc)."; return 0 ;;
    none) die "'$ENV' has no settings in SSM yet: ./serena aws settings push --env $ENV" ;;
  esac
  lines="$(ssm_settings)" || exit 1
  text="$(settings_doc_header)"
  for key in $SSM_SETTINGS; do
    value="$(setting_in "$key" "$lines")"
    [ -n "$value" ] || continue
    case "$value" in *[\"\$\`\\]*) die "$(settings_path)/$key's value has \" \$ \` or \\ in it: fix it in SSM first." ;; esac
    text+=$'\n'"$key=\"$value\""
  done
  while IFS='	' read -r key value; do
    [ -z "$key" ] || is_ssm_setting "$key" || is_pipeline_setting "$key" || other="$other $key"
  done <<<"$lines"
  echo "This moves the settings of '$ENV' (account $ACCOUNT_ID) into one document, $(settings_doc):"
  echo
  printf '%s\n' "$text"
  echo
  echo "Then it deletes the parameters they came from. REAL_DATA_ACCOUNT stays as it is."
  [ -z "$other" ] || echo "Left alone, as ./serena aws doesn't read them:$other"
  read -r -p "Go ahead? [y/N] " ok
  case "$ok" in y|Y|yes) ;; *) die "Stopped; nothing was changed." ;; esac
  write_settings_doc "$text"
  value="$(read_settings_doc)" || exit 1
  [ "$(settings_doc_lines "$value")" = "$(settings_doc_lines "$text")" ] ||
    die "$(settings_doc) didn't read back as written: the old parameters are kept. Check it in the AWS console."
  for key in $SSM_SETTINGS; do
    [ -z "$(setting_in "$key" "$lines")" ] || aws_ ssm delete-parameter --name "$(settings_path)/$key" >/dev/null
  done
  echo "Done. Edit it in the AWS console (Systems Manager › Parameter Store › $(settings_doc)) or with ./serena aws settings set."
}

settings_in_files_only() {  # settings_in_files_only LINES: ssm_settings' LINES, less what ./serena aws pipeline writes
  local key value
  while IFS='	' read -r key value; do
    [ -z "$key" ] || is_pipeline_setting "$key" || echo "$key"
  done <<EOF
$1
EOF
}

# One setting, in SSM and in the files here (as ADMIN_PROFILE where the environment has one); no VALUE removes it. The
# other settings aren't touched, so nobody else's change is undone. Always asks, even with SERENA_AWS_YES=1.
settings_set() {  # settings_set SETTING VALUE
  local key="$1" value="$2" lines old ok store
  is_pipeline_setting "$key" && die "$key is set by ./serena aws pipeline, not settings set."
  # shellcheck disable=SC2086
  is_ssm_setting "$key" || die "$key isn't a setting ./serena aws keeps in SSM. Those are: $(echo $SSM_SETTINGS)"
  [ "$key" != ACCOUNT_ID ] || die "ACCOUNT_ID is the account the settings are in ($ACCOUNT_ID): it can't be set."
  case "$key" in
    SIMULATED_CSPACE|OPEN_IMAGES|WAF|PROTECT_DATA|CREATE_GATEWAY_ENDPOINTS|REHEARSAL)
      case "$value" in true|false|"") ;; *) die "$key must be true or false." ;; esac ;;
    TERRAFORM_ROOT) case "$value" in personal|shared|"") ;; *) die "TERRAFORM_ROOT must be personal or shared." ;; esac ;;
    WEB_COUNT) case "$value" in [1-9]|[1-9][0-9]|"") ;; *) die "WEB_COUNT must be a number of web tasks, such as 2." ;; esac ;;
    CERTIFICATE_ARN) case "$value" in arn:aws:acm:*:*:certificate/*|"") ;;
      *) die "CERTIFICATE_ARN must be a certificate's ARN in ACM (arn:aws:acm:<region>:<account>:certificate/<id>)." ;; esac ;;
  esac
  case "$value" in *[\"\$\`\\]*|*$'\n'*) die "$key's value can't have \" \$ \` \\ or a line break in it." ;; esac
  store="$(settings_store)" || exit 1
  [ "$store" != parameters ] || not_migrated
  lines="$(ssm_settings)" || exit 1
  [ -n "$(settings_in_files_only "$lines")" ] ||
    die "'$ENV' has no settings in SSM yet (account $ACCOUNT_ID, $(settings_doc)): ./serena aws settings push --env $ENV"
  old="$(setting_in "$key" "$lines")"
  if [ "$value" = "$old" ]; then echo "$key is already ${value:-not set} in SSM."
  else
    echo "In SSM, account $ACCOUNT_ID, the document $(settings_doc):"
    if [ -z "$old" ]; then echo "  + $key=$value"
    elif [ -z "$value" ]; then echo "  - $key (was $old)"
    else echo "  ~ $key=$value (was $old)"
    fi
    read -r -p "Write this to SSM? The next deploy uses it. [y/N] " ok
    case "$ok" in y|Y|yes) ;; *) die "Stopped; nothing was changed." ;; esac
    put_setting "$key" "$value"
  fi
  save_local "$key" "$value"   # CMD=settings: the files here only
  echo "Done. ./serena aws plan --env $ENV shows what it changes."
}

# The files here brought up to date with SSM: each setting that differs is written to the .local.conf (one SSM doesn't
# have, as empty). Only the files here change; the profiles and SETTINGS, which are always the files', are kept.
settings_pull() {
  local lines key value changes=0 where
  lines="$(ssm_settings)" || exit 1
  [ -n "$(settings_in_files_only "$lines")" ] ||
    die "'$ENV' has no settings in SSM yet (account $ACCOUNT_ID, $(settings_path)/): ./serena aws settings push --env $ENV"
  for key in $SSM_SETTINGS; do   # every value checked before any is written, so the .local.conf is never half done
    case "$(setting_in "$key" "$lines")" in
      *[\"\$\`\\]*) die "$(settings_path)/$key's value in SSM has \" \$ \` or \\ in it: fix it in SSM first. Nothing was changed here." ;;
    esac
  done
  for key in $SSM_SETTINGS; do
    value="$(setting_in "$key" "$lines")"
    [ "$value" != "${!key}" ] || continue
    # Not in SSM, and only a default here (load_env's, not in the files): nothing to bring.
    if [ -z "$value" ] && ! grep -q "^[[:space:]]*$key=" "$CONF" "$LOCAL" 2>/dev/null; then continue; fi
    echo "  $key=$value   (was ${!key:-not set})"
    save_local "$key" "$value"
    changes=$((changes + 1))
  done
  where="$(settings_where)" || exit 1
  if [ "$changes" = 0 ]; then echo "The files here already match SSM ($where)."
  else echo "Updated $changes setting(s) in $LOCAL from SSM ($where)."
  fi
}

settings_show() {
  local lines key value differ="" store version
  lines="$(ssm_settings)" || exit 1
  store="$(settings_store)" || exit 1
  case "$store" in
    document) version="$(settings_doc_version)" || exit 1
      echo "'$ENV' in SSM, account $ACCOUNT_ID, the document $(settings_doc) (version $version):" ;;
    parameters) echo "'$ENV' in SSM, account $ACCOUNT_ID, one parameter per setting under $(settings_path)/"
      echo "(from before the settings document: ./serena aws settings migrate --env $ENV moves them into one):" ;;
    *) echo "'$ENV' in SSM, account $ACCOUNT_ID, $(settings_path)/:" ;;
  esac
  [ -n "$lines" ] || { echo "  none yet (./serena aws settings push --env $ENV)"; return 0; }
  while IFS='	' read -r key value; do
    if is_pipeline_setting "$key"; then echo "  $key=$value   (set by ./serena aws pipeline)"
    elif ! is_ssm_setting "$key"; then echo "  $key=$value   (not a setting ./serena aws reads; ignored)"
    elif [ "${!key}" != "$value" ]; then echo "  $key=$value   (the files here: ${!key:-not set})"; differ=yes
    else echo "  $key=$value"
    fi
  done <<EOF
$lines
EOF
  for key in $SSM_SETTINGS; do
    [ -z "${!key}" ] || has_line "$key" "$lines" ||
      { echo "  ($key isn't in SSM; the files here: ${!key})"; differ=yes; }
  done
  [ -z "$differ" ] || echo "SSM's are the ones used. To bring the files here up to date: ./serena aws settings pull --env $ENV"
}

settings_delete() {  # only once the environment is destroyed: a deploy, plan or destroy needs them
  local names key ok
  for key in shared personal registry pipeline; do
    ! state_has_resources "$key" ||
      die "'$ENV' is still deployed (serena/$SERENA_ENV_NAME/$key.tfstate): ./serena aws destroy --env $ENV first."
  done
  names="$(ssm_param_names)" || exit 1
  [ -n "$names" ] || { echo "'$ENV' has no settings in SSM (account $ACCOUNT_ID, $(settings_path)/)."; return 0; }
  echo "This deletes $(printf '%s\n' "$names" | grep -c .) parameter(s) of '$ENV' in SSM, account $ACCOUNT_ID, $(settings_path)/."
  echo "The files on this computer stay."
  read -r -p "Type the environment's name ($ENV) to go ahead: " ok
  [ "$ok" = "$ENV" ] || die "Stopped; nothing was deleted."
  while IFS= read -r key; do
    [ -z "$key" ] || aws_ ssm delete-parameter --name "$key" >/dev/null
  done <<EOF
$names
EOF
  echo "Done."
}

# First use of an environment on this computer: if the account already holds Terraform state for this environment's
# name, it was deployed from somewhere else (another computer or clone, or someone sharing the account).
check_not_someone_elses() {  # check_not_someone_elses ACCOUNT
  local key ok found=""
  for key in personal shared registry; do
    aws_ s3api head-object --bucket "serena-tfstate-$1-$AWS_REGION" --key "serena/$SERENA_ENV_NAME/$key.tfstate" >/dev/null 2>&1 &&
      found="s3://serena-tfstate-$1-$AWS_REGION/serena/$SERENA_ENV_NAME/" && break
  done
  [ -n "$found" ] || return 0
  echo "This account already has a Serena environment named '$SERENA_ENV_NAME' (its Terraform state is in $found),"
  echo "deployed from another computer or clone, or deployed once and destroyed. If it's yours, carry on."
  echo "If it may be someone else's, answer no and set SERENA_ENV_NAME to a name of your own in $LOCAL."
  read -r -p "Is the '$SERENA_ENV_NAME' environment in this account yours? [y/N] " ok
  case "$ok" in y|Y|yes) ;; *) die "Stopped; nothing was changed." ;; esac
}

# Signed in, and to the account this environment was first deployed to.
check_account() {
  local who ok
  who="$(signed_in_account)" || exit 1
  if [ -z "$ACCOUNT_ID" ]; then
    echo "Profile $AWS_PROFILE is signed in to AWS account $who."
    read -r -p "Is that the account for the '$ENV' environment? [y/N] " ok
    case "$ok" in y|Y|yes) ;; *) die "Stopped; nothing was changed." ;; esac
    check_not_someone_elses "$who"
    save_local ACCOUNT_ID "$who"; ACCOUNT_ID="$who"
  elif [ "$who" != "$ACCOUNT_ID" ]; then
    die "$(signed_in_as) is signed in to account $who, but '$ENV' is account $ACCOUNT_ID ($(settings_home)). Stopped."
  fi
  STATE_BUCKET="serena-tfstate-$ACCOUNT_ID-$AWS_REGION"
}

my_ip() {
  local ip
  ip="$(curl -fsS --max-time 10 https://checkip.amazonaws.com | tr -d '[:space:]')" || die "Couldn't find this computer's address (https://checkip.amazonaws.com)."
  echo "$ip" | grep -Eq '^[0-9]{1,3}(\.[0-9]{1,3}){3}$' || die "Unexpected address from checkip.amazonaws.com: $ip"
  echo "$ip"
}

ensure_allowlist() {
  [ -n "$ALLOWED_CIDRS" ] && return
  local ip; ip="$(my_ip)"
  echo "Serena in AWS is open only to listed addresses. Adding this computer's: $ip/32"
  echo "(More later with ./serena aws allow-my-ip, or edit ALLOWED_CIDRS in $LOCAL and deploy.)"
  save_local ALLOWED_CIDRS "$ip/32"; ALLOWED_CIDRS="$ip/32"
}

# ---- Terraform ----------------------------------------------------------------------------------------------------
need_terraform() {
  command -v terraform >/dev/null || die "Terraform isn't installed. On a Mac: brew tap hashicorp/tap && brew install hashicorp/tap/terraform"
}

# One state bucket per account and region, shared by the account's Serena environments (one key each). Versioned,
# private, encrypted. Terraform can't create the bucket its own state lives in.
ensure_state_bucket() {
  if ! aws_ s3api head-bucket --bucket "$STATE_BUCKET" >/dev/null 2>&1; then
    echo "Creating the Terraform state bucket s3://$STATE_BUCKET (once per account)"
    if [ "$AWS_REGION" = us-east-1 ]; then
      aws_ s3api create-bucket --bucket "$STATE_BUCKET" >/dev/null
    else
      aws_ s3api create-bucket --bucket "$STATE_BUCKET" --create-bucket-configuration "LocationConstraint=$AWS_REGION" >/dev/null
    fi
  fi
  # Set every time (they change nothing when already set), so an interrupted first run is completed by the next.
  aws_ s3api put-public-access-block --bucket "$STATE_BUCKET" \
    --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  aws_ s3api put-bucket-versioning --bucket "$STATE_BUCKET" --versioning-configuration Status=Enabled
  aws_ s3api put-bucket-tagging --bucket "$STATE_BUCKET" --tagging 'TagSet=[{Key=project,Value=serena}]'
}

tf() {  # tf registry|personal|shared|rehearsal|pipeline <terraform arguments> (deploy/terraform/<part>; D302)
  local part="$1"; shift
  terraform -chdir="$TF_DIR/$part" "$@"
}

backend_config() {  # backend_config registry|personal|shared
  BACKEND=(-backend-config="bucket=$STATE_BUCKET" -backend-config="key=serena/$SERENA_ENV_NAME/$1.tfstate"
           -backend-config="region=$AWS_REGION" -backend-config="use_lockfile=true")
}

# Before D302 the personal root's state was app.tfstate. An environment deployed then and still holding resources there
# must be destroyed from main's earlier code (or moved by hand); this code would otherwise see an empty state and try
# to create everything again beside it.
check_no_old_state() {
  local dir="serena/$SERENA_ENV_NAME"
  aws_ s3api head-object --bucket "$STATE_BUCKET" --key "$dir/personal.tfstate" >/dev/null 2>&1 && return 0
  aws_ s3 cp "s3://$STATE_BUCKET/$dir/app.tfstate" - 2>/dev/null |
    python3 -c 'import json, sys; sys.exit(1 if json.load(sys.stdin).get("resources") else 0)' 2>/dev/null && return 0
  aws_ s3api head-object --bucket "$STATE_BUCKET" --key "$dir/app.tfstate" >/dev/null 2>&1 || return 0
  die "'$ENV' still has resources in its old state, s3://$STATE_BUCKET/$dir/app.tfstate (before D302). Destroy it with
the code from before the move (git switch --detach f4cad43 && ./serena aws destroy --env $ENV), then come back."
}

tf_init() {  # tf_init registry|personal|shared: point Terraform at this environment's state (the lock is a file beside it)
  [ "$1" != personal ] || check_no_old_state
  backend_config "$1"
  tf "$1" init -input=false -reconfigure "${BACKEND[@]}" >/dev/null ||
    die "terraform init failed for $1. Run it again without '>/dev/null' to see why: ./serena aws init"
}

cidr_list() {  # cidr_list "a/32,b/24" -> ["a/32","b/24"]; "" -> []
  local v; v="$(printf '%s' "$1" | sed 's/ //g')"
  [ -n "$v" ] && printf '["%s"]' "$(printf '%s' "$v" | sed 's/,/","/g')" || printf '[]'
}

# The app configuration's variables. app_vars IMAGE RUNNING [DEVTOOLS-IMAGE] fills the array TF_VARS.
app_vars() {
  TF_VARS=(
    -var "account_id=$ACCOUNT_ID" -var "region=$AWS_REGION" -var "env_name=$SERENA_ENV_NAME" -var "image_uri=$1" -var "running=$2"
    -var "etl_cidrs=$(cidr_list "$ETL_CIDRS")" -var "admin_cidrs=$(cidr_list "$ADMIN_CIDRS")" -var "waf=$WAF"
    -var "tenants=$(tenants_var)" -var "env_label=$ENV_LABEL" -var "protect_data=$PROTECT_DATA"
    -var "simulated_cspace=$SIMULATED_CSPACE" -var "devtools_image_uri=${3:-}" -var "web_count=$WEB_COUNT"
    -var "cdn_keys=$(cdn_keys_exist)" -var "alert_email=$ALERT_EMAIL" -var "cspace_errors_alarm=$CSPACE_ERRORS_ALARM"
    -var "staff_portals=$(staff_portals_var)"
    -var "viewing_record_readers=$(cidr_list "$(printf '%s' "$VIEWING_RECORD_READERS" | tr -s ' ' ,)")"
  )
  if [ "$ROOT" = shared ]; then
    TF_VARS+=(
      -var "apache_cidrs=$(cidr_list "$APACHE_CIDRS")" -var "vpc_id=$VPC_ID"
      -var "app_subnet_ids=$(cidr_list "$APP_SUBNET_IDS")" -var "lb_subnet_ids=$(cidr_list "$LB_SUBNET_IDS")"
      -var "create_gateway_endpoints=$CREATE_GATEWAY_ENDPOINTS" -var "domain_name=$DOMAIN_NAME"
      -var "certificate_arn=$(certificate_arn)" -var "etl_reader_role_arns=$(etl_readers_var)"
      -var "waf_allow_ip_sets=$(cidr_list "$WAF_ALLOW_IP_SETS")" -var "waf_host_suffix=$WAF_HOST_SUFFIX"
    )
  else
    TF_VARS+=(-var "allowed_cidrs=$(cidr_list "$ALLOWED_CIDRS")")
  fi
  TF_VARS+=(-var "open_images=$OPEN_IMAGES")
}

# The shared root's certificate: CERTIFICATE_ARN, one already in ACM (DevOps's, D310), or else the one ../registry
# requests (D294); its ARN, or empty.
certificate_arn() {
  [ -z "$CERTIFICATE_ARN" ] || { echo "$CERTIFICATE_ARN"; return 0; }
  tf_init registry
  own_certificate_arn
}

own_certificate_arn() {  # the certificate ../registry requested, from its state (initialized); empty if none
  tf registry output -raw certificate_arn 2>/dev/null || true
}

# CERTIFICATE_ARN (D310): a certificate in ACM in this environment's region and account, since a load balancer takes
# only one of its own. Whether it's issued and covers DOMAIN_NAME, certificate_issued checks in ACM.
check_certificate_arn() {
  [ -n "$CERTIFICATE_ARN" ] || return 0
  [[ "$CERTIFICATE_ARN" =~ ^arn:aws:acm:([a-z0-9-]+):([0-9]{12}):certificate/[0-9a-f-]+$ ]] ||
    die "CERTIFICATE_ARN must be a certificate's ARN in ACM (arn:aws:acm:<region>:<account>:certificate/<id>), in $(settings_home)."
  [ "${BASH_REMATCH[1]}" = "$AWS_REGION" ] ||
    die "CERTIFICATE_ARN is a certificate in ${BASH_REMATCH[1]}: the load balancer takes only one in $AWS_REGION."
  [ -z "$ACCOUNT_ID" ] || [ "${BASH_REMATCH[2]}" = "$ACCOUNT_ID" ] ||
    die "CERTIFICATE_ARN is a certificate in another account: the load balancer takes only one in its own ($ACCOUNT_ID)."
}

certificate_covers() {  # certificate_covers NAME CERTIFICATE_NAME...: one of the names is NAME, or a wildcard for it
  local name="$1" one
  shift
  for one in "$@"; do
    [ "$one" != "$name" ] || return 0
    # A wildcard covers one label: *.example.edu covers media.example.edu, not a.media.example.edu
    case "$one" in '*.'*) [ "$name" = "${name#*.}" ] || [ "${one#\*.}" != "${name#*.}" ] || return 0 ;; esac
  done
  return 1
}

# A shared environment's certificate is issued only once DevOps has added its validation record (D294, TQ4). Until
# then, say which record, and stop before the shared root. CERTIFICATE_ARN's must already be issued, for DOMAIN_NAME.
certificate_issued() {  # fails, after printing its validation record, while the certificate isn't issued
  local arn status names
  if [ -n "$CERTIFICATE_ARN" ]; then
    status="$(aws_ acm describe-certificate --certificate-arn "$CERTIFICATE_ARN" --query Certificate.Status --output text)" ||
      die "Couldn't read the certificate CERTIFICATE_ARN names (above): is it in ACM in $AWS_REGION, in this account?"
    [ "$status" = ISSUED ] ||
      die "The certificate CERTIFICATE_ARN names is $status, not ISSUED: DevOps, whose certificate it is, can say why."
    # read -a, not $(...) unquoted: a wildcard's * must not be expanded as a file name
    read -r -a names <<< "$(aws_ acm describe-certificate --certificate-arn "$CERTIFICATE_ARN" \
      --query 'Certificate.SubjectAlternativeNames' --output text)"
    certificate_covers "$DOMAIN_NAME" ${names[@]+"${names[@]}"} ||
      die "The certificate CERTIFICATE_ARN names is for ${names[*]:-no name}, not $DOMAIN_NAME (DOMAIN_NAME)."
    return 0
  fi
  arn="$(own_certificate_arn)"
  [ -n "$arn" ] || die "No certificate for $DOMAIN_NAME in ../registry's state. Run the deploy again."
  status="$(aws_ acm describe-certificate --certificate-arn "$arn" --query Certificate.Status --output text)"
  [ "$status" = ISSUED ] && return 0
  echo
  echo "The certificate for $DOMAIN_NAME is $status. DevOps adds this record in campus DNS, once (ACM renews it after):"
  aws_ acm describe-certificate --certificate-arn "$arn" \
    --query 'Certificate.DomainValidationOptions[0].ResourceRecord.[Type,Name,Value]' --output text
  return 1
}

need_certificate() {
  certificate_issued ||
    die "Run ./serena aws deploy again once the record is in DNS and the certificate is ISSUED. Nothing else was changed."
}

# TQ8: ./serena aws deploys a shared environment only while it uses only the simulator (stage 2's first phase, D300).
# With a real CollectionSpace the pipeline deploys it (D268); by hand only as a break-glass deploy (D276).
need_break_glass() {
  local typed why=""
  if [ "$ROOT" = shared ] && [ "$SIMULATED_CSPACE" != true ]; then
    why="'$ENV' is a shared environment with real data: the pipeline deploys it (D268)."
  elif has_pipeline; then
    why="'$ENV' has a deploy pipeline (pipeline-$ENV-…): it deploys it (DP13)."
  fi
  [ -n "$why" ] || return 0
  echo
  echo "$why"
  echo "Deploy it from here only if the pipeline can't, as a break-glass deploy (D276), signed in with the break-glass"
  echo "permission set and following the recovery runbook; CloudTrail records it."
  read -r -p "Type 'break glass' to go ahead: " typed
  [ "$typed" = "break glass" ] || die "Stopped; nothing was deployed."
}

registry_vars() {  # after tf_init registry
  local domain
  REGISTRY_VARS=(-var "account_id=$ACCOUNT_ID" -var "region=$AWS_REGION" -var "env_name=$SERENA_ENV_NAME" -var "simulated_cspace=$SIMULATED_CSPACE")
  [ "$ROOT" = shared ] || return 0
  domain="$(registry_domain)" || exit 1
  REGISTRY_VARS+=(-var "domain_name=$domain")
}

# The name ../registry requests a certificate for: DOMAIN_NAME, or none with CERTIFICATE_ARN (D310). Its own is then
# deleted, but only once the load balancer no longer uses it, since ACM refuses to delete a certificate in use: the
# deploy that moves the listener to CERTIFICATE_ARN keeps it, and the next deploy deletes it. It is kept under the name
# it was issued for, which DOMAIN_NAME may no longer be (an environment moving to a name CERTIFICATE_ARN covers): a
# new name would replace it, and the replacement would try to delete it while the listener still uses it.
registry_domain() {
  local own in_use name
  [ -n "$CERTIFICATE_ARN" ] || { echo "$DOMAIN_NAME"; return 0; }
  own="$(own_certificate_arn)"
  [ -n "$own" ] || return 0
  in_use="$(aws_ acm describe-certificate --certificate-arn "$own" --query 'length(Certificate.InUseBy)' --output text)" ||
    in_use=0   # gone, or unreadable: if it is still in use, ACM refuses the delete and the apply stops
  [ "$in_use" != 0 ] || return 0
  name="$(aws_ acm describe-certificate --certificate-arn "$own" --query Certificate.DomainName --output text)" ||
    die "Couldn't read the name of Serena's own certificate, which the load balancer still uses."
  echo "Note: the load balancer still uses Serena's own certificate. This deploy moves it to CERTIFICATE_ARN's, and the" >&2
  echo "next deploy deletes Serena's own (D310)." >&2
  echo "$name"
}

approve() { [ "${SERENA_AWS_YES:-}" = 1 ] && echo "-auto-approve" || true; }

applied() {  # applied OUTPUT: a value the app was last applied with; empty if never applied or not an output then
  local v
  v="$(tf "$ROOT" output -raw "$1" 2>/dev/null || true)"
  case "$v" in *"No outputs"*|*Warning*|*"not found"*|*Error*) v="" ;; esac
  echo "$v"
}

need_deployed() {
  IMAGE="$(applied image_uri)"
  [ -n "$IMAGE" ] || die "'$ENV' isn't deployed (./serena aws deploy)."
}

# A museum's servability, recalls and cached files belong to the CollectionSpace server it was deployed for (the
# CSIDs are that server's), so a deployed museum's server never changes. A museum can be added. One can be removed
# only where data isn't protected, and when its name is typed: its bucket (its cached files) and secrets go with it.
check_museums() {  # check_museums ask|look: ask = this command applies (removing asks first); look = plan only
  local deployed museum url now removed="" ok
  REMOVED_MUSEUMS=""
  deployed="$(applied museums)"
  [ -n "$deployed" ] || return 0   # never deployed: nothing to check
  for museum in $(museum_names "$deployed"); do
    url="$(server_of "$museum" "$deployed")"
    if now="$(server_of "$museum")"; then
      [ "$now" = "$url" ] && continue
      # From the simulator to a real server is allowed (November 5, 2026): the simulator's records are synthetic, its
      # servability rows are replaced by the museum's first ETL list, and its cached files are keyed by Blob CSIDs a
      # real CollectionSpace doesn't have. Any other change of server still stops.
      if [ "$url" = "$(sim_url)/$museum" ]; then
        echo "$museum moves from the simulator to $now: its synthetic rows stay until its first ETL list replaces them."
        continue
      fi
      echo "'$ENV' was deployed with $museum on $url, but its settings now say $now." >&2
      echo "$museum's servability, recalls and cached files refer to records on the first." >&2
      die "Stopped; nothing was changed. Put the setting back; or run ./serena aws destroy first (it deletes Serena's data);
or deploy the new server as another environment: a different SERENA_ENV_NAME in $LOCAL."
    fi
    removed="$removed $museum"
  done
  for museum in $(museum_names); do
    server_of "$museum" "$deployed" >/dev/null || echo "Adding the museum $museum ($(server_of "$museum"))."
  done
  REMOVED_MUSEUMS="${removed# }"
  for museum in $removed; do
    [ "$PROTECT_DATA" != true ] ||
      die "Stopped; nothing was changed. '$ENV' protects its data (PROTECT_DATA=true), so $museum can't be removed."
    echo "$museum is no longer in the settings. Removing it deletes its bucket (every file Serena cached for it) and its"
    echo "secrets. Its rows stay in the tables, unused."
    if [ "$1" != ask ]; then
      if [ "$IN_BUILD" = true ]; then echo "(The reviewer approves it with this plan.)"
      else echo "(./serena aws deploy asks before removing it.)"
      fi
      continue
    fi
    read -r -p "Type the museum's name ($museum) to remove it: " ok || ok=""
    [ "$ok" = "$museum" ] || die "Stopped; nothing was changed."
  done
}

# ---- secrets (secrets.tf; the formats are in backend/serena/config.py) -----------------------------------------------
secret_id() {  # secret_id cspace|etl-tokens|portal-signing-key|staff-key-PORTAL MUSEUM
  echo "$NAME/$2/$1"
}

secret_versions() {  # secret_versions ID: how many versions it has ("" if it doesn't exist); never reads its value
  aws_ secretsmanager describe-secret --secret-id "$1" --query 'length(keys(VersionIdsToStages || `{}`))' --output text 2>/dev/null || true
}

secret_changed() {  # secret_changed ID: the day it last changed
  aws_ secretsmanager describe-secret --secret-id "$1" --query LastChangedDate --output text 2>/dev/null | cut -c1-10
}

put_secret() {  # put_secret ID: stores what comes on standard input (never an argument: not in the process list)
  aws_ secretsmanager put-secret-value --secret-id "$1" --secret-string file:///dev/stdin >/dev/null
}

need_secret() {  # need_secret ID
  [ -n "$(secret_versions "$1")" ] || die "No secret $1 yet. ./serena aws deploy creates it; then run this again."
}

# A rotation: the new value becomes "current" and the old current "previous", so both work until the next rotation
# (backend/serena/tokens.py, signed_links.py). The old value goes from the AWS CLI into python3 and back, never shown.
# rotate ID NEW-JSON-VALUE-ON-STDIN: prints nothing.
rotate() {
  local id="$1" old
  old="$(aws_ secretsmanager get-secret-value --secret-id "$id" --query SecretString --output text 2>/dev/null || echo '{}')"
  OLD="$old" python3 -c '
import json, os, sys
try:
    old = json.loads(os.environ["OLD"])
except ValueError:
    old = {}
new = json.load(sys.stdin)
print(json.dumps({"current": new, "previous": old.get("current") if isinstance(old, dict) else None}))' | put_secret "$id"
}

new_token() { python3 -c 'import secrets; print(secrets.token_urlsafe(32))'; }

# etl_reader ID: the role the token secret's policy lets read it (secrets.tf; D275, DP15); empty if none. Never reads
# the value.
etl_reader() {
  aws_ secretsmanager get-resource-policy --secret-id "$1" --query ResourcePolicy --output text 2>/dev/null |
    python3 -c 'import json, sys
try:
    print(json.load(sys.stdin)["Statement"][0]["Principal"]["AWS"])
except (ValueError, KeyError, IndexError, TypeError):
    pass' || true
}

etl_token() {  # etl_token MUSEUM [quiet|--show]
  local id token reader
  id="$(secret_id etl-tokens "$1")"
  need_secret "$id"
  reader="$(etl_reader "$id")"
  token="$(new_token)"
  printf '"%s"' "$token" | rotate "$id"
  [ "${2:-}" = quiet ] && return 0
  if [ -n "$reader" ] && [ "${2:-}" != --show ]; then
    echo "$1's new ETL token is stored in $id, and not shown: $1's ETL server reads it itself, with the role"
    echo "$reader (ETL_READER_ROLE_ARNS)."
    echo "Its previous token keeps working until the next ./serena aws etl-token $1. Serena reads the new one within 5"
    echo "minutes. To check that the ETL server uses the new one, see that its next refresh's ETL calls used Serena's"
    echo "current token (the admin app's audit log, which_key)."
    echo "For a token file instead: ./serena aws etl-token $1 --show"
    return 0
  fi
  [ -z "$reader" ] ||
    echo "Note: $1's ETL server can read its token itself, with the role $reader; this one is for a token file."
  echo "$1's new ETL token, stored in $id. Copy it now into the ETL's token file for $1; it isn't shown again:"
  echo
  echo "  $token"
  echo
  echo "Its previous token keeps working until the next ./serena aws etl-token $1. Serena reads the new one within 5 minutes."
}

portal_key() {  # portal_key MUSEUM [quiet]
  local id key kid
  signed_museum "$1" || die "$1 doesn't allow signed access (backend/serena/museums/$1.yaml), so it has no portal key."
  id="$(secret_id portal-signing-key "$1")"
  need_secret "$id"
  key="$(new_token)" kid="$1-$(date -u +%Y%m%d%H%M%S)"
  printf '{"kid":"%s","key":"%s"}' "$kid" "$key" | rotate "$id"
  [ "${2:-}" = quiet ] && return 0
  echo "$1's new signing key for signed links, stored in $id. Give both to the portal now; they aren't shown again:"
  echo
  echo "  key ID: $kid"
  echo "  key:    $key"
  echo
  echo "Links signed with the previous key keep working until the next ./serena aws portal-key $1."
}

# A portal's key for staff links (design: Internal images for signed-in staff; MON-129), in portal_key's form.
staff_key() {  # staff_key MUSEUM PORTAL [quiet]
  local id key kid ok
  case " $STAFF_KEYS " in *" $1/$2 "*) ;; *)
    die "$1 has no portal '$2' in STAFF_PORTALS ($(settings_home)). Its portals there: $(portals_of "$1" | paste -sd' ' - | grep . || echo none)" ;;
  esac
  id="$(secret_id "staff-key-$2" "$1")"
  need_secret "$id"
  if [ "${3:-}" != quiet ] && [ "$(secret_versions "$id")" = 0 ]; then
    echo "This is $2's first staff key for $1 in '$ENV'. Once $2 signs links with it, everyone it signs in as staff can"
    echo "see every internal image of $1: those that aren't public, are restricted or were recalled."
    read -r -p "Type the museum's name ($1) to go ahead: " ok || ok=""
    [ "$ok" = "$1" ] || die "Stopped; nothing was changed."
  fi
  key="$(new_token)" kid="$1-$2-$(date -u +%Y%m%d%H%M%S)"
  printf '{"kid":"%s","key":"%s"}' "$kid" "$key" | rotate "$id"
  [ "${3:-}" = quiet ] && return 0
  echo "$2's new key for $1's staff links, stored in $id. Give both to the portal now; they aren't shown again:"
  echo
  echo "  key ID: $kid"
  echo "  key:    $key"
  echo
  echo "Serena accepts it within 5 minutes. Links signed with the previous key keep working until the next"
  echo "./serena aws staff-key $1 $2."
}

# As devtools/staff_link.py does on the local stack: signed with the museum's first portal's current key, for a
# synthetic person. With the simulator only, so nobody makes a link to a museum's real internal image here.
staff_link() {  # staff_link PATH
  local museum portal id
  [ "$SIMULATED_CSPACE" = true ] ||
    die "'$ENV' uses a real CollectionSpace: only a portal makes staff links there."
  [[ "${1:-}" =~ ^/([a-z]+)/staffimages/blobs/[A-Za-z0-9/-]+$ ]] ||
    die "./serena aws staff-link /<museum>/staffimages/blobs/<blob CSID>/derivatives/<derivative>/content"
  museum="${BASH_REMATCH[1]}"
  portal="$(portals_of "$museum" | sort | head -1)"
  [ -n "$portal" ] || die "$museum has no portal in STAFF_PORTALS ($(settings_home))."
  id="$(secret_id "staff-key-$portal" "$museum")"
  aws_ secretsmanager get-secret-value --secret-id "$id" --query SecretString --output text |
    MUSEUM="$museum" LINK_PATH="$1" BASE="$(app_url)" python3 -c '
import base64, hashlib, hmac, json, os, sys, time
def code(key, text):
    return base64.urlsafe_b64encode(hmac.new(key.encode(), text.encode(), hashlib.sha256).digest()).decode().rstrip("=")
key = json.load(sys.stdin)["current"]
museum, path = os.environ["MUSEUM"], os.environ["LINK_PATH"]
exp, uid = str(int(time.time()) + 60), code("local-only-synthetic", "synthetic-staff-member")
sig = code(key["key"], "\n".join(("v2", "staff", museum, path.split("/staffimages/", 1)[1], exp, uid)))
print("%s%s?exp=%s&uid=%s&kid=%s&sig=%s" % (os.environ["BASE"], path, exp, uid, key["kid"], sig))'
}

json_string() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'; }  # printf is a builtin: not in the process list

cspace_secret() {  # cspace_secret MUSEUM
  local museum="$1" id user="" password="" again=""
  [ "$SIMULATED_CSPACE" = false ] ||
    die "'$ENV' uses the simulated CollectionSpace: ./serena aws deploy has set its account to the simulator's own."
  id="$(secret_id cspace "$museum")"
  need_secret "$id"
  echo "$museum's read-only CollectionSpace service account on $(server_of "$museum"), for Serena's fetches and the light check."
  echo "What you type goes to AWS Secrets Manager ($id). It isn't shown, saved on this computer or logged."
  printf "Its user name: "; IFS= read -r user
  printf "Its password (not shown): "; IFS= read -rs password; echo
  printf "The password again: "; IFS= read -rs again; echo
  [ -n "$user" ] && [ -n "$password" ] || die "Nothing was changed: the user name and the password are both needed."
  [ "$password" = "$again" ] || die "Nothing was changed: the two passwords differ."
  printf '{"username":"%s","password":"%s"}' "$(json_string "$user")" "$(json_string "$password")" | put_secret "$id"
  password="" again=""
  echo "Saved. Serena uses it within 5 minutes; no deploy or restart is needed."
}

# With the simulator, deploy sets each museum's secrets once: the simulator's account (serena/serena, synthetic, in
# the fakecspace package), a random ETL token (the fake ETL reads it itself) and, for a museum with signed access,
# a random portal key, and for each portal in STAFF_PORTALS a random staff key. Nothing is shown.
sim_secrets() {
  local museum entry
  for museum in $(museum_names); do
    [ "$(secret_versions "$(secret_id cspace "$museum")")" != 0 ] ||
      printf '{"username":"serena","password":"serena"}' | put_secret "$(secret_id cspace "$museum")"
    [ "$(secret_versions "$(secret_id etl-tokens "$museum")")" != 0 ] || etl_token "$museum" quiet
    ! signed_museum "$museum" || [ "$(secret_versions "$(secret_id portal-signing-key "$museum")")" != 0 ] ||
      portal_key "$museum" quiet
  done
  for entry in $STAFF_KEYS; do
    [ "$(secret_versions "$(secret_id "staff-key-${entry#*/}" "${entry%%/*}")")" != 0 ] ||
      staff_key "${entry%%/*}" "${entry#*/}" quiet
  done
}

# ---- image delivery: the CloudFront signing key (D200; terraform/modules/files/delivery.tf, core/secrets.tf) ------
# The private key goes from openssl straight into the secret, first as its AWSPENDING version; the public keys (the
# current one and the one before it) go into an SSM parameter that Terraform reads, so CloudFront's key group trusts
# both. Once Terraform has applied, the pending key becomes the secret's current value with the key ID CloudFront gave
# it, and the app signs with it within 5 minutes. A rotation never breaks a URL already handed out: the previous key
# stays trusted until the next rotation (a URL lives 30 minutes at most, so don't rotate twice within 30 minutes).
cdn_secret() { echo "$NAME/cloudfront-signing-key"; }
cdn_param() { echo "/$NAME/cloudfront-public-keys"; }

cdn_keys_exist() {  # true once the first public key is in SSM (Terraform then reads it and delivers files)
  aws_ ssm get-parameter --name "$(cdn_param)" --query Parameter.Name --output text >/dev/null 2>&1 && echo true || echo false
}

cdn_key_names() {  # the trusted keys' names, oldest first, one per line
  aws_ ssm get-parameter --name "$(cdn_param)" --query Parameter.Value --output text 2>/dev/null |
    python3 -c 'import json, sys; [print(k["name"]) for k in json.load(sys.stdin)]' 2>/dev/null || true
}

# The secret's very first version also gets AWSCURRENT, whatever label it's given (Secrets Manager's rule), so a pending
# key is found by its AWSPENDING label alone.
pending_version() {  # the signing key secret's version labeled AWSPENDING; "" if none
  aws_ secretsmanager describe-secret --secret-id "$(cdn_secret)" --output json 2>/dev/null | python3 -c '
import json, sys
try:
    stages = json.load(sys.stdin).get("VersionIdsToStages") or {}
except ValueError:
    stages = {}
print(next((v for v, s in stages.items() if "AWSPENDING" in s), ""))'
}

apply_again() {  # apply with the running images and settings (no prompt for a change cdn-key or deploy started)
  app_vars "$(applied image_uri)" "$(was_running)" "$(applied devtools_image_uri)"
  # shellcheck disable=SC2046
  tf "$ROOT" apply -input=false $(approve) "${TF_VARS[@]}"
}

cdn_key() {  # a new signing key: made, trusted by CloudFront (Terraform), then used
  need_secret "$(cdn_secret)"
  if [ -n "$(pending_version)" ]; then
    echo "A new signing key is already waiting for CloudFront to trust it (an earlier cdn-key didn't finish): applying."
  else
    make_cdn_key
    echo "Terraform now adds it to the key group CloudFront trusts (a few minutes)."
  fi
  apply_again
  finish_cdn_key
}

# In an environment with a pipeline (DP12), cdn-key applies nothing: it makes the key and stops; the next pipeline
# run has CloudFront trust it; cdn-key again then has the app sign with it. A first key isn't used until then (the
# app answers with the unavailable image: delivery isn't set up).
cdn_key_pipeline() {
  need_secret "$(cdn_secret)"
  if [ -n "$(pending_version)" ]; then
    finish_cdn_key pipeline
    return 0
  fi
  make_cdn_key
  echo "Next: run the deploy pipeline for '$ENV' (Actions › Deploy), which has CloudFront trust it; then"
  echo "./serena aws cdn-key --env $ENV again, which has the app sign with it."
}

make_cdn_key() {  # a new key pair: the private key as the secret's pending version, the public key in SSM
  local id version name public keys
  id="$(cdn_secret)"
  command -v openssl >/dev/null || die "openssl isn't installed."
  name="$NAME-$(date -u +%Y%m%d%H%M%S)"
  version="$(python3 -c 'import uuid; print(uuid.uuid4())')"
  echo "Making the CloudFront signing key $name. Its private key goes straight to AWS Secrets Manager ($id)."
  openssl genrsa 2048 2>/dev/null |
    KEY_NAME="$name" python3 -c 'import json, os, sys; print(json.dumps({"name": os.environ["KEY_NAME"], "private_key": sys.stdin.read()}))' |
    aws_ secretsmanager put-secret-value --secret-id "$id" --client-request-token "$version" --version-stages AWSPENDING \
      --secret-string file:///dev/stdin >/dev/null
  public="$(aws_ secretsmanager get-secret-value --secret-id "$id" --version-id "$version" --query SecretString --output text |
    python3 -c 'import json, sys; sys.stdout.write(json.load(sys.stdin)["private_key"])' | openssl rsa -pubout 2>/dev/null || true)"
  case "$public" in
    "-----BEGIN PUBLIC KEY-----"*) ;;
    *) aws_ secretsmanager update-secret-version-stage --secret-id "$id" --version-stage AWSPENDING --remove-from-version-id "$version" >/dev/null || true
       die "openssl couldn't make the key pair; nothing was changed." ;;
  esac
  keys="$(aws_ ssm get-parameter --name "$(cdn_param)" --query Parameter.Value --output text 2>/dev/null || echo '[]')"
  KEYS="$keys" KEY_NAME="$name" PUBLIC="$public" python3 -c '
import json, os
old = json.loads(os.environ["KEYS"])
print(json.dumps(old[-1:] + [{"name": os.environ["KEY_NAME"], "public_key": os.environ["PUBLIC"] + "\n"}]))' |
    aws_ ssm put-parameter --name "$(cdn_param)" --type String --overwrite --value file:///dev/stdin >/dev/null
}

finish_cdn_key() {  # [pipeline] the pending key becomes the one the app signs with, once CloudFront trusts it
  local id version name key_id
  id="$(cdn_secret)"
  version="$(pending_version)"
  [ -n "$version" ] || return 0
  name="$(aws_ secretsmanager get-secret-value --secret-id "$id" --version-id "$version" --query SecretString --output text |
    python3 -c 'import json, sys; print(json.load(sys.stdin).get("name", ""))')"
  key_id="$(tf "$ROOT" output -json cdn_key_ids 2>/dev/null |
    KEY_NAME="$name" python3 -c 'import json, os, sys; print(json.load(sys.stdin).get(os.environ["KEY_NAME"], ""))' 2>/dev/null || true)"
  if [ -z "$key_id" ]; then
    if [ "${1:-}" = pipeline ]; then
      echo "The new signing key $name isn't trusted by CloudFront yet: run the deploy pipeline for '$ENV', then"
      echo "./serena aws cdn-key --env $ENV again to finish."
    else
      echo "The new signing key $name isn't trusted by CloudFront yet: run ./serena aws deploy (or cdn-key) again"
      echo "to finish."
    fi
    return 0
  fi
  aws_ secretsmanager get-secret-value --secret-id "$id" --version-id "$version" --query SecretString --output text |
    KEY_ID="$key_id" python3 -c 'import json, os, sys; v = json.load(sys.stdin); print(json.dumps({"key_pair_id": os.environ["KEY_ID"], "private_key": v["private_key"]}))' |
    put_secret "$id"
  # Moving AWSCURRENT to the new version may already have taken AWSPENDING off the old one.
  [ -z "$(pending_version)" ] ||
    aws_ secretsmanager update-secret-version-stage --secret-id "$id" --version-stage AWSPENDING --remove-from-version-id "$version" >/dev/null
  echo "Serena signs the museums' files with $name within 5 minutes."
  [ "$(cdn_key_names | wc -l)" -lt 2 ] ||
    echo "The key before it stays trusted until the next ./serena aws cdn-key."
}

# ---- alert email (D201; deploy/terraform/modules/core/alerts.tf) -----------------------------------------------------
# AWS emails ALERT_EMAIL a link. Confirming it here, instead of by a click, makes unsubscribing need an AWS sign-in, so
# no one on a mailing list can unsubscribe everyone by accident.
confirm_alerts() {
  look; need_deployed
  local topic email link
  topic="$(applied alert_topic_arn)" email="$(applied alert_email)"
  [ -n "$topic" ] || die "'$ENV' has no alert topic yet: ./serena aws deploy."
  [ -n "$email" ] || die "No address is subscribed: set ALERT_EMAIL=\"<address>\" in $LOCAL, then ./serena aws deploy."
  if [ "$(alert_subscription)" = confirmed ]; then
    echo "Already confirmed: alerts and alarms go to $email. Nothing to do."; return 0
  fi
  echo "AWS emailed $email a link to confirm the subscription. Don't click it: copy the link and paste it here."
  printf "The link: "; IFS= read -r link
  # The request goes in a file only we can read, not on the command line (where ps would show the token). Not
  # file:///dev/stdin: the AWS CLI on macOS reads nothing from a pipe there ("Invalid JSON received").
  local request
  request="$(umask 077 && mktemp)" || die "Couldn't make a temporary file."
  LINK="$link" TOPIC="$topic" python3 -c '
import json, os, sys
from urllib.parse import parse_qs, urlparse
query = parse_qs(urlparse(os.environ["LINK"].strip()).query)
topic, token = query.get("TopicArn", [""])[0], query.get("Token", [""])[0]
if topic != os.environ["TOPIC"] or not token:
    sys.exit("That is not the confirmation link for this environment\x27s alert topic. Nothing was changed.")
print(json.dumps({"TopicArn": topic, "Token": token, "AuthenticateOnUnsubscribe": "true"}))' >"$request" ||
    { rm -f "$request"; exit 1; }
  if ! aws_ sns confirm-subscription --cli-input-json "file://$request" >/dev/null; then
    rm -f "$request"
    # Confirmed meanwhile (the same link pasted twice, or confirmed elsewhere): AWS refuses the link, but all is well.
    [ "$(alert_subscription)" != confirmed ] || { echo "Already confirmed: alerts and alarms go to $email."; return 0; }
    die "Not confirmed. AWS's link expires after 3 days: for a new one, remove ALERT_EMAIL, deploy, put it back and deploy again."
  fi
  rm -f "$request"
  echo "Confirmed: alerts and alarms now go to $email; unsubscribing needs an AWS sign-in."
}

# ---- commands -----------------------------------------------------------------------------------------------------
prepare() { load_env; check_account; need_terraform; ensure_state_bucket; }

# For commands that only look: no state bucket means nothing was ever deployed, and nothing is created.
look() {
  load_env; check_account; need_terraform
  aws_ s3api head-bucket --bucket "$STATE_BUCKET" >/dev/null 2>&1 || { echo "'$ENV' isn't deployed (./serena aws deploy)."; exit 0; }
  tf_init "$ROOT"
}

app_url() { applied url; }  # empty while a first deploy hasn't finished

# UC Berkeley's data stays in UC Berkeley's AWS accounts (decided October 29, 2026). An environment with a real
# CollectionSpace (production or QA: Lyrasis's QA tenants hold a copy of production's database) copies the museums'
# files into its account, so every deploy of one shows the rule and waits for the person deploying to type the
# account's number. With the simulator, nothing is asked.
acknowledge_real_data() {
  [ "$SIMULATED_CSPACE" != true ] || return 0
  local typed
  echo
  echo "WARNING: '$ENV' uses a real CollectionSpace: $(museum_names | tr '\n' ' ')"
  echo "Serena copies UC Berkeley museum data (images, documents and their identifiers) into AWS account $ACCOUNT_ID."
  echo "UC Berkeley data, from production or QA, is allowed only in a UC Berkeley AWS account, never in a personal one."
  read -r -p "If $ACCOUNT_ID is a UC Berkeley account, type its number to go ahead: " typed
  [ "$typed" = "$ACCOUNT_ID" ] || die "Stopped; nothing was deployed."
  echo
}

deploy() {
  load_env; check_account; need_break_glass; acknowledge_real_data
  [ "$ROOT" = shared ] || ensure_allowlist
  need_terraform
  command -v docker >/dev/null || die "Docker isn't installed or isn't on the PATH."
  docker info >/dev/null 2>&1 || die "Docker isn't running. Start Docker Desktop and try again."
  ensure_state_bucket
  tf_init "$ROOT"; check_museums ask   # before building anything
  local tag repo registry image devtools_image="" url code museum _try
  tag="$(git rev-parse --short HEAD 2>/dev/null || echo nogit)"
  [ -z "$(git status --porcelain 2>/dev/null)" ] || tag="$tag-dirty"
  tag="$tag-$(date -u +%Y%m%d%H%M%S)"

  echo "== 1/3 Image repositories"
  tf_init registry
  registry_vars
  tf registry apply -input=false -auto-approve "${REGISTRY_VARS[@]}"
  repo="$(tf registry output -raw repository_url)"
  [ "$ROOT" != shared ] || need_certificate
  registry="${repo%%/*}"
  image="$repo:$tag"

  echo "== 2/3 Image $image (linux/arm64)"
  docker build --pull --platform linux/arm64 -f deploy/Dockerfile -t "$image" .
  # The registry's short-lived token goes straight from the AWS CLI to Docker; it is never shown or saved here.
  aws_ ecr get-login-password | docker login --username AWS --password-stdin "$registry" >/dev/null
  docker push "$image"
  if [ "$SIMULATED_CSPACE" = true ]; then
    devtools_image="$(tf registry output -raw devtools_repository_url):$tag"
    echo "== 2/3 The simulator's and fake ETL's image $devtools_image (linux/arm64)"
    # The base image from ECR Public's copy of the Docker official image, as deploy/Dockerfile's (no Docker Hub limits
    # on a shared address). Here only: CI and the local stack build backend/Dockerfile from Docker Hub (CI through
    # Google's mirror of it), since ECR Public refuses GitHub's shared runners ("429 Data limit exceeded"). A named
    # build context replaces the image its FROM names, so the Dockerfile (and Dependabot's updates to it) stays as it is.
    docker build --pull --platform linux/arm64 --build-context "$(devtools_base)" \
      -f backend/Dockerfile -t "$devtools_image" backend
    docker push "$devtools_image"
  fi

  echo "== 3/3 Serena. Terraform shows its plan and asks before changing anything."
  echo "   The first time takes about 15-25 minutes (CloudFront); it finishes when the app and the worker are running."
  echo "   If a task can't start, ./serena aws logs web (or worker) shows why."
  app_vars "$image" true "$devtools_image"
  # shellcheck disable=SC2046
  tf "$ROOT" apply -input=false $(approve) "${TF_VARS[@]}"
  [ "$SIMULATED_CSPACE" = false ] || sim_secrets
  finish_cdn_key   # a rotation an earlier cdn-key didn't finish
  if [ "$(cdn_keys_exist)" = false ]; then
    echo "== Image delivery: the first CloudFront signing key. Terraform shows a second, smaller plan."
    cdn_key
  fi

  url="$(app_url)"
  echo "$url" > "$URL_FILE"
  # A new CloudFront address can answer 403 or fail for a few minutes while it reaches every edge location.
  printf 'Checking %s/health ' "$url"
  for _try in $(seq 1 24); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$url/health" || true)"
    [ "$code" = 200 ] && break
    printf '.'; sleep 5
  done
  echo
  echo "$ENV_LABEL is up: $url   (the admin app: $url/admin/)"
  if [ "$code" != 200 ] && [ "$ROOT" = shared ]; then
    echo "Note: $url/health answers $code. The DNS record (DevOps's, or yours in a rehearsal) must point $DOMAIN_NAME"
    echo "at $(applied load_balancer_dns_name), not at an earlier load balancer,"
    echo "and this computer's address must be in ADMIN_CIDRS (or another list the load balancer admits)."
  elif [ "$code" != 200 ]; then
    echo "Note: $url/health still answers $code after 2 minutes. If it's 403, your address may have changed: ./serena aws allow-my-ip"
  fi
  [ -z "$ALERT_EMAIL" ] || [ "$(alert_subscription)" != pending ] ||
    echo "Next: ./serena aws confirm-alerts   (AWS emailed $ALERT_EMAIL a link; paste it there, don't click it)"
  if [ "$SIMULATED_CSPACE" = true ]; then
    echo "It uses the simulated CollectionSpace (sign in to the admin app as admin/admin). A daily refresh:"
    for museum in $(museum_names); do echo "  ./serena aws etl $museum"; done
    echo "The simulator's records are lost whenever it restarts (a pause, a deploy); Serena keeps its tables and files."
  else
    for museum in $(museum_names); do
      [ "$(secret_versions "$(secret_id cspace "$museum")")" != 0 ] ||
        echo "Next: ./serena aws cspace-secret $museum   (its read-only CollectionSpace account isn't set yet)"
      [ "$(secret_versions "$(secret_id etl-tokens "$museum")")" != 0 ] ||
        echo "Next: ./serena aws etl-token $museum       (the ETL can't call Serena until it has one)"
    done
  fi
}

devtools_base() {  # the --build-context that takes backend/Dockerfile's base image from ECR Public (see deploy)
  local base
  base="$(awk 'toupper($1) == "FROM" { print $2; exit }' backend/Dockerfile)"
  case "$base" in
    */*|"") die "backend/Dockerfile's base image ($base) isn't a Docker official image; update deploy/aws.sh." ;;
  esac
  echo "$base=docker-image://public.ecr.aws/docker/library/$base"
}

was_running() {  # true unless the environment is paused
  [ "$(applied running)" = false ] && echo false || echo true
}

plan() {
  look; need_deployed; check_museums look
  app_vars "$IMAGE" "$(was_running)" "$(applied devtools_image_uri)"
  tf "$ROOT" plan -input=false "${TF_VARS[@]}"
}

# Apply again with the running images: for a changed setting (pause, resume, the allowlist).
reapply() {  # reapply RUNNING
  prepare; need_break_glass; tf_init "$ROOT"; need_deployed; check_museums ask
  app_vars "$IMAGE" "$1" "$(applied devtools_image_uri)"
  # shellcheck disable=SC2046
  tf "$ROOT" apply -input=false $(approve) "${TF_VARS[@]}"
}

secret_line() {  # secret_line LABEL ID FIX
  case "$(secret_versions "$2")" in
    "") echo "    $1: no secret yet (the next ./serena aws deploy creates it)" ;;
    0)  echo "    $1: NOT SET ($3)" ;;
    *)  echo "    $1: set, last changed $(secret_changed "$2")" ;;
  esac
}

alert_subscription() {  # confirmed, pending or none: the alert topic's subscription for the deployed alert email.
  # Only that address's: after ALERT_EMAIL changes, the old address's subscription can stay on the topic, pending for
  # up to 3 days, and must not hide the new one's state (nor, once confirmed elsewhere, stand in for it).
  local topic email arn
  topic="$(applied alert_topic_arn)" email="$(applied alert_email)"
  [ -n "$topic" ] && [ -n "$email" ] || { echo none; return 0; }
  case "$email" in *"'"*|*\\*) echo none; return 0 ;; esac   # not an address the query below can quote
  arn="$(aws_ sns list-subscriptions-by-topic --topic-arn "$topic" \
    --query "Subscriptions[?Endpoint=='$email'].SubscriptionArn | [0]" --output text 2>/dev/null || true)"
  case "$arn" in arn:*) echo confirmed ;; PendingConfirmation) echo pending ;; *) echo none ;; esac
}

etl_reader_line() {  # etl_reader_line MUSEUM: the role its ETL server reads its token with, and what that role's own
  # policy needs where it is in another account (deploy/README.md)
  local id reader arn key
  id="$(secret_id etl-tokens "$1")"
  reader="$(etl_reader "$id")"
  case " $ETL_READERS " in
    *" $1="*) [ -n "$reader" ] || { echo "    ETL server's role: in the settings, not deployed yet"; return 0; } ;;
    *) [ -z "$reader" ] || echo "    ETL server's role: $reader, no longer in the settings (deploy to remove it)"
       return 0 ;;
  esac
  arn="$(aws_ secretsmanager describe-secret --secret-id "$id" --query ARN --output text 2>/dev/null || true)"
  key="$(aws_ kms describe-key --key-id "alias/$NAME" --query KeyMetadata.Arn --output text 2>/dev/null || true)"
  echo "    ETL server's role: $reader reads the token itself"
  echo "      its own policy: secretsmanager:GetSecretValue on $arn,"
  echo "      kms:Decrypt on $key"
}

status() {
  look
  local url deployed museum portal services="web worker" redeploy="./serena aws deploy"
  echo "Environment: $ENV (account $ACCOUNT_ID, $AWS_REGION); Terraform state in s3://$STATE_BUCKET/serena/$SERENA_ENV_NAME/"
  [ "$SETTINGS" != ssm ] || echo "Settings: SSM, $(settings_where) (./serena aws settings show)"
  if has_pipeline; then
    echo "Deployed by: its pipeline (Actions › Deploy); ./serena aws deploy here is break-glass"
    redeploy="the deploy pipeline (Actions › Deploy)"
  fi
  IMAGE="$(applied image_uri)"
  [ -n "$IMAGE" ] || { echo "Not deployed (./serena aws deploy)."; return 0; }
  url="$(app_url)"
  case "$url" in https://*) echo "Address: $url" ;; *) echo "Address: none yet. The last deploy didn't finish; run ./serena aws deploy again." ;; esac
  echo "Image:   ${IMAGE##*:}"
  [ "$SIMULATED_CSPACE" = false ] || services="web worker fakecspace"
  # shellcheck disable=SC2086
  { aws_ ecs describe-services --cluster "$NAME" --services $services \
      --query "services[].[serviceName, join('', ['running ', to_string(runningCount), ' of ', to_string(desiredCount)])]" --output text 2>/dev/null || true; } |
  while IFS="$(printf '\t')" read -r name counts; do echo "  $name: $counts"; done
  if [ "$ROOT" = shared ]; then
    echo "Admitted addresses: Apache ${APACHE_CIDRS:-none}; ETL ${ETL_CIDRS:-none}; admin ${ADMIN_CIDRS:-none}"
    [ "$OPEN_IMAGES" = false ] || echo "Open images: anyone reaches the image paths and /health (D311)"
  else
    echo "Allowed addresses: $ALLOWED_CIDRS"
  fi
  if [ "$(applied delivery)" = true ]; then
    echo "Image delivery: on; signing keys trusted: $(cdn_key_names | tr '\n' ' ')(the newest signs)"
  else
    if [ "$redeploy" = "./serena aws deploy" ]; then
      echo "Image delivery: off (no signing key yet: ./serena aws deploy or cdn-key)"
    else
      echo "Image delivery: off (no signing key yet: ./serena aws cdn-key)"
    fi
  fi
  if [ -n "$(pending_version)" ]; then
    if [ "$redeploy" = "./serena aws deploy" ]; then echo "  A new signing key is waiting to be trusted: ./serena aws deploy"
    else echo "  A new signing key is waiting to be trusted: $redeploy, then ./serena aws cdn-key"
    fi
  fi
  case "$(alert_subscription)" in
    confirmed) echo "Alert email: $(applied alert_email)" ;;
    pending) echo "Alert email: $(applied alert_email), NOT CONFIRMED (./serena aws confirm-alerts)" ;;
    *) echo "Alert email: none (set ALERT_EMAIL in $(settings_home) and deploy)" ;;
  esac
  local firing
  firing="$(aws_ cloudwatch describe-alarms --alarm-name-prefix "$NAME-" --state-value ALARM --query 'MetricAlarms[].AlarmName' --output text 2>/dev/null || true)"
  [ "$(was_running)" = true ] && echo "Alarms: on${firing:+; firing: $firing}" || echo "Alarms: off while paused"
  echo "Dashboard: https://$AWS_REGION.console.aws.amazon.com/cloudwatch/home?region=$AWS_REGION#dashboards/dashboard/$NAME"
  deployed="$(applied museums)"   # what was deployed; the settings may have changed since
  echo "Museums:"
  for museum in $(museum_names "${deployed:-$MUSEUMS}"); do
    echo "  $museum: $(server_of "$museum" "${deployed:-$MUSEUMS}")"
    secret_line "CollectionSpace account" "$(secret_id cspace "$museum")" "./serena aws cspace-secret $museum"
    secret_line "ETL token" "$(secret_id etl-tokens "$museum")" "./serena aws etl-token $museum"
    [ "$ROOT" != shared ] || etl_reader_line "$museum"
    ! signed_museum "$museum" ||
      secret_line "portal signing key" "$(secret_id portal-signing-key "$museum")" "./serena aws portal-key $museum"
    for portal in $(portals_of "$museum"); do
      secret_line "staff key, $portal" "$(secret_id "staff-key-$portal" "$museum")" "no internal images for its staff; ./serena aws staff-key $museum $portal"
    done
  done
  [ -z "$deployed" ] || [ "$(printf '%s\n' $deployed | sort)" = "$(printf '%s\n' $MUSEUMS | sort)" ] ||
    echo "The settings list other museums or servers: ./serena aws plan shows the change."
}

# The fake ETL, once, inside the VPC (modules/simulator): it reaches the simulator and the internal load balancer
# directly, and reads the museum's ETL token itself. Its output is the task's log, printed when it ends.
etl() {  # etl MUSEUM [fake_etl options]
  local museum="${1:-}"; shift || true
  load_env
  [ "$SIMULATED_CSPACE" = true ] ||
    die "'$ENV' uses a real CollectionSpace: its servable lists come from the real ETL (Jira CSW-1027), not the fake one."
  need_museum "$museum" etl
  check_account; need_terraform; tf_init "$ROOT"; need_deployed
  local family subnets sg lb url task id overrides code log out quiet=false arg
  for arg in "$@"; do [ "$arg" != --json ] || quiet=true; done
  # With --json only the summary goes to standard output (./serena aws test reads it); the rest goes to errors.
  if [ "$quiet" = true ]; then exec 3>&2; else exec 3>&1; fi
  family="$(tf "$ROOT" output -json fake_etl | python3 -c 'import json,sys; print(json.load(sys.stdin)["task_definition"])')"
  subnets="$(tf "$ROOT" output -json fake_etl | python3 -c 'import json,sys; print(json.load(sys.stdin)["subnets"])')"
  sg="$(tf "$ROOT" output -json fake_etl | python3 -c 'import json,sys; print(json.load(sys.stdin)["security_group"])')"
  lb="$(applied load_balancer_url)" url="$(app_url)"
  overrides="$(python3 - "$museum" "$lb" "$(sim_url)" "$url" "$@" <<'PY'
import json, sys
museum, lb, sim, public, *extra = sys.argv[1:]
command = ["python", "-m", "devtools.fake_etl", "--museum", museum, "--serena", lb, "--cspace", sim, "--public", public,
           "--poll", "5", *extra]
print(json.dumps({"containerOverrides": [{"name": "fake-etl", "command": command}]}))
PY
)"
  echo "Running the fake ETL for $museum in '$ENV' (a minute or two) ..." >&3
  task="$(aws_ ecs run-task --cluster "$NAME" --task-definition "$family" --launch-type FARGATE --count 1 \
    --network-configuration "awsvpcConfiguration={subnets=[$subnets],securityGroups=[$sg],assignPublicIp=ENABLED}" \
    --overrides "$overrides" --query 'tasks[0].taskArn' --output text)"
  case "$task" in arn:*) ;; *) die "The fake ETL's task didn't start: $task" ;; esac
  id="${task##*/}"
  echo "  task $id" >&3
  # The waits and reads below change nothing, so each is tried again on a dropped connection (a Wi-Fi or VPN blip):
  # the task runs on in AWS whatever happens to this computer's connection.
  until_stopped "$task" ||
    die "Couldn't tell whether the fake ETL finished (still running, or AWS unreachable from here). Its log: ./serena aws logs devtools (task $id)"
  log="/serena/$SERENA_ENV_NAME/devtools"
  out="$(retry aws_ logs get-log-events --log-group-name "$log" --log-stream-name "fake-etl/fake-etl/$id" --start-from-head \
    --query 'events[].message' --output text)" || die "The fake ETL's task ended, but its log couldn't be read: ./serena aws logs devtools (task $id)"
  if [ -n "$out" ] && [ "$out" != None ]; then printf '%s\n' "$out" | tr '\t' '\n'; else echo "(no output in $log)"; fi
  code="$(retry aws_ ecs describe-tasks --cluster "$NAME" --tasks "$task" --query 'tasks[0].containers[0].exitCode' --output text)" ||
    die "Couldn't read the fake ETL's exit code (task $id); its output is above."
  [ "$code" = 0 ] || die "The fake ETL ended with $code: $(retry aws_ ecs describe-tasks --cluster "$NAME" --tasks "$task" --query 'tasks[0].stoppedReason' --output text || true)"
}

# What Serena may serve for a museum: its rows in the servability table (the last servable list, D175), read with
# the profile's own access. Only reads. With the simulator, a deploy or pause empties the simulator but not this
# table: a listed file not cached yet can't be fetched until ./serena aws etl adds the records again.
list_servable() {  # list_servable MUSEUM [--limit N] [--kind KIND]
  local museum="${1:-}" limit=25 kind="" url max=()
  shift || true
  while [ $# -gt 0 ]; do
    case "$1" in
      --limit) [ $# -ge 2 ] || die "--limit needs a number"; limit="$2"; shift 2 ;;
      --kind) [ $# -ge 2 ] || die "--kind needs a kind (image, pdf, 3D, card ...)"; kind="$2"; shift 2 ;;
      *) die "Usage: ./serena aws list <museum> [--limit N] [--kind KIND]" ;;
    esac
  done
  case "$limit" in ''|*[!0-9]*) die "--limit needs a whole number (0 for all)" ;; esac
  load_env; need_museum "$museum" list; check_account; need_terraform; tf_init "$ROOT"; need_deployed
  url="$(app_url)"
  [ "$limit" = 0 ] || max=(--max-items "$limit")
  local filter=()
  [ -z "$kind" ] || filter=(--filter-expression "#k = :k" --expression-attribute-values "{\":t\":{\"S\":\"$museum\"},\":k\":{\"S\":\"$kind\"}}")
  [ -n "$kind" ] || filter=(--expression-attribute-values "{\":t\":{\"S\":\"$museum\"}}")
  retry aws_ dynamodb query --table-name "$NAME-servability" --index-name by_tenant \
      --key-condition-expression "tenant = :t" "${filter[@]}" ${max[@]+"${max[@]}"} \
      --projection-expression "blob_csid, media_csid, #k, #a" --expression-attribute-names '{"#k":"kind","#a":"access"}' \
      --output json |
    MUSEUM="$museum" URL="$url" LIMIT="$limit" python3 -c '
import json, os, sys
data = json.load(sys.stdin)
items = data.get("Items", [])
museum, url, limit = os.environ["MUSEUM"], os.environ["URL"], int(os.environ["LIMIT"])
if not items:
    print(f"Serena has nothing servable for {museum} yet (no updated refresh): ./serena aws etl {museum} with the simulator.")
    sys.exit()
rows = sorted((i.get("kind", {}).get("S", ""), i.get("media_csid", {}).get("S", ""), i["blob_csid"]["S"],
               i.get("access", {}).get("S", "")) for i in items)
print("%-8s %-10s %-36s  %s" % ("kind", "access", "Media CSID", "address"))
for kind, media, blob, access in rows:
    tail = "derivatives/Medium/content" if kind in ("image", "card") else "content"
    note = "  (needs a signed link)" if access != "public" else ""
    address = "%s/%s/imageserver/blobs/%s/%s" % (url, museum, blob, tail)
    print("%-8s %-10s %-36s  %s%s" % (kind, access, media or "(placeholder)", address, note))
more = " There are more: --limit N, or --limit 0 for all." if data.get("NextToken") else ""
print(f"{len(rows)} shown.{more}")'
}

# The AWS tests (serenade/aws/, D222-D231) against this environment once it's deployed and running: you run them,
# signed in, after ./serena aws deploy or resume; never in CI (D229). They make read-only AWS calls with this
# environment's profile, and change only what they undo (a fake ETL refresh, a recall they cancel).
# --synthetic runs serenade/qa/ instead: checklist section 63 on PAHMA QA's synthetic records (SERENA-TEST-nnn), on
# QA only (ucb-qa, or ucb-stage2 until it's retired). It changes those records in CollectionSpace through
# make-test-media.py (kept outside the repository: SERENADE_TEST_MEDIA_SCRIPT), two of PAHMA's settings and a recall
# (serenade/README.md).
# --museum MUSEUM chooses the museum the AWS tests use: SERENADE_ADMIN_USER must be one of its admins.
# --synthetic --check-records runs none of the tests: it reports each record's state in Serena (Media look up) and in
# CollectionSpace (make-test-media.py --check) against the plan, and changes nothing.
test_museum() {  # test_museum WANTED LIST: the museum the AWS tests use (WANTED empty: PAHMA, or the first listed)
  local names; names="$(museum_names "$2")"
  if [ -n "$1" ]; then
    grep -qxF -- "$1" <<< "$names" || die "'$ENV' doesn't serve '$1'. It serves: $(tr '\n' ' ' <<< "$names")"
    echo "$1"
  elif grep -qx pahma <<< "$names"; then
    echo pahma
  else
    head -n 1 <<< "$names"
  fi
}

run_tests() {  # run_tests [--museum MUSEUM | --synthetic [--check-records]] [pytest options]
  local synthetic=false check_records="" wanted=""
  if [ "${1:-}" = --museum ]; then
    [ -n "${2:-}" ] || die "--museum needs a museum's name, for example: ./serena aws test --museum bampfa"
    wanted="$2"; shift 2
    [ "${1:-}" != --synthetic ] || die "--synthetic always tests PAHMA: leave out --museum."
  fi
  if [ "${1:-}" = --synthetic ]; then synthetic=true; shift; fi
  if [ "${1:-}" = --check-records ]; then
    [ "$synthetic" = true ] || die "--check-records goes with --synthetic: ./serena aws test --synthetic --check-records"
    check_records=1; shift
  fi
  load_env; check_account; need_terraform; tf_init "$ROOT"; need_deployed
  [ "$(was_running)" = true ] || die "'$ENV' is paused: ./serena aws resume first."
  local url saved deployed museum py files_url me
  url="$(app_url)"
  case "$url" in https://*) ;; *) die "'$ENV' has no address yet: run ./serena aws deploy again." ;; esac
  saved="$(cat "$URL_FILE" 2>/dev/null || true)"
  if [ "$saved" != "$url" ] && has_pipeline; then
    # Its pipeline deploys it, so no deploy here saved the address: it comes from the state the pipeline applied.
    echo "$url" > "$URL_FILE"; saved="$url"
    echo "Saved $url in $URL_FILE, from the state its pipeline applied."
  fi
  [ "$saved" = "$url" ] || die "$URL_FILE says '${saved:-nothing}', but '$ENV' is at $url: ./serena aws deploy saves it."
  deployed="$(applied museums)"
  museum="$(test_museum "$wanted" "${deployed:-$MUSEUMS}")" || exit 1
  if [ "$synthetic" = true ]; then
    case "$ENV" in
      ucb-qa|ucb-stage2) ;;
      *) die "--synthetic runs only against QA, ucb-qa or ucb-stage2 (PAHMA QA's synthetic records), not '$ENV'." ;;
    esac
    [ "$SIMULATED_CSPACE" != true ] || die "--synthetic needs PAHMA QA's CollectionSpace: '$ENV' runs the simulator."
    case " $(museum_names "${deployed:-$MUSEUMS}" | tr '\n' ' ') " in
      *" pahma "*) ;;
      *) die "--synthetic needs PAHMA, which '$ENV' doesn't serve." ;;
    esac
    museum=pahma
    [ -f "${SERENADE_TEST_MEDIA_SCRIPT:-}" ] && case "$SERENADE_TEST_MEDIA_SCRIPT" in /*) true ;; *) false ;; esac ||
      die "--synthetic: set SERENADE_TEST_MEDIA_SCRIPT to make-test-media.py's absolute path (its out/ holds the records)."
    case "${SERENADE_CSPACE_BASE:-}" in
      https://*/cspace-services) ;;
      *) die "--synthetic: set SERENADE_CSPACE_BASE to PAHMA QA's https://<host>/cspace-services." ;;
    esac
    [ -n "${SERENADE_CSPACE_USER:-}" ] ||
      die "--synthetic: set SERENADE_CSPACE_USER to the CollectionSpace account that changes the test records."
  fi
  # The admin account (D228): the simulator's synthetic admin/admin, or a museum admin's, asked for each run and
  # never saved or shown.
  if [ "$SIMULATED_CSPACE" = true ]; then
    : "${SERENADE_ADMIN_USER:=admin}" "${SERENADE_ADMIN_PASSWORD:=admin}"
  else
    [ -n "${SERENADE_ADMIN_USER:-}" ] ||
      die "'$ENV' uses a real CollectionSpace: set SERENADE_ADMIN_USER to a $museum admin's username for the run."
    if [ -z "${SERENADE_ADMIN_PASSWORD:-}" ]; then
      read -r -s -p "$SERENADE_ADMIN_USER's password (not shown or saved): " SERENADE_ADMIN_PASSWORD; echo
    fi
  fi
  # The CollectionSpace account that changes the synthetic records: asked each run, never saved or shown; the tests
  # hand it to make-test-media.py in its environment, never as an argument.
  local cspace_password=""
  if [ "$synthetic" = true ]; then
    read -r -s -p "$SERENADE_CSPACE_USER's CollectionSpace password (not shown or saved): " cspace_password; echo
    [ -n "$cspace_password" ] || die "No password given."
  fi
  serenade_venv test
  if [ "$synthetic" = true ]; then
    if [ -n "$check_records" ]; then
      echo "The synthetic records' state on $ENV_LABEL: $url and PAHMA QA (reads only; no tests run)"
    else
      echo "Checklist section 63 against $ENV_LABEL: $url (image ${IMAGE##*:}, PAHMA QA's synthetic records)"
    fi
  else
    echo "The AWS tests against $ENV_LABEL: $url (image ${IMAGE##*:}, museum $museum)"
    [ "$SIMULATED_CSPACE" = true ] || echo "A real CollectionSpace: only the tests that look run."
  fi
  rm -rf serenade/.run/failures
  files_url="$(applied files_url)"; [ -n "$files_url" ] || files_url="$url"
  # The address-rule tests (T106 to T108, D299) need this computer's address and the lists the load balancer uses.
  me="$(my_ip)"
  SERENADE_AWS_ROOT="$ROOT" SERENADE_AWS_FILES_URL="$files_url" SERENADE_AWS_MY_ADDRESS="$me" \
    SERENADE_AWS_ETL_CIDRS="$ETL_CIDRS" SERENADE_AWS_ADMIN_CIDRS="$ADMIN_CIDRS" \
    SERENADE_AWS_ADMITTED_CIDRS="$APACHE_CIDRS,$ETL_CIDRS,$ADMIN_CIDRS" SERENADE_AWS_OPEN_IMAGES="$OPEN_IMAGES" \
  SERENADE_AWS_ENV="$ENV" SERENADE_AWS_URL="$url" SERENADE_AWS_MUSEUM="$museum" SERENADE_AWS_LABEL="$ENV_LABEL" \
    SERENADE_AWS_IMAGE_TAG="${IMAGE##*:}" SERENADE_AWS_SIMULATED="$SIMULATED_CSPACE" \
    SERENADE_AWS_LOG_PREFIX="/serena/$SERENA_ENV_NAME" SERENADE_AWS_BUCKET="$NAME-$museum-$ACCOUNT_ID-$AWS_REGION" \
    SERENADE_ADMIN_USER="$SERENADE_ADMIN_USER" SERENADE_ADMIN_PASSWORD="$SERENADE_ADMIN_PASSWORD" \
    SERENADE_SYNTHETIC="$([ "$synthetic" = true ] && echo 1)" SERENADE_WEB_COUNT="${WEB_COUNT:-1}" \
    SERENADE_CSPACE_PASSWORD="$cspace_password" SERENADE_CHECK_RECORDS="$check_records" \
    serenade/.venv/bin/python -m pytest "serenade/$([ "$synthetic" = true ] && echo qa || echo aws)" \
      -p no:cacheprovider "$@"
}

serenade_venv() {  # serenade_venv COMMAND: makes serenade/.venv once (the AWS tests and the replay use it)
  local py
  py="$(command -v python3.11 || true)"
  [ -n "$py" ] || die "./serena aws $1 needs python3.11 (the repository's Python)."
  if [ ! -x serenade/.venv/bin/python ]; then
    "$py" -m venv serenade/.venv
    serenade/.venv/bin/pip install -q --require-hashes -r serenade/requirements.txt
  fi
}

# The access-log replay (D278-D288): only against an environment with the simulator, whose misses fetch from it, never
# from a museum's CollectionSpace (D279); from this computer, through CloudFront, as visitors' requests come (D286).
# With --events (D338), another Serena's requests against QA only, for files QA has cached, so that none is a miss
# either (serenade/load/replay_served.py).
replay_logs() {  # replay_logs [serenade/load/replay.py options]
  load_env
  local museum arg dry=false url summary metric svc module=replay allowed=SERENA_REPLAY_SIMULATED
  for arg in "$@"; do
    [ "$arg" != --dry-run ] || dry=true
    case "$arg" in --events|--events=*) module=replay_served allowed=SERENA_REPLAY_QA ;; esac
  done
  if [ "$module" = replay_served ]; then
    [ "$ENV" = ucb-qa ] && [ "$NAME" = serena-qa ] || die "replay --events runs only against QA (--env ucb-qa), not '$ENV'."
  else
    [ "$SIMULATED_CSPACE" = true ] && [ "$OPEN_IMAGES" = false ] ||
      die "'$ENV' isn't an environment with the simulator and closed images: the replay runs only against one (D279)."
  fi
  museum="$(museum_names | head -n 1)"
  serenade_venv replay
  if [ "$dry" = true ]; then
    serenade/.venv/bin/python -m "serenade.load.$module" --museum "$museum" --env "$ENV" "$@"
    return
  fi
  check_account; need_terraform; tf_init "$ROOT"; need_deployed
  [ "$(was_running)" = true ] || die "'$ENV' is paused: ./serena aws resume first."
  url="$(app_url)"
  case "$url" in https://*) ;; *) die "'$ENV' has no address yet: run ./serena aws deploy again." ;; esac
  summary="$(mktemp)"
  env "$allowed=true" serenade/.venv/bin/python -m "serenade.load.$module" --url "$url" --museum "$museum" \
    --env "$ENV" --summary "$summary" "$@" || { rm -f "$summary"; die "The replay stopped; nothing was changed."; }
  local start end
  start="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["window"]["start"])' "$summary")"
  end="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["window"]["end"])' "$summary")"
  rm -f "$summary"
  echo "Waiting 3 minutes for CloudWatch's figures for the last minutes ..."
  sleep 180
  echo "CPU and memory, in percent of the task size, a minute at a time, $start to $end (D287):"
  for svc in web worker; do
    for metric in CPUUtilization MemoryUtilization; do
      retry aws_ cloudwatch get-metric-statistics --namespace AWS/ECS --metric-name "$metric" \
        --dimensions "Name=ClusterName,Value=$NAME" "Name=ServiceName,Value=$svc" --start-time "$start" \
        --end-time "$(python3 -c 'import datetime,sys; print((datetime.datetime.fromisoformat(sys.argv[1]) + datetime.timedelta(minutes=2)).isoformat())' "$end")" \
        --period 60 --statistics Average Maximum --output json |
        serenade/.venv/bin/python -m serenade.load.metrics "$svc ${metric%Utilization}"
    done
  done
}

# Fills QA's cache with files another Serena (production) has already served (D337): PAHMA QA's CollectionSpace has the
# records but not the files. One task, from the web service's own task definition and network, so nothing is deployed.
# The deployer's permissions cover every serena-* environment, so this refuses all but QA, and so does the script.
fill_cache() {  # fill_cache MUSEUM --list FILE --source URL [--limit N] [--per-second N]
  local museum="${1:-}" list="" source="" limit=0 rate=5 script=serenade/load/cache_fill.py
  shift || true
  while [ $# -gt 0 ]; do
    [ $# -ge 2 ] || die "$1 needs a value"
    case "$1" in
      --list) list="$2" ;; --source) source="$2" ;; --limit) limit="$2" ;; --per-second) rate="$2" ;;
      *) die "Usage: ./serena aws fill-cache <museum> --list FILE --source URL [--limit N] [--per-second N]" ;;
    esac
    shift 2
  done
  load_env
  [ "$ENV" = ucb-qa ] && [ "$NAME" = serena-qa ] || die "fill-cache runs only against QA (--env ucb-qa), not '$ENV'."
  need_museum "$museum" fill-cache
  [ -f "$list" ] || die "--list needs the file made by serenade/load/served_list.py."
  case "$source" in https://*) ;; *) die "--source needs the other Serena's address, https://..." ;; esac
  case "$limit" in ''|*[!0-9]*) die "--limit needs a whole number (0 for the whole list)" ;; esac
  case "$rate" in ''|0|*[!0-9]*) die "--per-second needs a whole number, 1 or more" ;; esac
  check_account
  local service definition network bucket prefix sum overrides task id ok state code token="" next out
  service="$(aws_ ecs describe-services --cluster "$NAME" --services web --query 'services[0]' --output json)"
  definition="$(printf '%s' "$service" | python3 -c 'import json,sys; print(json.load(sys.stdin)["taskDefinition"])')"
  network="$(printf '%s' "$service" | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["networkConfiguration"]))')"
  bucket="$(aws_ ecs describe-task-definition --task-definition "$definition" \
    --query "taskDefinition.containerDefinitions[0].environment[?name=='SERENA_BUCKETS'].value | [0]" --output text |
    python3 -c 'import json,sys; print(json.load(sys.stdin).get(sys.argv[1], ""))' "$museum")"
  case "$bucket" in "$NAME-$museum-"*) ;; *) die "Couldn't find QA's bucket for $museum. Nothing was changed." ;; esac
  echo "One task in '$ENV' will look at $([ "$limit" = 0 ] && echo "every file" || echo "the first $limit files") in $list, and store in QA's bucket and"
  echo "cache index those QA may serve and hasn't cached, read from $source at most $rate a second."
  read -r -p "Go ahead? [y/N] " ok
  case "$ok" in y|Y|yes) ;; *) die "Stopped; nothing was changed." ;; esac
  # Under servable-list/, where the app's role may read; each run's files stay there, as every file in the bucket does.
  prefix="servable-list/cache-fill/$(date -u +%Y%m%dT%H%M%SZ)"
  aws_ s3 cp --only-show-errors "$script" "s3://$bucket/$prefix/cache_fill.py"
  aws_ s3 cp --only-show-errors "$list" "s3://$bucket/$prefix/served.tsv"
  sum="$(shasum -a 256 "$script" | cut -d' ' -f1)"
  overrides="$(python3 - "$bucket" "$prefix" "$sum" "$museum" "$source" "$limit" "$rate" <<'PY'
import json, sys
bucket, prefix, digest, museum, source, limit, rate = sys.argv[1:]
start = ("import boto3, hashlib, sys\n"
         "bucket, key, digest = sys.argv[1:4]\n"
         "code = boto3.client('s3').get_object(Bucket=bucket, Key=key)['Body'].read()\n"
         "if hashlib.sha256(code).hexdigest() != digest: sys.exit('Not the script that was sent.')\n"
         "del sys.argv[1:4]\n"
         "exec(compile(code, 'cache_fill.py', 'exec'))\n")
command = ["python", "-c", start, bucket, f"{prefix}/cache_fill.py", digest, "--museum", museum,
           "--list", f"{prefix}/served.tsv", "--source", source, "--limit", limit, "--per-second", rate]
print(json.dumps({"containerOverrides": [{"name": "web", "command": command}]}))
PY
)"
  task="$(aws_ ecs run-task --cluster "$NAME" --task-definition "$definition" --launch-type FARGATE --count 1 \
    --network-configuration "$network" --overrides "$overrides" --query 'tasks[0].taskArn' --output text)"
  case "$task" in arn:*) ;; *) die "The task didn't start: $task" ;; esac
  id="${task##*/}"
  echo "Started task $id. Ctrl-C stops only this display, not the task. To stop the task:"
  echo "  aws --profile $AWS_PROFILE --region $AWS_REGION ecs stop-task --cluster $NAME --task $id"
  while :; do
    state="$(retry aws_ ecs describe-tasks --cluster "$NAME" --tasks "$task" --query 'tasks[0].lastStatus' --output text)"
    [ "$state" != STOPPED ] || sleep 10   # its last lines reach the log a few seconds after it ends
    # The stream doesn't exist until the task has started, so an error here is only "nothing yet".
    while out="$(aws_ logs get-log-events --log-group-name "/serena/$SERENA_ENV_NAME/web" --log-stream-name "web/web/$id" \
        --start-from-head ${token:+--next-token "$token"} --output json 2>/dev/null)"; do
      printf '%s' "$out" | python3 -c 'import json,sys; [print(e["message"]) for e in json.load(sys.stdin)["events"]]'
      next="$(printf '%s' "$out" | python3 -c 'import json,sys; print(json.load(sys.stdin)["nextForwardToken"])')"
      [ "$next" != "$token" ] || break
      token="$next"
    done
    [ "$state" != STOPPED ] || break
    sleep 10
  done
  code="$(retry aws_ ecs describe-tasks --cluster "$NAME" --tasks "$task" --query 'tasks[0].containers[0].exitCode' --output text)"
  aws_ s3 cp --only-show-errors "s3://$bucket/$prefix/cached.tsv" "${list%.tsv}.cached.tsv" &&
    echo "The files QA has, for ./serena aws replay --cached: ${list%.tsv}.cached.tsv"
  [ "$code" = 0 ] || die "The task ended with $code: $(retry aws_ ecs describe-tasks --cluster "$NAME" --tasks "$task" --query 'tasks[0].stoppedReason' --output text || true)"
}

retry() {  # retry COMMAND...: a read-only AWS call, tried up to 4 times, 5 seconds apart; its error shown on the last
  local _try
  for _try in 1 2 3; do "$@" 2>/dev/null && return 0; sleep 5; done
  "$@"
}

until_stopped() {  # until_stopped TASK: waits up to about 15 minutes for the task to stop
  local _poll state
  for _poll in $(seq 1 90); do
    state="$(retry aws_ ecs describe-tasks --cluster "$NAME" --tasks "$1" --query 'tasks[0].lastStatus' --output text)" || return 1
    [ "$state" = STOPPED ] && return 0
    sleep 10
  done
  return 1
}

logs() {
  load_env
  local svc="${1:-}"
  case "$svc" in web|worker) ;; devtools) [ "$SIMULATED_CSPACE" = true ] || die "'$ENV' doesn't run the simulator or the fake ETL." ;;
    *) die "Usage: ./serena aws logs web|worker|devtools" ;; esac
  aws_ logs tail "/serena/$SERENA_ENV_NAME/$svc" --follow --since 30m
}

destroy() {
  prepare
  local ok deployed devtools_image
  [ "$PROTECT_DATA" != true ] ||
    echo "'$ENV' protects its data (PROTECT_DATA=true): Terraform will refuse to delete its tables and non-empty buckets."
  echo "This deletes the '$ENV' Serena in AWS account $ACCOUNT_ID: its tables, cached files, secrets, logs and images."
  echo "Nothing in CollectionSpace changes. The KMS key is deleted after a waiting period."
  read -r -p "Type the environment's name ($ENV) to go ahead: " ok
  [ "$ok" = "$ENV" ] || die "Stopped; nothing was deleted."
  tf_init "$ROOT"
  IMAGE="$(applied image_uri)"; [ -n "$IMAGE" ] || IMAGE=none
  [ -n "$ALLOWED_CIDRS" ] || ALLOWED_CIDRS="127.0.0.1/32"   # the variable must be set, even to destroy
  devtools_image="$(applied devtools_image_uri)"; [ -n "$devtools_image" ] || devtools_image=none
  deployed="$(applied museums)"; [ -z "$deployed" ] || MUSEUMS="$deployed"   # the museums in the state
  app_vars "$IMAGE" false "$devtools_image"
  echo "Destroying Serena (about 15-20 minutes: CloudFront is disabled first) ..."
  # CloudFront removes its VPC origin's network interfaces in the background, which can briefly hold the VPC.
  tf "$ROOT" destroy -input=false -auto-approve "${TF_VARS[@]}" ||
    die "The destroy didn't finish. Wait a few minutes and run ./serena aws destroy again; Terraform continues where it stopped."
  aws_ ssm delete-parameter --name "$(cdn_param)" >/dev/null 2>&1 || true   # the public keys (made by cdn-key)
  tf_init registry
  registry_vars
  tf registry destroy -input=false -auto-approve "${REGISTRY_VARS[@]}"
  rm -f "$URL_FILE"
  echo "Done. '$ENV' is gone from AWS (./serena aws deploy creates it again)."
  echo "The Terraform state bucket s3://$STATE_BUCKET is kept; it holds the (now empty) state and its history."
  [ "$SETTINGS" != ssm ] ||
    echo "Its settings stay in SSM, $(settings_path)/: ./serena aws settings delete --env $ENV removes them."
}

# ---- the stage 2 rehearsal ------------------------------------------------------------------------------------------
# A rehearsal deploys the shared root in a developer's own account, as a role with only the stage 2 deployer policy
# (docs/testing-checklist.md, section 54). What Ops provides for stage 2, the VPC and that role, comes from
# deploy/terraform/rehearsal, applied as the account's administrator (ADMIN_PROFILE), never as the deployer.
state_has_resources() {  # state_has_resources KEY: whether this environment's KEY.tfstate holds any resource
  aws_ s3 cp "s3://$STATE_BUCKET/serena/$SERENA_ENV_NAME/$1.tfstate" - 2>/dev/null |
    python3 -c 'import json, sys; sys.exit(0 if json.load(sys.stdin).get("resources") else 1)' 2>/dev/null
}

rehearsal_vpc() {  # rehearsal_vpc [destroy]
  load_env
  [ "$REHEARSAL" = true ] || die "'$ENV' isn't a rehearsal (REHEARSAL=true in $CONF): for stage 2, Ops provides the VPC and the deployer."
  [ "$ROOT" = shared ] && [ "$SIMULATED_CSPACE" = true ] && [ "$PROTECT_DATA" = false ] ||
    die "A rehearsal is on the shared root, with the simulator only and PROTECT_DATA=false ($CONF)."
  [ -n "$ADMIN_PROFILE" ] || die "Set ADMIN_PROFILE in $CONF: the account's administrator profile."
  local deployer_profile="$DEPLOYER_PROFILE" key role   # load_env signed in as ADMIN_PROFILE
  check_account; need_terraform; ensure_state_bucket
  tf_init rehearsal
  local vars=(-var "account_id=$ACCOUNT_ID" -var "region=$AWS_REGION" -var "env_name=$SERENA_ENV_NAME")
  case "${1:-}" in
    "") ;;
    destroy)
      for key in shared registry; do
        ! state_has_resources "$key" ||
          die "'$ENV' is still deployed (serena/$SERENA_ENV_NAME/$key.tfstate): ./serena aws destroy --env $ENV first, as its deployer."
      done
      echo "This deletes the rehearsal's VPC, NAT gateway and deployer role in account $ACCOUNT_ID. Terraform asks first."
      # shellcheck disable=SC2046
      tf rehearsal destroy -input=false $(approve) "${vars[@]}"
      for key in VPC_ID APP_SUBNET_IDS LB_SUBNET_IDS ETL_CIDRS; do remove_local "$key"; done
      case "$ETL_READER_ROLE_ARNS" in
        *":role/rehearsal-$SERENA_ENV_NAME-etl-reader"*) remove_local ETL_READER_ROLE_ARNS ;;   # the stand-in's
      esac
      echo "Done. The [profile $deployer_profile] and [profile rehearsal-$SERENA_ENV_NAME-etl-reader] sections in"
      echo "~/.aws/config can go too."
      return ;;
    *) die "./serena aws rehearsal-vpc [destroy]" ;;
  esac
  echo "Terraform shows its plan (a VPC, two public and two private subnets, a NAT gateway, the deployer role, and a"
  echo "stand-in for an ETL server's role) and asks."
  # shellcheck disable=SC2046
  tf rehearsal apply -input=false $(approve) "${vars[@]}"
  save_local VPC_ID "$(tf rehearsal output -raw vpc_id)"
  save_local APP_SUBNET_IDS "$(tf rehearsal output -raw app_subnet_ids)"
  save_local LB_SUBNET_IDS "$(tf rehearsal output -raw lb_subnet_ids)"
  save_local ETL_CIDRS "$(tf rehearsal output -raw nat_address)/32"   # the fake ETL's calls come from the NAT gateway
  [ -n "$ADMIN_CIDRS" ] || { ADMIN_CIDRS="$(my_ip)/32"; save_local ADMIN_CIDRS "$ADMIN_CIDRS"; }
  echo "Saved in $(settings_home): VPC_ID, APP_SUBNET_IDS, LB_SUBNET_IDS, ETL_CIDRS (the NAT gateway's address); ADMIN_CIDRS is $ADMIN_CIDRS."
  role="$(tf rehearsal output -raw deployer_role_arn)"
  if [ "$(aws configure get role_arn --profile "$deployer_profile" 2>/dev/null || true)" = "$role" ]; then
    echo "The deployer's profile $deployer_profile is in ~/.aws/config."
  else
    echo
    echo "Add the deployer's profile to ~/.aws/config (it signs in through $ADMIN_PROFILE, then takes the role):"
    echo
    printf '[profile %s]\nrole_arn = %s\nsource_profile = %s\nregion = %s\n' "$deployer_profile" "$role" "$ADMIN_PROFILE" "$AWS_REGION"
    echo
  fi
  role="$(tf rehearsal output -raw etl_reader_role_arn)"
  echo "The stand-in for an ETL server's role (checklist section 57) is $role."
  echo "For section 57, its profile in ~/.aws/config is:"
  echo
  printf '[profile rehearsal-%s-etl-reader]\nrole_arn = %s\nsource_profile = %s\nregion = %s\n' \
    "$SERENA_ENV_NAME" "$role" "$ADMIN_PROFILE" "$AWS_REGION"
  echo
  [ -n "$DOMAIN_NAME" ] || echo "Then set DOMAIN_NAME in $(settings_home): a name in a DNS zone you control, for the certificate."
  if [ "$SETTINGS" = ssm ]; then
    echo "Next: ./serena aws pipeline --env $ENV to deploy it with the pipeline (checklist section 56), or"
    echo "./serena aws deploy --env $ENV from here (as the deployer: note every AccessDenied, checklist section 54)"
  else
    echo "Next: ./serena aws deploy --env $ENV   (as the deployer: note every AccessDenied, checklist section 54)"
  fi
}

# ---- the deploy pipeline (deploy/terraform/pipeline, deploy/pipeline/, .github/workflows/deploy.yml; DP1 to DP17) ----
# ./serena aws pipeline makes an environment's pipeline, as the account's administrator; pipeline-plan and
# pipeline-apply are what its builds run, with the build's own role and the settings from SSM, asking nothing.
PIPELINE_REPO="ets-berkeley-edu/cspace-media-server"

has_pipeline() { state_has_resources pipeline; }  # whether ./serena aws pipeline made this environment's pipeline

# UC Berkeley data only in UC Berkeley accounts: the build can't ask, so for an environment with real data it needs
# the account an administrator typed at ./serena aws pipeline, saved in SSM where the build can't change it (DP11).
need_real_data_confirmed() {
  [ "$SIMULATED_CSPACE" != true ] || return 0
  [ -n "$REAL_DATA_ACCOUNT" ] && [ "$REAL_DATA_ACCOUNT" = "$ACCOUNT_ID" ] ||
    die "'$ENV' uses a real CollectionSpace, and no administrator has confirmed that its account is UC Berkeley's
(./serena aws pipeline --env $ENV asks). UC Berkeley data goes only in UC Berkeley accounts. Stopped."
}

result() {  # result NAME VALUE: one of the build's exported variables (the buildspec reads $PIPELINE_RESULT)
  printf '%s=%q\n' "$1" "$2" >> "$PIPELINE_RESULT"
}

plan_counts() {  # plan_counts PART PLANFILE: what the saved plan does, as Terraform counts it
  tf "$1" show -json "$2" | python3 -c '
import json, sys
count = {"create": 0, "update": 0, "delete": 0}
for change in json.load(sys.stdin).get("resource_changes", []):
    for action in change["change"]["actions"]:
        if action in count:
            count[action] += 1
print("%(create)d to add, %(update)d to change, %(delete)d to destroy" % count)'
}

push_image() {  # push_image IMAGE DOCKER-BUILD-ARGUMENTS...: built and pushed, unless the image is already there
  local image="$1" repo
  shift
  repo="${image#*/}"; repo="${repo%%:*}"
  if aws_ ecr describe-images --repository-name "$repo" --image-ids "imageTag=${image##*:}" >/dev/null 2>&1; then
    echo "$image is already pushed."
    return 0
  fi
  docker build --pull --platform linux/arm64 -t "$image" "$@"
  docker push "$image"
}

# The plan build: the images (tagged with the commit), then the registry's plan and the root's, their text in this
# build's log and the files in the bucket of saved plans. Exported for the workflow: PLAN_STATUS (changes, no-changes,
# registry-only or certificate-pending), the counts, and any museum the plan removes.
pipeline_plan() {
  load_env; check_account; need_terraform; need_real_data_confirmed
  [ "$ROOT" = shared ] || die "The pipeline deploys only environments on the shared root (DP1)."
  : "${PIPELINE_PLANS:?the bucket of saved plans}" "${PIPELINE_RESULT:?}"
  ensure_state_bucket
  local commit id dir code repo image devtools_image=""
  commit="$(git rev-parse HEAD)" id="${CODEBUILD_BUILD_ID##*:}" dir="$(mktemp -d)"
  : > "$PIPELINE_RESULT"
  result PLAN_ID "$id"; result REGISTRY_CHANGES "no changes"; result ROOT_CHANGES ""; result REMOVED_MUSEUMS ""

  echo "== The registry: image repositories and the certificate"
  tf_init registry; registry_vars
  code=0
  tf registry plan -input=false -detailed-exitcode -out="$dir/registry.tfplan" "${REGISTRY_VARS[@]}" || code=$?
  case "$code" in 0) rm -f "$dir/registry.tfplan" ;; 2) ;; *) die "The registry's plan failed (above)." ;; esac
  if [ "$code" = 2 ]; then
    result REGISTRY_CHANGES "$(plan_counts registry "$dir/registry.tfplan")"
    echo "The registry has changes. This run applies only them, since the root's plan depends on them: run the deploy"
    echo "again afterwards (DP7)."
    save_plan "$dir" "$commit" "$id" registry-only
    return 0
  fi
  if ! certificate_issued; then
    echo "Run the deploy again once the record is in DNS and the certificate is ISSUED."
    result PLAN_STATUS certificate-pending
    return 0
  fi

  echo "== The images, tagged with the commit (linux/arm64)"
  repo="$(tf registry output -raw repository_url)"
  image="$repo:${commit:0:12}"
  # The registry's short-lived token goes straight from the AWS CLI to Docker; it is never shown or saved.
  aws_ ecr get-login-password | docker login --username AWS --password-stdin "${repo%%/*}" >/dev/null
  push_image "$image" -f deploy/Dockerfile .
  if [ "$SIMULATED_CSPACE" = true ]; then
    devtools_image="$(tf registry output -raw devtools_repository_url):${commit:0:12}"
    push_image "$devtools_image" --build-context "$(devtools_base)" -f backend/Dockerfile backend
  fi

  echo "== Serena: the plan the reviewer reads"
  tf_init "$ROOT"; check_museums look
  result REMOVED_MUSEUMS "$REMOVED_MUSEUMS"
  app_vars "$image" "$(was_running)" "$devtools_image"
  code=0
  tf "$ROOT" plan -input=false -detailed-exitcode -out="$dir/root.tfplan" "${TF_VARS[@]}" || code=$?
  case "$code" in
    0) result ROOT_CHANGES "no changes"; result PLAN_STATUS no-changes
       echo "No changes: '$ENV' matches this commit." ;;
    2) result ROOT_CHANGES "$(plan_counts "$ROOT" "$dir/root.tfplan")"
       save_plan "$dir" "$commit" "$id" changes ;;
    *) die "The plan failed (above)." ;;
  esac
}

save_plan() {  # save_plan DIR COMMIT ID STATUS: the plan files and what they are, in the bucket of saved plans
  COMMIT="$2" ENVIRONMENT="$ENV" STATUS="$4" python3 -c '
import json, os, time
print(json.dumps({"commit": os.environ["COMMIT"], "environment": os.environ["ENVIRONMENT"],
                  "status": os.environ["STATUS"], "made": int(time.time())}))' > "$1/plan.json"
  aws_ s3 cp --recursive --only-show-errors "$1/" "s3://$PIPELINE_PLANS/plans/$3/"
  result PLAN_STATUS "$4"
  echo "Saved as plan $3. The reviewer reads it above, then approves the deploy in GitHub."
}

# The apply build: exactly the saved plans of PLAN_ID (the workflow passes the plan build's), for this commit and
# environment, at most 24 hours old. Terraform itself refuses a plan made against a state that has changed since.
pipeline_apply() {
  load_env; check_account; need_terraform; need_real_data_confirmed
  : "${PIPELINE_PLANS:?the bucket of saved plans}" "${PIPELINE_RESULT:?}" "${PLAN_ID:?PLAN_ID, from the plan build}"
  case "$PLAN_ID" in ""|*[!0-9a-f-]*) die "PLAN_ID isn't a plan build's ID." ;; esac
  local dir status url museum
  dir="$(mktemp -d)"
  : > "$PIPELINE_RESULT"
  aws_ s3 cp --recursive --only-show-errors "s3://$PIPELINE_PLANS/plans/$PLAN_ID/" "$dir/"
  [ -f "$dir/plan.json" ] || die "No saved plan $PLAN_ID (plans are kept 7 days). Run the deploy again."
  status="$(COMMIT="$(git rev-parse HEAD)" ENVIRONMENT="$ENV" python3 -c '
import json, os, sys, time
plan = json.load(open(sys.argv[1]))
if plan["commit"] != os.environ["COMMIT"]:
    sys.exit("Plan %s is of commit %s, not this one: run the deploy again." % (sys.argv[2], plan["commit"]))
if plan["environment"] != os.environ["ENVIRONMENT"]:
    sys.exit("Plan %s is for %s, not this environment." % (sys.argv[2], plan["environment"]))
if time.time() - plan["made"] > 24 * 3600:
    sys.exit("Plan %s is more than 24 hours old: run the deploy again." % sys.argv[2])
print(plan["status"])' "$dir/plan.json" "$PLAN_ID")" || exit 1
  if [ -f "$dir/registry.tfplan" ]; then
    echo "== The registry"
    tf_init registry
    tf registry apply -input=false "$dir/registry.tfplan"
  fi
  if [ "$status" = registry-only ]; then
    result APPLY_STATUS registry-only
    echo "The registry is applied. Run the deploy again for the rest (DP7)."
    return 0
  fi
  [ "$status" = changes ] && [ -f "$dir/root.tfplan" ] || die "Plan $PLAN_ID has nothing to apply ($status)."
  echo "== Serena. It finishes when the app and the worker are running."
  tf_init "$ROOT"
  tf "$ROOT" apply -input=false "$dir/root.tfplan"
  result APPLY_STATUS applied
  url="$(app_url)"
  echo "$ENV_LABEL is deployed at commit $(git rev-parse --short HEAD): $url"
  # The build's address isn't one the load balancer admits, so it can't check /health as a deploy from a laptop does.
  echo "DNS: $DOMAIN_NAME must point at the load balancer $(applied load_balancer_dns_name) (DevOps's record, TQ4)."
  # What only an admin can do (DP12): the build can't read or set a secret's value.
  [ "$(cdn_keys_exist)" = true ] || echo "Next: ./serena aws cdn-key --env $ENV makes the first CloudFront signing key."
  [ -z "$(pending_version)" ] || echo "Next: ./serena aws cdn-key --env $ENV has the app sign with the new key."
  for museum in $(museum_names); do
    [ "$(secret_versions "$(secret_id cspace "$museum")")" = 0 ] || continue
    if [ "$SIMULATED_CSPACE" = true ]; then echo "Next: ./serena aws sim-secrets --env $ENV"; break; fi
    echo "Next: ./serena aws cspace-secret $museum --env $ENV"
  done
}

gh_get() {  # gh_get PATH: a GitHub API read, signed in with gh if it's there, otherwise anonymously; empty on failure
  if command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
    gh api "$1" 2>/dev/null || true
  else
    curl -fsS -H "Accept: application/vnd.github+json" "https://api.github.com/$1" 2>/dev/null || true
  fi
}

# The GitHub environments must exist, with their rules, before the roles that trust them (DP9): GitHub makes an
# environment without rules the first time a job names it.
check_github_environments() {
  local name json branches problems="" problem
  for name in "$ENV-plan" "$ENV"; do
    json="$(gh_get "repos/$PIPELINE_REPO/environments/$name")"
    if [ -z "$json" ]; then problems="$problems
  $name: not found"; continue; fi
    branches="$(gh_get "repos/$PIPELINE_REPO/environments/$name/deployment-branch-policies")"
    [ -n "$branches" ] || branches='{}'
    problem="$(NAME="$name" ENVIRONMENT="$ENV" REAL="$([ "$SIMULATED_CSPACE" = true ] && echo false || echo true)" \
      ALLOW="$ALLOW_SELF_REVIEW" CONF="$CONF" BRANCHES="$branches" python3 -c '
import json, os, sys
env, branches = json.load(sys.stdin), json.loads(os.environ["BRANCHES"])
policy = env.get("deployment_branch_policy") or {}
names = [(b.get("name"), b.get("type", "branch")) for b in branches.get("branch_policies", [])]
problems = []
if not policy.get("custom_branch_policies") or names != [("main", "branch")]:
    problems.append("deployments from main only (Deployment branches and tags: main)")
reviewers = [r for r in env.get("protection_rules", []) if r.get("type") == "required_reviewers"]
if os.environ["NAME"] == os.environ["ENVIRONMENT"]:
    if not reviewers or not reviewers[0].get("reviewers"):
        problems.append("a required reviewer")
    elif not reviewers[0].get("prevent_self_review"):
        if os.environ["ALLOW"] == "true":
            print("note: self-review is allowed (ALLOW_SELF_REVIEW=true in " + os.environ["CONF"]
                  + "; D308: QA and dev only)", file=sys.stderr)
        elif os.environ["REAL"] == "true":
            problems.append("Prevent self-review (it has real data; D308 allows it only with ALLOW_SELF_REVIEW=true)")
        else:
            print("note: self-review is allowed (only for an environment with the simulator, DP13)", file=sys.stderr)
print("; ".join(problems))' <<<"$json")"
    [ -z "$problem" ] || problems="$problems
  $name needs: $problem"
  done
  [ -z "$problems" ] && return 0
  die "The GitHub environments aren't ready (repository Settings › Environments; docs/testing-checklist.md):$problems
Set them up first: the pipeline's roles trust them. Nothing was changed."
}

# The roles trust only tokens whose sub claim is "<this>:environment:<name>" (DP3). GitHub's settings for the
# repository decide how it begins: repo:<owner>/<name>, or, with immutable subjects, the owner's and repository's IDs
# too (repo:<owner>@<id>/<name>@<id>), which a repository made again under the same name doesn't have.
github_subject() {
  local subject
  subject="$(gh_get "repos/$PIPELINE_REPO/actions/oidc/customization/sub" | REPO="$PIPELINE_REPO" python3 -c '
import json, os, sys
try:
    sub = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
if sub.get("use_default", True):
    print(sub.get("sub_claim_prefix") or "repo:" + os.environ["REPO"])' 2>/dev/null || true)"
  case "$subject" in
    repo:*) echo "$subject" ;;
    *) die "Couldn't read how GitHub's OIDC tokens name $PIPELINE_REPO
(repos/$PIPELINE_REPO/actions/oidc/customization/sub): gh must be signed in as an admin of the repository.
If the repository uses its own claim keys (use_default false), the pipeline's roles don't support it.
Nothing was changed." ;;
  esac
}

confirm_real_data_account() {  # for an environment with real data: the account typed, and saved for the build
  [ "$SIMULATED_CSPACE" != true ] || return 0
  acknowledge_real_data
  put_setting REAL_DATA_ACCOUNT "$ACCOUNT_ID"
}

set_github_secrets() {  # the roles' ARNs as the GitHub environments' AWS_ROLE_ARN, and the region as AWS_REGION
  local mode env ok=""
  echo
  echo "The deploy workflow signs in with these roles: each GitHub environment needs its role's ARN as the secret"
  echo "AWS_ROLE_ARN (a secret, so the account number is masked in the logs) and the region as the variable AWS_REGION."
  if command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
    read -r -p "Set them now with gh, signed in as you? [y/N] " ok
  fi
  for mode in plan apply; do
    env="$ENV"; [ "$mode" = apply ] || env="$ENV-plan"
    case "$ok" in
      y|Y|yes)
        tf pipeline output -raw "${mode}_role_arn" | gh secret set AWS_ROLE_ARN --repo "$PIPELINE_REPO" --env "$env"
        gh variable set AWS_REGION --repo "$PIPELINE_REPO" --env "$env" --body "$AWS_REGION" ;;
      *)
        echo "  terraform -chdir=deploy/terraform/pipeline output -raw ${mode}_role_arn |"
        echo "    gh secret set AWS_ROLE_ARN --repo $PIPELINE_REPO --env $env"
        echo "  gh variable set AWS_REGION --repo $PIPELINE_REPO --env $env --body $AWS_REGION" ;;
    esac
  done
}

# GitHub's OIDC provider can exist only once in an account (DP2): the pipeline makes it only where its own state already
# holds it, or the account has none. Each list is read whole before it's searched: with pipefail, "terraform state list
# | grep -q" fails when grep stops at its first match while terraform is still writing (SIGPIPE), and a provider this
# pipeline made then looked like the account's own, so Terraform planned to destroy it (November 5, 2026).
# A root never applied has no state yet: terraform state list then fails with "No state file was found!", which means
# the root holds nothing, not that its state can't be read (the BMU's checklist, November 14, 2026). Any other failure
# stops. Called as create="$(oidc_provider_create)" || exit 1, where set -e doesn't apply: each failure dies itself.
oidc_provider_create() {  # prints true or false; the pipeline's Terraform must be initialised
  local state providers
  if ! state="$(tf pipeline state list 2>&1)"; then
    case "$state" in
      *"No state file was found"*) state="" ;;
      *) die "Couldn't read the pipeline's Terraform state (terraform state list) for '$ENV'. Nothing was changed." ;;
    esac
  fi
  if grep -q '^aws_iam_openid_connect_provider\.github' <<<"$state"; then echo true; return 0; fi
  providers="$(aws_ iam list-open-id-connect-providers --query 'OpenIDConnectProviderList[].Arn' --output text)" ||
    die "Couldn't list the account's OIDC providers. Nothing was changed."
  if grep -q 'oidc-provider/token\.actions\.githubusercontent\.com' <<<"$providers"; then echo false; else echo true; fi
}

pipeline_root() {  # pipeline_root [destroy]
  load_env
  [ "$SETTINGS" = ssm ] ||
    die "The pipeline reads the settings of '$ENV' from SSM (D273): add SETTINGS=ssm to $LOCAL, then
./serena aws settings push --env $ENV"
  [ "$ROOT" = shared ] || die "The pipeline is for environments on the shared root: stage 2, QA, production (DP1)."
  check_account; need_terraform; ensure_state_bucket
  tf_init pipeline
  local create vars subject
  create="$(oidc_provider_create)" || exit 1
  # Deleting needs no answer from GitHub: any subject will do.
  if [ "${1:-}" = destroy ]; then subject="repo:$PIPELINE_REPO"; else subject="$(github_subject)" || exit 1; fi
  vars=(-var "account_id=$ACCOUNT_ID" -var "region=$AWS_REGION" -var "environment=$ENV" -var "env_name=$SERENA_ENV_NAME"
        -var "create_oidc_provider=$create" -var "github_subject=$subject")
  case "${1:-}" in
    "") ;;
    destroy)
      echo "This deletes the deploy pipeline of '$ENV' in account $ACCOUNT_ID: the roles GitHub Actions assumes,"
      echo "the CodeBuild projects and their role, the saved plans and the builds' logs. The environment stays."
      [ "$create" = false ] || echo "It also deletes GitHub's OIDC provider, which this pipeline made: if anything else"
      [ "$create" = false ] || echo "in the account uses it, answer no."
      # shellcheck disable=SC2046
      tf pipeline destroy -input=false $(approve) "${vars[@]}"
      echo "Done. Delete the GitHub environments $ENV-plan and $ENV too."
      return ;;
    *) die "./serena aws pipeline [destroy]" ;;
  esac
  check_github_environments
  confirm_real_data_account
  echo "The roles trust GitHub's tokens for $subject:environment:$ENV-plan and :$ENV."
  if [ "$create" = true ]; then echo "GitHub's OIDC provider: this pipeline makes (or keeps) it."
  else echo "GitHub's OIDC provider: the account's own (this pipeline doesn't make another)."
  fi
  echo "Terraform shows its plan (the OIDC roles, the CodeBuild projects, their role and policies, a log group and the"
  echo "bucket of saved plans) and asks."
  # shellcheck disable=SC2046
  tf pipeline apply -input=false $(approve) "${vars[@]}"
  set_github_secrets
  echo
  echo "Next: Actions › Deploy › Run workflow, from main, with the environment $ENV. From now on the pipeline deploys"
  echo "'$ENV'; ./serena aws deploy here is break-glass."
}

case "$CMD" in
  deploy) deploy ;;
  plan) plan ;;
  status) status ;;
  url) load_env
       if [ -f "$URL_FILE" ]; then cat "$URL_FILE"; else
         look; u="$(app_url)"
         case "$u" in https://*) echo "$u" ;; *) echo "'$ENV' isn't deployed (./serena aws deploy)." ;; esac
       fi ;;
  logs) logs "${1:-}" ;;
  pause) reapply false; echo "Paused: no tasks run (./serena aws resume)." ;;
  resume) reapply true; echo "Running: $(app_url)" ;;
  allow-my-ip)
    load_env
    [ "$ROOT" = personal ] || die "'$ENV' is on the shared root: its addresses are ADMIN_CIDRS and the others in $LOCAL."
    ip="$(my_ip)/32"
    case ",$ALLOWED_CIDRS," in *",$ip,"*) echo "$ip is already allowed." ; exit 0 ;; esac
    new="${ALLOWED_CIDRS:+$ALLOWED_CIDRS,}$ip"
    save_local ALLOWED_CIDRS "$new"; ALLOWED_CIDRS="$new"
    echo "Allowed: $new"
    prepare; tf_init "$ROOT"
    if [ -z "$(applied image_uri)" ]; then echo "Saved; it applies at the first deploy."; else reapply "$(was_running)"; fi ;;
  etl) etl "$@" ;;
  list) list_servable "$@" ;;
  test) run_tests "$@" ;;
  replay) replay_logs "$@" ;;
  fill-cache) fill_cache "$@" ;;
  cspace-secret) load_env; need_museum "${1:-}" cspace-secret; check_account; cspace_secret "$1" ;;
  etl-token) load_env; need_museum "${1:-}" etl-token; check_account
             case "${2:-}" in ""|--show) ;; *) die "./serena aws etl-token MUSEUM [--show]" ;; esac
             etl_token "$1" "${2:-}" ;;
  portal-key) load_env; need_museum "${1:-}" portal-key; check_account; portal_key "$1" ;;
  staff-key) load_env; need_museum "${1:-}" "staff-key"; [ $# -eq 2 ] || die "./serena aws staff-key MUSEUM PORTAL"
             check_account; staff_key "$1" "$2" ;;
  viewing-record) load_env; need_museum "${1:-}" viewing-record; viewing_record "$@" ;;
  staff-link) look; need_deployed; staff_link "${1:-}" ;;
  cdn-key) prepare; tf_init "$ROOT"; need_deployed
           if has_pipeline; then cdn_key_pipeline; else check_museums ask; cdn_key; fi ;;
  confirm-alerts) confirm_alerts ;;
  init) prepare
        backend_config registry; tf registry init -reconfigure "${BACKEND[@]}"
        backend_config "$ROOT"; tf "$ROOT" init -reconfigure "${BACKEND[@]}" ;;
  destroy) destroy ;;
  rehearsal-vpc) rehearsal_vpc "$@" ;;
  settings) settings "$@" ;;
  pipeline) pipeline_root "$@" ;;
  pipeline-plan) pipeline_plan ;;
  pipeline-apply) pipeline_apply ;;
  sim-secrets)
    load_env
    [ "$SIMULATED_CSPACE" = true ] ||
      die "'$ENV' uses a real CollectionSpace: its secrets are set with cspace-secret, etl-token and portal-key."
    check_account; need_terraform; tf_init "$ROOT"; need_deployed
    sim_secrets
    echo "Done: the simulator's account, and the ETL tokens, portal keys and staff keys not set yet, are set (nothing is shown)." ;;
  help|-h|--help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0" ;;
  *) die "Unknown command '$CMD'. ./serena aws help lists them." ;;
esac
