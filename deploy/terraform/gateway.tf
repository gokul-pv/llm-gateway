# The key that locks the gateway's decryption key. See docs/decisions/0026-kms-opens-the-key-once.md.
resource "aws_kms_key" "gateway" {
  description             = "Locks the decryption key of the gateway"
  deletion_window_in_days = 7 # the shortest that AWS allows. It costs nothing while it waits
}

resource "aws_kms_alias" "gateway" { # deploy/aws/send-secrets.sh finds the key by this name
  name          = "alias/${local.name}"
  target_key_id = aws_kms_key.gateway.key_id
}

resource "aws_iam_role" "gateway" {
  name                 = "${local.name}-gateway"
  assume_role_policy   = data.aws_iam_policy_document.assume["pod"].json
  permissions_boundary = local.boundary
}

resource "aws_iam_role_policy" "gateway" {
  role = aws_iam_role.gateway.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "kms:Decrypt"
      Resource  = aws_kms_key.gateway.arn
      Condition = { StringEquals = { "kms:EncryptionContext:purpose" = "llm-gateway-decryption-key" } }
    }]
  })
}

# Only for the gateway. The control API gets no identity at AWS.
resource "aws_eks_pod_identity_association" "gateway" {
  cluster_name    = aws_eks_cluster.main.name
  namespace       = "llm-gateway"
  service_account = "gateway"
  role_arn        = aws_iam_role.gateway.arn
}
