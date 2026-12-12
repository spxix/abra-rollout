"""Synthetic controls exercising the installed publisher servers."""

import json, os, subprocess, unittest
from benchmarks import _gym, science_open
from benchmarks._closed import LOCAL, ENV


@unittest.skipUnless(
    (LOCAL / "workplace-env/bin/python").exists(), "requires pinned Gym"
)
class Gym(unittest.TestCase):
    def test_equivalence(self):
        ref = dict(
            input=[dict(role="user", content="fixture")],
            answer="x" * 150,
            template_metadata=dict(output_regex=r"result=(\d+)"),
        )
        prompt = science_open.judge_payload(ref, "discard result=42", "judge")[
            "messages"
        ][0]["content"]
        self.assertIn("42", prompt)
        self.assertNotIn("discard", prompt)
        self.assertIn(ref["answer"], prompt)
        failed = science_open.judge_payload(ref, "discard", "judge")["messages"][0][
            "content"
        ]
        # The pinned helper falls back to the complete nonempty text on a regex miss.
        self.assertIn("discard", failed)
        self.assertEqual(science_open.verdict("[[A=B]]")["score"], 1)
        self.assertEqual(science_open.verdict("[[A!=B]]")["score"], 0)
        with self.assertRaises(ValueError):
            science_open.verdict("[[A=B]] [[A!=B]]")

    def test_servers(self):
        # One interpreter for all formats keeps server import costs out of each fixture.
        env = dict(
            os.environ,
            PYTHONPATH=os.pathsep.join(
                map(
                    str,
                    [
                        LOCAL / "upstream/Gym",
                        LOCAL / "gym-extra",
                        ENV / "official/verifiable-instructions",
                        os.path.dirname(_gym.__file__),
                    ],
                )
            ),
            NLTK_DATA=str(ENV / "nltk"),
        )
        code = r"""
from _gym import verify
import json
ref=dict(prompt="include red and blue",instruction_id_list=["keywords:existence"]*2,kwargs=[dict(keywords=[x]) for x in ["red","blue"]])
for answer,expected in [("red blue",[True,True]),("red",[True,False])]:
    result=verify("nemotron_if",ref,answer)
    assert result["follow_instruction_list"]==expected and result["score"]==int(all(expected))
obj=dict(type="object",properties=dict(name=dict(type="string")))
for kind,answer in dict(json='{"name":"red"}',yaml='name: red',xml='<name>red</name>',toml='name="red"',csv='name\nred\n').items():
    schema=dict(type="array",minItems=1,items=obj) if kind=="csv" else obj
    ref=dict(schema_type=kind,schema_str=json.dumps(schema))
    assert verify("structured",ref,answer)["score"]==1,kind
    assert verify("structured",ref,"bad")["score"]==0,kind
try:verify("structured",dict(schema_type="json",schema_str='{"type":"bogus"}'),"{}")
except Exception:pass
else:raise AssertionError("invalid schema scored")
"""
        p = subprocess.run(
            [LOCAL / "workplace-env/bin/python", "-B", "-c", code],
            env=env,
            capture_output=True,
            timeout=120,
        )
        self.assertEqual(p.returncode, 0, p.stderr[-450:])
