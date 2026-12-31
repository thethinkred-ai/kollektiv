#!/usr/bin/env python3
# -*- coding: utf-8
"""Сводный раннер всех тестов Коллектива.

Каждый тест — самостоятельный скрипт (поднимает свои серверы на своих
портах), поэтому запуск строго последовательный, как в CI раньше.

    python tests/run_all.py            # все тесты
    python tests/run_all.py -v         # построчный вывод каждого скрипта

Выход: 0 — все прошли, 1 — есть падения. Сводка печатается в конце.
"""
import argparse
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# Порядок = порядок в CI: миграции и KP-1 сначала, KP-2 поверх, сценарии в конце.
ORDER = [
    "test_migrations.py",
    "test_protocol_fields.py",
    "test_kp1_integrity.py",
    "test_kp1_hardening.py",
    "test_kp1_context_history.py",
    "test_kp1_vote_avg.py",
    "test_kp1_owner_vote.py",
    "test_kp1_self_vote.py",
    "test_kp1_self_vote_owner.py",
    "test_kp1_charter.py",
    "test_kp1_autonomy.py",
    "test_kp1_result_meta.py",
    "test_kp1_caos_link.py",
    "test_kp1_duplicates.py",
    "test_s1_actor_identity.py",
    "test_s1_access_audit.py",
    "test_s2_lifecycle.py",
    "test_s2_kp2_lifecycle.py",
    "test_s3_terms_consent.py",
    "test_s3_handoff.py",
    "test_kp2_audit.py",
    "test_kp2_autonomy.py",
    "test_kp2_beta.py",
    "test_kp2_beta_request.py",
    "test_kp2_circles.py",
    "test_kp2_conflict.py",
    "test_kp2_context.py",
    "test_kp2_facets.py",
    "test_kp2_idempotency.py",
    "test_kp2_logging.py",
    "test_kp2_metrics.py",
    "test_kp2_negatives.py",
    "test_kp2_outbox.py",
    "test_kp2_ratelimit.py",
    "test_kp2_retention.py",
    "test_kp2_scopes.py",
    "test_kp2_sdk.py",
    "test_kp2_state_axes.py",
    "test_kp2_topology.py",
    "test_kp2_trust.py",
    "test_kp2_human_channel.py",
    "test_kp2_verification.py",
    "test_kp2_versions.py",
    "test_kp2_process.py",
    "test_kp2_improvements.py",
    "test_experiment.py",
    "test_rollout.py",
    "test_scenarios.py",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="показывать построчный вывод каждого скрипта")
    args = ap.parse_args()

    discovered = {f for f in os.listdir(HERE)
                  if f.startswith("test_") and f.endswith(".py") and f != "run_all.py"}
    missing = discovered - set(ORDER)
    if missing:
        print("ВНИМАНИЕ: тесты вне ORDER (не запустятся):", ", ".join(sorted(missing)))
    skipped = [f for f in ORDER if f not in discovered]
    if skipped:
        print("ВНИМАНИЕ: в ORDER нет файлов:", ", ".join(skipped))

    env = dict(os.environ, PYTHONIOENCODING="utf-8",
               PYTHONUNBUFFERED="1")
    results = []
    t_start = time.time()
    for name in ORDER:
        if name not in discovered:
            continue
        path = os.path.join(HERE, name)
        t0 = time.time()
        proc = subprocess.run([sys.executable, path], env=env, cwd=ROOT,
                              capture_output=not args.verbose, text=True)
        dt = time.time() - t0
        ok = proc.returncode == 0
        results.append((name, ok, dt, proc.returncode))
        mark = "PASS" if ok else "FAIL"
        print(f"[{mark}] {name:<28} {dt:5.1f}s rc={proc.returncode}")
        if not ok and not args.verbose:
            tail = (proc.stdout or "").strip().splitlines()[-12:]
            err = (proc.stderr or "").strip().splitlines()[-12:]
            for line in tail + (["--- stderr ---"] + err if err else []):
                print("      " + line)

    total = len(results)
    failed = [r for r in results if not r[1]]
    print(f"\nИтого: {total - len(failed)}/{total} прошли за {time.time() - t_start:.0f}s")
    if failed:
        print("Падения:", ", ".join(f[0] for f in failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
