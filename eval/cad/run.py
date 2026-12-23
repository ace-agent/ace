#!/usr/bin/env python3
"""ACE4CAD task entry point: training / evaluation on CAD tasks.

Mirrors ``eval/finance/run.py`` but:

* adds the ``deepseek`` provider (OpenAI-compatible endpoint),
* loads model / temperature / thinking settings from an LLM profile
  (``configs/llm/deepseek_flash_high.json``),
* injects a CAD-specific Generator prompt instead of editing the shared one,
* defaults ``test_workers`` to 4 because every sample spawns a CAD subprocess.

Examples (PowerShell, from the repository root)::

    # smoke test: 2 test tasks, evaluation only
    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe -m eval.cad.run `
        --task_name cad_seed --mode eval_only --save_path results --limit 2

    # offline adaptation on the seed split
    & C:\\ProgramData\\anaconda3\\envs\\cad_agent\\python.exe -m eval.cad.run `
        --task_name cad_seed --mode offline --save_path results `
        --num_epochs 1 --curator_frequency 1 --eval_steps 100
"""

import argparse
import json
import locale
import os
import re
import sys
from pathlib import Path
from typing import Optional

# The official ACE logging prints emoji (e.g. "📊 Final Accuracy"). On a Chinese
# Windows console the default codec is GBK and those prints raise
# UnicodeEncodeError, aborting the run *after* the expensive CAD work is done.
# Reconfigure this entry point's streams instead of touching shared code.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from .baselines import NoOpCurator, NoOpReflector
from .curator import CadCurator, make_store
from .data_processor import DataProcessor, load_data
from .generator import CadGenerator
from .playbook import CAD_SECTIONS
from .prompts.cad_curator import CAD_CURATOR_PROMPT, CAD_CURATOR_PROMPT_NO_GT
from .prompts.cad_generator import CAD_GENERATOR_PROMPT
from .prompts.cad_reflector import CAD_REFLECTOR_PROMPT, CAD_REFLECTOR_PROMPT_NO_GT
from .reflection import CadReflector
from .retriever import PlaybookRetriever

from ace import ACE, ACEBatch
from utils import initialize_clients

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROFILE = REPO_ROOT / "configs" / "llm" / "deepseek_flash_high.json"
DEFAULT_DATA_CONFIG = REPO_ROOT / "eval" / "cad" / "data" / "cad_config.json"
DEFAULT_PLAYBOOK = REPO_ROOT / "configs" / "playbooks" / "cad_seed_initial.txt"
STATIC_RULES_PLAYBOOK = REPO_ROOT / "configs" / "playbooks" / "cad_static_rules.txt"
RETRIEVED_NOTES_PLAYBOOK = REPO_ROOT / "configs" / "playbooks" / "cad_retrieved_notes.txt"

PLAYBOOK_MODES = ("none", "static", "retrieved", "evolved")


def resolve_initial_playbook(
    mode: str,
    explicit_path: Optional[str] = None,
    retrieved_path: Optional[str] = None,
) -> Optional[str]:
    """Choose the starting playbook for a baseline group (B0-B4).

    * ``none``      - B0: start empty and never learn (no playbook at all)
    * ``static``    - B1: fixed hand-written CAD rules, never updated
    * ``retrieved`` - B2: frozen notes from an earlier run, never updated
    * ``evolved``   - B3/B4: empty CAD sections that the Curator fills
    """
    if mode not in PLAYBOOK_MODES:
        raise ValueError(f"unknown playbook mode: {mode!r}")
    if explicit_path:
        return explicit_path
    if mode == "none":
        return None
    if mode == "static":
        return str(STATIC_RULES_PLAYBOOK)
    if mode == "retrieved":
        return str(retrieved_path or RETRIEVED_NOTES_PLAYBOOK)
    return str(DEFAULT_PLAYBOOK)


