"""Planting, packing, scoring and the spend ledger, on a small synthetic corpus (no Remnic checkout needed)."""
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import pack  # noqa: E402
import run  # noqa: E402
import plant  # noqa: E402
import score  # noqa: E402
import spend  # noqa: E402

LIB = """export interface Config {
  name: string;
}
export function load(path: string): Config {
  return { name: path };
}
export function save(path: string, cfg: Config): void {
  void path; void cfg;
}
"""


def importer(n: int) -> str:
    return f"""import {{ load, save, type Config }} from "./lib.js";
export function use{n}(): Config {{
  const c = load("a{n}");
  save("b{n}", c);
  return c;
}}
"""


FILES = {"pkg/src/lib.ts": LIB, **{f"pkg/src/user{i}.ts": importer(i) for i in range(1, 5)}}


class Planting(unittest.TestCase):
    def test_imports_resolve_and_candidates_exist_for_every_kind(self):
        cands = plant.candidates(FILES)
        self.assertTrue(cands["renamed_export"], "load is imported by four files")
        self.assertTrue(cands["dangling_import"])
        self.assertTrue(cands["arity_mismatch"], "load and save have two callers each")

    def test_the_plan_is_deterministic_and_uses_each_file_once(self):
        a = plant.plan(FILES, seed=1, per_kind=2)
        b = plant.plan(FILES, seed=1, per_kind=2)
        self.assertEqual(a, b)
        self.assertEqual(len({e["file"] for e in a}), len(a))
        self.assertNotEqual(plant.plan(FILES, seed=2, per_kind=2), a)

    def test_renamed_export_changes_only_the_declaration(self):
        edit = {"id": "x", "kind": "renamed_export", "file": "pkg/src/lib.ts", "symbol": "load", "line": 4}
        out = plant.apply(FILES, [edit])["pkg/src/lib.ts"]
        self.assertIn("export function loadV2(path: string)", out)
        self.assertEqual(out.count("loadV2"), 1)
        self.assertEqual(plant.apply(FILES, [edit])["pkg/src/user1.ts"], FILES["pkg/src/user1.ts"])

    def test_dangling_import_renames_the_import_and_every_use_in_one_file(self):
        edit = {"id": "x", "kind": "dangling_import", "file": "pkg/src/user1.ts", "symbol": "load", "line": 1}
        out = plant.apply(FILES, [edit])["pkg/src/user1.ts"]
        self.assertIn("{ loadX, save,", out)
        self.assertIn('loadX("a1")', out)
        self.assertNotIn("load(", out)
        self.assertIn("export function load(", plant.apply(FILES, [edit])["pkg/src/lib.ts"])

    def test_arity_mismatch_adds_one_required_parameter_to_the_declaration(self):
        edit = {"id": "x", "kind": "arity_mismatch", "file": "pkg/src/lib.ts", "symbol": "save", "line": 7}
        out = plant.apply(FILES, [edit])["pkg/src/lib.ts"]
        self.assertIn("save(path: string, cfg: Config, strict: boolean): void", out)
        one = plant.apply(FILES, [{"id": "y", "kind": "arity_mismatch", "file": "pkg/src/lib.ts", "symbol": "load", "line": 4}])
        self.assertIn("load(path: string, strict: boolean): Config", one["pkg/src/lib.ts"])

    def test_a_function_called_in_its_own_file_is_not_an_arity_candidate(self):
        files = dict(FILES)
        files["pkg/src/lib.ts"] = LIB + "export function helper(): void {\n  save(\"x\", load(\"y\"));\n}\n"
        names = {c["symbol"] for c in plant.candidates(files)["arity_mismatch"]}
        self.assertEqual(names, set())
        self.assertEqual({c["symbol"] for c in plant.candidates(FILES)["arity_mismatch"]}, {"load", "save"})

    def test_arity_evidence_is_the_calls_in_files_that_import_the_name(self):
        files = dict(FILES)
        files["pkg/src/other.ts"] = 'function load(a: string, b: string) { return a + b; }\nexport const x = load("a", "b");\n'
        cand = [c for c in plant.candidates(files)["arity_mismatch"] if c["symbol"] == "load"][0]
        self.assertEqual({e["file"] for e in cand["evidence"]}, {f"pkg/src/user{i}.ts" for i in range(1, 5)})

    def test_apply_never_changes_a_line_count_so_file_headers_leak_nothing(self):
        edits = [
            {"id": "a", "kind": "renamed_export", "file": "pkg/src/lib.ts", "symbol": "load", "line": 4},
            {"id": "b", "kind": "dangling_import", "file": "pkg/src/user1.ts", "symbol": "load", "line": 1},
            {"id": "c", "kind": "arity_mismatch", "file": "pkg/src/lib.ts", "symbol": "save", "line": 7},
        ]
        out = plant.apply(FILES, edits)
        for path in FILES:
            self.assertEqual(out[path].count("\n"), FILES[path].count("\n"), path)

    def test_every_committed_plant_puts_its_evidence_in_another_file(self):
        spec = json.loads((ROOT / "results" / "planted.json").read_text())
        for e in spec["edits"]:
            witnesses = {x["file"] for x in e.get("evidence", [])}
            self.assertTrue(witnesses, e["id"])
            self.assertNotIn(e["file"], witnesses, e["id"])

    def test_the_committed_plan_is_36_edits_on_distinct_real_files_with_in_range_lines(self):
        import collections
        try:
            files, _, _ = pack.planted_corpus()
        except SystemExit:
            files = None  # corpus not fetched (CI's test step); shape checks still run
        spec = json.loads((ROOT / "results" / "planted.json").read_text())
        edits = spec["edits"]
        self.assertEqual(len(edits), 36)
        self.assertEqual(collections.Counter(e["kind"] for e in edits),
                         {"renamed_export": 12, "dangling_import": 12, "arity_mismatch": 12})
        self.assertEqual(len({e["file"] for e in edits}), 36)
        if files is None:
            return
        for e in edits:
            n = len(files[e["file"]].splitlines())  # KeyError if the file is not in the corpus
            self.assertTrue(1 <= e["line"] <= n, e["id"])
            for x in e.get("evidence", []):
                m = len(files[x["file"]].splitlines())
                self.assertTrue(1 <= x["line"] <= x.get("end_line", x["line"]) <= m,
                                f"{e['id']} {x['file']}")

    def test_an_edit_that_does_not_apply_is_an_error_not_a_silent_skip(self):
        bad = {"id": "x", "kind": "renamed_export", "file": "pkg/src/lib.ts", "symbol": "nope", "line": 1}
        with self.assertRaises(ValueError):
            plant.apply(FILES, [bad])

    def test_resolve_handles_js_extension_parent_dirs_and_index_files(self):
        files = {"a/b/c.ts": "", "a/d.ts": "", "a/e/index.ts": ""}
        self.assertEqual(plant.resolve("a/b/x.ts", "./c.js", files), "a/b/c.ts")
        self.assertEqual(plant.resolve("a/b/x.ts", "../d.js", files), "a/d.ts")
        self.assertEqual(plant.resolve("a/x.ts", "./e", files), "a/e/index.ts")
        self.assertIsNone(plant.resolve("a/x.ts", "./missing.js", files))


