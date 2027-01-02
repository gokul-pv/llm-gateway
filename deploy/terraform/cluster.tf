data "aws_iam_policy_document" "assume" {
  for_each = {
    cluster = { service = "eks.amazonaws.com", actions = ["sts:AssumeRole"] }
    nodes   = { service = "ec2.amazonaws.com", actions = ["sts:AssumeRole"] }
    pod     = { service = "pods.eks.amazonaws.com", actions = ["sts:AssumeRole", "sts:TagSession"] }
  }
  statement {
    actions = each.value.actions
    principals {
      type        = "Service"
      identifiers = [each.value.service]
    }
  }
}

resource "aws_iam_role" "cluster" {
  name                 = "${local.name}-cluster"
  assume_role_policy   = data.aws_iam_policy_document.assume["cluster"].json
  permissions_boundary = local.boundary
}

resource "aws_iam_role_policy_attachment" "cluster" {
  role       = aws_iam_role.cluster.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSClusterPolicy"
}

resource "aws_eks_cluster" "main" {
  name                          = local.name
  version                       = "1.37" # standard support until 2027-12-01
  role_arn                      = aws_iam_role.cluster.arn
  bootstrap_self_managed_addons = false

  # GitHub's machines and CloudShell have changing addresses, so this door is open to the internet.
  # It accepts only a signed-in AWS identity that has an access entry.
  vpc_config {
    subnet_ids              = aws_subnet.machines[*].id
    endpoint_public_access  = true
    endpoint_private_access = true
  }
  access_config {
    authentication_mode                         = "API"
    bootstrap_cluster_creator_admin_permissions = true
  }
  upgrade_policy {
    support_type = "STANDARD" # never pay for the extended support of an old version
  }
  depends_on = [aws_iam_role_policy_attachment.cluster]
}

resource "aws_iam_role" "nodes" {
  name                 = "${local.name}-nodes"
  assume_role_policy   = data.aws_iam_policy_document.assume["nodes"].json
  permissions_boundary = local.boundary
}

resource "aws_iam_role_policy_attachment" "nodes" {
  for_each   = toset(["AmazonEKSWorkerNodePolicy", "AmazonEKS_CNI_Policy", "AmazonEC2ContainerRegistryPullOnly"])
  role       = aws_iam_role.nodes.name
  policy_arn = "arn:aws:iam::aws:policy/${each.value}"
}

resource "aws_launch_template" "nodes" {
  name = "${local.name}-nodes"
  # One step only: a pod is a step further away, so it cannot ask for the machine's own identity.
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }
  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      volume_type = "gp3"
      volume_size = 20
      encrypted   = true
    }
  }
  dynamic "tag_specifications" { # the provider's own tags stop at the template
    for_each = ["instance", "volume", "network-interface"]
    content {
      resource_type = tag_specifications.value
      tags          = { Project = "llm-gateway", Name = "${local.name}-node" }
    }
  }
}

# Not "spot": AWS takes such machines back at any time, and then a test would not know who broke it.
resource "aws_eks_node_group" "main" {
  cluster_name    = aws_eks_cluster.main.name
  node_group_name = local.name
  node_role_arn   = aws_iam_role.nodes.arn
  subnet_ids      = aws_subnet.machines[*].id
  version         = aws_eks_cluster.main.version
  instance_types  = ["t3.large"]
  scaling_config {
    min_size     = 3
    desired_size = 3 # two could not hold everything after the third is lost
    max_size     = 4 # one more during an update
  }
  launch_template {
    id      = aws_launch_template.nodes.id
    version = aws_launch_template.nodes.latest_version
  }
  depends_on = [
    aws_iam_role_policy_attachment.nodes,
    aws_route_table_association.machines,
    aws_eks_addon.before_nodes,
  ]
}

# AWS chooses the version that fits the cluster's.
resource "aws_eks_addon" "before_nodes" {
  for_each = {
    # Without this setting, AWS accepts NetworkPolicies and enforces none of them.
    vpc-cni                = jsonencode({ enableNetworkPolicy = "true" })
    kube-proxy             = null
    eks-pod-identity-agent = null
  }
  cluster_name         = aws_eks_cluster.main.name
  addon_name           = each.key
  configuration_values = each.value
}

resource "aws_eks_addon" "coredns" {
  cluster_name = aws_eks_cluster.main.name
  addon_name   = "coredns"
  depends_on   = [aws_eks_node_group.main]
}

# This program puts the addresses of our pods into the target groups of edge.tf, and nothing else. So
# it gets a few rights and not the long list from its own documentation.
resource "aws_iam_role" "balancer_controller" {
  name                 = "${local.name}-balancer-controller"
  assume_role_policy   = data.aws_iam_policy_document.assume["pod"].json
  permissions_boundary = local.boundary
}

resource "aws_iam_role_policy" "balancer_controller" {
  role = aws_iam_role.balancer_controller.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["ec2:Describe*", "elasticloadbalancing:Describe*"], Resource = "*" },
      {
        Effect   = "Allow"
        Action   = ["elasticloadbalancing:RegisterTargets", "elasticloadbalancing:DeregisterTargets"]
        Resource = [for group in aws_lb_target_group.main : group.arn]
      },
    ]
  })
}

resource "aws_eks_pod_identity_association" "balancer_controller" {
  cluster_name    = aws_eks_cluster.main.name
  namespace       = "kube-system"
  service_account = "aws-load-balancer-controller"
  role_arn        = aws_iam_role.balancer_controller.arn
}