def parse_args():
    parser = argparse.ArgumentParser(description="ACE4CAD - CAD domain adaptation")

    # Task configuration
    parser.add_argument("--task_name", type=str, default="cad_seed")
    parser.add_argument("--mode", type=str, default="eval_only",
                        choices=["offline", "online", "eval_only"])
    parser.add_argument("--data_config", type=str, default=str(DEFAULT_DATA_CONFIG))
    parser.add_argument("--llm_profile", type=str, default=str(DEFAULT_PROFILE))

    # Model configuration (overrides the profile when provided)
    parser.add_argument("--api_provider", type=str, default=None,
                        choices=["deepseek", "openai", "sambanova", "together", "commonstack"])
    parser.add_argument("--generator_model", type=str, default=None)
    parser.add_argument("--reflector_model", type=str, default=None)
    parser.add_argument("--curator_model", type=str, default=None)
    parser.add_argument("--max_tokens", type=int, default=None)

    # Training configuration
    parser.add_argument("--num_epochs", type=int, default=1)
    parser.add_argument("--max_num_rounds", type=int, default=3)
    parser.add_argument("--curator_frequency", type=int, default=1)
    parser.add_argument("--eval_steps", type=int, default=100)
    parser.add_argument("--online_eval_frequency", type=int, default=10)
    parser.add_argument("--save_steps", type=int, default=50)
    parser.add_argument("--batch_size", type=int, default=1,
                        help="Generator mini-batch size; >1 uses ACEBatch")

    # CAD execution configuration
    parser.add_argument("--test_workers", type=int, default=4,
                        help="Parallel LLM workers (CAD execution is serialised)")
    parser.add_argument("--timeout_s", type=float, default=120.0,
                        help="Wall-clock timeout per generated CAD program")
    parser.add_argument("--no_roundtrip", action="store_true",
                        help="Skip the STEP export/re-import consistency check")

    # Evaluation helpers
    parser.add_argument("--offset", type=int, default=0,
                        help="Skip the first N samples per split (useful for running remaining slices)")
    parser.add_argument("--limit", type=int, default=None,
                        help="Use only the first N samples per split (smoke tests)")
    parser.add_argument("--initial_playbook_path", type=str, default=None)
    parser.add_argument("--playbook_token_budget", type=int, default=80000)

    # Baseline switches (B0-B4, see docs/PHASE6_PLAN.md)
    parser.add_argument("--playbook-mode", type=str, default="evolved",
                        choices=list(PLAYBOOK_MODES),
                        help="none=B0, static=B1, retrieved=B2, evolved=B3/B4")
    parser.add_argument("--feedback-mode", type=str, default="evidence",
                        choices=["evidence", "text"],
                        help="evidence=geometry brief, text=official ACE wording (B3)")
    parser.add_argument("--no-reflection", action="store_true",
                        help="Skip Reflector and Curator entirely (B0/B1/B2)")
    parser.add_argument("--retrieved-playbook", type=str, default=None,
                        help="Playbook used by --playbook-mode retrieved")
    parser.add_argument("--grading-mode", type=str, default="constraints",
                        choices=["constraints", "execution"],
                        help="constraints=grade geometry (default); execution=only require a "
                             "successful run (ablation A4)")
    parser.add_argument("--ablate-applicability", action="store_true",
                        help="Ablation A2: do not store applicability metadata")
    parser.add_argument("--ablate-curation-passes", action="store_true",
                        help="Ablation A3: disable dedup / promotion / retirement / pruning")
    parser.add_argument("--playbook-top-k", type=int, default=12,
                        help="Retrieve at most K relevant bullets per call (0 = inject full playbook)")
    parser.add_argument("--playbook-always-on", type=int, default=4,
                        help="Number of high-value core bullets always included in Top-K retrieval")
    parser.add_argument("--no-noise-filter", action="store_true",
                        help="Disable hard harness/evaluator noise filtering in Reflector/Curator/Retriever")
    parser.add_argument("--no-concise-rules", action="store_true",
                        help="Disable automatic rule length/sentence compaction in PlaybookStore")

    # Prompt / output configuration
    parser.add_argument("--json_mode", action=argparse.BooleanOptionalAction, default=True,
                        help="Ask the API for JSON output (recommended for CAD)")
    parser.add_argument("--no_ground_truth", action="store_true",
                        help="Reflect without ground truth (for later experiments)")
    parser.add_argument("--save_path", type=str, default="./results")
    return parser.parse_args()


