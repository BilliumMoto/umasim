"""Contract checks for the optional race CLI baseline-state stream."""

import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
JAR = ROOT / "race-cli/build/libs/race-cli-1.0-all.jar"


class BaselineStateTests(unittest.TestCase):
    @staticmethod
    def invoke(*, gate=None, uma=None, **settings):
        request = {
            "track": {"location": 10006, "course": 10602, "condition": "OMO", "gateCount": 9},
            "uma": {"speed": 2200, "stamina": 1500, "power": 1500, "guts": 1500, "wisdom": 1200,
                    "condition": "BEST", "style": "SASI", "skills": []},
            **settings,
        }
        if uma is not None:
            request["uma"].update(uma)
        if gate is not None:
            request["uma"]["gateNumber"] = gate
        return subprocess.run(
            ["java", "-Xmx64m", "-jar", str(JAR), "-"],
            input=json.dumps(request), cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
            timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def test_standard_json_uses_the_regular_response(self):
        """Tested feature: Existing CLI requests keep their normal JSON response.
        Check: Request two races and a short first-run view and read the result as a single JSON object.
        Mocks: none
        Test would be deprecated if: The CLI no longer supports ordinary race JSON.
        """
        response = self.invoke(count=2, includeFirstRunFrames=True, maxFrames=20)
        self.assertEqual(response.returncode, 0, response.stderr)
        self.assertEqual(len(response.stdout.splitlines()), 1)
        row = json.loads(response.stdout)
        self.assertEqual(row["count"], 2)
        self.assertEqual(len(row["runs"]), 2)
        self.assertEqual(len(row["firstRunFrames"]), 20)

    def test_baseline_stream_draws_reproduce_both_control_counters(self):
        """Tested feature: Baseline export records the draws that drive overtake and side blocking.
        Check: Rebuild both counters from adjacent frames and verify ordered race and completion records.
        Mocks: none
        Test would be deprecated if: The CLI no longer exports baseline state.
        """
        request = {"schema": 1, "alternateSeed": 200, "firstFrame": 390, "lastFrame": 425}
        response = self.invoke(count=3, baselineState=request)
        self.assertEqual(response.returncode, 0, response.stderr)
        header, *races, terminal = map(json.loads, response.stdout.splitlines())
        self.assertEqual(header, {"kind": "baselineState", "schema": 1, "count": 3,
                                  "firstFrame": 390, "lastFrame": 425})
        self.assertEqual(terminal, {"kind": "complete", "count": 3})
        self.assertEqual([race["index"] for race in races], [0, 1, 2])
        for race in races:
            self.assertIn(race["gate"], range(1, 10))
            frames = race["frames"]
            self.assertEqual([row["frame"] for row in frames], list(range(390, 426)))
            for previous, row in zip(frames, frames[1:]):
                self.assertEqual(row["phase"], 1)
                self.assertEqual(row["updateControls"], row["frame"] % 15 == 0)
                for counter, start, continuation in (("overtake", .20, .60), ("blockedSide", .08, .75)):
                    draw_field = counter + "Draw"
                    old_count = previous[counter]
                    if not row["updateControls"]:
                        self.assertNotIn(draw_field, row)
                        self.assertEqual(row[counter], old_count)
                    else:
                        draws = row[draw_field]
                        self.assertEqual(draws["previousCount"], old_count)
                        draw = draws["continuation" if old_count else "start"]
                        expected = old_count + 1 if draw < (continuation if old_count else start) else 0
                        self.assertEqual(row[counter], expected)

    def test_clipped_first_control_update_includes_previous_counts(self):
        """Tested feature: A clipped first control update supplies its pre-update count and native continuation draw.
        Check: Request only frame 15 and reproduce both control counters from that frame alone.
        Mocks: none
        Test would be deprecated if: Race initialization no longer starts side blocking.
        """
        request = {"schema": 1, "alternateSeed": 20, "firstFrame": 15, "lastFrame": 15}
        response = self.invoke(gate=1, count=3, baselineState=request)
        self.assertEqual(response.returncode, 0, response.stderr)
        _, *races, _ = map(json.loads, response.stdout.splitlines())
        self.assertEqual(len(races), 3)
        for race in races:
            row, = race["frames"]
            self.assertEqual(row["frame"], 15)
            self.assertTrue(row["updateControls"])
            self.assertEqual(row["phase"], 0)
            overtake = row["overtakeDraw"]
            self.assertEqual(overtake["previousCount"], 0)
            self.assertEqual(row["overtake"], 1 if overtake["start"] < .20 else 0)
            side_block = row["blockedSideDraw"]
            self.assertEqual(side_block["previousCount"], 1)
            self.assertEqual(row["blockedSide"], 2 if side_block["continuation"] < .85 else 0)

    def test_alternate_draws_are_independent_of_the_requested_window(self):
        """Tested feature: Frame bounds leave unused control draws at shared absolute frames intact.
        Check: Compare unused draws keyed by race index, frame and control across overlapping requests.
        Mocks: none
        Test would be deprecated if: Frame bounds no longer control export coverage.
        """
        request = {"schema": 1, "alternateSeed": 200, "lastFrame": 445}
        wide = self.invoke(count=2, baselineState=request | {"firstFrame": 390})
        narrow = self.invoke(count=2, baselineState=request | {"firstFrame": 406})
        self.assertEqual(wide.returncode, 0, wide.stderr)
        self.assertEqual(narrow.returncode, 0, narrow.stderr)
        _, *wide_races, _ = map(json.loads, wide.stdout.splitlines())
        _, *narrow_races, _ = map(json.loads, narrow.stdout.splitlines())
        self.assertEqual([race["index"] for race in wide_races], [0, 1])
        self.assertEqual([race["index"] for race in narrow_races], [0, 1])
        for broad, restricted in zip(wide_races, narrow_races, strict=True):
            broad_frames = {row["frame"]: row for row in broad["frames"]}
            control_updates = [
                (previous, row) for previous, row in zip(restricted["frames"], restricted["frames"][1:])
                if row["updateControls"]
            ]
            self.assertEqual([row["frame"] for _, row in control_updates], [420, 435])
            for previous, row in control_updates:
                native_previous = broad_frames[previous["frame"]]
                native = broad_frames[row["frame"]]
                for counter in ("overtake", "blockedSide"):
                    field = counter + "Draw"
                    unused = row[field]["start" if previous[counter] else "continuation"]
                    native_unused = native[field]["start" if native_previous[counter] else "continuation"]
                    self.assertEqual(unused, native_unused)

    def test_extra_lane_draw_is_on_its_own_frame(self):
        """Tested feature: The frame that initializes the final-corner lane offset carries its draw.
        Check: Use the draw on the transition frame to reconstruct the extra lane offset on the next frame.
        Mocks: none
        Test would be deprecated if: Final-corner lane offset no longer uses a random draw.
        """
        request = {"schema": 1, "alternateSeed": 20, "firstFrame": 400, "lastFrame": 1040}
        response = self.invoke(count=2, baselineState=request)
        self.assertEqual(response.returncode, 0, response.stderr)
        _, *races, _ = map(json.loads, response.stdout.splitlines())
        for race in races:
            frames = race["frames"]
            offsets = [i for i, row in enumerate(frames) if "extraMoveLaneDraw" in row]
            self.assertEqual(len(offsets), 1)
            index = offsets[0]
            row, following = frames[index:index + 2]
            self.assertLess(row["extraMoveLane"], 0)
            self.assertGreaterEqual(row["extraMoveLaneDraw"], 0)
            self.assertLess(row["extraMoveLaneDraw"], .1)
            # Tokyo turf mile has laneMax 15000 and Umasim's courseWidth is 11.25.
            base = .5 * min(row["currentLane"] / .1, 11.25 * 15000 / 10000)
            self.assertAlmostEqual(following["extraMoveLane"], base + row["extraMoveLaneDraw"], places=12)

    def test_empty_frame_window_keeps_race_metadata(self):
        """Tested feature: A frame window after finish still reports the runner's modified power.
        Check: Compare it with the same runner's power in a one-frame export and check both frame lists.
        Mocks: none
        Test would be deprecated if: The exporter no longer supports bounded frame windows.
        """
        request = {"schema": 1, "alternateSeed": 20}
        populated = self.invoke(count=1, baselineState=request | {"firstFrame": 1, "lastFrame": 1})
        empty = self.invoke(count=1, baselineState=request | {"firstFrame": 5000, "lastFrame": 5000})
        self.assertEqual(populated.returncode, 0, populated.stderr)
        self.assertEqual(empty.returncode, 0, empty.stderr)
        _, populated_race, _ = map(json.loads, populated.stdout.splitlines())
        _, empty_race, terminal = map(json.loads, empty.stdout.splitlines())
        self.assertEqual([row["frame"] for row in populated_race["frames"]], [1])
        self.assertGreater(populated_race["modifiedPower"], 0)
        self.assertEqual(empty_race["modifiedPower"], populated_race["modifiedPower"])
        self.assertEqual(empty_race["frames"], [])
        self.assertEqual(terminal, {"kind": "complete", "count": 1})

    def test_nonfinite_target_speed_has_a_clear_export_error(self):
        """Tested feature: Nonfinite target speed gives an explicit export error without a completion record.
        Check: Run a low-power profile normally and compare exports that include or exclude its uphill frame.
        Mocks: none
        Test would be deprecated if: Frame export supports nonfinite target speeds.
        """
        runner = {"power": 50, "condition": "NORMAL"}
        ordinary = self.invoke(count=1, uma=runner)
        self.assertEqual(ordinary.returncode, 0, ordinary.stderr)
        self.assertEqual(json.loads(ordinary.stdout)["count"], 1)
        request = {"schema": 1, "alternateSeed": 20}
        export = self.invoke(count=1, uma=runner, baselineState=request)
        self.assertNotEqual(export.returncode, 0)
        self.assertIn("Baseline export encountered non-finite target speed at frame", export.stderr)
        self.assertIn("modified power: 0", export.stderr)
        self.assertEqual([json.loads(row)["kind"] for row in export.stdout.splitlines()], ["baselineState"])

        clipped = self.invoke(count=1, uma=runner, baselineState=request | {"firstFrame": 1, "lastFrame": 1})
        self.assertEqual(clipped.returncode, 0, clipped.stderr)
        _, race, terminal = map(json.loads, clipped.stdout.splitlines())
        self.assertEqual([row["frame"] for row in race["frames"]], [1])
        self.assertEqual(terminal, {"kind": "complete", "count": 1})

    def test_rejects_and_recovers_from_invalid_exports(self):
        """Tested feature: Invalid export requests emit no stream and work after their inputs are corrected.
        Check: Reject invalid schema, bounds, count, thread count and standard response options, then retry valid input.
        Mocks: none
        Test would be deprecated if: The CLI no longer validates baseline requests.
        """
        valid = {"schema": 1, "alternateSeed": 20, "firstFrame": 1, "lastFrame": 10}
        original = {"baselineState": valid, "count": 1, "threads": 1}
        invalid = (
            ({"baselineState": valid | {"schema": 2}}, "Unsupported baseline state schema"),
            ({"baselineState": valid | {"firstFrame": 200}}, "Invalid baseline frame range"),
            ({"baselineState": valid | {"firstFrame": 0}}, "Invalid baseline frame range"),
            ({"baselineState": valid | {"lastFrame": 5001}}, "Invalid baseline frame range"),
            ({"count": 0}, "Baseline export requires a positive count and one thread"),
            ({"threads": 2}, "Baseline export requires a positive count and one thread"),
            ({"includeFirstRunFrames": True}, "Baseline export uses its own frame range and response"),
            ({"includeTimeCounts": True}, "Baseline export uses its own frame range and response"),
            ({"maxFrames": 5}, "Baseline export uses its own frame range and response"),
        )
        for overrides, message in invalid:
            with self.subTest(overrides=overrides):
                response = self.invoke(**(original | overrides))
                self.assertNotEqual(response.returncode, 0)
                self.assertEqual(response.stdout, "")
                self.assertIn(message, response.stderr)
        repaired = self.invoke(**original)
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        self.assertEqual(json.loads(repaired.stdout.splitlines()[-1]), {"kind": "complete", "count": 1})


if __name__ == "__main__":
    unittest.main()
