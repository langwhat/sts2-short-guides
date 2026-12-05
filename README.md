# sts2-short-guides

Compact, source-verified object-level gameplay guides for [slay-the-spire-2-harness](../slay-the-spire-2-harness) (`v0.114.0`, Ascension 10).

This extension provides curated short entries (`EntryMaterials`) covering all 6 characters (`IRONCLAD`, `SILENT`, `DEFECT`, `REGENT`, `NECROBINDER`, `FOOL`), all 8 Ancient event pools (`EVENT.NEOW` through `EVENT.VAKUU`), all 12 Act 1–3 Bosses, all 12 Elites, 22 high-impact Events, 12 owned/shop Relics, and 94 high-divergence Cards.

## Layout

- `src/sts2_short_guides/docs/` — 166 compact Markdown guides (~67 KB total; only the 12 Act 1–3 Bosses plus the 2 allowlisted lethal Elites `ENCOUNTER.INFESTED_PRISMS_ELITE` and `ENCOUNTER.TERROR_EEL_ELITE` auto-load in Combat).
- `src/sts2_short_guides/provider.py` — typed `DocumentSource` table and `entry_materials()` factory.
- `src/sts2_short_guides/entry.py` — CLI entry point `sts2-short-guides` wrapping `sts2_harness.cli.main`.
- `tests/test_pack.py` — offline integrity, role-boundary, and budget verification.

## Setup on another machine

1. Place `slay-the-spire-2-harness` and `sts2-short-guides` as sibling directories:

   ```bash
   git clone <your-harness-repo-url> slay-the-spire-2-harness
   git clone <your-short-guides-repo-url> sts2-short-guides
   ```

2. Ensure `slay-the-spire-2-harness` is on `main` at commit `3e4b2f0` or later, **and rebuild/deploy the C# Mod (`sts2agent.dll`) from `slay-the-spire-2-harness/mod/src/Sts2Mod`** into your game installation's `mods/sts2agent/` directory.
   - Automatic delivery of the 8 Ancient event guides and `end_turn_preview` depends on the updated `sts2agent.dll` from `4cd49ec`–`3e4b2f0`.

3. Install the Python environment with `uv`:

   ```bash
   cd sts2-short-guides
   uv sync
   uv run pytest
   ```

## Running with the guides

Attached user or external-launcher run (Windows, Linux, and macOS — against an already-running Mod-enabled game):

```bash
uv run sts2-short-guides start \
  --env-file ../slay-the-spire-2-harness/.env \
  --minimal \
  --mod-url http://127.0.0.1:8080
```

Isolated headless run (note: `sts2-harness headless` is currently macOS-only; on Linux or Windows, launch the Mod-enabled game externally and use `sts2-short-guides start --mod-url ...` above):

```bash
uv run sts2-short-guides headless \
  --env-file ../slay-the-spire-2-harness/.env \
  --minimal \
  --set STS2_DRIVER=builtin \
  --set STS2_USER_INPUT=false \
  --set LLM_MODEL=gpt-6.2-astra \
  --set LLM_REASONING_EFFORT=xhigh \
  --game "<path-to-Slay-the-Spire-2-binary>" \
  --template "<path-to-native.manifest.json>" \
  --character IRONCLAD \
  --ascension 10 \
  --instance "<instance-dir>" \
  --output "<output-dir>"
```

Note on packaging: `pyproject.toml` references `../slay-the-spire-2-harness` as an editable sibling dependency for local checkouts. If installing from a built wheel, make sure `sts2-harness` is also installed or resolvable in the target environment.

## Development checks

```bash
uv run ruff check src tests
uv run pyright
uv run pytest
```
