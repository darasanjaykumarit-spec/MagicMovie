"""Provision Amazon DynamoDB tables, seed movie catalog, and create SNS topic for Movie Magic."""

from __future__ import annotations

import os
import sys

import boto3
from botocore.exceptions import ClientError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from config import Config
from services.seed_data import INITIAL_MOVIES
from services.store import _to_dynamodb_safe


def ensure_tables(dynamodb) -> None:
    existing = {t.name for t in dynamodb.tables.all()}

    if Config.DYNAMODB_USERS_TABLE not in existing:
        print(f"Creating table {Config.DYNAMODB_USERS_TABLE}...")
        table = dynamodb.create_table(
            TableName=Config.DYNAMODB_USERS_TABLE,
            KeySchema=[{"AttributeName": "email", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "email", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        table.wait_until_exists()
    else:
        print(f"Table {Config.DYNAMODB_USERS_TABLE} already exists.")

    if Config.DYNAMODB_MOVIES_TABLE not in existing:
        print(f"Creating table {Config.DYNAMODB_MOVIES_TABLE}...")
        table = dynamodb.create_table(
            TableName=Config.DYNAMODB_MOVIES_TABLE,
            KeySchema=[{"AttributeName": "movie_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "movie_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        table.wait_until_exists()
    else:
        print(f"Table {Config.DYNAMODB_MOVIES_TABLE} already exists.")

    if Config.DYNAMODB_BOOKINGS_TABLE not in existing:
        print(f"Creating table {Config.DYNAMODB_BOOKINGS_TABLE}...")
        table = dynamodb.create_table(
            TableName=Config.DYNAMODB_BOOKINGS_TABLE,
            KeySchema=[{"AttributeName": "booking_id", "KeyType": "HASH"}],
            AttributeDefinitions=[
                {"AttributeName": "booking_id", "AttributeType": "S"},
                {"AttributeName": "user_email", "AttributeType": "S"},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "user_email-index",
                    "KeySchema": [{"AttributeName": "user_email", "KeyType": "HASH"}],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        table.wait_until_exists()
    else:
        print(f"Table {Config.DYNAMODB_BOOKINGS_TABLE} already exists.")


def seed_movies(dynamodb) -> None:
    movies_table = dynamodb.Table(Config.DYNAMODB_MOVIES_TABLE)
    for movie in INITIAL_MOVIES:
        try:
            movies_table.put_item(
                Item=_to_dynamodb_safe(movie),
                ConditionExpression="attribute_not_exists(movie_id)",
            )
            print(f"Seeded movie: {movie['title']}")
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                print(f"Already seeded: {movie['title']}")
            else:
                raise


def ensure_sns_topic(sns_client) -> str:
    resp = sns_client.create_topic(Name="MovieMagicBookingConfirmations")
    topic_arn = resp["TopicArn"]
    print(f"SNS Topic ARN: {topic_arn}")
    return topic_arn


if __name__ == "__main__":
    region = Config.AWS_REGION
    print(f"Provisioning Movie Magic AWS resources in {region}...")
    ddb = boto3.resource("dynamodb", region_name=region)
    sns = boto3.client("sns", region_name=region)
    ensure_tables(ddb)
    seed_movies(ddb)
    arn = ensure_sns_topic(sns)
    print("\nSetup complete! Add this to your .env:")
    print("STORAGE_MODE=aws")
    print(f"SNS_TOPIC_ARN={arn}")
