# terraform test (run from deploy/terraform/personal after terraform init -backend=false). Plans against a simulated
# AWS provider: nothing is created and no sign-in is needed. Resources inside a module are read through its test
# output (terraform test can't address them directly).

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }

  mock_data "aws_partition" {
    defaults = {
      partition = "aws"
    }
  }

  mock_data "aws_availability_zones" {
    defaults = {
      names = ["us-west-2a", "us-west-2b", "us-west-2c"]
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{}"
    }
  }

  mock_data "aws_ec2_managed_prefix_list" {
    defaults = {
      id = "pl-82a045eb"
    }
  }
}

mock_provider "aws" {
  alias = "us_east_1"
}

variables {
  account_id    = "123456789012"
  region        = "us-west-2"
  env_name      = "dev"
  image_uri     = "123456789012.dkr.ecr.us-west-2.amazonaws.com/serena-dev:abc1234"
  allowed_cidrs = ["203.0.113.7/32"]
  tenants       = { pahma = "https://pahma.qa.collectionspace.org" }
}

run "names_and_sizes" {
  command = plan

  assert {
    condition     = output.cluster_name == "serena-dev"
    error_message = "The cluster is named serena-<env>; ./serena aws status and logs rely on it."
  }

  assert {
    condition     = length(module.core.test.tables) == 11 && module.core.test.tables["servability"].name == "serena-dev-servability"
    error_message = "The eleven tables from tables.json, named <SERENA_TABLE_PREFIX>-<table>."
  }

  assert {
    condition     = output.buckets["pahma"] == "serena-dev-pahma-123456789012-us-west-2"
    error_message = "One bucket per museum, its name including the account and region, so it is unique."
  }

  assert {
    condition     = module.core.test.web_desired_count == 1 && module.core.test.worker_desired_count == 1
    error_message = "One web task and one worker run by default."
  }

  assert {
    condition     = module.core.test.web_cpu == "1024" && module.core.test.web_memory == "2048"
    error_message = "The web task has 1 vCPU and 2 GB by default."
  }

  assert {
    condition     = length(module.simulator) == 0 && output.fake_etl == null
    error_message = "Without simulated_cspace there is no simulator and no fake ETL."
  }

  assert {
    condition     = length(module.waf) == 0
    error_message = "WAF is off by default."
  }

  assert {
    condition     = length(module.core.test.portal_key_museums) == 0
    error_message = "PAHMA has no signed access, so no portal signing key."
  }

  assert {
    condition     = !output.delivery && module.files.test.key_groups == 0 && length(module.files.test.behavior_paths) == 3 && module.files.test.default_origin == "app"
    error_message = "Without a signing key (cdn_keys = false) nothing is delivered: no key group, and only the admin app's files and the two unavailable-image behaviors."
  }

  assert {
    condition     = length(module.files.test.static_files) == 3 && contains(module.files.test.static_files, "pahma/unavailable.svg") && contains(module.files.test.static_files, "default/placeholder.svg")
    error_message = "The static bucket holds each museum's and the default unavailable image, and the generic placeholder (D199)."
  }

  assert {
    condition     = length(module.core.test.email_protocols) == 0 && module.core.test.alarms_enabled["web-down"]
    error_message = "No email subscription without alert_email; the alarms act while the environment runs."
  }

  assert {
    condition     = length(module.core.test.unserved_patterns) == 5 && module.core.test.unserved_patterns["cspace-refused"] == "{ $.message = \"unserved\" && $.reason = \"cspace_refused\" }" && module.core.test.unserved_patterns["cspace-errors"] == "{ $.message = \"unserved\" && $.reason = \"cspace_error\" }"
    error_message = "Five metric filters on unserved requests, from the app's log lines (D202, D203; cspace_error split from cspace_refused November 6, 2026; fetch_busy D336)."
  }

  assert {
    condition     = !contains(keys(module.core.test.alarms_enabled), "cspace-errors") && !contains(keys(module.core.test.alarms_enabled), "fetch-busy") && contains(keys(module.core.test.alarms_enabled), "cspace-refused")
    error_message = "No cspace-errors alarm without cspace_errors_alarm (production only, D317), and none for fetch-busy (D336); their metrics stay."
  }

  assert {
    condition     = alltrue([for k in ["internal-errors", "cspace-refused", "cspace-unavailable", "web-5xx"] : module.core.test.alarm_windows[k] == { ok = false, fire = "2/3" }]) && module.core.test.alarm_windows["web-down"] == { ok = true, fire = "5/5" } && module.core.test.alarm_windows["worker-down"] == { ok = true, fire = "10/10" }
    error_message = "The alarms that count requests fire on 2 of 3 windows and send no cleared email; the two down alarms email when they clear (MON-76)."
  }

  assert {
    condition     = module.core.test.dashboard.name == "serena-dev" && length(module.core.test.dashboard.alarms) == 6 && contains(module.core.test.dashboard.alarms, "arn:aws:cloudwatch:us-west-2:123456789012:alarm:serena-dev-web-5xx") && length([for m in module.core.test.dashboard.metrics["Unserved: Serena or CollectionSpace problems (15 minutes)"] : m if length(m) == 3]) == 5 && length([for m in module.core.test.dashboard.metrics["Unserved: Serena or CollectionSpace problems (15 minutes)"] : m if length(m) == 1 && startswith(try(m[0].expression, ""), "FILL(")]) == 5
    error_message = "The dashboard serena-<env> shows every alarm (the 5xx alarm too) and all five unserved metrics, those without an alarm included (D328, D336), each drawn as 0 when it has no data."
  }

  assert {
    condition     = length(module.core.test.dashboard.metrics["Memory (%)"]) == 4 && length(module.core.test.dashboard.metrics["App disk (%), at each fetch"]) == 2 && module.core.test.disk_used_filter.value == "$.disk_used_percent"
    error_message = "The dashboard graphs the app's and the worker's memory, and the app's disk from the figure it logs at each fetch (D336)."
  }
}

