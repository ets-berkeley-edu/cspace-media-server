# The viewing record (design: The viewing record, D343 and D345; MON-129): which signed-in staff member was sent which
# internal image. Personal data about staff, so apart from Serena's other tables: its own key, no backups that would
# outlive the 90 days, and a lock on the table itself.
#
# The table (dynamodb.tf) and its key are in every environment, so that taking a portal out of STAFF_PORTALS never
# deletes a record. The lock and the reader's role are only where there's something to read, or someone named to read
# it: setting a table's policy needs a permission the deployer may not have yet (deploy/iam/README.md).

locals {
  viewing_table  = aws_dynamodb_table.main["viewing-record"]
  viewing_locked = length(var.staff_portals) > 0 || length(var.viewing_record_readers) > 0
  # By name, not from the role: the lock must also hold while there is no role.
  viewing_reader_name = "${local.name}-viewing-record-reader"
  viewing_reader_arn  = "arn:${local.partition}:iam::${local.account_id}:role/${local.viewing_reader_name}"
}

# The account's IAM policies decide who may use it: the app and the reader below, through DynamoDB only, and whoever
# administers the account. The app's own key (kms.tf) opens nothing here.
resource "aws_kms_key" "viewing" {
  description             = "Serena ${var.env_name}: the viewing record"
  enable_key_rotation     = true
  deletion_window_in_days = var.protect_data ? 30 : 7
}

resource "aws_kms_alias" "viewing" {
  name          = "alias/${local.name}-viewing-record"
  target_key_id = aws_kms_key.viewing.key_id
}

# Nobody in the account but the reader's role reads the records, whatever their own permissions say, the deployer and
# administrators included; nobody but the app adds one; and nobody at all changes or deletes one, or copies the table. An administrator could remove the
# lock, which CloudTrail records. DynamoDB's own deletions, when a record's time is up, aren't an account principal's.
data "aws_iam_policy_document" "viewing_lock" {
  statement {
    sid       = "OnlyTheReaderReads"
    effect    = "Deny"
    actions   = ["dynamodb:GetItem", "dynamodb:BatchGetItem", "dynamodb:Query", "dynamodb:Scan", "dynamodb:PartiQLSelect"]
    resources = [local.viewing_table.arn, "${local.viewing_table.arn}/index/*"]

    principals {
      type        = "AWS"
      identifiers = ["*"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnNotEquals"
      variable = "aws:PrincipalArn"
      values   = [local.viewing_reader_arn]
    }
  }

  statement {
    sid       = "OnlyTheAppAdds"
    effect    = "Deny"
    actions   = ["dynamodb:PutItem", "dynamodb:PartiQLInsert"]
    resources = [local.viewing_table.arn]

    principals {
      type        = "AWS"
      identifiers = ["*"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalAccount"
      values   = [local.account_id]
    }

    condition {
      test     = "ArnNotEquals"
      variable = "aws:PrincipalArn"
      values   = ["arn:${local.partition}:iam::${local.account_id}:role/${aws_iam_role.web.name}"]
    }
  }

  statement {
    sid    = "NobodyChangesOrCopies"
    effect = "Deny"
    actions = ["dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:BatchWriteItem", "dynamodb:PartiQLUpdate", "dynamodb:PartiQLDelete",
    "dynamodb:CreateBackup", "dynamodb:ExportTableToPointInTime", "dynamodb:RestoreTableToPointInTime"]
    resources = [local.viewing_table.arn]

    principals {
      type        = "AWS"
      identifiers = ["*"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_dynamodb_resource_policy" "viewing" {
  count        = local.viewing_locked ? 1 : 0
  resource_arn = local.viewing_table.arn
  policy       = data.aws_iam_policy_document.viewing_lock.json
}

# The reader: only the people named in VIEWING_RECORD_READERS take it, for an hour at a time. Each time is in
# CloudTrail (AssumeRole), with who it was.
data "aws_iam_policy_document" "viewing_reader_assume" {
  count = length(var.viewing_record_readers) > 0 ? 1 : 0

  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "AWS"
      identifiers = var.viewing_record_readers
    }
  }
}

data "aws_iam_policy_document" "viewing_reader" {
  statement {
    sid       = "ViewingRecordRead"
    actions   = ["dynamodb:Query"]
    resources = [local.viewing_table.arn, "${local.viewing_table.arn}/index/*"]
  }

  statement {
    sid       = "ViewingRecordKey"
    actions   = ["kms:Decrypt"]
    resources = [aws_kms_key.viewing.arn]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["dynamodb.${var.region}.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "viewing_reader" {
  count                = length(var.viewing_record_readers) > 0 ? 1 : 0
  name                 = local.viewing_reader_name
  description          = "Reads Serena's viewing record (MON-129): only the people named in VIEWING_RECORD_READERS"
  assume_role_policy   = data.aws_iam_policy_document.viewing_reader_assume[0].json
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "viewing_reader" {
  count  = length(var.viewing_record_readers) > 0 ? 1 : 0
  name   = "serena-viewing-record-reader"
  role   = aws_iam_role.viewing_reader[0].id
  policy = data.aws_iam_policy_document.viewing_reader.json
}
