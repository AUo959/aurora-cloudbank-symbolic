"""The mesh composer syntax, and what it refuses."""

import unittest

import pytest

from src.mesh.pat.models import MeshSyntaxError
from src.mesh.pat.syntax import Utterance, parse_composer
from src.mesh.terminals import PersonnelAttentionTagError

CHECK = unittest.TestCase()
pytestmark = [pytest.mark.unit, pytest.mark.aurora]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("{{@agent.Archy ::: Check it}}", Utterance("Check it", target="Archy")),
        ("{{@agent.Archy:::Check it}}", Utterance("Check it", target="Archy")),
        ("{{@Archy ::: Check it}}", Utterance("Check it", target="Archy")),
        ("{{ @Dr. Elira Noor ::: Hello }}", Utterance("Hello", target="Dr. Elira Noor")),
        ("{{@mesh ::: Status}}", Utterance("Status", broadcast=True)),
        ("{{@ALL ::: Status}}", Utterance("Status", broadcast=True)),
        ("{{@constellation ::: Status}}", Utterance("Status", broadcast=True)),
        ("{{@#crew_lounge ::: Tea?}}", Utterance("Tea?", channel="#crew_lounge")),
        ("{{Yes, summarize.}}", Utterance("Yes, summarize.")),
        ("No braces at all", Utterance("No braces at all")),
        ("{{@Archy ::: a ::: b}}", Utterance("a ::: b", target="Archy")),
        (
            "{{@mesh ::: Arbitration required: drift event}}",
            Utterance("drift event", broadcast=True, arbitration=True),
        ),
    ],
)
def test_one_block(text, expected):
    """Each documented form reads as one message."""
    CHECK.assertEqual(parse_composer(text), [expected])


def test_several_blocks_stay_in_order():
    """The spec's subject-and-body example is three messages."""
    parsed = parse_composer("{{@agent.Starling ::: Compose}}\n{{Subject: Docking}}\n{{@Oppy ::: Log it}}")
    CHECK.assertEqual([item.target for item in parsed], ["Starling", None, "Oppy"])


@pytest.mark.parametrize(
    "text",
    ["", "  ", "{{}}", "{{@Archy}}", "{{@Archy ::: }}", "{{@ ::: hi}}", "{{open", "lost {{kept}}", "{{kept}} lost",
     "{{@mesh ::: Arbitration required:}}"],
)
def test_text_that_would_be_lost_is_refused(text):
    """Nothing is dropped silently."""
    with pytest.raises(MeshSyntaxError):
        parse_composer(text)


def test_attention_tag_is_not_a_message():
    """The unspaced EVA and HUD form belongs to Personnel Attention Tags."""
    with pytest.raises(PersonnelAttentionTagError):
        parse_composer("{{@Carmen-Rivas:::Adhesive flow rate nominal}}")