class Packing(unittest.TestCase):
    def test_lines_are_numbered_and_right_aligned_so_a_citation_is_exact(self):
        text = "\n".join(f"l{i}" for i in range(1, 12))
        out = pack.render_file("p.ts", text)
        self.assertTrue(out.startswith("=== FILE p.ts (11 lines) ===\n"))
        self.assertIn("\n 1| l1\n", out)
        self.assertIn("\n11| l11\n", out)

    def test_a_window_is_a_seeded_sample_of_whole_files_near_its_share_of_the_bytes(self):
        files = {f"f{i:02d}.ts": "x" * (100 + i) for i in range(40)}
        a = pack.window_paths(files, 0.25)
        self.assertEqual(a, pack.window_paths(files, 0.25))
        self.assertEqual(a, sorted(a))
        got = sum(len(files[p]) for p in a) / sum(len(t) for t in files.values())
        self.assertGreaterEqual(got, 0.25)
        self.assertLess(got, 0.30)
        self.assertEqual(pack.window_paths(files, 1.0), sorted(files))
        self.assertNotEqual(a, pack.window_paths(files, 0.25, seed=99))

    def test_the_question_says_whether_the_context_is_whole_or_a_window(self):
        files = {"a.ts": "1", "b.ts": "2", "c.ts": "3"}
        whole = pack.build_prompt(files, sorted(files))
        part = pack.build_prompt(files, ["a.ts"])
        self.assertIn("is the full TypeScript source of two packages (3 files)", whole)
        self.assertIn("is 1 of the 3 TypeScript files", part)
        self.assertIn("the other files are not shown", part)
        self.assertNotIn("=== FILE b.ts", part)


