#!/usr/bin/env bash
# Puts one mistake at a time into a copy of the grader, and looks whether the tests notice it. "1/2" is the first of two parts.
set -euo pipefail
cd "$(dirname "$0")/../.."

# -I and not -m: nothing of what is tried is imported by the one that tries it. Otherwise one line in tests/__init__.py could end it.
JOBS=${JOBS:-$(nproc 2>/dev/null || echo 1)} python3 -I -B tests/wrong.py "$@"
