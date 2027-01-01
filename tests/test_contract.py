"""That the page, the table and the code say the same."""

import hashlib
import pathlib
import re
import unittest

from grader.answer import read_answer
from grader.causes import read_table
from grader.fields import FIELDS
from grader.grade import APART, JUDGED

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = (ROOT / "docs" / "contract.md").read_text(encoding="utf-8")
CAUSES = (ROOT / "evidence" / "causes.txt").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
NOTICE = (ROOT / "NOTICE").read_text(encoding="utf-8")
RUNBOOKS = (ROOT / "evidence" / "runbooks.txt").read_text(encoding="utf-8")


class Page(unittest.TestCase):
    def test_every_row_has_a_test_and_every_test_a_row(self):
        tests = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "tests").glob("test_*.py"))
        rows = {int(number) for number in re.findall(r"^\| (\d+) \|", PAGE, re.MULTILINE)}
        self.assertEqual(rows, {int(number) for number in re.findall(r"def test_(\d\d)_", tests)})
        # No row is left out, and none stands there with a star, as one that is not built.
        self.assertEqual(sorted(rows), list(range(1, 43)))
        self.assertNotRegex(PAGE, r"(?m)^\| \d+\* \|")
        self.assertNotIn("comes later", PAGE)

    def test_what_the_wall_against_planted_text_does_not_cover_is_said(self):
        row = re.search(r"^\| 40 \|.*$", PAGE, re.MULTILINE)[0]
        self.assertIn("For a twin that is a copy", row)
        self.assertIn("A real body that reaches the platform also changes `length`", row)

    def test_what_the_money_stop_cannot_do_is_said(self):
        text = " ".join(PAGE.split())
        self.assertIn("A copy of the ledger, or an old one that is put back, cannot be noticed here.", text)
        self.assertIn("a small quota and a budget alert", text)

    def test_the_fields_of_each_source(self):
        for source, fields in FIELDS.items():
            row = re.search(rf"^\| `{source}` \|.*\|(.*)\|$", PAGE, re.MULTILINE)
            self.assertEqual(re.findall(r"`(\w+)`", row[1]), list(fields), source)

    def test_the_example_can_be_read(self):
        example = read_answer(re.search(r"```json\n(.*?)```", PAGE, re.DOTALL)[1], "failure", read_table(CAUSES).causes, ())
        self.assertEqual([claim.kind for claim in example.claims], ["is", "none"])

    def test_every_outcome_is_explained(self):
        explained = re.search(r"## What comes of a run\n(.*?)\n## ", PAGE, re.DOTALL)[1]
        self.assertEqual(set(re.findall(r"`(\w+)`", explained)), {*JUDGED, *APART})


class FirstPage(unittest.TestCase):
    def test_the_first_page_says_the_same(self):
        rows = re.findall(r"^\| \d+ \|", PAGE, re.MULTILINE)
        self.assertIn(f"{len(rows)} things that can happen, and what must be true afterwards |", README)

    def test_the_links_of_the_first_page_lead_somewhere(self):
        links = re.findall(r"\]\(([a-z][^):]*)\)", README)
        self.assertGreater(len(links), 3)
        for link in links:
            self.assertTrue((ROOT / link).exists(), link)


