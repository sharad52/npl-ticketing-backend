"""
Seed a match and its seat inventory into DynamoDB.

    uv run python -m scripts.seed_inventory                 # default match
    uv run python -m scripts.seed_inventory --create-table  # local DynamoDB only
    uv run python -m scripts.seed_inventory --reset         # every seat back to AVAILABLE

Seat keys follow ZONE#<code>#ROW#<row>#SEAT#<n>; the frontend lays stands out
around the ground from the zone code (VIP north, CORP south, WEST, EAST).
"""

import argparse
from typing import Any

import boto3

from src.core.config import settings

DEFAULT_MATCH = {
    "match_id": "NPL-2026-FINAL",
    "title": "Kathmandu Gurkhas vs Janakpur Bolts",
    "venue": "TU International Cricket Ground, Kirtipur",
    "starts_at": "2026-12-28T13:45:00+05:45",
}

# code, zone name, label prefix, rows, seats per row, price (NPR)
STANDS: list[tuple[str, str, str, list[str], int, int]] = [
    ("VIP", "VIP Pavilion", "VIP", ["A", "B"], 10, 3500),
    ("CORP", "Corporate Box", "BOX", ["A", "B"], 8, 2500),
    ("WEST", "General West", "WEST", ["A", "B", "C", "D"], 10, 1000),
    ("EAST", "General East", "EAST", ["A", "B", "C", "D"], 10, 800),
]


def _resource() -> Any:
    kwargs: dict[str, object] = {"region_name": settings.aws_region}
    if settings.dynamodb_endpoint_url:
        kwargs["endpoint_url"] = settings.dynamodb_endpoint_url
    if settings.aws_access_key_id:
        kwargs["aws_access_key_id"] = settings.aws_access_key_id
    if settings.aws_secret_access_key:
        kwargs["aws_secret_access_key"] = settings.aws_secret_access_key
    return boto3.resource("dynamodb", **kwargs)


def create_table(resource: Any) -> None:
    existing = [t.name for t in resource.tables.all()]
    if settings.dynamodb_table_name in existing:
        print(f"Table {settings.dynamodb_table_name} already exists")
        return
    table = resource.create_table(
        TableName=settings.dynamodb_table_name,
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    table.wait_until_exists()
    print(f"Created table {settings.dynamodb_table_name}")


def seat_items(match_id: str) -> list[dict[str, Any]]:
    items = []
    for code, zone, prefix, rows, per_row, price in STANDS:
        for row in rows:
            for n in range(1, per_row + 1):
                sk = f"ZONE#{code}#ROW#{row}#SEAT#{n:02d}"
                items.append(
                    {
                        "PK": f"MATCH#{match_id}",
                        "SK": sk,
                        "seat_sk": sk,
                        "zone": zone,
                        "label": f"{prefix} {row}-{n}",
                        "price_npr": price,
                        "status": "AVAILABLE",
                    }
                )
    return items


def seed(resource: Any, match: dict[str, str], reset: bool) -> None:
    table = resource.Table(settings.dynamodb_table_name)
    match_id = match["match_id"]
    table.put_item(Item={"PK": f"MATCH#{match_id}", "SK": "META", **match})

    written = skipped = 0
    with table.batch_writer() as batch:
        for item in seat_items(match_id):
            if not reset:
                current = table.get_item(Key={"PK": item["PK"], "SK": item["SK"]}).get("Item")
                if current is not None:
                    skipped += 1
                    continue
            batch.put_item(Item=item)
            written += 1
    print(f"Match {match_id}: wrote {written} seats, kept {skipped} existing")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match-id", default=DEFAULT_MATCH["match_id"])
    parser.add_argument("--create-table", action="store_true")
    parser.add_argument("--reset", action="store_true", help="overwrite existing seat state")
    args = parser.parse_args()

    resource = _resource()
    if args.create_table:
        create_table(resource)
    seed(resource, {**DEFAULT_MATCH, "match_id": args.match_id}, reset=args.reset)


if __name__ == "__main__":
    main()
