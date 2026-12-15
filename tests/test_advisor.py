"""Tests for the pure Window Advisor logic."""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

# Load advisor.py directly: importing the package would pull in Home Assistant.
_PATH = Path(__file__).parent.parent / "custom_components" / "window_advisor" / "advisor.py"
_SPEC = importlib.util.spec_from_file_location("advisor", _PATH)
advisor = importlib.util.module_from_spec(_SPEC)
sys.modules["advisor"] = advisor
_SPEC.loader.exec_module(advisor)

TZ = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 10, 11, 20, 0, 0, tzinfo=TZ)


def _forecast(*temps: float) -> list:
    return [advisor.ForecastPoint(NOW + timedelta(hours=i + 1), t) for i, t in enumerate(temps)]


def _when(action: str, indoor: float, outdoor: float, forecast=()) -> str:
    return advisor.when_to(
        action,
        indoor_temp=indoor,
        outdoor_temp=outdoor,
        target_temp=21.0,
        target_delta=1.5,
        forecast=list(forecast),
        now=NOW,
    )


def test_when_to_all_good_in_range() -> None:
    assert _when("open", 21.0, 10.0) == "All good"
    assert _when("close", 21.0, 10.0) == "All good"


def test_when_to_too_cold_and_colder_outside() -> None:
    # Bedroom on 2026-10-11: 17.98 °C inside, 9.8 °C outside.
    assert _when("close", 17.98, 9.8) == NOW.isoformat()
    # No hotter hour ahead: opening can't be scheduled.
    assert _when("open", 17.98, 9.8, _forecast(9, 8, 7)) == "unknown"
    assert _when("open", 17.98, 9.8, _forecast(9, 19, 7)) == (NOW + timedelta(hours=2)).isoformat()


def test_when_to_too_hot() -> None:
    assert _when("open", 25.0, 18.0) == NOW.isoformat()
    assert _when("close", 25.0, 18.0, _forecast(20, 26)) == (NOW + timedelta(hours=2)).isoformat()
    # No hotter hour ahead -> closing won't be needed.
    assert _when("close", 25.0, 18.0, _forecast(20, 21)) == "All good"


def test_when_to_ignores_past_forecast() -> None:
    past = [advisor.ForecastPoint(NOW - timedelta(hours=1), 30.0)]
    assert _when("open", 17.0, 9.0, past) == "unknown"


def test_format_timedelta() -> None:
    fmt = advisor.format_timedelta
    assert fmt("All good", NOW) == "N/A"
    assert fmt("unknown", NOW) == "N/A"
    assert fmt(NOW.isoformat(), NOW) == "NOW!"
    assert fmt((NOW + timedelta(hours=2, minutes=5)).isoformat(), NOW) == "2h05"
    assert fmt((NOW + timedelta(days=1, hours=2, minutes=5)).isoformat(), NOW) == "1days 2h05"


def test_relative_datetime() -> None:
    rel = advisor.relative_datetime
    assert rel("All good", NOW) == "N/A"
    assert rel((NOW + timedelta(hours=1)).isoformat(), NOW) == "Today, 21:00"
    assert rel((NOW + timedelta(hours=5)).isoformat(), NOW) == "Tomorrow, 01:00"
    assert rel((NOW - timedelta(hours=1)).isoformat(), NOW) == "Earlier today, 19:00"
    assert rel((NOW - timedelta(days=1)).isoformat(), NOW) == "Yesterday, 20:00"


def test_message() -> None:
    msg = advisor.message
    assert msg("All good", "N/A", indoor_temp=21, outdoor_temp=9, unit="°C") == "N/A"
    assert (
        msg(NOW.isoformat(), "NOW!", indoor_temp=21.7, outdoor_temp=9.1, unit="°C")
        == "❄️ NOW! (Δ 12.6°C)"
    )
    assert (
        msg(NOW.isoformat(), "NOW!", indoor_temp=20, outdoor_temp=25, unit="°C")
        == "🔥 NOW! (Δ -5°C)"
    )


def _wt(state: str) -> advisor.WhenTo:
    return advisor.WhenTo(
        state=state,
        timedelta=advisor.format_timedelta(state, NOW),
        relative_datetime="",
        message="",
    )


