"""DVRIP client against the fake camera."""
import pytest

from custom_components.lorex_dvrip.dvrip import DVRIPAuthError, DVRIPClient, DVRIPError, dahua8

from .conftest import PASSWORD, USER


def test_dahua8_known_value():
    # well-known Dahua legacy hash of "admin"
    assert dahua8("admin") == "6QNMIQGe"


async def test_login_and_call(cam):
    c = DVRIPClient("127.0.0.1", cam.port, USER, PASSWORD)
    await c.connect()
    assert c.connected and c.session == 1001
    r = await c.call("magicBox.getDeviceType")
    assert r["params"]["type"] == "W462AQC"
    await c.keep_alive()
    assert cam.keepalives == 1 and c.connected
    await c.close()
    assert not c.connected


async def test_bad_password_single_attempt(cam):
    c = DVRIPClient("127.0.0.1", cam.port, USER, "wrong")
    with pytest.raises(DVRIPAuthError):
        await c.connect()
    assert cam.bad_logins == 1


async def test_dropped_connection_fails_calls(cam):
    c = DVRIPClient("127.0.0.1", cam.port, USER, PASSWORD)
    await c.connect()
    cam.drop_all()
    with pytest.raises(DVRIPError):
        for _ in range(3):
            await c.call("global.keepAlive", timeout=1)
    assert not c.connected
