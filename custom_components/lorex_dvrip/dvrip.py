"""Async Dahua DVRIP client (the binary TCP protocol ConfigTool and the Lorex app use).

No Home Assistant imports.

Every message is a 32-byte little-endian header plus a body.

Login, two steps:
  1. a0 05 00 60, [24:32] = 04 02 00 01 00 00 a1 aa, no body
     -> b0 reply, body "Realm:Login to <id>\\r\\nRandom:<n>\\r\\n"
  2. same header with [4:8] = body length, [24:32] = 04 02 00 08 00 00 a1 aa,
     body "user&&" + H1 + H2 (uppercase hex):
       H1 = MD5(user:random:MD5(user:realm:pass))
       H2 = MD5(user:random:dahua8(pass))
     -> b0 reply, [8] == 0 on success, session id at [16:20].

JSON-RPC: header f6, [4:8] = body length, [8:12] = request id, [16:20] = body
length, [24:28] = session; body = JSON + "\\n\\0". Replies use the same header.

Sessions end 60 s after login unless the client sends the binary keepalive: a
32-byte header that is all zeros except byte 0 = 0xa1 (the camera answers 0xb1).
JSON calls, including global.keepAlive, do NOT extend the session. Header
variants with non-zero bytes at [4:12] get no answer. Call keep_alive() every ~20 s.
Wrong passwords lock the account (DVRIP and RTSP) for ~30 minutes after a few
attempts, so callers must not retry a failed login automatically.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import struct
from collections.abc import Callable
from typing import Any

_LOGGER = logging.getLogger(__name__)

DEFAULT_PORT = 35000
CALL_TIMEOUT = 10.0
KEEPALIVE = b"\xa1" + bytes(31)


class DVRIPError(Exception):
    """Connection or protocol failure."""


class DVRIPAuthError(DVRIPError):
    """The camera rejected the username or password (or the account is locked)."""


class DVRIPCallError(DVRIPError):
    """The camera answered an RPC call with result false."""


def _md5u(s: str) -> str:
    return hashlib.md5(s.encode()).hexdigest().upper()


def dahua8(pw: str) -> str:
    """Dahua's legacy 8-character password hash."""
    d = hashlib.md5(pw.encode()).digest()
    out = []
    for i in range(8):
        n = (d[2 * i] + d[2 * i + 1]) % 62
        out.append(chr(n + 48 if n < 10 else n + 55 if n < 36 else n + 61))
    return "".join(out)


def login_hash(user: str, pw: str, realm: str, rnd: str) -> str:
    h1 = _md5u(f"{user}:{rnd}:{_md5u(f'{user}:{realm}:{pw}')}")
    h2 = _md5u(f"{user}:{rnd}:{dahua8(pw)}")
    return f"{user}&&{h1}{h2}"


def _login_header(body_len: int, step: int) -> bytes:
    hdr = bytearray(32)
    hdr[0:4] = b"\xa0\x05\x00\x60"
    struct.pack_into("<I", hdr, 4, body_len)
    hdr[24:32] = bytes([0x04, 0x02, 0x00, step, 0x00, 0x00, 0xA1, 0xAA])
    return bytes(hdr)


def rpc_packet(req_id: int, session: int, msg: dict) -> bytes:
    body = (json.dumps(msg) + "\n\0").encode()
    hdr = bytearray(32)
    hdr[0] = 0xF6
    struct.pack_into("<I", hdr, 4, len(body))
    struct.pack_into("<I", hdr, 8, req_id)
    struct.pack_into("<I", hdr, 16, len(body))
    struct.pack_into("<I", hdr, 24, session)
    return bytes(hdr) + body


