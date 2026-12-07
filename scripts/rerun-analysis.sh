#!/usr/bin/env bash
# Rerun the whole analysis pipeline (weeks 2-5) from the corpus ELFs and count tables: normalise, baselines,
# learned models and filter, encoding analysis. Needed after any change to the training set
# (normalize/exclude.tsv) or to a stage's rules. About three hours on an Apple-silicon Mac; the two model
# trainings (headroom, encoder) are most of it.
#   scripts/rerun-analysis.sh                 everything, logs in scripts/rerun-analysis.log
#   STAGES="baselines learned" scripts/rerun-analysis.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
PY="$ROOT/.venv/bin/python"; LOG="$ROOT/scripts/rerun-analysis.log"
STAGES="${STAGES:-normalize baselines learned encoding}"
has() { case " $STAGES " in *" $1 "*) return 0;; esac; return 1; }
run() { echo "== $(date +%H:%M:%S) $*" | tee -a "$LOG"; "$@" >> "$LOG" 2>&1; }
: > "$LOG"
if has normalize; then
  for s in extract blocks dedup windows report; do run "$PY" normalize/$s.py; done
fi
if has baselines; then
  run "$PY" baselines/ngram.py
  for w in dyn_lib static_lib dyn_raw; do run "$PY" baselines/bpe.py --weight $w; done
  run "$PY" baselines/dfg.py
  run "$PY" baselines/arise.py
  run "$PY" baselines/arise.py --permissive
  run "$PY" baselines/canon.py
fi
if has learned; then
  run "$PY" learned/headroom.py --context function --epochs 6
  run "$PY" learned/headroom.py --context block --epochs 6
  run "$PY" learned/headroom_baselines.py
  run "$PY" learned/encoder.py --epochs 10          # the configuration of the run kept in week 4 (v3)
  run "$PY" learned/cluster.py --cover 0.9
  run "$PY" learned/hw_filter.py
  run "$PY" learned/funnel.py
  run "$PY" learned/funnel.py --without nsichneu,statemate
  run "$PY" learned/code_lengths.py
  run "$PY" learned/two_port_bound.py
  run "$PY" learned/candidate_scan.py --set train
  run "$PY" learned/candidate_scan.py
fi
if has encoding; then
  run "$PY" encoding/dictionary.py
fi
echo "== $(date +%H:%M:%S) done" | tee -a "$LOG"
