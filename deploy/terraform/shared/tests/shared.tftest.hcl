# terraform test (run from deploy/terraform/shared after terraform init -backend=false). Plans the shared root (QA and
# production, the split) against a simulated AWS provider (D298): nothing is created and no sign-in is needed.
# Resources inside a module are read through its test output.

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

  mock_data "aws_region" {
    defaults = {
      region = "us-west-2"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{}"
    }
  }

  mock_data "aws_wafv2_ip_set" {
    defaults = {
      arn = "arn:aws:wafv2:us-west-2:123456789012:regional/ipset/ops-set/00000000-0000-0000-0000-000000000000"
    }
  }

  mock_data "aws_subnet" {
    defaults = {
      vpc_id = "vpc-0123456789abcdef0"
    }
  }

  mock_resource "aws_cloudfront_function" {
    defaults = {
      arn = "arn:aws:cloudfront::123456789012:function/serena-qa-files"
    }
  }
}

variables {
  account_id      = "123456789012"
  region          = "us-west-2"
  env_name        = "qa"
  image_uri       = "123456789012.dkr.ecr.us-west-2.amazonaws.com/serena-qa:abc1234"
  tenants         = { pahma = "https://pahma.qa.collectionspace.org" }
  vpc_id          = "vpc-0123456789abcdef0"
  app_subnet_ids  = ["subnet-0aaaaaaaaaaaaaaa1", "subnet-0aaaaaaaaaaaaaaa2"]
  lb_subnet_ids   = ["subnet-0bbbbbbbbbbbbbbb1", "subnet-0bbbbbbbbbbbbbbb2"]
  domain_name     = "serena-qa.example.edu"
  certificate_arn = "arn:aws:acm:us-west-2:123456789012:certificate/00000000-0000-0000-0000-000000000000"
  apache_cidrs    = ["192.0.2.10/32", "192.0.2.11/32"]
  etl_cidrs       = ["198.51.100.5/32"]
  admin_cidrs     = ["203.0.113.0/24", "203.0.114.0/24", "203.0.115.0/24", "203.0.116.0/24"]
  cdn_keys        = true

  waf_allow_ip_sets = ["ucb-ipv4", "ucb-ipv6", "cspace_servers"]
  waf_host_suffix   = "example.edu"
}

override_data {
  target = module.files.data.aws_ssm_parameter.cdn_keys
  values = {
    insecure_value = "[{\"name\": \"serena-qa-20261029000000\", \"public_key\": \"-----BEGIN PUBLIC KEY-----\\nMOCK\\n-----END PUBLIC KEY-----\\n\"}]"
  }
}

