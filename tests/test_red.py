"""What decides whether something is red: the scripts, and what the workflows start. They run for real, with each word that the workflows
give them and some of GitHub's variables. All that they start is a stand-in, and one of those fails.

A "|| true" behind the tests would hide this one as well. So the list of mistakes runs it too (tests/wrong.py: an unchanged copy that does
not pass), and the other way round. Both at once, or a script together with its fingerprint below, are seen only by whoever reads the
change. Only the owner may change a workflow file.
"""

import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS, WORKFLOWS = ROOT / ".github" / "scripts", ROOT / ".github" / "workflows"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
# It writes down how it was started, the first line of it, and fails if it is the one that has to. If it is told a file, it writes into it.
STAND_IN = """#!/bin/sh
words="${0##*/} $*"
echo "${words%%
*}" >> "$CALLS"
[ -z "${WRITES:-}" ] || { printf '%3000s' '' | tr ' ' '\\n'; echo 'echo written >> "$CALLS"'; echo 'exit 0'; } > "$WRITES"
number=0
while read -r line; do number=$((number + 1)); done < "$CALLS"
[ "$number" -ne "$FAILS" ] || exit "$STATUS"
"""
# How something that fails can end: a mistake was found, it was asked for wrongly, there was no test at all, it was killed, it crashed, it
# was ended.
STATUS = (1, 2, 5, 137, 139, 143)
# What stands in the place of what only GitHub knows. A step that asks for anything else is another one than the one that was looked at.
PART = "${{ matrix.part }}"
GITHUB = {
    "${{ steps.pinned.outputs.commit }}": COMMIT, "${{ github.event.pull_request.number }}": "7", "${{ github.token }}": "t", "${{ secrets.BLOCKED_TERMS }}": "terms",
    "${{ github.event.pull_request.base.sha }}": "base", "${{ github.event.pull_request.head.sha }}": "head", "${{ runner.temp }}/pull.json": "temp/pull.json",
    "${{ toJSON(needs) }}": "{}", "${{ github.run_attempt }}": "1"}
VARIABLES = {
    "CI": "true", "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/7/merge", "GITHUB_REPOSITORY": "a/b", "GITHUB_RUN_ATTEMPT": "1",
    "RUNNER_OS": "Linux", "RUNNER_TEMP": "temp"}
