"""The activity log's filters on the page name the server's actions exactly, so no entry is
hidden by a filter that spells its action differently (for example "Search with a photo"
under "Searched video", and failed discards under "Discarded")."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORDS = ROOT / "frontend" / "src" / "features" / "log" / "words.ts"
SERVER = ROOT / "src" / "spyderweb"


def _filters() -> dict[str, list[str]]:
    block = WORDS.read_text().split("export const LOG_FILTERS", 1)[1].split("]\n", 1)[0]
    filters = {}
    for line in block.splitlines():
        value = re.search(r"value: '([^']+)'", line)
        if not value or value.group(1) == "All":
            continue
        actions = re.search(r"actions: \[([^\]]*)\]", line)
        names = re.findall(r"'([^']+)'", actions.group(1)) if actions else [value.group(1)]
        filters[value.group(1)] = names
    return filters


def _server_strings() -> str:
    """All the server's code, to look for each action name as a quoted string."""
    return "\n".join(path.read_text() for path in SERVER.rglob("*.py"))


def test_every_filter_names_actions_the_server_writes():
    server = _server_strings()
    for label, actions in _filters().items():
        for action in actions:
            assert f'"{action}"' in server or f"'{action}'" in server, (label, action)


def test_searching_and_discarding_show_every_kind_of_their_entries():
    filters = _filters()
    assert set(filters["Search"]) == {"Search", "Search with a photo"}
    assert set(filters["Discard"]) == {"Discard sighting", "Discard sighting failed"}
