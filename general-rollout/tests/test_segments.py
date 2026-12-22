"""Compact boundaries and history checks on synthetic journal rows."""

import unittest
from copy import deepcopy
from training import reader, segments


class Segments(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.tools = [dict(type="function", function=dict(name="test"))]
        self.context("initial")
        self.turn("a")
        self.turn("b", tool=True)
        self.cut("b", "summary one")
        self.turn("c", keep=1)
        self.turn("d", keep=2, tool=True)
        self.cut("d", "summary two")
        self.turn("e", keep=1)

    def context(self, text):
        self.ctx = dict(messages=[dict(role="user", content=text)], tools=self.tools)
        self.ctx["hash"] = reader.fingerprint(self.ctx)
        self.rows.append(dict(type="custom", customType="abra.context", data=self.ctx))

    def turn(self, key, keep=None, tool=False):
        replay = [dict(reasoning=reader.digest(b"why"))] * (
            keep
            if keep is not None
            else sum(m.get("customType") == "abra.request" for m in self.rows)
        )
        self.rows.extend(
            [
                dict(
                    type="custom",
                    customType="abra.request",
                    data=dict(context=self.ctx["hash"], replay=replay, tools=1),
                ),
                dict(
                    type="custom",
                    customType="abra.response",
                    data=dict(reasoning=replay[0] if replay else {}),
                ),
            ]
        )
        content = [dict(type="thinking", thinking="why"), dict(type="text", text=key)]
        if tool:
            content.append(dict(type="toolCall", id=key, name="test", arguments={}))
        self.rows.append(
            dict(
                id=key, type="message", message=dict(role="assistant", content=content)
            )
        )
        if tool:
            self.rows.append(
                dict(
                    type="message",
                    message=dict(
                        role="toolResult",
                        toolName="test",
                        toolCallId=key,
                        content="done",
                    ),
                )
            )

    def cut(self, start, text):
        self.rows.append(dict(type="compaction", firstKeptEntryId=start, summary=text))
        self.context(text)

    def split(self, rows):
        return segments.split(rows, *reader.project(rows))

    def test_repeated_cuts(self):
        parts, stats = self.split(self.rows)
        self.assertEqual([p[1:] for p in parts], [(0, 0, 2), (1, 2, 4), (3, 4, 5)])
        self.assertEqual(
            [ms[-1]["role"] for ms, *_ in parts], ["tool", "tool", "assistant"]
        )
        self.assertEqual(stats["replayed"], 2)
        self.assertEqual(
            [
                m["content"]
                for ms, lo, start, end in parts
                for m in [v for v in ms if v["role"] == "assistant"][start - lo :]
            ],
            list("abcde"),
        )

    def test_bad_boundary(self):
        for field, value in [("firstKeptEntryId", "a"), ("summary", "wrong")]:
            rows = deepcopy(self.rows)
            next(e for e in rows if e["type"] == "compaction")[field] = value
            with self.assertRaises(ValueError):
                self.split(rows)

    def test_images_and_followups(self):
        def pic(role, *urls):
            return dict(
                role=role,
                content=[dict(type="image_url", image_url=dict(url=u)) for u in urls],
            )

        user = dict(role="user", content="next")
        hist = [pic("tool", "a"), pic("tool", "b"), dict(role="assistant"), user]
        segments.visible(hist, [pic("user", "a", "b"), user])
        with self.assertRaises(ValueError):
            segments.visible(hist, [pic("user", "b", "a"), user])
        self.rows = []
        self.context("initial")
        self.turn("a")
        self.rows.append(dict(type="message", message=user))
        self.context("initial")
        self.ctx["messages"].append(user)
        del self.ctx["hash"]
        self.ctx["hash"] = reader.fingerprint(self.ctx)
        self.turn("b")
        parts, stats = self.split(self.rows)
        self.assertEqual((len(parts), stats["followups"]), (1, 1))