def test_room_advice() -> None:
    now = NOW.isoformat()
    later = (NOW + timedelta(hours=3)).isoformat()
    # Close now, open later -> close (window open -> todo close).
    room = advisor.evaluate_room("on", _wt(later), _wt(now))
    assert (room.advice, room.todo, room.problem) == ("close", "close", True)
    assert room.icon == "mdi:window-closed-variant"
    # Same advice, window already closed -> nothing to do.
    room = advisor.evaluate_room("off", _wt(later), _wt(now))
    assert (room.advice, room.todo, room.problem) == ("close", "nothing", False)
    assert room.icon == "mdi:thumb-up"
    # Both "All good".
    room = advisor.evaluate_room("off", _wt("All good"), _wt("All good"))
    assert (room.advice, room.todo) == ("nothing", "nothing")


def _status(name, window, advice, when_open="All good", when_close="All good"):
    return advisor.RoomStatus(name, window, advice, when_open, when_close)


def test_aggregate_majority() -> None:
    rooms = [
        _status("Bedroom", "off", "open"),
        _status("Living Room", "off", "open"),
        _status("Office", "on", "nothing"),
    ]
    agg = advisor.evaluate_aggregate(rooms, NOW)
    assert agg.problem
    assert agg.advice == "open"
    assert agg.todo == "Open: Bedroom, Living Room"
    assert agg.todo_next == "Close: not anytime soon"
    assert agg.primary_info == "Open: Bedroom, Living Room"


def test_aggregate_template_quirk_vs_ignore_idle() -> None:
    # Live state on 2026-10-11: bedroom advisor unavailable, nobody advises
    # anything, yet the template said "Open: Bedroom, Living Room".
    close_at = (NOW + timedelta(hours=1, minutes=52)).isoformat()
    rooms = [
        _status("Bedroom", "off", None, "unknown", close_at),
        _status("Living Room", "off", "nothing"),
        _status("Office", "on", "nothing"),
    ]
    agg = advisor.evaluate_aggregate(rooms, NOW)
    assert agg.todo == "Open: Bedroom, Living Room"
    assert agg.todo_next == "Close in 1h52 (21:52)"

    agg = advisor.evaluate_aggregate(rooms, NOW, ignore_idle_rooms=True)
    assert not agg.problem
    assert agg.todo == "nothing"
    assert agg.primary_info == "Perfect — nothing to do"


def test_aggregate_ignore_idle_keeps_actionable_rooms() -> None:
    rooms = [
        _status("Bedroom", "on", "close"),
        _status("Living Room", "on", "close"),
        _status("Office", "on", "nothing"),
    ]
    assert advisor.evaluate_aggregate(rooms, NOW).todo == ("Close: Bedroom, Living Room, Office")
    assert (
        advisor.evaluate_aggregate(rooms, NOW, ignore_idle_rooms=True).todo
        == "Close: Bedroom, Living Room"
    )


def test_aggregate_todo_next_past_time_is_now() -> None:
    # The template rendered this as "Close in 23h59 (19:59)".
    past = (NOW - timedelta(minutes=1)).isoformat()
    rooms = [_status("Bedroom", "off", "open", when_close=past)]
    agg = advisor.evaluate_aggregate(rooms, NOW)
    assert agg.todo_next == "Close now (19:59)"


def test_relative_datetime_now_is_earlier_today() -> None:
    assert advisor.relative_datetime(NOW.isoformat(), NOW) == "Earlier today, 20:00"


def test_room_advice_with_unknown_open_time() -> None:
    # Too cold, colder outside and no warmer hour ahead: opening can't be
    # scheduled ("unknown"), but closing is due now.
    room = advisor.evaluate_room("on", _wt("unknown"), _wt(NOW.isoformat()))
    assert (room.advice, room.todo, room.problem) == ("close", "close", True)
    room = advisor.evaluate_room("off", _wt("unknown"), _wt(NOW.isoformat()))
    assert (room.advice, room.todo, room.problem) == ("close", "nothing", False)


