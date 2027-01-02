# The way in: CloudFront (https, a free address) -> a private load balancer -> pods.
# CloudFront reaches it inside AWS ("VPC origin"). Nobody can go around CloudFront, because the load
# balancer has no public address. That is what makes the caller's address below trustworthy.

locals {
  programs = { control = 8001, gateway = 8002 }
}

data "aws_ec2_managed_prefix_list" "cloudfront" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

resource "aws_security_group" "balancer" {
  name        = "${local.name}-balancer"
  description = "The load balancer, only for CloudFront"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "balancer" {
  security_group_id = aws_security_group.balancer.id
  prefix_list_id    = data.aws_ec2_managed_prefix_list.cloudfront.id
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

resource "aws_vpc_security_group_egress_rule" "balancer" {
  security_group_id            = aws_security_group.balancer.id
  referenced_security_group_id = aws_eks_cluster.main.vpc_config[0].cluster_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 8001
  to_port                      = 8002
}

resource "aws_vpc_security_group_ingress_rule" "pods" {
  security_group_id            = aws_eks_cluster.main.vpc_config[0].cluster_security_group_id
  referenced_security_group_id = aws_security_group.balancer.id
  ip_protocol                  = "tcp"
  from_port                    = 8001
  to_port                      = 8002
}

resource "aws_lb" "main" {
  name            = local.name
  internal        = true
  subnets         = aws_subnet.balancer[*].id
  security_groups = [aws_security_group.balancer.id]
  # Longer than the gateway waits for a silent provider (300 seconds), so that the gateway answers.
  idle_timeout = 310
  # CloudFront has already written the caller at the end of X-Forwarded-For. By default the load
  # balancer adds CloudFront's address after it, and everybody would share CloudFront's.
  xff_header_processing_mode = "preserve"
  drop_invalid_header_fields = true
}

resource "aws_lb_target_group" "main" {
  for_each    = local.programs
  name        = "${local.name}-${each.key}"
  vpc_id      = aws_vpc.main.id
  target_type = "ip"
  protocol    = "HTTP"
  port        = each.value
  # As long as a copy that stops may finish its streams (gateway.stopSeconds in the chart).
  deregistration_delay = 600
  # Any answer below 500 means "the program runs". Not /health: that says 503 on every copy when the
  # database is down, and callers must then still get the gateway's own error.
  health_check {
    path                = "/"
    matcher             = "200-499"
    interval            = 10
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lb_listener" "main" {
  load_balancer_arn = aws_lb.main.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type = "fixed-response"
    fixed_response {
      content_type = "text/plain"
      status_code  = "404"
    }
  }
}

# CloudFront passes on the name that the caller asked for.
resource "aws_lb_listener_rule" "main" {
  for_each     = local.programs
  listener_arn = aws_lb_listener.main.arn
  condition {
    host_header {
      values = [aws_cloudfront_distribution.main[each.key].domain_name]
    }
  }
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.main[each.key].arn
  }
}

resource "aws_cloudfront_vpc_origin" "main" {
  vpc_origin_endpoint_config {
    name       = local.name
    arn        = aws_lb.main.arn
    http_port  = 80
    https_port = 443
    # A certificate needs a domain, and we have none. This part of the way is inside AWS.
    origin_protocol_policy = "http-only"
    origin_ssl_protocols {
      items    = ["TLSv1.2"]
      quantity = 1
    }
  }
  depends_on = [aws_internet_gateway.main]
}

data "aws_cloudfront_cache_policy" "none" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "everything" {
  name = "Managed-AllViewer"
}

resource "aws_cloudfront_distribution" "main" {
  for_each        = local.programs
  comment         = "${local.name} ${each.key}"
  enabled         = true
  is_ipv6_enabled = true
  http_version    = "http2and3"
  price_class     = "PriceClass_100"

  origin {
    origin_id   = "balancer"
    domain_name = aws_lb.main.dns_name
    vpc_origin_config {
      vpc_origin_id = aws_cloudfront_vpc_origin.main.id
      # The longest without asking AWS. The gateway may be silent for 300: see docs/guides/aws.md.
      origin_read_timeout = 120
    }
  }
  default_cache_behavior {
    target_origin_id         = "balancer"
    viewer_protocol_policy   = "https-only" # no redirect: a key sent without https would already be lost
    allowed_methods          = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = data.aws_cloudfront_cache_policy.none.id
    origin_request_policy_id = data.aws_cloudfront_origin_request_policy.everything.id
  }
  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }
  viewer_certificate {
    cloudfront_default_certificate = true
  }
}
