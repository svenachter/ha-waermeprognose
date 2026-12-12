import asyncio
import struct

from app.bhkw import AUS, EIN
from app.br18 import Br18Link, ModbusTcp, parse_status


class FakeBr18:
    """Minimaler Modbus-TCP-Slave: 120 Holding-Register, Handshake zählt hoch."""

    def __init__(self):
        self.regs = [0] * 120
        self.regs[16] = 0b1001         # Automatik + bereit
        self.regs[27] = 712            # Puffer oben 71,2 °C
        self.writes = []

    async def handle(self, reader, writer):
        try:
            while True:
                head = await reader.readexactly(7)
                tid, pid, length, unit = struct.unpack(">HHHB", head)
                pdu = await reader.readexactly(length - 1)
                fc = pdu[0]
                if fc == 3:
                    addr, n = struct.unpack(">HH", pdu[1:5])
                    self.regs[108] = (self.regs[108] % 9999) + 1
                    data = struct.pack(f">{n}H", *self.regs[addr:addr + n])
                    resp = bytes([3, len(data)]) + data
                elif fc == 16:
                    addr, n, bc = struct.unpack(">HHB", pdu[1:6])
                    vals = list(struct.unpack(f">{n}H", pdu[6:6 + bc]))
                    self.regs[addr:addr + n] = vals
                    self.writes.append((addr, vals))
                    resp = struct.pack(">BHH", 16, addr, n)
                else:
                    resp = bytes([fc | 0x80, 1])
                writer.write(struct.pack(">HHHB", tid, 0, len(resp) + 1, unit) + resp)
                await writer.drain()
        except asyncio.IncompleteReadError:
            pass


def test_handshake_echo_and_command():
    async def go():
        fake = FakeBr18()
        srv = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        link = Br18Link(ModbusTcp("127.0.0.1", port, 10), period_s=0.01)
        await link.cycle()
        assert fake.writes[-1][0] == 109
        assert fake.writes[-1][1][0] == 0 and fake.writes[-1][1][10] == fake.regs[108]   # LOKAL + Echo
        link.set_command(EIN, 75)
        await link.cycle()
        w = fake.writes[-1][1]
        assert w[0] == 0b11000101 and w[2] == 750 and w[10] == link.st.handshake
        assert link.st.status["automatik"] and link.st.status["puffer_oben"] == 71.2
        link.set_command(AUS, 0)
        task = asyncio.create_task(link.run())
        await asyncio.sleep(0.1)
        assert fake.writes[-1][1][0] == 1
        await link.stop()
        await task
        assert fake.writes[-1][1][0] == 0          # beim Beenden LOKAL
        srv.close()
        await srv.wait_closed()
    asyncio.run(go())


def test_echo_matches_read_value():
    async def go():
        fake = FakeBr18()
        srv = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        link = Br18Link(ModbusTcp("127.0.0.1", port, 10))
        for _ in range(3):
            await link.cycle()
            assert fake.writes[-1][1][10] == link.st.handshake
        await link.c.close()
        srv.close()
        await srv.wait_closed()
    asyncio.run(go())


def test_parse_status_bits():
    r = [0] * 109
    r[0] = 0b10; r[5] = 1 << 14; r[16] = (1 << 7) | 1; r[23] = 1 << 10; r[34] = 75; r[27] = 0xFFF6
    s = parse_status(r)
    assert s["stoerung"] and s["stoerung_95"] and s["motor"] and s["automatik"] and s["bus_aktiv"]
    assert s["leistung_kw"] == 7.5 and s["puffer_oben"] == -1.0
