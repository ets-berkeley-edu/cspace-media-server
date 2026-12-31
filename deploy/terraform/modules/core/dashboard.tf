# The environment's CloudWatch dashboard, serena-<env> (D328): the alarms' states at the top, then the numbers they
# watch, and the tasks' memory and disk (D336), so one page shows whether Serena is well and what fired. It sends
# nothing. CloudWatch → Dashboards in the console, or the link ./serena aws status prints.
#
# The alarm widget takes ARNs, built from the alarms' names so that the body is known at plan (terraform test reads
# it). The first three dashboards in an account are free, then $3 a month each.

locals {
  alarm_names = concat(
    [aws_cloudwatch_metric_alarm.web_down.alarm_name, aws_cloudwatch_metric_alarm.worker_down.alarm_name, aws_cloudwatch_metric_alarm.web_errors.alarm_name],
    [for k in keys(local.unserved_alarms) : "${local.name}-${k}"],
  )
  alb_dimensions = ["LoadBalancer", var.load_balancer_arn_suffix, "TargetGroup", var.target_group_arn_suffix]

  dashboard_widgets = [
    {
      type = "alarm", x = 0, y = 0, width = 24, height = 4
      properties = {
        title  = "Alarms"
        alarms = [for n in local.alarm_names : "arn:${var.partition}:cloudwatch:${var.region}:${var.account_id}:alarm:${n}"]
      }
    },
    {
      type = "metric", x = 0, y = 4, width = 12, height = 6
      properties = {
        title  = "Healthy app tasks"
        region = var.region
        view   = "timeSeries"
        period = 60
        stat   = "Minimum"
        metrics = [
          concat(["AWS/ApplicationELB", "HealthyHostCount"], local.alb_dimensions, [{ label = "Healthy" }]),
          concat(["AWS/ApplicationELB", "UnHealthyHostCount"], local.alb_dimensions, [{ label = "Unhealthy" }]),
        ]
      }
    },
    {
      type = "metric", x = 12, y = 4, width = 12, height = 6
      properties = {
        title  = "App answers"
        region = var.region
        view   = "timeSeries"
        period = 300
        stat   = "Sum"
        metrics = [
          concat(["AWS/ApplicationELB", "RequestCount"], local.alb_dimensions, [{ label = "Requests" }]),
          concat(["AWS/ApplicationELB", "HTTPCode_Target_4XX_Count"], local.alb_dimensions, [{ label = "4xx" }]),
          concat(["AWS/ApplicationELB", "HTTPCode_Target_5XX_Count"], local.alb_dimensions, [{ label = "5xx" }]),
        ]
      }
    },
    {
      type = "metric", x = 0, y = 10, width = 8, height = 6
      properties = {
        title  = "CPU (%)"
        region = var.region
        view   = "timeSeries"
        period = 300
        stat   = "Average"
        metrics = [
          ["AWS/ECS", "CPUUtilization", "ClusterName", aws_ecs_cluster.main.name, "ServiceName", aws_ecs_service.web.name, { label = "App" }],
          ["AWS/ECS", "CPUUtilization", "ClusterName", aws_ecs_cluster.main.name, "ServiceName", aws_ecs_service.worker.name, { label = "Worker" }],
        ]
      }
    },
    {
      type = "metric", x = 8, y = 10, width = 8, height = 6
      properties = {
        title  = "Memory (%)"
        region = var.region
        view   = "timeSeries"
        period = 300
        yAxis  = { left = { min = 0, max = 100 } }
        metrics = [
          ["AWS/ECS", "MemoryUtilization", "ClusterName", aws_ecs_cluster.main.name, "ServiceName", aws_ecs_service.web.name, { stat = "Average", label = "App, average" }],
          ["AWS/ECS", "MemoryUtilization", "ClusterName", aws_ecs_cluster.main.name, "ServiceName", aws_ecs_service.web.name, { stat = "Maximum", label = "App, highest" }],
          ["AWS/ECS", "MemoryUtilization", "ClusterName", aws_ecs_cluster.main.name, "ServiceName", aws_ecs_service.worker.name, { stat = "Average", label = "Worker, average" }],
          ["AWS/ECS", "MemoryUtilization", "ClusterName", aws_ecs_cluster.main.name, "ServiceName", aws_ecs_service.worker.name, { stat = "Maximum", label = "Worker, highest" }],
        ]
      }
    },
    # The app tasks' own disk, where fetched files are checked (not S3), measured at each fetch (alerts.tf): no fetches,
    # no points. The highest shows how near it came to full; the lowest should stay level, or files are left behind.
    {
      type = "metric", x = 16, y = 10, width = 8, height = 6
      properties = {
        title  = "App disk (%), at each fetch"
        region = var.region
        view   = "timeSeries"
        period = 300
        yAxis  = { left = { min = 0, max = 100 } }
        metrics = [
          [local.metric_namespace, "DiskUsed", { stat = "Maximum", label = "Highest" }],
          [local.metric_namespace, "DiskUsed", { stat = "Minimum", label = "Lowest" }],
        ]
      }
    },
    # Only the reasons that point to a problem in Serena or CollectionSpace (alerts.tf), not every unserved request: Past
    # requests has those. The metrics get a point only when one happens, so each is drawn through FILL, as 0 the rest of
    # the time: a good week is a flat line, not "No data available".
    {
      type = "metric", x = 0, y = 16, width = 24, height = 6
      properties = {
        title  = "Unserved: Serena or CollectionSpace problems (15 minutes)"
        region = var.region
        view   = "timeSeries"
        period = 900
        stat   = "Sum"
        yAxis  = { left = { min = 0 } }
        metrics = concat(
          [for k, m in local.unserved_metrics : [{ expression = "FILL(${replace(k, "-", "_")}, 0)", label = m.reason, id = "${replace(k, "-", "_")}_filled" }]],
          [for k, m in local.unserved_metrics : [local.metric_namespace, m.metric, { id = replace(k, "-", "_"), visible = false }]],
        )
      }
    },
  ]
}

resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = local.name
  dashboard_body = jsonencode({ widgets = local.dashboard_widgets })

  depends_on = [aws_cloudwatch_metric_alarm.unserved, aws_cloudwatch_metric_alarm.web_down, aws_cloudwatch_metric_alarm.worker_down, aws_cloudwatch_metric_alarm.web_errors]
}