run "the_split" {
  command = plan

  assert {
    condition     = !contains(keys(module.core.test.alarms_enabled), "cspace-errors") && contains(keys(module.core.test.unserved_patterns), "cspace-errors")
    error_message = "QA (no cspace_errors_alarm) has the cspace-errors metric but not its alarm (D317)."
  }

  assert {
    condition     = !aws_lb.main.internal && aws_lb.main.idle_timeout == 300
    error_message = "An internet-facing load balancer whose idle timeout lets a first fetch finish (D289, D295)."
  }

  assert {
    condition     = aws_lb.main.enable_http2 == false
    error_message = "The load balancer speaks HTTP/1.1 only, as Operations have it (D309)."
  }

  assert {
    condition     = aws_lb_listener.https.protocol == "HTTPS" && aws_lb_listener.https.port == 443 && aws_lb_listener.https.certificate_arn == var.certificate_arn
    error_message = "One HTTPS listener with the ACM certificate (D294); no port 80 (TQ5)."
  }

  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.alb_https) == 7 && alltrue([for r in aws_vpc_security_group_ingress_rule.alb_https : r.from_port == 443])
    error_message = "The load balancer admits HTTPS from the Apache hosts, the ETL server and the campus ranges only (D291)."
  }

  assert {
    condition     = length(aws_lb_listener_rule.allow) == 3 && aws_lb_listener_rule.deny["etl"].action[0].fixed_response[0].status_code == "403" && aws_lb_listener_rule.deny["admin"].priority == 299
    error_message = "/etl/ and /admin reach the app only from their address lists (one rule for the ETL server, two for four campus ranges, at most 5 values a rule); from anywhere else, 403 (D291)."
  }

  assert {
    condition     = module.files.test.default_origin == "static" && length(module.files.test.behavior_paths) == 3 && !contains(module.files.test.behavior_paths, "/admin/assets/*")
    error_message = "CloudFront has only the file paths and the unavailable images: no app origin, no admin app files (D293, D296, D298)."
  }

  assert {
    condition     = module.files.test.signed_paths == ["/pahma/objects/*"]
    error_message = "A museum's files only with a signed URL (D195)."
  }

  assert {
    condition     = module.files.test.cors_origins == { files = toset(["*"]), static = toset(["*"]) }
    error_message = "The files and the unavailable images carry Access-Control-Allow-Origin: * for viewers that read them from script (D205)."
  }

  assert {
    condition     = !strcontains(aws_cloudfront_function.files.code, "ALLOWED") && strcontains(aws_cloudfront_function.files.code, "(pahma)")
    error_message = "The files' function only removes the museum from the path: no address rule (D307)."
  }

  assert {
    condition     = module.waf[0].test.scope == "REGIONAL" && length(aws_wafv2_web_acl_association.alb) == 1 && length(module.waf[0].test.rule_names) == 8 && !module.waf[0].test.body_size_counted && contains(module.waf[0].test.rule_names, "allow-uc") && contains(module.waf[0].test.rule_names, "block-bogus-host") && contains(module.waf[0].test.rule_names, "AWS-AWSManagedRulesCommonRuleSet") && contains(module.waf[0].test.rule_names, "AWS-AWSManagedRulesAnonymousIpList")
    error_message = "A regional web ACL on the load balancer (D292) with Ops's rules: their IP sets allowed, AWS's six managed rule groups, and the Host check (D316)."
  }

  assert {
    condition     = module.core.test.web_desired_count == 2 && output.url == "https://serena-qa.example.edu"
    error_message = "Two app tasks (D188), at the campus name (D293)."
  }

  assert {
    condition     = length(aws_vpc_endpoint.s3) == 0 && length(module.simulator) == 0
    error_message = "No gateway endpoints unless asked (D303); no simulator unless asked."
  }

  # EC2 refuses any other character in a security group's or a rule's description (an apostrophe stopped the stage 2
  # rehearsal's first deploy); the simulated provider doesn't check.
  assert {
    condition = alltrue([for d in concat(
      [aws_security_group.alb.description, aws_security_group.web.description, aws_security_group.worker.description],
      [for r in aws_vpc_security_group_ingress_rule.alb_https : r.description],
      [aws_vpc_security_group_egress_rule.alb_to_web.description, aws_vpc_security_group_ingress_rule.web_from_alb.description],
      [aws_vpc_security_group_egress_rule.web_out.description, aws_vpc_security_group_egress_rule.worker_out.description],
    ) : can(regex("^[a-zA-Z0-9. _:/()#,@\\[\\]+=&;{}!$*-]*$", d))])
    error_message = "Security group and rule descriptions use only the characters EC2 allows."
  }
}

run "simulator_museum" {
  command = plan

  variables {
    simulated_cspace         = true
    devtools_image_uri       = "123456789012.dkr.ecr.us-west-2.amazonaws.com/serena-qa-devtools:abc1234"
    tenants                  = { pahma = "http://fakecspace.serena-qa.internal:8180/pahma" }
    create_gateway_endpoints = true
  }

  override_data {
    target = data.aws_route_table.app
    values = {
      id = "rtb-0ccccccccccccccc1"
    }
  }

  assert {
    condition     = length(module.simulator) == 1 && output.load_balancer_url == "https://serena-qa.example.edu"
    error_message = "Stage 2's simulator museum (D300); the fake ETL calls the campus name."
  }

  assert {
    condition     = length(aws_vpc_endpoint.s3) == 1 && aws_vpc_endpoint.s3[0].route_table_ids == toset(["rtb-0ccccccccccccccc1"])
    error_message = "With create_gateway_endpoints, S3 and DynamoDB endpoints on the app subnets' route tables (D303)."
  }
}

run "no_waf" {
  command = plan

  variables {
    waf          = false
    apache_cidrs = []
  }

  assert {
    condition     = length(module.waf) == 0 && length(aws_wafv2_web_acl_association.alb) == 0 && length(aws_vpc_security_group_ingress_rule.alb_https) == 5
    error_message = "WAF can be switched off; without Apache hosts only the ETL and campus ranges are admitted."
  }
}

