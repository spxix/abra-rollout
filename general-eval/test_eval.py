import unittest

from dispatch import allocate
from scoring import verdict


class Scheduling(unittest.TestCase):
    def test_order_and_refill(self):
        groups = [
            ("a", [1, 2], True, False, 0),
            ("b", [3, 4], False, False, 0),
            ("c", [5, 6], True, False, 0),
        ]
        self.assertEqual(allocate(groups, 2), [("a", [1, 2])])
        self.assertEqual(
            allocate(groups, 5), [("a", [1, 2]), ("b", [3]), ("c", [5, 6])]
        )
        groups[0] = ("a", [1, 2], False, True, 1)
        self.assertEqual(allocate(groups, 3), [("b", [3]), ("c", [5, 6])])

    def test_no_creation_window(self):
        ids = list(range(128))
        self.assertEqual(allocate([("fc", ids, True, False, 0)], 128), [("fc", ids)])

    def test_pilot_limit(self):
        self.assertEqual(allocate([("a", [1], False, False, 3)], 1), [])

    def test_labels(self):
        self.assertEqual([verdict("aa", k)["score"] for k in "ABCD"], [1, -1, 0, 0])
        with self.assertRaises(ValueError):
            verdict("hle_diamond", '{"correct":"yes"}')