AGAIN, BY_HAND = VARIABLES | {"GITHUB_RUN_ATTEMPT": "2"}, VARIABLES | {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main"}


def below(text, depth):
    """What stands at this depth, by its name. It is a small part of YAML, as far as these two files use it."""
    found, name = {}, None
    for line in text.splitlines():
        here = len(line) - len(line.lstrip())
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if here == depth:
            name, sign, value = line.strip().partition(":")
            if not sign or name in found:
                raise ValueError(f"not understood: {line}")
            found[name] = value.strip()
        elif name is None or here < depth:
            raise ValueError(f"not understood: {line}")
        else:
            found[name] += f"\n{line}"
    return found


def top(file):
    return below((WORKFLOWS / file).read_text(encoding="utf-8"), 0)


def jobs(file):
    """Of each job what stands in it, and of each of its steps as well."""
    found = {}
    for name, text in below(top(file)["jobs"], 2).items():
        found[name] = below(text, 4)
        found[name]["steps"] = [below(f"        {step}", 8) for step in re.split(r"(?m)^      - ", found[name]["steps"])[1:]]
    return found


def command(step):
    first, _, more = step["run"].partition("\n")
    if first != "|" and more:
        raise ValueError(f"not understood, its lines belong together: {step['run']}")
    return textwrap.dedent(more) if first == "|" else first


def parts(inside):
    """The parts of a job, or one without a name."""
    return re.findall(r"[^][, ]+", below(below(inside["strategy"], 6)["matrix"], 8)["part"]) if "strategy" in inside else [""]


class Red(unittest.TestCase):
    def setUp(self):
        self.places = {}

    def place(self, real):
        """A folder in which all that is ever started is a stand-in, but for these scripts."""
        if real not in self.places:
            folder = tempfile.TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            self.places[real] = folder = pathlib.Path(folder.name)
            started = [f"bin/{one}" for one in ("python3", "git", "gh", "cp", "jq")] + ["webhook-platform/.github/scripts/prepare.sh", "webhook-platform/build/venv/bin/python"]
            for one in [*started, *(f".github/scripts/{script.name}" for script in SCRIPTS.iterdir())]:
                (folder / one).parent.mkdir(parents=True, exist_ok=True)
                (folder / one).write_text(STAND_IN)
                (folder / one).chmod(0o755)
            for one in real:
                shutil.copy(SCRIPTS / one, folder / ".github" / "scripts" / one)
            (folder / "temp").mkdir()
        return self.places[real]

    def go(self, what, fails=0, status=1, real=(), commit=f"{COMMIT}\n", variables=VARIABLES, env=None):
        """Runs something as GitHub does. How it ended, what it started, and what it handed on."""
        folder = self.place(tuple(real))
        for one, text in {"calls": "", "output": "", "step.sh": what, "webhook-platform.commit": commit}.items():
            if text is None:
                (folder / one).unlink()
            else:
                (folder / one).write_text(text)
        given = {"PATH": f"{folder / 'bin'}:{os.environ['PATH']}", "CALLS": str(folder / "calls"), "FAILS": str(fails), "STATUS": str(status)}
        if variables:
            given |= {"GITHUB_OUTPUT": str(folder / "output"), "GITHUB_STEP_SUMMARY": str(folder / "summary.md")} | variables
        done = subprocess.run(["bash", "-e", "step.sh"], cwd=folder, env=given | (env or {}), capture_output=True, text=True, timeout=60)
        return done.returncode, (folder / "calls").read_text().splitlines(), (folder / "output").read_text()

    def red_at_each(self, what, all_of_it, **more):
        """If nothing fails it is green. If one of those that it starts fails it is red, however that ended, and nothing after it is started."""
        ended, calls, _ = self.go(what, **more)
        self.assertEqual((ended, calls), (0, all_of_it))
        for number, call in enumerate(all_of_it, 1):
            for status in STATUS:
                with self.subTest(fails=call, status=status):
                    ended, calls, _ = self.go(what, fails=number, status=status, **more)
                    self.assertEqual((ended != 0, calls), (True, all_of_it[:number]))

    def started(self, file, variables):
        """What each job starts in its steps, and of each step that it is red when something in it fails."""
        found = {}
        for job, inside in jobs(file).items():
            for part in parts(inside):
                for step in inside["steps"]:
                    if "run" not in step:
                        continue
                    env = {name: part if value == PART else GITHUB[value] for name, value in below(step.get("env", ""), 10).items()}
                    _, calls, _ = self.go(command(step), env=env, variables=variables)
                    if step.get("id") != "pinned":
                        self.assertGreater(len(calls), 0)
                    self.red_at_each(command(step), calls, env=env, variables=variables)
                    found.setdefault(job, []).extend(" ".join(call.split(" ")[:2]) if call.startswith("jq") else call for call in calls)
        return found

    def test_a_step_is_red_when_something_that_it_starts_is(self):
        from_main = f"git -C webhook-platform merge-base --is-ancestor {COMMIT} origin/main"
        self.assertEqual(self.started("ci.yml", VARIABLES), {
            "tests": ["tests.sh "], "wrong": ["wrong.sh 1/2", "wrong.sh 2/2"], "sample": [from_main, "record.sh sample"],
            "blocked-terms": ["cp .github/scripts/blocked_terms.py temp/blocked_terms.py", "gh api repos/a/b/pulls/7", "python3 -I temp/blocked_terms.py"],
            "ci": ["jq --raw-output", "jq --exit-status"]})
        self.assertEqual(self.started("record.yml", BY_HAND), {"record": [one for part in "1234" for one in (from_main, f"record.sh {part}/4")]})

    def test_a_script_is_red_when_something_that_it_starts_is(self):
        starts = {"tests.sh": [([], ["python3 --version", "python3 -B -m unittest discover --start-directory tests --top-level-directory ."])]}
        starts["wrong.sh"] = [([part], [f"python3 -I -B tests/wrong.py {part}"]) for part in parts(jobs("ci.yml")["wrong"])]
        starts["record.sh"] = [
            ([part], ["prepare.sh ", f"python -B -m recorder {part}", f"python -B -m recorder.check build/recordings {part}"]) for part in ["sample", *parts(jobs("record.yml")["record"])]]
        self.assertEqual(sorted(starts), sorted(script.name for script in SCRIPTS.iterdir()))
        for script, ways in starts.items():
            for words, all_of_it in ways:
                what = " ".join(["bash", f".github/scripts/{script}", *words])
                with self.subTest(what):
                    self.red_at_each(what, all_of_it, real=[script])
                    # At another attempt, by hand, and on a computer that is not GitHub's as well.
                    for variables in (AGAIN, BY_HAND, {}):
                        self.assertEqual(self.go(what, real=[script], variables=variables)[:2], (0, all_of_it))
                        self.assertEqual([self.go(what, fails=number, real=[script], variables=variables)[0] for number in range(1, len(all_of_it) + 1)], [1] * len(all_of_it))

    def test_nothing_that_a_script_starts_can_write_what_comes_next(self):
        for script, words in (("tests.sh", ""), ("record.sh", "sample")):
            with self.subTest(script):
                what = f"bash .github/scripts/{script} {words}"
                ended, calls, _ = self.go(what, real=[script])
                self.assertEqual(ended, 0)
                self.assertEqual(self.go(what, real=[script], env={"WRITES": f".github/scripts/{script}"})[:2], (0, calls))

    def test_no_script_asks_where_it_runs(self):
        """Then it could be green on GitHub only, where none of the stand-ins above can see it. Some ways to ask are refused here: a variable
        but JOBS and waits, a list of them, how something ended, where it runs. There are more ways, so a change of a script is read as well
        (its fingerprint below)."""
        for script in sorted(SCRIPTS.iterdir()):
            first, _, text = script.read_text(encoding="utf-8").partition("\n")
            with self.subTest(script.name):
                self.assertEqual(first, "#!/usr/bin/env bash")
                self.assertLessEqual(set(re.findall(r"\$\{?!?([A-Za-z_]\w*)", text)), {"JOBS", "waits"})
                self.assertEqual(re.findall(
                    r"\b(?:env|printenv|declare|compgen|typeset|export|trap|eval|pwd|uname|hostname)\b|\bset\b(?! -euo pipefail$)|\s-v\b|\$\{?[?!]|"
                    r"PIPESTATUS|GITHUB|RUNNER|\bCI\b|/proc|/home|/etc", text, re.MULTILINE), [])

    def test_the_recorder_is_red_without_the_platform(self):
        ended, calls, _ = self.go("rm -r webhook-platform\nbash .github/scripts/record.sh sample", real=["record.sh"])
        self.assertEqual((ended, calls), (1, []))

    def test_nothing_passes_over_what_is_red(self):
        whens = []
        for file in ("ci.yml", "record.yml"):
            # No defaults and no environment for all of it, and in a job and a step only what is known to change nothing.
            self.assertLessEqual(top(file).keys(), {"name", "on", "permissions", "concurrency", "jobs"})
            for job, inside in jobs(file).items():
                self.assertLessEqual(inside.keys(), {"name", "needs", "if", "runs-on", "timeout-minutes", "permissions", "strategy", "outputs", "steps"}, job)
                self.assertEqual(inside["runs-on"], "ubuntu-24.04")
                whens += [(job, "", inside["if"])] if "if" in inside else []
                for step in inside["steps"]:
                    self.assertLessEqual(step.keys(), {"id", "name", "if", "uses", "with", "run", "env"}, job)
                    whens += [(job, (step.get("run") or step["uses"]).split("@")[0].split(" ")[0], step["if"])] if "if" in step else []
        # These are all that is ever left out. If the platform's commit is not there, the step above it is red.
        there, always = "${{ steps.pinned.outputs.commit }}", "${{ always() }}"
        self.assertEqual(whens, [
            ("tests", "actions/upload-artifact", always), ("sample", "actions/checkout", there), ("sample", "git", there), ("sample", "actions/setup-dotnet", there),
            ("sample", "bash", there), ("sample", "actions/upload-artifact", always), ("ci", "", always),
            ("record", "", "${{ github.ref == 'refs/heads/main' }}"), ("record", "actions/upload-artifact", always)])

    def test_it_runs_when_it_has_to(self):
        # A run by hand could report the required check without having looked at the commits, and one that is filtered out never ends.
        self.assertEqual(top("ci.yml")["on"].split(), ["pull_request:", "types:", "[opened,", "synchronize,", "reopened,", "edited]"])
        self.assertEqual(top("record.yml")["on"].split(), ["workflow_dispatch:"])
        # What can print lines of the code waits until no private term is in it.
        self.assertEqual({job: inside.get("needs") for job, inside in jobs("ci.yml").items()}, {
            "blocked-terms": None, "tests": "blocked-terms", "wrong": "blocked-terms", "sample": "blocked-terms", "ci": "[blocked-terms, tests, wrong, sample]"})

    def test_no_part_is_left_out(self):
        for file, job in (("ci.yml", "wrong"), ("record.yml", "record")):
            inside = jobs(file)[job]
            strategy = below(inside["strategy"], 6)
            # Nothing is taken out of it afterwards, and one part that is red ends no other one.
            self.assertEqual((below(strategy.pop("matrix"), 8).keys(), strategy), ({"part"}, {"fail-fast": "false"}))
            some = parts(inside)
            self.assertEqual(some, [f"{number}/{len(some)}" for number in range(1, len(some) + 1)])
            self.assertGreater(len(some), 1)

    def test_what_is_tried_is_what_was_proposed(self):
        """A job that takes the files of another commit is green whatever somebody proposes."""
        own = {"persist-credentials": "false"}
        whole = own | {"fetch-depth": "0"}
        platform = whole | {"repository": "oplf-svg/webhook-platform", "ref": "${{ steps.pinned.outputs.commit }}", "path": "webhook-platform"}
        terms = own | {"repository": "oplf-svg/cloud-labs", "ref": "30c47d7b0aa2419939ef8d2f206aa90f00ee01e2"}
        for file, taken in {"ci.yml": {"tests": [own], "wrong": [own], "sample": [own, platform], "blocked-terms": [terms, whole], "ci": []}, "record.yml": {"record": [own, platform]}}.items():
            self.assertEqual({job: [below(step["with"], 10) for step in inside["steps"] if step.get("uses", "").startswith("actions/checkout@")] for job, inside in jobs(file).items()}, taken)

    def test_only_a_whole_commit_is_taken(self):
        for file, job in (("ci.yml", "sample"), ("record.yml", "record")):
            (step,) = [step for step in jobs(file)[job]["steps"] if step.get("id") == "pinned"]
            self.assertEqual(self.go(command(step)), (0, [], f"commit={COMMIT}\n"))
            for other in ("main\n", f"{COMMIT[:-1]}\n", f"{COMMIT}0\n", f"{COMMIT.upper()}\n", f"{COMMIT} main\n", f"main\n{COMMIT}\n", ""):
                with self.subTest(file, other=other):
                    ended, _, output = self.go(command(step), commit=other)
                    self.assertEqual((ended != 0, output), (True, ""))
            # Nobody can take the file away to leave the recorder out.
            ended, _, output = self.go(command(step), commit=None)
            self.assertEqual((ended != 0, output), (True, ""))

    def test_the_required_check_is_green_only_if_every_job_is(self):
        found = jobs("ci.yml")
        others = sorted(found.keys() - {"ci"})
        # It is found by its name, so nothing else may have it. It runs also after a failure, because GitHub counts what was skipped as passed.
        self.assertEqual([name for name, inside in (found | jobs("record.yml")).items() if inside.get("name", name).strip("\"'") == "ci"], ["ci"])
        self.assertEqual(found["ci"]["if"], "${{ always() }}")
        self.assertEqual(sorted(found["ci"]["needs"].strip("[]").split(", ")), others)
        (step,) = found["ci"]["steps"]
        self.assertEqual(below(step["env"], 10), {"RESULTS": "${{ toJSON(needs) }}", "ATTEMPT": "${{ github.run_attempt }}"})

        def said(results, attempt="1"):
            given = {"PATH": os.environ["PATH"], "RESULTS": results if isinstance(results, str) else json.dumps(results), "ATTEMPT": attempt} | VARIABLES
            return subprocess.run(["bash", "-e", "-c", command(step)], env=given, capture_output=True, timeout=60).returncode

        good = {job: {"result": "success", "outputs": {"attempt": "1"} if job == "blocked-terms" else {}} for job in others}
        self.assertEqual(said(good), 0)
        for job in others:
            for result in ("failure", "cancelled", "skipped", "", None, True):
                with self.subTest(job, result=result):
                    self.assertNotEqual(said(good | {job: good[job] | {"result": result}}), 0)
            with self.subTest(job, what="is not there"):
                self.assertNotEqual(said({name: one for name, one in good.items() if name != job}), 0)
        for what, results, attempt in (("nothing", "{}", "1"), ("no JSON", "", "1"), ("one job more", good | {"more": good["tests"]}, "1"), ("another attempt", good, "2"), ("no attempt", good | {"blocked-terms": {"result": "success", "outputs": {}}}, "1")):
            with self.subTest(what):
                self.assertNotEqual(said(results, attempt), 0)

    def test_the_files_are_those_that_were_looked_at(self):
        """If one of them has changed: look at it with the tests above, and write its fingerprint here."""
        self.assertEqual({file.name: hashlib.sha256(file.read_bytes()).hexdigest() for folder in (WORKFLOWS, SCRIPTS) for file in folder.iterdir()}, {
            "ci.yml": "241e7dfcdad55a84bb8ae3b38e2a8a16d0b121b3dde71106cdaaf88b8aefb6b0",
            "record.yml": "1fab204b7b8578c95d3ddff563929c1022189147c44dce05cd5e070e4e56536f",
            "record.sh": "058c443fbf0b83c82f2718e6ce293df3bb3deb9d2138b371586a5b9566a0a3f4",
            "tests.sh": "4d9436d3c45121dc704bb4255a9f4646a4152be53027f0c258ee085e1934f985",
            "wrong.sh": "3c93ff1361ac7ac74e6c89d83d8d09d578a9344609346900941bb85f1a77a79b"})