EDITS = [
    {"id": "r1", "kind": "renamed_export", "file": "lib.ts", "line": 10, "evidence": [{"file": "a.ts", "line": 1}, {"file": "b.ts", "line": 2}]},
    {"id": "d1", "kind": "dangling_import", "file": "c.ts", "line": 3, "edited_lines": [3, 9, 20], "evidence": [{"file": "lib.ts", "line": 40}]},
    {"id": "a1", "kind": "arity_mismatch", "file": "f.ts", "line": 50, "evidence": [{"file": "g.ts", "line": 7}]},
]


class Scoring(unittest.TestCase):
    def test_a_report_line_is_parsed_with_and_without_the_also_part(self):
        text = "noise\nDEFECT renamed_export lib.ts:10 :: x is exported as xV2 :: also a.ts:1\nDEFECT arity_mismatch f.ts:50 :: needs strict\nTOTAL_DEFECTS: 2\n"
        r = score.parse_reports(text)
        self.assertEqual([(x["kind"], x["path"], x["line"]) for x in r], [("renamed_export", "lib.ts", 10), ("arity_mismatch", "f.ts", 50)])
        self.assertEqual(r[0]["also"], ["a.ts", 1])
        self.assertIsNone(r[1]["also"])

    def test_a_hit_needs_one_location_at_the_edit_and_one_at_the_evidence(self):
        near = score.TOLERANCE
        both = [{"path": "lib.ts", "line": 10 + near, "also": ["a.ts", 1]}]
        self.assertEqual(score.match(both, EDITS)[0], {"r1": 0})
        swapped = [{"path": "b.ts", "line": 2 - 1, "also": ["lib.ts", 10]}]
        self.assertEqual(score.match(swapped, EDITS)[0], {"r1": 0})
        too_far = [{"path": "lib.ts", "line": 10, "also": ["a.ts", 1 + near + 1]}]
        self.assertEqual(score.match(too_far, EDITS), ({}, [0]))

    def test_an_import_statement_counts_on_every_line_it_spans(self):
        edits = [{"id": "m", "kind": "renamed_export", "file": "lib.ts", "line": 10,
                  "evidence": [{"file": "a.ts", "line": 100, "end_line": 140}]}]
        inside = [{"path": "lib.ts", "line": 10, "also": ["a.ts", 137]}]
        after = [{"path": "lib.ts", "line": 10, "also": ["a.ts", 140 + score.TOLERANCE]}]
        before = [{"path": "lib.ts", "line": 10, "also": ["a.ts", 100 - score.TOLERANCE - 1]}]
        self.assertEqual(score.match(inside, edits)[0], {"m": 0})
        self.assertEqual(score.match(after, edits)[0], {"m": 0})
        self.assertEqual(score.match(before, edits), ({}, [0]))

    def test_one_location_or_two_in_the_edited_file_is_not_a_hit(self):
        alone = [{"path": "lib.ts", "line": 10, "also": None}]
        self.assertEqual(score.match(alone, EDITS), ({}, [0]))
        same_file = [{"path": "lib.ts", "line": 10, "also": ["lib.ts", 11]}]
        self.assertEqual(score.match(same_file, EDITS), ({}, [0]))

    def test_a_dangling_import_matches_across_every_edited_use(self):
        report = [{"path": "c.ts", "line": 20, "also": ["lib.ts", 41]}]
        self.assertEqual(score.match(report, EDITS)[0], {"d1": 0})

    def test_the_kind_is_not_compared(self):
        report = [{"kind": "dangling_import", "path": "zzz.ts", "line": 1, "also": ["f.ts", 52]}]
        self.assertEqual(score.match(report, EDITS), ({}, [0]))
        report = [{"kind": "dangling_import", "path": "f.ts", "line": 52, "also": ["g.ts", 7]}]
        self.assertEqual(score.match(report, EDITS)[0], {"a1": 0})

    def test_a_defect_is_found_once_and_a_report_counts_once(self):
        reports = [{"path": "lib.ts", "line": 10, "also": ["a.ts", 1]}, {"path": "lib.ts", "line": 11, "also": ["b.ts", 2]}]
        found, unmatched = score.match(reports, EDITS)
        self.assertEqual(found, {"r1": 0})
        self.assertEqual(unmatched, [1])

    def test_a_defect_is_reachable_only_when_its_file_and_a_witness_are_in_the_window(self):
        self.assertTrue(score.reachable(EDITS[0], {"lib.ts", "b.ts"}))
        self.assertFalse(score.reachable(EDITS[0], {"lib.ts"}))
        self.assertFalse(score.reachable(EDITS[0], {"a.ts", "b.ts"}))

    def test_an_arm_scores_recall_reachable_recall_precision_and_lists_the_misses(self):
        arm = {"arm": "w25", "share": 0.25, "paths": ["lib.ts", "a.ts", "c.ts"], "usage": {"input_tokens": 9},
               "response": "DEFECT renamed_export lib.ts:10 :: m :: also a.ts:1\nDEFECT dangling_import q.ts:5 :: m :: also lib.ts:40\n"}
        s = score.score_arm(arm, EDITS)
        self.assertEqual((s["found"], s["planted"], s["reports"]), (1, 3, 2))
        self.assertEqual(s["recall"], 1 / 3)
        self.assertEqual((s["reachable"], s["found_reachable"]), (2, 1))
        self.assertEqual(s["recall_reachable"], 0.5)
        self.assertEqual(s["precision"], 0.5)
        self.assertEqual(s["missed"], ["d1", "a1"])
        self.assertEqual([u["path"] for u in s["unmatched_reports"]], ["q.ts"])
        self.assertEqual(s["by_kind"]["renamed_export"], {"planted": 1, "found": 1})
        self.assertEqual(s["span"], {"cross_dir": 0, "gap_files": [1], "median_gap_files": 1, "max_gap_files": 1})