run "waf_one_ip_set_and_no_host_check" {
  command = plan

  variables {
    waf_allow_ip_sets = ["cspace_servers"]
    waf_host_suffix   = ""
  }

  assert {
    condition     = length(module.waf[0].test.rule_names) == 7 && contains(module.waf[0].test.rule_names, "allow-uc") && !contains(module.waf[0].test.rule_names, "block-bogus-host")
    error_message = "One IP set is allowed on its own (WAF's or needs two); without a host suffix, no Host check (D316)."
  }
}

run "waf_without_ops_rules" {
  command = plan

  variables {
    waf_allow_ip_sets = []
    waf_host_suffix   = ""
  }

  assert {
    condition     = length(module.waf[0].test.rule_names) == 6 && !contains(module.waf[0].test.rule_names, "allow-uc") && module.waf[0].test.body_size_counted
    error_message = "Without Ops's IP sets and host suffix, only AWS's managed rule groups, the Common rule set's body-size rule only counting so uploads pass (D316)."
  }
}

run "a_waf_ip_set_name_waf_refuses" {
  command = plan

  variables {
    waf_allow_ip_sets = ["ucb ipv4"]
  }

  expect_failures = [var.waf_allow_ip_sets]
}

run "open_images" {
  command = plan

  variables {
    open_images = true
  }

  assert {
    condition     = [for r in aws_vpc_security_group_ingress_rule.alb_https : r.cidr_ipv4] == ["0.0.0.0/0"] && alltrue([for r in aws_vpc_security_group_ingress_rule.alb_https : r.from_port == 443 && r.to_port == 443])
    error_message = "With open_images, the load balancer admits HTTPS from anyone, and nothing else (D311)."
  }

  assert {
    condition     = length(aws_lb_listener_rule.allow) == 3 && aws_lb_listener_rule.deny["etl"].action[0].fixed_response[0].status_code == "403" && aws_lb_listener_rule.deny["admin"].action[0].fixed_response[0].status_code == "403"
    error_message = "/etl/ and /admin still reach the app only from their address lists (D291, D311)."
  }

  assert {
    condition     = aws_security_group.alb.description == "Serena load balancer. HTTPS from the Apache hosts, the ETL servers, campus and VPN only."
    error_message = "The group's description doesn't change: a new one would replace the group (D311)."
  }
}

run "etl_readers" {
  command = plan

  override_resource {
    target          = module.core.aws_secretsmanager_secret.etl_tokens["pahma"]
    override_during = plan
    values = {
      arn = "arn:aws:secretsmanager:us-west-2:123456789012:secret:serena-qa/pahma/etl-tokens-AbCdEf"
    }
  }

  override_resource {
    target          = module.core.aws_secretsmanager_secret.etl_tokens["cinefiles"]
    override_during = plan
    values = {
      arn = "arn:aws:secretsmanager:us-west-2:123456789012:secret:serena-qa/cinefiles/etl-tokens-GhIjKl"
    }
  }

  variables {
    tenants = {
      pahma     = "https://pahma.qa.collectionspace.org"
      cinefiles = "https://cinefiles.qa.collectionspace.org"
    }
    etl_reader_role_arns = {
      pahma     = "arn:aws:iam::444455556666:role/etl-server"
      cinefiles = "arn:aws:iam::444455556666:role/etl-server"
    }
  }

  assert {
    condition     = alltrue([for m, p in module.core.test.etl_reader_policies : p.block_public_policy && length(p.policy.Statement) == 1 && p.policy.Statement[0].Effect == "Allow" && p.policy.Statement[0].Principal.AWS == var.etl_reader_role_arns[m] && p.policy.Statement[0].Action == "secretsmanager:GetSecretValue"])
    error_message = "Each listed museum's ETL token secret lets its ETL server's role read its value, and nothing else; never a public policy (D275, DP15)."
  }

  assert {
    condition     = length(module.core.test.etl_reader_key_statements) == 2 && alltrue([for s in module.core.test.etl_reader_key_statements : s.actions == toset(["kms:Decrypt"])])
    error_message = "One key policy statement a museum, allowing only kms:Decrypt."
  }

  assert {
    condition     = alltrue([for s in module.core.test.etl_reader_key_statements : length(s.condition) == 2 && contains([for c in s.condition : "${c.test} ${c.variable} ${join(",", c.values)}"], "StringEquals kms:ViaService secretsmanager.us-west-2.amazonaws.com")])
    error_message = "The ETL server's role decrypts only through Secrets Manager."
  }

  assert {
    condition     = alltrue([for m, p in module.core.test.etl_reader_policies : length([for s in module.core.test.etl_reader_key_statements : s if one(s.principals).identifiers == toset([var.etl_reader_role_arns[m]]) && contains([for c in s.condition : "${c.test} ${c.variable} ${join(",", c.values)}"], "StringEquals kms:EncryptionContext:SecretARN ${p.secret}")]) >= 1])
    error_message = "Each statement lets the role decrypt only its museum's token secret (kms:EncryptionContext:SecretARN)."
  }

  assert {
    condition     = output.etl_readers == "cinefiles=arn:aws:iam::444455556666:role/etl-server pahma=arn:aws:iam::444455556666:role/etl-server"
    error_message = "./serena aws status reads which museums' ETL servers read their tokens with a role."
  }
}