def load_profile(path):
    profile_path = Path(path)
    if not profile_path.exists():
        raise FileNotFoundError(f"LLM profile not found: {profile_path}")
    profile = json.loads(profile_path.read_text(encoding="utf-8-sig"))
    print(f"Loaded LLM profile: {profile_path} ({profile.get('profile', 'unnamed')})")
    print(f"  provider      : {profile['api_provider']}")
    print(f"  models        : {profile['generator_model']} / {profile['reflector_model']} / {profile['curator_model']}")
    print(f"  temperature   : {profile.get('temperature', 0.0)}")
    print(f"  max_tokens    : {profile.get('max_tokens', 4096)}")
    print(f"  extra_body    : {json.dumps(profile.get('extra_body'))}")
    return profile


def preprocess_data(
    task_name,
    data_config,
    mode,
    limit,
    run_root,
    timeout_s,
    verify_roundtrip,
    feedback_mode="evidence",
    grading_mode="constraints",
    offset=0,
):
    """Load CAD tasks and wrap them in a DataProcessor."""
    config_path = Path(data_config)
    if not config_path.exists():
        raise FileNotFoundError(f"Data config not found: {config_path}")
    configs = json.loads(config_path.read_text(encoding="utf-8-sig"))
    if task_name not in configs:
        raise KeyError(f"Task '{task_name}' not in {config_path}: {sorted(configs)}")
    config = configs[task_name]

    processor = DataProcessor(
        task_name=task_name,
        run_root=str(Path(run_root) / "cad_runs"),
        timeout_s=timeout_s,
        verify_roundtrip=verify_roundtrip,
        feedback_mode=feedback_mode,
        grading_mode=grading_mode,
    )

    def _resolve(path_str):
        path = Path(path_str)
        return path if path.is_absolute() else REPO_ROOT / path

    def _load(key):
        if key not in config:
            return None
        samples = processor.process_task_data(load_data(str(_resolve(config[key]))))
        if offset:
            samples = samples[offset:]
        if limit is not None:
            samples = samples[:limit]
        return samples

    if mode in ("online", "eval_only"):
        test_samples = _load("test_data")
        if test_samples is None:
            raise ValueError(f"{mode} mode requires 'test_data' in the config")
        return None, None, test_samples, processor

    train_samples = _load("train_data")
    val_samples = _load("val_data")
    if train_samples is None or val_samples is None:
        raise ValueError("offline mode requires 'train_data' and 'val_data'")
    test_samples = _load("test_data") or []
    return train_samples, val_samples, test_samples, processor


