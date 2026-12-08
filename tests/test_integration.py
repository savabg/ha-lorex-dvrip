"""Config flow and entities against the fake camera."""
from __future__ import annotations

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lorex_dvrip.const import DOMAIN

from .conftest import PASSWORD, SERIAL, USER

DEV = "lorex_w462aqc"


def _data(cam, pw=PASSWORD):
    return {CONF_HOST: "127.0.0.1", CONF_PORT: cam.port, CONF_USERNAME: USER, CONF_PASSWORD: pw}


async def _setup(hass: HomeAssistant, cam, pw=PASSWORD) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERIAL, title="Lorex W462AQC", data=_data(cam, pw))
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _press(hass, key):
    await hass.services.async_call("button", "press", {"entity_id": f"button.{DEV}_{key}"}, blocking=True)


async def test_flow_creates_entry(hass: HomeAssistant, cam) -> None:
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], _data(cam))
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["title"] == "Lorex W462AQC"
    assert r["result"].unique_id == SERIAL
    await hass.async_block_till_done()


async def test_flow_invalid_auth_one_attempt(hass: HomeAssistant, cam) -> None:
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], _data(cam, "nope"))
    assert r["errors"] == {"base": "invalid_auth"}
    assert cam.bad_logins == 1


async def test_flow_cannot_connect(hass: HomeAssistant, cam) -> None:
    await cam.stop()
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], _data(cam))
    assert r["errors"] == {"base": "cannot_connect"}


async def test_entities_and_ptz(hass: HomeAssistant, cam) -> None:
    entry = await _setup(hass, cam)
    assert entry.state is ConfigEntryState.LOADED
    assert cam.logins == 1  # one persistent session
    assert hass.states.get(f"switch.{DEV}_privacy_mode").state == "off"
    zone = hass.states.get(f"select.{DEV}_zone")
    assert zone.attributes["options"] == ["Home"] and zone.state == "Home"
    assert float(hass.states.get(f"number.{DEV}_pan_position").state) == 0.0267

    await _press(hass, "pan_right")
    assert cam.moves[-1] == [0.0767, -0.1367]
    assert hass.states.get(f"select.{DEV}_zone").state == "unknown"
    await _press(hass, "tilt_up")
    assert cam.moves[-1] == [0.0767, -0.0867]

    await hass.services.async_call(DOMAIN, "save_zone", {"name": "Right Side"},
                                   target={"entity_id": f"select.{DEV}_zone"}, blocking=True)
    zone = hass.states.get(f"select.{DEV}_zone")
    assert zone.attributes["options"] == ["Home", "Right Side"] and zone.state == "Right Side"

    await _press(hass, "home_view")
    assert cam.moves[-1] == [0.0267, -0.1367]
    await hass.services.async_call("select", "select_option",
                                   {"entity_id": f"select.{DEV}_zone", "option": "Right Side"}, blocking=True)
    assert cam.moves[-1] == [0.0767, -0.0867]

    await hass.services.async_call("number", "set_value",
                                   {"entity_id": f"number.{DEV}_pan_position", "value": -0.3}, blocking=True)
    assert cam.moves[-1] == [-0.3, -0.0867]
    await hass.services.async_call(DOMAIN, "move_to", {"x": 5, "y": -0.1},
                                   target={"entity_id": f"select.{DEV}_zone"}, blocking=True)
    assert cam.moves[-1] == [1.0, -0.1]  # clamped
    assert cam.logins == 1


async def test_privacy_and_resync(hass: HomeAssistant, cam) -> None:
    await _setup(hass, cam)
    sw = f"switch.{DEV}_privacy_mode"
    await hass.services.async_call("switch", "turn_on", {"entity_id": sw}, blocking=True)
    assert cam.privacy and hass.states.get(sw).state == "on"
    await hass.services.async_call("switch", "turn_off", {"entity_id": sw}, blocking=True)
    assert not cam.privacy and hass.states.get(sw).state == "off"

    # someone moved the camera from the Lorex app: resync reads the real spot
    cam.position = [-0.2, 0.1]
    from unittest.mock import patch
    with patch("custom_components.lorex_dvrip.coordinator.RESYNC_DELAY", 0):
        await _press(hass, "resync_position")
    assert float(hass.states.get(f"number.{DEV}_pan_position").state) == -0.2
    assert float(hass.states.get(f"number.{DEV}_tilt_position").state) == 0.1


async def test_reconnects_after_drop(hass: HomeAssistant, cam) -> None:
    await _setup(hass, cam)
    cam.drop_all()
    await hass.async_block_till_done()
    await _press(hass, "pan_left")
    assert cam.moves[-1] == [-0.0233, -0.1367]
    assert cam.logins == 2


async def test_bad_password_starts_reauth_without_retrying(hass: HomeAssistant, cam) -> None:
    entry = await _setup(hass, cam, pw="old-password")
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert cam.bad_logins == 1
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == ["reauth"]

    r = await hass.config_entries.flow.async_configure(flows[0]["flow_id"],
                                                       {CONF_USERNAME: USER, CONF_PASSWORD: PASSWORD})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert cam.bad_logins == 1


async def test_zones_persist(hass: HomeAssistant, cam, hass_storage) -> None:
    entry = await _setup(hass, cam)
    await hass.services.async_call(DOMAIN, "save_zone", {"name": "Desk"},
                                   target={"entity_id": f"select.{DEV}_zone"}, blocking=True)
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    assert "Desk" in stored["zones"]
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert "Desk" in hass.states.get(f"select.{DEV}_zone").attributes["options"]