run "no_etl_readers" {
  command = plan

  assert {
    condition     = length(module.core.test.etl_reader_policies) == 0 && length(module.core.test.etl_reader_key_statements) == 0 && output.etl_readers == ""
    error_message = "Without ETL_READER_ROLE_ARNS no secret has a policy and the key's policy is as before: the ETL uses a token file."
  }
}

run "an_etl_reader_for_a_museum_not_served" {
  command = plan

  variables {
    etl_reader_role_arns = { cinefiles = "arn:aws:iam::444455556666:role/etl-server" }
  }

  expect_failures = [var.etl_reader_role_arns]
}

run "an_etl_reader_that_isnt_a_role" {
  command = plan

  variables {
    etl_reader_role_arns = { pahma = "arn:aws:iam::444455556666:user/someone" }
  }

  expect_failures = [var.etl_reader_role_arns]
}

run "a_subnet_outside_the_vpc" {
  command = plan

  override_data {
    target = data.aws_subnet.lb
    values = {
      vpc_id = "vpc-0ffffffffffffffff"
    }
  }

  expect_failures = [data.aws_subnet.lb]
}

run "staff_portals" {
  command = plan

  variables {
    tenants = {
      pahma     = "https://pahma.qa.collectionspace.org"
      cinefiles = "https://cinefiles.qa.collectionspace.org"
    }
    staff_portals = { pahma = ["webapps", "other"] }
  }

  override_resource {
    target          = module.core.aws_dynamodb_table.main["viewing-record"]
    override_during = plan
    values = {
      arn = "arn:aws:dynamodb:us-west-2:111111111111:table/serena-qa-viewing-record"
    }
  }

  override_resource {
    target          = module.core.aws_kms_key.viewing
    override_during = plan
    values = {
      arn = "arn:aws:kms:us-west-2:111111111111:key/viewing"
    }
  }

  override_resource {
    target          = module.core.aws_kms_key.main
    override_during = plan
    values = {
      arn = "arn:aws:kms:us-west-2:111111111111:key/main"
    }
  }

  override_resource {
    target          = module.core.aws_s3_bucket.museum["pahma"]
    override_during = plan
    values = {
      arn = "arn:aws:s3:::pahma-files"
    }
  }

  override_resource {
    target          = module.core.aws_s3_bucket.museum["cinefiles"]
    override_during = plan
    values = {
      arn = "arn:aws:s3:::cinefiles-files"
    }
  }

  assert {
    condition     = module.core.test.staff_keys == { "pahma/webapps" = "serena-qa/pahma/staff-key-webapps", "pahma/other" = "serena-qa/pahma/staff-key-other" }
    error_message = "One secret for each portal in STAFF_PORTALS (MON-129)."
  }

  assert {
    condition     = jsondecode(module.core.test.staff_key_setting) == { pahma = { webapps = "serena-qa/pahma/staff-key-webapps", other = "serena-qa/pahma/staff-key-other" } }
    error_message = "The app is told each portal's secret, by museum and portal."
  }

  assert {
    condition     = sort(module.files.test.signed_paths) == tolist(["/cinefiles/objects/*", "/pahma/internal/objects/*", "/pahma/objects/*"]) && module.files.test.uncached_paths == ["/pahma/internal/objects/*"] && module.files.test.internal_cache == ["private, no-store"]
    error_message = "Only that museum's internal files get a path: a signed URL only, never cached at the edge or in the browser."
  }

  assert {
    condition     = module.core.test.cloudfront_reads == { pahma = ["arn:aws:s3:::pahma-files/objects/*", "arn:aws:s3:::pahma-files/internal/objects/*"], cinefiles = ["arn:aws:s3:::cinefiles-files/objects/*"] }
    error_message = "CloudFront reads internal files only from that museum's bucket."
  }

  assert {
    condition     = length(module.core.test.web_internal_files) == 1 && module.core.test.web_internal_files[0].resources == toset(["arn:aws:s3:::pahma-files/internal/objects/*"]) && !contains(module.core.test.web_internal_files[0].actions, "s3:DeleteObject")
    error_message = "The app stores internal files only in that museum's bucket, and can't delete them."
  }

  assert {
    condition     = module.core.test.viewing.app == [toset(["dynamodb:PutItem"])]
    error_message = "The app adds viewing records (test_deploy.py: and does nothing else with them)."
  }

  assert {
    condition     = module.core.test.viewing.locks == 1 && length(module.core.test.viewing.reader) == 0 && !module.core.test.viewing.recovery
    error_message = "The viewing record is locked before anyone is named to read it, and has no recovery."
  }

  assert {
    condition     = module.core.test.viewing.own_key
    error_message = "The viewing record has its own key, not the other tables'."
  }
}

