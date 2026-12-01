"""Command-line launcher for the development prototype."""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import APP_NAME, APP_VERSION
from .paths import AppPaths
from .services import AppServices


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="mena_medical", description=f"{APP_NAME} development prototype")
    parser.add_argument("--data-dir", help="Writable data folder (default: <app root>/data).")
    parser.add_argument("--smoke-test", action="store_true",
                        help="Build the GUI off-screen, open one topic, one search and one synthetic "
                             "test assessment, then exit.")
    parser.add_argument("--status", action="store_true", help="Print startup status and exit (no GUI).")
    # --status and --smoke-test are non-interactive: they never show the startup
    # consent prompt and never enable session saving, whatever the config says.
    args = parser.parse_args(argv)

    paths = AppPaths.discover(data_dir=args.data_dir)
    services = AppServices.create(paths)
    try:
        if args.status:
            print(f"{APP_NAME} {APP_VERSION} ({services.build_kind})")
            print(f"App root: {paths.root}")
            print(f"Data dir: {services.paths.data_dir}")
            print(services.status.summary())
            print(services.status.session_persistence)
            avail = services.inference.availability()
            print(f"{avail.label} \u2014 {avail.detail}")
            for w in services.status.warnings:
                print(f"Notice: {w}")
            return 0
        from .ui.app import run_app, run_smoke_test  # lazy: tkinter only when needed
        if args.smoke_test:
            obs = run_smoke_test(services)
            assessment = obs["assessment"]
            ok = (len(obs["tiles"]) == 9 and "SYNTHETIC TEST FIXTURE" in str(obs["topic_text"])
                  and obs["final_view"] == "home" and assessment["ok"]
                  and not obs["consent_prompted"] and not obs["session_store_open"])
            print(f"GUI smoke test: {'PASS' if ok else 'FAIL'}")
            print(f"  tiles: {', '.join(obs['tiles'])}")
            print(f"  columns at 500px / 1200px: {obs['columns_at_500px']} / {obs['columns_at_1200px']}")
            print(f"  search 'amber' -> {obs['search_results']}")
            print(f"  synthetic assessment: {' -> '.join(assessment['steps'])} "
                  f"(escalation banner: {'yes' if assessment.get('escalation_banner') else 'no'}, "
                  f"warnings visible: {'yes' if assessment.get('warnings_visible') else 'no'})")
            ref, corr = assessment.get("reference", {}), assessment.get("correction", {})
            print(f"  reference navigation: opened={'yes' if ref.get('opened') else 'no'}, "
                  f"state preserved={'yes' if ref.get('state_preserved') else 'no'}, "
                  f"warnings visible={'yes' if ref.get('warnings_visible') else 'no'}")
            print(f"  acknowledgment recorded, escalation still active: "
                  f"{'yes' if assessment.get('acknowledged_still_active') else 'no'}")
            print(f"  audited correction: outcome={corr.get('outcome')}, now at {corr.get('node')}, "
                  f"escalated={'yes' if corr.get('escalated') else 'no'}")
            print(f"  startup consent prompt shown: {'yes' if obs['consent_prompted'] else 'no'} (headless runs "
                  f"never prompt); session saving active: {'yes' if obs['session_store_open'] else 'no'}")
            print(f"  {obs['status']}")
            print(f"  {services.status.session_persistence}")
            print(f"  {obs['ai']}")
            return 0 if ok else 1
        run_app(services)
        return 0
    finally:
        services.close()


if __name__ == "__main__":
    sys.exit(main())
