"""Freeze the MCP surface: tools/list and prompts/list must not drift silently.

Regenerate the frozen part only on purpose:
    .venv/bin/python -m tests.test_surface_snapshot
New tools or prompts go in surface.json["additions"], never in "frozen".
"""

import asyncio
import json
from pathlib import Path

from ergohub_mcp import server

SNAPSHOT = Path(__file__).parent / "snapshots" / "surface.json"


async def _current() -> dict[str, dict[str, dict]]:
    tools = await server.mcp.list_tools()
    prompts = await server.mcp.list_prompts()
    dump = lambda x: x.model_dump(mode="json", exclude_none=True)
    return {
        "tools": {t.name: dump(t) for t in tools},
        "prompts": {p.name: dump(p) for p in prompts},
    }


def _snapshot() -> dict:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def _canon(entry: dict) -> str:
    return json.dumps(entry, sort_keys=True, ensure_ascii=False)


async def test_existing_surface_unchanged():
    frozen, current = _snapshot()["frozen"], await _current()
    assert len(frozen["tools"]) == 28 and len(frozen["prompts"]) == 2
    for kind in ("tools", "prompts"):
        for name, entry in frozen[kind].items():
            assert name in current[kind], f"{kind[:-1]} {name} was removed"
            assert _canon(current[kind][name]) == _canon(entry), f"{kind[:-1]} {name} changed"


async def test_no_unlisted_additions():
    snap, current = _snapshot(), await _current()
    for kind in ("tools", "prompts"):
        extra = set(current[kind]) - set(snap["frozen"][kind])
        assert extra <= set(snap["additions"]), f"unlisted {kind}: {sorted(extra - set(snap['additions']))}"


async def test_the_surface_is_the_28_frozen_tools_plus_exactly_the_listed_additions():
    snap, current = _snapshot(), await _current()
    frozen = set(snap["frozen"]["tools"]) | set(snap["frozen"]["prompts"])
    assert set(current["tools"]) | set(current["prompts"]) == frozen | set(snap["additions"])
    assert {"search_knowledge", "get_policy"} <= set(snap["additions"])


if __name__ == "__main__":
    SNAPSHOT.write_text(
        json.dumps({"frozen": asyncio.run(_current()), "additions": []}, indent=2, sort_keys=True, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
