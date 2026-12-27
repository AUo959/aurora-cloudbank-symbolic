"""Parser for the mesh composer syntax.

    {{@agent.Archy ::: message}}   one agent; becomes the terminal's active line
    {{@Archy ::: message}}         the same, short form
    {{message}}  or  message       the active line, or Aurora when there is none
    {{@mesh ::: message}}          everyone (also @all and @constellation)
    {{@#crew_lounge ::: message}}  a group channel
    {{@mesh ::: Arbitration required: description}}

Personnel Attention Tags use the unspaced form {{@Name:::message}} on EVA and HUD
displays. They are a different system, so that form is refused here, not guessed at.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from ..terminals import PersonnelAttentionTagError
from .models import MeshSyntaxError

BROADCAST_HANDLES = frozenset({"mesh", "all", "constellation"})
ARBITRATION_PREFIX = "arbitration required:"
AGENT_PREFIX = "agent."
SEPARATOR = ":::"


@dataclass(frozen=True)
class Utterance:
    """One addressed (or unaddressed) piece of composer text."""

    body: str
    target: Optional[str] = None
    channel: Optional[str] = None
    broadcast: bool = False
    arbitration: bool = False


def _split_blocks(text: str) -> List[str]:
    """Return the inside of each {{...}} block, refusing text the braces leave out."""
    blocks: List[str] = []
    position = 0
    while True:
        start = text.find("{{", position)
        outside = text[position:] if start < 0 else text[position:start]
        if outside.strip():
            raise MeshSyntaxError("Text outside {{ }} would not be sent. Put it inside a block or drop the braces.")
        if start < 0:
            return blocks
        end = text.find("}}", start)
        if end < 0:
            raise MeshSyntaxError("A {{ block is never closed with }}.")
        blocks.append(text[start + 2:end])
        position = end + 2


def _parse_broadcast(body: str) -> Utterance:
    if body.lower().startswith(ARBITRATION_PREFIX):
        description = body[len(ARBITRATION_PREFIX):].strip()
        if not description:
            raise MeshSyntaxError("An arbitration call needs a description.")
        return Utterance(body=description, broadcast=True, arbitration=True)
    return Utterance(body=body, broadcast=True)


def _parse_block(block: str) -> Utterance:
    if not block.strip():
        raise MeshSyntaxError("The message is empty.")
    if not block.lstrip().startswith("@"):
        return Utterance(body=block.strip())
    label, separator, body = block.partition(SEPARATOR)
    handle = label.strip()[1:].strip()
    if not separator or not handle or not body.strip():
        raise MeshSyntaxError("An addressed block reads {{@agent.Name ::: message}}.")
    unspaced = not label[-1].isspace() and not body[0].isspace()
    return _parse_addressed(handle, body.strip(), unspaced)


def _parse_addressed(handle: str, body: str, unspaced: bool) -> Utterance:
    if handle.lower() in BROADCAST_HANDLES:
        return _parse_broadcast(body)
    if handle.startswith("#"):
        return Utterance(body=body, channel=handle)
    if handle.lower().startswith(AGENT_PREFIX):
        return Utterance(body=body, target=handle[len(AGENT_PREFIX):])
    if unspaced:
        raise PersonnelAttentionTagError(
            "{{@Name:::message}} without spaces is a Personnel Attention Tag, not a terminal message. "
            "Write {{@Name ::: message}} to send it from this terminal."
        )
    return Utterance(body=body, target=handle)


def parse_composer(text: str) -> List[Utterance]:
    """Split composer text into the messages it asks to send."""
    if not text.strip():
        raise MeshSyntaxError("The message is empty.")
    if "{{" not in text:
        return [Utterance(body=text.strip())]
    return [_parse_block(block) for block in _split_blocks(text)]
