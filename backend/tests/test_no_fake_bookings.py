"""
Nothing can be booked on this site. The dialogs used to answer "Confirm" with a random PNR, seat and
"guaranteed" ticket; they must now say that no booking is made, with and without a published fare.
"""
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_phase4_fixes import FRONTEND, FS_PRE, SEARCH_PRE, _node, _read, _with  # noqa: E402

APP, FS = "frontend/js/app.js", "frontend/js/flight_search.js"
PAGES = ["flights", "trains", "buses", "city-buses", "flight-search"]
NOTICE = "Booking cannot be confirmed here."
SUCCESS = re.compile(r"issued|success|guarantee|boarding pass ready|flight confirmed|confirm (&|and|instantly|booking)|assigned|\bberth \d|seat \d|🎉|PNR:|coach", re.I)


def _check(dialog, fare):
    assert NOTICE in dialog
    visible = re.sub(r"<[^>]*>", " ", dialog.replace("does not sell tickets or issue PNRs, seats or boarding passes", ""))
    assert not SUCCESS.search(visible), SUCCESS.search(visible)
    assert "<input" not in dialog and "<button" not in dialog  # nothing to fill in or confirm
    assert "Continue on MakeMyTrip" in dialog and 'rel="noopener noreferrer"' in dialog
    assert (fare in dialog) if fare else ("Fare unavailable" in dialog and "₹" not in dialog)


@pytest.mark.parametrize("mode", ["FLIGHT", "TRAIN", "BUS"])
@pytest.mark.parametrize("price", [None, 4500])
def test_general_dialog(mode, price):
    out = _node(_with(APP, f"""
      for (const id of ['booking-modal', 'book-modal-title', 'book-modal-content']) mk(id);
      globalThis.getTransitProviderLogo = () => 'x.svg'; globalThis.lockPageScroll = () => {{}};
      const item = {{ mode: '{mode}', provider_name: 'Provider', service_identifier: 'X-1', origin_display: 'Delhi', destination_display: 'Mumbai',
        departure_time: '2026-12-20T06:00:00', arrival_time: '2026-12-20T08:10:00', duration_formatted: '2h 10m', availability_summary: 'x',
        starting_price: {json.dumps(price)}, fares: [] }};
      openBookingTicket(encodeURIComponent(JSON.stringify(item)));
      console.log(JSON.stringify({{ html: _els['book-modal-content'].innerHTML, title: _els['book-modal-title'].textContent }}));
    """, SEARCH_PRE))
    _check(out["html"], price and "₹4,500")
    assert out["title"] == "Provider (X-1)"


def test_train_class_dialog():
    out = _node(_with(APP, """
      for (const id of ['booking-modal', 'book-modal-title', 'book-modal-content']) mk(id);
      globalThis.lockPageScroll = () => {};
      window.currentTrainItems = [{ provider_name: 'Rajdhani', service_identifier: '12951', quota: 'GN', origin_display: 'A', destination_display: 'B',
        departure_time: '2026-12-20T17:00:00', arrival_time: '2026-12-21T08:35:00',
        fares: [{ travel_class: '3A', quota: 'GN', total_fare: 1942.5, base_fare: 1850, taxes: 92.5, availability_status: 'AVAILABLE-42' }] }];
      openTrainBookingModalWithClass(0, 'AC 3-Tier (3A)', 1942.5, 'AVAILABLE-42', 'GN');
      console.log(JSON.stringify({ html: _els['book-modal-content'].innerHTML, title: _els['book-modal-title'].textContent }));
    """))
    _check(out["html"], "₹1,943")
    assert "Sharma" not in out["html"] and "IRCTC Authorized" not in out["html"] and not out["title"].startswith("Reserve")


