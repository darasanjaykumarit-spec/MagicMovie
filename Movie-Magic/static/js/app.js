document.addEventListener("DOMContentLoaded", () => {
  initSeatMap();
  initSnackMenu();
  initTrailerModal();
});

function initSeatMap() {
  const seatContainer = document.getElementById("seat-grid");
  if (!seatContainer) return;

  const maxSeats = 8;
  const selected = new Set();
  const seatButtons = seatContainer.querySelectorAll(".seat-btn");
  const selectedInput = document.getElementById("selected-seats-input");
  const selectedTags = document.getElementById("selected-seats-tags");
  const seatCountEl = document.getElementById("summary-seat-count");
  const subtotalEl = document.getElementById("summary-subtotal");
  const feeEl = document.getElementById("summary-fee");
  const taxEl = document.getElementById("summary-tax");
  const totalEl = document.getElementById("summary-total");
  const submitBtn = document.getElementById("confirm-booking-btn");
  const limitNotice = document.getElementById("seat-limit-notice");
  const refreshBtn = document.getElementById("refresh-seats-btn");

  const feePerTicket = Number(seatContainer.dataset.feePerTicket || 25);
  const taxRate = Number(seatContainer.dataset.taxRate || 0.18);
  const apiUrl = seatContainer.dataset.availabilityUrl;

  function renderSummary() {
    const seats = Array.from(selected).sort();
    let subtotal = 0;

    selectedTags.innerHTML = "";
    if (seats.length === 0) {
      selectedTags.innerHTML =
        '<span style="color: var(--text-muted); font-size: 0.85rem;">Tap seats on the theater map to begin.</span>';
    } else {
      seats.forEach((seatId) => {
        const btn = seatContainer.querySelector(`.seat-btn[data-seat="${seatId}"]`);
        const price = btn ? Number(btn.dataset.price || 0) : 0;
        subtotal += price;

        const tag = document.createElement("span");
        tag.className = "seat-tag";
        tag.textContent = `${seatId} (₹${price})`;
        selectedTags.appendChild(tag);
      });
    }

    const fee = feePerTicket * seats.length;
    const tax = Math.round(fee * taxRate);
    const total = subtotal + fee + tax;

    seatCountEl.textContent = seats.length;
    subtotalEl.textContent = `₹${subtotal}`;
    feeEl.textContent = `₹${fee}`;
    taxEl.textContent = `₹${tax}`;
    totalEl.textContent = `₹${total}`;
    selectedInput.value = seats.join(",");

    if (submitBtn) {
      submitBtn.disabled = seats.length === 0;
    }
  }

  seatButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.disabled) return;
      const seatId = btn.dataset.seat;

      if (selected.has(seatId)) {
        selected.delete(seatId);
        btn.classList.remove("selected");
        if (limitNotice) limitNotice.textContent = "";
      } else {
        if (selected.size >= maxSeats) {
          if (limitNotice) {
            limitNotice.textContent = `You can reserve up to ${maxSeats} seats per booking.`;
          }
          return;
        }
        selected.add(seatId);
        btn.classList.add("selected");
        if (limitNotice) limitNotice.textContent = "";
      }

      renderSummary();
    });
  });

  if (refreshBtn && apiUrl) {
    refreshBtn.addEventListener("click", async () => {
      refreshBtn.disabled = true;
      refreshBtn.textContent = "Checking...";
      try {
        const resp = await fetch(apiUrl);
        if (!resp.ok) throw new Error("Failed to refresh");
        const data = await resp.json();
        const bookedSet = new Set(data.booked_seats || []);

        seatButtons.forEach((btn) => {
          const seatId = btn.dataset.seat;
          if (bookedSet.has(seatId)) {
            btn.disabled = true;
            btn.classList.add("booked");
            btn.classList.remove("selected");
            selected.delete(seatId);
          } else {
            btn.disabled = false;
            btn.classList.remove("booked");
          }
        });

        const bookedEl = document.getElementById("live-booked-count");
        if (bookedEl) {
          const count = Number(data.booked_count ?? bookedSet.size);
          bookedEl.textContent = `${count} ${count === 1 ? "ticket" : "tickets"} booked`;
        }
        renderSummary();
      } catch (err) {
        if (limitNotice) limitNotice.textContent = "Could not refresh seat status right now.";
      } finally {
        refreshBtn.disabled = false;
        refreshBtn.textContent = "Refresh Live Availability";
      }
    });
  }

  renderSummary();
}

