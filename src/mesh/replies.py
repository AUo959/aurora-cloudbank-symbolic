"""Answers still being written, so a hosted server is not stopped before they are saved."""

import time
from concurrent.futures import Future, wait
from typing import AbstractSet, Set


class PendingReplies:
    """The replies one server has started and not finished."""

    def __init__(self) -> None:
        """Start with nothing under way."""
        self._under_way: Set[Future] = set()

    def add(self, reply: Future) -> None:
        """Follow a reply until it is done."""
        self._under_way.add(reply)
        reply.add_done_callback(self._under_way.discard)

    def under_way(self) -> Set[Future]:
        """Return the replies not finished yet."""
        return self._under_way.copy()

    def wait(self, seconds: float, already: AbstractSet[Future] = frozenset()) -> None:
        """Wait for replies started since `already`, including any that those start, or until the time is up."""
        deadline = time.monotonic() + seconds
        while started := {reply for reply in self.under_way() - already if not reply.done()}:
            left = deadline - time.monotonic()
            if left <= 0:
                return
            wait(started, timeout=left)
