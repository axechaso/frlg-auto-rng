"""Optional Windows x64 timing engine. Never opens a device or changes firmware."""
from __future__ import annotations

import ctypes as c
from contextlib import contextmanager
import hashlib
from pathlib import Path
import threading
from typing import NamedTuple

from .compile_plan import compile_edges, verified_round
from automation.tid_inverse.timing import ms

UP = bytes.fromhex("0000000804020180")
REST = bytes.fromhex("0000010804020180")


@contextmanager
def timed_worker(cpu):
    """Temporarily pin only this caller. Choose a CPU by local measurement."""
    if cpu is None:
        yield
        return
    if type(cpu) is not int or not 0 <= cpu < 64:
        raise ValueError("invalid CPU in processor group")
    win = c.WinDLL("kernel32", use_last_error=True)
    win.GetCurrentThread.restype = c.c_void_p
    win.SetThreadPriority.argtypes = [c.c_void_p, c.c_int]
    win.GetThreadPriority.argtypes = [c.c_void_p]
    win.SetThreadAffinityMask.argtypes = [c.c_void_p, c.c_size_t]
    win.SetThreadAffinityMask.restype = c.c_size_t
    thread = win.GetCurrentThread()
    prior = win.GetThreadPriority(thread)
    if prior == 0x7fffffff:
        raise c.WinError(c.get_last_error())
    mask = win.SetThreadAffinityMask(thread, 1 << cpu)
    if not mask:
        raise c.WinError(c.get_last_error())
    try:
        if not win.SetThreadPriority(thread, 2):
            raise c.WinError(c.get_last_error())
        try:
            yield
        finally:
            if not win.SetThreadPriority(thread, prior):
                raise c.WinError(c.get_last_error())
    finally:
        if not win.SetThreadAffinityMask(thread, mask):
            raise c.WinError(c.get_last_error())


class _Edge(c.Structure):
    _fields_ = [("us", c.c_int64), ("packet", c.c_ubyte * 8)]


class _Stamp(c.Structure):
    _fields_ = [(k, c.c_int64) for k in ("frequency", "due", "enter", "exit")]


class Result(NamedTuple):
    status: int
    # Preserves partial sends, including the edge that caused the stop.
    stamps: tuple


def probe_plan(count=64):
    """Same 100 ms warm-up and 50 ms up/release interval as the control."""
    if type(count) is not int or not 1 <= count <= 128:
        raise ValueError("invalid number of probe taps")
    return [(100_000, UP), (200_000, REST)] + [
        (1_200_000 + i*50_000, REST if i % 2 else UP) for i in range(count*2)]


def name_block(project, begin_us=0, end_us=0):
    """Only the already approved English naming block, relative to its own edge."""
    player, timing = verified_round(Path(project))
    seq = compile_edges(player, timing, begin_us=begin_us, end_us=end_us)
    entry = (timing.op + ms(timing.f1+886) + timing.begin) * 1000 + begin_us
    tail = [(at-entry, pkt) for at,pkt in seq if at >= entry]
    if not tail or tail[0][0] or tail[-1][1] != REST:
        raise ValueError("unverified name boundary")
    return tail


class Engine:
    """Caller owns a dedicated port and visual gates. Cancel is terminal."""

    def __init__(self, path, sha256, *, cpu=None):
        if not hasattr(c, "WinDLL") or c.sizeof(c.c_void_p) != 8:
            raise OSError("Windows x64 required")
        binary = Path(path).resolve(strict=True)
        if hashlib.sha256(binary.read_bytes()).hexdigest() != sha256:
            raise ValueError("unexpected batch binary")
        self._dll = c.CDLL(str(binary))
        self._cpu = cpu
        self._run = self._dll.tid_batch
        self._run.argtypes = [c.c_void_p, c.c_void_p, c.POINTER(_Edge), c.POINTER(_Stamp),
                              c.c_uint32, c.c_uint32, c.c_int64, c.c_int64]
        self._run.restype = c.c_int
        self._cancel = self._dll.tid_cancel
        self._cancel.argtypes = [c.POINTER(c.c_uint32)]
        self._cancel.restype = None
        self._flag = c.c_uint32()
        self._handle = c.pointer(self._flag)
        self._busy = threading.Lock()
        self._state = threading.Lock()

    def __enter__(self):
        return self

    def cancel(self):
        with self._state:
            if self._handle:
                self._cancel(self._handle)

    def __exit__(self, *_):
        self.cancel()
        with self._busy, self._state:
            if self._handle:
                self._handle = None

    def _execute(self, sequence, port, mode, lead, origin):
        if (not 0 < len(sequence) <= 512 or type(origin) is not int or origin < 0
                or origin >= 2**63 or type(lead) is not int or not 1000 <= lead <= 8000
                or any(type(at) is not int or not 30_000 <= at <= 180_000_000
                       or not isinstance(pkt, bytes) or len(pkt) != 8 for at,pkt in sequence)):
            raise ValueError("invalid deadline, report or count")
        size = len(sequence)
        plan = (_Edge*size)(*(_Edge(at, (c.c_ubyte*8)(*pkt)) for at,pkt in sequence))
        data = (_Stamp*size)()
        if not self._busy.acquire(blocking=False):
            raise RuntimeError("batch already running")
        try:
            if not self._handle:
                raise RuntimeError("engine closed")
            handle = None
            if mode:
                if (port is None or not port.is_open or port.baudrate != 115200
                        or not getattr(port, "_port_handle", None)
                        or not port.write_timeout or not 0 < port.write_timeout <= .2):
                    raise ValueError("requires an exclusive, handshaken Windows port")
                handle = port._port_handle
            with timed_worker(self._cpu):
                rc = self._run(handle, self._handle, plan, data, size, mode, lead, origin)
            if rc:
                self.cancel()
            return Result(rc, tuple((r.frequency, r.due, r.enter, r.exit) for r in data))
        finally:
            self._busy.release()

    def dry_run(self, sequence, *, lead=3500):
        return self._execute(sequence, None, 0, lead, 0)

    def probe(self, port, *, count=64, lead=3500):
        return self._execute(probe_plan(count), port, 1, lead, 0)

    def name(self, port, project, *, origin, entry_us, gate, lead=3500, begin_us=0, end_us=0):
        """Send the name after a positive prompt check with a caller-supplied QPC origin.

        entry_us is the untrimmed first-key deadline from that origin. The
        caller must refuse the rest of the script on any non-zero result.
        """
        if (type(origin) is not int or origin <= 0 or type(entry_us) is not int
                or not 31_000 <= entry_us <= 120_000_000):
            raise ValueError("invalid absolute deadline")
        block = name_block(project, begin_us, end_us)
        sequence = [(entry_us+begin_us+at, pkt) for at,pkt in block]
        if gate() is not True:
            raise ValueError("name prompt not confirmed")
        return self._execute(sequence, port, 2, lead, origin)
