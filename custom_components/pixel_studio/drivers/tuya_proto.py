"""Tuya local protocol (LAN, TCP port 6668), versions 3.3, 3.4 and 3.5.

Only what a light needs: open a session, read and write data points (DPs), keep
the link alive, and read the UDP announcements devices send on the LAN.

Frames:
  3.3 / 3.4  000055AA seq cmd len [retcode] payload crc32|hmac 0000AA55
  3.5        00006699 0000 seq cmd len iv(12) aes-gcm(payload) tag(16) 00009966
3.4 and 3.5 agree on a session key first (commands 3, 4, 5).
"""

from __future__ import annotations

import binascii
import hashlib
import hmac
import json
import os
import struct
import time
from dataclasses import dataclass
from typing import Any

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PORT = 6668
DISCOVERY_PORTS = (6666, 6667, 7000)

PREFIX_55AA = 0x000055AA
SUFFIX_55AA = 0x0000AA55
PREFIX_6699 = 0x00006699
SUFFIX_6699 = 0x00009966
PREFIX_55AA_BIN = struct.pack(">I", PREFIX_55AA)
PREFIX_6699_BIN = struct.pack(">I", PREFIX_6699)

# Commands.
SESS_KEY_NEG_START = 0x03
SESS_KEY_NEG_RESP = 0x04
SESS_KEY_NEG_FINISH = 0x05
CONTROL = 0x07
STATUS = 0x08
HEART_BEAT = 0x09
DP_QUERY = 0x0A
CONTROL_NEW = 0x0D
DP_QUERY_NEW = 0x10
UPDATEDPS = 0x12
LAN_EXT_STREAM = 0x40

NO_VERSION_HEADER = {DP_QUERY, DP_QUERY_NEW, UPDATEDPS, HEART_BEAT, SESS_KEY_NEG_START, SESS_KEY_NEG_RESP, SESS_KEY_NEG_FINISH, LAN_EXT_STREAM}

VERSIONS = ("3.5", "3.4", "3.3")

# Key for the UDP announcements (the same for every device).
UDP_KEY = hashlib.md5(b"yGAdlopoPVldABfn").digest()

MAX_PAYLOAD = 64 * 1024


class ProtocolError(Exception):
    """A frame we cannot read or trust."""


# ------------------------------------------------------------------- AES bits
def _pad(data: bytes) -> bytes:
    n = 16 - len(data) % 16
    return data + bytes([n]) * n


def _unpad(data: bytes) -> bytes:
    n = data[-1] if data else 0
    return data[:-n] if 0 < n <= 16 else data


def ecb_encrypt(key: bytes, data: bytes, pad: bool = True) -> bytes:
    enc = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return enc.update(_pad(data) if pad else data) + enc.finalize()


def ecb_decrypt(key: bytes, data: bytes) -> bytes:
    if len(data) % 16:
        raise ProtocolError(f"encrypted block of {len(data)} bytes")
    dec = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    return _unpad(dec.update(data) + dec.finalize())


# ------------------------------------------------------------------- framing
@dataclass
class Frame:
    seq: int
    cmd: int
    payload: bytes  # decrypted, retcode and version header removed
    retcode: int | None = None