run "cspace_errors_alarm" {
  command = plan

  variables {
    cspace_errors_alarm = true
  }

  assert {
    condition     = length(module.core.test.alarms_enabled) == 6 && module.core.test.alarms_enabled["cspace-errors"]
    error_message = "cspace_errors_alarm (production, D317) adds the alarm on 20 or more cspace_error in 15 minutes."
  }

  assert {
    condition     = length(module.core.test.dashboard.alarms) == 7 && contains(module.core.test.dashboard.alarms, "arn:aws:cloudwatch:us-west-2:123456789012:alarm:serena-dev-cspace-errors")
    error_message = "The dashboard shows the cspace-errors alarm where there is one (D328)."
  }
}

run "delivery" {
  command = plan

  variables {
    cdn_keys    = true
    alert_email = "alerts@example.org"
    tenants = {
      pahma     = "https://pahma.qa.collectionspace.org"
      cinefiles = "https://cinefiles.qa.collectionspace.org"
    }
  }

  override_data {
    target = module.files.data.aws_ssm_parameter.cdn_keys
    values = {
      insecure_value = "[{\"name\": \"serena-dev-20261020000000\", \"public_key\": \"-----BEGIN PUBLIC KEY-----\\nMOCK\\n-----END PUBLIC KEY-----\\n\"}, {\"name\": \"serena-dev-20261021000000\", \"public_key\": \"-----BEGIN PUBLIC KEY-----\\nMOCK2\\n-----END PUBLIC KEY-----\\n\"}]"
    }
  }

  assert {
    condition     = output.delivery && length(output.cdn_key_ids) == 2 && contains(keys(output.cdn_key_ids), "serena-dev-20261021000000")
    error_message = "Both public keys in the SSM parameter, current and previous, are trusted (D200)."
  }

  assert {
    condition     = length(module.files.test.behavior_paths) == 5 && contains(module.files.test.behavior_paths, "/cinefiles/objects/*")
    error_message = "With a signing key, each museum's files get a behavior of their own (D195)."
  }

  assert {
    condition     = sort(module.files.test.signed_paths) == sort([for p in module.files.test.behavior_paths : p if endswith(p, "/objects/*")]) && length(module.files.test.signed_paths) == 2
    error_message = "A museum's files are delivered only with a signed URL."
  }

  assert {
    condition     = join("; ", module.files.test.static_cache) == "public, max-age=300"
    error_message = "CloudFront keeps the unavailable images five minutes, not its default of a day (MON-126)."
  }

  assert {
    condition     = module.core.test.email_protocols == ["email"]
    error_message = "alert_email subscribes one address to the alert topic (D201)."
  }
}

