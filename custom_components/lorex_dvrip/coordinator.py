"""One persistent DVRIP session per camera, plus tracked PTZ position and zones."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging
import time
from typing import Any, TypeVar

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .camera_api import SETTINGS_SECTIONS, DeviceInfo, LorexCamera, clamp
from .const import (
    CONF_STEP,
    DEFAULT_STEP,
    DOMAIN,
    EVENT_MAX_ON,
    HOME_ZONE,
    KEEPALIVE_INTERVAL,
    MOTION_CODES,
    PERSON_CODE,
    POLL_INTERVAL,
    POSITION_MATCH,
    PULSE_ON,
    RECONNECT_BACKOFF,
    RESYNC_DELAY,
)
from .dvrip import DVRIPAuthError, DVRIPCallError, DVRIPClient, DVRIPError

_LOGGER = logging.getLogger(__name__)
T = TypeVar("T")

type LorexConfigEntry = ConfigEntry[LorexCoordinator]

DIRECTIONS = {"left": (-1, 0), "right": (1, 0), "up": (0, 1), "down": (0, -1)}


class LorexCoordinator(DataUpdateCoordinator[dict]):
    """data = {"privacy": bool, "last_position": [x, y]}; position/zones are attributes."""

    def __init__(self, hass: HomeAssistant, entry: LorexConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"Lorex {entry.data[CONF_HOST]}",
                         update_interval=POLL_INTERVAL)
        self.client = DVRIPClient(entry.data[CONF_HOST], entry.data[CONF_PORT],
                                  entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD])
        self.camera = LorexCamera(self.client)
        self.info: DeviceInfo | None = None
        self.store: Store[dict] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.position: tuple[float, float] | None = None
        self.zones: dict[str, list[float]] = {}
        self._lock = asyncio.Lock()
        self._last_attempt = 0.0
        self._auth_failed = False
        self._unsub_keepalive: Callable[[], None] | None = None
        self._unsupported: set[str] = set()
        self._active: dict[str, CALLBACK_TYPE] = {}
        self.zone_name = ""  # typed in the Zone name text entity  # active event code -> auto-off timer
        self._stopping = False
        self.client.on_notify = self._on_notify
        self.client.on_disconnect = self._on_disconnect

    # ---------- connection ----------
    async def _ensure_connected(self) -> None:
        if self.client.connected:
            return
        if self._auth_failed:
            raise ConfigEntryAuthFailed("camera rejected the credentials")
        wait = RECONNECT_BACKOFF - (time.monotonic() - self._last_attempt)
        if self._last_attempt and wait > 0:
            raise DVRIPError(f"reconnect to {self.client.host} in {wait:.0f} s")
        self._last_attempt = time.monotonic()
        try:
            await self.client.connect()
        except DVRIPAuthError as err:
            # never retry: repeated failures lock the account for ~30 min
            self._auth_failed = True
            raise ConfigEntryAuthFailed(str(err)) from err
        self._last_attempt = 0.0
        _LOGGER.debug("Logged in to %s (session %s)", self.client.host, self.client.session)
        try:  # events arrive on this session as client.notifyEventStream
            await self.client.call("eventManager.attach", {"codes": ["All"]})
        except DVRIPError as err:
            _LOGGER.warning("Camera %s: event subscription failed: %s", self.client.host, err)

    async def _run(self, op: Callable[[], Awaitable[T]]) -> T:
        """Run op on a live session; one reconnect if the session had dropped."""
        async with self._lock:
            await self._ensure_connected()
            try:
                return await op()
            except DVRIPError as err:
                if self.client.connected or isinstance(err, DVRIPAuthError):
                    raise
                self._last_attempt = 0.0  # session dropped: log in again right away
                await self._ensure_connected()
                return await op()

    async def async_start(self) -> None:
        stored = await self.store.async_load() or {}
        self.zones = stored.get("zones", {})
        if pos := stored.get("position"):
            self.position = (pos[0], pos[1])
        await self.async_config_entry_first_refresh()
        self.info = await self._run(self.camera.device_info)
        if self.position is None:  # first run: start from the camera's last known spot
            lp = self.data["last_position"]
            self.position = (clamp(lp[0]), clamp(lp[1]))
            self.zones.setdefault(HOME_ZONE, list(self.position))
            self._save()
        self._unsub_keepalive = async_track_time_interval(
            self.hass, self._keepalive, KEEPALIVE_INTERVAL, cancel_on_shutdown=True
        )

    async def _keepalive(self, _now=None) -> None:
        if not self.client.connected or self._lock.locked():
            return
        try:
            await self.client.keep_alive()
        except DVRIPError as err:
            _LOGGER.debug("keepalive to %s failed: %s", self.client.host, err)

    # ---------- events ----------
    @property
    def events(self) -> dict[str, bool]:
        return {"motion": bool(self._active), "person": PERSON_CODE in self._active}

    @callback
    def _on_notify(self, method: str, params: dict) -> None:
        if method != "client.notifyEventStream":
            return
        changed = False
        for ev in params.get("eventList") or []:
            code, action = ev.get("Code"), ev.get("Action")
            if code not in MOTION_CODES:
                continue
            if action in ("Start", "Pulse"):
                self._start(code, PULSE_ON if action == "Pulse" else EVENT_MAX_ON)
                changed = True
            elif action == "Stop":
                changed |= self._stop(code)
        if changed:
            self.async_update_listeners()

    @callback
    def _start(self, code: str, auto_off: float) -> None:
        self._stop(code)

        @callback
        def _expire(_now) -> None:  # camera never sent Stop
            if self._active.pop(code, None) is not None:
                self.async_update_listeners()

        self._active[code] = async_call_later(self.hass, auto_off, _expire)

    @callback
    def _stop(self, code: str) -> bool:
        if (cancel := self._active.pop(code, None)) is None:
            return False
        cancel()
        return True

    @callback
    def _on_disconnect(self) -> None:
        if self._stopping:
            return
        for code in list(self._active):
            self._stop(code)
        self.async_update_listeners()
        # log in again soon so events keep flowing (backoff still applies)
        self.hass.async_create_task(self.async_request_refresh())

    async def async_stop(self) -> None:
        self._stopping = True
        for code in list(self._active):
            self._stop(code)
        if self._unsub_keepalive:
            self._unsub_keepalive()
            self._unsub_keepalive = None
        if self.position is not None:
            await self.store.async_save(self._stored())  # flush a pending delayed save
        await self.client.close()

    async def _read_all(self) -> dict:
        table = await self.camera.lens_mask()
        config: dict[str, Any] = {}
        for name in SETTINGS_SECTIONS:
            if name in self._unsupported:
                continue
            try:
                config[name] = await self.camera.get_config(name)
            except DVRIPCallError:
                self._unsupported.add(name)  # this model doesn't have it
        return {"privacy": bool(table.get("Enable")),
                "last_position": list(table.get("LastPosition", [0, 0, 0]))[:2],
                "config": config}

    async def _async_update_data(self) -> dict:
        try:
            return await self._run(self._read_all)
        except DVRIPError as err:
            raise UpdateFailed(str(err)) from err

    # ---------- state helpers ----------
    def _stored(self) -> dict:
        return {"position": list(self.position) if self.position else None, "zones": self.zones}

    @callback
    def _save(self) -> None:
        self.store.async_delay_save(self._stored, 1)

    @property
    def step(self) -> float:
        return float(self.config_entry.options.get(CONF_STEP, DEFAULT_STEP))

    def current_zone(self) -> str | None:
        if self.position is None:
            return None
        for name, (x, y) in self.zones.items():
            if abs(x - self.position[0]) < POSITION_MATCH and abs(y - self.position[1]) < POSITION_MATCH:
                return name
        return None

    async def _call(self, op: Callable[[], Awaitable[T]]) -> T:
        try:
            return await self._run(op)
        except ConfigEntryAuthFailed:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError("Camera rejected the credentials; re-authenticate the integration")
        except DVRIPError as err:
            raise HomeAssistantError(f"Camera {self.client.host}: {err}") from err

    # ---------- actions ----------
    async def async_move_to(self, x: float, y: float) -> None:
        pos = await self._call(lambda: self.camera.move_to(x, y))
        self.position = pos
        self._save()
        self.async_update_listeners()

    async def async_step(self, direction: str, step: float | None = None) -> None:
        dx, dy = DIRECTIONS[direction]
        s = self.step if step is None else step
        x, y = self.position or (0.0, 0.0)
        await self.async_move_to(x + dx * s, y + dy * s)

    async def async_goto_zone(self, name: str) -> None:
        if name not in self.zones:
            raise HomeAssistantError(f"Unknown zone {name!r}; zones: {', '.join(self.zones) or 'none'}")
        x, y = self.zones[name]
        await self.async_move_to(x, y)

    async def async_save_zone(self, name: str) -> None:
        name = name.strip()
        if not name:
            raise HomeAssistantError("Zone name is empty")
        if self.position is None:
            raise HomeAssistantError("Position unknown; run Resync position first")
        self.zones[name] = list(self.position)
        self._save()
        self.async_update_listeners()

    async def async_save_named_zone(self) -> None:
        """Save the current view under the name typed in the Zone name entity."""
        if not self.zone_name.strip():
            raise HomeAssistantError("Type a name in Zone name first")
        await self.async_save_zone(self.zone_name)

    async def async_delete_current_zone(self) -> None:
        """Delete the zone the camera is pointing at (pick it in Zone first)."""
        name = self.current_zone()
        if name is None:
            raise HomeAssistantError("The camera isn't at a saved zone; pick the zone to delete first")
        await self.async_delete_zone(name)

    async def async_delete_zone(self, name: str) -> None:
        if name == HOME_ZONE:
            raise HomeAssistantError("Home can't be deleted; aim the camera and save Home again to change it")
        if self.zones.pop(name, None) is None:
            raise HomeAssistantError(f"Unknown zone {name!r}")
        self._save()
        self.async_update_listeners()

    async def async_set_privacy(self, on: bool) -> None:
        table = await self._call(lambda: self.camera.set_privacy(on))
        lp = list(table.get("LastPosition", [0, 0, 0]))[:2]
        if not on:  # the camera returns to LastPosition
            self.position = (clamp(lp[0]), clamp(lp[1]))
            self._save()
        self.async_set_updated_data(
            {**(self.data or {}), "privacy": bool(table.get("Enable")), "last_position": lp})

    def config(self, section: str) -> Any:
        return ((self.data or {}).get("config") or {}).get(section)

    async def async_update_config(self, section: str, mutate: Callable[[Any], None]) -> None:
        new = await self._call(lambda: self.camera.update_config(section, mutate))
        data = dict(self.data or {})
        data["config"] = {**data.get("config", {}), section: new}
        self.async_set_updated_data(data)

    async def async_resync(self) -> None:
        """Read the real position: privacy on stores it, privacy off returns there (~10 s, no video)."""
        if self.data and self.data.get("privacy"):
            await self.async_set_privacy(False)  # off returns to the stored position
            return
        await self.async_set_privacy(True)
        await asyncio.sleep(RESYNC_DELAY)
        await self.async_set_privacy(False)
