import argparse
import json
import sys
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import colorama

from .config import build_config
from .engine import run

colorama.init()


def _parse_args(argv=None):
    p = argparse.ArgumentParser(
        description=(
            "ResuAlign-Lite · 本地简历对齐工具：模型只提议，确定性门禁逐条裁决。"
        ),
        epilog=(
            "示例：python -m resualign.cli resume.txt --jd-file jd.txt --quiet\n"
            "网页工作台（http://127.0.0.1:8000）可用 Ctrl+K 零模型快速看缺口；\n"
            "离线门禁回归：PYTHONPATH=src python benchmarks/run_benchmark.py --offline。"
            "构造用例的通过数只说明门禁规则，不代表真实模型可用率。"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("resume", type=Path, nargs="?", help="Path to resume file (PDF/DOCX/txt)")
    jd_group = p.add_mutually_exclusive_group()
    jd_group.add_argument("--jd", "-j", help="Job description text (inline)")
    jd_group.add_argument("--jd-file", type=Path, help="Path to job description file")
    jd_group.add_argument(
        "--jd-url",
        help=(
            "DEPRECATED: backend crawling was retired (de-bloat). "
            "Paste the JD text or use the browser userscript instead."
        ),
    )
    p.add_argument("--provider", help="LLM provider (deepseek/openrouter/ollama)")
    p.add_argument("--api-key", help="API key (overrides .env/env)")
    p.add_argument("--model", "-m", help="Model name")
    p.add_argument(
        "--output-dir", type=Path, default=Path.cwd(),
        help="Directory for JSON report (default: current dir)",
    )
    p.add_argument(
        "--quiet", "-q", action="store_true",
        help="Only print score and report path (no detail output)",
    )
 
    return p.parse_args(argv)


def _colorize_score(score: int) -> str:
    if score >= 80:
        return f"\x1b[92m{score}\x1b[0m"
    elif score >= 50:
        return f"\x1b[93m{score}\x1b[0m"
    else:
        return f"\x1b[91m{score}\x1b[0m"


def main(argv=None):
    args = _parse_args(argv)

    if args.resume is None:
        print(
            "Error: resume file is required.",
            file=sys.stderr,
        )
        sys.exit(2)

    config = build_config(
        provider=args.provider,
        api_key=args.api_key,
        model=args.model,
    )

    if not config.is_llm_configured:
        print(
            "Error: LLM not configured. Set via --api-key, .env file, "
            f"or {config.provider.upper()}_API_KEY environment variable, "
            "or switch to Ollama local node.",
            file=sys.stderr,
        )
        sys.exit(1)

    t0 = time.monotonic()

    try:
        from .parser import extract_text
        resume_text = extract_text(args.resume)
    except Exception as e:
        print(f"Error reading resume: {e}", file=sys.stderr)
        sys.exit(1)
    print(f"[OK] {len(resume_text)} chars extracted from {args.resume.name}")

    jd_text = None
    if args.jd_url:
        # De-bloat: backend crawling retired; a URL no longer fetches
        # anything server-side.
        print(
            "Error: --jd-url was retired (backend crawling removed). "
            "Copy the JD text and pass it with --jd or --jd-file, "
            "or use the browser userscript.",
            file=sys.stderr,
        )
        sys.exit(1)
    elif args.jd_file:
        try:
            jd_text = args.jd_file.read_text(encoding="utf-8")
        except Exception as e:
            print(f"Error reading JD file: {e}", file=sys.stderr)
            sys.exit(1)
        print(f"[OK] JD: {len(jd_text)} chars from {args.jd_file.name}")
    elif args.jd:
        jd_text = args.jd
        print(f"[OK] JD: {len(jd_text)} chars (inline)")

    def on_stage(stage, message):
        if not args.quiet:
            print(f"[{stage}] {message}", file=sys.stderr)

    report = run(config, resume_text, jd_text, on_stage=on_stage)
    report.elapsed_seconds = round(time.monotonic() - t0, 1)

    # Terminal output
    colored_score = _colorize_score(report.score)
    print(f"Score: {colored_score} /100")

    if not args.quiet:
        skills_str = ",".join(report.skills[:10]) if report.skills else "none"
        print(f"Skills: {skills_str}")
        if report.issues:
            for i in report.issues:
                print(f"  ! {i}")
        if report.diffs:
            sep = "-" * 50
            for i, d in enumerate(report.diffs, 1):
                if i > 1:
                    print(f"  {sep}")
                tag = f" [{d.confidence.upper()}]" if d.confidence else " [MEDIUM]"
                print(f"  #{i}{tag} {d.reason}")
                if d.original:
                    print(f"    - {d.original[:120]}")
                print(f"    + {d.proposed[:120]}")
        print(f"Time: {report.elapsed_seconds}s | Model: {config.model}")
 
    # JSON output
    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = output_dir / f"resualign-report-{ts}.json"

    report_dict = asdict(report)
    json_path.write_text(
        json.dumps(report_dict, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"[OK] Report saved: {json_path}")


if __name__ == "__main__":
    main()
