"""End-to-end tests for Movie Magic Flask routes, real catalog, seat booking, hall snacks, and admin console."""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from config import Config


@pytest.fixture()
def client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(Config, "STORAGE_MODE", "local")
    monkeypatch.setattr(Config, "DATA_DIR", str(data_dir))

    app = create_app({"TESTING": True, "SECRET_KEY": "test-secret"})
    with app.test_client() as test_client:
        yield test_client


def test_health_and_home_filters(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.get_json()["status"] == "ok"

    home = client.get("/")
    assert home.status_code == 200
    assert b"Ramayana: Part One" in home.data
    assert b"/static/images/posters/mov-ramayana-part-one.jpg" in home.data
    assert b"Avengers: Doomsday" in home.data
    assert b"Hall Snacks" in home.data
    assert b"watch-trailer-btn" in home.data
    assert b'id="trailer-modal"' in home.data
    # Admin credentials/links should never be exposed on public pages
    assert b"admin@moviemagic.in" not in home.data
    assert b"Admin@123" not in home.data
    assert b"Admin Console" not in home.data

    login_page = client.get("/login")
    assert login_page.status_code == 200
    assert b"demo@moviemagic.in" not in login_page.data
    assert b"admin@moviemagic.in" not in login_page.data
    assert b"Admin@123" not in login_page.data

    # Any regular username/password works for now and auto-creates a profile
    any_login = client.post(
        "/login",
        data={"email": "rahul", "password": "any"},
        follow_redirects=True,
    )
    assert any_login.status_code == 200
    assert b"Rahul" in any_login.data
    client.get("/logout")

    # Admin email still enforces strict password check
    bad_admin = client.post(
        "/login",
        data={"email": "admin@moviemagic.in", "password": "wrong-password"},
        follow_redirects=True,
    )
    assert b"Invalid email or password" in bad_admin.data

    upcoming_page = client.get("/upcoming")
    assert upcoming_page.status_code == 200
    assert b"Avengers: Doomsday" in upcoming_page.data
    assert b"Dune: Part Three" in upcoming_page.data
    assert b"/static/images/posters/mov-dune-part-three.jpg" in upcoming_page.data

    # Chennai should show Tamil/Pan-India/English titles and NOT Hindi-only Eetha
    filtered_city = client.get("/?city=Chennai")
    assert filtered_city.status_code == 200
    assert b"O.M: Operation Mole" in filtered_city.data
    assert b"Ramayana: Part One" in filtered_city.data
    assert b"Eetha" not in filtered_city.data

    filtered_genre = client.get("/?genre=Comedy")
    assert filtered_genre.status_code == 200
    assert b"Violent Night 2" in filtered_genre.data
    assert b"Eetha" not in filtered_genre.data


def test_register_book_snacks_conflict_and_cancel_flow(client):
    # Register a new personal user profile
    reg = client.post(
        "/register",
        data={
            "name": "Riya Verma",
            "email": "riya@example.com",
            "city": "Mumbai",
            "password": "StrongPassword123",
        },
        follow_redirects=True,
    )
    assert reg.status_code == 200
    assert b"Riya Verma" in reg.data

    # Inspect live seat availability API for Ramayana: Part One in Mumbai (starts with 0 booked tickets)
    avail_before = client.get("/api/seats/mov-ramayana-part-one/st-ram-mum-1").get_json()
    assert avail_before["booked_seats"] == []
    assert avail_before["booked_count"] == 0

    seat_page_before = client.get("/book/mov-ramayana-part-one/st-ram-mum-1")
    assert seat_page_before.status_code == 200
    assert b"0 tickets booked" in seat_page_before.data
    assert b"Scan QR Code" not in seat_page_before.data

    # Book seats A1 and A2 directly
    book = client.post(
        "/book/mov-ramayana-part-one/st-ram-mum-1",
        data={"selected_seats": "A1,A2"},
        follow_redirects=True,
    )
    assert book.status_code == 200
    assert b"CONFIRMED" in book.data
    assert b"A1, A2" in book.data
    assert b"Order Snacks to Your Seat" in book.data
    assert b"Amazon SNS (Local Simulation)" in book.data

    # Verify seat availability reflects the 2 booked tickets
    avail_after = client.get("/api/seats/mov-ramayana-part-one/st-ram-mum-1").get_json()
    assert avail_after["booked_count"] == 2
    assert "A1" in avail_after["booked_seats"]
    assert "A2" in avail_after["booked_seats"]

    seat_page_after = client.get("/book/mov-ramayana-part-one/st-ram-mum-1")
    assert b"2 tickets booked" in seat_page_after.data

    # Order snacks to seat A1, A2 in the hall
    snack_resp = client.post(
        "/snacks",
        data={
            "city": "Mumbai",
            "theater": "PVR ICON: Phoenix Palladium (Lower Parel)",
            "screen": "IMAX Laser",
            "seat_number": "A1, A2",
            "delivery_slot": "During Interval",
            "movie_title": "Ramayana: Part One",
            "qty_snk-caramel-popcorn": "2",
            "qty_snk-cold-brew": "1",
        },
        follow_redirects=True,
    )
    assert snack_resp.status_code == 200
    assert b"Caramel &amp; Butter Tub Popcorn" in snack_resp.data
    assert b"PREPARING" in snack_resp.data

    # Double-booking the same seat should fail cleanly with conflict message
    conflict = client.post(
        "/book/mov-ramayana-part-one/st-ram-mum-1",
        data={"selected_seats": "A1,A3"},
        follow_redirects=True,
    )
    assert conflict.status_code == 200
    assert b"already" in conflict.data.lower() or b"just booked" in conflict.data.lower()
    assert "A3" not in client.get("/api/seats/mov-ramayana-part-one/st-ram-mum-1").get_json()["booked_seats"]

    # Check bookings page and cancel the booking
    bookings_page = client.get("/bookings")
    assert bookings_page.status_code == 200
    assert b"Ramayana: Part One" in bookings_page.data

    store = client.application.extensions["store"]
    user_bookings = store.list_user_bookings("riya@example.com")
    assert len(user_bookings) == 1
    booking_id = user_bookings[0]["booking_id"]

    cancel_resp = client.post(f"/booking/{booking_id}/cancel", follow_redirects=True)
    assert cancel_resp.status_code == 200
    assert b"CANCELLED" in cancel_resp.data

    # Seats A1 and A2 should now be released
    avail_released = client.get("/api/seats/mov-ramayana-part-one/st-ram-mum-1").get_json()
    assert "A1" not in avail_released["booked_seats"]
    assert "A2" not in avail_released["booked_seats"]

    # Subscribe to an upcoming movie release alert
    alert_resp = client.post(
        "/movies/mov-avengers-doomsday/notify",
        follow_redirects=True,
    )
    assert alert_resp.status_code == 200
    assert b"Release Alert Enabled" in alert_resp.data or b"Alert Set" in alert_resp.data

    # Every movie in catalog has an existing official poster file on disk and a trailer link
    static_dir = os.path.join(os.path.dirname(__file__), "..")
    for m in store.list_movies(status="all"):
        rel_path = m["thumbnail"].lstrip("/")
        assert os.path.exists(os.path.join(static_dir, rel_path)), f"Missing poster for {m['movie_id']}"
        assert m.get("trailer_id"), f"Missing trailer_id for {m['movie_id']}"
        assert m.get("trailer_url", "").startswith("https://www.youtube.com/watch?v="), f"Missing trailer_url for {m['movie_id']}"

    detail_resp = client.get("/movies/mov-ramayana-part-one")
    assert detail_resp.status_code == 200
    assert b"Watch Official Trailer" in detail_resp.data
    assert b"1zip1rNaNYs" in detail_resp.data


def test_admin_dashboard_and_controls(client):
    # Unauthenticated request redirects to login
    unauth = client.get("/admin", follow_redirects=False)
    assert unauth.status_code == 302
    assert "/login" in unauth.headers["Location"]

    # Non-admin user cannot access /admin
    client.post(
        "/register",
        data={
            "name": "Regular User",
            "email": "user@example.com",
            "city": "Delhi",
            "password": "Password123",
        },
        follow_redirects=True,
    )
    non_admin = client.get("/admin", follow_redirects=True)
    assert non_admin.status_code == 200
    assert b"Admin privileges are required" in non_admin.data

    # User books 2 seats and orders hall snacks
    client.post(
        "/book/mov-eetha/st-eet-mum-1",
        data={"selected_seats": "B1,B2"},
        follow_redirects=True,
    )
    client.post(
        "/snacks",
        data={
            "city": "Mumbai",
            "theater": "INOX Megaplex: Inorbit Mall (Malad)",
            "screen": "Insignia 2",
            "seat_number": "B1, B2",
            "delivery_slot": "During Interval",
            "qty_snk-cheese-nachos": "1",
        },
        follow_redirects=True,
    )
    client.get("/logout")

    # Sign in as Admin
    login_resp = client.post(
        "/login",
        data={"email": "admin@moviemagic.in", "password": "Admin@123"},
        follow_redirects=True,
    )
    assert login_resp.status_code == 200
    assert b"Theater Admin" in login_resp.data

    admin_page = client.get("/admin")
    assert admin_page.status_code == 200
    assert b"Admin Control Center" in admin_page.data
    assert b"user@example.com" in admin_page.data
    assert b"B1, B2" in admin_page.data
    assert b"Hall Snack Orders" in admin_page.data
    assert b"Loaded Jalape" in admin_page.data
    assert b"SNS Notification Dispatch Log" in admin_page.data

    # Admin marks the snack order as delivered
    store = client.application.extensions["store"]
    snack_orders = store.list_user_snack_orders("user@example.com")
    assert len(snack_orders) == 1
    order_id = snack_orders[0]["order_id"]

    deliver_resp = client.post(f"/admin/snacks/{order_id}/deliver", follow_redirects=True)
    assert deliver_resp.status_code == 200
    assert b"DELIVERED" in deliver_resp.data

    # Admin adds a new showtime
    add_st = client.post(
        "/admin/showtimes/add",
        data={
            "movie_id": "mov-eetha",
            "city": "Chennai",
            "theater": "PVR Sathyam Cinemas (Royapettah)",
            "screen": "Main Audi",
            "date": "Today",
            "time": "10:15 PM",
            "format": "2D",
        },
        follow_redirects=True,
    )
    assert add_st.status_code == 200
    assert b"Added new showtime" in add_st.data

    # Admin cancels the user's booking
    user_bookings = store.list_user_bookings("user@example.com")
    assert len(user_bookings) == 1
    booking_id = user_bookings[0]["booking_id"]

    admin_cancel = client.post(f"/admin/bookings/{booking_id}/cancel", follow_redirects=True)
    assert admin_cancel.status_code == 200
    assert b"Admin cancelled booking" in admin_cancel.data

    avail = client.get("/api/seats/mov-eetha/st-eet-mum-1").get_json()
    assert avail["booked_count"] == 0
