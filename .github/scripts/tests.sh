#!/usr/bin/env bash
# The tests of the grader and of the recorder. They need Python, bash and jq, no network and no package.
set -euo pipefail
cd "$(dirname "$0")/../.."

# A branch that must not be merged yet has a file HOLD: one line that says why, and until when. It is looked for before the first test
# runs, because a test could take it away, and said in the end, so that everything else is seen. A link is not followed, because the
# log is public. It is a help and no wall: whoever can write to the branch can take the file out of it.
# In braces and with exit, because bash reads a script while it runs, and a test could write into this one.
{
  waits=""
  if [ -f HOLD ] && [ ! -L HOLD ]; then
    waits="Not to be merged yet: $(head -n 1 HOLD)"
  elif [ -e HOLD ] || [ -L HOLD ]; then
    waits="Not to be merged yet: HOLD is not a plain file."
  fi

  python3 --version
  python3 -B -m unittest discover --start-directory tests --top-level-directory .

  if [ -n "$waits" ]; then
    echo "$waits"
    exit 1
  fi
  exit
}
