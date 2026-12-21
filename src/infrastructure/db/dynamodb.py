import time
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from src.core.config import settings

MATCH_META_SK = "META"


def _match_pk(match_id: str) -> str:
    return f"MATCH#{match_id}"


def _is_conditional_failure(exc: ClientError) -> bool:
    return bool(exc.response["Error"]["Code"] == "ConditionalCheckFailedException")


class DynamoSeatRepository:
    """
    Single-table seat inventory.

    PK = MATCH#<match_id>
    SK = META                      -> match metadata (title, venue, starts_at)
    SK = ZONE#<z>#ROW#<r>#SEAT#<n> -> one seat (zone, label, price_npr, status, ...)

    Hold expiry lives in `hold_expires_at`, deliberately NOT `expires_at`: the table's
    DynamoDB TTL is configured on `expires_at`, and TTL deletes the whole item, which
    would silently remove the seat from inventory once a hold lapsed.
    """

    def __init__(self, table: Any = None, table_name: str | None = None):
        if table is not None:
            self.table = table
            return
        kwargs: dict[str, object] = {"region_name": settings.aws_region}
        if settings.dynamodb_endpoint_url:
            kwargs["endpoint_url"] = settings.dynamodb_endpoint_url
        if settings.aws_access_key_id:
            kwargs["aws_access_key_id"] = settings.aws_access_key_id
        if settings.aws_secret_access_key:
            kwargs["aws_secret_access_key"] = settings.aws_secret_access_key

        dynamodb_resource = boto3.resource("dynamodb", **kwargs)
        self.table = dynamodb_resource.Table(table_name or settings.dynamodb_table_name)

    # ------------------------------------------------------------------ reads
    def get_seat(self, match_id: str, seat_sk: str) -> dict[str, Any] | None:
        response = self.table.get_item(Key={"PK": _match_pk(match_id), "SK": seat_sk})
        item = response.get("Item")
        return dict(item) if item else None

    def get_match(self, match_id: str) -> dict[str, Any] | None:
        response = self.table.get_item(Key={"PK": _match_pk(match_id), "SK": MATCH_META_SK})
        item = response.get("Item")
        if not item:
            return None
        return {
            "match_id": match_id,
            "title": str(item.get("title", match_id)),
            "venue": str(item.get("venue", "")),
            "starts_at": str(item["starts_at"]) if item.get("starts_at") else None,
        }

    def list_seats_by_match(self, match_id: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        query_kwargs: dict[str, Any] = {
            "KeyConditionExpression": Key("PK").eq(_match_pk(match_id)),
        }
        while True:
            response = self.table.query(**query_kwargs)
            items.extend(response.get("Items", []))
            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break
            query_kwargs["ExclusiveStartKey"] = last_key

        now_epoch = int(time.time())
        normalized: list[dict[str, Any]] = []
        for item in items:
            if item.get("SK") == MATCH_META_SK:
                continue
            raw_status = str(item.get("status", "AVAILABLE")).upper()
            hold_expires_at = item.get("hold_expires_at")
            if (
                raw_status == "LOCKED"
                and isinstance(hold_expires_at, int | float | Decimal)
                and int(hold_expires_at) <= now_epoch
            ):
                effective_status = "AVAILABLE"
            else:
                effective_status = raw_status

            seat_sk = str(item.get("seat_sk") or item.get("SK", ""))
            normalized.append(
                {
                    "seat_sk": seat_sk,
                    "zone": str(item.get("zone", "General")),
                    "label": str(item.get("label") or seat_sk),
                    "price_npr": int(item.get("price_npr", 0)),
                    "status": effective_status,
                    "locked_by": item.get("locked_by") if effective_status == "LOCKED" else None,
                    "hold_expires_at": int(hold_expires_at)
                    if effective_status == "LOCKED" and hold_expires_at is not None
                    else None,
                }
            )

        normalized.sort(key=lambda s: (s["zone"], s["seat_sk"]))
        return normalized

    # ----------------------------------------------------------------- writes
    def acquire_seat_hold(
        self, match_id: str, seat_sk: str, user_id: str, ttl_seconds: int = 300
    ) -> int | None:
        """
        Lock a seat for `user_id`. Succeeds when the seat is available, its previous
        hold expired, or the same user already holds it (which extends the hold).
        Returns the epoch second the hold expires at, or None if it could not be taken.
        The seat item must already exist: attribute_exists guards against creating
        phantom seats from arbitrary client-supplied keys.
        """
        now = int(time.time())
        hold_expires_at = now + ttl_seconds
        try:
            self.table.update_item(
                Key={"PK": _match_pk(match_id), "SK": seat_sk},
                UpdateExpression="SET #st = :locked, locked_by = :uid, hold_expires_at = :exp",
                ConditionExpression=(
                    "attribute_exists(PK) AND ("
                    "#st = :avail"
                    " OR (#st = :locked AND hold_expires_at < :now)"
                    " OR (#st = :locked AND attribute_not_exists(hold_expires_at))"
                    " OR (#st = :locked AND locked_by = :uid))"
                ),
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":locked": "LOCKED",
                    ":avail": "AVAILABLE",
                    ":uid": user_id,
                    ":exp": hold_expires_at,
                    ":now": now,
                },
            )
            return hold_expires_at
        except ClientError as exc:
            if _is_conditional_failure(exc):
                return None
            raise

    def release_seat_hold(self, match_id: str, seat_sk: str, user_id: str) -> bool:
        try:
            self.table.update_item(
                Key={"PK": _match_pk(match_id), "SK": seat_sk},
                UpdateExpression="SET #st = :avail REMOVE locked_by, hold_expires_at",
                ConditionExpression="#st = :locked AND locked_by = :uid",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":avail": "AVAILABLE",
                    ":locked": "LOCKED",
                    ":uid": user_id,
                },
            )
            return True
        except ClientError as exc:
            if _is_conditional_failure(exc):
                return False
            raise

    def mark_seat_sold(self, match_id: str, seat_sk: str, user_id: str) -> bool:
        """Sell a seat. Only the holder of an unexpired hold may buy it."""
        now = int(time.time())
        try:
            self.table.update_item(
                Key={"PK": _match_pk(match_id), "SK": seat_sk},
                UpdateExpression="SET #st = :sold, sold_to = :uid REMOVE hold_expires_at",
                ConditionExpression=(
                    "#st = :locked AND locked_by = :uid AND hold_expires_at >= :now"
                ),
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":sold": "SOLD",
                    ":locked": "LOCKED",
                    ":uid": user_id,
                    ":now": now,
                },
            )
            return True
        except ClientError as exc:
            if _is_conditional_failure(exc):
                return False
            raise

    def revert_sale(
        self, match_id: str, seat_sk: str, user_id: str, ttl_seconds: int = 120
    ) -> None:
        """
        Compensating action when the Postgres commit fails after the seat was marked
        SOLD: hand the hold back to the buyer briefly so they can retry payment.
        """
        try:
            self.table.update_item(
                Key={"PK": _match_pk(match_id), "SK": seat_sk},
                UpdateExpression="SET #st = :locked, hold_expires_at = :exp REMOVE sold_to",
                ConditionExpression="#st = :sold AND sold_to = :uid",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":locked": "LOCKED",
                    ":sold": "SOLD",
                    ":uid": user_id,
                    ":exp": int(time.time()) + ttl_seconds,
                },
            )
        except ClientError as exc:
            if not _is_conditional_failure(exc):
                raise
