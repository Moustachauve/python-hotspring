"""Tests for Hot Spring client."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from http import HTTPMethod
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

import aiohttp
import pytest
from aiohttp import web
from aresponses import Response, ResponsesMockServer

from hotspring import (
    DeviceType,
    HotSpring,
    HotSpringCommandError,
    HotSpringConnectionError,
    HotSpringConnectionTimeoutError,
    HotSpringError,
    HotSpringInvalidDeviceError,
    HotSpringNotReadyError,
    HotSpringSNADetectedError,
)
from hotspring import hotspring as hotspring_module
from hotspring.const import (
    BrightnessLevel,
    Endpoint,
    HeatingMode,
    JetSpeed,
    LightColor,
    LightWheelMode,
)

if TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    """Load a fixture as a JSON string."""
    return (FIXTURES_DIR / name).read_text()


def _json_response(fixture_name: str, status: int = 200) -> Response:
    """Create a JSON response from a fixture file."""
    return Response(
        status=status,
        headers={"Content-Type": "application/json"},
        text=_load(fixture_name),
    )


def _raw_json(payload: object, status: int = 200) -> Response:
    """Create a JSON response from an inline payload."""
    return Response(
        status=status,
        headers={"Content-Type": "application/json"},
        text=json.dumps(payload),
    )


async def _timeout_handler(_: aiohttp.web.Request) -> Response:
    """Simulate a slow endpoint that exceeds request_timeout."""
    await asyncio.sleep(0.2)
    return Response(text="timeout")


# pylint: disable=too-many-arguments,too-many-positional-arguments
def _add_update_mocks(  # noqa: PLR0913
    aresponses: ResponsesMockServer,
    *,
    status_fixture: str = "status.json",
    status_payload: dict[str, object] | None = None,
    startup_status: int = 200,
    startup_fixture: str = "startup.json",
    connect_payload: str | None = None,
    spamodel_status: int = 200,
    debug_response: Response | None = None,
) -> None:
    """Add mock responses for a full update() call."""
    host = "192.168.1.100"
    status_response = (
        _raw_json(status_payload)
        if status_payload is not None
        else _json_response(status_fixture)
    )
    aresponses.add(host, Endpoint.STATUS, HTTPMethod.GET, status_response)
    aresponses.add(
        host,
        Endpoint.STARTUP,
        HTTPMethod.GET,
        _json_response(startup_fixture, status=startup_status),
    )
    connect = connect_payload or _load("spa_connect_status.json")
    aresponses.add(
        host,
        Endpoint.SPA_CONNECT_STATUS,
        HTTPMethod.GET,
        Response(
            status=200,
            headers={"Content-Type": "application/json"},
            text=connect,
        ),
    )
    aresponses.add(
        host,
        Endpoint.SPA_MODEL,
        HTTPMethod.GET,
        _json_response("spamodel.json", status=spamodel_status),
    )
    aresponses.add(
        host,
        Endpoint.DEBUG_DATA,
        HTTPMethod.GET,
        debug_response or _json_response("debug_data.json"),
    )


class TestUpdate:
    """Tests for the update() method."""

    async def test_update_success(
        self, aresponses: ResponsesMockServer, snapshot: SnapshotAssertion
    ) -> None:
        """Test successful full update."""
        _add_update_mocks(aresponses)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()

        assert spa == snapshot
        assert client.spa is spa

    async def test_update_empty_response(self, aresponses: ResponsesMockServer) -> None:
        """Test update with non-JSON response raises error."""
        aresponses.add(
            "192.168.1.100",
            Endpoint.STATUS,
            HTTPMethod.GET,
            Response(
                status=200,
                headers={"Content-Type": "text/html"},
                text="not json",
            ),
        )
        # Backoff retries 3 times
        aresponses.add(
            "192.168.1.100",
            Endpoint.STATUS,
            HTTPMethod.GET,
            Response(
                status=200,
                headers={"Content-Type": "text/html"},
                text="not json",
            ),
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.STATUS,
            HTTPMethod.GET,
            Response(
                status=200,
                headers={"Content-Type": "text/html"},
                text="not json",
            ),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with pytest.raises(HotSpringError, match="Invalid JSON"):
                await client.update()

    async def test_update_reuses_spa_object(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that update reuses the same Spa object."""
        _add_update_mocks(aresponses)
        # Second update fetches /status and /spaConnectStatus (cached static identity)
        aresponses.add(
            "192.168.1.100",
            Endpoint.STATUS,
            HTTPMethod.GET,
            _json_response("status.json"),
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_CONNECT_STATUS,
            HTTPMethod.GET,
            _json_response("spa_connect_status.json"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa1 = await client.update()
            spa2 = await client.update()

        assert spa1 is spa2

    async def test_update_cached_identity(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that subsequent updates preserve cached identity."""
        _add_update_mocks(aresponses)
        aresponses.add(
            "192.168.1.100",
            Endpoint.STATUS,
            HTTPMethod.GET,
            _json_response("status.json"),
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_CONNECT_STATUS,
            HTTPMethod.GET,
            _json_response("spa_connect_status.json"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()
            # pylint: disable=protected-access
            assert client._identity_loaded is True
            assert spa.info.hostname == "ConnectedSpa_112233"

            # Routine update
            spa_updated = await client.update()
            assert spa_updated.info.hostname == "ConnectedSpa_112233"

    async def test_update_refreshes_connection_status(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that routine updates refresh connection_status dynamically."""
        _add_update_mocks(
            aresponses, connect_payload=json.dumps({"spaConnectStatus": "false"})
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.STATUS,
            HTTPMethod.GET,
            _json_response("status.json"),
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_CONNECT_STATUS,
            HTTPMethod.GET,
            _json_response("spa_connect_status.json"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()
            assert spa.connection_status.spa_connected is False

            # Routine update receives reconnect
            spa_updated = await client.update()
            assert spa_updated.connection_status.spa_connected is True

    async def test_update_force_refresh_identity(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that refresh_identity=True forces re-fetching identity."""
        _add_update_mocks(aresponses)
        _add_update_mocks(aresponses)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            spa = await client.update(refresh_identity=True)

        assert spa.info.hostname == "ConnectedSpa_112233"

    async def test_update_with_spamodel_response(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test update including spamodel endpoint."""
        _add_update_mocks(aresponses)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()

        assert spa.info.brand_id == "0"
        assert spa.info.volume == 335

    async def test_update_identity_explicit(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test explicit update_identity() method."""
        _add_update_mocks(aresponses)
        aresponses.add(
            "192.168.1.100",
            Endpoint.STARTUP,
            HTTPMethod.GET,
            _json_response("startup.json"),
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_MODEL,
            HTTPMethod.GET,
            _json_response("spamodel.json"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            info = await client.update_identity()

        assert info.hostname == "ConnectedSpa_112233"
        assert info.brand_id == "0"
        assert info.volume == 335

    async def test_update_identity_both_fail_gracefully(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test update_identity() when both /startup and /spamodel fail."""
        _add_update_mocks(aresponses)
        aresponses.add(
            "192.168.1.100",
            Endpoint.STARTUP,
            HTTPMethod.GET,
            Response(status=500, text="error"),
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_MODEL,
            HTTPMethod.GET,
            Response(status=500, text="error"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            info = await client.update_identity()

        # Identity from initial cold sync should be preserved
        assert info.hostname == "ConnectedSpa_112233"

    async def test_update_identity_without_update_raises(self) -> None:
        """Test that update_identity() before update() raises HotSpringError."""
        async with HotSpring(host="192.168.1.100") as client:
            with pytest.raises(HotSpringError, match="Call update"):
                await client.update_identity()

    async def test_update_startup_failure_non_critical(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that /startup failure doesn't break update."""
        _add_update_mocks(aresponses, startup_status=500)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()

        assert spa is not None
        assert spa.heater.is_on is True

    async def test_update_spamodel_failure_non_critical(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that /spamodel failure doesn't break update."""
        _add_update_mocks(aresponses, spamodel_status=500)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()

        assert spa is not None
        assert spa.heater.is_on is True

    @pytest.mark.parametrize(
        ("startup_fixture", "hostname", "root_topic"),
        [
            pytest.param(
                "startup_sna.json",
                "ConnectedSpa_445566",
                "mySpaAABBCC112233",
                id="hna_mac_higher",
            ),
            pytest.param(
                "startup_sna_mac_higher.json",
                "ConnectedSpa_445566",
                "mySpaAABBCC445566",
                id="sna_mac_higher",
            ),
        ],
    )
    async def test_update_sna_raises_sna_detected_error(
        self,
        aresponses: ResponsesMockServer,
        startup_fixture: str,
        hostname: str,
        root_topic: str,
    ) -> None:
        """Test that update() raises on SNA regardless of which MAC is higher."""
        _add_update_mocks(
            aresponses,
            status_fixture="status_sna.json",
            startup_fixture=startup_fixture,
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with pytest.raises(
                HotSpringSNADetectedError,
                match=r"Connected to Spa Network Adapter \(SNA\)",
            ) as exc_info:
                await client.update()

        assert hostname in str(exc_info.value)
        assert root_topic in str(exc_info.value)
        assert isinstance(exc_info.value, HotSpringInvalidDeviceError)

    async def test_update_hna_when_sna_mac_higher(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that update() accepts an HNA whose MAC is not in rootTopic."""
        _add_update_mocks(aresponses, startup_fixture="startup_hna_sna_mac_higher.json")
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()

        assert spa.info.device_type is DeviceType.HNA
        assert spa.is_hna is True

    async def test_update_hna_when_link_dropped(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test update() accepts HNA with cached control box when link is down."""
        _add_update_mocks(
            aresponses,
            status_fixture="status.json",
            startup_fixture="startup_sna.json",
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()

        assert spa.is_hna is True
        assert spa.device_type is DeviceType.HNA

    async def test_update_sna_allowed_when_validate_device_false(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that update() allows SNA when validate_device is False."""
        _add_update_mocks(
            aresponses,
            status_fixture="status_sna.json",
            startup_fixture="startup_sna.json",
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(
                host="192.168.1.100", session=session, validate_device=False
            )
            spa = await client.update()

        assert spa.info.hostname == "ConnectedSpa_445566"
        assert spa.info.device_type is DeviceType.SNA
        assert spa.is_hna is False

    @pytest.mark.parametrize(
        ("startup_fixture", "expected_type"),
        [
            pytest.param("startup.json", DeviceType.HNA, id="hna"),
            pytest.param(
                "startup_hna_sna_mac_higher.json",
                DeviceType.HNA,
                id="hna_sna_mac_higher",
            ),
            pytest.param("startup_sna.json", DeviceType.SNA, id="sna"),
            pytest.param(
                "startup_sna_mac_higher.json",
                DeviceType.SNA,
                id="sna_mac_higher",
            ),
        ],
    )
    async def test_get_device_info(
        self,
        aresponses: ResponsesMockServer,
        startup_fixture: str,
        expected_type: DeviceType,
    ) -> None:
        """Test get_device_info() parses /startup into a SpaInfo."""
        aresponses.add(
            "192.168.1.100",
            Endpoint.STARTUP,
            HTTPMethod.GET,
            _json_response(startup_fixture),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            info = await client.get_device_info()

        assert info.device_type is expected_type

    async def test_update_identity_raises_sna_detected_error(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that update_identity() raises HotSpringSNADetectedError on SNA."""
        _add_update_mocks(
            aresponses,
            status_fixture="status_sna.json",
            startup_fixture="startup_sna.json",
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.STARTUP,
            HTTPMethod.GET,
            _json_response("startup_sna.json"),
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_MODEL,
            HTTPMethod.GET,
            _json_response("spamodel.json"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(
                host="192.168.1.100", session=session, validate_device=False
            )
            await client.update()
            client.validate_device = True
            with pytest.raises(HotSpringSNADetectedError):
                await client.update_identity()

    async def test_cold_sync_status_failure_propagates(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that /status failure in cold sync propagates as HotSpringError."""
        for _ in range(3):
            aresponses.add(
                "192.168.1.100",
                Endpoint.STATUS,
                HTTPMethod.GET,
                Response(status=500, text="error"),
            )
            aresponses.add(
                "192.168.1.100",
                Endpoint.STARTUP,
                HTTPMethod.GET,
                _json_response("startup.json"),
            )
            aresponses.add(
                "192.168.1.100",
                Endpoint.SPA_CONNECT_STATUS,
                HTTPMethod.GET,
                _json_response("spa_connect_status.json"),
            )
            aresponses.add(
                "192.168.1.100",
                Endpoint.SPA_MODEL,
                HTTPMethod.GET,
                _json_response("spamodel.json"),
            )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with pytest.raises(HotSpringError):
                await client.update()


class TestUpdateWaterCare:
    """Tests for the update_water_care() method."""

    async def test_update_water_care(
        self, aresponses: ResponsesMockServer, snapshot: SnapshotAssertion
    ) -> None:
        """Test successful water care update."""
        _add_update_mocks(aresponses)
        aresponses.add(
            "192.168.1.100",
            Endpoint.FRESHWATER_IQ,
            HTTPMethod.GET,
            _json_response("fwiq_data.json"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            fwiq = await client.update_water_care()

        assert fwiq == snapshot

    async def test_update_water_care_without_update(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test water care update without initial update raises error."""
        aresponses.add(
            "192.168.1.100",
            Endpoint.FRESHWATER_IQ,
            HTTPMethod.GET,
            _json_response("fwiq_data.json"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with pytest.raises(HotSpringError, match="Call update"):
                await client.update_water_care()


class TestUpdateDiagnostics:
    """Tests for update_diagnostics() and opportunistic /addDebugData polling."""

    async def test_update_diagnostics(
        self, aresponses: ResponsesMockServer, snapshot: SnapshotAssertion
    ) -> None:
        """Test successful diagnostics update."""
        _add_update_mocks(aresponses)
        aresponses.add(
            "192.168.1.100",
            Endpoint.DEBUG_DATA,
            HTTPMethod.GET,
            _json_response("debug_data.json"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            diag = await client.update_diagnostics()

        assert diag == snapshot

    @pytest.mark.parametrize(
        ("heater_current", "connect_payload", "expected_supported"),
        [
            pytest.param(0, None, False, id="power_unsupported"),
            pytest.param(
                19200, '{"spaConnectStatus": "false"}', True, id="spa_disconnected"
            ),
        ],
    )
    async def test_update_skips_debug_data_when_not_needed(
        self,
        aresponses: ResponsesMockServer,
        heater_current: int,
        connect_payload: str | None,
        expected_supported: bool,
    ) -> None:
        """Test update() skips /addDebugData when disconnected or unsupported."""
        status = json.loads(_load("status.json"))
        status["test_data"]["status"]["heaterCurrent"] = heater_current

        _add_update_mocks(
            aresponses,
            status_payload=status,
            connect_payload=connect_payload,
        )

        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()

        assert spa.power.supported is expected_supported
        assert spa.power.total_power is None
        assert Endpoint.DEBUG_DATA not in [
            entry.request.path for entry in aresponses.history
        ]

    @pytest.mark.parametrize(
        "debug_response",
        [
            pytest.param(Response(status=500, text="error"), id="http_500"),
            pytest.param(
                _raw_json({"debugData": {"status": {"L1_N_Volts": "n/a"}}}),
                id="malformed_payload",
            ),
        ],
    )
    async def test_update_debug_data_failure_is_non_critical(
        self, aresponses: ResponsesMockServer, debug_response: Response
    ) -> None:
        """Test /addDebugData HTTP or parse errors do not fail update()."""
        _add_update_mocks(aresponses, debug_response=debug_response)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()

        assert spa.power.supported is True
        assert spa.power.small_loads_power == 75
        assert spa.power.heater_power is None

    @pytest.mark.parametrize(
        ("heater_state", "jet1_speed", "expected_debug_calls", "expected_values"),
        [
            pytest.param("off", "off", 1, (0, 0), id="idle_skips_after_baseline"),
            pytest.param("on", "off", 2, (3584, 0), id="heater_on"),
            pytest.param("off", "highSpeed", 2, (0, 15), id="jet1_high_heater_off"),
        ],
    )
    async def test_routine_poll_debug_data_behavior(
        self,
        aresponses: ResponsesMockServer,
        heater_state: str,
        jet1_speed: str,
        expected_debug_calls: int,
        expected_values: tuple[int, int],
    ) -> None:
        """Test routine poll skips /addDebugData while idle and fetches when active."""
        idle_status = json.loads(_load("status.json"))
        idle_status["heater"]["status"]["heater"] = "off"
        idle_status["JET"]["JET1"]["status"]["speed"] = "off"

        next_status = json.loads(_load("status.json"))
        next_status["heater"]["status"]["heater"] = heater_state
        next_status["JET"]["JET1"]["status"]["speed"] = jet1_speed

        _add_update_mocks(aresponses, status_payload=idle_status)
        aresponses.add(
            "192.168.1.100", Endpoint.STATUS, HTTPMethod.GET, _raw_json(next_status)
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_CONNECT_STATUS,
            HTTPMethod.GET,
            _json_response("spa_connect_status.json"),
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.DEBUG_DATA,
            HTTPMethod.GET,
            _json_response("debug_data.json"),
        )

        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            spa = await client.update()

        assert (
            spa.power.heater_power,
            spa.power.jet1_jet2_blower_current,
        ) == expected_values
        assert [entry.request.path for entry in aresponses.history].count(
            Endpoint.DEBUG_DATA
        ) == expected_debug_calls

    async def test_debug_data_waits_remaining_delay_after_status(
        self,
        aresponses: ResponsesMockServer,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test /addDebugData waits for the remaining post-/status window."""
        events: list[tuple[str, float | str]] = []
        now = 100.0

        async def connect_handler(_: web.Request) -> Response:
            nonlocal now
            now += 0.4
            return _json_response("spa_connect_status.json")

        async def debug_handler(_: web.Request) -> Response:
            events.append(("request", Endpoint.DEBUG_DATA))
            return _json_response("debug_data.json")

        async def fake_sleep(delay: float) -> None:
            events.append(("sleep", delay))

        _add_update_mocks(aresponses)
        aresponses.add(
            "192.168.1.100",
            Endpoint.STATUS,
            HTTPMethod.GET,
            _json_response("status.json"),
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_CONNECT_STATUS,
            HTTPMethod.GET,
            connect_handler,
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.DEBUG_DATA,
            HTTPMethod.GET,
            debug_handler,
        )

        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()

            monkeypatch.setattr(hotspring_module, "_DEBUG_DATA_POST_STATUS_DELAY", 2.0)
            monkeypatch.setattr(time, "monotonic", lambda: now)
            monkeypatch.setattr(asyncio, "sleep", fake_sleep)
            await client.update()

        assert events == [
            ("sleep", pytest.approx(1.6)),
            ("request", Endpoint.DEBUG_DATA),
        ]

    async def test_debug_data_skips_wait_when_delay_already_elapsed(
        self,
        aresponses: ResponsesMockServer,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test /addDebugData does not sleep when earlier requests used the window."""
        sleeps: list[float] = []
        now = 100.0

        async def model_handler(_: web.Request) -> Response:
            nonlocal now
            now += 2.5
            return _json_response("spamodel.json")

        async def fake_sleep(delay: float) -> None:
            sleeps.append(delay)

        host = "192.168.1.100"
        aresponses.add(
            host, Endpoint.STATUS, HTTPMethod.GET, _json_response("status.json")
        )
        aresponses.add(
            host, Endpoint.STARTUP, HTTPMethod.GET, _json_response("startup.json")
        )
        aresponses.add(
            host,
            Endpoint.SPA_CONNECT_STATUS,
            HTTPMethod.GET,
            _json_response("spa_connect_status.json"),
        )
        aresponses.add(host, Endpoint.SPA_MODEL, HTTPMethod.GET, model_handler)
        aresponses.add(
            host, Endpoint.DEBUG_DATA, HTTPMethod.GET, _json_response("debug_data.json")
        )

        monkeypatch.setattr(hotspring_module, "_DEBUG_DATA_POST_STATUS_DELAY", 2.0)
        monkeypatch.setattr(time, "monotonic", lambda: now)
        monkeypatch.setattr(asyncio, "sleep", fake_sleep)

        async with aiohttp.ClientSession() as session:
            client = HotSpring(host=host, session=session)
            await client.update()

        assert not sleeps
        assert Endpoint.DEBUG_DATA in [
            entry.request.path for entry in aresponses.history
        ]

    async def test_update_does_not_wait_when_debug_data_skipped(
        self,
        aresponses: ResponsesMockServer,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test update() skips the delay when /addDebugData is not needed."""
        sleeps: list[float] = []

        async def fake_sleep(delay: float) -> None:
            sleeps.append(delay)

        status = json.loads(_load("status.json"))
        status["test_data"]["status"]["heaterCurrent"] = 0
        _add_update_mocks(aresponses, status_payload=status)

        monkeypatch.setattr(hotspring_module, "_DEBUG_DATA_POST_STATUS_DELAY", 2.0)
        monkeypatch.setattr(asyncio, "sleep", fake_sleep)

        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()

        assert not sleeps
        assert Endpoint.DEBUG_DATA not in [
            entry.request.path for entry in aresponses.history
        ]


class TestMalformedResponse:
    """Tests for well-formed JSON whose fields fail to parse."""

    @pytest.mark.parametrize(
        ("payload", "cause_type"),
        [
            pytest.param(
                {"heater": {"status": {"heaterHours": ""}}},
                ValueError,
                id="empty_string_number",
            ),
            pytest.param(
                {"test_data": {"status": {"tempOffset": None}}},
                TypeError,
                id="null_number",
            ),
            pytest.param(
                {"lights": {"zone1": {"status": {"color": []}}}},
                AttributeError,
                id="list_for_string",
            ),
        ],
    )
    async def test_malformed_status_on_first_update(
        self,
        aresponses: ResponsesMockServer,
        payload: dict[str, object],
        cause_type: type[Exception],
    ) -> None:
        """Test a malformed /status raises HotSpringError naming the endpoint."""
        host = "192.168.1.100"
        aresponses.add(host, Endpoint.STATUS, HTTPMethod.GET, _raw_json(payload))
        aresponses.add(
            host, Endpoint.STARTUP, HTTPMethod.GET, _json_response("startup.json")
        )
        aresponses.add(
            host,
            Endpoint.SPA_CONNECT_STATUS,
            HTTPMethod.GET,
            _json_response("spa_connect_status.json"),
        )
        aresponses.add(
            host, Endpoint.SPA_MODEL, HTTPMethod.GET, _json_response("spamodel.json")
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host=host, session=session)
            with pytest.raises(HotSpringError) as exc_info:
                await client.update()

        assert exc_info.type is HotSpringError
        assert str(exc_info.value).startswith("Unexpected data from /status: ")
        assert isinstance(exc_info.value.__cause__, cause_type)

    async def test_malformed_status_on_poll(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test a malformed /status on a routine poll raises HotSpringError."""
        _add_update_mocks(aresponses)
        aresponses.add(
            "192.168.1.100",
            Endpoint.STATUS,
            HTTPMethod.GET,
            _raw_json({"JET": {"JET1": {"status": {"jet_1_ON_sec": ""}}}}),
        )
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_CONNECT_STATUS,
            HTTPMethod.GET,
            _json_response("spa_connect_status.json"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            with pytest.raises(HotSpringError) as exc_info:
                await client.update()

        assert str(exc_info.value) == (
            "Unexpected data from /status: "
            "ValueError(\"invalid literal for int() with base 10: ''\")"
        )
        assert isinstance(exc_info.value.__cause__, ValueError)

    @pytest.mark.parametrize(
        ("uri", "payload", "method"),
        [
            pytest.param(
                Endpoint.FRESHWATER_IQ,
                {"waterCare": {"status": {"FWIQstatus": {"pH": "n/a"}}}},
                "update_water_care",
                id="water_care",
            ),
            pytest.param(
                Endpoint.DEBUG_DATA,
                {"debugData": {"status": {"L1_N_Volts": "n/a"}}},
                "update_diagnostics",
                id="diagnostics",
            ),
        ],
    )
    async def test_malformed_secondary_endpoint(
        self,
        aresponses: ResponsesMockServer,
        uri: str,
        payload: dict[str, object],
        method: str,
    ) -> None:
        """Test a malformed secondary endpoint raises HotSpringError naming it."""
        _add_update_mocks(aresponses)
        aresponses.add("192.168.1.100", uri, HTTPMethod.GET, _raw_json(payload))
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            with pytest.raises(HotSpringError) as exc_info:
                await getattr(client, method)()

        assert str(exc_info.value).startswith(f"Unexpected data from {uri}: ")
        assert isinstance(exc_info.value.__cause__, ValueError)

    async def test_malformed_device_info(self, aresponses: ResponsesMockServer) -> None:
        """Test a malformed /startup raises HotSpringError naming the endpoint."""
        aresponses.add(
            "192.168.1.100",
            Endpoint.STARTUP,
            HTTPMethod.GET,
            _raw_json({"SPAModelData": {"status": {"volume": "n/a"}}}),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with pytest.raises(HotSpringError) as exc_info:
                await client.get_device_info()

        assert str(exc_info.value).startswith("Unexpected data from /startup: ")
        assert isinstance(exc_info.value.__cause__, ValueError)

    async def test_malformed_command_echo(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test a malformed command echo is a command error naming the endpoint."""
        _add_update_mocks(aresponses)
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_MANAGER,
            HTTPMethod.POST,
            _raw_json({"heater": {"status": {"heaterHours": ""}}}),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            with pytest.raises(HotSpringCommandError) as exc_info:
                await client.set_temperature(102)

        parse_error = exc_info.value.__cause__
        assert isinstance(parse_error, HotSpringError)
        assert str(parse_error).startswith("Unexpected data from /spaManager: ")
        assert isinstance(parse_error.__cause__, ValueError)


class TestCommands:  # pylint: disable=too-many-public-methods
    """Tests for control command methods."""

    async def test_set_temperature(self, aresponses: ResponsesMockServer) -> None:
        """Test setting temperature."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"heater": {"control": {"temperatureABS": "102"}}}
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_temperature(102)

    async def test_set_temperature_float(self, aresponses: ResponsesMockServer) -> None:
        """Test setting temperature with float."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"heater": {"control": {"temperatureABS": "38.5"}}}
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_temperature(38.5)

    async def test_set_jet(self, aresponses: ResponsesMockServer) -> None:
        """Test setting jet speed."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"JET": {"JET1": {"control": "highSpeed"}}}
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_jet(1, "highSpeed")

    async def test_set_jet_enum(self, aresponses: ResponsesMockServer) -> None:
        """Test setting jet speed using JetSpeed enum."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"JET": {"JET2": {"control": "lowSpeed"}}}
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_jet(2, JetSpeed.LOW_SPEED)

    async def test_set_light_color(self, aresponses: ResponsesMockServer) -> None:
        """Test setting light color."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {
                "lights": {
                    "control": {
                        "Zone1": {
                            "control": {
                                "color": "BLUE",
                            }
                        }
                    }
                }
            }
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_light_color(1, "Blue")

    async def test_set_light_color_enum(self, aresponses: ResponsesMockServer) -> None:
        """Test setting light color using LightColor enum."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {
                "lights": {
                    "control": {
                        "Zone2": {
                            "control": {
                                "color": "RED",
                            }
                        }
                    }
                }
            }
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_light_color(2, LightColor.RED)

    async def test_turn_off_light(self, aresponses: ResponsesMockServer) -> None:
        """Test turning off a light zone."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {
                "lights": {"control": {"Zone1": {"control": {"Intensity": "off"}}}}
            }
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.turn_off_light(1)

    async def test_set_light_brightness(self, aresponses: ResponsesMockServer) -> None:
        """Test setting light brightness level (0-5)."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {
                "lights": {
                    "control": {
                        "Zone1": {
                            "control": {
                                "IntensityAbs": 3,
                            }
                        }
                    }
                }
            }
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_light_brightness(1, 3)

    async def test_set_light_brightness_invalid(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test setting invalid light brightness levels raises ValueError."""
        _add_update_mocks(aresponses)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            match_msg = "Brightness must be between 0 and 5"
            with pytest.raises(ValueError, match=match_msg):
                await client.set_light_brightness(1, -1)
            with pytest.raises(ValueError, match=match_msg):
                await client.set_light_brightness(1, 6)

    async def test_set_light_wheel(self, aresponses: ResponsesMockServer) -> None:
        """Test setting light wheel mode."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {
                "lights": {
                    "control": {
                        "Zone1": {
                            "control": {
                                "lightWheel": "on",
                            }
                        }
                    }
                }
            }
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_light_wheel(1, LightWheelMode.ON)

    async def test_set_light_rgb(self, aresponses: ResponsesMockServer) -> None:
        """Test setting exact RGB light color."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {
                "lights": {
                    "control": {
                        "Zone1": {
                            "control": {
                                "rgbFactor": {
                                    "red": "255",
                                    "green": "0",
                                    "blue": "128",
                                }
                            }
                        }
                    }
                }
            }
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_light_rgb(1, 255, 0, 128)

    async def test_set_light_rgb_invalid(self, aresponses: ResponsesMockServer) -> None:
        """Test setting invalid RGB components raises ValueError."""
        _add_update_mocks(aresponses)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            err_msg = "RGB values must be between 0 and 255"
            with pytest.raises(ValueError, match=err_msg):
                await client.set_light_rgb(1, 256, 0, 0)
            with pytest.raises(ValueError, match=err_msg):
                await client.set_light_rgb(1, 0, -1, 0)
            with pytest.raises(ValueError, match=err_msg):
                await client.set_light_rgb(1, 0, 0, 300)

    async def test_set_heating_mode(self, aresponses: ResponsesMockServer) -> None:
        """Test setting heating mode."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"heater": {"control": {"heatingMode": "heatWithBoost"}}}
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_heating_mode("heatWithBoost")

    async def test_set_heating_mode_enum(self, aresponses: ResponsesMockServer) -> None:
        """Test setting heating mode using HeatingMode enum."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"heater": {"control": {"heatingMode": "heatWithBoost"}}}
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_heating_mode(HeatingMode.HEAT_WITH_BOOST)

    async def test_set_clean_cycle(self, aresponses: ResponsesMockServer) -> None:
        """Test setting clean cycle."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"cleanCycle": {"control": {"cleanCycle": "on"}}}
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_clean_cycle(enabled=True)

    async def test_set_blower(self, aresponses: ResponsesMockServer) -> None:
        """Test setting blower."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"blower": {"control": "on"}}
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_blower(on=True)

    async def test_set_spa_lock(self, aresponses: ResponsesMockServer) -> None:
        """Test locking and unlocking spa controls."""
        _add_update_mocks(aresponses)

        async def handler_on(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"spaLock": {"control": "on"}}
            return Response(
                status=200,
                text=json.dumps({"spaLock": {"status": {"spaLock": "on"}}}),
            )

        async def handler_off(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"spaLock": {"control": "off"}}
            return Response(
                status=200,
                text=json.dumps({"spaLock": {"status": {"spaLock": "off"}}}),
            )

        aresponses.add(
            "192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler_on
        )
        aresponses.add(
            "192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler_off
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            assert client.spa is not None
            await client.set_spa_lock(locked=True)
            assert client.spa.spa_lock.is_locked is True
            await client.set_spa_lock(locked=False)
            assert client.spa.spa_lock.is_locked is False

    async def test_set_temperature_lock(self, aresponses: ResponsesMockServer) -> None:
        """Test setting temperature lock and its alias set_heater_lock."""
        _add_update_mocks(aresponses)

        async def handler_on(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"heater": {"control": {"temperatureLock": "on"}}}
            return Response(
                status=200,
                text=json.dumps({"heater": {"status": {"heaterLock": "on"}}}),
            )

        async def handler_off(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"heater": {"control": {"temperatureLock": "off"}}}
            return Response(
                status=200,
                text=json.dumps({"heater": {"status": {"heaterLock": "off"}}}),
            )

        aresponses.add(
            "192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler_on
        )
        aresponses.add(
            "192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler_off
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            assert client.spa is not None
            await client.set_temperature_lock(locked=True)
            assert client.spa.heater.heater_lock is True
            await client.set_heater_lock(locked=False)
            assert client.spa.heater.heater_lock is False

    async def test_set_vanishing_act(self, aresponses: ResponsesMockServer) -> None:
        """Test setting vanishing act."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"cleanCycle": {"control": {"vanishingAct": "on"}}}
            return Response(
                status=200,
                text=json.dumps({"cleanCycle": {"status": {"vanishingAct": "on"}}}),
            )

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            assert client.spa is not None
            await client.set_vanishing_act(enabled=True)
            assert client.spa.clean_cycle.vanishing_act is True

    async def test_set_water_care_boost(self, aresponses: ResponsesMockServer) -> None:
        """Test triggering/toggling water care boost."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"waterCare": {"control": {"boost": "toggle"}}}
            return Response(
                status=200,
                text=json.dumps({"waterCare": {"status": {"boost": "active"}}}),
            )

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            assert client.spa is not None
            await client.toggle_water_care_boost()
            assert client.spa.water_care.boost_active is True
            await client.set_water_care_boost()
            assert client.spa.water_care.boost_active is True

    async def test_set_water_care_level(self, aresponses: ResponsesMockServer) -> None:
        """Test setting water care cartridge output level."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {"waterCare": {"control": {"level": "7"}}}
            return Response(
                status=200,
                text=json.dumps({"waterCare": {"status": {"level": 7}}}),
            )

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            assert client.spa is not None
            await client.set_water_care_level(7)
            assert client.spa.water_care.level == 7

            with pytest.raises(ValueError, match="between 0 and 10"):
                await client.set_water_care_level(-1)
            with pytest.raises(ValueError, match="between 0 and 10"):
                await client.set_water_care_level(11)

    async def test_set_salt_system_power(self, aresponses: ResponsesMockServer) -> None:
        """Test setting salt system power configuration."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {
                "waterCare": {
                    "config": {
                        "saltSystemPowerA": "enable",
                        "saltSystemPowerB": "disable",
                    }
                }
            }
            return Response(
                status=200,
                text=json.dumps(
                    {
                        "waterCare": {
                            "config": {
                                "saltSystemPowerA": "enable",
                                "saltSystemPowerB": "disable",
                            }
                        }
                    }
                ),
            )

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            assert client.spa is not None
            await client.set_salt_system_power(power_a=True, power_b=False)
            assert client.spa.water_care.power_a is True
            assert client.spa.water_care.power_b is False
            assert client.spa.water_care.system_enabled is True

            with pytest.raises(ValueError, match="At least one of power_a or power_b"):
                await client.set_salt_system_power()

    async def test_set_logo_light(self, aresponses: ResponsesMockServer) -> None:
        """Test setting logo light brightness with enums and strings."""
        _add_update_mocks(aresponses)

        calls = []

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            calls.append(data)
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)

        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            await client.set_logo_light(BrightnessLevel.LEVEL_1)
            await client.set_logo_light(BrightnessLevel.LEVEL_2)
            await client.set_logo_light(BrightnessLevel.LEVEL_3)
            await client.set_logo_light(BrightnessLevel.AUTO)
            await client.set_logo_light("auto")
            await client.set_logo_light(2)

        assert calls == [
            {"logoLight": {"control": "1"}},
            {"logoLight": {"control": "2"}},
            {"logoLight": {"control": "3"}},
            {"logoLight": {"control": "auto"}},
            {"logoLight": {"control": "auto"}},
            {"logoLight": {"control": "2"}},
        ]

    async def test_set_logo_light_invalid(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test setting invalid logo light brightness raises ValueError."""
        _add_update_mocks(aresponses)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            with pytest.raises(ValueError, match="Invalid logo light"):
                await client.set_logo_light("invalid_level")
            with pytest.raises(ValueError, match="Invalid logo light"):
                await client.set_logo_light(BrightnessLevel.UNKNOWN)

    async def test_set_energy_saving_schedule(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test configuring energy saving schedule."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {
                "energySavings": {
                    "energySaving1": {
                        "control": {
                            "mode": "on",
                            "startHour": "14",
                            "startMinute": "30",
                            "duration": "4",
                        }
                    }
                }
            }
            return Response(
                status=200,
                text=json.dumps(
                    {
                        "energySavings": {
                            "energySaving1": {
                                "status": {
                                    "mode": 1,
                                    "startHour": 14,
                                    "startMinute": 30,
                                    "duration": 4,
                                }
                            }
                        }
                    }
                ),
            )

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            assert client.spa is not None
            await client.set_energy_saving_schedule(
                1, enabled=True, start_hour=14, start_minute=30, duration=4
            )
            s1 = client.spa.energy_savings[1]
            assert s1.is_enabled is True
            assert s1.start_hour == 14
            assert s1.start_minute == 30
            assert s1.duration == 4

    async def test_set_energy_saving_schedule_validation(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test energy saving schedule input validation."""
        _add_update_mocks(aresponses)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            with pytest.raises(ValueError, match="Schedule ID must be one of"):
                await client.set_energy_saving_schedule(
                    3, enabled=True, start_hour=0, start_minute=0, duration=1
                )
            with pytest.raises(ValueError, match="start_hour must be between 0 and 23"):
                await client.set_energy_saving_schedule(
                    1, enabled=True, start_hour=24, start_minute=0, duration=1
                )
            msg_minute = "start_minute must be between 0 and 59"
            with pytest.raises(ValueError, match=msg_minute):
                await client.set_energy_saving_schedule(
                    1, enabled=True, start_hour=10, start_minute=60, duration=1
                )
            with pytest.raises(ValueError, match="duration must be between 1 and 24"):
                await client.set_energy_saving_schedule(
                    1, enabled=True, start_hour=10, start_minute=0, duration=0
                )

    async def test_set_clean_cycle_schedule(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test configuring clean cycle recurring schedule."""
        _add_update_mocks(aresponses)

        async def handler(request: aiohttp.web.Request) -> Response:
            data = await request.json()
            assert data == {
                "cleanCycleTimer": {
                    "cleanTimer": "enable",
                    "startHour": 18,
                    "startMinute": 45,
                }
            }
            return Response(
                status=200,
                text=json.dumps(
                    {
                        "cleanCycleTimer": {
                            "cleanTimer": "enable",
                            "startHour": 18,
                            "startMinute": 45,
                        }
                    }
                ),
            )

        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            assert client.spa is not None
            await client.set_clean_cycle_schedule(
                enabled=True, start_hour=18, start_minute=45
            )
            assert client.spa.clean_cycle.clean_timer_enabled is True
            assert client.spa.clean_cycle.start_hour == 18
            assert client.spa.clean_cycle.start_minute == 45

    async def test_set_clean_cycle_schedule_validation(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test clean cycle schedule input validation."""
        _add_update_mocks(aresponses)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            with pytest.raises(ValueError, match="start_hour must be between 0 and 23"):
                await client.set_clean_cycle_schedule(
                    enabled=True, start_hour=24, start_minute=0
                )
            msg_minute = "start_minute must be between 0 and 59"
            with pytest.raises(ValueError, match=msg_minute):
                await client.set_clean_cycle_schedule(
                    enabled=True, start_hour=10, start_minute=60
                )

    async def test_command_response_reactively_updates_state(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test POST /spaManager response immediately updates spa state in memory."""
        _add_update_mocks(aresponses)

        # Light command response with real hardware state
        async def light_handler(_request: aiohttp.web.Request) -> Response:
            resp = {
                "lights": {
                    "zone1": {
                        "status": {
                            "lightWheel": "off",
                            "loopSpeed": 0,
                            "Intensity": 4,
                            "color": "custom",
                            "RGBstate": "active",
                            "cRed": 0,
                            "cGreen": 255,
                            "cBlue": 255,
                        }
                    }
                }
            }
            return Response(status=200, text=json.dumps(resp))

        # Jet command response with real hardware state
        async def jet_handler(_request: aiohttp.web.Request) -> Response:
            resp = {
                "JET": {
                    "JET1": {
                        "status": {
                            "speed": "off",
                        }
                    }
                }
            }
            return Response(status=200, text=json.dumps(resp))

        aresponses.add(
            "192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, light_handler
        )
        aresponses.add(
            "192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, jet_handler
        )

        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            assert client.spa is not None

            # Initial state
            assert client.spa.light_zones[1].intensity == 5
            assert client.spa.light_zones[1].color == LightColor.BLUE
            assert client.spa.jets[1].speed == JetSpeed.HIGH_SPEED

            # Execute light command -> immediately updates zone 1 in memory
            await client.set_light_rgb(1, 0, 255, 255)
            assert client.spa.light_zones[1].intensity == 4
            assert client.spa.light_zones[1].color == LightColor.CUSTOM
            assert client.spa.light_zones[1].c_red == 0
            assert client.spa.light_zones[1].c_green == 255
            assert client.spa.light_zones[1].c_blue == 255
            assert client.spa.light_zones[1].rgb_state == "active"
            # Other zones untouched
            assert client.spa.light_zones[2].zone_id == 2

            # Execute jet command -> immediately updates jet 1 in memory to off
            await client.set_jet(1, "off")
            assert client.spa.jets[1].speed == JetSpeed.OFF
            assert client.spa.jets[2].jet_id == 2

    async def test_command_sna_not_connected(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test command fails when SNA is not connected."""
        disconnected = json.dumps({"spaConnectStatus": "false"})
        _add_update_mocks(aresponses, connect_payload=disconnected)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            with pytest.raises(HotSpringNotReadyError, match="SNA bridge"):
                await client.set_temperature(102)

    async def test_command_server_error(self, aresponses: ResponsesMockServer) -> None:
        """Test command failure wraps in HotSpringCommandError and preserves state."""
        _add_update_mocks(aresponses)
        aresponses.add(
            "192.168.1.100",
            Endpoint.SPA_MANAGER,
            HTTPMethod.POST,
            Response(status=500, text="error"),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            assert client.spa is not None
            initial_temp = client.spa.heater.set_temperature
            with pytest.raises(HotSpringCommandError, match="Command failed"):
                await client.set_temperature(102)
            assert client.spa.heater.set_temperature == initial_temp

    @pytest.mark.parametrize(
        ("response", "expected_cause"),
        [
            pytest.param(
                Response(status=500, text="error"),
                "(500, {'message': 'error'})",
                id="http_error",
            ),
            pytest.param(
                Response(status=200, text="not json"),
                "Invalid JSON response from /spaManager: not json",
                id="invalid_json",
            ),
        ],
    )
    async def test_command_error_message_includes_cause(
        self,
        aresponses: ResponsesMockServer,
        response: Response,
        expected_cause: str,
    ) -> None:
        """Test a rejected command names the underlying error and chains it."""
        aresponses.add("192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, response)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with pytest.raises(HotSpringCommandError) as exc_info:
                await client.set_temperature(102)

        assert str(exc_info.value) == (
            "Command failed: {'heater': {'control': {'temperatureABS': '102'}}}: "
            f"{expected_cause}"
        )
        assert isinstance(exc_info.value.__cause__, HotSpringError)
        assert not isinstance(exc_info.value, HotSpringConnectionError)

    async def test_command_timeout_propagates(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test a command timeout surfaces as a timeout, not a command error."""
        aresponses.add(
            "192.168.1.100", Endpoint.SPA_MANAGER, HTTPMethod.POST, _timeout_handler
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(
                host="192.168.1.100", session=session, request_timeout=0.1
            )
            with pytest.raises(HotSpringConnectionTimeoutError) as exc_info:
                await client.set_temperature(102)

        assert not isinstance(exc_info.value, HotSpringCommandError)

    async def test_command_connection_error_propagates(self) -> None:
        """Test an unreachable HNA surfaces as a connection error."""
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with (
                patch.object(
                    session,
                    "request",
                    side_effect=aiohttp.ClientConnectionError("Connection refused"),
                ),
                pytest.raises(HotSpringConnectionError) as exc_info,
            ):
                await client.set_temperature(102)

        assert exc_info.type is HotSpringConnectionError
        assert isinstance(exc_info.value.__cause__, aiohttp.ClientConnectionError)

    async def test_command_sna_not_connected_is_not_wrapped(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test the SNA readiness check still raises only HotSpringNotReadyError."""
        disconnected = json.dumps({"spaConnectStatus": "false"})
        _add_update_mocks(aresponses, connect_payload=disconnected)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()
            with pytest.raises(HotSpringNotReadyError) as exc_info:
                await client.set_temperature(102)

        assert exc_info.type is HotSpringNotReadyError
        assert exc_info.value.__cause__ is None


class TestConnection:
    """Tests for connection handling."""

    async def test_connection_error_no_retries(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that with default request_retries=0, failure is immediate."""
        # Fails on the very first attempt without retrying
        aresponses.add(
            "192.168.1.100", Endpoint.STATUS, HTTPMethod.GET, _timeout_handler
        )

        async with aiohttp.ClientSession() as session:
            client = HotSpring(
                host="192.168.1.100", session=session, request_timeout=0.1
            )
            assert client.request_retries == 0
            with pytest.raises(HotSpringConnectionError):
                await client.update()

    async def test_connection_error_with_retries(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test connection error retries when request_retries is configured."""
        # Backoff retries request_retries + 1 = 3 times
        aresponses.add(
            "192.168.1.100", Endpoint.STATUS, HTTPMethod.GET, _timeout_handler
        )
        aresponses.add(
            "192.168.1.100", Endpoint.STATUS, HTTPMethod.GET, _timeout_handler
        )
        aresponses.add(
            "192.168.1.100", Endpoint.STATUS, HTTPMethod.GET, _timeout_handler
        )

        async with aiohttp.ClientSession() as session:
            client = HotSpring(
                host="192.168.1.100",
                session=session,
                request_timeout=0.1,
                request_retries=2,
            )
            with pytest.raises(HotSpringConnectionError):
                await client.update()

    @pytest.mark.parametrize(
        "status",
        [
            pytest.param(200, id="success"),
            pytest.param(500, id="server_error"),
        ],
    )
    async def test_stalled_body_times_out(
        self, aresponses: ResponsesMockServer, status: int
    ) -> None:
        """Test a body stalled after the headers is bounded by request_timeout."""

        async def handler(request: web.Request) -> web.StreamResponse:
            response = web.StreamResponse(status=status)
            response.content_length = len(b'{"status": "ok"}')
            await response.prepare(request)
            await response.write(b'{"status"')
            await asyncio.sleep(1)
            await response.write(b': "ok"}')
            return response

        aresponses.add("192.168.1.100", Endpoint.STATUS, HTTPMethod.GET, handler)

        async with aiohttp.ClientSession() as session:
            client = HotSpring(
                host="192.168.1.100", session=session, request_timeout=0.1
            )
            with pytest.raises(HotSpringConnectionTimeoutError):
                await client.request(Endpoint.STATUS)

    async def test_client_error_with_retries(self) -> None:
        """Test ClientError triggers retries when request_retries is configured."""
        call_count = 0

        async with aiohttp.ClientSession() as session:

            def side_effect(*_args: object, **_kwargs: object) -> None:
                nonlocal call_count
                call_count += 1
                msg = "Connection reset"
                raise aiohttp.ClientConnectionError(msg)

            with patch.object(session, "request", side_effect=side_effect):
                client = HotSpring(
                    host="192.168.1.100",
                    session=session,
                    request_retries=1,
                )
                with pytest.raises(HotSpringConnectionError):
                    await client.update()

            assert call_count == 2

    @pytest.mark.parametrize(
        ("method", "uri"),
        [
            pytest.param(HTTPMethod.GET, Endpoint.STATUS, id="poll"),
            pytest.param(HTTPMethod.POST, Endpoint.SPA_MANAGER, id="command"),
        ],
    )
    async def test_request_sends_connection_close(
        self, aresponses: ResponsesMockServer, method: HTTPMethod, uri: str
    ) -> None:
        """Test every request asks the HNA to close the socket afterwards."""
        received: list[str | None] = []

        async def handler(request: aiohttp.web.Request) -> Response:
            received.append(request.headers.get("Connection"))
            return Response(status=200, text='{"status": "ok"}')

        aresponses.add("192.168.1.100", uri, method, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.request(uri, method=method)

        assert received == ["close"]

    async def test_owned_session_uses_force_close(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test an owned session enables force_close on its connector."""
        aresponses.add(
            "192.168.1.100",
            Endpoint.STATUS,
            HTTPMethod.GET,
            _raw_json({"status": "ok"}),
        )
        async with HotSpring(host="192.168.1.100") as client:
            await client.request(Endpoint.STATUS)
            assert client.session is not None
            assert client.session.connector is not None
            assert client.session.connector.force_close is True

    @pytest.mark.parametrize(
        ("status", "body", "expectation"),
        [
            pytest.param(
                200, b'{"status": "ok"}', contextlib.nullcontext(), id="success"
            ),
            pytest.param(500, b"error", pytest.raises(HotSpringError), id="error"),
        ],
    )
    async def test_shared_session_closes_keep_alive_socket(
        self,
        aresponses: ResponsesMockServer,
        status: int,
        body: bytes,
        expectation: contextlib.AbstractContextManager[object],
    ) -> None:
        """Test a shared session closes sockets despite a keep-alive response."""

        async def handler(request: web.Request) -> web.StreamResponse:
            response = web.StreamResponse(
                status=status, headers={"Connection": "keep-alive"}
            )
            response.content_length = len(body)
            await response.prepare(request)
            await asyncio.sleep(0.01)
            await response.write(body)
            return response

        aresponses.add("192.168.1.100", Endpoint.STATUS, HTTPMethod.GET, handler)
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with expectation:
                await client.request(Endpoint.STATUS)
            assert session.connector is not None
            # pylint: disable=protected-access
            assert not session.connector._conns

    @pytest.mark.parametrize(
        ("error", "expected_cause"),
        [
            pytest.param(
                aiohttp.ServerDisconnectedError(),
                "ServerDisconnectedError: Server disconnected",
                id="server_disconnected",
            ),
            pytest.param(
                aiohttp.ClientConnectionError("Connection reset"),
                "ClientConnectionError: Connection reset",
                id="connection_reset",
            ),
            pytest.param(
                aiohttp.ClientPayloadError(),
                "ClientPayloadError",
                id="no_message",
            ),
        ],
    )
    async def test_connection_error_message_includes_cause(
        self, error: aiohttp.ClientError, expected_cause: str
    ) -> None:
        """Test the underlying aiohttp error is named in the raised message."""
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with (
                patch.object(session, "request", side_effect=error),
                pytest.raises(HotSpringConnectionError) as exc_info,
            ):
                await client.request(Endpoint.STATUS)

        assert str(exc_info.value) == (
            "Error occurred while communicating with Hot Spring HNA at "
            f"192.168.1.100: {expected_cause}"
        )

    async def test_timeout_error_message_includes_timeout(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test a timeout names the elapsed request timeout in its message."""
        aresponses.add(
            "192.168.1.100", Endpoint.STATUS, HTTPMethod.GET, _timeout_handler
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(
                host="192.168.1.100", session=session, request_timeout=0.1
            )
            with pytest.raises(HotSpringConnectionTimeoutError) as exc_info:
                await client.request(Endpoint.STATUS)

        assert str(exc_info.value) == (
            "Timeout occurred while connecting to Hot Spring HNA at "
            "192.168.1.100: no response within 0.1s"
        )

    async def test_success_is_logged_at_debug(
        self, aresponses: ResponsesMockServer, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test a completed request logs its URI, status and elapsed time."""
        aresponses.add(
            "192.168.1.100",
            Endpoint.STATUS,
            HTTPMethod.GET,
            _json_response("spa_connect_status.json"),
        )
        caplog.set_level(logging.DEBUG, logger="hotspring")
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.request(Endpoint.STATUS)

        assert re.fullmatch(r"GET /status -> 200 in \d+\.\d{2}s", caplog.messages[-1])

    async def test_timeout_attempt_is_logged_at_debug(
        self, aresponses: ResponsesMockServer, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test a timed-out attempt logs its URI and elapsed time."""
        aresponses.add(
            "192.168.1.100", Endpoint.STATUS, HTTPMethod.GET, _timeout_handler
        )
        caplog.set_level(logging.DEBUG, logger="hotspring")
        async with aiohttp.ClientSession() as session:
            client = HotSpring(
                host="192.168.1.100", session=session, request_timeout=0.1
            )
            with pytest.raises(HotSpringConnectionTimeoutError):
                await client.request(Endpoint.STATUS)

        assert re.fullmatch(
            r"GET /status attempt 1 timed out after \d+\.\d{2}s", caplog.messages[-1]
        )

    async def test_connection_error_attempt_is_logged_at_debug(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test a failed attempt logs its URI and the underlying cause."""
        caplog.set_level(logging.DEBUG, logger="hotspring")
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with (
                patch.object(
                    session,
                    "request",
                    side_effect=aiohttp.ClientConnectionError("Connection reset"),
                ),
                pytest.raises(HotSpringConnectionError),
            ):
                await client.request(Endpoint.SPA_CONNECT_STATUS)

        assert re.fullmatch(
            r"GET /spaConnectStatus attempt 1 failed after \d+\.\d{2}s: "
            r"ClientConnectionError: Connection reset",
            caplog.messages[-1],
        )

    async def test_fallback_spa_connected_when_status_succeeds(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test fallback spa_connected=True when /status succeeds."""
        host = "192.168.1.100"
        aresponses.add(
            host, Endpoint.STATUS, HTTPMethod.GET, _json_response("status.json")
        )
        aresponses.add(
            host, Endpoint.STARTUP, HTTPMethod.GET, _json_response("startup.json")
        )
        # /spaConnectStatus returns 500 error (transient failure)
        aresponses.add(
            host,
            Endpoint.SPA_CONNECT_STATUS,
            HTTPMethod.GET,
            Response(status=500, text="Internal Server Error"),
        )
        aresponses.add(
            host, Endpoint.SPA_MODEL, HTTPMethod.GET, _json_response("spamodel.json")
        )

        async with aiohttp.ClientSession() as session:
            client = HotSpring(host=host, session=session)
            spa = await client.update()
            assert spa.connection_status.spa_connected is True

            # And on routine update when /spaConnectStatus fails
            aresponses.add(
                host, Endpoint.STATUS, HTTPMethod.GET, _json_response("status.json")
            )
            aresponses.add(
                host,
                Endpoint.SPA_CONNECT_STATUS,
                HTTPMethod.GET,
                Response(status=500, text="Internal Server Error"),
            )
            spa = await client.update()
            assert spa.connection_status.spa_connected is True

    async def test_context_manager(self) -> None:
        """Test async context manager."""
        async with HotSpring(host="192.168.1.100") as client:
            assert client.session is None  # Session is created lazily

    async def test_creates_session_if_none(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test that client creates its own session if none provided."""
        _add_update_mocks(aresponses)
        async with HotSpring(host="192.168.1.100") as client:
            await client.update()
            assert client.session is not None
            # pylint: disable=protected-access
            assert client._close_session is True

    async def test_close_is_safe_without_session(self) -> None:
        """Test that close() works cleanly when no session was created."""
        client = HotSpring(host="192.168.1.100")
        await client.close()


_ENDPOINT_FIXTURES: dict[Endpoint, str] = {
    Endpoint.STATUS: "status.json",
    Endpoint.STARTUP: "startup.json",
    Endpoint.SPA_MODEL: "spamodel.json",
    Endpoint.SPA_CONNECT_STATUS: "spa_connect_status.json",
    Endpoint.FRESHWATER_IQ: "fwiq_data.json",
    Endpoint.DEBUG_DATA: "debug_data.json",
    Endpoint.SPA_MANAGER: "status.json",
}


class _RecordingHotSpring(HotSpring):
    """Client that records every URI it requests and serves fixtures offline."""

    def __init__(self) -> None:
        super().__init__(host="192.168.1.100")
        self.requested: list[str] = []

    async def request(
        self,
        uri: str = "",
        method: str = HTTPMethod.GET,  # noqa: ARG002
        data: dict[str, object] | None = None,  # noqa: ARG002
    ) -> dict[str, object]:
        """Record the URI and return the matching fixture."""
        self.requested.append(uri)
        return json.loads(_load(_ENDPOINT_FIXTURES[Endpoint(uri)]))  # type: ignore[no-any-return]


class TestEndpoint:
    """Tests that the client only talks to the endpoints in Endpoint."""

    def test_wire_paths(self) -> None:
        """Test the members keep the literal paths the HNA firmware serves."""
        assert {endpoint.name: str(endpoint) for endpoint in Endpoint} == {
            "STATUS": "/status",
            "STARTUP": "/startup",
            "SPA_MODEL": "/spamodel",
            "SPA_CONNECT_STATUS": "/spaConnectStatus",
            "FRESHWATER_IQ": "/getFWIQData",
            "DEBUG_DATA": "/addDebugData",
            "SPA_MANAGER": "/spaManager",
        }

    async def test_client_uses_exactly_the_declared_endpoints(self) -> None:
        """Every public call requests Endpoint members, and all are used.

        Driving the real public methods through an overridden request() fails if
        a call site passes a bare string, or if a member is no longer used.
        """
        client = _RecordingHotSpring()
        await client.update()
        await client.update()
        await client.update_identity()
        await client.get_device_info()
        await client.update_water_care()
        await client.update_diagnostics()
        await client.update_connection_status()
        await client.set_temperature(102)

        assert all(isinstance(uri, Endpoint) for uri in client.requested)
        assert set(client.requested) == set(Endpoint)


def _build_truncated_status() -> str:
    """Build a truncated /status payload cut inside energySaving2."""
    payload: dict[str, object] = json.loads(_load("status.json"))
    # Move energySavings to the end to match the firmware's wire key order.
    payload.pop("energySavings", None)
    payload["energySavings"] = {
        "energySaving1": {
            "status": {"mode": 1, "startHour": 20, "startMinute": 0, "duration": 6}
        },
        "energySaving2": {
            "status": {"mode": 1, "startHour": 2, "startMinute": 0, "duration": 16}
        },
    }
    wire = "\n".join(
        line.lstrip() for line in json.dumps(payload, indent=2).splitlines()
    )
    marker = '"duration": 16'
    return wire[: wire.rfind(marker)] + '"duration": 6 '


def _add_truncated_status_mocks(aresponses: ResponsesMockServer, body: str) -> None:
    """Register /status with raw truncated text plus standard secondary endpoints."""
    host = "192.168.1.100"
    aresponses.add(
        host,
        Endpoint.STATUS,
        HTTPMethod.GET,
        Response(status=200, headers={"Content-Type": "text/html"}, text=body),
    )
    aresponses.add(
        host, Endpoint.STARTUP, HTTPMethod.GET, _json_response("startup.json")
    )
    aresponses.add(
        host,
        Endpoint.SPA_CONNECT_STATUS,
        HTTPMethod.GET,
        _json_response("spa_connect_status.json"),
    )
    aresponses.add(
        host, Endpoint.SPA_MODEL, HTTPMethod.GET, _json_response("spamodel.json")
    )
    aresponses.add(
        host, Endpoint.DEBUG_DATA, HTTPMethod.GET, _json_response("debug_data.json")
    )


class TestTruncatedStatusResponse:
    """Tests for recovering from truncated /status responses."""

    async def test_update_recovers_truncated_status(
        self, aresponses: ResponsesMockServer
    ) -> None:
        """Test /status truncated before closing braces still succeeds."""
        _add_truncated_status_mocks(aresponses, _build_truncated_status())
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            spa = await client.update()

        assert spa.heater.set_temperature == 100.0
        assert spa.freshwater_iq.ph == 7.5
        assert spa.versions.control_box == "EG25.2100K0"
        assert spa.energy_savings[1].duration == 6
        assert 2 not in spa.energy_savings

    async def test_truncated_status_logs_at_debug(
        self, aresponses: ResponsesMockServer, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Test truncated /status recovery is logged at debug level."""
        body = _build_truncated_status()
        _add_truncated_status_mocks(aresponses, body)
        caplog.set_level(logging.DEBUG, logger="hotspring.hotspring")
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            await client.update()

        assert (
            f"Recovered truncated {len(body)}-byte JSON payload from /status"
            in caplog.messages
        )

    @pytest.mark.parametrize(
        ("endpoint", "body"),
        [
            pytest.param(
                Endpoint.STARTUP,
                _build_truncated_status(),
                id="non_status_endpoint",
            ),
            pytest.param(
                Endpoint.STATUS,
                "<html><body>500 error</body></html>",
                id="non_json_status",
            ),
        ],
    )
    async def test_non_matching_truncation_raises_error(
        self,
        aresponses: ResponsesMockServer,
        endpoint: Endpoint,
        body: str,
    ) -> None:
        """Test invalid payloads on non-/status endpoints or non-JSON still fail."""
        aresponses.add(
            "192.168.1.100",
            endpoint,
            HTTPMethod.GET,
            Response(status=200, headers={"Content-Type": "text/html"}, text=body),
        )
        async with aiohttp.ClientSession() as session:
            client = HotSpring(host="192.168.1.100", session=session)
            with pytest.raises(HotSpringError, match="Invalid JSON"):
                await client.request(endpoint)
