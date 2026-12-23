"""Generate every synthetic dataset for DataHub AI.

Usage (from the repository root):
    python -m scripts.synthetic_data.generate_all --seed 42 --output-dir sample_data
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from . import gen_activity, gen_approvals, gen_dictionary, gen_hr, gen_rag_eval, gen_users, gen_validation_cases
from .common import DEFAULT_SEED


def generate_all(seed: int, output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    users_path, users = gen_users.generate(seed, output_dir)
    return [
        gen_dictionary.generate(output_dir),
        users_path,
        gen_hr.generate(users, output_dir),
        gen_activity.generate(seed, users, output_dir),
        gen_approvals.generate(seed, users, output_dir),
        gen_validation_cases.generate(output_dir),
        gen_rag_eval.generate(output_dir),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="master random seed (default: 42)")
    parser.add_argument("--output-dir", type=Path, default=Path("sample_data"), help="output directory")
    args = parser.parse_args()

    generate_all(args.seed, args.output_dir)
    print(f"Generated synthetic data with seed={args.seed} in {args.output_dir}/")
    for path in sorted(p for p in args.output_dir.rglob("*") if p.is_file()):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        print(f"  {path.relative_to(args.output_dir).as_posix():<60} {path.stat().st_size:>9,} B  sha256:{digest}")


if __name__ == "__main__":
    main()