class Overlap(unittest.TestCase):
    def test_overlap_counts_all_only_and_neither(self):
        rows = [
            {"arm": "w100", "share": 1.0, "status": "completed", "found_ids": ["a", "b", "c"]},
            {"arm": "w100_r2", "share": 1.0, "status": "completed", "found_ids": ["b", "c", "d"]},
            {"arm": "w50", "share": 0.5, "status": "incomplete", "found_ids": []},
        ]
        got = score.overlaps(rows, 6)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["found_in_all"], 2)
        self.assertEqual(got[0]["found_only_in"], [["a"], ["d"]])
        self.assertEqual(got[0]["found_in_neither"], 2)
        self.assertEqual(got[0]["arms"], ["w100", "w100_r2"])

    def test_mcnemar_is_exact_on_discordant_pairs(self):
        # 3 found only in run 1, 11 only in run 2: 2 * P(X <= 3), X ~ Binomial(14, .5)
        self.assertAlmostEqual(score.mcnemar_p(3, 11), 2 * (1 + 14 + 91 + 364) / 2 ** 14)
        self.assertEqual(score.mcnemar_p(0, 0), 1.0)

    def test_a_single_completed_arm_makes_no_overlap(self):
        rows = [{"arm": "w100", "share": 1.0, "status": "completed", "found_ids": ["a"]}]
        self.assertEqual(score.overlaps(rows, 3), [])


class Runner(unittest.TestCase):
    def test_a_repeat_gets_its_own_result_file_and_the_first_run_keeps_its_name(self):
        self.assertEqual(run.stem("w100", ""), "w100")
        self.assertEqual(run.stem("w100", "r2"), "w100_r2")
        self.assertIn("w100_r2", score.ARMS)

    def test_the_worst_case_prices_the_input_and_the_whole_output_cap(self):
        self.assertAlmostEqual(run.worst_case_usd(1_000_000),
                               spend.price(int(1_000_000 * run.TOKENS_PER_BYTE), 0, run.MAX_OUTPUT_TOKENS))


class Ledger(unittest.TestCase):
    def test_price_uses_fresh_cached_and_output_rates(self):
        self.assertAlmostEqual(spend.price(1_000_000, 0, 0), 0.10)
        self.assertAlmostEqual(spend.price(1_000_000, 1_000_000, 0), 0.01)
        self.assertAlmostEqual(spend.price(0, 0, 1_000_000), 0.50)
        self.assertAlmostEqual(spend.price(2_000_000, 500_000, 100_000), 1_500_000 * 0.10 / 1e6 * 1e0 + 0.5 * 0.01 + 0.05)


if __name__ == "__main__":
    unittest.main()