async def test_settings(hass: HomeAssistant, cam) -> None:
    await _setup(hass, cam)
    assert hass.states.get(f"switch.{DEV}_motion_detection").state == "on"
    assert hass.states.get(f"switch.{DEV}_flip_image").state == "on"
    assert float(hass.states.get(f"number.{DEV}_motion_sensitivity").state) == 3
    assert hass.states.get(f"select.{DEV}_person_detection_sensitivity").state == "high"
    assert hass.states.get(f"select.{DEV}_day_night_mode").state == "auto"

    await hass.services.async_call("switch", "turn_off", {"entity_id": f"switch.{DEV}_person_detection"}, blocking=True)
    assert cam.config["SmartMotionDetect"] == {"Enable": False, "Sensitivity": "High",
                                               "ObjectTypes": {"Human": True, "Vehicle": False}}  # rest kept
    await hass.services.async_call("switch", "turn_off", {"entity_id": f"switch.{DEV}_mirror_image"}, blocking=True)
    assert cam.config["VideoImageControl"]["Mirror"] is False and cam.config["VideoImageControl"]["Flip"] is True
    await hass.services.async_call("number", "set_value",
                                   {"entity_id": f"number.{DEV}_motion_sensitivity", "value": 5}, blocking=True)
    assert cam.config["MotionDetect"]["Level"] == 5 and cam.config["MotionDetect"]["EventHandler"] == {"RecordEnable": True}
    await hass.services.async_call("select", "select_option",
                                   {"entity_id": f"select.{DEV}_day_night_mode", "option": "color"}, blocking=True)
    assert [p["Mode"] for p in cam.config["VideoInDayNight"]] == ["Color"] * 3
    assert hass.states.get(f"select.{DEV}_day_night_mode").state == "color"
    assert hass.states.get(f"switch.{DEV}_privacy_mode").state == "off"  # privacy state kept


async def test_missing_sections_are_skipped(hass: HomeAssistant, cam) -> None:
    del cam.config["VideoInDayNight"]
    del cam.config["SmartMotionDetect"]
    await _setup(hass, cam)
    assert hass.states.get(f"select.{DEV}_day_night_mode") is None
    assert hass.states.get(f"switch.{DEV}_person_detection") is None
    assert hass.states.get(f"switch.{DEV}_motion_detection").state == "on"


async def test_events(hass: HomeAssistant, cam) -> None:
    await _setup(hass, cam)
    motion, person = f"binary_sensor.{DEV}_motion", f"binary_sensor.{DEV}_person_detected"
    assert hass.states.get(motion).state == "off" and hass.states.get(person).state == "off"
    await cam.push_event("SmartMotionHuman", "Start")
    await hass.async_block_till_done()
    assert hass.states.get(motion).state == "on" and hass.states.get(person).state == "on"
    await cam.push_event("SmartMotionHuman", "Stop")
    await hass.async_block_till_done()
    assert hass.states.get(motion).state == "off" and hass.states.get(person).state == "off"
    await cam.push_event("VideoMotion", "Start")
    await cam.push_event("AudioMutation", "Start")  # ignored
    await hass.async_block_till_done()
    assert hass.states.get(motion).state == "on" and hass.states.get(person).state == "off"


async def test_event_auto_off_without_stop(hass: HomeAssistant, cam) -> None:
    from datetime import timedelta
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed
    await _setup(hass, cam)
    await cam.push_event("SmartMotionHuman", "Start")
    await hass.async_block_till_done()
    assert hass.states.get(f"binary_sensor.{DEV}_person_detected").state == "on"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=125))
    await hass.async_block_till_done()
    assert hass.states.get(f"binary_sensor.{DEV}_person_detected").state == "off"


async def test_events_resubscribe_after_reconnect(hass: HomeAssistant, cam) -> None:
    entry = await _setup(hass, cam)
    cam.drop_all()
    await hass.async_block_till_done()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert cam.logins == 2 and len(cam.subscribers) == 1
    await cam.push_event("SmartMotionHuman", "Start")
    await hass.async_block_till_done()
    assert hass.states.get(f"binary_sensor.{DEV}_person_detected").state == "on"


async def test_zone_editing_from_dashboard(hass: HomeAssistant, cam) -> None:
    await _setup(hass, cam)
    zone, name = f"select.{DEV}_zone", f"text.{DEV}_zone_name"
    await _press(hass, "pan_right")
    await hass.services.async_call("text", "set_value", {"entity_id": name, "value": " Cat tree "}, blocking=True)
    assert hass.states.get(name).state == "Cat tree"
    await _press(hass, "save_zone")
    st = hass.states.get(zone)
    assert st.attributes["options"] == ["Home", "Cat tree"] and st.state == "Cat tree"

    # same name again = update that zone
    await _press(hass, "tilt_up")
    await _press(hass, "save_zone")
    await _press(hass, "home_view")
    await hass.services.async_call("select", "select_option", {"entity_id": zone, "option": "Cat tree"}, blocking=True)
    assert cam.moves[-1] == [0.0767, -0.0867]

    await _press(hass, "delete_zone")
    assert hass.states.get(zone).attributes["options"] == ["Home"]

    import pytest
    from homeassistant.exceptions import HomeAssistantError
    await _press(hass, "home_view")
    with pytest.raises(HomeAssistantError, match="Home can't be deleted"):
        await _press(hass, "delete_zone")
    await _press(hass, "pan_left")
    with pytest.raises(HomeAssistantError, match="isn't at a saved zone"):
        await _press(hass, "delete_zone")
    await hass.services.async_call("text", "set_value", {"entity_id": name, "value": ""}, blocking=True)
    with pytest.raises(HomeAssistantError, match="Type a name"):
        await _press(hass, "save_zone")
