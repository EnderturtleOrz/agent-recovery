"""Run the Phase 2 shared-catalog evaluation with the Phase 1 pacing and archive format."""

from pathlib import Path

if __package__:
    from .run_phase1 import main as run_evaluation
else:
    from run_phase1 import main as run_evaluation


def main():
    run_evaluation(phase2=True, driver=Path(__file__))


if __name__ == "__main__":
    main()
