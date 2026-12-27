#!/usr/bin/env python3
"""Hold a live HR strategy session on Orion Station and save its Role-Need Matrix."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.hr.department import Candidate, DepartmentReading, SessionTurn, StrategySession  # noqa: E402

HELP = """Type one of these:
  idea <department> | <role> | <why>   put a role on the table
  ask <function> <question>            functions: {functions}
  matrix                               show the Role-Need Matrix so far
  done                                 end the session"""


def _show(turn: SessionTurn) -> None:
    print(f"{turn.speaker}: {turn.text}")


def _show_matrix(session: StrategySession) -> None:
    for row in session.matrix():
        reasons = ", ".join(row.reasons) or "no reason met"
        print(f"  [{row.priority}] {row.role}, {row.department}: {row.recommendation} ({reasons}). {row.explanation}")


def _idea(session: StrategySession, rest: str, today: str) -> None:
    parts = [part.strip() for part in rest.split("|")]
    if len(parts) != 3 or not all(parts):
        raise ValueError("Write it as: idea <department> | <role> | <why>")
    _show(session.raise_idea(parts[2], department=parts[0], role=parts[1], as_of=today))


def _ask(session: StrategySession, rest: str) -> None:
    function, _, question = rest.partition(" ")
    if function not in session.department.functions:
        raise ValueError(f"Functions: {', '.join(session.department.functions)}")
    _show(session.ask(question, function))


def handle(session: StrategySession, line: str, today: str) -> bool:
    """Act on one line from the Pilot; return False when the session should end."""
    command, _, rest = line.strip().partition(" ")
    if command == "done":
        return False
    if command == "idea":
        _idea(session, rest, today)
    elif command == "ask":
        _ask(session, rest)
    elif command == "matrix":
        _show_matrix(session)
    else:
        print(HELP.format(functions=", ".join(session.department.functions)))
    return True


def load_evidence(path: Optional[Path]) -> StrategySession:
    """Build a session from an evidence file with readings and candidates."""
    if path is None:
        return StrategySession()
    data = json.loads(path.read_text(encoding="utf-8"))
    readings = [
        DepartmentReading(**{**row, "required_capabilities": tuple(row.get("required_capabilities", ()))})
        for row in data.get("readings", [])
    ]
    session = StrategySession(readings)
    for row in data.get("candidates", []):
        session.add_candidate(Candidate(**{**row, "capabilities": tuple(row["capabilities"])}))
    return session


def main(argv: Optional[List[str]] = None) -> int:
    """Run the session on the terminal."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, help="JSON file with readings and candidates")
    parser.add_argument("--out", type=Path, help="where to save the session record")
    args = parser.parse_args(argv)
    today = date.today().isoformat()
    session = load_evidence(args.evidence)
    for turn in session.open():
        _show(turn)
    print(HELP.format(functions=", ".join(session.department.functions)))
    for line in sys.stdin:
        try:
            if not handle(session, line, today):
                break
        except (KeyError, ValueError) as error:
            print(f"  {error}")
    record = session.close()
    _show(session.turns[-1])
    for row in record["role_need_matrix"]:
        print(f"  [{row['priority']}] {row['role']}, {row['department']}: {row['recommendation']}")
    if args.out:
        args.out.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
