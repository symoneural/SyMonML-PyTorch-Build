#!/usr/bin/env python3
"""Isolate-and-exercise the actual multi-stage pipeline wrapper
(SymonTraining/learn_by_interaction/sft_chat_322m/run_2day_pipeline.sh)
with SFT and export replaced by stubs.

Garrett's invariant: an interrupted trainer MUST NOT advance the pipeline
to SFT or export; a successful trainer MUST reach both. The wrapper
itself is what enforces this (via `set -euo pipefail` + exit codes from
the trainer stage), so this test drives the REAL wrapper file in a
disposable fake SymonTraining layout where every sibling script is a
stub that records being called into a marker directory.

The live trainer process is never signalled or touched: the stubs run
their own bash, exit on their own, and live under a fresh tmpdir.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_WRAPPER = REPO_ROOT / "SymonTraining/learn_by_interaction/sft_chat_322m/run_2day_pipeline.sh"


def _write_stub(path: Path, marker: Path, exit_env_var: str | None, default_exit: int) -> None:
    """Write a bash stub that records ONE line per invocation into `marker`
    and exits with either the integer in `${exit_env_var}` (if set) or the
    `default_exit` value. Argv is recorded verbatim.
    """
    exit_expr = f'${{{exit_env_var}:-{default_exit}}}' if exit_env_var else str(default_exit)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "#!/usr/bin/env bash\n"
        "set -u\n"
        f"echo \"CALL $0 $@\" >> \"{marker}\"\n"
        f"exit {exit_expr}\n"
    )
    path.chmod(0o755)


def _count_calls(marker: Path) -> int:
    if not marker.exists():
        return 0
    return sum(1 for line in marker.read_text().splitlines() if line.startswith("CALL"))


class PipelineWrapperInterruptIsolationTests(unittest.TestCase):

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="pipe-wrap-")
        self.tmp = Path(self._tmp.name)
        stack_root = self.tmp / "SymonStack"
        self.training_root = stack_root / "SymonTraining"
        self.sft_dir = self.training_root / "learn_by_interaction" / "sft_chat_322m"
        self.trainer_dir = self.training_root / "learn_by_bin" / "fineweb_322m"
        self.deploy_dir = self.training_root / "deploy"

        # Copy the REAL pipeline wrapper byte-for-byte into the fake layout so
        # the test exercises the actual script, not a local re-implementation.
        self.wrapper = self.sft_dir / "run_2day_pipeline.sh"
        self.sft_dir.mkdir(parents=True)
        self.trainer_dir.mkdir(parents=True)
        self.deploy_dir.mkdir(parents=True)
        shutil.copyfile(REAL_WRAPPER, self.wrapper)
        self.wrapper.chmod(0o755)

        # Marker directory — one file per stage records every invocation.
        self.markers = self.tmp / "markers"
        self.markers.mkdir()
        self.m_trainer = self.markers / "trainer_calls.log"
        self.m_sft = self.markers / "sft_calls.log"
        self.m_export = self.markers / "export_calls.log"

        # Trainer stub (used by BOTH pipeline stage 1 AND stage 2).
        # Exit code comes from the TRAINER_EXIT env var so each test can
        # pick "clean success" (0) or "handled Ctrl+C" (130).
        _write_stub(self.trainer_dir / "run_15k.sh", self.m_trainer,
                    exit_env_var="TRAINER_EXIT", default_exit=0)
        # SFT and export stubs always exit 0; the fact that they ran is
        # what the test asserts, not what they returned.
        _write_stub(self.sft_dir / "run_sft_full.sh", self.m_sft,
                    exit_env_var=None, default_exit=0)
        _write_stub(self.deploy_dir / "run_export.sh", self.m_export,
                    exit_env_var=None, default_exit=0)

        # Sanity: wrapper computes STACK_ROOT as TRAINING_ROOT/..; it checks
        # for engine/cpp/src/llama.cpp. Leave that path absent so no
        # --llama-cpp-dir arg is added; the export stub still gets called
        # with the two base args and we assert on *presence*, not argv shape.

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run_wrapper(self, trainer_exit: int, timeout_s: float = 60.0) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["TRAINER_EXIT"] = str(trainer_exit)
        # Make sure nothing on PATH shadows our stubs (the wrapper uses
        # absolute paths, so PATH shouldn't matter, but be explicit).
        env["PATH"] = "/usr/bin:/bin"
        # Run with its own session so a stray test-driver signal can't reach
        # the stubs; this is a plain subprocess, not sudo/systemd.
        return subprocess.run(
            ["bash", str(self.wrapper)],
            capture_output=True, text=True, env=env, timeout=timeout_s,
            start_new_session=True,
        )

    # ---- scenario A: interrupted trainer ------------------------------
    def test_interrupted_trainer_stops_pipeline_before_sft_and_export(self) -> None:
        r = self._run_wrapper(trainer_exit=130)

        # set -euo pipefail propagates the trainer stub's exit code.
        self.assertEqual(
            r.returncode, 130,
            f"wrapper should propagate the trainer's 130; got {r.returncode}\n"
            f"stdout:\n{r.stdout}\nstderr:\n{r.stderr}"
        )
        # Stage 1 fired, Stage 2 did NOT.
        trainer_calls = _count_calls(self.m_trainer)
        self.assertEqual(
            trainer_calls, 1,
            f"trainer should be invoked exactly once (stage 1) and stop there; "
            f"got {trainer_calls} calls\nmarker:\n{self.m_trainer.read_text() if self.m_trainer.exists() else '(none)'}"
        )
        # SFT and export MUST NOT have been invoked.
        self.assertEqual(_count_calls(self.m_sft), 0,
                         "SFT stub was called despite trainer interrupt")
        self.assertEqual(_count_calls(self.m_export), 0,
                         "export stub was called despite trainer interrupt")
        self.assertFalse(self.m_sft.exists(),
                         "SFT marker file exists; SFT stub ran when it shouldn't")
        self.assertFalse(self.m_export.exists(),
                         "export marker file exists; export stub ran when it shouldn't")

    # ---- scenario B: successful trainer -------------------------------
    def test_successful_trainer_reaches_both_sft_and_export(self) -> None:
        r = self._run_wrapper(trainer_exit=0)

        self.assertEqual(
            r.returncode, 0,
            f"wrapper should exit 0 on clean trainer; got {r.returncode}\n"
            f"stdout:\n{r.stdout}\nstderr:\n{r.stderr}"
        )
        # Trainer runs TWICE (stages 1 and 2 both call run_15k.sh).
        self.assertEqual(_count_calls(self.m_trainer), 2,
                         f"trainer should be invoked twice (stages 1+2); "
                         f"got {_count_calls(self.m_trainer)}")
        # SFT and export each run exactly once.
        self.assertEqual(_count_calls(self.m_sft), 1,
                         "SFT stub should be invoked exactly once after successful training")
        self.assertEqual(_count_calls(self.m_export), 1,
                         "export stub should be invoked exactly once after SFT")
        # Final banner proves the wrapper ran all 4 stages end-to-end.
        self.assertIn("2-DAY PIPELINE COMPLETE", r.stdout)

    # ---- scenario C: trainer exits non-zero but not 130 ---------------
    def test_any_nonzero_trainer_exit_stops_pipeline(self) -> None:
        """Defense-in-depth. Even if a future bug changes the handled-SIGINT
        exit code from 130 to something else, `set -e` in the wrapper must
        still stop the pipeline. Pick a non-130 non-zero code so this test
        doesn't collapse into scenario A."""
        r = self._run_wrapper(trainer_exit=7)
        self.assertEqual(r.returncode, 7)
        self.assertEqual(_count_calls(self.m_trainer), 1)
        self.assertEqual(_count_calls(self.m_sft), 0)
        self.assertEqual(_count_calls(self.m_export), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