def _latch(latch, value, minutes):
    return latch.update(
        value,
        NOW + timedelta(minutes=minutes),
        on=1000,
        off=600,
        delay=timedelta(minutes=2),
    )


def test_co2_latch_needs_sustained_high_reading() -> None:
    latch = advisor.Co2Latch()
    latch = _latch(latch, 1100, 0)
    assert latch.pending and not latch.high
    # A dip below the threshold resets the delay.
    assert _latch(latch, 950, 1) == advisor.Co2Latch()
    latch = _latch(advisor.Co2Latch(), 1100, 1)
    latch = _latch(latch, 1100, 2)
    assert not latch.high
    assert _latch(latch, 1050, 3).high


def test_room_without_co2_sensor_is_unaffected() -> None:
    # co2_high defaults to False: rooms without a sensor behave as before.
    open_to = _wt("2026-10-11T22:00:00+02:00")
    close_to = _wt("All good")
    assert advisor.evaluate_room("off", open_to, close_to).co2_high is False


def test_co2_latch_holds_until_well_below_threshold() -> None:
    latch = advisor.Co2Latch(high=True)
    # 950 a minute later is not enough.
    assert _latch(latch, 950, 1).high
    assert _latch(latch, 700, 2).high
    assert not _latch(latch, 590, 3).high


def test_co2_latch_unavailable_resets() -> None:
    assert _latch(advisor.Co2Latch(high=True), None, 0) == advisor.Co2Latch()


def test_co2_beats_temperature() -> None:
    # Too cold and colder outside: temperature says close, CO2 says open.
    open_to = advisor.compute_when_to(
        "open",
        indoor_temp=17.0,
        outdoor_temp=9.0,
        target_temp=21.0,
        target_delta=1.5,
        forecast=[],
        unit="°C",
        now=NOW,
    )
    close_to = advisor.compute_when_to(
        "close",
        indoor_temp=17.0,
        outdoor_temp=9.0,
        target_temp=21.0,
        target_delta=1.5,
        forecast=[],
        unit="°C",
        now=NOW,
    )
    assert advisor.evaluate_room("off", open_to, close_to).advice == "close"
    room = advisor.evaluate_room("off", open_to, close_to, co2_high=True)
    assert (room.advice, room.todo, room.co2_high) == ("open", "open", True)
    # Already open: nothing left to do.
    assert advisor.evaluate_room("on", open_to, close_to, co2_high=True).todo == "nothing"


def test_aggregate_co2_wins_vote() -> None:
    rooms = [
        advisor.RoomStatus("A", "off", "close", "All good", "All good"),
        advisor.RoomStatus("B", "off", "close", "All good", "All good"),
        advisor.RoomStatus("C", "off", "open", "All good", "All good", co2_high=True),
    ]
    result = advisor.evaluate_aggregate(rooms, NOW, ignore_idle_rooms=True)
    assert result.advice == "open"
    assert result.rooms == ("C",)


def test_aggregate_reason() -> None:
    temp = advisor.RoomStatus("A", "off", "open", "All good", "All good")
    stale = advisor.RoomStatus("B", "off", "open", "All good", "All good", co2_high=True)
    only_temp = advisor.evaluate_aggregate([temp], NOW, ignore_idle_rooms=True)
    assert (only_temp.reason, only_temp.reason_message) == (
        "temperature",
        "\U0001f321\ufe0f Temperature",
    )
    only_co2 = advisor.evaluate_aggregate([stale], NOW, ignore_idle_rooms=True)
    assert only_co2.reason == "co2"
    assert only_co2.co2_rooms == ("B",)
    assert only_co2.reason_message == "\U0001f4a8 Stale air (CO\u2082): B"
    mixed = advisor.evaluate_aggregate([temp, stale], NOW, ignore_idle_rooms=True)
    assert mixed.reason == "mixed"
    assert mixed.reason_message.splitlines() == [
        "\U0001f4a8 Stale air (CO\u2082): B",
        "\U0001f321\ufe0f Temperature: A",
    ]
    nothing = advisor.evaluate_aggregate([advisor.RoomStatus("A", "on", "open", "x", "x")], NOW)
    assert nothing.reason == "none"
