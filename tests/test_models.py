"""Tests for Hot Spring model parsing."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from hotspring import (
    BrightnessLevel,
    DeviceType,
    EnergySavingMode,
    HeatingMode,
    JetSpeed,
    JetSpeedType,
    LightColor,
    LightWheelMode,
    SpaBrand,
    SpaFailureState,
    TemperatureUnit,
)
from hotspring.models import (
    Blower,
    CleanCycle,
    ConnectionStatus,
    Diagnostics,
    EnergySaving,
    FreshWaterIQ,
    Heater,
    Jet,
    LightZone,
    LogoLight,
    PowerMetrics,
    Spa,
    SpaInfo,
    SpaLock,
    SpaTestData,
    Versions,
    WaterCare,
    _parse_temperature,
)

if TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion


class TestEnums:
    """Tests for enum parsing with build() factory."""

    def test_heating_mode_known(self) -> None:
        """Test parsing a known heating mode value."""
        assert HeatingMode.build("heatWithBoost") == HeatingMode.HEAT_WITH_BOOST

    def test_heating_mode_invalid(self) -> None:
        """Test parsing 'invalid' heating mode from real API."""
        assert HeatingMode.build("invalid") == HeatingMode.UNKNOWN

    def test_heating_mode_unknown(self) -> None:
        """Test parsing an unknown heating mode value."""
        assert HeatingMode.build("turbo") == HeatingMode.UNKNOWN

    def test_heating_mode_none(self) -> None:
        """Test parsing None heating mode."""
        assert HeatingMode.build(None) == HeatingMode.UNKNOWN

    def test_jet_speed_known(self) -> None:
        """Test parsing a known jet speed value."""
        assert JetSpeed.build("highSpeed") == JetSpeed.HIGH_SPEED

    def test_jet_speed_off(self) -> None:
        """Test parsing jet speed off."""
        assert JetSpeed.build("off") == JetSpeed.OFF

    def test_jet_speed_unknown(self) -> None:
        """Test parsing an unknown jet speed value."""
        assert JetSpeed.build("warp") == JetSpeed.UNKNOWN

    def test_jet_speed_type_known(self) -> None:
        """Test parsing known jet speed types."""
        assert JetSpeedType.build("singleSpeed") == JetSpeedType.SINGLE_SPEED
        assert JetSpeedType.build("dualSpeed") == JetSpeedType.DUAL_SPEED

    def test_jet_speed_type_unknown(self) -> None:
        """Test parsing unknown or None jet speed types."""
        assert JetSpeedType.build("tripleSpeed") == JetSpeedType.UNKNOWN
        assert JetSpeedType.build(None) == JetSpeedType.UNKNOWN

    def test_light_color_known(self) -> None:
        """Test parsing a known light color (case-insensitive)."""
        assert LightColor.build("Blue") == LightColor.BLUE

    def test_light_color_uppercase(self) -> None:
        """Test parsing uppercase color from real API."""
        assert LightColor.build("BLUE") == LightColor.BLUE
        assert LightColor.build("RED") == LightColor.RED
        assert LightColor.build("GREEN") == LightColor.GREEN
        assert LightColor.build("YELLOW") == LightColor.YELLOW
        assert LightColor.build("WHITE") == LightColor.WHITE
        assert LightColor.build("AQUA") == LightColor.AQUA
        assert LightColor.build("MAGENTA") == LightColor.MAGENTA

    def test_light_color_unknown(self) -> None:
        """Test parsing an unknown light color."""
        assert LightColor.build("Purple") == LightColor.UNKNOWN
        assert LightColor.build("WHEEL_OFF") == LightColor.UNKNOWN
        assert LightColor.build(None) == LightColor.UNKNOWN

    def test_light_wheel_known(self) -> None:
        """Test parsing a known light wheel mode."""
        assert LightWheelMode.build("loopUp") == LightWheelMode.LOOP_UP

    def test_light_wheel_unknown(self) -> None:
        """Test parsing an unknown light wheel mode."""
        assert LightWheelMode.build("turbo") == LightWheelMode.UNKNOWN

    def test_brightness_known(self) -> None:
        """Test parsing a known brightness level."""
        assert BrightnessLevel.build("brightness_level_2") == BrightnessLevel.LEVEL_2

    def test_brightness_unknown(self) -> None:
        """Test parsing an unknown brightness level."""
        assert BrightnessLevel.build("brightness_level_99") == BrightnessLevel.UNKNOWN

    def test_temperature_unit_fahrenheit(self) -> None:
        """Test parsing Fahrenheit temperature unit."""
        assert TemperatureUnit.build("DegF") == TemperatureUnit.FAHRENHEIT

    def test_temperature_unit_celsius(self) -> None:
        """Test parsing Celsius temperature unit."""
        assert TemperatureUnit.build("DegC") == TemperatureUnit.CELSIUS

    def test_spa_failure_state_ok(self) -> None:
        """Test parsing Spa_Ok failure state."""
        assert SpaFailureState.build("Spa_Ok") == SpaFailureState.OK

    def test_spa_failure_state_unknown(self) -> None:
        """Test parsing unknown failure state."""
        assert SpaFailureState.build("Spa_Error_42") == SpaFailureState.UNKNOWN


class TestHeater:
    """Tests for Heater model parsing."""

    def test_from_dict(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing heater from a full status response."""
        heater = Heater.from_dict(status_response["heater"])  # type: ignore[arg-type]
        assert heater == snapshot

    def test_from_empty_dict(self) -> None:
        """Test parsing heater from empty dict uses defaults."""
        heater = Heater.from_dict({})
        assert heater.is_on is False
        assert heater.set_temperature is None
        assert heater.current_temperature is None
        assert heater.heating_mode == HeatingMode.UNKNOWN

    def test_empty_temperature_string(self) -> None:
        """Test that empty temperature strings parse as None."""
        heater = Heater.from_dict(
            {"status": {"setWaterTemperature": "", "currentWaterTemperature": ""}}
        )
        assert heater.set_temperature is None
        assert heater.current_temperature is None

    def test_temperature_with_unit_suffix(self) -> None:
        """Test that temperature with F/C suffix parses correctly."""
        heater = Heater.from_dict(
            {
                "status": {
                    "setWaterTemperature": " 97F",
                    "currentWaterTemperature": " 38C",
                }
            }
        )
        assert heater.set_temperature == 97.0
        assert heater.current_temperature == 38.0

    def test_heatpump_installed_heating_mode(self) -> None:
        """Test parsing heating mode when heat pump is installed."""
        heater = Heater.from_dict(
            {
                "status": {
                    "heatpumpInstalled": "installed",
                    "heatingMode": "heatWithBoost",
                }
            }
        )
        assert heater.heatpump_installed is True
        assert heater.heating_mode == HeatingMode.HEAT_WITH_BOOST