run "paused_alarms_are_silent" {
  command = plan

  variables {
    running = false
  }

  assert {
    condition     = length(module.core.test.alarms_enabled) == 5 && alltrue([for enabled in values(module.core.test.alarms_enabled) : !enabled])
    error_message = "A paused environment sends no alarm (D204)."
  }
}

run "paused" {
  command = plan

  variables {
    running = false
  }

  assert {
    condition     = module.core.test.web_desired_count == 0 && module.core.test.worker_desired_count == 0
    error_message = "./serena aws pause (running = false) stops both services."
  }
}

run "simulated" {
  command = plan

  variables {
    simulated_cspace   = true
    devtools_image_uri = "123456789012.dkr.ecr.us-west-2.amazonaws.com/serena-dev-devtools:abc1234"
    tenants = {
      pahma     = "http://fakecspace.serena-dev.internal:8180/pahma"
      cinefiles = "http://fakecspace.serena-dev.internal:8180/cinefiles"
    }
  }

  assert {
    condition     = length(module.simulator) == 1 && output.fake_etl.task_definition == "serena-dev-fake-etl"
    error_message = "With simulated_cspace, the simulator runs and the fake ETL's task definition exists."
  }

  assert {
    condition     = module.core.test.portal_key_museums == ["cinefiles"]
    error_message = "Cinefiles has signed access, so it gets a portal signing key."
  }
}

run "simulator_refuses_a_real_server" {
  command = plan

  variables {
    simulated_cspace   = true
    devtools_image_uri = "123456789012.dkr.ecr.us-west-2.amazonaws.com/serena-dev-devtools:abc1234"
  }

  expect_failures = [var.tenants]
}

run "protected" {
  command = plan

  variables {
    protect_data = true
  }

  assert {
    condition     = module.core.test.tables["servability"].deletion_protection && !module.core.test.bucket_force_destroy["pahma"]
    error_message = "protect_data turns on deletion protection and keeps the buckets from being emptied."
  }
}

run "waf" {
  command = plan

  variables {
    waf = true
  }

  assert {
    condition     = module.waf[0].test.scope == "CLOUDFRONT" && length(module.waf[0].test.rule_names) == 6 && module.waf[0].test.body_size_counted && contains(module.waf[0].test.rule_names, "AWS-AWSManagedRulesCommonRuleSet") && !contains(module.waf[0].test.rule_names, "allow-uc")
    error_message = "WAF on the distribution (D186): AWS's managed rule groups, without Ops's IP sets or Host check (D316)."
  }
}

run "staff_portals" {
  command = plan

  variables {
    staff_portals = { pahma = ["webapps"] }
    cdn_keys      = true
  }

  override_data {
    target = module.files.data.aws_ssm_parameter.cdn_keys
    values = {
      insecure_value = "[{\"name\": \"serena-dev-20261020000000\", \"public_key\": \"-----BEGIN PUBLIC KEY-----\\nMOCK\\n-----END PUBLIC KEY-----\\n\"}]"
    }
  }

  assert {
    condition     = keys(module.core.test.staff_keys) == ["pahma/webapps"] && module.files.test.uncached_paths == ["/pahma/internal/objects/*"] && contains(module.files.test.signed_paths, "/pahma/internal/objects/*")
    error_message = "A portal in STAFF_PORTALS gets a secret for its staff key, and the museum's internal files a signed, uncached path (MON-129)."
  }
}
