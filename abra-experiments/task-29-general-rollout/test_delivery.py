"""Check loss conservation independently of the Compact projector."""

import unittest

import summary
from core.files import read
from readback import labeled


class Masks(unittest.TestCase):
    def test_replay(self):
        meta = dict(retained_from=2, target_start=4, target_end=6)
        spans = [[3, 8], [10, 13], [20, 25], [32, 38]]
        sample = dict(spans=spans, k3=dict(full_tokens=38), supervision=spans[2:])
        self.assertEqual(labeled(sample, meta, 4), 11)
        for faulty in [spans, spans[3:], spans[2:] + spans[2:]]:
            with self.assertRaises(ValueError):
                labeled(dict(sample, supervision=faulty), meta, 4)
        for current in [3, 5]:
            with self.assertRaises(ValueError):
                labeled(sample, meta, current)


class Report(unittest.TestCase):
    def test_current_cards_and_measurement(self):
        from html.parser import HTMLParser

        class Titles(HTMLParser):
            def __init__(self):
                super().__init__()
                self.titles = []
                self.current = None

            def handle_starttag(self, tag, attrs):
                if tag == "code":
                    self.current = ""

            def handle_data(self, data):
                if self.current is not None:
                    self.current += data

            def handle_endtag(self, tag):
                if tag == "code":
                    self.titles.append(self.current)
                    self.current = None

        result = read(summary.HERE / "checks/occ/versions.json")
        page = summary.occ_html(result)
        name = result["mixture_data_id"]
        stats = read(summary.d.WORK / "data-recipes" / name / "statistics.json")
        self.assertIn("<h1>通用合版数据</h1>", page)
        self.assertNotIn("混合数据", page)
        lengths = page.index('<section id="lengths">')
        self.assertGreater(page.index(result["model"]), lengths)
        parser = Titles()
        parser.feed(page)
        self.assertEqual(parser.titles[0], name)
        self.assertCountEqual(
            parser.titles[1:-1], ["[Data Card] " + key for key in stats["sources"]]
        )
        self.assertEqual(parser.titles[-1], result["model"])
