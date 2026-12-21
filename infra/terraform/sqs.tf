# infra/terraform/sqs.tf
resource "aws_sqs_queue" "ticket_events_dlq" {
  name                      = "npl-ticket-events-dlq-${var.environment}"
  message_retention_seconds = 1209600
}

resource "aws_sqs_queue" "ticket_events" {
  name                       = "npl-ticket-events-${var.environment}"
  visibility_timeout_seconds = 60
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.ticket_events_dlq.arn
    maxReceiveCount     = 3
  })
}
