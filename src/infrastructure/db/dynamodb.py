import time
import boto3
from botocore.exceptions import ClientError
from src.core.config import settings


class DynamoSeatRepository:
    def __init__(self, table_name: str | None = None):
        client = boto3.client("dynamodb", region_name=settings.aws_region)
        self.table = client.Table(table_name or settings.dynamodb_table_name)

    def acquire_seat_hold(self, match_id: str, seat_sk: str, user_id: str, ttl_seconds: int = 300) -> bool:
        """
        Attempt to acquire a hold on a seat for a specific match.
        Returns True if the hold was successfully acquired, False otherwise.
        """
        now = int(time.time())
        expires_at = now + ttl_seconds
        try:
            self.table.update_item(
                Key={"PK": f"MATCH#{match_id}", "SK": seat_sk},
                UpdateExpression="SET #st = :locked, locked_by = :uid, expires_at = :exp",
                ConditionExpression="#st = :avail OR (#st = :locked AND expires_at < :now)",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":locked": "LOCKED",
                    ":avail": "AVAILABLE",
                    ":uid": user_id,
                    ":exp": expires_at,
                    ":now": now,
                },
            )
            return True
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def mark_seat_sold(self, match_id: str, seat_sk: str, user_id: str) -> bool:
        """
        Mark a seat as sold for a specific match.
        Returns True if the seat was successfully marked as sold, False otherwise.
        """
        try:
            self.table.update_item(
                Key={"PK": f"MATCH#{match_id}", "SK": seat_sk},
                UpdateExpression="SET #st = :sold REMOVE expires_at",
                ConditionExpression="#st = :locked AND locked_by = :uid",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={":sold": "SOLD", ":locked": "LOCKED", ":uid": user_id},
            )
            return True
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise
