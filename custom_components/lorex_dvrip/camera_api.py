"""Lorex / Dahua camera operations on top of a DVRIP session. No Home Assistant imports.

Tested on a Lorex W462AQC (Wi-Fi pan/tilt indoor camera, firmware 2.800, DVRIP on 35000).

- Privacy mode = config section LeLensMask {Enable, LastPosition[x, y, z]}. With it on
  the lens turns away and the stream carries no video. LastPosition holds the
  position from just before privacy was switched on; switching it off returns there.
- Pan/tilt: ptz.moveAbsolutely {position: [x, y, 0]}; +x = right, +y = up, range -1..1.
  The camera cannot report its current position, so callers track it.
- Presets (GotoPreset/SetPreset) are accepted but ignored by the W462AQC.
"""
from __future__ import annotations

from dataclasses import dataclass

from .dvrip import DVRIPClient


@dataclass
class DeviceInfo:
    serial: str
    model: str
    firmware: str
    vendor: str


def clamp(v: float) -> float:
    return round(max(-1.0, min(1.0, float(v))), 4)


class LorexCamera:
    def __init__(self, client: DVRIPClient) -> None:
        self.client = client
        self._ptz_obj: int | None = None
        self._ptz_session: int | None = None

    async def device_info(self) -> DeviceInfo:
        c = self.client
        sn = (await c.call("magicBox.getSerialNo"))["params"]["sn"]
        model = (await c.call("magicBox.getDeviceType"))["params"]["type"]
        ver = (await c.call("magicBox.getSoftwareVersion"))["params"]["version"]
        try:
            vendor = (await c.call("magicBox.getProductDefinition", {"name": "Vendor"}))["params"]["definition"]
        except Exception:  # noqa: BLE001 - optional
            vendor = "Lorex"
        return DeviceInfo(serial=sn, model=model, firmware=ver.get("Version", ""), vendor=vendor)

    async def lens_mask(self) -> dict:
        r = await self.client.call("configManager.getConfig", {"name": "LeLensMask", "channel": 0})
        return r["params"]["table"]

    async def set_privacy(self, on: bool) -> dict:
        """Switch privacy mode; returns the new LeLensMask table."""
        table = await self.lens_mask()
        table["Enable"] = bool(on)
        await self.client.call(
            "configManager.setConfig", {"name": "LeLensMask", "table": table, "channel": 0}
        )
        return await self.lens_mask()

    async def _ptz(self) -> int:
        # the PTZ object id belongs to the login session
        if self._ptz_obj is None or self._ptz_session != self.client.session:
            r = await self.client.call("ptz.factory.instance", {"channel": 0})
            self._ptz_obj, self._ptz_session = r["result"], self.client.session
        return self._ptz_obj

    async def move_to(self, x: float, y: float) -> tuple[float, float]:
        x, y = clamp(x), clamp(y)
        await self.client.call(
            "ptz.moveAbsolutely", {"position": [x, y, 0], "speed": [1, 1, 1]}, await self._ptz()
        )
        return x, y
