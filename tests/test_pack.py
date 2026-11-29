"""Offline integrity tests for the sts2-short-guides pack."""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from unittest.mock import AsyncMock, patch

from sts2_harness.client.models import NativeCategory
from sts2_harness.entry_materials import MaterialContext
from sts2_harness.knowledge import MaterialRole, SkillRead, SubjectId

from sts2_short_guides import SOURCES, entry_materials
from sts2_short_guides.entry import main as cli_main

DOCS_DIR = Path(__file__).resolve().parent.parent / "src" / "sts2_short_guides" / "docs"

EXPECTED_COMBAT_DOCS = frozenset(
    {
        "guides/boss/test-subject",
        "guides/boss/aeonglass",
        "guides/boss/queen",
        "guides/boss/vantom",
        "guides/boss/the-insatiable",
        "guides/boss/waterfall-giant",
        "guides/boss/kaiser-crab",
        "guides/boss/soul-fysh",
        "guides/boss/knowledge-demon",
        "guides/boss/ceremonial-beast",
        "guides/boss/the-kin",
        "guides/boss/lagavulin-matriarch",
    }
)

CATEGORY_PREFIX: dict[str, str] = {
    NativeCategory.CARD: "CARD.",
    NativeCategory.RELIC: "RELIC.",
    NativeCategory.POTION: "POTION.",
    NativeCategory.POWER: "POWER.",
    NativeCategory.ENEMY: "MONSTER.",
    NativeCategory.EVENT: "EVENT.",
    NativeCategory.ENCOUNTER: "ENCOUNTER.",
    NativeCategory.CHARACTER: "CHARACTER.",
}

NON_ENGLISH_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
PCT_RE = re.compile(r"\b\d+(?:\.\d+)?%")
ALLOWED_MECHANIC_PCT_CONTEXTS = (
    "50% max hp",
    "50% of max hp",
    "50% hp",
    "50% discount",
    "50% off",
    "25% max hp",
    "25% of max hp",
    "25% off",
    "20% max hp",
    "30% max hp",
    "75% max hp",
    "80% max hp",
    "100% of",
)

BANNED_PHRASES = (
    "alphadefect",
    "pick rate",
    "pick-rate",
    "win rate",
    "win-rate",
    "winrate",
    "sample size",
    " rl ",
    "llm",
    "baseline",
    "v0.114",
    "experiment",
    "s-tier",
    "a-tier",
    "f-tier",
    "desperate for",
)

MAX_PACK_BYTES = 64 * 1024


def test_entry_materials_settings() -> None:
    materials = entry_materials()
    assert materials.settings.entry_documents_enabled is True
    assert materials.settings.act_guidance == {}
    assert materials.settings.battle_guidance == ()


def test_sources_unique_and_registered() -> None:
    seen_ids: set[str] = set()
    seen_paths: set[Path] = set()
    seen_subjects: set[tuple[str, str]] = set()

    for source in SOURCES:
        assert source.id not in seen_ids, f"Duplicate id: {source.id}"
        seen_ids.add(source.id)

        assert source.path.is_file(), f"Missing doc file: {source.path}"
        assert source.path not in seen_paths, f"Duplicate path: {source.path}"
        seen_paths.add(source.path)

        assert source.subjects, f"No SubjectId on {source.id}"
        for subj in source.subjects:
            key = (subj.category, subj.definition_id)
            assert key not in seen_subjects, f"Duplicate SubjectId {key} on {source.id}"
            seen_subjects.add(key)
            prefix = CATEGORY_PREFIX.get(subj.category)
            if prefix is not None:
                assert subj.definition_id.startswith(prefix), f"Bad prefix on {source.id}: {subj}"

    disk_docs = set(DOCS_DIR.glob("*.md"))
    unregistered = sorted(p.name for p in disk_docs - seen_paths)
    assert disk_docs == seen_paths, f"Unregistered docs: {unregistered}"


