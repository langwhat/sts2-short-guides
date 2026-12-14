"""Offline integrity tests for the sts2-short-guides pack."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
from pathlib import Path
from unittest.mock import patch

import httpx2 as httpx
import pytest
from sts2_harness.client import ModClient
from sts2_harness.client import models as native
from sts2_harness.client.models import NativeCategory
from sts2_harness.entry_materials import EntryMaterials, MaterialContext
from sts2_harness.entry_materials import entry_materials as resolve_entry_materials
from sts2_harness.execution import Execution
from sts2_harness.game import LiveGame
from sts2_harness.knowledge import MaterialRole, SkillRead, SubjectId

from sts2_short_guides import SOURCES, entry_materials
from sts2_short_guides.entry import main as cli_main

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "src" / "sts2_short_guides" / "docs"
DUMP_CATALOG_SCRIPT = REPO_ROOT / "scripts" / "dump-native-catalog"
GAME_ID_RE = re.compile(
    r"\b(?:CARD|RELIC|POTION|POWER|MONSTER|EVENT|ENCOUNTER|ENCHANTMENT|CHARACTER|AFFLICTION|ORB)"
    r"\.[A-Z0-9_]+\b"
)
CARD_ID_RE = re.compile(r"\bCARD\.[A-Z0-9_]+\b")
CHARACTER_CARD_POOLS: dict[str, str] = {
    "guides/character/ironclad": "IRONCLAD_CARD_POOL",
    "guides/character/silent": "SILENT_CARD_POOL",
    "guides/character/defect": "DEFECT_CARD_POOL",
    "guides/character/regent": "REGENT_CARD_POOL",
    "guides/character/necrobinder": "NECROBINDER_CARD_POOL",
    "guides/character/fool": "FOOL_CARD_POOL",
}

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
        "guides/elite/bygone-effigy",
        "guides/elite/byrdonis",
        "guides/elite/decimillipede",
        "guides/elite/entomancer",
        "guides/elite/infested-prisms",
        "guides/elite/knights",
        "guides/elite/mecha-knight",
        "guides/elite/phantasmal-gardeners",
        "guides/elite/phrog-parasite",
        "guides/elite/skulking-colony",
        "guides/elite/soul-nexus",
        "guides/elite/terror-eel",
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
CLI_INTERNAL_TOKEN_RE = re.compile(
    r"\b[a-z][a-z0-9]*_[a-z0-9_]+\b|\b[a-z_]+=(?:true|false)\b|\b[a-z][a-z0-9_]*\[-?\d+\]"
)
MAX_CHAR_DOC_BYTES = 3_000

BANNED_PHRASES = (
    "alphadefect",
    "spirenet",
    "pick rate",
    "pick-rate",
    "win rate",
    "win-rate",
    "winrate",
    "sample size",
    "percentile",
    "dataset",
    "94.7",
    "1000 runs",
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
BANNED_WORD_RE = re.compile(r"\blift\b")
COMBAT_BANNED_PHRASES = (
    "pre-fight",
    "prefight",
    "draft",
    "shop",
    "campfire",
    "hallway",
    "gold",
)


def _card_entry_dict(definition_id: str) -> dict[str, object]:
    return {
        "kind": "card",
        "definition_id": definition_id,
        "name": definition_id,
        "upgrades": 0,
        "card_type": "skill",
        "card_pool": None,
        "rarity": None,
        "is_upgradable": True,
        "is_removable": True,
        "keywords": [],
        "should_retain_this_turn": False,
        "exhaust_on_next_play": False,
        "has_turn_end_in_hand_effect": False,
        "enchantment": None,
        "affliction": None,
        "cost": {"energy": 1, "stars": "none"},
        "playable": True,
        "previews": [],
    }


def _combat_observation(
    *,
    room: str,
    encounter_id: str,
    bosses: list[str],
    bosses_left: int,
) -> native.Observation:
    payload: dict[str, object] = {
        "game_language": "eng",
        "run_rules": {"ascension": 10, "rules": []},
        "stamp": {"game_instance_id": "game", "observation_sequence": 2},
        "location": {
            "game_instance_id": "game",
            "run_id": "run",
            "node_id": "node",
            "owner": "combat",
        },
        "input_readiness": "ready",
        "encounter": {"name": encounter_id, "definition_id": encounter_id},
        "state": {
            "phase": "combat",
            "screen": "combat",
            "control": "ready",
            "progress": {
                "acts": 3,
                "act": 3,
                "floor": 48,
                "position": "map:14:0",
                "room_type": room,
                "bosses_left": bosses_left,
            },
            "player": {
                "name": "Defect",
                "definition_id": "CHARACTER.DEFECT",
                "hp": 60,
                "max_hp": 75,
                "gold": 120,
                "potion_slot_count": 2,
                "empty_potion_slot_count": 2,
                "block": 0,
                "resources": {"energy": 3, "stars": None},
                "powers": [],
            },
            "relics": ["relic:1"],
            "potions": [],
            "actions": [],
            "selection": None,
            "deck": ["card:1", "card:2", "card:3", "card:4"],
            "turn": 1,
            "piles": {
                "hand": ["card:1", "card:2"],
                "draw": ["card:3", "card:4"],
                "discard": [],
                "exhaust": [],
                "other": [],
            },
            "enemies": [
                {
                    "ref": "enemy:1",
                    "name": "Enemy",
                    "definition_id": "MONSTER.TEST_SUBJECT",
                    "hp": 111,
                    "max_hp": 111,
                    "block": 0,
                    "powers": [],
                    "hp_display": "numeric",
                    "intents": [{"type": "attack", "damage_per_hit": 10, "hits": 1}],
                }
            ],
            "inactive_enemies": [],
            "orbs": {"capacity": 3, "slots": []},
            "allies": [],
        },
        "objects": {
            "card:1": _card_entry_dict("CARD.BIASED_COGNITION"),
            "card:2": _card_entry_dict("CARD.BULK_UP"),
            "card:3": _card_entry_dict("CARD.THUNDER"),
            "card:4": _card_entry_dict("CARD.HOLOGRAM"),
            "relic:1": {
                "kind": "relic",
                "name": "Chemical X",
                "definition_id": "RELIC.CHEMICAL_X",
                "is_used_up": False,
            },
        },
        "descriptions": {},
        "modifier_descriptions": {},
        "upgrades": {},
        "generated": {},
        "mechanisms": [],
        "map": {
            "bosses": [{"name": boss_id, "definition_id": boss_id} for boss_id in bosses],
            "nodes": [{"position": "map:14:0", "room_type": room, "children": []}],
            "legal_destinations": [],
        },
    }
    return native.Observation.model_validate_json(json.dumps(payload))


def _run_event_observation() -> native.Observation:
    payload: dict[str, object] = {
        "game_language": "eng",
        "run_rules": {"ascension": 10, "rules": []},
        "stamp": {"game_instance_id": "game", "observation_sequence": 1},
        "location": {
            "game_instance_id": "game",
            "run_id": "run",
            "node_id": "node",
            "owner": "run",
        },
        "input_readiness": "ready",
        "state": {
            "phase": "run",
            "screen": "event",
            "control": "ready",
            "card_rarity_offset": -0.05,
            "progress": {
                "acts": 3,
                "act": 3,
                "floor": 42,
                "position": "map:8:0",
                "room_type": "event",
                "bosses_left": 2,
            },
            "player": {
                "name": "Defect",
                "definition_id": "CHARACTER.DEFECT",
                "hp": 65,
                "max_hp": 75,
                "gold": 200,
                "potion_slot_count": 2,
                "empty_potion_slot_count": 1,
                "base_orb_slots": 3,
            },
            "relics": ["relic:1"],
            "potions": [],
            "actions": [],
            "selection": None,
            "deck": ["card:1", "card:2", "card:3"],
            "offers": [],
            "event": {
                "ref": "event:1",
                "name": "Hungry for Mushrooms",
                "ancient": False,
                "definition_id": "EVENT.HUNGRY_FOR_MUSHROOMS",
            },
        },
        "objects": {
            "card:1": _card_entry_dict("CARD.BIASED_COGNITION"),
            "card:2": _card_entry_dict("CARD.BULK_UP"),
            "card:3": _card_entry_dict("CARD.HOLOGRAM"),
            "relic:1": {
                "kind": "relic",
                "name": "Chemical X",
                "definition_id": "RELIC.CHEMICAL_X",
                "is_used_up": False,
            },
            "event:1": {
                "kind": "event",
                "name": "Hungry for Mushrooms",
                "ancient": False,
                "definition_id": "EVENT.HUNGRY_FOR_MUSHROOMS",
            },
        },
        "descriptions": {},
        "modifier_descriptions": {},
        "upgrades": {},
        "generated": {},
        "mechanisms": [],
        "map": {
            "bosses": [
                {"name": "Test Subject", "definition_id": "ENCOUNTER.TEST_SUBJECT_BOSS"},
                {"name": "Queen", "definition_id": "ENCOUNTER.QUEEN_BOSS"},
            ],
            "elite_pool": [
                {"name": "Knights", "definition_id": "ENCOUNTER.KNIGHTS_ELITE"},
            ],
            "nodes": [
                {"position": "map:8:0", "room_type": "event", "children": ["map:9:0"]},
                {"position": "map:9:0", "room_type": "elite", "children": []},
            ],
            "legal_destinations": ["map:9:0"],
        },
    }
    return native.Observation.model_validate_json(json.dumps(payload))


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

    boss_docs = [s for s in SOURCES if s.id.startswith("guides/boss/")]
    elite_docs = [s for s in SOURCES if s.id.startswith("guides/elite/")]
    assert len(boss_docs) == 12
    assert len(elite_docs) == 12

    all_roles = {MaterialRole.RUN, MaterialRole.DECK, MaterialRole.COMBAT}
    deck_run_roles = {MaterialRole.DECK, MaterialRole.RUN}
    deck_run_prefixes = ("guides/character/", "guides/relic/", "guides/card/")
    for source in SOURCES:
        if source.id.startswith(("guides/boss/", "guides/elite/")):
            assert set(source.auto_roles) == all_roles
        elif source.id.startswith(("guides/ancient/", "guides/event/")):
            assert source.auto_roles == (MaterialRole.RUN,)
        elif source.id.startswith(deck_run_prefixes):
            assert set(source.auto_roles) == deck_run_roles
        else:
            raise AssertionError(f"Unexpected document namespace: {source.id}")


def test_documents_read_clean() -> None:
    async def _check() -> None:
        materials = entry_materials()
        docs = materials.documents(MaterialContext(ascension=10, minimal=True))
        for source in SOURCES:
            view = await docs.read(SkillRead(id=source.id))
            body = view.text.body
            assert body.strip(), f"Empty doc: {source.id}"
            first_line = next(
                (line.strip() for line in body.splitlines() if line.strip()),
                "",
            )
            compact_first = " ".join(first_line.split())
            assert source.description, f"Empty description: {source.id}"
            assert len(source.description) <= 80, (
                f"Description exceeds 80 chars on {source.id}: {source.description!r}"
            )
            assert source.description.count("`") % 2 == 0, (
                f"Unbalanced backticks in description on {source.id}: {source.description!r}"
            )
            assert compact_first.startswith(source.description.removesuffix("...")), (
                f"Description drifted from doc first line on {source.id}: {source.description!r}"
            )
            assert not NON_ENGLISH_RE.search(body), f"Non-English script in {source.id}"
            low = body.lower()
            for banned in BANNED_PHRASES:
                assert banned not in low, f"Banned phrase {banned!r} in {source.id}"
            assert not BANNED_WORD_RE.search(low), f"Banned stat word in {source.id}"
            assert "%" not in body, f"Unexpected '%' sign in {source.id}"
            cli_leak = CLI_INTERNAL_TOKEN_RE.search(body)
            assert cli_leak is None, (
                f"Leaked CLI/internal token {cli_leak.group(0)!r} in {source.id}"
            )
            if source.id.startswith("guides/character/"):
                size = len(source.path.read_bytes())
                assert size <= MAX_CHAR_DOC_BYTES, (
                    f"Character guide {source.id} exceeds {MAX_CHAR_DOC_BYTES} B: {size} B"
                )
            if MaterialRole.COMBAT in source.auto_roles:
                for combat_banned in COMBAT_BANNED_PHRASES:
                    assert combat_banned not in low, (
                        f"Out-of-combat phrase {combat_banned!r} in Combat doc {source.id}"
                    )

    asyncio.run(_check())


def test_combat_isolation_and_delivery_contracts() -> None:
    def unexpected(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected mod HTTP call during guidance delivery: {request.url}")

    async def _check_harness_delivery() -> None:
        docs = entry_materials().documents(MaterialContext(ascension=10, minimal=True))
        bosses = ["ENCOUNTER.TEST_SUBJECT_BOSS", "ENCOUNTER.QUEEN_BOSS"]
        async with ModClient("http://mod", transport=httpx.MockTransport(unexpected)) as client:
            execution = Execution(
                LiveGame(client, namespace="pack-test", game_instance_id="game", run_id="run"),
                game_instance_id="game",
                run_id="run",
            )

            # Real hallway combat receives ZERO guides even with Defect cards/relics & Act 3 bosses.
            hallway = _combat_observation(
                room="monster",
                encounter_id="ENCOUNTER.AXEBOTS_NORMAL",
                bosses=bosses,
                bosses_left=2,
            )
            hallway_docs = await resolve_entry_materials(
                execution, docs, MaterialRole.COMBAT, hallway, ()
            )
            assert [doc.id for doc in hallway_docs] == []

            # Every Elite combat delivers ONLY its own pure Combat mechanic doc.
            for encounter_id, expected_id in (
                ("ENCOUNTER.BYGONE_EFFIGY_ELITE", "guides/elite/bygone-effigy"),
                ("ENCOUNTER.BYRDONIS_ELITE", "guides/elite/byrdonis"),
                ("ENCOUNTER.DECIMILLIPEDE_ELITE", "guides/elite/decimillipede"),
                ("ENCOUNTER.ENTOMANCER_ELITE", "guides/elite/entomancer"),
                ("ENCOUNTER.INFESTED_PRISMS_ELITE", "guides/elite/infested-prisms"),
                ("ENCOUNTER.KNIGHTS_ELITE", "guides/elite/knights"),
                ("ENCOUNTER.MECHA_KNIGHT_ELITE", "guides/elite/mecha-knight"),
                ("ENCOUNTER.PHANTASMAL_GARDENERS_ELITE", "guides/elite/phantasmal-gardeners"),
                ("ENCOUNTER.PHROG_PARASITE_ELITE", "guides/elite/phrog-parasite"),
                ("ENCOUNTER.SKULKING_COLONY_ELITE", "guides/elite/skulking-colony"),
                ("ENCOUNTER.SOUL_NEXUS_ELITE", "guides/elite/soul-nexus"),
                ("ENCOUNTER.TERROR_EEL_ELITE", "guides/elite/terror-eel"),
            ):
                elite_obs = _combat_observation(
                    room="elite",
                    encounter_id=encounter_id,
                    bosses=bosses,
                    bosses_left=2,
                )
                elite_docs = await resolve_entry_materials(
                    execution, docs, MaterialRole.COMBAT, elite_obs, ()
                )
                assert [doc.id for doc in elite_docs] == [expected_id]

            # Consecutive Act 3 Bosses: Boss 1 gets both remaining Boss docs; Boss 2 gets Queen.
            boss_first = _combat_observation(
                room="boss",
                encounter_id="ENCOUNTER.TEST_SUBJECT_BOSS",
                bosses=bosses,
                bosses_left=2,
            )
            first_docs = await resolve_entry_materials(
                execution, docs, MaterialRole.COMBAT, boss_first, ()
            )
            assert len(first_docs) == 2
            assert {doc.id for doc in first_docs} == {
                "guides/boss/test-subject",
                "guides/boss/queen",
            }

            boss_second = _combat_observation(
                room="boss",
                encounter_id="ENCOUNTER.QUEEN_BOSS",
                bosses=bosses,
                bosses_left=1,
            )
            second_docs = await resolve_entry_materials(
                execution, docs, MaterialRole.COMBAT, boss_second, ()
            )
            assert [doc.id for doc in second_docs] == ["guides/boss/queen"]

            # Card guides never auto-load in COMBAT even when held in hand.
            assert isinstance(hallway.state, native.CombatState)
            rod_card = native.CardEntry(
                definition_id="CARD.LIGHTNING_ROD",
                name="Lightning Rod",
                upgrades=0,
                card_type="skill",
                card_pool="CARD_POOL.DEFECT_CARD_POOL",
                rarity="common",
                is_upgradable=True,
                is_removable=True,
                keywords=(),
                should_retain_this_turn=False,
                exhaust_on_next_play=False,
                has_turn_end_in_hand_effect=False,
                enchantment=None,
                affliction=None,
                cost=native.ResourceCosts(energy=1, stars=native.CostSymbol.NONE),
                kind=native.ObjectKind.CARD,
            )
            hallway_with_rod = hallway.model_copy(
                update={
                    "state": hallway.state.model_copy(
                        update={
                            "piles": hallway.state.piles.model_copy(
                                update={"hand": (*hallway.state.piles.hand, "card:rod")}
                            )
                        }
                    ),
                    "objects": {**hallway.objects, "card:rod": rod_card},
                }
            )
            rod_combat_docs = await resolve_entry_materials(
                execution, docs, MaterialRole.COMBAT, hallway_with_rod, ()
            )
            assert [doc.id for doc in rod_combat_docs] == []

            # Run-only event guidance delivers to RUN and is rejected by DECK; pruned cards absent.
            run_obs = _run_event_observation()
            run_docs = await resolve_entry_materials(execution, docs, MaterialRole.RUN, run_obs, ())
            assert {doc.id for doc in run_docs} == {
                "guides/character/defect",
                "guides/boss/test-subject",
                "guides/boss/queen",
                "guides/elite/knights",
                "guides/card/biased-cognition",
                "guides/card/bulk-up",
                "guides/relic/chemical-x",
                "guides/event/hungry-for-mushrooms",
            }

            deck_docs = await resolve_entry_materials(
                execution, docs, MaterialRole.DECK, run_obs, ()
            )
            assert {doc.id for doc in deck_docs} == {
                "guides/character/defect",
                "guides/boss/test-subject",
                "guides/boss/queen",
                "guides/elite/knights",
                "guides/card/biased-cognition",
                "guides/card/bulk-up",
                "guides/relic/chemical-x",
            }

    asyncio.run(_check_harness_delivery())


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

        rod_lookup = await docs.lookup(
            (SubjectId(category=NativeCategory.CARD, definition_id="CARD.LIGHTNING_ROD"),)
        )
        assert [item.id for item in rod_lookup] == ["guides/card/lightning-rod"]
        assert set(rod_lookup[0].auto_roles) == {MaterialRole.RUN, MaterialRole.DECK}

        cai_lookup = await docs.lookup(
            (SubjectId(category=NativeCategory.CARD, definition_id="CARD.CREATIVE_AI"),)
        )
        assert [item.id for item in cai_lookup] == ["guides/card/creative-ai"]
        assert set(cai_lookup[0].auto_roles) == {MaterialRole.RUN, MaterialRole.DECK}

        mixed_category_lookup = await docs.lookup(
            (
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.VOLTAIC"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.HYPERBEAM"),
                SubjectId(category=NativeCategory.RELIC, definition_id="RELIC.LORDS_PARASOL"),
                SubjectId(category=NativeCategory.EVENT, definition_id="EVENT.THERMAE_NONUPEIPE"),
                SubjectId(category=NativeCategory.EVENT, definition_id="EVENT.TRIAL"),
            )
        )
        assert {item.id for item in mixed_category_lookup} == {
            "guides/card/voltaic",
            "guides/card/hyperbeam",
            "guides/relic/lords-parasol",
            "guides/event/thermae-nonupeipe",
            "guides/event/trial",
        }

        class_anchor_lookup = await docs.lookup(
            (
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.CRIMSON_MANTLE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.STOKE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.WELL_LAID_PLANS"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.AFTERIMAGE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.TYRANNY"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.ORBIT"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.LETHALITY"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.BORROWED_TIME"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.BOUNCE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.CHO_LIMBS"),
                SubjectId(category=NativeCategory.RELIC, definition_id="RELIC.GHOST_SEED"),
            )
        )
        assert {item.id for item in class_anchor_lookup} == {
            "guides/card/crimson-mantle",
            "guides/card/stoke",
            "guides/card/well-laid-plans",
            "guides/card/afterimage",
            "guides/card/tyranny",
            "guides/card/orbit",
            "guides/card/lethality",
            "guides/card/borrowed-time",
            "guides/card/bounce",
            "guides/card/cho-limbs",
            "guides/relic/ghost-seed",
        }

        colorless_and_event_lookup = await docs.lookup(
            (
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.INFERNO"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.THE_BOMB"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.HAND_OF_GREED"),
                SubjectId(
                    category=NativeCategory.EVENT,
                    definition_id="EVENT.THE_FUTURE_OF_POTIONS",
                ),
                SubjectId(
                    category=NativeCategory.EVENT,
                    definition_id="EVENT.UNREST_SITE",
                ),
            )
        )
        assert {item.id for item in colorless_and_event_lookup} == {
            "guides/card/inferno",
            "guides/card/the-bomb",
            "guides/card/hand-of-greed",
            "guides/event/the-future-of-potions",
            "guides/event/unrest-site",
        }

        scaling_and_relic_lookup = await docs.lookup(
            (
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.MONOLOGUE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.MONARCHS_GAZE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.DEFRAGMENT"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.CALAMITY"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.ETERNAL_ARMOR"),
                SubjectId(category=NativeCategory.RELIC, definition_id="RELIC.DATA_DISK"),
                SubjectId(category=NativeCategory.RELIC, definition_id="RELIC.CLOAK_CLASP"),
            )
        )
        assert {item.id for item in scaling_and_relic_lookup} == {
            "guides/card/monologue",
            "guides/card/monarchs-gaze",
            "guides/card/defragment",
            "guides/card/calamity",
            "guides/card/eternal-armor",
            "guides/relic/data-disk",
            "guides/relic/cloak-clasp",
        }

        class_cards_lookup = await docs.lookup(
            (
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.REFINE_BLADE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.HEAVENLY_DRILL"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.SPOILS_OF_BATTLE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.ALIGNMENT"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.QUIETUS"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.SHOW_OFF"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.WAH_CHO"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.MOTIF"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.ARMAMENTS"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.FEED"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.FEEL_NO_PAIN"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.INFERNAL_BLADE"),
            )
        )
        assert {item.id for item in class_cards_lookup} == {
            "guides/card/refine-blade",
            "guides/card/heavenly-drill",
            "guides/card/spoils-of-battle",
            "guides/card/alignment",
            "guides/card/quietus",
            "guides/card/show-off",
            "guides/card/wah-cho",
            "guides/card/motif",
            "guides/card/armaments",
            "guides/card/feed",
            "guides/card/feel-no-pain",
            "guides/card/infernal-blade",
        }

        events_and_attacks_lookup = await docs.lookup(
            (
                SubjectId(category=NativeCategory.EVENT, definition_id="EVENT.ABYSSAL_BATHS"),
                SubjectId(category=NativeCategory.EVENT, definition_id="EVENT.BYRDONIS_NEST"),
                SubjectId(category=NativeCategory.EVENT, definition_id="EVENT.DOLL_ROOM"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.FLICK_FLACK"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.PREDATOR"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.THE_SCYTHE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.HAUNT"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.BULLY"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.VOLLEY"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.SONG_PATH"),
            )
        )
        assert {item.id for item in events_and_attacks_lookup} == {
            "guides/event/abyssal-baths",
            "guides/event/byrdonis-nest",
            "guides/event/doll-room",
            "guides/card/flick-flack",
            "guides/card/predator",
            "guides/card/the-scythe",
            "guides/card/haunt",
            "guides/card/bully",
            "guides/card/volley",
            "guides/card/song-path",
        }

        trap_and_timing_lookup = await docs.lookup(
            (
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.CRUELTY"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.SEANCE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.DRAIN_POWER"),
            )
        )
        assert {item.id for item in trap_and_timing_lookup} == {
            "guides/card/cruelty",
            "guides/card/seance",
            "guides/card/drain-power",
        }

        relic_and_finisher_lookup = await docs.lookup(
            (
                SubjectId(category=NativeCategory.RELIC, definition_id="RELIC.BIG_MUSHROOM"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.CRASH_LANDING"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.DEVASTATE"),
                SubjectId(category=NativeCategory.EVENT, definition_id="EVENT.WOOD_CARVINGS"),
            )
        )
        assert {item.id for item in relic_and_finisher_lookup} == {
            "guides/relic/big-mushroom",
            "guides/card/crash-landing",
            "guides/card/devastate",
            "guides/event/wood-carvings",
        }

        necro_batch_lookup = await docs.lookup(
            (
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.BLIGHT_STRIKE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.DELAY"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.FEAR"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.MELANCHOLY"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.PUTREFY"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.SCOURGE"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.VEILPIERCER"),
            )
        )
        assert {item.id for item in necro_batch_lookup} == {
            "guides/card/blight-strike",
            "guides/card/delay",
            "guides/card/fear",
            "guides/card/melancholy",
            "guides/card/putrefy",
            "guides/card/scourge",
            "guides/card/veilpiercer",
        }

        pruned_hits = await docs.lookup(
            (
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.HOLOGRAM"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.COLD_SNAP"),
                SubjectId(category=NativeCategory.CARD, definition_id="CARD.GLACIER"),
            )
        )
        assert pruned_hits == ()

    asyncio.run(_check_lookup())

    captured_materials: list[EntryMaterials | None] = []

    async def fake_start(
        _options: object,
        _configuration: object,
        _tool_port: int,
        materials: EntryMaterials | None,
        _input_port: int | None,
    ) -> None:
        captured_materials.append(materials)

    with (
        patch.dict(os.environ, {"LLM_AUTH": "none", "LLM_MODEL": "offline-test"}, clear=True),
        patch("sts2_harness.cli._start", new=fake_start),
    ):
        rc = cli_main(["start", "--env-file", "/__no_env__", "--minimal"])
        assert rc == 0
        assert len(captured_materials) == 1
        assert isinstance(captured_materials[0], EntryMaterials)
        assert captured_materials[0].settings.entry_documents_enabled is True


def test_native_catalog_ids_and_pools() -> None:
    proc = subprocess.run(
        [str(DUMP_CATALOG_SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        missing_prereq = "sts2.dll not found" in detail or "dotnet SDK 9.0+ is required" in detail
        require_catalog = os.environ.get("STS2_REQUIRE_NATIVE_CATALOG") == "1" or bool(
            os.environ.get("STS2_GAME_DIR")
        )
        if not missing_prereq or require_catalog:
            raise AssertionError(f"Native catalog extraction failed: {detail}")
        pytest.skip(f"Native sts2.dll catalog unavailable: {detail}")

    catalog_path = Path(proc.stdout.strip())
    raw = json.loads(catalog_path.read_text(encoding="utf-8"))
    valid_ids = set(raw["ids"])
    card_pools: dict[str, set[str]] = {
        pool_name: set(cards) for pool_name, cards in raw["card_pools"].items()
    }
    assert valid_ids, "Native catalog returned zero ModelDb IDs"

    banned_cards = card_pools.get("DEPRECATED_CARD_POOL", set()) | card_pools.get(
        "MOCK_CARD_POOL", set()
    )

    missing_subjects: list[tuple[str, str]] = []
    missing_refs: list[tuple[str, str]] = []
    banned_refs: list[tuple[str, str]] = []
    cross_class_refs: list[tuple[str, str, str]] = []

    char_pool_sets: dict[str, set[str]] = {}
    for guide_id, pool_name in CHARACTER_CARD_POOLS.items():
        assert pool_name in card_pools, f"Missing expected card pool {pool_name} in sts2.dll"
        char_pool_sets[guide_id] = card_pools[pool_name]

    for source in SOURCES:
        for subj in source.subjects:
            if subj.definition_id not in valid_ids:
                missing_subjects.append((source.id, subj.definition_id))
            elif subj.definition_id in banned_cards:
                banned_refs.append((source.id, subj.definition_id))

        body = source.path.read_text(encoding="utf-8")
        for match in GAME_ID_RE.finditer(body):
            game_id = match.group(0)
            if game_id not in valid_ids:
                missing_refs.append((source.id, game_id))
            elif game_id in banned_cards:
                banned_refs.append((source.id, game_id))

        own_pool = char_pool_sets.get(source.id)
        if own_pool is not None:
            other_class_cards = {
                card_id: other_guide
                for other_guide, other_cards in char_pool_sets.items()
                if other_guide != source.id
                for card_id in other_cards
                if card_id not in own_pool
            }
            for match in CARD_ID_RE.finditer(body):
                card_id = match.group(0)
                if card_id in other_class_cards:
                    cross_class_refs.append((source.id, card_id, other_class_cards[card_id]))

    assert not missing_subjects, (
        f"Unknown SubjectIds not in sts2.dll: {sorted(set(missing_subjects))}"
    )
    assert not missing_refs, f"Unknown game IDs referenced in docs: {sorted(set(missing_refs))}"
    assert not banned_refs, f"Deprecated/mock cards referenced in docs: {sorted(set(banned_refs))}"
    assert not cross_class_refs, (
        f"Character guides referencing another character's exclusive cards: "
        f"{sorted(set(cross_class_refs))}"
    )