@pytest.mark.parametrize("fares,fare", [([], None), ([{"total_fare": 5285, "name": "Saver", "baggage_cabin": "7 kg", "baggage_checkin": "20 kg"}], "₹5,285")])
def test_flight_dialog_and_fare_drawer(fares, fare):
    out = _node(_with(FS, f"""
      for (const id of ['fs-cards-feed', 'fs-available-badge', 'fs-chips-container', 'booking-modal', 'book-modal-title', 'book-modal-content']) mk(id);
      globalThis.getMakeMyTripFlightUrl = () => 'https://www.makemytrip.com/flights/';
      const api = [{{ flight_number: '6E-1', airline: {{ name: 'IndiGo', iata_code: '6E' }}, departure_time: '2026-12-20T06:00:00',
                     arrival_time: '2026-12-20T08:10:00', duration_minutes: 130, stops: 1, fares: {json.dumps(fares)} }}];
      fsState.allFlights = transformApiFlights(api, {{ code: 'DEL', terminal: 'T3' }}, {{ code: 'BOM', terminal: 'T2' }});
      renderFlightCards();
      openFlightBookingModal('6E-1');
      console.log(JSON.stringify({{ card: _els['fs-cards-feed'].children.map(c => c.innerHTML).join(''), html: _els['book-modal-content'].innerHTML }}));
    """, FS_PRE))
    _check(out["html"], fare)
    for invented in ("FLEXI PLUS", "SUPER 6E", "Date Change", "₹0", "₹499", "Legroom", "MOST POPULAR", "Book Saver"):
        assert invented not in out["card"], invented
    if fare:
        assert "7 kg Cabin + 20 kg Check-in" in out["card"]  # as published


def test_no_ticket_generators_left():
    for script in (_read(APP), _read(FS)):
        for text in ("Math.random", "confirmTicket", "confirmTrainTicket", "confirmFlightTicket", "Ticket Issued", "Boarding Pass Ready", "GENERATE"):
            assert text not in script, text
    for page in FRONTEND.glob("*.html"):
        assert not re.search(r"confirm(Flight|Train)?Ticket\(", page.read_text(encoding="utf-8")), page.name


def test_pages_make_no_booking_promises_or_unsourced_prices():
    for page in PAGES:
        source = _read(f"frontend/{page}.html")
        for text in ("PNR issuance", "guaranteed", "Instant Refund", "Confirmation Predictor", "98.4%", "promo code", "cashback", "₹1,500 Off", "₹200 Off",
                     "Zero Cancellation", "seat locks", "Confirmed AC", "Best Deal", "Tatkal Desk", "boarding pass delivery"):
            assert text not in source, (page, text)
        assert not re.search(r'class="price-number">₹\d', source) and not re.search(r"from ₹\d", source), page


@pytest.mark.parametrize("published,total,status", [("GENERAL", 1850.0, "AVAILABLE-42"), ("TATKAL", 2205.0, "WL-8")])
def test_train_api_returns_published_fares_only(published, total, status):
    """A Tatkal or Ladies search used to add a surcharge and halve the seat count of the general quota."""
    from flight_aggregator.schemas.railway import TrainItemDTO
    from flight_aggregator.services.train_service import TrainService

    station = SimpleNamespace(station_code="NDLS", name="New Delhi", city="Delhi", state="Delhi")
    from datetime import datetime
    sched = SimpleNamespace(id=1, train=SimpleNamespace(train_number="12951", name="Rajdhani", train_type="RAJDHANI"), origin_station=station,
                            destination_station=station, departure_time=datetime(2026, 12, 20, 17), arrival_time=datetime(2026, 12, 21, 8),
                            duration_minutes=900, distance_km=1384, stops_count=5)
    fare = SimpleNamespace(id=1, travel_class="3A", quota=published, base_fare=total - 50, total_fare=total, currency="INR", availability_status=status)
    dto = TrainService._model_to_dto(sched, [fare])
    assert isinstance(dto, TrainItemDTO)
    assert [(f.quota, f.total_fare, f.availability_status) for f in dto.fares] == [(published, total, status)]