def test_role_boundaries() -> None:
    combat_docs = {s.id for s in SOURCES if MaterialRole.COMBAT in s.auto_roles}
    assert combat_docs == EXPECTED_COMBAT_DOCS

    all_roles = {MaterialRole.RUN, MaterialRole.DECK, MaterialRole.COMBAT}
    deck_run_prefixes = ("guides/character/", "guides/elite/", "guides/relic/", "guides/card/")
    for source in SOURCES:
        if source.id.startswith("guides/boss/"):
            assert set(source.auto_roles) == all_roles
        elif source.id.startswith(("guides/ancient/", "guides/event/")):
            assert source.auto_roles == (MaterialRole.RUN,)
        elif source.id.startswith(deck_run_prefixes):
            assert set(source.auto_roles) == {MaterialRole.DECK, MaterialRole.RUN}
        else:
            raise AssertionError(f"Unexpected document namespace: {source.id}")


def test_documents_read_clean_and_within_budget() -> None:
    async def _check() -> int:
        materials = entry_materials()
        docs = materials.documents(MaterialContext(ascension=10, minimal=True))
        total_bytes = 0
        for source in SOURCES:
            view = await docs.read(SkillRead(id=source.id))
            body = view.text.body
            assert body.strip(), f"Empty doc: {source.id}"
            assert not NON_ENGLISH_RE.search(body), f"Non-English script in {source.id}"
            low = body.lower()
            for banned in BANNED_PHRASES:
                assert banned not in low, f"Banned phrase {banned!r} in {source.id}"
            for match in PCT_RE.finditer(low):
                snippet = low[max(0, match.start() - 10) : min(len(low), match.end() + 25)]
                assert any(ctx in snippet for ctx in ALLOWED_MECHANIC_PCT_CONTEXTS), (
                    f"Unexpected percentage {match.group(0)!r} in {source.id}: {snippet!r}"
                )
            total_bytes += len(body.encode("utf-8"))
        return total_bytes

    total_bytes = asyncio.run(_check())
    assert total_bytes <= MAX_PACK_BYTES, f"Pack too large: {total_bytes} bytes"


def test_lookup_delivery_and_cli_forwarding() -> None:
    async def _check_lookup() -> None:
        docs = entry_materials().documents(MaterialContext(ascension=10, minimal=True))
        orobas = await docs.lookup(
            (SubjectId(category=NativeCategory.EVENT, definition_id="EVENT.OROBAS"),)
        )
        assert [item.id for item in orobas if MaterialRole.RUN in item.auto_roles] == [
            "guides/ancient/orobas"
        ]

        fool_deck = await docs.lookup(
            (
                SubjectId(category=NativeCategory.CHARACTER, definition_id="CHARACTER.FOOL"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.BLOSSOM_SHOT"),
            )
        )
        assert {item.id for item in fool_deck if MaterialRole.DECK in item.auto_roles} == {
            "guides/character/fool",
            "guides/card/blossom-shot",
        }

        combat_docs = await docs.lookup(
            (
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.SHROUD"),
                SubjectId(
                    category=NativeCategory.ENCOUNTER,
                    definition_id="ENCOUNTER.AEONGLASS_BOSS",
                ),
            )
        )
        assert [item.id for item in combat_docs if MaterialRole.COMBAT in item.auto_roles] == [
            "guides/boss/aeonglass"
        ]

    asyncio.run(_check_lookup())

    with (
        patch.dict(os.environ, {"LLM_AUTH": "none", "LLM_MODEL": "offline-test"}, clear=True),
        patch("sts2_harness.cli._start", new_callable=AsyncMock) as mock_start,
    ):
        rc = cli_main(["start", "--env-file", "/__no_env__", "--minimal"])
        assert rc == 0
        assert mock_start.await_args is not None
        assert mock_start.await_args.args[3].settings.entry_documents_enabled is True
