resource "aws_db_subnet_group" "main" {
  name       = local.name
  subnet_ids = aws_subnet.database[*].id
}

resource "aws_security_group" "database" {
  name        = "${local.name}-database"
  description = "Postgres, only for the cluster"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "database" {
  security_group_id            = aws_security_group.database.id
  referenced_security_group_id = aws_eks_cluster.main.vpc_config[0].cluster_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_db_instance" "main" {
  identifier     = local.name
  engine         = "postgres"
  engine_version = "18.7" # the same as in our tests
  # 2 GB allow about 200 connections. Each copy of a program keeps 10.
  instance_class    = "db.t4g.small"
  allocated_storage = 20
  storage_type      = "gp3"
  storage_encrypted = true
  multi_az          = var.database_standby
  db_name           = "llm_gateway"
  username          = "llm_gateway_owner"
  # AWS makes the password and keeps it in Secrets Manager. Terraform never sees it.
  manage_master_user_password = true
  db_subnet_group_name        = aws_db_subnet_group.main.name
  vpc_security_group_ids      = [aws_security_group.database.id]
  publicly_accessible         = false
  copy_tags_to_snapshot       = true

  backup_retention_period  = 1 # for the restore test, 6.6
  delete_automated_backups = true
  skip_final_snapshot      = true
  deletion_protection      = false
  apply_immediately        = true
}