class DVRIPClient:
    """One persistent, logged-in DVRIP session with concurrent JSON-RPC calls."""

    def __init__(self, host: str, port: int, username: str, password: str) -> None:
        self.host, self.port = host, port
        self._user, self._pw = username, password
        self.session = 0
        self._seq = 1000
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._rx_task: asyncio.Task | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._write_lock = asyncio.Lock()
        self._pong: asyncio.Future | None = None
        # called with each notification's params, e.g. client.notifyEventStream
        self.on_notify: Callable[[str, dict], None] | None = None
        # called when an established session ends unexpectedly
        self.on_disconnect: Callable[[], None] | None = None

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing() and self._rx_task is not None and not self._rx_task.done()

    async def _read_msg(self) -> tuple[bytes, bytes]:
        assert self._reader is not None
        hdr = await self._reader.readexactly(32)
        (blen,) = struct.unpack_from("<I", hdr, 4)
        return hdr, await self._reader.readexactly(blen)

    async def connect(self, timeout: float = CALL_TIMEOUT) -> None:
        """Open the TCP connection and log in (exactly one login attempt)."""
        await self.disconnect()
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), timeout
            )
            self._writer.write(_login_header(0, 0x01))
            _, body = await asyncio.wait_for(self._read_msg(), timeout)
            fields = dict(
                line.split(":", 1)
                for line in body.decode(errors="replace").split("\r\n")
                if ":" in line
            )
            realm, rnd = fields.get("Realm"), fields.get("Random")
            if not realm or not rnd:
                raise DVRIPError(f"no login challenge from {self.host}")
            cred = login_hash(self._user, self._pw, realm, rnd).encode()
            self._writer.write(_login_header(len(cred), 0x08) + cred)
            rhdr, rbody = await asyncio.wait_for(self._read_msg(), timeout)
        except (OSError, asyncio.IncompleteReadError, TimeoutError) as err:
            await self.disconnect()
            raise DVRIPError(f"cannot connect to {self.host}:{self.port}: {err!r}") from err
        if rhdr[8] != 0:
            await self.disconnect()
            raise DVRIPAuthError(
                f"login rejected by {self.host} (code {rhdr[8]}/{rhdr[9]}); "
                "wrong password or account locked (~30 min)"
            )
        (self.session,) = struct.unpack_from("<I", rhdr, 16)
        self._rx_task = asyncio.get_running_loop().create_task(self._rx_loop())

    async def _rx_loop(self) -> None:
        try:
            while True:
                hdr, body = await self._read_msg()
                if hdr[0] == 0xB1:
                    if self._pong is not None and not self._pong.done():
                        self._pong.set_result(True)
                    continue
                if hdr[0] != 0xF6:
                    continue  # other binary packets
                try:
                    reply = json.loads(body.rstrip(b"\0\n ").decode())
                except ValueError:
                    continue
                if "method" in reply:  # camera-initiated (events); id = the attach call's id
                    if self.on_notify is not None:
                        try:
                            self.on_notify(reply["method"], reply.get("params") or {})
                        except Exception:  # noqa: BLE001
                            _LOGGER.exception("DVRIP %s: notification handler failed", self.host)
                    continue
                fut = self._pending.pop(reply.get("id"), None)
                if fut is not None and not fut.done():
                    fut.set_result(reply)
        except (OSError, asyncio.IncompleteReadError) as err:
            _LOGGER.debug("DVRIP %s: connection closed: %r", self.host, err)
            if self.on_disconnect is not None:
                asyncio.get_running_loop().call_soon(self.on_disconnect)
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(DVRIPError(f"connection to {self.host} closed"))
            self._pending.clear()
            if self._writer is not None:
                self._writer.close()

    async def call(self, method: str, params: Any = None, obj: int | None = None,
                   timeout: float = CALL_TIMEOUT) -> dict:
        """Send one RPC call and return the camera's reply (raises if result is false)."""
        if not self.connected:
            raise DVRIPError(f"not connected to {self.host}")
        self._seq += 1
        req_id = self._seq
        msg: dict[str, Any] = {"id": req_id, "method": method, "params": params, "session": self.session}
        if obj is not None:
            msg["object"] = obj
        fut = asyncio.get_running_loop().create_future()
        self._pending[req_id] = fut
        try:
            async with self._write_lock:
                assert self._writer is not None
                self._writer.write(rpc_packet(req_id, self.session, msg))
                await self._writer.drain()
            reply = await asyncio.wait_for(fut, timeout)
        except (OSError, TimeoutError) as err:
            self._pending.pop(req_id, None)
            await self.disconnect()
            raise DVRIPError(f"{method} on {self.host}: {err!r}") from err
        if reply.get("result") is False:
            raise DVRIPCallError(f"{method}: {reply.get('error')}")
        return reply

    async def keep_alive(self, timeout: float = 5.0) -> None:
        """Binary a1 keepalive; raises DVRIPError (and disconnects) if no b1 comes back."""
        if not self.connected:
            raise DVRIPError(f"not connected to {self.host}")
        self._pong = asyncio.get_running_loop().create_future()
        try:
            async with self._write_lock:
                assert self._writer is not None
                self._writer.write(KEEPALIVE)
                await self._writer.drain()
            await asyncio.wait_for(self._pong, timeout)
        except (OSError, TimeoutError) as err:
            await self.disconnect()
            raise DVRIPError(f"keepalive to {self.host}: {err!r}") from err
        finally:
            self._pong = None

    async def disconnect(self) -> None:
        if self._rx_task is not None:
            self._rx_task.cancel()
            try:
                await self._rx_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._rx_task = None
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except OSError:
                pass
        self._reader = self._writer = None

    async def close(self) -> None:
        """Log out politely, then close."""
        if self.connected:
            try:
                await self.call("global.logout", timeout=2)
            except DVRIPError:
                pass
        await self.disconnect()