def load_initial_playbook(path):
    """Read a playbook written by ACE (which may use the platform encoding).

    ACE writes playbook files with ``open(path, "w")`` - on Windows that is the
    locale codec (GBK here), so a playbook containing a symbol such as pi is not
    valid UTF-8. Try UTF-8 first, then the locale codec, then a lossless
    fallback.
    """
    if not (path and os.path.exists(path)):
        return None
    raw = Path(path).read_bytes()
    for encoding in ("utf-8-sig", "utf-8", locale.getpreferredencoding(False), "latin-1"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def next_global_id_after(playbook_text: str) -> int:
    """Smallest global id that does not collide with an existing playbook.

    ACE initialises ``next_global_id = 1`` regardless of the initial playbook;
    warm-starting from an existing playbook therefore reused ids such as
    ``cfp-00023`` for new entries.  The app pipeline already derives the next
    id from the text (``app.pipeline._next_global_id``); the experiment runner
    must do the same when an initial playbook is provided.
    """
    suffixes = [int(match) for match in re.findall(r"(?m)^\[[a-z]+-(\d+)\]", playbook_text or "")]
    return max(suffixes, default=0) + 1


def main():
    args = parse_args()

    profile = load_profile(args.llm_profile)
    api_provider = args.api_provider or profile["api_provider"]
    generator_model = args.generator_model or profile["generator_model"]
    reflector_model = args.reflector_model or profile["reflector_model"]
    curator_model = args.curator_model or profile["curator_model"]
    temperature = float(profile.get("temperature", 0.0))
    extra_body = profile.get("extra_body")
    max_tokens = args.max_tokens or int(profile.get("max_tokens", 4096))

    print(f"\n{'=' * 60}")
    print("ACE4CAD")
    print(f"{'=' * 60}")
    print(f"Task: {args.task_name} | Mode: {args.mode.upper()}")
    print(f"Generator model: {generator_model} | max_tokens: {max_tokens}")
    print(f"{'=' * 60}\n")

    run_root = Path(args.save_path) / "cad_runs"
    run_root.mkdir(parents=True, exist_ok=True)

    train_samples, val_samples, test_samples, processor = preprocess_data(
        task_name=args.task_name,
        data_config=args.data_config,
        mode=args.mode,
        limit=args.limit,
        run_root=args.save_path,
        timeout_s=args.timeout_s,
        verify_roundtrip=not args.no_roundtrip,
        feedback_mode=args.feedback_mode,
        grading_mode=args.grading_mode,
        offset=args.offset,
    )

    playbook_path = resolve_initial_playbook(
        args.playbook_mode, args.initial_playbook_path, args.retrieved_playbook
    )
    initial_playbook = load_initial_playbook(playbook_path)
    print(f"Baseline: playbook_mode={args.playbook_mode} | "
          f"feedback_mode={args.feedback_mode} | reflection={'off' if args.no_reflection else 'on'}")
    print("Initial playbook:", playbook_path if initial_playbook else "(empty)")
    if initial_playbook:
        missing = [name for name in CAD_SECTIONS if f"## {name}" not in initial_playbook]
        if missing and args.playbook_mode == "evolved":
            print(f"  WARNING: playbook is missing {len(missing)} CAD section(s): {missing}")
            print(f"  New bullets for those sections will fall back to OTHERS. "
                  f"Template: {DEFAULT_PLAYBOOK}")

    # Playbook sidecar (applicability / evidence / status) lives next to results.
    filter_noise = not args.no_noise_filter
    enforce_concise = not args.no_concise_rules
    store = make_store(
        args.save_path,
        ablate_applicability=args.ablate_applicability,
        ablate_curation_passes=args.ablate_curation_passes,
        filter_noise=filter_noise,
        enforce_concise=enforce_concise,
    )

    retriever = (
        PlaybookRetriever(
            top_k=args.playbook_top_k,
            always_on_k=args.playbook_always_on,
            use_applicability=not args.ablate_applicability,
            filter_noise=filter_noise,
        )
        if args.playbook_top_k > 0
        else None
    )

    # Custom agents: CAD prompts for all three roles, stock ACE otherwise.
    # Clients are constructed here because injected agents need them; ACE builds
    # the same clients internally for its own defaults (no network calls).
    gen_client, ref_client, cur_client = initialize_clients(api_provider)
    cad_generator = CadGenerator(
        gen_client, api_provider, generator_model, max_tokens,
        prompt_template=CAD_GENERATOR_PROMPT,
        temperature=temperature,
        extra_body=extra_body,
        retriever=retriever,
        meta_loader=store.load_meta if retriever is not None else None,
    )
    if args.no_reflection:
        reflector = NoOpReflector()
        curator = NoOpCurator()
    else:
        reflector = CadReflector(
            ref_client, api_provider, reflector_model, max_tokens,
            prompt_template=CAD_REFLECTOR_PROMPT,
            prompt_template_no_gt=CAD_REFLECTOR_PROMPT_NO_GT,
            temperature=temperature, extra_body=extra_body,
            filter_noise=filter_noise,
        )
        curator = CadCurator(
            cur_client, api_provider, curator_model, max_tokens,
            store=store,
            prompt_template=CAD_CURATOR_PROMPT,
            prompt_template_no_gt=CAD_CURATOR_PROMPT_NO_GT,
            temperature=temperature, extra_body=extra_body,
        )

    AceCls = ACEBatch if args.batch_size > 1 else ACE
    ace_system = AceCls(
        api_provider=api_provider,
        generator_model=generator_model,
        reflector_model=reflector_model,
        curator_model=curator_model,
        max_tokens=max_tokens,
        initial_playbook=initial_playbook,
        temperature=temperature,
        extra_body=extra_body,
        generator=cad_generator,
        reflector=reflector,
        curator=curator,
    )
    if initial_playbook:
        # Warm start: continue numbering after the largest existing bullet id,
        # otherwise the curator reuses ids that already exist in the snapshot.
        ace_system.next_global_id = next_global_id_after(initial_playbook)
    if args.playbook_mode == "none":
        # ACE falls back to its default section template for a falsy playbook;
        # B0 must start with literally nothing in context.
        ace_system.playbook = ""
        ace_system.best_playbook = ""

    config = {
        "num_epochs": args.num_epochs,
        "max_num_rounds": args.max_num_rounds,
        "curator_frequency": args.curator_frequency,
        "eval_steps": args.eval_steps,
        "online_eval_frequency": args.online_eval_frequency,
        "save_steps": args.save_steps,
        "playbook_token_budget": args.playbook_token_budget,
        "task_name": args.task_name,
        "mode": args.mode,
        "json_mode": args.json_mode,
        "no_ground_truth": args.no_ground_truth,
        "save_dir": args.save_path,
        "test_workers": args.test_workers,
        "initial_playbook_path": playbook_path,
        "playbook_mode": args.playbook_mode,
        "feedback_mode": args.feedback_mode,
        "grading_mode": args.grading_mode,
        "reflection_enabled": not args.no_reflection,
        "ablate_applicability": args.ablate_applicability,
        "ablate_curation_passes": args.ablate_curation_passes,
        "playbook_top_k": args.playbook_top_k,
        "playbook_always_on": args.playbook_always_on,
        "noise_filter": filter_noise,
        "enforce_concise_rules": enforce_concise,
        "cad_playbook_meta": str(store.meta_path),
        "cad_playbook_audit": str(store.audit_path),
        "api_provider": api_provider,
        "batch_size": args.batch_size,
        # Reproducibility: the exact generation settings of this run
        "llm_profile": str(args.llm_profile),
        "temperature": temperature,
        "extra_body": extra_body,
        "max_tokens": max_tokens,
        "cad_timeout_s": args.timeout_s,
        "cad_verify_roundtrip": not args.no_roundtrip,
        "cad_data_config": str(args.data_config),
        "offset": args.offset,
        "limit": args.limit,
    }

    try:
        results = ace_system.run(
            mode=args.mode,
            train_samples=train_samples,
            val_samples=val_samples,
            test_samples=test_samples,
            data_processor=processor,
            config=config,
        )
    finally:
        # Always persist execution evidence, even if ACE aborts mid-run.
        summary_path = processor.write_summary(Path(args.save_path) / "cad_execution_summary.json")
        print("\nCAD execution summary:")
        print(json.dumps(processor.stats(), ensure_ascii=False, indent=2))
        print(f"Summary written to {summary_path}")
        print("\nReflection stats (geometry-grounded validation):")
        print(json.dumps(reflector.reflection_stats(), ensure_ascii=False, indent=2))

        quality = store.quality_report(ace_system.playbook)
        if hasattr(curator, "curation_stats"):
            quality.update(curator.curation_stats())
        if hasattr(cad_generator, "retrieval_stats"):
            quality["retrieval"] = cad_generator.retrieval_stats()
        quality["meta_path"] = str(store.meta_path)
        quality["audit_path"] = str(store.audit_path)
        quality_path = Path(args.save_path) / "playbook_quality.json"
        quality_path.write_text(
            json.dumps(quality, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("\nPlaybook quality (sidecar-tracked):")
        print(json.dumps(quality, ensure_ascii=False, indent=2))
        print(f"Quality written to {quality_path}")

    return results


if __name__ == "__main__":
    main()
