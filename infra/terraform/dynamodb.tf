# infra/terraform/dynamodb.tf
resource "aws_dynamodb_table" "stadium_inventory" {
  name         = "NPL_Stadium_Inventory_${var.environment}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"
  range_key    = "SK"

  attribute {
    name = "PK"
    type = "S"
  }

  attribute {
    name = "SK"
    type = "S"
  }

  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }

  tags = {
    Project     = "npl-ticketing"
    Environment = var.environment
  }
}
