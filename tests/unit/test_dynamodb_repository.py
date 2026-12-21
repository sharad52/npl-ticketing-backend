"""Exercises the real DynamoDB condition expressions against moto's emulator."""

import time
from collections.abc import Iterator
from typing import Any

import boto3
import pytest
from moto import mock_aws

from scripts.seed_inventory import seat_items
from src.infrastructure.db.dynamodb import DynamoSeatRepository

MATCH = "NPL-MOTO"
SEAT = "ZONE#VIP#ROW#A#SEAT#01"
ALICE = "user-alice"
BOB = "user-bob"


@pytest.fixture
def repo() -> Iterator[DynamoSeatRepository]:
    with mock_aws():
        resource = boto3.resource("dynamodb", region_name="ap-south-1")
        table: Any = resource.create_table(
            TableName="seats",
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
        table.put_item(Item={"PK": f"MATCH#{MATCH}", "SK": "META", "title": "A vs B", "venue": "X"})
        for item in seat_items(MATCH)[:3]:
            table.put_item(Item=item)
        yield DynamoSeatRepository(table=table)


def test_seed_layout_and_listing_skips_meta(repo: DynamoSeatRepository) -> None:
    seats = repo.list_seats_by_match(MATCH)
    assert len(seats) == 3
    assert all(s["status"] == "AVAILABLE" for s in seats)
    assert seats[0]["label"] == "VIP A-1"
    assert repo.get_match(MATCH) == {
        "match_id": MATCH,
        "title": "A vs B",
        "venue": "X",
        "starts_at": None,
    }
    assert repo.get_match("missing") is None


def test_hold_is_exclusive_but_extendable(repo: DynamoSeatRepository) -> None:
    assert repo.acquire_seat_hold(MATCH, SEAT, ALICE) is not None
    assert repo.acquire_seat_hold(MATCH, SEAT, BOB) is None
    assert repo.acquire_seat_hold(MATCH, SEAT, ALICE) is not None  # extend own hold
    listed = next(s for s in repo.list_seats_by_match(MATCH) if s["seat_sk"] == SEAT)
    assert listed["status"] == "LOCKED" and listed["locked_by"] == ALICE


def test_cannot_hold_a_seat_that_does_not_exist(repo: DynamoSeatRepository) -> None:
    assert repo.acquire_seat_hold(MATCH, "ZONE#FAKE#ROW#Z#SEAT#99", ALICE) is None
    assert repo.get_seat(MATCH, "ZONE#FAKE#ROW#Z#SEAT#99") is None


def test_expired_hold_can_be_taken_over(repo: DynamoSeatRepository) -> None:
    assert repo.acquire_seat_hold(MATCH, SEAT, ALICE, ttl_seconds=-5) is not None
    assert repo.list_seats_by_match(MATCH)[0]["status"] == "AVAILABLE"
    assert repo.mark_seat_sold(MATCH, SEAT, ALICE) is False  # expired hold cannot buy
    assert repo.acquire_seat_hold(MATCH, SEAT, BOB) is not None


def test_only_holder_can_buy_or_release(repo: DynamoSeatRepository) -> None:
    repo.acquire_seat_hold(MATCH, SEAT, ALICE)
    assert repo.release_seat_hold(MATCH, SEAT, BOB) is False
    assert repo.mark_seat_sold(MATCH, SEAT, BOB) is False
    assert repo.mark_seat_sold(MATCH, SEAT, ALICE) is True
    assert repo.acquire_seat_hold(MATCH, SEAT, BOB) is None
    seat = repo.get_seat(MATCH, SEAT)
    assert seat is not None and seat["status"] == "SOLD"


def test_release_and_revert_sale(repo: DynamoSeatRepository) -> None:
    repo.acquire_seat_hold(MATCH, SEAT, ALICE)
    assert repo.release_seat_hold(MATCH, SEAT, ALICE) is True
    assert repo.get_seat(MATCH, SEAT)["status"] == "AVAILABLE"  # type: ignore[index]

    repo.acquire_seat_hold(MATCH, SEAT, ALICE)
    repo.mark_seat_sold(MATCH, SEAT, ALICE)
    repo.revert_sale(MATCH, SEAT, BOB)  # not the buyer: no-op
    assert repo.get_seat(MATCH, SEAT)["status"] == "SOLD"  # type: ignore[index]
    repo.revert_sale(MATCH, SEAT, ALICE)
    seat = repo.get_seat(MATCH, SEAT)
    assert seat is not None and seat["status"] == "LOCKED"
    assert int(seat["hold_expires_at"]) > time.time()
    assert repo.mark_seat_sold(MATCH, SEAT, ALICE) is True
