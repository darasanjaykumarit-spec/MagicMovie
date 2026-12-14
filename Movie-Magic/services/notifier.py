"""Booking confirmation & release reminder notification service (Amazon SNS + Local dev outbox)."""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from config import Config

_OUTBOX_LOCK = threading.Lock()


class BaseNotifier:
    mode_name = "base"

    def send_booking_confirmation(self, booking: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def send_release_alert_confirmation(
        self, user: dict[str, Any], movie: dict[str, Any]
    ) -> dict[str, Any]:
        raise NotImplementedError

    def send_snack_order_confirmation(
        self, user: dict[str, Any], order: dict[str, Any]
    ) -> dict[str, Any]:
        raise NotImplementedError

    def list_recent_notifications(self, limit: int = 50) -> list[dict[str, Any]]:
        return []


class SNSNotifier(BaseNotifier):
    """Publishes booking confirmation messages to an Amazon SNS topic using EC2 IAM role credentials."""

    mode_name = "aws-sns"

    def __init__(self, region: str, topic_arn: str) -> None:
        self.region = region
        self.topic_arn = topic_arn
        self.client = boto3.client("sns", region_name=region)

    def send_booking_confirmation(self, booking: dict[str, Any]) -> dict[str, Any]:
        if not self.topic_arn:
            return {
                "delivered": False,
                "channel": "Amazon SNS",
                "message_id": None,
                "detail": "SNS_TOPIC_ARN is not configured.",
            }

        subject = f"Movie Magic Ticket Confirmed: {booking['movie_title']} ({booking['booking_code']})"
        seats_str = ", ".join(booking["seats"])
        message = (
            f"Hello {booking['user_name']},\n\n"
            f"Your Movie Magic booking is confirmed!\n\n"
            f"Booking Code : {booking['booking_code']}\n"
            f"Movie        : {booking['movie_title']} ({booking['format']})\n"
            f"Theater      : {booking['theater']}, {booking['city']} ({booking['screen']})\n"
            f"Showtime     : {booking['date']} at {booking['time']}\n"
            f"Seats        : {seats_str}\n"
            f"Total Paid   : INR {booking['total_amount']}\n"
            f"Recipient    : {booking['user_email']}\n\n"
            f"Present booking code {booking['booking_code']} at the theater kiosk.\n"
            f"Enjoy the show! — Movie Magic"
        )

        try:
            response = self.client.publish(
                TopicArn=self.topic_arn,
                Subject=subject[:100],
                Message=message,
                MessageAttributes={
                    "user_email": {"DataType": "String", "StringValue": booking["user_email"]},
                    "booking_code": {"DataType": "String", "StringValue": booking["booking_code"]},
                    "city": {"DataType": "String", "StringValue": booking["city"]},
                },
            )
            return {
                "delivered": True,
                "channel": "Amazon SNS",
                "message_id": response.get("MessageId"),
                "detail": f"Published to SNS topic in {self.region}.",
            }
        except (BotoCoreError, ClientError) as exc:
            return {
                "delivered": False,
                "channel": "Amazon SNS",
                "message_id": None,
                "detail": f"SNS publish error: {exc}",
            }

    def send_snack_order_confirmation(
        self, user: dict[str, Any], order: dict[str, Any]
    ) -> dict[str, Any]:
        if not self.topic_arn:
            return {
                "delivered": False,
                "channel": "Amazon SNS",
                "message_id": None,
                "detail": "SNS_TOPIC_ARN is not configured.",
            }
        items_str = ", ".join(f"{i['qty']}x {i['name']}" for i in order["items"])
        subject = f"Movie Magic Hall Snacks Order {order['order_code']}"
        message = (
            f"Hello {user['name']},\n\n"
            f"Your in-hall snack order ({order['order_code']}) is confirmed!\n"
            f"Theater  : {order['theater']} ({order['city']}) — {order['screen']}\n"
            f"Seat     : {order['seat_number']}\n"
            f"Delivery : {order['delivery_slot']}\n"
            f"Items    : {items_str}\n"
            f"Total    : INR {order['total_amount']}\n"
        )
        try:
            resp = self.client.publish(
                TopicArn=self.topic_arn,
                Subject=subject[:100],
                Message=message,
                MessageAttributes={
                    "user_email": {"DataType": "String", "StringValue": user["email"]},
                    "order_code": {"DataType": "String", "StringValue": order["order_code"]},
                },
            )
            return {
                "delivered": True,
                "channel": "Amazon SNS",
                "message_id": resp.get("MessageId"),
                "detail": f"Snack order notification sent via SNS to {user['email']}.",
            }
        except (BotoCoreError, ClientError) as exc:
            return {
                "delivered": False,
                "channel": "Amazon SNS",
                "message_id": None,
                "detail": f"SNS publish error: {exc}",
            }

    def send_release_alert_confirmation(
        self, user: dict[str, Any], movie: dict[str, Any]
    ) -> dict[str, Any]:
        if not self.topic_arn:
            return {
                "delivered": False,
                "channel": "Amazon SNS",
                "message_id": None,
                "detail": "SNS_TOPIC_ARN is not configured.",
            }
        subject = f"Movie Magic Release Alert Set: {movie['title']}"
        message = (
            f"Hello {user['name']},\n\n"
            f"You are subscribed for release notifications for '{movie['title']}' "
            f"({movie.get('release_label', 'Coming Soon')}).\n"
            f"We will notify {user['email']} as soon as ticket bookings open!\n"
        )
        try:
            resp = self.client.publish(
                TopicArn=self.topic_arn,
                Subject=subject[:100],
                Message=message,
                MessageAttributes={
                    "user_email": {"DataType": "String", "StringValue": user["email"]},
                    "movie_id": {"DataType": "String", "StringValue": movie["movie_id"]},
                },
            )
            return {
                "delivered": True,
                "channel": "Amazon SNS",
                "message_id": resp.get("MessageId"),
                "detail": f"Release alert registered via SNS for {user['email']}.",
            }
        except (BotoCoreError, ClientError) as exc:
            return {
                "delivered": False,
                "channel": "Amazon SNS",
                "message_id": None,
                "detail": f"SNS publish error: {exc}",
            }

    def send_snack_order_confirmation(
        self, user: dict[str, Any], order: dict[str, Any]
    ) -> dict[str, Any]:
        if not self.topic_arn:
            return {
                "delivered": False,
                "channel": "Amazon SNS",
                "message_id": None,
                "detail": "SNS_TOPIC_ARN is not configured.",
            }
        items_str = ", ".join(f"{i['qty']}x {i['name']}" for i in order["items"])
        subject = f"Movie Magic Hall Snacks Order {order['order_code']}"
        message = (
            f"Hello {user['name']},\n\n"
            f"Your in-hall snack order ({order['order_code']}) is confirmed!\n"
            f"Theater  : {order['theater']} ({order['city']}) — {order['screen']}\n"
            f"Seat     : {order['seat_number']}\n"
            f"Delivery : {order['delivery_slot']}\n"
            f"Items    : {items_str}\n"
            f"Total    : INR {order['total_amount']}\n"
        )
        try:
            resp = self.client.publish(
                TopicArn=self.topic_arn,
                Subject=subject[:100],
                Message=message,
                MessageAttributes={
                    "user_email": {"DataType": "String", "StringValue": user["email"]},
                    "order_code": {"DataType": "String", "StringValue": order["order_code"]},
                },
            )
            return {
                "delivered": True,
                "channel": "Amazon SNS",
                "message_id": resp.get("MessageId"),
                "detail": f"Snack order notification sent via SNS to {user['email']}.",
            }
        except (BotoCoreError, ClientError) as exc:
            return {
                "delivered": False,
                "channel": "Amazon SNS",
                "message_id": None,
                "detail": f"SNS publish error: {exc}",
            }


class LocalNotifier(BaseNotifier):
    """Simulates Amazon SNS email confirmation in local development and records payloads."""

    mode_name = "local-sns-sim"

    def __init__(self, outbox_path: str) -> None:
        self.outbox_path = outbox_path
        os.makedirs(os.path.dirname(outbox_path), exist_ok=True)

    def _append_outbox(self, payload: dict[str, Any]) -> None:
        with _OUTBOX_LOCK:
            records: list[dict[str, Any]] = []
            if os.path.exists(self.outbox_path):
                try:
                    with open(self.outbox_path, "r", encoding="utf-8") as fh:
                        records = json.load(fh)
                except (json.JSONDecodeError, OSError):
                    records = []
            records.insert(0, payload)
            with open(self.outbox_path, "w", encoding="utf-8") as fh:
                json.dump(records[:50], fh, indent=2)

    def send_booking_confirmation(self, booking: dict[str, Any]) -> dict[str, Any]:
        message_id = f"local-sns-{uuid.uuid4().hex[:12]}"
        seats_str = ", ".join(booking["seats"])
        payload = {
            "message_id": message_id,
            "channel": "Amazon SNS (Local Simulation)",
            "sent_at": datetime.now(timezone.utc).isoformat(),
            "to_email": booking["user_email"],
            "subject": f"Movie Magic Ticket Confirmed: {booking['movie_title']} ({booking['booking_code']})",
            "body": (
                f"Hi {booking['user_name']}, your seats [{seats_str}] for "
                f"{booking['movie_title']} at {booking['theater']} ({booking['city']}) "
                f"on {booking['date']} at {booking['time']} are confirmed. "
                f"Total: INR {booking['total_amount']}."
            ),
            "booking_id": booking["booking_id"],
        }
        self._append_outbox(payload)

        return {
            "delivered": True,
            "channel": "Amazon SNS (Local Simulation)",
            "message_id": message_id,
            "detail": f"Confirmation email simulated for {booking['user_email']}.",
        }

    def send_release_alert_confirmation(
        self, user: dict[str, Any], movie: dict[str, Any]
    ) -> dict[str, Any]:
        message_id = f"local-sns-{uuid.uuid4().hex[:12]}"
        payload = {
            "message_id": message_id,
            "channel": "Amazon SNS (Local Simulation)",
            "sent_at": datetime.now(timezone.utc).isoformat(),
            "to_email": user["email"],
            "subject": f"Movie Magic Release Alert Set: {movie['title']}",
            "body": (
                f"Hi {user['name']}, we will email {user['email']} as soon as "
                f"bookings open for {movie['title']} ({movie.get('release_label', 'Coming Soon')})."
            ),
            "movie_id": movie["movie_id"],
        }
        self._append_outbox(payload)
        return {
            "delivered": True,
            "channel": "Amazon SNS (Local Simulation)",
            "message_id": message_id,
            "detail": f"Release reminder registered for {user['email']}.",
        }

    def send_snack_order_confirmation(
        self, user: dict[str, Any], order: dict[str, Any]
    ) -> dict[str, Any]:
        message_id = f"local-sns-{uuid.uuid4().hex[:12]}"
        items_str = ", ".join(f"{i['qty']}x {i['name']}" for i in order["items"])
        payload = {
            "message_id": message_id,
            "channel": "Amazon SNS (Local Simulation)",
            "sent_at": datetime.now(timezone.utc).isoformat(),
            "to_email": user["email"],
            "subject": f"Movie Magic Hall Snacks Order {order['order_code']}",
            "body": (
                f"Hi {user['name']}, your hall snacks ({items_str}) will be delivered to "
                f"{order['theater']} ({order['screen']}, Seat {order['seat_number']}) "
                f"({order['delivery_slot']}). Total: INR {order['total_amount']}."
            ),
            "order_id": order["order_id"],
        }
        self._append_outbox(payload)
        return {
            "delivered": True,
            "channel": "Amazon SNS (Local Simulation)",
            "message_id": message_id,
            "detail": f"Snack order confirmation sent to {user['email']}.",
        }

    def list_recent_notifications(self, limit: int = 50) -> list[dict[str, Any]]:
        with _OUTBOX_LOCK:
            if not os.path.exists(self.outbox_path):
                return []
            try:
                with open(self.outbox_path, "r", encoding="utf-8") as fh:
                    records = json.load(fh)
            except (json.JSONDecodeError, OSError):
                return []
        return records[:limit]


def get_notifier() -> BaseNotifier:
    if Config.STORAGE_MODE == "aws":
        return SNSNotifier(region=Config.AWS_REGION, topic_arn=Config.SNS_TOPIC_ARN)
    return LocalNotifier(outbox_path=os.path.join(Config.DATA_DIR, "sns_outbox.json"))
