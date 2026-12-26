# Serena's secrets (D191), created empty: Terraform never holds a value, so none is in its state. ./serena aws sets
# them (deploy/README.md): cspace-secret <museum> asks for the read-only account; etl-token <museum> and portal-key
# <museum> generate and print a value once, and so does staff-key <museum> <portal>. With the simulator, ./serena aws deploy sets every museum's account to the
# simulator's synthetic one and makes the ETL tokens and portal keys itself. The CloudFront signing key's private key
# is made and stored by ./serena aws (cdn-key; the first deploy makes one, D200).

resource "aws_secretsmanager_secret" "cspace" {
  for_each    = toset(local.museums)
  name        = "${local.name}/${each.key}/cspace"
  description = "Serena: ${each.key}'s read-only CollectionSpace account {\"username\", \"password\"} (design: Image fetch)."
  kms_key_id  = aws_kms_key.main.arn

  # Where data matters a deleted secret is kept 30 days; elsewhere it goes at once, so the environment can be destroyed
  # and created again under the same name.
  recovery_window_in_days = var.protect_data ? 30 : 0
}

resource "aws_secretsmanager_secret" "etl_tokens" {
  for_each                = toset(local.museums)
  name                    = "${local.name}/${each.key}/etl-tokens"
  description             = "Serena: ${each.key}'s ETL API tokens {\"current\", \"previous\"} (design: The ETL API)."
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = var.protect_data ? 30 : 0
}

# For museums that serve restricted files with a portal's signed link (signed_access_kinds in their configuration).
resource "aws_secretsmanager_secret" "portal_key" {
  for_each                = toset(local.signed_museums)
  name                    = "${local.name}/${each.key}/portal-signing-key"
  description             = "Serena: ${each.key}'s portal signing keys {\"current\": {\"kid\", \"key\"}, \"previous\"} (design: Signed links)."
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = var.protect_data ? 30 : 0
}

# For museums whose portals may ask for internal images for signed-in staff (STAFF_PORTALS; MON-129): one a portal, so
# that one portal's key can be rotated or withdrawn alone. Serena serves nothing to staff until ./serena aws staff-key
# puts a key in it.
resource "aws_secretsmanager_secret" "staff_key" {
  for_each                = local.staff_keys
  name                    = "${local.name}/${each.value.museum}/staff-key-${each.value.portal}"
  description             = "Serena: the keys ${each.value.portal} signs ${each.value.museum}'s staff links with {\"current\": {\"kid\", \"key\"}, \"previous\"} (design: Internal images for signed-in staff)."
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = var.protect_data ? 30 : 0
}

# The private key that signs the URLs of the museums' files (design: Signed URLs; D200): {"key_pair_id", "private_key"}.
# Only the app reads it. While ./serena aws cdn-key waits for a new public key to be trusted, the new private key is
# kept in this secret's AWSPENDING version, never in a file.
resource "aws_secretsmanager_secret" "cdn_key" {
  name                    = "${local.name}/cloudfront-signing-key"
  description             = "Serena: the CloudFront signing key {\"key_pair_id\", \"private_key\"} (design: Signed URLs)."
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = var.protect_data ? 30 : 0
}

# Where a museum's ETL server has an IAM role (ETL_READER_ROLE_ARNS; D275, DP15), it reads its token itself, from this
# account or another: the secret's policy lets that role read its value, and the key's policy (kms.tf) lets it decrypt
# only through Secrets Manager and only for this secret. Nothing else: not another museum's token, not a secret's
# description or versions, not a change. In another account, the role also needs its own policy allowing the same two
# actions on this secret and the key (deploy/README.md). Secrets Manager refuses a policy that would make the secret
# public.
resource "aws_secretsmanager_secret_policy" "etl_reader" {
  for_each            = var.etl_reader_role_arns
  secret_arn          = aws_secretsmanager_secret.etl_tokens[each.key].arn
  block_public_policy = true
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "EtlServerReadsItsToken"
      Effect    = "Allow"
      Principal = { AWS = each.value }
      Action    = "secretsmanager:GetSecretValue"
      Resource  = "*"
    }]
  })
}
