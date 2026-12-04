#!/usr/bin/env bash
# Start Kimina with transparent huge pages disabled for the server and every Lean child process.
# Why: on this host memory is fragmented, so Lean's huge-page faults trigger failed kernel
# compaction; importing Mathlib then took 60-175 s of kernel time instead of ~4 s.
# PR_SET_THP_DISABLE (41) is inherited across fork/exec, so REPLs and ast-export get it too.
cd "$(dirname "$0")"
export PATH="$HOME/.elan/bin:$PWD/.venv/bin:$PATH" VIRTUAL_ENV="$PWD/.venv"
exec python -c 'import ctypes, os, sys
assert ctypes.CDLL(None).prctl(41, 1, 0, 0, 0) == 0
os.execvp("python", ["python", "-m", "server"])'
