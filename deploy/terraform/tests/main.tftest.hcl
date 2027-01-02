# With a pretend AWS, so it needs no account: terraform test
# It checks what must not be lost in a later change. It cannot show that AWS accepts all this.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{}" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::123456789012:role/pretend" }
  }
  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:eu-central-1:123456789012:key/pretend" }
  }
  mock_resource "aws_lb" {
    defaults = { arn = "arn:aws:elasticloadbalancing:eu-central-1:123456789012:loadbalancer/app/x/1" }
  }
  mock_resource "aws_lb_listener" {
    defaults = { arn = "arn:aws:elasticloadbalancing:eu-central-1:123456789012:listener/app/x/1/2" }
  }
  mock_resource "aws_lb_target_group" {
    defaults = { arn = "arn:aws:elasticloadbalancing:eu-central-1:123456789012:targetgroup/x/1" }
  }
  mock_resource "aws_launch_template" {
    defaults = { id = "lt-0123456789abcdef0", latest_version = 1 }
  }
}

run "everything" {
  command = apply

  assert {
    condition = (aws_db_instance.main.skip_final_snapshot && aws_db_instance.main.delete_automated_backups &&
    !aws_db_instance.main.deletion_protection && aws_kms_key.gateway.deletion_window_in_days == 7)
    error_message = "Something would stay behind, or block the removal."
  }
  assert {
    condition     = aws_db_instance.main.manage_master_user_password && aws_db_instance.main.password == null
    error_message = "The database password must never be in Terraform's state."
  }
  assert {
    condition     = !aws_db_instance.main.publicly_accessible && aws_lb.main.internal
    error_message = "Only CloudFront may be reachable from the internet."
  }
  assert {
    condition     = aws_lb.main.xff_header_processing_mode == "preserve"
    error_message = "The last address in X-Forwarded-For must be the one that CloudFront saw."
  }
  assert {
    condition     = jsondecode(aws_eks_addon.before_nodes["vpc-cni"].configuration_values).enableNetworkPolicy == "true"
    error_message = "NetworkPolicies would be accepted and not enforced."
  }
  assert {
    condition     = aws_launch_template.nodes.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "A pod could take the identity of its machine."
  }
  assert {
    condition = alltrue([for role in [aws_iam_role.cluster, aws_iam_role.nodes, aws_iam_role.gateway, aws_iam_role.balancer_controller] :
    role.permissions_boundary == "arn:aws:iam::123456789012:policy/github-llm-gateway-boundary"])
    error_message = "bootstrap.sh lets GitHub make only roles with this boundary."
  }
  assert {
    condition = alltrue([for each in aws_cloudfront_distribution.main : each.default_cache_behavior[0].viewer_protocol_policy == "https-only" &&
    one(one(each.origin).vpc_origin_config).origin_read_timeout == 120])
    error_message = "CloudFront must refuse http and wait as long as it can."
  }
  assert {
    condition     = yamldecode(output.chart_values).control.trustedProxies == "10.0.64.0/24,10.0.65.0/24"
    error_message = "The control API must trust the addresses of the load balancer and no others."
  }
}
