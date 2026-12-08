"""A fake Lorex camera speaking DVRIP on a local TCP port."""
from __future__ import annotations

import asyncio
import json
import struct

import pytest

from custom_components.lorex_dvrip.dvrip import login_hash

pytest_plugins = "pytest_homeassistant_custom_component"

USER, PASSWORD, SERIAL = "admin", "s3cret-pass", "TEST000123"


class FakeCamera:
    realm, rnd = "Login to 0123456789ABCDEF", "987654321"

    def __init__(self) -> None:
        self.privacy = False
        self.position = [0.0267, -0.1367]
        self.last_position = [0.0267, -0.1367, 0.0]
        self.moves: list[list[float]] = []
        self.logins = self.bad_logins = self.keepalives = 0
        self.calls: list[str] = []
        self.config = {
            "MotionDetect": {"Enable": True, "Level": 3, "EventHandler": {"RecordEnable": True}},
            "SmartMotionDetect": {"Enable": True, "Sensitivity": "High", "ObjectTypes": {"Human": True, "Vehicle": False}},
            "VideoImageControl": {"Mirror": True, "Flip": True, "Freeze": False, "Rotate90": 0, "Stable": 0},
            "VideoInDayNight": [{"Delay": 6, "Mode": "Brightness", "Sensitivity": 2, "Type": "Mechanism"} for _ in range(3)],
        }
        self.writers: list[asyncio.StreamWriter] = []
        self.subscribers: dict[asyncio.StreamWriter, tuple[int, int]] = {}  # writer -> (attach id, session)
        self.server: asyncio.base_events.Server | None = None
        self.port = 0

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._client, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        self.drop_all()
        if self.server:
            self.server.close()
            await self.server.wait_closed()

    def drop_all(self) -> None:
        for w in self.writers:
            w.close()
        self.writers.clear()
        self.subscribers.clear()

    async def push_event(self, code: str, action: str) -> None:
        """Send client.notifyEventStream to every subscribed session (like the W462AQC)."""
        for w, (attach_id, session) in list(self.subscribers.items()):
            msg = {"id": attach_id, "method": "client.notifyEventStream", "session": session,
                   "params": {"SID": 1, "eventList": [{"Code": code, "Action": action, "Index": 0,
                                                       "Data": {"Name": "IPC"}}]}}
            data = (json.dumps(msg) + "\n\0").encode()
            hdr = bytearray(32)
            hdr[0], hdr[3] = 0xF6, 0x78
            struct.pack_into("<I", hdr, 4, len(data))
            struct.pack_into("<I", hdr, 16, len(data))
            w.write(bytes(hdr) + data)
            await w.drain()
        await asyncio.sleep(0.05)

    @staticmethod
    async def _read(reader):
        hdr = await reader.readexactly(32)
        (n,) = struct.unpack_from("<I", hdr, 4)
        return hdr, await reader.readexactly(n)

    @staticmethod
    def _bin(kind: int, body: bytes = b"", code: int = 0, session: int = 0) -> bytes:
        hdr = bytearray(32)
        hdr[0] = kind
        struct.pack_into("<I", hdr, 4, len(body))
        hdr[8] = code
        struct.pack_into("<I", hdr, 16, session)
        return bytes(hdr) + body

    async def _client(self, reader, writer) -> None:
        self.writers.append(writer)
        try:
            await self._read(reader)  # login step 1
            writer.write(self._bin(0xB0, f"Realm:{self.realm}\r\nRandom:{self.rnd}\r\n".encode()))
            _, cred = await self._read(reader)
            if cred.decode() != login_hash(USER, PASSWORD, self.realm, self.rnd):
                self.bad_logins += 1
                writer.write(self._bin(0xB0, code=1))
                await writer.drain()
                writer.close()
                return
            self.logins += 1
            session = 1000 + self.logins
            writer.write(self._bin(0xB0, b"MediaEncrypt:2", session=session))
            while True:
                hdr, body = await self._read(reader)
                if hdr[0] == 0xA1:
                    self.keepalives += 1
                    writer.write(self._bin(0xB1))
                    continue
                msg = json.loads(body.rstrip(b"\0\n").decode())
                assert msg["session"] == session
                if msg["method"] == "eventManager.attach":
                    self.subscribers[writer] = (msg["id"], session)
                reply = {"id": msg["id"], "session": session, **self._dispatch(msg)}
                data = (json.dumps(reply) + "\n\0").encode()
                rh = bytearray(32)
                rh[0], rh[3] = 0xF6, 0x78
                struct.pack_into("<I", rh, 4, len(data))
                struct.pack_into("<I", rh, 8, msg["id"])
                struct.pack_into("<I", rh, 16, len(data))
                writer.write(bytes(rh) + data)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    def _dispatch(self, msg: dict) -> dict:
        m, prm = msg["method"], msg.get("params") or {}
        self.calls.append(m)
        ok = lambda params=None: {"result": True, "params": params}  # noqa: E731
        if m == "magicBox.getSerialNo":
            return ok({"sn": SERIAL})
        if m == "magicBox.getDeviceType":
            return ok({"type": "W462AQC"})
        if m == "magicBox.getSoftwareVersion":
            return ok({"version": {"Version": "2.800.020000000.11.R"}})
        if m == "magicBox.getProductDefinition":
            return ok({"definition": "Lorex"})
        if m == "eventManager.attach":
            return ok({"SID": 1})
        if m in ("global.keepAlive", "global.logout"):
            return ok({"timeout": 60})
        if m == "configManager.getConfig" and prm.get("name") == "LeLensMask":
            return ok({"table": {"Enable": self.privacy, "LastPosition": list(self.last_position)}})
        if m == "configManager.setConfig" and prm.get("name") == "LeLensMask":
            on = prm["table"]["Enable"]
            if on and not self.privacy:
                self.last_position = [*self.position, 0.0]
            if not on and self.privacy:
                self.position = self.last_position[:2]
            self.privacy = on
            return ok()
        if m == "configManager.getConfig" and prm.get("name") in self.config:
            return ok({"table": json.loads(json.dumps(self.config[prm["name"]]))})
        if m == "configManager.setConfig" and prm.get("name") in self.config:
            self.config[prm["name"]] = prm["table"]
            return ok()
        if m == "ptz.factory.instance":
            return {"result": 77, "params": None}
        if m == "ptz.moveAbsolutely":
            assert msg.get("object") == 77
            self.position = prm["position"][:2]
            self.moves.append(self.position)
            return ok()
        return {"result": False, "error": {"code": 268632064, "message": "InterfaceNotFound"}}


@pytest.fixture(autouse=True)
def auto_enable(enable_custom_integrations):
    yield


@pytest.fixture
async def cam(socket_enabled):
    c = FakeCamera()
    await c.start()
    yield c
    await c.stop()
