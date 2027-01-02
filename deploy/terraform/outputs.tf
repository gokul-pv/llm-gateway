output "console_url" {
  value = "https://${aws_cloudfront_distribution.main["control"].domain_name}"
}

output "gateway_url" {
  value = "https://${aws_cloudfront_distribution.main["gateway"].domain_name}"
}

output "vpc" {
  value = aws_vpc.main.id
}

# What the chart must know about this set-up. No secret. Used together with values-aws.yaml.
output "chart_values" {
  value = yamlencode({
    control = {
      publicUrl      = "https://${aws_cloudfront_distribution.main["control"].domain_name}"
      gatewayUrl     = "https://${aws_cloudfront_distribution.main["gateway"].domain_name}"
      trustedProxies = join(",", aws_subnet.balancer[*].cidr_block)
    }
    databaseEgress = [{
      to    = [for subnet in aws_subnet.database : { ipBlock = { cidr = subnet.cidr_block } }]
      ports = [{ port = 5432, protocol = "TCP" }]
    }]
    aws = { targetGroups = { for name, group in aws_lb_target_group.main : name => group.arn } }
  })
}
