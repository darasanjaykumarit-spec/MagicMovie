"""Movie Magic: Smart Movie Ticket Booking System — Flask Application."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable

from flask import (
    Flask,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from config import Config
from services import get_notifier, get_store
from services.seed_data import (
    CITIES,
    GENRES,
    SEAT_ROWS,
    SEATS_PER_ROW,
    SNACK_MENU,
    get_seat_price,
    get_snack_by_id,
)
from services.store import SeatConflictError


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    store = get_store()
    notifier = get_notifier()
    app.extensions["store"] = store
    app.extensions["notifier"] = notifier

    def login_required(view: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(view)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            if not g.current_user:
                flash("Please sign in to complete your ticket booking.", "info")
                return redirect(url_for("login", next=request.full_path))
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(view)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            if not g.current_user:
                flash("Please sign in with an admin account to access the Admin Console.", "info")
                return redirect(url_for("login", next=request.full_path))
            if g.current_user.get("role") != "admin":
                flash("Admin privileges are required to access the Admin Console.", "error")
                return redirect(url_for("index"))
            return view(*args, **kwargs)

        return wrapped

    @app.before_request
    def load_current_user() -> None:
        email = session.get("user_email")
        g.current_user = store.get_user(email) if email else None
        if email and not g.current_user:
            session.pop("user_email", None)

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        default_city = (
            session.get("preferred_city")
            or (g.current_user.get("city") if g.current_user else "")
            or ""
        )
        user_alerts = (
            store.list_user_alerts(g.current_user["email"])
            if g.current_user
            else set()
        )
        return {
            "current_user": g.current_user,
            "user_alerts": user_alerts,
            "cities": CITIES,
            "genres": GENRES,
            "selected_city": request.args.get("city", default_city),
            "storage_mode": store.mode_name,
            "notifier_mode": notifier.mode_name,
            "convenience_fee": Config.CONVENIENCE_FEE_PER_TICKET,
            "tax_rate": Config.TAX_RATE,
        }

    @app.route("/health")
    def health() -> Any:
        return jsonify(
            {
                "status": "ok",
                "app": "Movie Magic",
                "storage": store.mode_name,
                "notifier": notifier.mode_name,
            }
        )

    @app.route("/")
    def index() -> str:
        city = request.args.get("city", "").strip()
        genre = request.args.get("genre", "").strip()
        query = request.args.get("q", "").strip()

        if "city" in request.args:
            session["preferred_city"] = city

        movies = store.list_movies(city=city, genre=genre, query=query, status="now_showing")
        upcoming_movies = store.list_movies(city=city, genre=genre, query=query, status="upcoming")
        all_movies = store.list_movies(status="now_showing")
        featured_movie = next(
            (m for m in all_movies if m.get("featured")),
            all_movies[0] if all_movies else None,
        )

        return render_template(
            "index.html",
            movies=movies,
            upcoming_movies=upcoming_movies,
            featured_movie=featured_movie,
            active_city=city,
            active_genre=genre,
            search_query=query,
        )

    @app.route("/upcoming")
    def upcoming() -> str:
        city = request.args.get("city", "").strip()
        genre = request.args.get("genre", "").strip()
        query = request.args.get("q", "").strip()

        upcoming_movies = store.list_movies(city=city, genre=genre, query=query, status="upcoming")
        return render_template(
            "upcoming.html",
            upcoming_movies=upcoming_movies,
            active_city=city,
            active_genre=genre,
            search_query=query,
        )

    @app.route("/movies/<movie_id>")
    def movie_detail(movie_id: str) -> Any:
        movie = store.get_movie(movie_id)
        if not movie:
            flash("Movie not found.", "error")
            return redirect(url_for("index"))

        city_filter = request.args.get("city", "").strip()
        showtimes = movie["showtimes"]
        if city_filter and city_filter.lower() != "all":
            filtered = [st for st in showtimes if st["city"].lower() == city_filter.lower()]
        else:
            filtered = showtimes

        return render_template(
            "movie_detail.html",
            movie=movie,
            showtimes=filtered,
            city_filter=city_filter,
        )

    @app.route("/movies/<movie_id>/notify", methods=["POST"])
    @login_required
    def notify_upcoming(movie_id: str) -> Any:
        movie = store.get_movie(movie_id)
        if not movie:
            flash("Movie not found.", "error")
            return redirect(url_for("index"))

        added = store.subscribe_release_alert(g.current_user["email"], movie_id)
        if added:
            notification = notifier.send_release_alert_confirmation(g.current_user, movie)
            flash(f"Release alert set for {movie['title']}! {notification['detail']}", "success")
        else:
            flash(f"You already have a release alert enabled for {movie['title']}.", "info")

        next_url = request.form.get("next") or url_for("movie_detail", movie_id=movie_id)
        return redirect(next_url)

    @app.route("/book/<movie_id>/<showtime_id>", methods=["GET", "POST"])
    def select_seats(movie_id: str, showtime_id: str) -> Any:
        movie, showtime = store.get_showtime(movie_id, showtime_id)
        if not movie or not showtime:
            flash("Showtime not found.", "error")
            return redirect(url_for("index"))

        if request.method == "POST":
            if not g.current_user:
                flash("Please sign in to confirm your seat reservation.", "info")
                return redirect(
                    url_for(
                        "login",
                        next=url_for("select_seats", movie_id=movie_id, showtime_id=showtime_id),
                    )
                )

            seats_raw = request.form.get("selected_seats", "")
            seats = [s.strip().upper() for s in seats_raw.split(",") if s.strip()]
            if not seats:
                flash("Please select at least one seat from the theater map.", "error")
                return redirect(url_for("select_seats", movie_id=movie_id, showtime_id=showtime_id))

            try:
                booking = store.create_booking(
                    g.current_user, movie_id, showtime_id, seats
                )
            except SeatConflictError as exc:
                flash(str(exc), "error")
                return redirect(url_for("select_seats", movie_id=movie_id, showtime_id=showtime_id))
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(url_for("select_seats", movie_id=movie_id, showtime_id=showtime_id))

            notification = notifier.send_booking_confirmation(booking)
            store.update_booking_notification(booking["booking_id"], notification)
            flash("Tickets booked! Confirmation dispatched.", "success")
            return redirect(url_for("booking_confirmation", booking_id=booking["booking_id"]))

        booked_seats = set(showtime.get("booked_seats", []))
        return render_template(
            "seat_selection.html",
            movie=movie,
            showtime=showtime,
            seat_rows=SEAT_ROWS,
            seats_per_row=SEATS_PER_ROW,
            booked_seats=booked_seats,
        )

    @app.route("/api/seats/<movie_id>/<showtime_id>")
    def api_seat_availability(movie_id: str, showtime_id: str) -> Any:
        movie, showtime = store.get_showtime(movie_id, showtime_id)
        if not movie or not showtime:
            return jsonify({"error": "Showtime not found"}), 404
        booked = sorted(showtime.get("booked_seats", []))
        total = len(SEAT_ROWS) * SEATS_PER_ROW
        return jsonify(
            {
                "movie_id": movie_id,
                "showtime_id": showtime_id,
                "booked_seats": booked,
                "booked_count": len(booked),
                "available_count": max(0, total - len(booked)),
                "total_seats": total,
            }
        )

    @app.route("/booking/<booking_id>")
    @login_required
    def booking_confirmation(booking_id: str) -> Any:
        booking = store.get_booking(booking_id)
        is_owner = booking and booking["user_email"] == g.current_user["email"]
        is_admin = g.current_user.get("role") == "admin"
        if not booking or (not is_owner and not is_admin):
            flash("Booking record not found.", "error")
            return redirect(url_for("my_bookings"))
        return render_template("booking_confirmation.html", booking=booking)

    @app.route("/bookings")
    @login_required
    def my_bookings() -> str:
        bookings = store.list_user_bookings(g.current_user["email"])
        return render_template("bookings.html", bookings=bookings)

    @app.route("/booking/<booking_id>/cancel", methods=["POST"])
    @login_required
    def cancel_booking(booking_id: str) -> Any:
        if store.cancel_booking(booking_id, g.current_user["email"]):
            flash("Booking cancelled and seats released.", "info")
        else:
            flash("Unable to cancel this booking.", "error")
        return redirect(url_for("my_bookings"))

    @app.route("/register", methods=["GET", "POST"])
    def register() -> Any:
        if g.current_user:
            return redirect(url_for("index"))

        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            city = request.form.get("city", "Mumbai").strip()

            if len(name) < 2 or "@" not in email or len(password) < 6:
                flash("Enter a valid name, email, and a password of at least 6 characters.", "error")
                return render_template("register.html", form_data=request.form)

            user = store.create_user(name=name, email=email, password=password, city=city)
            if not user:
                flash("An account with this email already exists. Please log in.", "error")
                return render_template("register.html", form_data=request.form)

            session["user_email"] = user["email"]
            session["preferred_city"] = user["city"]
            flash(f"Welcome to Movie Magic, {user['name']}!", "success")
            next_url = request.args.get("next") or url_for("index")
            return redirect(next_url)

        return render_template("register.html", form_data={})

    @app.route("/login", methods=["GET", "POST"])
    def login() -> Any:
        if g.current_user:
            return redirect(url_for("index"))

        if request.method == "POST":
            identifier = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            if not identifier or not password:
                flash("Please enter a username/email and password.", "error")
                return render_template("login.html", email=identifier)

            if identifier in Config.ADMIN_EMAILS:
                user = store.authenticate_user(email=identifier, password=password)
                if not user:
                    flash("Invalid email or password.", "error")
                    return render_template("login.html", email=identifier)
            else:
                # Temporary open login: accept any non-admin username/email & password and auto-create profile
                # TODO: Replace with strict store.authenticate_user() verification before production.
                user = store.get_user(identifier)
                if not user:
                    display_name = identifier.split("@")[0].replace(".", " ").replace("_", " ").strip().title() or "Moviegoer"
                    default_city = session.get("preferred_city") or "Mumbai"
                    user = store.create_user(
                        name=display_name,
                        email=identifier,
                        password=password,
                        city=default_city,
                    )

            session["user_email"] = user["email"]
            session["preferred_city"] = user.get("city", "")
            flash(f"Welcome, {user['name']}!", "success")
            next_url = request.args.get("next") or request.form.get("next") or url_for("index")
            return redirect(next_url)

        return render_template("login.html", email="")

    @app.route("/logout")
    def logout() -> Any:
        session.pop("user_email", None)
        flash("You have been signed out.", "info")
        return redirect(url_for("index"))

    @app.route("/snacks", methods=["GET", "POST"])
    def hall_snacks() -> Any:
        if request.method == "POST":
            if not g.current_user:
                flash("Please sign in with your profile to place a hall snack order.", "info")
                return redirect(url_for("login", next=url_for("hall_snacks")))

            selected_items = []
            for item in SNACK_MENU:
                try:
                    qty = int(request.form.get(f"qty_{item['snack_id']}", "0"))
                except ValueError:
                    qty = 0
                if qty > 0:
                    qty = min(qty, 10)
                    selected_items.append(
                        {
                            "snack_id": item["snack_id"],
                            "name": item["name"],
                            "price": item["price"],
                            "qty": qty,
                        }
                    )

            if not selected_items:
                flash("Please select at least one snack or beverage item.", "error")
                return redirect(url_for("hall_snacks"))

            city = request.form.get("city", "").strip() or g.current_user.get("city", "Mumbai")
            theater = request.form.get("theater", "").strip()
            screen = request.form.get("screen", "").strip() or "Audi 1"
            seat_number = request.form.get("seat_number", "").strip().upper()
            delivery_slot = request.form.get("delivery_slot", "During Interval").strip()
            movie_title = request.form.get("movie_title", "").strip()

            if not theater or not seat_number:
                flash("Please enter your theater and hall seat number for delivery.", "error")
                return redirect(url_for("hall_snacks"))

            order = store.create_snack_order(
                user=g.current_user,
                city=city,
                theater=theater,
                screen=screen,
                seat_number=seat_number,
                delivery_slot=delivery_slot,
                items=selected_items,
                movie_title=movie_title,
            )
            notification = notifier.send_snack_order_confirmation(g.current_user, order)
            flash(
                f"Hall snack order {order['order_code']} placed for Seat {order['seat_number']}! {notification['detail']}",
                "success",
            )
            return redirect(url_for("hall_snacks") + "#my-snack-orders")

        user_bookings = (
            [b for b in store.list_user_bookings(g.current_user["email"]) if b.get("status") == "CONFIRMED"]
            if g.current_user
            else []
        )
        snack_orders = (
            store.list_user_snack_orders(g.current_user["email"])
            if g.current_user
            else []
        )
        preselect_booking_id = request.args.get("booking_id", "").strip()
        selected_booking = next(
            (b for b in user_bookings if b["booking_id"] == preselect_booking_id),
            user_bookings[0] if user_bookings else None,
        )

        return render_template(
            "snacks.html",
            snack_menu=SNACK_MENU,
            user_bookings=user_bookings,
            selected_booking=selected_booking,
            snack_orders=snack_orders,
        )

    @app.route("/architecture")
    def architecture() -> str:
        return render_template("architecture.html")

    @app.route("/admin")
    @admin_required
    def admin_dashboard() -> str:
        overview = store.get_admin_overview()
        notifications = notifier.list_recent_notifications(limit=50)
        return render_template(
            "admin.html",
            overview=overview,
            notifications=notifications,
        )

    @app.route("/admin/bookings/<booking_id>/cancel", methods=["POST"])
    @admin_required
    def admin_cancel_booking(booking_id: str) -> Any:
        if store.cancel_booking(booking_id, g.current_user["email"], allow_admin=True):
            flash(f"Admin cancelled booking {booking_id} and released seats.", "info")
        else:
            flash("Booking could not be cancelled (already cancelled or not found).", "error")
        return redirect(url_for("admin_dashboard") + "#admin-bookings")

    @app.route("/admin/showtimes/add", methods=["POST"])
    @admin_required
    def admin_add_showtime() -> Any:
        movie_id = request.form.get("movie_id", "").strip()
        city = request.form.get("city", "").strip()
        theater = request.form.get("theater", "").strip()
        screen = request.form.get("screen", "").strip() or "Audi 1"
        date = request.form.get("date", "").strip() or "Today"
        time = request.form.get("time", "").strip()
        fmt = request.form.get("format", "").strip() or "2D"

        if not (movie_id and city and theater and time):
            flash("Movie, city, theater, and showtime are required.", "error")
            return redirect(url_for("admin_dashboard") + "#admin-showtimes")

        try:
            store.add_showtime(
                movie_id=movie_id,
                city=city,
                theater=theater,
                screen=screen,
                date=date,
                time=time,
                fmt=fmt,
            )
            flash(f"Added new showtime at {theater} ({city}) at {time}.", "success")
        except ValueError as exc:
            flash(str(exc), "error")
        return redirect(url_for("admin_dashboard") + "#admin-showtimes")

    @app.route("/admin/snacks/<order_id>/deliver", methods=["POST"])
    @admin_required
    def admin_deliver_snack(order_id: str) -> Any:
        if store.update_snack_order_status(order_id, "DELIVERED"):
            flash(f"Marked snack order {order_id} as delivered.", "success")
        else:
            flash("Snack order not found.", "error")
        return redirect(url_for("admin_dashboard") + "#admin-snacks")

    @app.template_filter("seat_price")
    def seat_price_filter(seat_id: str) -> int:
        return get_seat_price(seat_id)

    return app


app = create_app()


if __name__ == "__main__":
    import os

    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "true").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug)