class Codec:
    """Packs and unpacks frames for one device and protocol version."""

    def __init__(self, local_key: str | bytes, version: str) -> None:
        if version not in VERSIONS:
            raise ValueError(f"protocol {version} is not supported (3.3, 3.4 or 3.5)")
        self.real_key = local_key.encode("latin1") if isinstance(local_key, str) else bytes(local_key)
        if len(self.real_key) != 16:
            raise ValueError("a Tuya local key has 16 characters")
        self.version = version
        self.key = self.real_key  # session key once negotiated (3.4, 3.5)
        self.seq = 1
        self._local_nonce = b""

    @property
    def header(self) -> bytes:
        return self.version.encode() + b"\x00" * 12

    @property
    def needs_session(self) -> bool:
        return self.version in ("3.4", "3.5")

    # ------------------------------------------------------------- packing
    def pack(self, cmd: int, payload: bytes) -> bytes:
        seq = self.seq
        self.seq += 1
        if self.version == "3.5":
            if cmd not in NO_VERSION_HEADER:
                payload = self.header + payload
            length = 12 + len(payload) + 16
            head = struct.pack(">IHIII", PREFIX_6699, 0, seq, cmd, length)
            iv = os.urandom(12)
            sealed = AESGCM(self.key).encrypt(iv, payload, head[4:])  # ciphertext + tag
            return head + iv + sealed + struct.pack(">I", SUFFIX_6699)
        if self.version == "3.4":
            if cmd not in NO_VERSION_HEADER:
                payload = self.header + payload
            payload = ecb_encrypt(self.key, payload)
            head = struct.pack(">4I", PREFIX_55AA, seq, cmd, len(payload) + 36)
            mac = hmac.new(self.key, head + payload, hashlib.sha256).digest()
            return head + payload + mac + struct.pack(">I", SUFFIX_55AA)
        # 3.3
        payload = ecb_encrypt(self.key, payload)
        if cmd not in NO_VERSION_HEADER:
            payload = self.header + payload
        head = struct.pack(">4I", PREFIX_55AA, seq, cmd, len(payload) + 8)
        crc = binascii.crc32(head + payload) & 0xFFFFFFFF
        return head + payload + struct.pack(">2I", crc, SUFFIX_55AA)

    def pack_json(self, cmd: int, data: Any) -> bytes:
        return self.pack(cmd, json.dumps(data, separators=(",", ":")).encode())

    # ----------------------------------------------------------- unpacking
    @staticmethod
    def header_length(prefix: bytes) -> int:
        """Bytes after the 4-byte prefix that hold the rest of the header."""
        if prefix == PREFIX_55AA_BIN:
            return 12
        if prefix == PREFIX_6699_BIN:
            return 14
        raise ProtocolError(f"unknown frame prefix {prefix.hex()}")

    @staticmethod
    def body_length(prefix: bytes, rest: bytes) -> int:
        """Bytes that follow the header, given the header."""
        if prefix == PREFIX_55AA_BIN:
            _seq, _cmd, length = struct.unpack(">3I", rest)
            extra = 0
        else:
            _unknown, _seq, _cmd, length = struct.unpack(">HIII", rest)
            extra = 4  # suffix is not counted in 6699 frames
        if length > MAX_PAYLOAD:
            raise ProtocolError(f"frame claims {length} bytes")
        return length + extra

    def unpack(self, data: bytes) -> Frame:
        prefix = data[:4]
        if prefix == PREFIX_6699_BIN:
            head = data[:18]
            _unknown, seq, cmd, length = struct.unpack(">HIII", head[4:])
            body = data[18 : 18 + length]
            iv, sealed = body[:12], body[12:]
            try:
                plain = AESGCM(self.key).decrypt(iv, sealed, head[4:])
            except Exception as err:  # noqa: BLE001 (cryptography raises InvalidTag)
                raise ProtocolError("frame failed its GCM check (wrong local key?)") from err
            # Device frames start with a 4-byte return code (the session reply is 4 + 48 bytes).
            retcode = None
            if cmd == SESS_KEY_NEG_RESP:
                has_code = len(plain) >= 52
            else:
                has_code = len(plain) >= 4 and plain[:1] != b"{"
            if has_code:
                retcode = struct.unpack(">I", plain[:4])[0]
                plain = plain[4:]
            return Frame(seq, cmd, self._strip_header(plain), retcode)
        if prefix != PREFIX_55AA_BIN:
            raise ProtocolError(f"unknown frame prefix {prefix.hex()}")
        seq, cmd, length = struct.unpack(">3I", data[4:16])
        frame = data[: 16 + length]
        end = 36 if self.version == "3.4" else 8
        body, tail = frame[16:-end], frame[-end:]
        if self.version == "3.4":
            want = hmac.new(self.key, frame[:-end], hashlib.sha256).digest()
            if not hmac.compare_digest(want, tail[:32]):
                raise ProtocolError("frame failed its HMAC check (wrong local key?)")
        # A 4-byte return code may lead the body. Encrypted data comes in 16-byte blocks,
        # optionally after a 15-byte "3.x" header, so a code shows as 3 or 4 bytes left over.
        retcode = None
        if len(body) == 4 or (len(body) > 4 and body[:1] != b"{" and len(body) % 16 in (3, 4)):
            retcode = struct.unpack(">I", body[:4])[0]
            body = body[4:]
        if not body:
            return Frame(seq, cmd, b"", retcode)
        if self.version == "3.4":
            body = ecb_decrypt(self.key, body)
            return Frame(seq, cmd, self._strip_header(body), retcode)
        # 3.3
        if body.startswith(b"3.3"):
            body = body[15:]
        if body[:1] == b"{":
            return Frame(seq, cmd, body, retcode)
        return Frame(seq, cmd, ecb_decrypt(self.key, body), retcode)

    def _strip_header(self, payload: bytes) -> bytes:
        if payload.startswith(self.version.encode()) and len(payload) >= 15:
            return payload[15:]
        return payload

    # ------------------------------------------------------- session keys
    def session_start(self) -> bytes:
        """Step 1: our nonce, sealed with the device key."""
        self.key = self.real_key
        self._local_nonce = os.urandom(16)
        return self.pack(SESS_KEY_NEG_START, self._local_nonce)

    def session_finish(self, reply: Frame) -> bytes:
        """Step 3: check the device's answer, prove we hold the key, switch to the session key."""
        if reply.cmd != SESS_KEY_NEG_RESP or len(reply.payload) < 48:
            raise ProtocolError(f"session key step 2 answered with command {reply.cmd}, {len(reply.payload)} bytes")
        remote_nonce, check = reply.payload[:16], reply.payload[16:48]
        want = hmac.new(self.real_key, self._local_nonce, hashlib.sha256).digest()
        if not hmac.compare_digest(want, check):
            raise ProtocolError("the device did not prove the local key (wrong key?)")
        finish = self.pack(SESS_KEY_NEG_FINISH, hmac.new(self.real_key, remote_nonce, hashlib.sha256).digest())
        mixed = bytes(a ^ b for a, b in zip(self._local_nonce, remote_nonce))
        if self.version == "3.4":
            self.key = ecb_encrypt(self.real_key, mixed, pad=False)
        else:
            self.key = AESGCM(self.real_key).encrypt(self._local_nonce[:12], mixed, None)[:16]
        return finish

    # ----------------------------------------------------------- commands
    def control(self, dev_id: str, dps: dict[str, Any]) -> bytes:
        if self.version == "3.3":
            t = str(int(time.time()))
            return self.pack_json(CONTROL, {"devId": dev_id, "uid": dev_id, "t": t, "dps": dps})
        return self.pack_json(CONTROL_NEW, {"protocol": 5, "t": int(time.time()), "data": {"dps": dps}})

    def query(self, dev_id: str) -> bytes:
        if self.version == "3.3":
            t = str(int(time.time()))
            return self.pack_json(DP_QUERY, {"gwId": dev_id, "devId": dev_id, "uid": dev_id, "t": t})
        return self.pack(DP_QUERY_NEW, b"{}")

    def update_dps(self, dp_ids: list[int]) -> bytes:
        return self.pack_json(UPDATEDPS, {"dpId": list(dp_ids)})

    def heartbeat(self, dev_id: str) -> bytes:
        return self.pack_json(HEART_BEAT, {"gwId": dev_id, "devId": dev_id})


