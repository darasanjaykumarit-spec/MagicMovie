"""Data persistence layer for Movie Magic supporting Local JSON and Amazon DynamoDB."""

from __future__ import annotations

import copy
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from services.seed_data import INITIAL_MOVIES, SEAT_ROWS, SEATS_PER_ROW, get_seat_price

_LOCAL_LOCK = threading.Lock()


class SeatConflictError(Exception):
    """Raised when one or more requested seats are already booked."""


def _convert_decimals(obj: Any) -> Any:
    if isinstance(obj, list):
        return [_convert_decimals(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _convert_decimals(v) for k, v in obj.items()}
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    return obj


def _to_dynamodb_safe(obj: Any) -> Any:
    if isinstance(obj, list):
        return [_to_dynamodb_safe(item) for item in obj]
    if isinstance(obj, dict):
        return {k: _to_dynamodb_safe(v) for k, v in obj.items()}
    if isinstance(obj, float):
        return Decimal(str(obj))
    return obj


def _build_booking_record(
    user: dict[str, Any],
    movie: dict[str, Any],
    showtime: dict[str, Any],
    seats: list[str],
) -> dict[str, Any]:
    subtotal = sum(get_seat_price(seat) for seat in seats)
    convenience_fee = Config.CONVENIENCE_FEE_PER_TICKET * len(seats)
    tax_amount = round(convenience_fee * Config.TAX_RATE)
    total_amount = subtotal + convenience_fee + tax_amount
    booking_id = f"bkg-{uuid.uuid4().hex[:12]}"
    booking_code = f"MM-{uuid.uuid4().hex[:6].upper()}"

    return {
        "booking_id": booking_id,
        "booking_code": booking_code,
        "user_email": user["email"],
        "user_name": user["name"],
        "movie_id": movie["movie_id"],
        "movie_title": movie["title"],
        "genre": movie["genre"],
        "thumbnail": movie.get("thumbnail", ""),
        "poster_motif": movie.get("poster_motif", "orbit"),
        "palette": movie.get("palette", ["#1c2541", "#e53955", "#f5c451"]),
        "showtime_id": showtime["showtime_id"],
        "city": showtime["city"],
        "theater": showtime["theater"],
        "screen": showtime["screen"],
        "format": showtime["format"],
        "date": showtime["date"],
        "time": showtime["time"],
        "seats": sorted(seats),
        "subtotal": subtotal,
        "convenience_fee": convenience_fee,
        "tax_amount": tax_amount,
        "total_amount": total_amount,
        "status": "CONFIRMED",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def _enrich_movie(movie: dict[str, Any]) -> dict[str, Any]:
    total_seats = len(SEAT_ROWS) * SEATS_PER_ROW
    showtimes = movie.get("showtimes", [])
    enriched_showtimes = []
    cities = set(movie.get("cities", []))
    for st in showtimes:
        booked = set(st.get("booked_seats", []))
        cities.add(st["city"])
        st_copy = dict(st)
        st_copy["booked_count"] = len(booked)
        st_copy["available_count"] = max(0, total_seats - len(booked))
        st_copy["total_seats"] = total_seats
        enriched_showtimes.append(st_copy)

    result = dict(movie)
    result["status"] = movie.get("status", "now_showing")
    result["release_date"] = movie.get("release_date", "")
    result["release_label"] = movie.get("release_label", "Now Showing")
    result["thumbnail"] = movie.get("thumbnail", "")
    result["trailer_id"] = movie.get("trailer_id", "")
    result["trailer_url"] = movie.get("trailer_url", "")
    result["showtimes"] = enriched_showtimes
    result["cities"] = sorted(cities)
    result["min_price"] = min(r["price"] for r in SEAT_ROWS)
    return result


class BaseStore:
    mode_name = "base"

    def create_user(self, name: str, email: str, password: str, city: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def authenticate_user(self, email: str, password: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def get_user(self, email: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def list_movies(
        self,
        city: str = "",
        genre: str = "",
        query: str = "",
        status: str = "now_showing",
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def get_movie(self, movie_id: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def get_showtime(
        self, movie_id: str, showtime_id: str
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        movie = self.get_movie(movie_id)
        if not movie:
            return None, None
        for st in movie.get("showtimes", []):
            if st["showtime_id"] == showtime_id:
                return movie, st
        return movie, None

    def create_booking(
        self,
        user: dict[str, Any],
        movie_id: str,
        showtime_id: str,
        seats: list[str],
    ) -> dict[str, Any]:
        raise NotImplementedError

    def update_booking_notification(self, booking_id: str, notification: dict[str, Any]) -> None:
        raise NotImplementedError

    def get_booking(self, booking_id: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def list_user_bookings(self, user_email: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    def cancel_booking(self, booking_id: str, user_email: str, allow_admin: bool = False) -> bool:
        raise NotImplementedError

    def subscribe_release_alert(self, user_email: str, movie_id: str) -> bool:
        raise NotImplementedError

    def list_user_alerts(self, user_email: str) -> set[str]:
        raise NotImplementedError

    def add_showtime(
        self,
        movie_id: str,
        city: str,
        theater: str,
        screen: str,
        date: str,
        time: str,
        fmt: str,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_admin_overview(self) -> dict[str, Any]:
        raise NotImplementedError

    def create_snack_order(
        self,
        user: dict[str, Any],
        city: str,
        theater: str,
        screen: str,
        seat_number: str,
        delivery_slot: str,
        items: list[dict[str, Any]],
        movie_title: str = "",
    ) -> dict[str, Any]:
        raise NotImplementedError

    def list_user_snack_orders(self, user_email: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    def update_snack_order_status(self, order_id: str, status: str) -> bool:
        raise NotImplementedError


def _sanitize_user(user: dict[str, Any]) -> dict[str, Any]:
    clean = {k: v for k, v in user.items() if k != "password_hash"}
    if not clean.get("role"):
        clean["role"] = "admin" if clean.get("email", "").lower() in Config.ADMIN_EMAILS else "user"
    return clean


def _aggregate_admin_overview(
    raw_users: list[dict[str, Any]],
    raw_movies: list[dict[str, Any]],
    raw_bookings: list[dict[str, Any]],
    alerts_by_email: dict[str, list[str]],
    raw_snack_orders: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    movies = [_enrich_movie(m) for m in raw_movies]
    movie_title_by_id = {m["movie_id"]: m["title"] for m in movies}

    bookings = sorted(raw_bookings, key=lambda b: b.get("created_at", ""), reverse=True)
    confirmed = [b for b in bookings if b.get("status") == "CONFIRMED"]
    cancelled = [b for b in bookings if b.get("status") == "CANCELLED"]

    snack_orders = sorted(raw_snack_orders or [], key=lambda s: s.get("created_at", ""), reverse=True)
    snack_revenue = sum(int(s.get("total_amount", 0)) for s in snack_orders)

    total_revenue = sum(int(b.get("total_amount", 0)) for b in confirmed)
    total_tickets_sold = sum(len(b.get("seats", [])) for b in confirmed)

    city_map: dict[str, dict[str, Any]] = {}
    movie_sales_map: dict[str, dict[str, Any]] = {}
    bookings_count_by_user: dict[str, int] = {}
    spend_by_user: dict[str, int] = {}

    for b in bookings:
        email = b.get("user_email", "").lower()
        bookings_count_by_user[email] = bookings_count_by_user.get(email, 0) + 1

    for b in confirmed:
        city = b.get("city", "Unknown")
        mid = b.get("movie_id", "")
        mtitle = b.get("movie_title", mid)
        seats_len = len(b.get("seats", []))
        amt = int(b.get("total_amount", 0))
        email = b.get("user_email", "").lower()

        spend_by_user[email] = spend_by_user.get(email, 0) + amt

        c_entry = city_map.setdefault(city, {"city": city, "bookings": 0, "tickets": 0, "revenue": 0})
        c_entry["bookings"] += 1
        c_entry["tickets"] += seats_len
        c_entry["revenue"] += amt

        m_entry = movie_sales_map.setdefault(
            mid, {"movie_id": mid, "title": mtitle, "bookings": 0, "tickets": 0, "revenue": 0}
        )
        m_entry["bookings"] += 1
        m_entry["tickets"] += seats_len
        m_entry["revenue"] += amt

    users_enriched = []
    total_alerts = 0
    for u in raw_users:
        clean = _sanitize_user(u)
        email = clean["email"].lower()
        user_alert_ids = alerts_by_email.get(email, [])
        total_alerts += len(user_alert_ids)
        clean["bookings_count"] = bookings_count_by_user.get(email, 0)
        clean["total_spend"] = spend_by_user.get(email, 0)
        clean["alert_titles"] = [movie_title_by_id.get(mid, mid) for mid in user_alert_ids]
        users_enriched.append(clean)

    users_enriched.sort(key=lambda u: u.get("created_at", ""), reverse=True)

    city_stats = sorted(city_map.values(), key=lambda x: x["revenue"], reverse=True)
    movie_stats = sorted(movie_sales_map.values(), key=lambda x: x["revenue"], reverse=True)

    return {
        "stats": {
            "total_revenue": total_revenue,
            "snack_revenue": snack_revenue,
            "snack_orders_count": len(snack_orders),
            "total_tickets_sold": total_tickets_sold,
            "confirmed_bookings": len(confirmed),
            "cancelled_bookings": len(cancelled),
            "total_users": len(users_enriched),
            "now_showing_count": sum(1 for m in movies if m["status"] == "now_showing"),
            "upcoming_count": sum(1 for m in movies if m["status"] == "upcoming"),
            "total_alerts": total_alerts,
            "total_showtimes": sum(len(m.get("showtimes", [])) for m in movies),
        },
        "city_stats": city_stats,
        "movie_stats": movie_stats,
        "movies": movies,
        "bookings": bookings,
        "snack_orders": snack_orders,
        "users": users_enriched,
    }


def _filter_movies(
    movies: list[dict[str, Any]],
    city: str = "",
    genre: str = "",
    query: str = "",
    status: str = "now_showing",
) -> list[dict[str, Any]]:
    city_norm = city.strip().lower()
    genre_norm = genre.strip().lower()
    query_norm = query.strip().lower()
    status_norm = status.strip().lower()

    filtered = []
    for raw in movies:
        movie = _enrich_movie(raw)
        if status_norm and status_norm != "all" and movie["status"].lower() != status_norm:
            continue
        if genre_norm and genre_norm != "all" and movie["genre"].lower() != genre_norm:
            continue
        if query_norm:
            haystack = " ".join(
                [
                    movie["title"],
                    movie["genre"],
                    movie.get("tagline", ""),
                    movie.get("director", ""),
                    " ".join(movie.get("cast", [])),
                    " ".join(st["theater"] for st in movie["showtimes"]),
                    " ".join(movie.get("cities", [])),
                ]
            ).lower()
            if query_norm not in haystack:
                continue

        if city_norm and city_norm != "all":
            if movie["status"] == "upcoming":
                if not any(c.lower() == city_norm for c in movie.get("cities", [])):
                    continue
                movie["filtered_showtimes"] = []
            else:
                matching_shows = [
                    st for st in movie["showtimes"] if st["city"].lower() == city_norm
                ]
                if not matching_shows:
                    continue
                movie["filtered_showtimes"] = matching_shows
        else:
            movie["filtered_showtimes"] = movie["showtimes"]
        filtered.append(movie)
    return filtered


def _build_snack_order_record(
    user: dict[str, Any],
    city: str,
    theater: str,
    screen: str,
    seat_number: str,
    delivery_slot: str,
    items: list[dict[str, Any]],
    movie_title: str = "",
) -> dict[str, Any]:
    total_amount = sum(int(i["price"]) * int(i["qty"]) for i in items)
    order_id = f"snk-{uuid.uuid4().hex[:12]}"
    order_code = f"SNK-{uuid.uuid4().hex[:5].upper()}"
    return {
        "order_id": order_id,
        "booking_id": order_id,  # compatible key if stored in DynamoDB bookings table
        "record_type": "SNACK_ORDER",
        "order_code": order_code,
        "user_email": user["email"],
        "user_name": user["name"],
        "city": city.strip(),
        "theater": theater.strip(),
        "screen": screen.strip(),
        "seat_number": seat_number.strip().upper(),
        "delivery_slot": delivery_slot.strip(),
        "movie_title": movie_title.strip(),
        "items": items,
        "total_amount": total_amount,
        "status": "PREPARING",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


class LocalStore(BaseStore):
    """Thread-safe local JSON store mirroring the DynamoDB schema."""

    mode_name = "local-json"

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        with _LOCAL_LOCK:
            if not os.path.exists(self.db_path):
                initial_db = {
                    "users": {
                        "admin@moviemagic.in": {
                            "email": "admin@moviemagic.in",
                            "name": "Theater Admin",
                            "city": "Mumbai",
                            "role": "admin",
                            "password_hash": generate_password_hash("Admin@123"),
                            "created_at": datetime.now(timezone.utc).isoformat(),
                        },
                    },
                    "movies": copy.deepcopy(INITIAL_MOVIES),
                    "bookings": {},
                    "snack_orders": {},
                    "alerts": {},
                }
                self._write_db(initial_db)
                return

            # Sync catalog with INITIAL_MOVIES while preserving users, bookings, and live booked_seats
            db = self._read_db()
            changed = False
            if "alerts" not in db:
                db["alerts"] = {}
                changed = True
            if "snack_orders" not in db:
                db["snack_orders"] = {}
                changed = True
            if "demo@moviemagic.in" in db.get("users", {}):
                del db["users"]["demo@moviemagic.in"]
                changed = True

            if "admin@moviemagic.in" not in db.get("users", {}):
                db.setdefault("users", {})["admin@moviemagic.in"] = {
                    "email": "admin@moviemagic.in",
                    "name": "Theater Admin",
                    "city": "Mumbai",
                    "role": "admin",
                    "password_hash": generate_password_hash("Admin@123"),
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
                changed = True

            existing_by_id = {m["movie_id"]: m for m in db.get("movies", [])}
            seed_ids = [m["movie_id"] for m in INITIAL_MOVIES]
            old_ids = [m["movie_id"] for m in db.get("movies", [])]

            if old_ids != seed_ids:
                synced_movies = []
                for seed_movie in INITIAL_MOVIES:
                    entry = copy.deepcopy(seed_movie)
                    prev = existing_by_id.get(seed_movie["movie_id"])
                    if prev:
                        prev_st = {st["showtime_id"]: st for st in prev.get("showtimes", [])}
                        for st in entry.get("showtimes", []):
                            if st["showtime_id"] in prev_st:
                                st["booked_seats"] = prev_st[st["showtime_id"]].get(
                                    "booked_seats", st.get("booked_seats", [])
                                )
                    synced_movies.append(entry)
                db["movies"] = synced_movies
                changed = True
            else:
                for seed_movie in INITIAL_MOVIES:
                    target = existing_by_id[seed_movie["movie_id"]]
                    for field in ("thumbnail", "trailer_id", "trailer_url", "status", "release_date", "release_label", "title", "description"):
                        if field in seed_movie and target.get(field) != seed_movie[field]:
                            target[field] = copy.deepcopy(seed_movie[field])
                            changed = True

            # Ensure showtime booked_seats reflect only actual CONFIRMED bookings (no fake defaults)
            confirmed_by_showtime: dict[str, set[str]] = {}
            for b in db.get("bookings", {}).values():
                if b.get("status") == "CONFIRMED":
                    confirmed_by_showtime.setdefault(b["showtime_id"], set()).update(b.get("seats", []))

            for m in db.get("movies", []):
                for st in m.get("showtimes", []):
                    actual_booked = sorted(confirmed_by_showtime.get(st["showtime_id"], set()))
                    if st.get("booked_seats") != actual_booked:
                        st["booked_seats"] = actual_booked
                        changed = True

            if changed:
                self._write_db(db)

    def _read_db(self) -> dict[str, Any]:
        with open(self.db_path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _write_db(self, data: dict[str, Any]) -> None:
        tmp_path = f"{self.db_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp_path, self.db_path)

    def create_user(self, name: str, email: str, password: str, city: str) -> dict[str, Any] | None:
        email_key = email.strip().lower()
        with _LOCAL_LOCK:
            db = self._read_db()
            if email_key in db["users"]:
                return None
            user = {
                "email": email_key,
                "name": name.strip(),
                "city": city.strip() or "Mumbai",
                "role": "admin" if email_key in Config.ADMIN_EMAILS else "user",
                "password_hash": generate_password_hash(password),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            db["users"][email_key] = user
            self._write_db(db)
            return _sanitize_user(user)

    def authenticate_user(self, email: str, password: str) -> dict[str, Any] | None:
        email_key = email.strip().lower()
        with _LOCAL_LOCK:
            db = self._read_db()
            user = db["users"].get(email_key)
        if not user or not check_password_hash(user["password_hash"], password):
            return None
        return _sanitize_user(user)

    def get_user(self, email: str) -> dict[str, Any] | None:
        email_key = email.strip().lower()
        with _LOCAL_LOCK:
            db = self._read_db()
            user = db["users"].get(email_key)
        if not user:
            return None
        return _sanitize_user(user)

    def list_movies(
        self,
        city: str = "",
        genre: str = "",
        query: str = "",
        status: str = "now_showing",
    ) -> list[dict[str, Any]]:
        with _LOCAL_LOCK:
            db = self._read_db()
            movies = copy.deepcopy(db["movies"])
        return _filter_movies(movies, city=city, genre=genre, query=query, status=status)

    def get_movie(self, movie_id: str) -> dict[str, Any] | None:
        with _LOCAL_LOCK:
            db = self._read_db()
            for m in db["movies"]:
                if m["movie_id"] == movie_id:
                    return _enrich_movie(copy.deepcopy(m))
        return None

    def create_booking(
        self,
        user: dict[str, Any],
        movie_id: str,
        showtime_id: str,
        seats: list[str],
    ) -> dict[str, Any]:
        normalized_seats = sorted({s.strip().upper() for s in seats if s.strip()})
        if not normalized_seats:
            raise ValueError("At least one seat must be selected.")

        with _LOCAL_LOCK:
            db = self._read_db()
            target_movie = None
            target_showtime = None
            for m in db["movies"]:
                if m["movie_id"] == movie_id:
                    target_movie = m
                    for st in m.get("showtimes", []):
                        if st["showtime_id"] == showtime_id:
                            target_showtime = st
                            break
                    break

            if not target_movie or not target_showtime:
                raise ValueError("Selected movie or showtime was not found.")

            already_booked = set(target_showtime.get("booked_seats", []))
            conflicts = sorted(already_booked.intersection(normalized_seats))
            if conflicts:
                raise SeatConflictError(
                    f"Seat(s) {', '.join(conflicts)} were just booked. Please pick other seats."
                )

            target_showtime["booked_seats"] = sorted(already_booked.union(normalized_seats))
            booking = _build_booking_record(
                user, target_movie, target_showtime, normalized_seats
            )
            db["bookings"][booking["booking_id"]] = booking
            self._write_db(db)
            return copy.deepcopy(booking)

    def update_booking_notification(self, booking_id: str, notification: dict[str, Any]) -> None:
        with _LOCAL_LOCK:
            db = self._read_db()
            if booking_id in db["bookings"]:
                db["bookings"][booking_id]["notification"] = notification
                self._write_db(db)

    def get_booking(self, booking_id: str) -> dict[str, Any] | None:
        with _LOCAL_LOCK:
            db = self._read_db()
            booking = db["bookings"].get(booking_id)
            return copy.deepcopy(booking) if booking else None

    def list_user_bookings(self, user_email: str) -> list[dict[str, Any]]:
        email_key = user_email.strip().lower()
        with _LOCAL_LOCK:
            db = self._read_db()
            items = [
                copy.deepcopy(b)
                for b in db["bookings"].values()
                if b["user_email"] == email_key
            ]
        items.sort(key=lambda b: b["created_at"], reverse=True)
        return items

    def cancel_booking(self, booking_id: str, user_email: str, allow_admin: bool = False) -> bool:
        email_key = user_email.strip().lower()
        with _LOCAL_LOCK:
            db = self._read_db()
            booking = db["bookings"].get(booking_id)
            if not booking or booking["status"] == "CANCELLED":
                return False
            if not allow_admin and booking["user_email"] != email_key:
                return False

            for m in db["movies"]:
                if m["movie_id"] == booking["movie_id"]:
                    for st in m.get("showtimes", []):
                        if st["showtime_id"] == booking["showtime_id"]:
                            remaining = set(st.get("booked_seats", [])) - set(booking["seats"])
                            st["booked_seats"] = sorted(remaining)
                            break
                    break

            booking["status"] = "CANCELLED"
            booking["cancelled_at"] = datetime.now(timezone.utc).isoformat()
            self._write_db(db)
            return True

    def subscribe_release_alert(self, user_email: str, movie_id: str) -> bool:
        email_key = user_email.strip().lower()
        with _LOCAL_LOCK:
            db = self._read_db()
            alerts = db.setdefault("alerts", {})
            user_alerts = set(alerts.get(email_key, []))
            if movie_id in user_alerts:
                return False
            user_alerts.add(movie_id)
            alerts[email_key] = sorted(user_alerts)
            self._write_db(db)
            return True

    def list_user_alerts(self, user_email: str) -> set[str]:
        email_key = user_email.strip().lower()
        with _LOCAL_LOCK:
            db = self._read_db()
            return set(db.get("alerts", {}).get(email_key, []))

    def add_showtime(
        self,
        movie_id: str,
        city: str,
        theater: str,
        screen: str,
        date: str,
        time: str,
        fmt: str,
    ) -> dict[str, Any]:
        with _LOCAL_LOCK:
            db = self._read_db()
            for m in db.get("movies", []):
                if m["movie_id"] == movie_id:
                    new_st = {
                        "showtime_id": f"st-{uuid.uuid4().hex[:8]}",
                        "city": city.strip(),
                        "theater": theater.strip(),
                        "screen": screen.strip(),
                        "date": date.strip(),
                        "time": time.strip(),
                        "format": fmt.strip(),
                        "booked_seats": [],
                    }
                    m.setdefault("showtimes", []).append(new_st)
                    if m.get("status") == "upcoming":
                        m["status"] = "now_showing"
                        m["release_label"] = "Now Showing"
                    self._write_db(db)
                    return copy.deepcopy(new_st)
        raise ValueError("Movie not found.")

    def get_admin_overview(self) -> dict[str, Any]:
        with _LOCAL_LOCK:
            db = self._read_db()
            users = copy.deepcopy(list(db.get("users", {}).values()))
            movies = copy.deepcopy(db.get("movies", []))
            bookings = copy.deepcopy(list(db.get("bookings", {}).values()))
            snack_orders = copy.deepcopy(list(db.get("snack_orders", {}).values()))
            alerts = copy.deepcopy(db.get("alerts", {}))
        return _aggregate_admin_overview(users, movies, bookings, alerts, snack_orders)

    def create_snack_order(
        self,
        user: dict[str, Any],
        city: str,
        theater: str,
        screen: str,
        seat_number: str,
        delivery_slot: str,
        items: list[dict[str, Any]],
        movie_title: str = "",
    ) -> dict[str, Any]:
        order = _build_snack_order_record(
            user=user,
            city=city,
            theater=theater,
            screen=screen,
            seat_number=seat_number,
            delivery_slot=delivery_slot,
            items=items,
            movie_title=movie_title,
        )
        with _LOCAL_LOCK:
            db = self._read_db()
            db.setdefault("snack_orders", {})[order["order_id"]] = order
            self._write_db(db)
        return copy.deepcopy(order)

    def list_user_snack_orders(self, user_email: str) -> list[dict[str, Any]]:
        email_key = user_email.strip().lower()
        with _LOCAL_LOCK:
            db = self._read_db()
            items = [
                copy.deepcopy(o)
                for o in db.get("snack_orders", {}).values()
                if o["user_email"] == email_key
            ]
        items.sort(key=lambda o: o["created_at"], reverse=True)
        return items

    def update_snack_order_status(self, order_id: str, status: str) -> bool:
        with _LOCAL_LOCK:
            db = self._read_db()
            order = db.get("snack_orders", {}).get(order_id)
            if not order:
                return False
            order["status"] = status.strip().upper()
            self._write_db(db)
            return True


class DynamoDBStore(BaseStore):
    """Amazon DynamoDB backend using EC2 IAM Role credentials via boto3."""

    mode_name = "aws-dynamodb"

    def __init__(self) -> None:
        resource = boto3.resource("dynamodb", region_name=Config.AWS_REGION)
        self.users_table = resource.Table(Config.DYNAMODB_USERS_TABLE)
        self.movies_table = resource.Table(Config.DYNAMODB_MOVIES_TABLE)
        self.bookings_table = resource.Table(Config.DYNAMODB_BOOKINGS_TABLE)

    def create_user(self, name: str, email: str, password: str, city: str) -> dict[str, Any] | None:
        email_key = email.strip().lower()
        item = {
            "email": email_key,
            "name": name.strip(),
            "city": city.strip() or "Mumbai",
            "role": "admin" if email_key in Config.ADMIN_EMAILS else "user",
            "password_hash": generate_password_hash(password),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "release_alerts": [],
        }
        try:
            self.users_table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(email)",
            )
            return _sanitize_user(item)
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return None
            raise

    def authenticate_user(self, email: str, password: str) -> dict[str, Any] | None:
        email_key = email.strip().lower()
        resp = self.users_table.get_item(Key={"email": email_key})
        user = resp.get("Item")
        if not user or not check_password_hash(user["password_hash"], password):
            return None
        return _sanitize_user(_convert_decimals(user))

    def get_user(self, email: str) -> dict[str, Any] | None:
        email_key = email.strip().lower()
        resp = self.users_table.get_item(Key={"email": email_key})
        user = resp.get("Item")
        if not user:
            return None
        return _sanitize_user(_convert_decimals(user))

    def list_movies(
        self,
        city: str = "",
        genre: str = "",
        query: str = "",
        status: str = "now_showing",
    ) -> list[dict[str, Any]]:
        resp = self.movies_table.scan()
        items = resp.get("Items", [])
        while "LastEvaluatedKey" in resp:
            resp = self.movies_table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
            items.extend(resp.get("Items", []))
        movies = [_convert_decimals(m) for m in items]
        return _filter_movies(movies, city=city, genre=genre, query=query, status=status)

    def get_movie(self, movie_id: str) -> dict[str, Any] | None:
        resp = self.movies_table.get_item(Key={"movie_id": movie_id})
        item = resp.get("Item")
        if not item:
            return None
        return _enrich_movie(_convert_decimals(item))

    def create_booking(
        self,
        user: dict[str, Any],
        movie_id: str,
        showtime_id: str,
        seats: list[str],
    ) -> dict[str, Any]:
        normalized_seats = sorted({s.strip().upper() for s in seats if s.strip()})
        if not normalized_seats:
            raise ValueError("At least one seat must be selected.")

        resp = self.movies_table.get_item(Key={"movie_id": movie_id})
        raw_movie = resp.get("Item")
        if not raw_movie:
            raise ValueError("Selected movie was not found.")
        movie = _convert_decimals(raw_movie)

        showtimes = movie.get("showtimes", [])
        st_idx = None
        for idx, st in enumerate(showtimes):
            if st["showtime_id"] == showtime_id:
                st_idx = idx
                break
        if st_idx is None:
            raise ValueError("Selected showtime was not found.")

        current_booked = list(showtimes[st_idx].get("booked_seats", []))
        conflicts = sorted(set(current_booked).intersection(normalized_seats))
        if conflicts:
            raise SeatConflictError(
                f"Seat(s) {', '.join(conflicts)} were just booked. Please pick other seats."
            )

        updated_booked = sorted(set(current_booked).union(normalized_seats))
        try:
            self.movies_table.update_item(
                Key={"movie_id": movie_id},
                UpdateExpression=f"SET showtimes[{st_idx}].booked_seats = :new_seats",
                ConditionExpression=f"showtimes[{st_idx}].booked_seats = :expected_seats",
                ExpressionAttributeValues={
                    ":new_seats": updated_booked,
                    ":expected_seats": current_booked,
                },
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise SeatConflictError(
                    "Seat availability changed while booking. Please review available seats and retry."
                ) from exc
            raise

        booking = _build_booking_record(
            user, movie, showtimes[st_idx], normalized_seats
        )
        self.bookings_table.put_item(Item=_to_dynamodb_safe(booking))
        return booking

    def update_booking_notification(self, booking_id: str, notification: dict[str, Any]) -> None:
        self.bookings_table.update_item(
            Key={"booking_id": booking_id},
            UpdateExpression="SET notification = :n",
            ExpressionAttributeValues={":n": _to_dynamodb_safe(notification)},
        )

    def get_booking(self, booking_id: str) -> dict[str, Any] | None:
        resp = self.bookings_table.get_item(Key={"booking_id": booking_id})
        item = resp.get("Item")
        return _convert_decimals(item) if item else None

    def list_user_bookings(self, user_email: str) -> list[dict[str, Any]]:
        email_key = user_email.strip().lower()
        try:
            resp = self.bookings_table.query(
                IndexName="user_email-index",
                KeyConditionExpression=Key("user_email").eq(email_key),
            )
            items = resp.get("Items", [])
        except ClientError:
            resp = self.bookings_table.scan()
            items = [i for i in resp.get("Items", []) if i.get("user_email") == email_key]
        bookings = [
            _convert_decimals(b)
            for b in items
            if b.get("record_type", "TICKET_BOOKING") != "SNACK_ORDER"
        ]
        bookings.sort(key=lambda b: b["created_at"], reverse=True)
        return bookings

    def cancel_booking(self, booking_id: str, user_email: str, allow_admin: bool = False) -> bool:
        email_key = user_email.strip().lower()
        booking = self.get_booking(booking_id)
        if not booking or booking["status"] == "CANCELLED":
            return False
        if not allow_admin and booking["user_email"] != email_key:
            return False

        resp = self.movies_table.get_item(Key={"movie_id": booking["movie_id"]})
        raw_movie = resp.get("Item")
        if raw_movie:
            movie = _convert_decimals(raw_movie)
            for idx, st in enumerate(movie.get("showtimes", [])):
                if st["showtime_id"] == booking["showtime_id"]:
                    remaining = sorted(set(st.get("booked_seats", [])) - set(booking["seats"]))
                    self.movies_table.update_item(
                        Key={"movie_id": booking["movie_id"]},
                        UpdateExpression=f"SET showtimes[{idx}].booked_seats = :new_seats",
                        ExpressionAttributeValues={":new_seats": remaining},
                    )
                    break

        self.bookings_table.update_item(
            Key={"booking_id": booking_id},
            UpdateExpression="SET #s = :cancelled, cancelled_at = :ts",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":cancelled": "CANCELLED",
                ":ts": datetime.now(timezone.utc).isoformat(),
            },
        )
        return True

    def subscribe_release_alert(self, user_email: str, movie_id: str) -> bool:
        email_key = user_email.strip().lower()
        user = self.get_user(email_key)
        if not user:
            return False
        alerts = set(user.get("release_alerts", []))
        if movie_id in alerts:
            return False
        alerts.add(movie_id)
        self.users_table.update_item(
            Key={"email": email_key},
            UpdateExpression="SET release_alerts = :alerts",
            ExpressionAttributeValues={":alerts": sorted(alerts)},
        )
        return True

    def list_user_alerts(self, user_email: str) -> set[str]:
        user = self.get_user(user_email)
        if not user:
            return set()
        return set(user.get("release_alerts", []))

    def _scan_all(self, table) -> list[dict[str, Any]]:
        resp = table.scan()
        items = resp.get("Items", [])
        while "LastEvaluatedKey" in resp:
            resp = table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
            items.extend(resp.get("Items", []))
        return [_convert_decimals(item) for item in items]

    def add_showtime(
        self,
        movie_id: str,
        city: str,
        theater: str,
        screen: str,
        date: str,
        time: str,
        fmt: str,
    ) -> dict[str, Any]:
        resp = self.movies_table.get_item(Key={"movie_id": movie_id})
        raw_movie = resp.get("Item")
        if not raw_movie:
            raise ValueError("Movie not found.")
        movie = _convert_decimals(raw_movie)
        new_st = {
            "showtime_id": f"st-{uuid.uuid4().hex[:8]}",
            "city": city.strip(),
            "theater": theater.strip(),
            "screen": screen.strip(),
            "date": date.strip(),
            "time": time.strip(),
            "format": fmt.strip(),
            "booked_seats": [],
        }
        showtimes = movie.get("showtimes", []) + [new_st]
        update_expr = "SET showtimes = :st"
        expr_vals: dict[str, Any] = {":st": showtimes}
        if movie.get("status") == "upcoming":
            update_expr += ", #s = :ns, release_label = :rl"
            expr_vals[":ns"] = "now_showing"
            expr_vals[":rl"] = "Now Showing"
            self.movies_table.update_item(
                Key={"movie_id": movie_id},
                UpdateExpression=update_expr,
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues=expr_vals,
            )
        else:
            self.movies_table.update_item(
                Key={"movie_id": movie_id},
                UpdateExpression=update_expr,
                ExpressionAttributeValues=expr_vals,
            )
        return new_st

    def get_admin_overview(self) -> dict[str, Any]:
        users = self._scan_all(self.users_table)
        movies = self._scan_all(self.movies_table)
        all_items = self._scan_all(self.bookings_table)
        bookings = [i for i in all_items if i.get("record_type", "TICKET_BOOKING") != "SNACK_ORDER"]
        snack_orders = [i for i in all_items if i.get("record_type") == "SNACK_ORDER"]
        alerts_by_email = {
            u["email"].lower(): u.get("release_alerts", []) for u in users if u.get("email")
        }
        return _aggregate_admin_overview(users, movies, bookings, alerts_by_email, snack_orders)

    def create_snack_order(
        self,
        user: dict[str, Any],
        city: str,
        theater: str,
        screen: str,
        seat_number: str,
        delivery_slot: str,
        items: list[dict[str, Any]],
        movie_title: str = "",
    ) -> dict[str, Any]:
        order = _build_snack_order_record(
            user=user,
            city=city,
            theater=theater,
            screen=screen,
            seat_number=seat_number,
            delivery_slot=delivery_slot,
            items=items,
            movie_title=movie_title,
        )
        self.bookings_table.put_item(Item=_to_dynamodb_safe(order))
        return order

    def list_user_snack_orders(self, user_email: str) -> list[dict[str, Any]]:
        email_key = user_email.strip().lower()
        try:
            resp = self.bookings_table.query(
                IndexName="user_email-index",
                KeyConditionExpression=Key("user_email").eq(email_key),
            )
            items = resp.get("Items", [])
        except ClientError:
            resp = self.bookings_table.scan()
            items = [i for i in resp.get("Items", []) if i.get("user_email") == email_key]
        orders = [_convert_decimals(o) for o in items if o.get("record_type") == "SNACK_ORDER"]
        orders.sort(key=lambda o: o["created_at"], reverse=True)
        return orders

    def update_snack_order_status(self, order_id: str, status: str) -> bool:
        resp = self.bookings_table.get_item(Key={"booking_id": order_id})
        item = resp.get("Item")
        if not item or item.get("record_type") != "SNACK_ORDER":
            return False
        self.bookings_table.update_item(
            Key={"booking_id": order_id},
            UpdateExpression="SET #s = :st",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":st": status.strip().upper()},
        )
        return True


def get_store() -> BaseStore:
    if Config.STORAGE_MODE == "aws":
        return DynamoDBStore()
    return LocalStore(db_path=os.path.join(Config.DATA_DIR, "local_db.json"))
