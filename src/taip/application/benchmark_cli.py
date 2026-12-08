"""Run the timetable pilot offline or explicitly against a live provider."""

import argparse
import json

from taip.benchmark.pilot import run_case, summarize, verify_reference
from taip.benchmark.pilot_cases import PILOT_CASES, PILOT_VERSION
from taip.mathematical_verification.timetable_verifier import TimetableVerifier


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", choices=[case.case_id for case in PILOT_CASES])
    parser.add_argument("--live", action="append", choices=["gemini", "groq", "gemma"],
                        help="Run the chosen live provider (two API calls per case).")
    args = parser.parse_args()
    cases = [case for case in PILOT_CASES if not args.case or case.case_id in args.case]
    verifier = TimetableVerifier()
    reference = [row for case in cases for row in verify_reference(case, verifier)]
    report = {"dataset_version": PILOT_VERSION, "reference_checks": reference, "models": {}}
    if args.live:
        from taip.ai_integration.config import load_provider_configs
        from taip.application.runtime import build_runtime

        runtime = build_runtime(load_provider_configs())
        try:
            for model_id in dict.fromkeys(args.live):
                provider = runtime.workflow.providers.get_provider(model_id)
                rows = [run_case(case, provider, verifier) for case in cases]
                report["models"][model_id] = {
                    "api_model_id": provider.requested_model_id, "summary": summarize(rows), "cases": rows,
                }
        finally:
            runtime.close()
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if all(row["matches_reference"] for row in reference) else 1


if __name__ == "__main__":
    raise SystemExit(main())
