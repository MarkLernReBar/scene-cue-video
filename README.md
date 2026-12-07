# scene-cue-video

**Narrated data videos fail silently when AI-generated scenes drift from report numbers or when TTS timing shifts visuals ahead of speech, shipping a plausible wrong video with zero errors.**
`scene-cue-video` enforces fail-closed scene contract validation, declarative prop binding (`$bind`, `$each`, `$repeat`, `$require`), derived scene dropping, and whole-script word-to-section cue alignment using only the Python 3.11+ standard library.

[![CI](https://github.com/MarkLernReBar/scene-cue-video/actions/workflows/ci.yml/badge.svg)](https://github.com/MarkLernReBar/scene-cue-video/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![Tests: 33 passed](https://img.shields.io/badge/tests-33%20passed-brightgreen.svg)
![Dependencies: stdlib only](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen.svg)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

## Why standard approaches break

Rendering a video from an LLM script and a template component hides missing data behind defensive defaults like `?? 0` or empty placeholder cards. A browser renderer compiles cleanly, plays two minutes of voiceover, and exits zero while displaying blank charts or out-of-sync scenes.

| Failure mode | What naive setups do | What scene-cue-video guarantees mechanically |
| --- | --- | --- |
| Silent placeholder charts and drifted figures | Fall back to `0`, `null`, or "No data available" inside JSX components when a report metric is missing or renamed. | `resolve_scene_props` fails closed with `SceneBindingError` naming every missing `scenes[i].props.*` path before any renderer boots. Empty `$each` lists fail even when `optional` is true. |
| Untrusted report data treated as template syntax | Interpolate raw customer or web-scraped JSON inside template strings, letting payload keys alter rendering logic. | `_Resolver` walks only the contract declaration tree, never resolved data. A dict shaped like `{"$bind": "..."}` inside `report_data` is rejected as a container rather than evaluated, and `contains_binding_marker` blocks any surviving `$` key on output. |
| Orphaned narration over dropped scenes | Drop optional scenes independently from the script or fail on required props for scenes the script never spoke. | `resolve_scenes_for_render` derives surviving scenes from spoken narration keys before resolving props, records a `DroppedScene` receipt for every omission, rejects unowned or dropped `rendered_keys`, and blocks any non-empty contract whose scenes all drop. |
| Mis-timed cuts from wrong audio or non-speech ASR tokens | Accept partial word matches or admit ASR `audio_event` and `spacing` entries, shifting every downstream cut. | `parse_asr_words` keeps only entries where `type == "word"`. `align_segments_report` rejects transcripts below `MIN_MATCHED_TOKEN_RATIO` (`0.50`), splits contested gaps proportionally, and interpolates unmatched segments between neighbors. |
| Silent option typos and cross-runtime key drift | Ignore misspelled marker options (`optinal: true`) or strip non-ASCII digits differently between Python and TypeScript. | Every marker envelope and format name (`currency`, `number`, `integer`, `percent`, `percent_points`) is a closed set. `narration_key_family` strips only trailing ASCII `_[0-9]+$` suffixes. |

## Verify in 30 seconds

Install with dev tools, run all 33 tests, and compile the 4-scene offline quarterly business review demo with zero API keys:

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

pytest -q
PYTHONPATH=src python3 examples/demo.py
```

Or install directly from GitHub:

```sh
pip install "git+https://github.com/MarkLernReBar/scene-cue-video.git"
scene-cue-video validate contract.json
scene-cue-video align --segments segments.json --words words.json
scene-cue-video compile --contract contract.json --report report.json --segments segments.json --words words.json
```

Excerpt from running `PYTHONPATH=src python3 examples/demo.py`:

```text
1. COMPILE 4-SCENE NARRATED REPORT VIDEO
   elapsed: 0.71 ms
   alignment: 66/67 tokens matched (98.5%), quality=0.917 (172.0 wpm)
   surviving scenes: 4 | dropped scenes: 1 | unresolved '$' markers: False
   - scene [executive-summary] (KpiOverview): keys=['intro', 'kpi_rollup']
   - scene [workflow-0] (WorkflowSpotlight): keys=['workflow_1', 'top_workflow_lead']
   - scene [workflow-1] (WorkflowSpotlight): keys=['workflow_2']
   - scene [q4-roadmap] (RoadmapChecklist): keys=['roadmap']
   - dropped [renewal-offer]: no spoken narration key resolves to this scene

2. ALIGNED SCENE CUES
     0.00s ->   3.06s ( 3.06s)  [executive-summary]  intro
     3.42s ->  10.37s ( 6.95s)  [executive-summary]  kpi_rollup
    10.73s ->  13.34s ( 2.61s)  [workflow-0]  top_workflow_lead
    13.70s ->  17.57s ( 3.87s)  [workflow-1]  workflow_2
    17.93s ->  24.42s ( 6.49s)  [q4-roadmap]  roadmap

3. VERIFIED BOUND PROPS (ZERO HALLUCINATED NUMBERS)
   logo carrier: {'src': 'brands/helios-mark.svg', 'asset': 'bundled'}
   card: Annual Recurring Revenue = $482,000
   card: Net Dollar Retention = 118.4%
   card: Active Seats = 342
   rank-0 repeated scene: Workflow #1 -> Customs Triage (920 hrs, 91.2%)

4. REJECT DRIFTED / MISSING REPORT METRIC
   blocked before render with 2 failure(s):
   - scenes[0].$require (metrics.net_dollar_retention): required path 'metrics.net_dollar_retention' did not resolve against report_data.
   - scenes[0].props.cards[1].value (metrics.net_dollar_retention): path did not resolve against report_data; declare 'optional': true if absence is legitimate

5. REJECT MISMATCHED AUDIO TRANSCRIPT
   blocked before render: word alignment rejected: 2 of 67 script tokens matched (2.99% < 50.00%)

6. SECURITY INVARIANT: NEVER RE-EVALUATE REPORT DATA
   blocked marker-shaped container in report data: scenes[0].props.title
```

## Architecture and core mechanics

`compile_render_plan` runs five sequential gates before emitting a replayable JSON `RenderPlan`. Every stage either proves its invariant or refuses the render with an exact diagnostic path.

```mermaid
flowchart TD
    CONTRACT["Scene Contract<br/>closed envelope, unique anchors and keys"]
    WORDS["TTS / ASR Timestamps<br/>characters_to_words or fail-closed parse_asr_words"]
    ALIGN["Cue Aligner<br/>global SequenceMatcher, 0.50 ratio floor, proportional gap split"]
    DROP["Derived Scene Drop<br/>keep only scenes matched by spoken keys, record receipts"]
    BIND["Prop Binder<br/>$repeat, $require, $bind, $each, closed formats, depth cap"]
    GUARD["Output Leak Guard<br/>iterative contains_binding_marker check + anchor binding"]
    PLAN["RenderPlan<br/>verified scenes, anchored cues, drop receipts"]

    CONTRACT --> DROP
    WORDS --> ALIGN
    ALIGN --> DROP
    DROP --> BIND
    BIND --> GUARD
    GUARD --> PLAN
```

### Binding marker language

| Marker | Scope | Closed options | Guarantee |
| --- | --- | --- | --- |
| `$bind` | Prop value | `optional`, `format`, `asset` | Resolves a dotted path to one scalar. Required misses raise `SceneBindingError`. Optional misses omit the key instead of writing `null`. |
| `$each` | Prop value | `template`, `limit`, `optional` | Repeats `template` over a non-empty list. `@` references the current item while unprefixed paths stay root-absolute to prevent shadowing. Nested `$each` is refused. |
| `$repeat` | Scene row | `path`, `sort_by`, `order`, `limit`, `first_narration_keys` | Expands one declared scene into ranked concrete scenes before prop binding, substituting `{index}`, `{rank}`, and `{ordinal}`. |
| `$require` | Scene row | String path or `{"paths", "when_spoken"}` | Verifies report paths exist even when a scene component reads the report directly. Conditional blocks match `when_spoken` exact-then-family and are stripped before output. |

### Python API example

```python
from scene_cue_video import (
	characters_to_words,
	compile_render_plan,
)

scenes = [
	{
		"kind": "KpiOverview",
		"anchor": "summary",
		"narration_keys": ["intro"],
		"props": {
			"title": {"$bind": "account.name"},
			"arr": {"$bind": "metrics.arr", "format": "currency"},
		},
	}
]
report_data = {"account": {"name": "Helios Logistics"}, "metrics": {"arr": 482000}}
segments = [{"key": "intro", "text": "[warm] Helios Logistics reached 482 thousand dollars."}]
words = [
	{"word": "Helios", "start": 0.0, "end": 0.35},
	{"word": "Logistics", "start": 0.4, "end": 0.8},
	{"word": "reached", "start": 0.85, "end": 1.2},
	{"word": "four", "start": 1.25, "end": 1.45},
	{"word": "eighty", "start": 1.5, "end": 1.75},
	{"word": "two", "start": 1.8, "end": 2.0},
	{"word": "thousand", "start": 2.05, "end": 2.4},
	{"word": "dollars.", "start": 2.45, "end": 2.9},
]

plan = compile_render_plan(scenes, report_data, segments, words)
print(plan.scenes[0]["props"])
print(plan.cues[0].to_dict())
```

### Project layout

```text
src/scene_cue_video/
  contracts.py    closed scene contract schema, option vocabularies, write-path validation
  prop_binder.py  $bind, $each, $repeat, $require resolver, derived drops, leak detector
  timestamps.py   character-to-word parsing, paragraph boundaries, fail-closed ASR filtering
  cue_aligner.py  whole-script SequenceMatcher alignment, gap splitting, RenderPlan compiler
  cli.py          validate, align, and compile subcommands
  py.typed        PEP 561 type marker
examples/
  demo.py         4-scene B2B SaaS QBR compilation and failure-mode proof
tests/
  test_contracts.py
  test_prop_binder.py
  test_timestamps_and_alignment.py
```

## Development

```sh
ruff check src tests examples
mypy src --ignore-missing-imports
pytest -v
PYTHONPATH=src python3 examples/demo.py
```

<!-- PORTFOLIO_STACK_START -->
## Part of the Proof-Carrying Agents stack

This repository is one layer of a modular open-source stack for auditable AI agents published under [`MarkLernReBar`](https://github.com/MarkLernReBar).

| Layer | Repository | Mechanical guarantee |
| --- | --- | --- |
| Web evidence | [evidence-web](https://github.com/MarkLernReBar/evidence-web) | Separates "the page said no" from "the page was never read" across SSRF redirects, 200 CAPTCHAs, engine shedding, and unhydrated JS shells. |
| Typed decisions | [decision-spec](https://github.com/MarkLernReBar/decision-spec) | Makes hallucinated citations unrepresentable via selection over generation, probability-mass scoring, abstention, and conformal calibration. |
| Mail identity | [mail-oracle](https://github.com/MarkLernReBar/mail-oracle) | Stops blind email guessing with async RFC 1035 DNS, RFC 7505 Null-MX fail-open, a 4-tier Rosetta Stone lattice, and zero-false-verified receipts. |
| OSINT procedures | [measured-osint-skills](https://github.com/MarkLernReBar/measured-osint-skills) | Encodes holdout-measured website binding, email pattern recovery, identity resolution, and retrieval refusal contracts as portable `SKILL.md` modules. |
| Tool security | [mcp-grant-proxy](https://github.com/MarkLernReBar/mcp-grant-proxy) | Enforces zero-secret stdio MCP isolation with single-use HMAC-SHA256 grants, redacted Run Capsules, and turn byte budgets. |
| Replay audit | [agui-replay-ledger](https://github.com/MarkLernReBar/agui-replay-ledger) | Binds AG-UI streams to tamper-evident hash-chained ledgers, HMAC replay cursors, and strict filesystem permission profiles. |
| Agent evals | [agent-behavior-eval](https://github.com/MarkLernReBar/agent-behavior-eval) | Runs paired A/B workspace evaluations with negative controls, strict metric parsing, and null-replay calibration. |
| Capacity math | [survive-cap](https://github.com/MarkLernReBar/survive-cap) | Projects right-censored Kaplan-Meier survival capacity with fail-closed SHA-256 snapshot commits. |
| Repo invariants | [arch-check](https://github.com/MarkLernReBar/arch-check) | Enforces AST import boundaries, repo-verified YAML claim linting, and silent-exception blocks in CI. |
| Transactional effects | [django-tenant-outbox](https://github.com/MarkLernReBar/django-tenant-outbox) | Guarantees effect-once tenant-scoped side effects with pre-effect authority validators and DLQ reconciliation. |
| Cron gating | [bb-change-gate](https://github.com/MarkLernReBar/bb-change-gate) | Skips unchanged agent cron ticks at zero LLM cost using `flock`-locked SHA-256 hashing and mutation coalescing. |
| Narrated video | [scene-cue-video](https://github.com/MarkLernReBar/scene-cue-video) | Blocks drifted chart props and mis-timed TTS cuts with fail-closed contract bindings, derived scene drops, and whole-script cue alignment. |
| Bandit policies | [agent-bandit-policy](https://github.com/MarkLernReBar/agent-bandit-policy) | Bounds workflow step exploration with seeded contextual Thompson sampling, early-stop fatigue guardrails, and immutable delayed-reward audit logs. |
<!-- PORTFOLIO_STACK_END -->

## License

MIT License. Copyright (c) 2026 Mark Lerner. See [LICENSE](LICENSE).
