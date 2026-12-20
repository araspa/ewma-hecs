# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Registers of one pretend inverter of every make, with made up serial numbers."""

from __future__ import annotations

from .fake import Fake, Unit, near, real, wide, words


def solax(serial: str = "H34A00TEST0001", *, battery: bool = True) -> Fake:
    """Buying 0.5 kW, charging 2 kW, 3 kW of solar, the inverter gives 0.9 kW."""
    u = Unit()
    u.holding.put(0x00, words(serial, 7)).put(0x7C, [0] * 15)
    i = u.input
    i.put(0x00, [0] * 0x48)
    i.put(0x02, 900).put(0x0A, 1800, 1200)
    if battery:
        i.put(0x14, 2000, 100, 2000).put(0x1C, 64).put(0x24, 250, 300)
        i.put(0x26, wide(11500, low_first=True)).put(0x3A, wide(12000, low_first=True))
    i.put(0x46, wide(-500, low_first=True)).put(0x54, 1)
    i.put(0x6C, 300, 0, 0, 0, 300, 0, 0, 0, 400)
    i.put(0x124, 700, 0, 0, 0, 0, 500)
    return Fake({1: u})


def huawei(*, battery: bool = True, meter: bool = True, model: str = "") -> Fake:
    """Selling 1.2 kW, charging 1.5 kW, 4 kW of solar, the inverter gives 2.4 kW."""
    u = Unit()
    h = u.holding
    h.put(30000, words(model or "SUN2000-5KTL-L1", 15), words("TEST000001", 10))
    h.put(32064, wide(4000), [0] * 14, wide(2400))
    h.put(37100, 1 if meter else 0).put(37113, wide(1200))
    h.put(47000, 2 if battery else 0).put(37000, 2 if battery else 0)
    if battery:
        h.put(37046, wide(5000), wide(4500)).put(37758, wide(10000))
        h.put(37760, 555, 0, 0, 0, 0, wide(1500))
        h.put(47075, wide(5000), wide(4000)).put(47083, 0).put(47087, 1).put(47100, 0)
        h.put(47246, 1, wide(0), wide(0))
    return Fake({1: u})


def model(number: int, length: int) -> list[int]:
    return [number, length, *[0x8000] * length]


def chain(*models: list[int]) -> list[int]:
    return [0x5375, 0x6E53, *(r for m in models for r in m), 0xFFFF, 0]


def common(make: str, name: str) -> list[int]:
    m = model(1, 65)
    m[2:18], m[18:34] = words(make, 16), words(name, 16)
    m[34:50], m[50:66], m[66] = words("", 16), words("TEST000002", 16), 1
    return m


def storage() -> list[int]:
    m = model(124, 24)
    m[2], m[18] = 5120, 0
    m[5], m[8], m[22] = 0, 6000, near(-2)
    m[12], m[13], m[25] = 10000, 10000, near(-2)
    m[15], m[17] = 0, 0
    return m


def strings() -> list[int]:
    m = model(160, 88)
    m[4], m[8] = near(-1), 4
    inputs = (("MPPT 1", 20000), ("MPPT 2", 10000), ("StCha 3", 0), ("StDis 4", 8000))
    for k, (name, power) in enumerate(inputs):
        at = 10 + 20 * k
        m[at], m[at + 11] = k + 1, power
        m[at + 1 : at + 9] = words(name, 8)
    return m