run "viewing_record_readers" {
  command = plan

  variables {
    viewing_record_readers = ["arn:aws:sts::111111111111:assumed-role/Example/one-person"]
  }

  override_resource {
    target          = module.core.aws_dynamodb_table.main["viewing-record"]
    override_during = plan
    values = {
      arn = "arn:aws:dynamodb:us-west-2:111111111111:table/serena-qa-viewing-record"
    }
  }

  override_resource {
    target          = module.core.aws_kms_key.viewing
    override_during = plan
    values = {
      arn = "arn:aws:kms:us-west-2:111111111111:key/viewing"
    }
  }

  override_resource {
    target          = module.core.aws_kms_key.main
    override_during = plan
    values = {
      arn = "arn:aws:kms:us-west-2:111111111111:key/main"
    }
  }

  assert {
    condition     = module.core.test.viewing.locks == 1 && module.core.test.viewing.reader == ["serena-qa-viewing-record-reader"] && module.core.test.viewing.trusted == ["arn:aws:sts::111111111111:assumed-role/Example/one-person"] && length(module.core.test.viewing.app) == 0
    error_message = "The people named, and only they, may take the reader's role; the lock stays with no portal."
  }

  assert {
    condition     = alltrue([for s in module.core.test.viewing.lock : s.effect == "Deny"]) && [for s in module.core.test.viewing.lock : [for arn in s.but : element(split("/", arn), 1)]] == [["serena-qa-viewing-record-reader"], ["serena-qa-web"], []]
    error_message = "Only the reader reads, only the app adds, and nobody changes or copies."
  }
}

run "a_viewing_record_reader_who_isnt_one_person" {
  command = plan

  variables {
    viewing_record_readers = ["arn:aws:iam::111111111111:role/Everyone"]
  }

  expect_failures = [var.viewing_record_readers]
}

run "no_staff_portals" {
  command = plan

  assert {
    condition     = length(module.core.test.viewing.app) == 0 && module.core.test.viewing.locks == 0 && length(module.core.test.viewing.reader) == 0
    error_message = "Without a portal or a reader, nothing that needs the new permission is made."
  }

  assert {
    condition     = length(module.core.test.staff_keys) == 0 && module.core.test.staff_key_setting == "{}" && length(module.core.test.web_internal_files) == 0 && length(module.files.test.uncached_paths) == 0 && length(module.files.test.internal_cache) == 0
    error_message = "Without STAFF_PORTALS there's no staff key, no path and no permission for internal files."
  }
}

run "a_staff_portal_for_a_museum_not_served" {
  command = plan

  variables {
    staff_portals = { cinefiles = ["webapps"] }
  }

  expect_failures = [var.staff_portals]
}

run "a_staff_portal_serena_refuses" {
  command = plan

  variables {
    staff_portals = { pahma = ["Web_Apps"] }
  }

  expect_failures = [var.staff_portals]
}