function initSnackMenu() {
  const form = document.getElementById("snacks-order-form");
  if (!form) return;

  const cards = form.querySelectorAll(".snack-card");
  const totalItemsEl = document.getElementById("snack-total-items");
  const totalAmountEl = document.getElementById("snack-total-amount");
  const submitBtn = document.getElementById("submit-snack-btn");
  const bookingSelect = document.getElementById("snack-booking-select");
  const cityInput = document.getElementById("snack-city");
  const theaterInput = document.getElementById("snack-theater");
  const screenInput = document.getElementById("snack-screen");
  const seatInput = document.getElementById("snack-seat");
  const movieInput = document.getElementById("snack-movie-title");

  function updateTotals() {
    let items = 0;
    let total = 0;
    cards.forEach((card) => {
      const price = Number(card.dataset.price || 0);
      const input = card.querySelector(".qty-input");
      const qty = Number(input ? input.value : 0);
      items += qty;
      total += qty * price;
    });

    if (totalItemsEl) totalItemsEl.textContent = items;
    if (totalAmountEl) totalAmountEl.textContent = `₹${total}`;
    if (submitBtn) submitBtn.disabled = items === 0;
  }

  cards.forEach((card) => {
    const input = card.querySelector(".qty-input");
    const minus = card.querySelector(".qty-minus");
    const plus = card.querySelector(".qty-plus");

    if (minus && input) {
      minus.addEventListener("click", () => {
        const val = Math.max(0, Number(input.value || 0) - 1);
        input.value = val;
        updateTotals();
      });
    }

    if (plus && input) {
      plus.addEventListener("click", () => {
        const val = Math.min(10, Number(input.value || 0) + 1);
        input.value = val;
        updateTotals();
      });
    }
  });

  if (bookingSelect) {
    bookingSelect.addEventListener("change", () => {
      const opt = bookingSelect.options[bookingSelect.selectedIndex];
      if (!opt || !opt.value) return;
      if (cityInput && opt.dataset.city) cityInput.value = opt.dataset.city;
      if (theaterInput && opt.dataset.theater) theaterInput.value = opt.dataset.theater;
      if (screenInput && opt.dataset.screen) screenInput.value = opt.dataset.screen;
      if (seatInput && opt.dataset.seats) seatInput.value = opt.dataset.seats;
      if (movieInput && opt.dataset.movie) movieInput.value = opt.dataset.movie;
    });
  }

  updateTotals();
}

function initTrailerModal() {
  const modal = document.getElementById("trailer-modal");
  const iframe = document.getElementById("trailer-iframe");
  const titleEl = document.getElementById("trailer-modal-title");
  const externalLink = document.getElementById("trailer-external-link");
  if (!modal || !iframe) return;

  function openTrailer(trailerId, trailerUrl, movieTitle) {
    if (titleEl) titleEl.textContent = `${movieTitle} — Official Trailer`;
    if (externalLink) {
      externalLink.href = trailerUrl || `https://www.youtube.com/watch?v=${trailerId}`;
    }
    iframe.src = `https://www.youtube.com/embed/${encodeURIComponent(trailerId)}?autoplay=1&rel=0`;
    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
  }

  function closeTrailer() {
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
    iframe.src = "";
  }

  document.querySelectorAll(".watch-trailer-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.dataset.trailerId;
      const url = btn.dataset.trailerUrl;
      const title = btn.dataset.movieTitle || "Movie";
      if (id) {
        openTrailer(id, url, title);
      } else if (url) {
        window.open(url, "_blank", "noopener,noreferrer");
      }
    });
  });

  modal.querySelectorAll("[data-close-trailer]").forEach((el) => {
    el.addEventListener("click", closeTrailer);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && modal.classList.contains("open")) {
      closeTrailer();
    }
  });
}
