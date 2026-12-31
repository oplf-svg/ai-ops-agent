#!/usr/bin/env bash
# Makes the recordings of webhook-platform, and tries the table of causes on them. "sample" is each cause once, "1/4" the first of four
# parts of all of them.
# Needs Docker, .NET and webhook-platform beside it, at the commit that stands in webhook-platform.commit.
set -euo pipefail
cd "$(dirname "$0")/../.."

# In braces and with exit, because bash reads a script while it runs, and what it starts could write into this one.
{
  if [ ! -d webhook-platform ]; then
    echo "webhook-platform is not here."
    exit 1
  fi
  bash webhook-platform/.github/scripts/prepare.sh
  webhook-platform/build/venv/bin/python -B -m recorder "$@"
  webhook-platform/build/venv/bin/python -B -m recorder.check build/recordings "$@"
  exit
}