def parse_dps(payload: bytes) -> dict[str, Any] | None:
    """The data points in a decrypted payload, if it carries any."""
    start = payload.find(b"{")
    if start < 0:
        return None
    try:
        data = json.loads(payload[start : payload.rfind(b"}") + 1].decode("utf-8", "replace"))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    dps = data.get("dps")
    if dps is None and isinstance(data.get("data"), dict):
        dps = data["data"].get("dps")
    return dps if isinstance(dps, dict) else None


# -------------------------------------------------------------- discovery
REQ_DEVINFO = 0x25


def discovery_request(ip: str) -> bytes:
    """Ask every device on the LAN to announce itself (UDP 7000). Newer devices stay quiet otherwise."""
    payload = json.dumps({"from": "app", "ip": ip}).encode()
    head = struct.pack(">IHIII", PREFIX_6699, 0, 0, REQ_DEVINFO, 12 + len(payload) + 16)
    iv = os.urandom(12)
    return head + iv + AESGCM(UDP_KEY).encrypt(iv, payload, head[4:]) + struct.pack(">I", SUFFIX_6699)


def parse_announcement(data: bytes) -> dict[str, Any] | None:
    """A device's UDP announcement: {"ip", "gwId", "productKey", "version", ...}."""
    try:
        if data[:4] == PREFIX_55AA_BIN and len(data) > 28:
            body = data[20:-8]
            try:
                text = ecb_decrypt(UDP_KEY, body)
            except ProtocolError:
                text = body
        elif data[:4] == PREFIX_6699_BIN and len(data) > 50:
            head, iv, sealed = data[:18], data[18:30], data[30:-4]
            text = AESGCM(UDP_KEY).decrypt(iv, sealed, head[4:])[4:]
        else:
            return None
        start = text.find(b"{")
        info = json.loads(text[start : text.rfind(b"}") + 1].decode())
    except Exception:  # noqa: BLE001 (anything odd on the LAN is not ours)
        return None
    return info if isinstance(info, dict) and info.get("gwId") else None
