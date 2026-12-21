# infra/terraform/rds_postgres.tf
variable "db_password" {
  type      = string
  sensitive = true
}

resource "aws_db_instance" "postgres" {
  identifier             = "npl-ticketing-db-${var.environment}"
  engine                 = "postgres"
  engine_version         = "16.3"
  instance_class         = "db.t4g.micro"
  allocated_storage      = 20
  db_name                = "npl_tickets"
  username               = "npl_admin"
  password               = var.db_password
  skip_final_snapshot    = true
  publicly_accessible    = false
  storage_encrypted      = true

  tags = {
    Project     = "npl-ticketing"
    Environment = var.environment
  }
}