class WhoMadeThis(unittest.TestCase):
    """The name stands in NOTICE and is the same everywhere. What is said of who did what is the same as well."""

    def name(self):
        (name,) = re.findall(r"^Copyright [0-9]{4} (\S.*\S)$", NOTICE, re.MULTILINE)
        return name

    def test_the_first_page_says_whose_it_is(self):
        line = README.split("\n")[2]
        self.assertTrue(line.startswith(f"Part of the public portfolio of {self.name()}. "), line)
        self.assertIn("(https://github.com/oplf-svg)", line)

    def test_the_first_page_says_who_made_what(self):
        text = " ".join(README.split())
        self.assertIn(
            f"Directed and approved by {self.name()}. Code, tests and texts are written by Claude, an AI agent that proposes its changes under an "
            "identity of its own. ", text)
        # More than is shown.
        self.assertNotRegex(text.lower(), "cannot approve|cannot merge|approve or merge|designed by|built by|reviewed by")

    def test_who_drafts_and_who_approves_is_the_same_everywhere(self):
        done, to_come = "drafted by claude and approved by the owner", "claude drafts it, and the owner corrects it"
        for text, words in ((README, done), (PAGE, done), (CAUSES, done), (RUNBOOKS, to_come)):
            said = re.sub(r"[\s#]+", " ", text).lower()
            self.assertIn(words, said)
            self.assertNotIn("written by a person", said)
            # As long as no line is marked, the owner has corrected none.
            self.assertTrue("corrected" not in said or re.search(r"^ *# owner$", CAUSES, re.MULTILINE), words)

    def test_the_rule_for_two_causes_stands_where_it_is_needed(self):
        for text in (README, PAGE):
            self.assertIn("proposed by claude and decided by the owner", re.sub(r"\s+", " ", text).lower())
        for text in (PAGE, CAUSES):
            said = re.sub(r"[\s#]+", " ", text).lower()
            self.assertIn("answer is the mistake in the program", said)
            self.assertIn("the agent is told so", said)

    def test_the_licence_is_apache_2_letter_by_letter(self):
        self.assertEqual(hashlib.sha256((ROOT / "LICENSE").read_bytes()).hexdigest(), "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4")


class TableOfCauses(unittest.TestCase):
    def setUp(self):
        table = read_table(CAUSES)
        self.can_be_known = {cause: needs for cause, needs in table._needs.items() if needs is not None}
        self.sentences = table.sentences

    def test_the_table_can_be_read(self):
        self.assertEqual((len(self.sentences), len(self.can_be_known)), (50, 30))
        for sentence in self.sentences.values():
            self.assertRegex(sentence, r"^[A-Z].*\.$")

    def test_nobody_picked_the_first_ones(self):
        drawn = set()
        for words, number in (("Something outside of the program.", 8), ("A mistake in the program.", 4)):
            codes = [code for code in re.findall(r"^([a-z0-9-]+): ", CAUSES.split(f"\n# {words}\n")[1].split("\n# ")[0], re.MULTILINE)]
            drawn |= set(sorted(codes, key=lambda code: hashlib.sha256(code.encode()).hexdigest())[:number])
        self.assertEqual({cause for cause, needs in self.can_be_known.items() if needs}, drawn)
        self.assertEqual(len(drawn), 12)

    def test_the_first_page_says_how_many_lines_there_are_and_whose(self):
        filled = [needs for needs in self.can_be_known.values() if needs]
        owners = len(re.findall(r"^ *# owner$", CAUSES, re.MULTILINE))
        # A remark that starts like it, and is not it, would not be counted.
        self.assertEqual(len(re.findall(r"^\s*#\s*owner", CAUSES, re.MULTILINE | re.IGNORECASE)), owners)
        text = " ".join(README.split())
        self.assertIn(f"So far {len(filled)} of the {len(self.can_be_known)} causes that can be known have their lines", text)
        self.assertIn(f" {len(self.can_be_known) - len(filled)} of the {len(self.can_be_known)} causes that can be known have no lines yet", text)
        self.assertIn(f"So far {sum(map(len, filled))} lines are there, for {len(filled)} causes. ", text)
        self.assertIn("The owner changed no line, so 0 of them are marked. " if owners == 0 else f"so {owners} of them are marked. ", text)
        self.assertEqual("changed no line" in text, owners == 0)

    def test_the_example_in_the_table_can_be_read(self):
        example = "\n".join(line.removeprefix("#   ") for line in CAUSES.split("\n") if line.startswith("#   "))
        self.assertEqual(read_table(example).causes, ("kettle-boiled-dry",))
