"""Check the real adapter registry and the source files frozen for a new rollout."""

import unittest
from pathlib import Path

from benchmarks import _answer_json, adapter
from benchmarks.swe_gym import protocol, runner
from core.prepare import dependencies


class GradingDefaults(unittest.TestCase):
    def test_json_adapters_freeze_the_shared_decoder(self):
        for name in ("hotpot", "tatqa", "mechanics", "orbit", "geometry"):
            with self.subTest(name=name):
                mod, _, _ = adapter(name)
                self.assertIs(mod.load_answer, _answer_json.load_answer)
                self.assertIn(Path(_answer_json.__file__), set(dependencies([name])))

    def test_swe_gym_freezes_protocol_and_guest_runner(self):
        mod, _, _ = adapter("swe_gym")
        self.assertIs(mod.verify_input, protocol.verify_input)
        self.assertIs(mod.verified, protocol.verified)
        frozen = set(dependencies(["swe_gym"]))
        self.assertIn(Path(protocol.__file__), frozen)
        self.assertIn(Path(runner.__file__), frozen)