def inverter(power: int, direct: int, *, floats: bool = False) -> list[int]:
    if floats:
        m = model(113, 60)
        m[22:24], m[38:40] = real(power), real(direct)
        return m
    m = model(103, 50)
    m[14], m[15], m[31], m[32] = near(power // 10), 1, near(direct // 10), 1
    return m


def meter(power: int, *, floats: bool = False) -> list[int]:
    if floats:
        m = model(213, 124)
        m[28:30] = real(power)
        return m
    m = model(203, 105)
    m[18], m[22] = near(power), 0
    return m


def fronius(*, floats: bool = False, revert: bool = True) -> Fake:
    """Buying 0.3 kW, discharging 0.8 kW, 3 kW of solar, the inverter gives 3.7 kW."""
    u, m = Unit(gaps=None), Unit(gaps=None)
    rating = model(120, 26)
    rating[19], rating[20] = 10240, 0
    store = storage()
    if not revert:
        store[15] = 0xFFFF
    u.holding.put(
        40000,
        chain(
            common("Fronius", "Symo GEN24 8.0 Plus"),
            inverter(3700, 3800, floats=floats),
            rating,
            strings(),
            store,
        ),
    )
    smart_meter = chain(common("Fronius", "Smart Meter"), meter(300, floats=floats))
    m.holding.put(40000, smart_meter)
    return Fake({1: u, 200: m})


def fronius_storage_at(fake: Fake) -> int:
    """Where the storage model starts."""
    h = fake.units[1].holding
    at = 40002
    while h[at] != 124:
        at += h[at + 1] + 2
    return at


def solaredge() -> Fake:
    """Selling 0.7 kW, charging 1 kW, 2.5 kW left of 3.5 kW solar."""
    u = Unit(gaps=None)
    u.holding.put(
        40000, chain(common("SolarEdge", "SE5000H"), inverter(2400, 2500), meter(700))
    )
    u.holding.put(0xE140, [0] * 0x46)
    u.holding.put(0xE142, *(real(v, low_first=True) for v in (9700.0, 5000.0, 4800.0)))
    u.holding.put(0xE174, real(1000.0, low_first=True))
    u.holding.put(0xE184, real(81.5, low_first=True))
    return Fake({1: u})


def sma() -> Fake:
    """An inverter without a battery or a meter."""
    u = Unit(gaps=None)
    u.holding.put(40000, chain(common("SMA", "STP 6.0"), inverter(3000, 3100)))
    return Fake({126: u})


def sungrow(*, battery: bool = True) -> Fake:
    """Selling 1 kW, charging 2 kW, 4.2 kW of solar, the house uses 1.2 kW."""
    u = Unit()
    i = u.input
    i.put(4989, words("TEST000003", 10), 0x0D0F, 50)
    i.put(5016, wide(4200, low_first=True))
    i.put(5627, 66).put(5638, 960 if battery else 0)
    i.put(13000, 0x0B, [0] * 6, wide(1200, low_first=True), wide(1000, low_first=True))
    i.put(13011, [0] * 10, 2000, 455, 0)
    u.holding.put(13049, 0, 0xCC, 0).put(33046, 660, 660)
    return Fake({1: u})


def sigenergy() -> Fake:
    """Buying 0.4 kW, charging 3 kW, 5 kW of solar and 1 kW of another make."""
    s, u = Unit(), Unit()
    i = s.input
    i.put(30003, 0, 1, wide(400), [0] * 7, 720, [0] * 20, wide(5000), wide(3000))
    i.put(30068, wide(12000), wide(14400)).put(30083, wide(1612))
    i.put(30194, wide(1000)).put(30284, wide(3400))
    s.holding.put(40029, 0, 0, 2, wide(0), wide(0))
    u.input.put(30500, words("SigenStor EC 10.0 TP", 15), words("TEST000004", 10))
    return Fake({247: s, 1: u})


def victron(*, management: int = 1) -> Fake:
    """Buying 0.2 kW, discharging 1 kW, 1.5 kW of solar, the house uses 2.7 kW."""
    u = Unit()
    h = u.holding
    h.put(800, words("02ab00cd00ef", 6))
    h.put(808, 500, 0, 0, [0xFFFF] * 6, 900, 900, 900, 100, 150, near(-50))
    h.put(840, 520, near(-190), near(-1000), 70).put(850, 1000)
    h.put(2700, 50, 100, 100).put(2704, 500).put(2902, management)
    return Fake({100: u})


def goodwe(*, battery: bool = True) -> Fake:
    """Selling 0.6 kW, discharging 0.9 kW, 2.2 kW of solar."""
    u = Unit()
    h = u.holding
    h.put(35001, 10000, 0, words("95000TEST0000005", 8), words("GW10K-ET", 5))
    h.put(35105, wide(1200), 0, 0, wide(1000), 0, 0, [0xFFFF] * 2, 0, 0, [0xFFFF] * 2)
    h.put(35182, wide(900), 2 if battery else 0)
    h.put(36017, [0] * 8, wide(600)).put(37007, 48).put(47511, 1, 0)
    return Fake({247: u})
