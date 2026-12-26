output "cluster_id" {
  value = aws_ecs_cluster.main.id
}

output "cluster_name" {
  value = aws_ecs_cluster.main.name
}

output "buckets" {
  description = "museum => bucket name."
  value       = local.buckets
}

output "bucket_domains" {
  description = "museum => the bucket's regional domain name, the files distribution's origin."
  value       = { for m, b in aws_s3_bucket.museum : m => b.bucket_regional_domain_name }
}

output "secrets" {
  description = "The secrets ./serena aws sets."
  value = {
    cspace     = { for m, s in aws_secretsmanager_secret.cspace : m => s.name }
    etl_tokens = { for m, s in aws_secretsmanager_secret.etl_tokens : m => s.name }
    portal_key = { for m, s in aws_secretsmanager_secret.portal_key : m => s.name }
    staff_key  = { for k, s in aws_secretsmanager_secret.staff_key : k => s.name }
  }
}

output "etl_token_secret_arns" {
  value = [for s in aws_secretsmanager_secret.etl_tokens : s.arn]
}

output "execution_role_arn" {
  value = aws_iam_role.execution.arn
}

output "kms_key_arn" {
  description = "Serena's key, once its policy lets CloudWatch Logs use it."
  value       = aws_kms_key.main.arn
  depends_on  = [aws_kms_key_policy.main]
}

output "app_environment" {
  description = "Serena's settings shared by the app, the worker and the fake ETL."
  value       = local.app_environment
}

output "alert_topic_arn" {
  value = aws_sns_topic.alerts.arn
}

# For deploy/terraform/<root>/tests: terraform test reads a module's resources only through its outputs.
output "test" {
  value = {
    tables               = { for t, table in aws_dynamodb_table.main : t => { name = table.name, deletion_protection = table.deletion_protection_enabled } }
    bucket_force_destroy = { for m, b in aws_s3_bucket.museum : m => b.force_destroy }
    web_desired_count    = aws_ecs_service.web.desired_count
    worker_desired_count = aws_ecs_service.worker.desired_count
    web_cpu              = aws_ecs_task_definition.web.cpu
    web_memory           = aws_ecs_task_definition.web.memory
    portal_key_museums   = keys(aws_secretsmanager_secret.portal_key)
    staff_keys           = { for k, s in aws_secretsmanager_secret.staff_key : k => s.name }
    staff_key_setting    = local.web_environment.SERENA_STAFF_KEY_SECRET_IDS
    web_internal_files   = [for s in data.aws_iam_policy_document.web.statement : { actions = s.actions, resources = s.resources } if s.sid == "InternalFiles"]
    viewing = {
      own_key  = aws_dynamodb_table.main["viewing-record"].server_side_encryption[0].kms_key_arn == aws_kms_key.viewing.arn && aws_kms_key.viewing.arn != aws_kms_key.main.arn
      recovery = aws_dynamodb_table.main["viewing-record"].point_in_time_recovery[0].enabled
      app      = [for s in data.aws_iam_policy_document.web.statement : s.actions if s.sid == "ViewingRecordAdd"]
      locks    = length(aws_dynamodb_resource_policy.viewing)
      lock     = [for s in data.aws_iam_policy_document.viewing_lock.statement : { effect = s.effect, but = flatten([for c in s.condition : c.values if c.variable == "aws:PrincipalArn"]) }]
      reader   = [for r in aws_iam_role.viewing_reader : r.name]
      trusted  = flatten([for d in data.aws_iam_policy_document.viewing_reader_assume : [for s in d.statement : [for p in s.principals : p.identifiers]]])
    }
    cloudfront_reads = { for m, d in data.aws_iam_policy_document.museum_bucket : m => flatten([for s in d.statement : s.resources if startswith(s.sid, "CloudFront")]) }
    email_protocols  = [for s in aws_sns_topic_subscription.email : s.protocol]
    alarms_enabled = merge(
      { for k, a in aws_cloudwatch_metric_alarm.unserved : k => a.actions_enabled },
      { web-down = aws_cloudwatch_metric_alarm.web_down.actions_enabled, worker-down = aws_cloudwatch_metric_alarm.worker_down.actions_enabled },
    )
    # Which alarms email when they clear, and how many of how many windows fire them (MON-76).
    alarm_windows = merge(
      { for k, a in aws_cloudwatch_metric_alarm.unserved : k => { ok = length(coalesce(a.ok_actions, [])) > 0, fire = "${a.datapoints_to_alarm}/${a.evaluation_periods}" } },
      { for k, a in { web-5xx = aws_cloudwatch_metric_alarm.web_errors, web-down = aws_cloudwatch_metric_alarm.web_down, worker-down = aws_cloudwatch_metric_alarm.worker_down } :
      k => { ok = length(coalesce(a.ok_actions, [])) > 0, fire = "${coalesce(a.datapoints_to_alarm, a.evaluation_periods)}/${a.evaluation_periods}" } },
    )
    disk_used_filter  = { pattern = aws_cloudwatch_log_metric_filter.disk_used.pattern, value = aws_cloudwatch_log_metric_filter.disk_used.metric_transformation[0].value }
    unserved_patterns = { for k, f in aws_cloudwatch_log_metric_filter.unserved : k => f.pattern }
    dashboard = {
      name    = aws_cloudwatch_dashboard.main.dashboard_name
      alarms  = local.dashboard_widgets[0].properties.alarms
      metrics = { for w in local.dashboard_widgets : w.properties.title => w.properties.metrics if w.type == "metric" }
    }
    etl_reader_policies = { for m, p in aws_secretsmanager_secret_policy.etl_reader : m => {
      policy = jsondecode(p.policy), block_public_policy = p.block_public_policy, secret = p.secret_arn
    } }
    etl_reader_key_statements = [for s in data.aws_iam_policy_document.key.statement : s if startswith(s.sid, "EtlServer")]
  }
}
