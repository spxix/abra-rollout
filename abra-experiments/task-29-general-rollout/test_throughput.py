"""Window tests for the optional 192/256 teacher settings. No platform calls."""

from collections import Counter
import tempfile
import unittest
from pathlib import Path
from throughput import Probe


class Trial(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.probe = Probe(Path(d.name), [16, 32, 64, 96, 128, 192, 256])
        self.s = Counter(requests=20, tokens=5000, ready=600)
        self.t = 0

    def see(self, cap, added=0, **counts):
        self.s.update(requests=added // 10, tokens=added)
        self.s.update(counts)
        self.s["answer"] = self.s["visible"] = cap
        target, why, _ = self.probe.evaluate(cap, self.t, self.s.copy())
        if target != cap:
            self.probe.start = None
        self.t += 61
        return target, why

    def test_stable_then_drop(self):
        self.see(128)
        self.assertEqual(self.see(128, 1000), (192, "probe"))
        self.see(192)
        self.assertEqual(self.see(192, 1700), (256, "probe"))
        self.see(256)
        self.assertEqual(self.see(256, 1300), (256, "repeat_window"))
        self.assertEqual(self.see(256, 1100), (192, "throughput_drop"))
        self.see(192)
        self.assertEqual(self.see(192, 1800), (192, "hold"))

    def test_error_and_pressure(self):
        self.see(128)
        self.see(128, 1000)
        self.see(192)
        self.assertEqual(self.see(192, 1700, errors=2), (128, "error_increase"))
        self.assertEqual(self.see(128, 500, limits=1), (96, "rate_limit"))
        self.assertEqual(self.see(96, 500, paused=1), (96, "paused"))

    def test_partial_tail(self):
        self.s["ready"] = 0
        self.see(128)
        self.assertEqual(self.see(128, 900), (128, "hold"))