class TestJet:
    """Tests for Jet model parsing."""

    def test_dict_from_dict(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing all jets from status response."""
        jets = Jet.dict_from_dict(status_response["JET"])  # type: ignore[arg-type]
        assert jets == snapshot

    def test_from_empty_dict(self) -> None:
        """Test parsing jets from empty dict."""
        jets = Jet.dict_from_dict({})
        assert not jets

    def test_jets_dict_keys(self) -> None:
        """Test that jets are keyed by ID."""
        data = {
            "JET3": {"config": {}, "status": {"speed": "off"}},
            "JET1": {"config": {}, "status": {"speed": "off"}},
        }
        jets = Jet.dict_from_dict(data)  # type: ignore[arg-type]
        assert jets[1].jet_id == 1
        assert jets[3].jet_id == 3

    def test_jet3_concurrent_and_current(self, snapshot: SnapshotAssertion) -> None:
        """Test parsing Jet 3 concurrent mode and single-speed configuration."""
        jet = Jet.from_dict(
            3,
            {
                "config": {"JET3": "enable", "concurrent": "enable"},
                "status": {"speed": "highSpeed", "current": 9216, "jet_3_ON_sec": 512},
            },
        )
        assert jet == snapshot

    def test_jet_properties(self) -> None:
        """Test computed properties on Jet."""
        dual_jet = Jet(
            jet_id=1,
            speed=JetSpeed.HIGH_SPEED,
            speed_type=JetSpeedType.DUAL_SPEED,
            is_enabled=True,
            on_seconds=7200,
        )
        assert dual_jet.is_available is True
        assert dual_jet.is_on is True
        assert dual_jet.is_dual_speed is True
        assert dual_jet.is_single_speed is False
        assert dual_jet.on_hours == 2.0
        assert dual_jet.supported_speeds == [
            JetSpeed.OFF,
            JetSpeed.LOW_SPEED,
            JetSpeed.HIGH_SPEED,
        ]

        single_jet = Jet(
            jet_id=2,
            speed=JetSpeed.OFF,
            speed_type=JetSpeedType.SINGLE_SPEED,
            is_enabled=True,
        )
        assert single_jet.is_available is True
        assert single_jet.is_on is False
        assert single_jet.is_dual_speed is False
        assert single_jet.is_single_speed is True
        assert single_jet.on_hours is None
        assert single_jet.supported_speeds == [JetSpeed.OFF, JetSpeed.HIGH_SPEED]

        disabled_jet = Jet(
            jet_id=3,
            speed=JetSpeed.OFF,
            speed_type=JetSpeedType.SINGLE_SPEED,
            is_enabled=False,
        )
        assert disabled_jet.is_available is False
        assert disabled_jet.supported_speeds == [JetSpeed.OFF]


class TestBlower:
    """Tests for Blower model parsing."""

    def test_from_dict_disabled(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing disabled blower."""
        blower = Blower.from_dict(status_response["blower"])  # type: ignore[arg-type]
        assert blower == snapshot

    def test_from_dict_enabled_on(self, snapshot: SnapshotAssertion) -> None:
        """Test parsing enabled and running blower."""
        blower = Blower.from_dict(
            {"config": {"blower": "enable"}, "status": {"blower": "on"}}
        )
        assert blower == snapshot


class TestLightZone:
    """Tests for LightZone model parsing."""

    def test_dict_from_dict(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing all light zones from status response."""
        zones = LightZone.dict_from_dict(status_response["lights"])  # type: ignore[arg-type]
        assert zones == snapshot

    def test_from_empty_dict(self) -> None:
        """Test parsing light zones from empty dict."""
        zones = LightZone.dict_from_dict({})
        assert not zones

    def test_is_on_based_on_intensity(self) -> None:
        """Test that is_on evaluates based on intensity > 0."""
        # When Intensity is 0, is_on is False even if a color is present
        off_zone = LightZone.from_dict(
            1,
            {
                "config": {"zone_1": "enable"},
                "status": {
                    "lightWheel": "off",
                    "loopSpeed": 0,
                    "Intensity": 0,
                    "color": "BLUE",
                },
            },
        )
        assert off_zone.is_on is False
        assert off_zone.intensity == 0
        assert off_zone.color == LightColor.BLUE

        # When Intensity is 1..5, is_on is True
        on_zone = LightZone.from_dict(
            1,
            {
                "config": {"zone_1": "enable"},
                "status": {
                    "lightWheel": "off",
                    "loopSpeed": 0,
                    "Intensity": 3,
                    "color": "RED",
                },
            },
        )
        assert on_zone.is_on is True
        assert on_zone.intensity == 3
        assert on_zone.color == LightColor.RED

    def test_custom_rgb_from_payload(self, snapshot: SnapshotAssertion) -> None:
        """Test parsing custom RGB from explicit payload fields."""
        zone = LightZone.from_dict(
            1,
            {
                "config": {"zone_1": "enable"},
                "status": {
                    "color": "custom",
                    "RGBstate": "active",
                    "cRed": 0,
                    "cGreen": 255,
                    "cBlue": 255,
                    "Intensity": 5,
                },
            },
        )
        assert zone == snapshot


class TestLogoLight:
    """Tests for LogoLight model parsing."""

    def test_from_dict(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing logo light."""
        logo = LogoLight.from_dict(status_response["logoLight"])  # type: ignore[arg-type]
        assert logo == snapshot

    def test_from_empty_dict(self) -> None:
        """Test parsing logo light from empty dict."""
        logo = LogoLight.from_dict({})
        assert logo.brightness == BrightnessLevel.UNKNOWN


class TestCleanCycle:
    """Tests for CleanCycle model parsing."""

    def test_from_dict(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing clean cycle."""
        clean = CleanCycle.from_dict(status_response["cleanCycle"])  # type: ignore[arg-type]
        assert clean == snapshot


class TestSpaLock:
    """Tests for SpaLock model parsing."""

    def test_from_dict_unlocked(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing unlocked spa."""
        lock = SpaLock.from_dict(status_response["spaLock"])  # type: ignore[arg-type]
        assert lock == snapshot

    def test_from_dict_locked(self) -> None:
        """Test parsing locked spa."""
        lock = SpaLock.from_dict({"status": {"spaLock": "on"}})
        assert lock.is_locked is True


_ACTIVE_WATER_CARE = WaterCare(
    cartridge_installed=True,
    ten_day_timer=2,
    one_twenty_day_timer=93,
    level=4,
    system_enabled=True,
    power_a=True,
    power_b=False,
    ace_mode="normal",
    boost_active=False,
    salt_value=12,
)

_UNSYNCED_WATER_CARE_STATUS: dict[str, object] = {
    "cartridgeInstalled": "notinstalled",
    "10DayTimer": 0,
    "120DayTimer": 0,
    "level": 0,
    "SystemEnable": "disable",
    "AceMode": "inactive",
    "boost": "inactive",
    "saltValue": 0,
}


class TestWaterCare:
    """Tests for WaterCare model parsing."""

    def test_from_dict(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing water care data."""
        water = WaterCare.from_dict(status_response["waterCare"])  # type: ignore[arg-type]
        assert water == snapshot

    def test_config_power_channels(self) -> None:
        """Test parsing salt system power channels from config."""
        wc_a = WaterCare.from_dict({"config": {"saltSystemPowerA": "enable"}})
        assert wc_a.power_a is True
        assert wc_a.power_b is False
        assert wc_a.system_enabled is True

        wc_b = WaterCare.from_dict({"config": {"saltSystemPowerB": "enable"}})
        assert wc_b.power_a is False
        assert wc_b.power_b is True
        assert wc_b.system_enabled is True

        wc_off = WaterCare.from_dict(
            {"config": {"saltSystemPowerA": "disable", "saltSystemPowerB": "disable"}}
        )
        assert wc_off.power_a is False
        assert wc_off.power_b is False
        assert wc_off.system_enabled is False

    @pytest.mark.parametrize(
        ("payload", "expected"),
        [
            pytest.param(
                {
                    "status": _UNSYNCED_WATER_CARE_STATUS,
                    "config": {
                        "saltSystemPowerA": "disable",
                        "saltSystemPowerB": "disable",
                    },
                },
                _ACTIVE_WATER_CARE,
                id="unsynced_all_zeros",
            ),
            pytest.param(
                {
                    "status": {**_UNSYNCED_WATER_CARE_STATUS, "saltValue": 14},
                    "config": {
                        "saltSystemPowerA": "disable",
                        "saltSystemPowerB": "disable",
                    },
                },
                WaterCare(
                    cartridge_installed=True,
                    ten_day_timer=2,
                    one_twenty_day_timer=93,
                    level=4,
                    system_enabled=True,
                    power_a=True,
                    power_b=False,
                    ace_mode="normal",
                    boost_active=False,
                    salt_value=14,
                ),
                id="unsynced_with_live_salt_value",
            ),
            pytest.param(
                {
                    "status": {**_UNSYNCED_WATER_CARE_STATUS, "saltValue": 14},
                    "config": {
                        "saltSystemPowerA": "disable",
                        "saltSystemPowerB": "enable",
                    },
                },
                WaterCare(
                    cartridge_installed=True,
                    ten_day_timer=2,
                    one_twenty_day_timer=93,
                    level=4,
                    system_enabled=True,
                    power_a=False,
                    power_b=True,
                    ace_mode="normal",
                    boost_active=False,
                    salt_value=14,
                ),
                id="unsynced_with_synced_config",
            ),
            pytest.param(
                {
                    "status": {
                        "cartridgeInstalled": "notinstalled",
                        "10DayTimer": 1,
                        "120DayTimer": 92,
                        "level": 5,
                        "SystemEnable": "enable",
                        "AceMode": "normal",
                        "boost": "active",
                        "saltValue": 15,
                    },
                    "config": {
                        "saltSystemPowerA": "enable",
                        "saltSystemPowerB": "disable",
                    },
                },
                WaterCare(
                    cartridge_installed=True,
                    ten_day_timer=1,
                    one_twenty_day_timer=92,
                    level=5,
                    system_enabled=True,
                    power_a=True,
                    power_b=False,
                    ace_mode="normal",
                    boost_active=True,
                    salt_value=15,
                ),
                id="second_poll_repopulated_without_cartridge_sync",
            ),
            pytest.param(
                {
                    "status": {
                        "cartridgeInstalled": "notinstalled",
                        "10DayTimer": 1,
                        "120DayTimer": 92,
                        "level": 5,
                        "SystemEnable": "enable",
                        "AceMode": "normal",
                        "boost": "inactive",
                        "saltValue": 15,
                    },
                    "config": {
                        "saltSystemPowerA": "disable",
                        "saltSystemPowerB": "disable",
                    },
                },
                WaterCare(
                    cartridge_installed=True,
                    ten_day_timer=1,
                    one_twenty_day_timer=92,
                    level=5,
                    system_enabled=True,
                    power_a=True,
                    power_b=False,
                    ace_mode="normal",
                    boost_active=False,
                    salt_value=15,
                ),
                id="second_poll_before_power_config_sync",
            ),
        ],
    )
    def test_post_reboot_snapshots_preserve_cached_state(
        self, payload: dict[str, object], expected: WaterCare
    ) -> None:
        """Test post-reboot unsynced /status snapshots preserve cached WaterCare."""
        assert WaterCare.from_dict(payload, existing=_ACTIVE_WATER_CARE) == expected

    @pytest.mark.parametrize(
        ("payload", "expected"),
        [
            pytest.param(
                {
                    "status": {
                        "cartridgeInstalled": "installed",
                        "10DayTimer": 2,
                        "120DayTimer": 93,
                        "level": 0,
                        "SystemEnable": "enable",
                        "AceMode": "normal",
                        "boost": "inactive",
                        "saltValue": 12,
                    },
                    "config": {
                        "saltSystemPowerA": "enable",
                        "saltSystemPowerB": "disable",
                    },
                },
                WaterCare(
                    cartridge_installed=True,
                    ten_day_timer=2,
                    one_twenty_day_timer=93,
                    level=0,
                    system_enabled=True,
                    power_a=True,
                    power_b=False,
                    ace_mode="normal",
                    boost_active=False,
                    salt_value=12,
                ),
                id="level_set_to_zero_while_installed",
            ),
            pytest.param(
                {
                    "status": {
                        **_UNSYNCED_WATER_CARE_STATUS,
                        "cartridgeInstalled": "installed",
                    },
                    "config": {
                        "saltSystemPowerA": "disable",
                        "saltSystemPowerB": "disable",
                    },
                },
                WaterCare(
                    cartridge_installed=True,
                    ten_day_timer=0,
                    one_twenty_day_timer=0,
                    level=0,
                    system_enabled=False,
                    power_a=False,
                    power_b=False,
                    ace_mode="inactive",
                    boost_active=False,
                    salt_value=0,
                ),
                id="system_disabled_while_cartridge_installed",
            ),
            pytest.param(
                {"control": {"level": "0"}},
                WaterCare(
                    cartridge_installed=True,
                    ten_day_timer=2,
                    one_twenty_day_timer=93,
                    level=0,
                    system_enabled=True,
                    power_a=True,
                    power_b=False,
                    ace_mode="normal",
                    boost_active=False,
                    salt_value=12,
                ),
                id="command_echo_level_zero",
            ),
            pytest.param(
                {"status": {"level": 0}},
                WaterCare(
                    cartridge_installed=True,
                    ten_day_timer=2,
                    one_twenty_day_timer=93,
                    level=0,
                    system_enabled=True,
                    power_a=True,
                    power_b=False,
                    ace_mode="normal",
                    boost_active=False,
                    salt_value=12,
                ),
                id="partial_status_level_zero",
            ),
        ],
    )
    def test_legitimate_transitions_still_apply(
        self, payload: dict[str, object], expected: WaterCare
    ) -> None:
        """Test genuine zero or disable updates are not suppressed."""
        assert WaterCare.from_dict(payload, existing=_ACTIVE_WATER_CARE) == expected

    def test_unsynced_status_without_active_existing_stays_default(self) -> None:
        """Test a spa without an active salt system stays at default WaterCare."""
        payload: dict[str, object] = {
            "status": _UNSYNCED_WATER_CARE_STATUS,
            "config": {
                "saltSystemPowerA": "disable",
                "saltSystemPowerB": "disable",
            },
        }
        assert WaterCare.from_dict(payload, existing=WaterCare()) == WaterCare()


class TestFreshWaterIQ:
    """Tests for FreshWaterIQ model parsing."""

    def test_from_status_dict(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing FWIQ data from /status FWIQ_Parameters section."""
        fwiq = FreshWaterIQ.from_dict(status_response["FWIQ_Parameters"])  # type: ignore[arg-type]
        assert fwiq == snapshot

    def test_from_fwiq_endpoint(
        self, fwiq_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing FWIQ data from /getFWIQData endpoint (nested)."""
        fwiq = FreshWaterIQ.from_dict(fwiq_response)
        assert fwiq == snapshot

    def test_from_empty_dict(self) -> None:
        """Test parsing FWIQ from empty dict uses defaults."""
        assert FreshWaterIQ.from_dict({}) == FreshWaterIQ()

    def test_from_flat_dict_with_existing_not_installed(self) -> None:
        """Test flat parameters set installed=True on existing instance."""
        existing = FreshWaterIQ(installed=False, regional_cl_selection="1-5ppm")
        data: dict[str, object] = {"current_pH": 7.4, "current_chlorine": 2.5}
        fwiq = FreshWaterIQ.from_dict(data, existing=existing)
        assert fwiq == FreshWaterIQ(
            installed=True,
            ph=7.4,
            chlorine=2.5,
            regional_cl_selection="1-5ppm",
        )

    @pytest.mark.parametrize(
        "sentinel_data",
        [
            pytest.param(
                {
                    "current_Current_CompConductivity": -1,
                    "current_ORP": -1,
                    "current_chlorine": -1.0,
                    "current_pH": -1.0,
                    "current_SensorLife_Percentage": -1.0,
                },
                id="negative_one_sentinels",
            ),
            pytest.param(
                {
                    "current_Current_CompConductivity": 0,
                    "current_ORP": 0,
                    "current_chlorine": 0.0,
                    "current_pH": 0.0,
                    "current_SensorLife_Percentage": 0.0,
                },
                id="all_zero_pre_sync",
            ),
        ],
    )
    def test_from_flat_dict_sentinels_normalized_to_none(
        self, sentinel_data: dict[str, object]
    ) -> None:
        """Test that -1 sentinels and all-zero pre-sync readings normalize to None."""
        assert FreshWaterIQ.from_dict(sentinel_data) == FreshWaterIQ()

    def test_from_flat_dict_preserves_valid_zero_when_active(
        self, snapshot: SnapshotAssertion
    ) -> None:
        """Test that 0.0 readings are kept when other readings are positive."""
        data: dict[str, object] = {
            "current_Current_CompConductivity": 2898,
            "current_ORP": 616,
            "current_chlorine": 0.0,
            "current_pH": 7.6,
            "current_SensorLife_Percentage": 0.0,
        }
        assert FreshWaterIQ.from_dict(data) == snapshot

    def test_from_fwiq_endpoint_installed(self, snapshot: SnapshotAssertion) -> None:
        """Test parsing installed /getFWIQData payload with active readings."""
        data: dict[str, object] = {
            "waterCare": {
                "status": {
                    "FWIQstatus": {
                        "FWIQinstalled": "installed",
                        "pH": 7.6,
                        "Chlorine": 2.9,
                        "ORP": 616,
                        "Conductivity": 2898,
                        "SensorLife": 58.316,
                        "SystemState": "enabled",
                        "Cl_CalibrationFactor": 1.0,
                        "pH_CalibrationFactor": 0.0,
                        "Regional_Cl_Selection": "1-5ppm",
                    }
                }
            }
        }
        assert FreshWaterIQ.from_dict(data) == snapshot


class TestEnergySaving:
    """Tests for EnergySaving model parsing."""

    def test_dict_from_dict(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing energy saving schedules."""
        schedules = EnergySaving.dict_from_dict(status_response["energySavings"])  # type: ignore[arg-type]
        assert schedules == snapshot

    def test_from_dict_and_is_enabled(self) -> None:
        """Test EnergySaving is_enabled property and parsing."""
        s_off = EnergySaving.from_dict(1, {"status": {"mode": 0, "startHour": 0}})
        assert s_off.is_enabled is False
        assert s_off.saving_mode == EnergySavingMode.OFF

        s_on = EnergySaving.from_dict(
            2,
            {"status": {"mode": 1, "startHour": 14, "startMinute": 30, "duration": 4}},
        )
        assert s_on.is_enabled is True
        assert s_on.saving_mode == EnergySavingMode.ON
        assert s_on.start_hour == 14
        assert s_on.start_minute == 30
        assert s_on.duration == 4

    def test_from_control_dict(self) -> None:
        """Test EnergySaving parsing from control dict."""
        s = EnergySaving.from_dict(
            1,
            {
                "control": {
                    "mode": "on",
                    "startHour": "10",
                    "startMinute": "15",
                    "duration": "2",
                }
            },
        )
        assert s.is_enabled is True
        assert s.saving_mode == EnergySavingMode.ON
        assert s.start_hour == 10
        assert s.start_minute == 15
        assert s.duration == 2

        s_off = EnergySaving.from_dict(1, {"control": {"mode": "off"}}, existing=s)
        assert s_off.is_enabled is False
        assert s_off.saving_mode == EnergySavingMode.OFF
        assert s_off.start_hour == 10

    def test_dict_from_control_dict(self) -> None:
        """Test EnergySaving dict_from_dict with control wrapper."""
        schedules = EnergySaving.dict_from_dict(
            {
                "control": {
                    "energySaving1": {"control": {"mode": "on", "startHour": "8"}}
                }
            }
        )
        assert len(schedules) == 1
        assert schedules[1].schedule_id == 1
        assert schedules[1].is_enabled is True
        assert schedules[1].saving_mode == EnergySavingMode.ON
        assert schedules[1].start_hour == 8


class TestVersions:
    """Tests for Versions model parsing."""

    def test_from_dict(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing firmware versions."""
        versions = Versions.from_dict(status_response["productVersions"]["status"])  # type: ignore[index]
        assert versions == snapshot


class TestConnectionStatus:
    """Tests for ConnectionStatus model parsing."""

    def test_from_dict_connected(
        self, connect_status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing connection status when connected."""
        status = ConnectionStatus.from_dict(connect_status_response)
        assert status == snapshot

    def test_from_dict_disconnected(self) -> None:
        """Test parsing connection status when disconnected."""
        status = ConnectionStatus.from_dict({"spaConnectStatus": "false"})
        assert status.spa_connected is False

    def test_from_empty_dict(self) -> None:
        """Test parsing connection status from empty dict."""
        status = ConnectionStatus.from_dict({})
        assert status.spa_connected is False


class TestDiagnostics:
    """Tests for Diagnostics model parsing."""

    def test_from_dict(
        self, debug_data_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing diagnostics data."""
        diag = Diagnostics.from_dict(debug_data_response)
        assert diag == snapshot

    def test_from_empty_dict(self) -> None:
        """Test parsing diagnostics from empty dict uses defaults."""
        assert Diagnostics.from_dict({}) == Diagnostics()

    @pytest.mark.parametrize(
        "invalid_data",
        [
            pytest.param({"debugData": None}, id="null_debug_data"),
            pytest.param({"debugData": "invalid"}, id="string_debug_data"),
            pytest.param({"debugData": {"status": None}}, id="null_status"),
            pytest.param({"debugData": {"status": "invalid"}}, id="string_status"),
            pytest.param({"debugData": {"status": {}}}, id="empty_status"),
            pytest.param(
                {
                    "debugData": {
                        "status": {
                            "spaFailureState": "Spa_Ok",
                            "heaterError": "0",
                            "L1_N_Volts": "0",
                            "heaterPower": "0",
                        }
                    }
                },
                id="pre_sync_all_zero",
            ),
        ],
    )
    def test_from_invalid_dict(self, invalid_data: dict[str, object]) -> None:
        """Test parsing diagnostics with invalid, empty, or pre-sync objects."""
        assert Diagnostics.from_dict(invalid_data) == Diagnostics()

    def test_decoded_voltage_clean_cycle_and_filter_times(self) -> None:
        """Test decoding shifted voltage, clean-cycle, and filter fields."""
        data: dict[str, object] = {
            "debugData": {
                "status": {
                    "spaFailureState": "Spa_Ok",
                    "circulationPumpFlowStatus": "1",
                    "regulationThermistorTempStatus": "1",
                    "limitThermistorStatus": "1",
                    "L1_N_Volts": "61441",
                    "L2_N_Volts": "1792",
                    "smallLoadsPower": "256",
                    "heaterPower": "90",
                    "jet3Power": "45",
                }
            }
        }
        assert Diagnostics.from_dict(data) == Diagnostics(
            spa_failure_state=SpaFailureState.OK,
            circulation_pump_flow_status="1",
            regulation_thermistor_temp_status="1",
            limit_thermistor_status="1",
            jet3_volts=240,
            daily_clean_cycle=1,
            filter_1_minutes=90,
            filter_2_minutes=45,
        )


class TestSpaTestData:
    """Tests for SpaTestData model parsing."""

    def test_from_dict(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing test data metrics."""
        test_metrics = SpaTestData.from_dict(status_response["test_data"])  # type: ignore[arg-type]
        assert test_metrics == snapshot

    def test_from_empty_dict(self) -> None:
        """Test parsing test data from empty dict uses defaults."""
        assert SpaTestData.from_dict({}) == SpaTestData()

    def test_calibration_fields_preserved_on_partial_update(self) -> None:
        """Test partial SpaTestData update preserves existing calibration values."""
        existing = SpaTestData(
            heater_test_status="on", temp_offset=0.5, vsense_cal=-1.2
        )
        updated = SpaTestData.from_dict(
            {"status": {"heaterTestStatus": "off"}}, existing=existing
        )
        assert updated == SpaTestData(
            heater_test_status="off", temp_offset=0.5, vsense_cal=-1.2
        )


def _power_status(
    electrical_words: tuple[int, int, int, int] = (0, 0, 0, 0),
    *,
    heater: str = "off",
    jet1: str = "off",
    jet2: str = "off",
    jet3: str | None = None,
) -> dict[str, object]:
    """Build a minimal /status payload for power reconstruction tests."""
    (
        jet1_jet2_blower_current_word,
        small_loads_current_word,
        heater_current_word,
        jet3_current_word,
    ) = electrical_words
    jets: dict[str, object] = {
        "JET1": {"status": {"speed": jet1}},
        "JET2": {"status": {"speed": jet2}},
    }
    if jet3 is not None:
        jets["JET3"] = {"config": {"JET3": "enable"}, "status": {"speed": jet3}}
    return {
        "heater": {"status": {"heater": heater}},
        "JET": jets,
        "test_data": {
            "status": {
                "jet1+jet2+blowerCurrent": jet1_jet2_blower_current_word,
                "smallLoadsCurrent": small_loads_current_word,
                "heaterCurrent": heater_current_word,
                "jet3Current": jet3_current_word,
            }
        },
    }


def _power_debug(
    *,
    l2_volts: int = 0,
    heater_volts: int | None = 0,
    jet3_volts: int = 0,
    jet1_jet2_blower_power: int = 0,
    small_loads_power: int = 0,
) -> dict[str, object]:
    """Build a minimal synced /addDebugData payload for power reconstruction tests."""
    words = {
        "L2_N_Volts": l2_volts,
        "Heater_Volts": heater_volts,
        "jet3_Volts": jet3_volts,
        "jet1_jet2_blowerPower": jet1_jet2_blower_power,
        "smallLoadsPower": small_loads_power,
    }
    return {
        "debugData": {
            "status": {
                "spaFailureState": "Spa_Ok",
                "pressureSwitchStatus": "1",
                **{k: str(v) for k, v in words.items() if v is not None},
            }
        }
    }


class TestPowerMetrics:
    """Tests for reconstructed PowerMetrics across /status and /addDebugData."""

    @pytest.mark.parametrize(
        "status_data",
        [
            pytest.param({}, id="empty"),
            pytest.param(_power_status(heater="on"), id="unsupported_board"),
        ],
    )
    def test_unsupported_status_returns_default_power_metrics(
        self, status_data: dict[str, object]
    ) -> None:
        """Test missing or zeroed electrical status keeps PowerMetrics unsupported."""
        assert Spa(status_data).power == PowerMetrics()

    @pytest.mark.parametrize(
        "status_data",
        [
            pytest.param(
                _power_status((0, 0, 16128, 0)),
                id="idle_awaiting_baseline_debug",
            ),
            pytest.param(
                _power_status((0, 6912, 18439, 0), jet1="highSpeed"),
                id="jet1_awaiting_debug",
            ),
            pytest.param(
                _power_status((0, 0, 16128, 30208), heater="on"),
                id="heating_awaiting_debug",
            ),
            pytest.param(
                _power_status((2048, 0, 17920, 0), jet3="highSpeed"),
                id="jet3_awaiting_debug",
            ),
        ],
    )
    def test_status_only_power_metrics(
        self,
        status_data: dict[str, object],
        snapshot: SnapshotAssertion,
    ) -> None:
        """Test power state derived from /status alone before /addDebugData."""
        assert Spa(status_data).power == snapshot

    @pytest.mark.parametrize(
        ("status_data", "debug_data"),
        [
            pytest.param(
                _power_status((0, 0, 16128, 0)),
                _power_debug(),
                id="idle_synced",
            ),
            pytest.param(
                _power_status((0, 2048, 18434, 0), jet1="lowSpeed"),
                _power_debug(l2_volts=256),
                id="jet1_low",
            ),
            pytest.param(
                _power_status((0, 7680, 15631, 0), jet1="highSpeed", jet2="highSpeed"),
                _power_debug(l2_volts=3584),
                id="both_jets_high",
            ),
            pytest.param(
                _power_status((0, 0, 16128, 30208), heater="on"),
                _power_debug(jet3_volts=3840, jet1_jet2_blower_power=15),
                id="heater_only",
            ),
            pytest.param(
                _power_status((0, 3584, 18183, 16128), heater="on", jet1="highSpeed"),
                _power_debug(l2_volts=1792, jet3_volts=3840, jet1_jet2_blower_power=15),
                id="heater_and_jet1_high",
            ),
            pytest.param(
                _power_status((2048, 0, 17920, 0), jet3="highSpeed"),
                _power_debug(jet1_jet2_blower_power=51200, small_loads_power=7),
                id="jet3_active",
            ),
            pytest.param(
                _power_status((0, 2048, 18434, 0), jet1="lowSpeed"),
                _power_debug(l2_volts=256, heater_volts=None),
                id="missing_debug_key",
            ),
        ],
    )
    def test_reconstructed_load_states(
        self,
        status_data: dict[str, object],
        debug_data: dict[str, object],
        snapshot: SnapshotAssertion,
    ) -> None:
        """Test byte-reconstructed power and current across active spa circuits."""
        spa = Spa(status_data)
        spa.update_diagnostics(debug_data)
        assert spa.power == snapshot

    @pytest.mark.parametrize(
        ("status_data", "debug_data", "expected"),
        [
            pytest.param({}, {}, False, id="empty"),
            pytest.param(_power_status(heater="on"), {}, False, id="unsupported"),
            pytest.param(_power_status((0, 0, 16128, 0)), {}, True, id="idle_unsynced"),
            pytest.param(
                _power_status((0, 0, 16128, 0)), _power_debug(), False, id="idle_synced"
            ),
            pytest.param(
                _power_status((0, 0, 16128, 30208), heater="on"),
                _power_debug(jet3_volts=3840, jet1_jet2_blower_power=15),
                True,
                id="heater_synced",
            ),
            pytest.param(
                _power_status((0, 0, 16128, 0)),
                _power_debug(heater_volts=None),
                True,
                id="missing_debug_key",
            ),
        ],
    )
    def test_needs_diagnostics_for_power(
        self,
        status_data: dict[str, object],
        debug_data: dict[str, object],
        expected: bool,
    ) -> None:
        """Test when /addDebugData polling is required for baseline or active loads."""
        spa = Spa(status_data)
        spa.update_diagnostics(debug_data)
        assert spa.needs_diagnostics_for_power is expected

    @pytest.mark.parametrize(
        ("power", "expected_total"),
        [
            pytest.param(
                PowerMetrics(
                    supported=True,
                    small_loads_power=63,
                    jet1_jet2_blower_power=1806,
                    heater_power=3903,
                    jet3_power=0,
                ),
                5772,
                id="all_circuits_known",
            ),
            pytest.param(
                PowerMetrics(supported=True, small_loads_power=63),
                None,
                id="partial_circuits",
            ),
        ],
    )
    def test_total_power(self, power: PowerMetrics, expected_total: int | None) -> None:
        """Test derived total_power across known and incomplete circuit readings."""
        assert power.total_power == expected_total

    @pytest.mark.parametrize(
        "status_update",
        [
            pytest.param(
                {"heater": {"status": {"heater": "off"}}},
                id="heater_off_echo_zeroes_heater",
            ),
            pytest.param(
                {"JET": {"JET1": {"control": "lowSpeed"}}},
                id="jet_speed_change_echo_invalidates_pumps",
            ),
            pytest.param(
                {"JET": {"JET1": {"control": "off"}, "JET2": {"control": "off"}}},
                id="all_jets_off_echo_zeroes_pumps",
            ),
            pytest.param(
                _power_status((0, 2048, 18944, 5120), heater="on", jet1="lowSpeed"),
                id="unpaired_status_poll_preserves_heater_without_tearing",
            ),
            pytest.param(
                {"heater": {"status": {"heater": "on", "heaterCurrent": 16128}}},
                id="standalone_heater_current_ignored",
            ),
            pytest.param(
                {
                    "test_data": {
                        "status": {
                            "jet1+jet2+blowerCurrent": 0,
                            "smallLoadsCurrent": 0,
                            "heaterCurrent": 16128,
                        }
                    }
                },
                id="incomplete_test_data_status_ignored",
            ),
        ],
    )
    def test_status_transitions_on_active_spa(
        self,
        status_update: dict[str, object],
        snapshot: SnapshotAssertion,
    ) -> None:
        """Test follow-up status and command-echo updates on an active spa."""
        spa = Spa(
            _power_status(
                (0, 7680, 17935, 53248),
                heater="on",
                jet1="highSpeed",
                jet2="highSpeed",
            )
        )
        spa.update_diagnostics(
            _power_debug(l2_volts=3584, jet3_volts=3584, jet1_jet2_blower_power=14)
        )
        spa.update_from_dict(status_update)
        assert spa.power == snapshot

    def test_unsynced_debug_data_preserves_active_power_and_diagnostics(self) -> None:
        """Test empty /addDebugData keeps cached active power and diagnostics."""
        spa = Spa(_power_status((0, 0, 16128, 30208), heater="on"))
        spa.update_diagnostics(_power_debug(jet3_volts=3840, jet1_jet2_blower_power=15))
        expected = (spa.power, spa.diagnostics)

        spa.update_diagnostics({})
        assert (spa.power, spa.diagnostics) == expected

    def test_echo_invalidates_pending_status_words(self) -> None:
        """Test a circuit-changing echo discards pending /status electrical words."""
        spa = Spa(_power_status((0, 0, 16128, 0), heater="off"))
        spa.update_from_dict({"heater": {"status": {"heater": "on"}}})
        spa.update_diagnostics(_power_debug(jet3_volts=3840, jet1_jet2_blower_power=15))

        assert (
            spa.power.small_loads_current,
            spa.power.heater_power,
            spa.power.heater_current,
        ) == (0, None, None)

    def test_pending_status_words_consumed_on_first_diagnostics(self) -> None:
        """Test pending /status electrical words are paired with at most one poll."""
        spa = Spa(_power_status((0, 0, 16128, 30208), heater="on"))
        spa.update_diagnostics(_power_debug(jet3_volts=3840, jet1_jet2_blower_power=14))
        spa.update_diagnostics(_power_debug(jet3_volts=3840, jet1_jet2_blower_power=15))

        assert (
            spa.power.small_loads_current,
            spa.power.heater_power,
            spa.power.heater_current,
        ) == (0, 3702, 15)


class TestSpaInfo:
    """Tests for SpaInfo model parsing."""

    def test_from_dict(
        self, startup_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing spa identity info."""
        # Mix in spamodel data for test
        startup_response["SPAModelData"] = {
            "status": {
                "brandName": "0",
                "collectionType": "1",
                "modelType": "4",
                "volume": "335",
            }
        }
        info = SpaInfo.from_dict(startup_response)
        assert info == snapshot

    def test_from_empty_dict(self) -> None:
        """Test parsing info from empty dict uses defaults."""
        info = SpaInfo.from_dict({})
        assert info.hostname == ""
        assert info.root_topic == ""
        assert info.mac_address == ""
        assert info.sna_ready is False
        assert info.brand == SpaBrand.UNKNOWN
        assert info.brand_name == "Unknown"
        assert info.collection == "Unknown"
        assert info.model_name == "Unknown"
        assert info.brand_id == ""
        assert info.collection_id == ""
        assert info.model_id == ""
        assert info.collection_type == ""
        assert info.model_type == ""
        assert info.volume == 0

    @pytest.mark.parametrize(
        ("inputs", "expected"),
        [
            (
                ("0", "0", "7"),
                (SpaBrand.HOTSPRING, "HotSpring", "HighLife", "HighLife Envoy"),
            ),
            (
                ("0", "1", "4"),
                (SpaBrand.HOTSPRING, "HotSpring", "Limelight", "Limelight Beam Canada"),
            ),
            (
                ("0", "2", "4"),
                (SpaBrand.HOTSPRING, "HotSpring", "Hot Spot", "Hot Spot Relay"),
            ),
            (
                ("1", "1", "5"),
                (SpaBrand.CALDERA, "Caldera", "Utopia", "Utopia Geneva International"),
            ),
            (
                ("1", "3", "1"),
                (SpaBrand.CALDERA, "Caldera", "Paradise", "Paradise Kauai"),
            ),
            (
                ("1", "4", "0"),
                (SpaBrand.CALDERA, "Caldera", "Vacanza", "Vacanza Aventine"),
            ),
            (
                ("99", "99", "99"),
                (SpaBrand.UNKNOWN, "Unknown", "Unknown", "Unknown"),
            ),
            (
                ("invalid", "invalid", "invalid"),
                (SpaBrand.UNKNOWN, "Unknown", "Unknown", "Unknown"),
            ),
            (
                ("00", "01", "04"),
                (SpaBrand.HOTSPRING, "HotSpring", "Limelight", "Limelight Beam Canada"),
            ),
            (
                ("+1", "1", "5"),
                (SpaBrand.CALDERA, "Caldera", "Utopia", "Utopia Geneva International"),
            ),
            (
                (None, None, None),
                (SpaBrand.UNKNOWN, "Unknown", "Unknown", "Unknown"),
            ),
        ],
    )
    def test_spa_model_resolution(
        self,
        inputs: tuple[str | None, str | None, str | None],
        expected: tuple[SpaBrand, str, str, str],
    ) -> None:
        """Test resolution of various brand, collection, and model ID combinations."""
        brand_id, collection_id, model_id = inputs
        (
            expected_brand,
            expected_brand_name,
            expected_collection,
            expected_model,
        ) = expected
        status: dict[str, object] = {}
        if brand_id is not None:
            status["brandName"] = brand_id
        if collection_id is not None:
            status["collectionType"] = collection_id
        if model_id is not None:
            status["modelType"] = model_id
        data: dict[str, object] = {"SPAModelData": {"status": status}}
        info = SpaInfo.from_dict(data)
        assert info.brand == expected_brand
        assert info.brand_name == expected_brand_name
        assert info.collection == expected_collection
        assert info.model_name == expected_model
        assert info.brand_id == (brand_id or "")
        assert info.collection_id == (collection_id or "")
        assert info.model_id == (model_id or "")
        assert info.collection_type == (collection_id or "")
        assert info.model_type == (model_id or "")
        assert SpaBrand.build(None) == SpaBrand.UNKNOWN

    def test_mac_address_formatting(self) -> None:
        """Test MAC address extraction from invalid or valid root topics."""
        info = SpaInfo.from_dict({"rootTopic": "mySpa112233445566"})
        assert info.mac_address == "11:22:33:44:55:66"

        invalid_info = SpaInfo.from_dict({"rootTopic": "invalid_topic"})
        assert invalid_info.mac_address == ""

    @pytest.mark.parametrize(
        ("root_topic", "expected_mac"),
        [
            # Real device format example (firmware %02X produces uppercase)
            ("mySpaAABBCC112233", "AA:BB:CC:11:22:33"),
            # All zeros
            ("mySpa000000000000", "00:00:00:00:00:00"),
            # All F's
            ("mySpaFFFFFFFFFFFF", "FF:FF:FF:FF:FF:FF"),
            # Lowercase hex (defensive: not produced by firmware but valid hex)
            ("mySpaabcdef123456", "AB:CD:EF:12:34:56"),
            # Mixed case
            ("mySpaAaBbCcDdEeFf", "AA:BB:CC:DD:EE:FF"),
            # Wrong prefix
            ("otherAABBCC112233", ""),
            # Right prefix, too short (only 10 hex chars)
            ("mySpaAABBCC1122", ""),
            # Right prefix, too long (14 hex chars)
            ("mySpaAABBCC11223344", ""),
            # Right prefix + length but contains non-hex char 'G'
            ("mySpaAABBCC1122GG", ""),
            # Empty root_topic
            ("", ""),
            # Just the prefix, no hex
            ("mySpa", ""),
            # Prefix with spaces instead of hex
            ("mySpa  BBCC112233", ""),
        ],
        ids=[
            "real_device",
            "all_zeros",
            "all_ff",
            "lowercase",
            "mixed_case",
            "wrong_prefix",
            "too_short",
            "too_long",
            "non_hex",
            "empty",
            "prefix_only",
            "spaces",
        ],
    )
    def test_mac_address_edge_cases(self, root_topic: str, expected_mac: str) -> None:
        """Test MAC address extraction across all edge cases."""
        info = SpaInfo.from_dict({"rootTopic": root_topic})
        assert info.mac_address == expected_mac

    def test_sna_unknown_state(self) -> None:
        """Test SNA unknown state (real HNA reports this)."""
        info = SpaInfo.from_dict({"SNAready": "Unknown"})
        assert info.sna_ready is False

    @pytest.mark.parametrize(
        ("startup", "expected_type"),
        [
            pytest.param(
                {
                    "HOSTNAME": "ConnectedSpa_112233",
                    "rootTopic": "mySpaAABBCC112233",
                    "SNAready": "Yes",
                },
                DeviceType.HNA,
                id="hna_mac_matches_root_topic",
            ),
            pytest.param(
                {
                    "HOSTNAME": "ConnectedSpa_350D20",
                    "rootTopic": "mySpa001122F24BC4",
                    "SNAready": "Yes",
                },
                DeviceType.HNA,
                id="hna_sna_mac_higher",
            ),
            pytest.param(
                {
                    "HOSTNAME": "ConnectedSpa_445566",
                    "rootTopic": "mySpaAABBCC112233",
                    "SNAready": "No",
                },
                DeviceType.SNA,
                id="sna_mac_differs_from_root_topic",
            ),
            pytest.param(
                {
                    "HOSTNAME": "ConnectedSpa_F24BC4",
                    "rootTopic": "mySpa001122F24BC4",
                    "SNAready": "No",
                },
                DeviceType.SNA,
                id="sna_mac_matches_root_topic",
            ),
            pytest.param(
                {"rootTopic": "mySpaAABBCC112233", "SNAready": "No"},
                DeviceType.UNKNOWN,
                id="missing_hostname",
            ),
            pytest.param({}, DeviceType.UNKNOWN, id="empty"),
        ],
    )
    def test_device_type(
        self, startup: dict[str, object], expected_type: DeviceType
    ) -> None:
        """Test HNA/SNA detection relies on SNAready, not MAC suffixes."""
        info = SpaInfo.from_dict(startup)
        assert info.device_type is expected_type
        assert info.is_hna is (expected_type is DeviceType.HNA)

    def test_device_type_enum_build(self) -> None:
        """Test DeviceType.build parses strings correctly."""
        assert DeviceType.build("hna") == DeviceType.HNA
        assert DeviceType.build("HNA") == DeviceType.HNA
        assert DeviceType.build("sna") == DeviceType.SNA
        assert DeviceType.build("SNA") == DeviceType.SNA
        assert DeviceType.build(None) == DeviceType.UNKNOWN
        assert DeviceType.build("invalid") == DeviceType.UNKNOWN


class TestSpa:  # pylint: disable=too-many-public-methods
    """Tests for the top-level Spa model."""

    def test_full_status_parsing(
        self, status_response: dict[str, object], snapshot: SnapshotAssertion
    ) -> None:
        """Test parsing a complete /status response into a Spa object."""
        spa = Spa(status_response)
        assert spa == snapshot

    @pytest.mark.parametrize(
        ("sna_ready", "control_box", "hostname", "expected_type"),
        [
            pytest.param(
                True,
                "",
                "ConnectedSpa_112233",
                DeviceType.HNA,
                id="sna_ready_true",
            ),
            pytest.param(
                False,
                "EG25.2100K0",
                "ConnectedSpa_112233",
                DeviceType.HNA,
                id="cached_control_box_link_lost",
            ),
            pytest.param(
                True,
                "EG25.2100K0",
                "ConnectedSpa_112233",
                DeviceType.HNA,
                id="both_present",
            ),
            pytest.param(
                False,
                "",
                "ConnectedSpa_445566",
                DeviceType.SNA,
                id="sna_standalone",
            ),
            pytest.param(False, "", "", DeviceType.UNKNOWN, id="missing_hostname"),
        ],
    )
    def test_spa_device_detection(
        self,
        sna_ready: bool,
        control_box: str,
        hostname: str,
        expected_type: DeviceType,
    ) -> None:
        """Test Spa.is_hna and Spa.device_type determination."""
        status: dict[str, object] = {
            "productVersions": {"status": {"ControlBoxFirmwareVersion": control_box}},
        }
        spa = Spa(status)
        spa.update_info(
            {
                "HOSTNAME": hostname,
                "rootTopic": "mySpaAABBCC112233",
                "SNAready": "Yes" if sna_ready else "No",
            }
        )
        assert spa.device_type is expected_type
        assert spa.is_hna is (expected_type is DeviceType.HNA)

    def test_update_info(self, status_response: dict[str, object]) -> None:
        """Test updating spa info with startup and spamodel data."""
        spa = Spa(status_response)
        spa.update_info(
            {"HOSTNAME": "new_host", "rootTopic": "new_topic", "SNAready": "Yes"}
        )
        assert spa.info.hostname == "new_host"
        assert spa.info.root_topic == "new_topic"
        assert spa.info.sna_ready is True

        spa.update_info(
            {
                "SPAModelData": {
                    "status": {
                        "brandName": "0",
                        "collectionType": "1",
                        "modelType": "4",
                        "volume": "100",
                    }
                }
            }
        )
        assert spa.info.hostname == "new_host"
        assert spa.info.brand == SpaBrand.HOTSPRING
        assert spa.info.brand_name == "HotSpring"
        assert spa.info.collection == "Limelight"
        assert spa.info.model_name == "Limelight Beam Canada"
        assert spa.info.brand_id == "0"
        assert spa.info.collection_id == "1"
        assert spa.info.model_id == "4"
        assert spa.info.volume == 100

    def test_update_info_empty(self, status_response: dict[str, object]) -> None:
        """Test update_info with empty dicts."""
        spa = Spa(status_response)
        spa.update_info({})
        assert spa.info.hostname == ""
        assert spa.info.volume == 0

        spa.update_info({"SPAModelData": {}})
        assert spa.info.hostname == ""

        spa.update_info({"SPAModelData": {"status": "string"}})
        assert spa.info.hostname == ""

    def test_update_from_dict(self, status_response: dict[str, object]) -> None:
        """Test updating an existing Spa from new data."""
        spa = Spa(status_response)
        assert spa.heater.is_on is True

        # Modify the fixture to turn heater off
        modified = status_response.copy()
        modified["heater"] = {"status": {"heater": "off", "setWaterTemperature": "98"}}
        updated = spa.update_from_dict(modified)
        assert "heater" in updated
        assert spa.heater.is_on is False
        assert spa.heater.set_temperature == 98.0

    def test_update_from_dict_empty(self, status_response: dict[str, object]) -> None:
        """Test updating with empty dict returns empty set and preserves state."""
        spa = Spa(status_response)
        updated = spa.update_from_dict({})
        assert updated == set()
        assert spa.heater.is_on is True

    def test_update_from_dict_full_reparse(
        self, status_response: dict[str, object]
    ) -> None:
        """Test full re-parsing from status response returns all updated names."""
        spa = Spa({})
        updated = spa.update_from_dict(status_response)
        assert "heater" in updated
        assert "jets" in updated
        assert "blower" in updated
        assert "light_zones" in updated
        assert "logo_light" in updated
        assert "clean_cycle" in updated
        assert "spa_lock" in updated
        assert "water_care" in updated
        assert "freshwater_iq" in updated
        assert "test_metrics" in updated
        assert "energy_savings" in updated
        assert "versions" in updated
        assert "power" in updated
        assert "system_uptime_seconds" in updated

    def test_update_from_dict_non_dict_section(
        self, status_response: dict[str, object]
    ) -> None:
        """Test that non-dict section values in response are gracefully ignored."""
        spa = Spa(status_response)
        updated = spa.update_from_dict(
            {
                "heater": "invalid",
                "JET": [1, 2, 3],
                "lights": None,
                "energySavings": 123,
                "productVersions": "bad",
            }
        )
        assert updated == set()
        assert spa.heater.is_on is True

    def test_update_from_dict_multiple_sections(
        self, status_response: dict[str, object]
    ) -> None:
        """Test updating multiple sections at once."""
        spa = Spa(status_response)
        payload: dict[str, object] = {
            "heater": {"status": {"heater": "off", "setWaterTemperature": "100"}},
            "blower": {"config": {"blower": "enable"}, "status": {"blower": "on"}},
        }
        updated = spa.update_from_dict(payload)
        assert updated == {"heater", "blower", "power"}
        assert spa.heater.is_on is False
        assert spa.blower.is_on is True

    def test_update_from_dict_product_versions_partial(
        self, status_response: dict[str, object]
    ) -> None:
        """Test partial update containing productVersions."""
        spa = Spa(status_response)
        payload: dict[str, object] = {
            "productVersions": {
                "status": {
                    "ControlBoxFirmwareVersion": "9.9.9",
                }
            }
        }
        updated = spa.update_from_dict(payload)
        assert updated == {"versions"}
        assert spa.versions.control_box == "9.9.9"
        assert spa.versions.control_panel == "HT25.1102F0"

    def test_update_from_dict_energy_savings_partial(
        self, status_response: dict[str, object]
    ) -> None:
        """Test partial update of energy savings preserves other schedules."""
        spa = Spa(status_response)
        initial_len = len(spa.energy_savings)
        assert initial_len > 0

        payload: dict[str, object] = {
            "energySavings": {
                "energySaving1": {
                    "status": {
                        "mode": "1",
                        "startHour": "10",
                        "startMinute": "30",
                        "duration": "120",
                    }
                }
            }
        }
        updated = spa.update_from_dict(payload)
        assert updated == {"energy_savings"}
        assert len(spa.energy_savings) == initial_len
        assert spa.energy_savings[1].start_hour == 10
        assert spa.energy_savings[1].duration == 120

    def test_partial_update_single_light_zone(
        self, status_response: dict[str, object]
    ) -> None:
        """Test that updating a single light zone preserves other zones."""
        spa = Spa(status_response)
        assert len(spa.light_zones) == 4
        assert spa.light_zones[1].color == LightColor.BLUE
        assert spa.light_zones[2].zone_id == 2

        # Simulate a command response containing only Zone 1
        partial_payload: dict[str, object] = {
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
        updated = spa.update_from_dict(partial_payload)
        assert updated == {"light_zones"}

        # Zone 1 should be updated to custom Cyan with intensity 4
        # while preserving is_enabled
        assert len(spa.light_zones) == 4
        assert spa.light_zones[1].intensity == 4
        assert spa.light_zones[1].color == LightColor.CUSTOM
        assert spa.light_zones[1].c_red == 0
        assert spa.light_zones[1].c_green == 255
        assert spa.light_zones[1].c_blue == 255
        assert spa.light_zones[1].rgb_state == "active"
        assert spa.light_zones[1].is_enabled is True

        # Other zones should be preserved intact
        assert spa.light_zones[2].zone_id == 2
        assert spa.light_zones[3].zone_id == 3
        assert spa.light_zones[4].zone_id == 4

    def test_partial_update_light_zone_switch_from_custom_to_preset(
        self, status_response: dict[str, object]
    ) -> None:
        """Test switching from custom RGB to a preset color resets rgb_state."""
        spa = Spa(status_response)
        # First set Zone 1 to custom RGB
        spa.update_from_dict(
            {
                "lights": {
                    "zone1": {
                        "status": {
                            "color": "custom",
                            "RGBstate": "active",
                            "cRed": 255,
                            "cGreen": 0,
                            "cBlue": 0,
                        }
                    }
                }
            }
        )
        assert spa.light_zones[1].color == LightColor.CUSTOM
        assert spa.light_zones[1].rgb_state == "active"

        # Now send a partial update setting color to GREEN without RGBstate
        spa.update_from_dict(
            {
                "lights": {
                    "zone1": {
                        "status": {
                            "color": "green",
                        }
                    }
                }
            }
        )
        assert spa.light_zones[1].color == LightColor.GREEN
        assert spa.light_zones[1].rgb_state == "inactive"

    def test_partial_update_single_jet(
        self, status_response: dict[str, object]
    ) -> None:
        """Test updating a single jet preserves other jets and omitted fields."""
        spa = Spa(status_response)
        assert len(spa.jets) == 3
        assert spa.jets[1].speed == JetSpeed.HIGH_SPEED
        initial_on_seconds = spa.jets[1].on_seconds
        assert initial_on_seconds is not None
        assert initial_on_seconds > 0

        # Simulate a command response updating JET1 to off
        # (omitting config and on_seconds)
        partial_payload: dict[str, object] = {
            "JET": {
                "JET1": {
                    "status": {
                        "speed": "off",
                    }
                }
            }
        }
        updated = spa.update_from_dict(partial_payload)
        assert updated == {"jets", "power"}

        assert len(spa.jets) == 3
        assert spa.jets[1].speed == JetSpeed.OFF
        assert spa.jets[1].is_enabled is True
        assert spa.jets[1].on_seconds == initial_on_seconds
        assert spa.jets[2].jet_id == 2
        assert spa.jets[3].jet_id == 3

    @pytest.mark.parametrize(
        "raw_runtimes",
        [
            pytest.param(
                (60475904, -1345838592, 921600, 460800),
                id="synced_with_signed_overflow",
            ),
            pytest.param((0, 0, 0, 0), id="pre_sync_all_zero"),
        ],
    )
    def test_shifted_runtime_routing(
        self,
        raw_runtimes: tuple[int, int, int, int],
        snapshot: SnapshotAssertion,
    ) -> None:
        """Test shifted runtime routing, signed overflow, and pre-sync zeros."""
        heater_hours, jet1_raw, jet2_raw, jet3_raw = raw_runtimes
        spa = Spa(
            {
                "heater": {"status": {"heater": "off", "heaterHours": heater_hours}},
                "JET": {
                    "JET1": {"status": {"speed": "off", "jet_1_ON_sec": jet1_raw}},
                    "JET2": {"status": {"speed": "off", "jet_2_ON_sec": jet2_raw}},
                    "JET3": {"status": {"speed": "off", "jet_3_ON_sec": jet3_raw}},
                },
                "blower": {"config": {"blower": "enable"}, "status": {"blower": "off"}},
            }
        )
        assert (
            spa.system_uptime_seconds,
            spa.system_uptime_hours,
            spa.jets[1].on_seconds,
            spa.jets[2].on_seconds,
            spa.jets[3].on_seconds,
            spa.blower.on_seconds,
            spa.blower.on_hours,
        ) == snapshot

    def test_partial_update_versions(self, status_response: dict[str, object]) -> None:
        """Test updating product versions partially retains cached fields."""
        spa = Spa(status_response)
        assert spa.versions.control_box == "EG25.2100K0"
        assert spa.versions.control_panel == "HT25.1102F0"

        # Update only WiFiDongleVersion
        partial_payload: dict[str, object] = {
            "productVersions": {
                "status": {
                    "WiFiDongleVersion": "NEW.123",
                }
            }
        }
        updated = spa.update_from_dict(partial_payload)
        assert updated == {"versions"}
        assert spa.versions.wifi_dongle == "NEW.123"
        # Omitted fields should retain their cached values
        assert spa.versions.control_box == "EG25.2100K0"
        assert spa.versions.control_panel == "HT25.1102F0"

    def test_versions_fwiq_sets_installed(self) -> None:
        """Test non-empty FWIQFirmwareVersion marks freshwater_iq as installed."""
        spa = Spa({})
        updated = spa.update_from_dict(
            {
                "productVersions": {
                    "status": {
                        "FWIQFirmwareVersion": "FQ24.1100N0",
                    }
                }
            }
        )
        assert updated == {"versions", "freshwater_iq"}
        assert spa.versions.fwiq == "FQ24.1100N0"
        assert spa.freshwater_iq == FreshWaterIQ(installed=True)

    def test_update_freshwater_iq_preserves_installed_when_firmware_present(
        self, fwiq_response: dict[str, object]
    ) -> None:
        """Test /getFWIQData notinstalled keeps installed=True when firmware is set."""
        spa = Spa(
            {
                "productVersions": {
                    "status": {
                        "FWIQFirmwareVersion": "FQ24.1100N0",
                    }
                }
            }
        )
        spa.update_freshwater_iq(fwiq_response)
        assert spa.freshwater_iq.installed is True
        assert spa.freshwater_iq.regional_cl_selection == "1-5ppm"

    def test_jet_dict_from_dict_case_insensitive(self) -> None:
        """Test Jet.dict_from_dict parses case-insensitive keys."""
        data: dict[str, object] = {
            "jet1": {"status": {"speed": "highSpeed"}},
            "Jet2": {"status": {"speed": "lowSpeed"}},
            "JET3": {"status": {"speed": "off"}},
        }
        jets = Jet.dict_from_dict(data)
        assert len(jets) == 3
        assert jets[1].jet_id == 1
        assert jets[1].speed == JetSpeed.HIGH_SPEED
        assert jets[2].jet_id == 2
        assert jets[2].speed == JetSpeed.LOW_SPEED
        assert jets[3].jet_id == 3
        assert jets[3].speed == JetSpeed.OFF

    def test_light_zone_dict_from_dict_case_insensitive(self) -> None:
        """Test LightZone.dict_from_dict parses case-insensitive keys."""
        data: dict[str, object] = {
            "Zone1": {"status": {"color": "BLUE", "Intensity": 3}},
            "ZONE2": {"status": {"color": "RED", "Intensity": 4}},
            "zone3": {"status": {"color": "GREEN", "Intensity": 5}},
        }
        zones = LightZone.dict_from_dict(data)
        assert len(zones) == 3
        assert zones[1].zone_id == 1
        assert zones[1].color == LightColor.BLUE
        assert zones[2].zone_id == 2
        assert zones[2].color == LightColor.RED
        assert zones[3].zone_id == 3
        assert zones[3].color == LightColor.GREEN

    def test_update_info_startup(self, startup_response: dict[str, object]) -> None:
        """Test updating spa info from startup response."""
        spa = Spa({})
        spa.update_info(startup_response)
        assert spa.info.hostname == "ConnectedSpa_112233"
        assert spa.info.sna_ready is True

    def test_update_connection_status(
        self, connect_status_response: dict[str, object]
    ) -> None:
        """Test updating connection status."""
        spa = Spa({})
        spa.update_connection_status(connect_status_response)
        assert spa.connection_status.spa_connected is True

    def test_update_diagnostics(self, debug_data_response: dict[str, object]) -> None:
        """Test updating diagnostics."""
        spa = Spa({})
        spa.update_diagnostics(debug_data_response)
        assert spa.diagnostics.spa_failure_state == SpaFailureState.OK

    def test_update_freshwater_iq(self) -> None:
        """Test updating FreshWater IQ data."""
        spa = Spa({})
        spa.update_freshwater_iq(
            {
                "waterCare": {
                    "status": {
                        "FWIQstatus": {
                            "Conductivity": 1500,
                            "ORP": 750,
                            "Chlorine": 3.5,
                            "pH": 7.4,
                            "SensorLife": 95.0,
                            "FWIQinstalled": "installed",
                        }
                    }
                }
            }
        )
        assert spa.freshwater_iq.installed is True
        assert spa.freshwater_iq.chlorine == 3.5
        assert spa.freshwater_iq.ph == 7.4

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("100", 100.0),
            ("98.5", 98.5),
            ("", None),
            (None, None),
            (102, 102.0),
            (" 97F", 97.0),
            (" 38C", 38.0),
            ("100F", 100.0),
            (" F ", None),
        ],
    )
    def test_parse_temperature(
        self, value: str | int | None, expected: float | None
    ) -> None:
        """Test temperature parsing from various input formats."""
        assert _parse_temperature(value) == expected


class TestControlResponseParsing:
    """Tests for parsing control response payloads from commands."""

    def test_heater_control_payload(self) -> None:
        """Test parsing heater control command response."""
        existing = Heater(
            set_temperature=100.0,
            heating_mode=HeatingMode.AUTO_WITH_BOOST,
            temperature_unit=TemperatureUnit.FAHRENHEIT,
        )
        # Control dict sets temp and lock
        updated = Heater.from_dict(
            {
                "control": {
                    "temperatureABS": "104",
                    "heatingMode": "heatWithBoost",
                    "temperatureLock": "on",
                }
            },
            existing=existing,
        )
        assert updated.set_temperature == 104.0
        assert updated.heating_mode == HeatingMode.HEAT_WITH_BOOST
        assert updated.heater_lock is True
        assert updated.temperature_unit == TemperatureUnit.FAHRENHEIT

    def test_heater_control_temperature_float(self) -> None:
        """Test parsing half-degree float temperature from control dict."""
        existing = Heater(
            set_temperature=38.0,
            temperature_unit=TemperatureUnit.CELSIUS,
        )
        updated = Heater.from_dict(
            {"control": {"temperatureABS": "38.5"}},
            existing=existing,
        )
        assert updated.set_temperature == 38.5
        assert updated.temperature_unit == TemperatureUnit.CELSIUS

    @pytest.mark.parametrize(
        "status_payload",
        [
            pytest.param({"heatingMode": "invalid"}, id="invalid-sentinel"),
            pytest.param(
                {
                    "heatpumpInstalled": "notinstalled",
                    "heatingMode": "heatWithBoost",
                },
                id="heatpump-notinstalled-pre-sync",
            ),
        ],
    )
    def test_heater_invalid_or_uninstalled_resets_mode(
        self, status_payload: dict[str, object]
    ) -> None:
        """Test that 'invalid' or uninstalled heat pump resets mode to UNKNOWN."""
        existing = Heater(
            heatpump_installed=True,
            heating_mode=HeatingMode.AUTO_WITH_BOOST,
        )
        updated = Heater.from_dict({"status": status_payload}, existing=existing)
        assert updated.heating_mode == HeatingMode.UNKNOWN

    def test_heater_unknown_mode_preserves_existing(self) -> None:
        """Test that 'unknown' or unparsable mode does not overwrite known mode."""
        existing = Heater(heating_mode=HeatingMode.AUTO_WITH_BOOST)
        updated = Heater.from_dict(
            {"status": {"heatingMode": "unknown"}}, existing=existing
        )
        assert updated.heating_mode == HeatingMode.AUTO_WITH_BOOST

        updated2 = Heater.from_dict(
            {"control": {"heatingMode": "nonexistent"}}, existing=existing
        )
        assert updated2.heating_mode == HeatingMode.AUTO_WITH_BOOST

    def test_heater_temperature_lock_formats(self) -> None:
        """Test parsing various truthy and falsy temperature lock formats."""
        existing = Heater(heater_lock=False)
        for val in ("on", "ON", "enable", "true", "1"):
            h = Heater.from_dict(
                {"control": {"temperatureLock": val}}, existing=existing
            )
            assert h.heater_lock is True

        for val in ("off", "OFF", "disable", "false", "0"):
            h = Heater.from_dict(
                {"control": {"temperatureLock": val}}, existing=existing
            )
            assert h.heater_lock is False

    def test_jet_control_payload(self) -> None:
        """Test parsing jet control responses."""
        jet = Jet.from_dict(1, {"control": "highSpeed"})
        assert jet.speed == JetSpeed.HIGH_SPEED

        jet2 = Jet.from_dict(2, {"control": {"speed": "lowSpeed"}})
        assert jet2.speed == JetSpeed.LOW_SPEED

        # Unknown speed preserves existing
        existing_jet = Jet(jet_id=1, speed=JetSpeed.HIGH_SPEED)
        jet_unknown = Jet.from_dict(
            1, {"control": "invalid_speed"}, existing=existing_jet
        )
        assert jet_unknown.speed == JetSpeed.HIGH_SPEED

        # Nested in control dict
        jets = Jet.dict_from_dict(
            {"control": {"JET1": {"control": "highSpeed"}, "JET2": {"control": "off"}}}
        )
        assert len(jets) == 2
        assert jets[1].speed == JetSpeed.HIGH_SPEED
        assert jets[2].speed == JetSpeed.OFF

    def test_blower_control_payload(self) -> None:
        """Test parsing blower control responses."""
        blower_on = Blower.from_dict({"control": "on"})
        assert blower_on.is_on is True

        blower_off = Blower.from_dict({"control": "off"})
        assert blower_off.is_on is False

        blower_dict = Blower.from_dict({"control": {"blower": "on"}})
        assert blower_dict.is_on is True

        # Null safety
        blower_none = Blower.from_dict({"control": {"blower": None}})
        assert blower_none.is_on is False

    def test_light_zone_control_payload(self) -> None:
        """Test parsing light zone control responses."""
        # Color, wheel, and intensity
        zone = LightZone.from_dict(
            1,
            {
                "control": {
                    "color": "BLUE",
                    "lightWheel": "loopUp",
                    "IntensityAbs": 4,
                }
            },
        )
        assert zone.color == LightColor.BLUE
        assert zone.light_wheel == LightWheelMode.LOOP_UP
        assert zone.intensity == 4
        assert zone.is_on is True

        # Intensity off
        zone_off = LightZone.from_dict(1, {"control": {"Intensity": "off"}})
        assert zone_off.intensity == 0
        assert zone_off.is_on is False

        # Intensity digit
        zone_dim = LightZone.from_dict(1, {"control": {"Intensity": "3"}})
        assert zone_dim.intensity == 3
        assert zone_dim.is_on is True

        # RGB factor
        zone_rgb = LightZone.from_dict(
            1,
            {
                "control": {
                    "rgbFactor": {"red": 128, "green": 64, "blue": 255},
                }
            },
        )
        assert zone_rgb.color == LightColor.CUSTOM
        assert zone_rgb.c_red == 128
        assert zone_rgb.c_green == 64
        assert zone_rgb.c_blue == 255
        assert zone_rgb.rgb_state == "active"

        # Nested in control dict
        zones = LightZone.dict_from_dict(
            {"control": {"Zone1": {"control": {"IntensityAbs": 2}}}}
        )
        assert len(zones) == 1
        assert zones[1].intensity == 2

    def test_logo_light_control_payload(self) -> None:
        """Test parsing logo light control responses."""
        logo = LogoLight.from_dict({"control": "brightness_level_1"})
        assert logo.brightness == BrightnessLevel.LEVEL_1

        logo_dict = LogoLight.from_dict(
            {"control": {"brightness": "brightness_level_2"}}
        )
        assert logo_dict.brightness == BrightnessLevel.LEVEL_2

    def test_clean_cycle_control_payload(self) -> None:
        """Test parsing clean cycle control responses."""
        cc = CleanCycle.from_dict({"control": "on"})
        assert cc.is_enabled is True

        cc_dict = CleanCycle.from_dict(
            {"control": {"cleanCycle": "off", "vanishingAct": "on"}}
        )
        assert cc_dict.is_enabled is False
        assert cc_dict.vanishing_act is True

        # Null safety
        cc_none = CleanCycle.from_dict(
            {"control": {"cleanCycle": None, "vanishingAct": None}}
        )
        assert cc_none.is_enabled is False
        assert cc_none.vanishing_act is False

    def test_spa_lock_control_payload(self) -> None:
        """Test parsing spa lock control responses."""
        lock = SpaLock.from_dict({"control": "on"})
        assert lock.is_locked is True

        lock_dict = SpaLock.from_dict({"control": {"spaLock": "off"}})
        assert lock_dict.is_locked is False

        # Null safety
        lock_none = SpaLock.from_dict({"control": {"spaLock": None}})
        assert lock_none.is_locked is False

    def test_spa_update_from_dict_control_payload(self) -> None:
        """Test full Spa model update from POST /spaManager response payloads."""
        spa = Spa(
            {
                "heater": {
                    "status": {
                        "setWaterTemperature": "100F",
                        "heatingMode": "invalid",
                    }
                },
                "JET": {"JET1": {"status": {"speed": "off"}}},
                "lights": {"zone1": {"status": {"color": "RED", "Intensity": 0}}},
            }
        )
        assert spa.heater.set_temperature == 100.0
        assert spa.heater.heating_mode == HeatingMode.UNKNOWN

        # Partial heater control echo
        updated = spa.update_from_dict(
            {"heater": {"control": {"temperatureABS": "104"}}}
        )
        assert "heater" in updated
        assert spa.heater.set_temperature == 104.0
        assert spa.heater.heating_mode == HeatingMode.UNKNOWN

        # Partial jet control echo
        updated_jet = spa.update_from_dict(
            {"JET": {"control": {"JET1": {"control": "highSpeed"}}}}
        )
        assert "jets" in updated_jet
        assert spa.jets[1].speed == JetSpeed.HIGH_SPEED

        # Partial light control echo
        updated_light = spa.update_from_dict(
            {"lights": {"control": {"Zone1": {"control": {"color": "BLUE"}}}}}
        )
        assert "light_zones" in updated_light
        assert spa.light_zones[1].color == LightColor.BLUE

        # Partial waterCare control echo
        updated_wc = spa.update_from_dict(
            {"waterCare": {"control": {"level": "5", "boost": "on"}}}
        )
        assert "water_care" in updated_wc
        assert spa.water_care.level == 5
        assert spa.water_care.boost_active is True

        # Partial waterCare config echo
        updated_wc_cfg = spa.update_from_dict(
            {"waterCare": {"config": {"saltSystemPowerA": "enable"}}}
        )
        assert "water_care" in updated_wc_cfg
        assert spa.water_care.system_enabled is True

        # Partial cleanCycleTimer echo
        updated_timer = spa.update_from_dict(
            {
                "cleanCycleTimer": {
                    "cleanTimer": "enable",
                    "startHour": 18,
                    "startMinute": 30,
                }
            }
        )
        assert "clean_cycle" in updated_timer
        assert spa.clean_cycle.clean_timer_enabled is True
        assert spa.clean_cycle.start_hour == 18
        assert spa.clean_cycle.start_minute == 30

        # Partial energySavings echo
        updated_es = spa.update_from_dict(
            {
                "energySavings": {
                    "energySaving1": {
                        "control": {
                            "mode": "on",
                            "startHour": "14",
                            "startMinute": "0",
                            "duration": "4",
                        }
                    }
                }
            }
        )
        assert "energy_savings" in updated_es
        assert spa.energy_savings[1].is_enabled is True
        assert spa.energy_savings[1].start_hour == 14
        assert spa.energy_savings[1].duration == 4
