# infra/terraform/redis.tf
resource "aws_elasticache_cluster" "redis" {
  cluster_id           = "npl-redis-${var.environment}"
  engine               = "redis"
  node_type            = "cache.t4g.micro"
  num_cache_nodes      = 1
  parameter_group_name = "default.redis7"
  port                 = 6379

  tags = {
    Project     = "npl-ticketing"
    Environment = var.environment
  }
}
