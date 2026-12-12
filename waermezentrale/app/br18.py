"""BR18 (KW Energie smartblock) über Modbus TCP: Lesen, Steuerwort schreiben, Handshake.

BR06-Modbus-Handbuch Kap. 2.6/4.5: In Modus 3 nimmt die Steuerung Befehle nur an, wenn die
Gegenstelle den Handshake-Zähler (Reg. 108) im Sekundentakt nach Reg. 119 zurückschreibt.
Steuerwort (109), externer Sollwert (111) und Handshake (119) werden zusammen mit Funktion 16
geschrieben. Adressen 0-basiert laut Adress-Registerliste BR18 V1.22, Spalte „Modbus TCP“.
"""
from __future__ import annotations

import asyncio
import logging
import struct
import time
from dataclasses import dataclass, field

from .bhkw import LOKAL, control_word

log = logging.getLogger(__name__)

READ_START, READ_COUNT = 0, 109          # Reg. 0..108 (Status, Analogwerte, Handshake)
WRITE_START, WRITE_COUNT = 109, 11       # Reg. 109..119
REG_HANDSHAKE = 108


class ModbusError(Exception):
    pass


class ModbusTcp:
    def __init__(self, host: str, port: int = 502, unit: int = 10, timeout: float = 3.0):
        self.host, self.port, self.unit, self.timeout = host, port, unit, timeout
        self.reader = self.writer = None
        self.tid = 0

    async def connect(self) -> None:
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), self.timeout)

    async def close(self) -> None:
        if self.writer:
            self.writer.close()
            try:
                await self.writer.wait_closed()
            except Exception:
                pass
        self.reader = self.writer = None

    async def _request(self, pdu: bytes) -> bytes:
        if not self.writer:
            await self.connect()
        self.tid = (self.tid + 1) & 0xFFFF
        self.writer.write(struct.pack(">HHHB", self.tid, 0, len(pdu) + 1, self.unit) + pdu)
        await self.writer.drain()
        head = await asyncio.wait_for(self.reader.readexactly(7), self.timeout)
        tid, _pid, length, _unit = struct.unpack(">HHHB", head)
        body = await asyncio.wait_for(self.reader.readexactly(length - 1), self.timeout)
        if tid != self.tid:
            raise ModbusError(f"Transaktions-ID {tid} statt {self.tid}")
        if body[0] & 0x80:
            raise ModbusError(f"Modbus-Ausnahme {body[1]} auf Funktion {body[0] & 0x7F}")
        return body

    async def read_holding(self, addr: int, count: int) -> list[int]:
        body = await self._request(struct.pack(">BHH", 3, addr, count))
        n = body[1]
        return list(struct.unpack(f">{n // 2}H", body[2:2 + n]))

    async def write_multiple(self, addr: int, values: list[int]) -> None:
        data = struct.pack(f">{len(values)}H", *[v & 0xFFFF for v in values])
        await self._request(struct.pack(">BHHB", 16, addr, len(values), len(data)) + data)


def bit(word: int, n: int) -> bool:
    return bool((word >> n) & 1)


def s16(v: int) -> int:
    return v - 0x10000 if v >= 0x8000 else v


def parse_status(r: list[int]) -> dict:
    """Wichtige Bits und Werte aus Reg. 0..108 (gleiche Bedeutung wie der HA-Modbus-Block)."""
    return {
        "stoerung": bit(r[0], 1), "wartung": bit(r[0], 2), "stoerung_95": bit(r[5], 14),
        "automatik": bit(r[16], 0), "bereit": bit(r[16], 3), "anforderung": bit(r[16], 4),
        "start_aktiv": bit(r[16], 5), "motor": bit(r[16], 7),
        "neustartverzoegerung": bit(r[17], 3), "puffer_fordert": bit(r[17], 6),
        "leistungsbegrenzung_ruecklauf": bit(r[22], 12), "motor_steht": bit(r[22], 13),
        "bus_aktiv": bit(r[23], 10),
        "puffer_oben": s16(r[27]) / 10, "leistung_kw": s16(r[34]) / 10,
        "betriebsart": s16(r[81]), "sollwert_kw": s16(r[82]), "betriebsphase": s16(r[87]),
        "handshake": r[REG_HANDSHAKE],
    }


@dataclass
class LinkStatus:
    connected: bool = False
    handshake: int | None = None
    handshake_age_s: float | None = None
    last_ok: float | None = None
    errors: int = 0
    last_error: str | None = None
    sent: dict = field(default_factory=dict)
    status: dict = field(default_factory=dict)


class Br18Link:
    """Sekundentakt: lesen → Steuerwort + Handshake schreiben. Befehl über ``set_command``."""

    def __init__(self, client: ModbusTcp, period_s: float = 1.0):
        self.c = client
        self.period = period_s
        self.cmd, self.setpoint = LOKAL, 0.0
        self.st = LinkStatus()
        self._hs_changed = None
        self._stop = asyncio.Event()

    def set_command(self, cmd: str, setpoint: float) -> None:
        self.cmd, self.setpoint = cmd, setpoint

    async def cycle(self) -> None:
        regs = await self.c.read_holding(READ_START, READ_COUNT)
        hs = regs[REG_HANDSHAKE]
        now = time.monotonic()
        if hs != self.st.handshake:
            self._hs_changed = now
        self.st.handshake = hs
        self.st.handshake_age_s = round(now - self._hs_changed, 1) if self._hs_changed else None
        word, sp = control_word(self.cmd, self.setpoint)
        values = [word, 0, sp, 0, 0, 0, 0, 0, 0, 0, hs]
        await self.c.write_multiple(WRITE_START, values)
        self.st.sent = {"steuerwort": word, "sollwert_x10": sp, "befehl": self.cmd}
        self.st.status = parse_status(regs)
        self.st.connected, self.st.last_ok = True, now

    async def run(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                await self.cycle()
                backoff = 1.0
            except Exception as ex:
                self.st.connected = False
                self.st.errors += 1
                self.st.last_error = str(ex) or type(ex).__name__
                if self.st.errors in (1, 10) or self.st.errors % 300 == 0:
                    log.warning("BR18: %s (Fehler %d)", self.st.last_error, self.st.errors)
                await self.c.close()
                await asyncio.sleep(min(backoff, 30))
                backoff *= 2
                continue
            await asyncio.sleep(max(0.0, self.period - (time.monotonic() - t0)))

    async def stop(self) -> None:
        """Beim Beenden: dreimal LOKAL senden (Panelbetrieb), dann trennen."""
        self._stop.set()
        self.set_command(LOKAL, 0)
        for _ in range(3):
            try:
                await self.cycle()
            except Exception as ex:
                log.warning("BR18: Rückfall LOKAL nicht gesendet: %s", ex)
                break
            await asyncio.sleep(self.period)
        await self.c.close()
