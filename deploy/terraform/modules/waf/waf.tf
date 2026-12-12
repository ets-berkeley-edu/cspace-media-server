# AWS WAF (D186, D292, D316): one web ACL for a CloudFront distribution (scope CLOUDFRONT, the personal root, whose
# provider for this module is in us-east-1 as CloudFront requires) or a load balancer (scope REGIONAL, the shared root).
# Logs redact the URI path and the query string (D16, D26).
#
# Its rules are Ops's (D316, decided December 10, 2026): UC Berkeley's Operations set them on QA's web ACL in the
# console, and QA and production keep the same ones. In order: Ops's own IP sets allowed first (allow_ip_set_names,
# which Ops maintains: the campus ranges and the CollectionSpace servers, the ETL's among them), then AWS's managed
# rule groups, and last a block on any Host header not ending in host_suffix. The rule and metric names are the ones Ops
# gave them. Without allow_ip_set_names or host_suffix (the personal environments), those two rules are left out, and
# the Common rule set's body-size rule only counts, as before D316.

data "aws_region" "current" {}

# The Apache hosts' IP set (D290), which D316 replaced with Ops's IP sets. Deleting it in the same apply as the web
# ACL's change can't work: Terraform destroys a removed resource before it updates what referred to it, and AWS WAF
# refuses to delete an IP set a web ACL still uses (production's apply of December 12, 2026 stopped there). So
# Terraform forgets it instead, and the set, unused once the web ACL has Ops's rules, is deleted by hand afterwards
# (deploy/README.md). Where there was none (QA, the personal environments without apache_cidrs), this does nothing.
removed {
  from = aws_wafv2_ip_set.apache

  lifecycle {
    destroy = false
  }
}

# Ops's IP sets, read by name: Serena never changes them (the deployer may only reference them, D316).
data "aws_wafv2_ip_set" "allow" {
  for_each = toset(var.allow_ip_set_names)
  name     = each.value
  scope    = var.scope
}

locals {
  allow_arns = [for n in var.allow_ip_set_names : data.aws_wafv2_ip_set.allow[n].arn]

  # AWS's managed rule groups, by priority, each blocking what it matches.
  managed = [
    { priority = 1, name = "AWSManagedRulesKnownBadInputsRuleSet" },
    { priority = 2, name = "AWSManagedRulesCommonRuleSet" },
    { priority = 3, name = "AWSManagedRulesLinuxRuleSet" },
    { priority = 4, name = "AWSManagedRulesUnixRuleSet" },
    { priority = 5, name = "AWSManagedRulesAmazonIpReputationList" },
    { priority = 6, name = "AWSManagedRulesAnonymousIpList" },
  ]
}

resource "aws_wafv2_web_acl" "main" {
  name  = var.name
  scope = var.scope

  default_action {
    allow {}
  }

  # Ops's IP sets, allowed before any other rule: their requests skip every rule below, including the Common rule
  # set's 8 KB body limit, which the ETL's servable lists and Manual refresh's uploads are over.
  dynamic "rule" {
    for_each = length(local.allow_arns) > 0 ? [1] : []

    content {
      name     = "allow-uc"
      priority = 0

      action {
        allow {}
      }

      statement {
        # WAF's or_statement needs at least two statements: one IP set is referenced on its own.
        dynamic "or_statement" {
          for_each = length(local.allow_arns) > 1 ? [1] : []

          content {
            dynamic "statement" {
              for_each = local.allow_arns

              content {
                ip_set_reference_statement {
                  arn = statement.value
                }
              }
            }
          }
        }

        dynamic "ip_set_reference_statement" {
          for_each = length(local.allow_arns) == 1 ? local.allow_arns : []

          content {
            arn = ip_set_reference_statement.value
          }
        }
      }

      visibility_config {
        cloudwatch_metrics_enabled = true
        metric_name                = "allow-uc"
        sampled_requests_enabled   = true
      }
    }
  }

  dynamic "rule" {
    for_each = local.managed

    content {
      name     = "AWS-${rule.value.name}"
      priority = rule.value.priority

      override_action {
        none {}
      }

      statement {
        managed_rule_group_statement {
          vendor_name = "AWS"
          name        = rule.value.name

          # Without Ops's IP sets nothing else lets the ETL's servable lists and Manual refresh's uploads past the
          # Common rule set's 8 KB body limit, so there it only counts that rule (D186, D316).
          dynamic "rule_action_override" {
            for_each = rule.value.name == "AWSManagedRulesCommonRuleSet" && length(local.allow_arns) == 0 ? [1] : []

            content {
              name = "SizeRestrictions_BODY"

              action_to_use {
                count {}
              }
            }
          }
        }
      }

      visibility_config {
        cloudwatch_metrics_enabled = true
        metric_name                = "AWS-${rule.value.name}"
        sampled_requests_enabled   = true
      }
    }
  }

  # A Host header that isn't one of ours: scanners reaching the load balancer by its address or its AWS name.
  dynamic "rule" {
    for_each = var.host_suffix == "" ? [] : [1]

    content {
      name     = "block-bogus-host"
      priority = 25

      action {
        block {}
      }

      statement {
        not_statement {
          statement {
            byte_match_statement {
              positional_constraint = "ENDS_WITH"
              search_string         = var.host_suffix

              field_to_match {
                single_header {
                  name = "host"
                }
              }

              text_transformation {
                priority = 0
                type     = "NONE"
              }
            }
          }
        }
      }

      visibility_config {
        cloudwatch_metrics_enabled = true
        metric_name                = "block-bogus-host"
        sampled_requests_enabled   = true
      }
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = var.name
    sampled_requests_enabled   = true
  }
}

# WAF's log group's name must start with aws-waf-logs-.
resource "aws_cloudwatch_log_group" "waf" {
  name              = "aws-waf-logs-${var.name}"
  retention_in_days = var.log_retention_days
}

data "aws_iam_policy_document" "waf_logs" {

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.waf.arn}:*"]

    principals {
      type        = "Service"
      identifiers = ["delivery.logs.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }

    condition {
      test     = "ArnLike"
      variable = "aws:SourceArn"
      values   = ["arn:${var.partition}:logs:${data.aws_region.current.region}:${var.account_id}:*"]
    }
  }
}

resource "aws_cloudwatch_log_resource_policy" "waf" {
  policy_name     = "${var.name}-waf-logs"
  policy_document = data.aws_iam_policy_document.waf_logs.json
}

resource "aws_wafv2_web_acl_logging_configuration" "main" {
  resource_arn            = aws_wafv2_web_acl.main.arn
  log_destination_configs = [aws_cloudwatch_log_group.waf.arn]

  redacted_fields {
    uri_path {}
  }

  redacted_fields {
    query_string {}
  }

  depends_on = [aws_cloudwatch_log_resource_policy.waf]
}
