"""Checks for real activity, continuous movement, and untargeted rapid fire."""

from datetime import date, timedelta
from io import BytesIO
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from scripts import render_arcade as arcade


def calendar(first=date(2025, 1, 1), length=365):
    return [{"date": (first + timedelta(days=i)).isoformat(), "level": i % 5 if i % 13 == 0 else 0}
            for i in range(length)]


class ArcadeTests(unittest.TestCase):
    def test_refill_chooses_a_readable_upward_pass_after_effects_finish(self):
        cells = [{"date": "2026-01-01", "column": 0, "row": 0, "level": 2},
                 {"date": "2026-01-02", "column": 0, "row": 1, "level": 4}]
        for drained, start, end in ((4, 10, 20), (10, 10, 20), (13, 13, 20),
                                    (18, 18, 20), (18.001, 30, 40), (20, 30, 40),
                                    (29, 30, 40)):
            with self.subTest(effects_finished=drained):
                refill = arcade.refill_plan(cells, [{"end": drained - .2}])
                self.assertAlmostEqual(refill["start"], start)
                self.assertAlmostEqual(refill["end"], end)
                self.assertGreaterEqual(refill["start"], drained)
                self.assertGreater(arcade.ship_y(start), arcade.ship_y(start + .001))
                self.assertAlmostEqual(arcade.ship_y(end), arcade.ship_y(0))

    def test_refill_stacks_bottom_up_from_left_to_right_without_changing_data(self):
        positions = [(1, 0), (0, 3), (1, 6), (0, 6), (1, 2), (0, 4)]
        cells = [{"date": f"2026-01-{index + 1:02d}", "column": column,
                  "row": row, "level": index % 4 + 1}
                 for index, (column, row) in enumerate(positions)]
        original = [dict(cell) for cell in cells]
        refill = arcade.refill_plan(cells, [{"end": 12.8}])
        self.assertEqual([(drop["cell"]["column"], drop["cell"]["row"])
                          for drop in refill["drops"]],
                         [(0, 6), (0, 4), (0, 3), (1, 6), (1, 2), (1, 0)])
        self.assertEqual(cells, original)
        self.assertEqual(refill["drops"][0]["start"], refill["start"])
        self.assertEqual(refill["drops"][-1]["end"], refill["end"])
        for earlier, later in zip(refill["drops"], refill["drops"][1:]):
            self.assertLess(earlier["start"], later["start"])
            self.assertLess(earlier["end"], later["end"])
        for drop in refill["drops"]:
            self.assertAlmostEqual(drop["end"] - drop["start"], .6)

    def test_dense_refill_keeps_drops_readable_and_finishes_at_the_top(self):
        days = calendar(length=378)
        for day in days:
            day["level"] = 4
        cells = arcade.cells_for(days)
        for drained, expected_start, expected_end in ((13, 13, 20), (14, 30, 40)):
            refill = arcade.refill_plan(cells, [{"end": drained - .2}])
            self.assertEqual(len(refill["drops"]), 378)
            self.assertAlmostEqual(refill["start"], expected_start)
            self.assertEqual(refill["end"], expected_end)
            self.assertEqual(refill["drops"][-1]["end"], expected_end)
            for earlier, later in zip(refill["drops"], refill["drops"][1:]):
                self.assertGreaterEqual(later["start"] - earlier["start"], 1 / 60)

    def test_single_tile_refills_through_the_remaining_ascent(self):
        cell = {"date": "2026-01-01", "column": 0, "row": 3, "level": 4}
        refill = arcade.refill_plan([cell], [{"end": 12.8}])
        self.assertEqual(refill["drops"], [{"cell": cell, "start": 13, "end": 20}])

    def test_fetch_recovers_from_a_temporary_github_failure(self):
        expected = calendar()
        markup = "".join(f'<td data-date="{day["date"]}" data-level="{day["level"]}"></td>'
                         for day in expected).encode()
        with patch.object(arcade, "urlopen", side_effect=[URLError("temporary"), BytesIO(markup)]) as fetch, \
                patch.object(arcade, "sleep"), \
                patch.object(arcade, "utc_today", return_value=date(2025, 12, 31)):
            self.assertEqual(arcade.fetch_days("daz-no"), expected)
            self.assertEqual(fetch.call_count, 2)

    def test_fetch_retries_yesterdays_calendar_until_today_is_available(self):
        today = date(2026, 12, 2)
        stale = calendar(first=today - timedelta(days=365))
        fresh = calendar(first=today - timedelta(days=364))
        def response(days):
            return BytesIO("".join(f'<td data-date="{day["date"]}" data-level="{day["level"]}"></td>'
                                   for day in days).encode())
        with patch.object(arcade, "urlopen", side_effect=[response(stale), response(fresh)]) as fetch, \
                patch.object(arcade, "sleep"), patch.object(arcade, "utc_today", return_value=today):
            self.assertEqual(arcade.fetch_days("daz-no"), fresh)
            self.assertEqual(fetch.call_count, 2)

    def test_fetch_does_not_accept_a_stale_complete_calendar(self):
        today = date(2026, 12, 2)
        stale = calendar(first=today - timedelta(days=365))
        markup = "".join(f'<td data-date="{day["date"]}" data-level="{day["level"]}"></td>'
                         for day in stale).encode()
        with patch.object(arcade, "urlopen", side_effect=lambda *args, **kwargs: BytesIO(markup)) as fetch, \
                patch.object(arcade, "sleep"), patch.object(arcade, "utc_today", return_value=today):
            with self.assertRaisesRegex(arcade.StaleCalendarError, "expected 2026-12-02"):
                arcade.fetch_days("daz-no")
            self.assertEqual(fetch.call_count, 3)

    def test_utc_calendar_boundary_is_independent_of_local_date(self):
        # At 01:00 in Sri Lanka on December 2, GitHub's UTC day is still December 1.
        instant = arcade.datetime(2026, 12, 1, 19, 30, tzinfo=arcade.timezone.utc)
        with patch.object(arcade, "datetime") as clock:
            clock.now.return_value = instant
            self.assertEqual(arcade.utc_today(), date(2026, 12, 1))
            clock.now.assert_called_once_with(arcade.timezone.utc)

    def test_fetch_stops_after_repeated_network_failures(self):
        with patch.object(arcade, "urlopen", side_effect=URLError("unavailable")) as fetch, \
                patch.object(arcade, "sleep"):
            with self.assertRaises(URLError):
                arcade.fetch_days("daz-no")
            self.assertEqual(fetch.call_count, 3)

    def test_fetch_does_not_retry_a_missing_github_user(self):
        error = HTTPError("https://github.com", 404, "Not found", {}, None)
        with patch.object(arcade, "urlopen", side_effect=error) as fetch, \
                patch.object(arcade, "sleep") as delay:
            with self.assertRaises(HTTPError):
                arcade.fetch_days("missing-user")
            self.assertEqual(fetch.call_count, 1)
            delay.assert_not_called()

    def test_calendar_parser_ignores_unrelated_markup(self):
        parser = arcade.CalendarParser()
        parser.feed('<td data-date="2026-01-01" data-level="3"></td>'
                    '<div data-date="2026-01-02" data-level="2"></div>'
                    '<td data-date="2026-01-03"></td>')
        self.assertEqual(parser.days, [{"date": "2026-01-01", "level": 3}])

    def test_invalid_calendar_fails_before_rendering(self):
        for mutation in ("partial", "duplicate", "invalid_level"):
            with self.subTest(mutation=mutation):
                days = calendar()
                if mutation == "partial":
                    days = days[:20]
                elif mutation == "duplicate":
                    days[1]["date"] = days[0]["date"]
                else:
                    days[0]["level"] = 5
                with self.assertRaises(ValueError):
                    arcade.validate_days(days)

    def test_hits_are_real_collisions_and_some_shots_miss(self):
        cells = arcade.cells_for(arcade.validate_days(calendar()))
        shots, hits, duration = arcade.attack_plan(cells)
        self.assertTrue(hits)
        self.assertTrue(any(shot["cell"] is None for shot in shots))
        self.assertEqual(sum(len(events) for events in hits.values()),
                         sum(shot["cell"] is not None for shot in shots))
        for shot in shots:
            self.assertAlmostEqual(shot["y"], arcade.ship_y(shot["fire"]))
            self.assertLess(shot["fire"], shot["end"])
            self.assertLess(shot["end"] + .12, duration)
            if shot["cell"]:
                cell = shot["cell"]
                self.assertGreater(cell["level"], 0)
                self.assertIn(shot["end"], [time for time, _ in hits[cell["date"]]])
                y = shot["y"] + shot["dy"]
                cell_y = arcade.GRID_Y + cell["row"] * arcade.ROW_STEP
                self.assertGreaterEqual(y, cell_y - 1)
                self.assertLessEqual(y, cell_y + arcade.CELL + 1)

    def test_configured_shot_rate_and_motion_are_independent_of_targets(self):
        empty, dense = calendar(), calendar()
        for cell in empty:
            cell["level"] = 0
        for cell in dense:
            cell["level"] = 4
        empty_shots, _, _ = arcade.attack_plan(arcade.cells_for(empty))
        dense_shots, _, _ = arcade.attack_plan(arcade.cells_for(dense))
        self.assertEqual([(s["fire"], s["y"]) for s in empty_shots],
                         [(s["fire"], s["y"]) for s in dense_shots[:len(empty_shots)]])
        for previous, current in zip(dense_shots, dense_shots[1:]):
            self.assertAlmostEqual(current["fire"] - previous["fire"], arcade.SHOT_INTERVAL)
        self.assertGreater(arcade.PATROL_PERIOD, 0)
        self.assertGreater(arcade.LASER_SPEED, 0)

    def test_each_activity_level_requires_exactly_its_level_in_hits(self):
        for level in range(1, 5):
            with self.subTest(level=level):
                cell = {"date": "2026-01-01", "level": level, "column": 5, "row": 0}
                shots, hits, duration = arcade.attack_plan([cell])
                self.assertEqual([remaining for _, remaining in hits[cell["date"]]],
                                 list(range(level - 1, -1, -1)))
                self.assertEqual(sum(shot["cell"] is not None for shot in shots), level)

    def test_damage_colors_step_down_without_changing_underlying_history(self):
        days = calendar()
        for day in days:
            day["level"] = 0
        days[0]["level"] = 4
        # First date is Wednesday, so the fighter can hit this close cell repeatedly.
        svg = arcade.render(days, "daz-no", "dark")
        css = svg.find(f"{{{arcade.SVG}}}style").text
        name = "day-" + days[0]["date"]
        damage_css = css.split("@keyframes " + name + "{", 1)[1].split("@keyframes", 1)[0]
        for color in arcade.PALETTES["dark"]:
            self.assertIn(color, damage_css)
        self.assertEqual(days[0]["level"], 4)
        self.assertGreater(arcade.LASER_SPEED, 0)

    def test_smooth_patrol_has_no_jump_or_pause_at_the_loop_boundary(self):
        self.assertAlmostEqual(arcade.ship_y(0), arcade.ship_y(2 * arcade.PATROL_PERIOD))
        self.assertAlmostEqual(arcade.ship_y(arcade.PATROL_PERIOD / 2) - arcade.ship_y(0),
                               6 * arcade.ROW_STEP)
        self.assertLess(abs(arcade.ship_y(.001) - arcade.ship_y(0)), .001)
        self.assertLess(abs(arcade.ship_y(arcade.PATROL_PERIOD - .001) - arcade.ship_y(0)), .001)
        self.assertGreater(arcade.ship_y(.2 * arcade.PATROL_PERIOD),
                           arcade.ship_y(.1 * arcade.PATROL_PERIOD))
        self.assertLess(arcade.ship_y(.8 * arcade.PATROL_PERIOD),
                        arcade.ship_y(.7 * arcade.PATROL_PERIOD))

    def test_round_waits_for_every_tile_to_break_and_finishes_on_a_smooth_patrol(self):
        cells = arcade.cells_for(arcade.validate_days(calendar()))
        shots, hits, duration = arcade.attack_plan(cells)
        active = [cell for cell in cells if cell["level"]]
        self.assertEqual(set(hits), {cell["date"] for cell in active})
        for cell in active:
            self.assertEqual(len(hits[cell["date"]]), cell["level"])
            self.assertEqual(hits[cell["date"]][-1][1], 0)
        last_impact = max(events[-1][0] for events in hits.values())
        self.assertGreater(duration, last_impact)
        refill = arcade.refill_plan(cells, shots)
        self.assertEqual(duration, refill["end"])
        self.assertGreaterEqual(refill["start"], max(s["end"] for s in shots) + .2)
        self.assertGreater(refill["start"], last_impact + .12)
        self.assertLessEqual(duration - max(s["end"] for s in shots), 1.5 * arcade.PATROL_PERIOD + .2)
        self.assertAlmostEqual(arcade.ship_y(0), arcade.ship_y(duration))

    def test_sunday_alignment_keeps_dates_in_the_correct_row(self):
        days = arcade.validate_days(calendar())
        cells = arcade.cells_for(days)
        self.assertEqual(cells[0]["row"], 3)  # January 1, 2025 was Wednesday.
        self.assertEqual(cells[4]["row"], 0)
        self.assertEqual(cells[4]["column"], 1)

    def test_empty_calendar_still_fires_without_inventing_contributions(self):
        days = calendar()
        for day in days:
            day["level"] = 0
        shots, hits, duration = arcade.attack_plan(arcade.cells_for(days))
        self.assertTrue(shots)
        self.assertFalse(hits)
        self.assertTrue(all(shot["cell"] is None for shot in shots))
        self.assertIsNone(arcade.refill_plan(arcade.cells_for(days), shots))
        svg = arcade.render(days, "daz-no", "dark")
        self.assertIsNone(svg.find(f"{{{arcade.SVG}}}g[@id='refill-tiles']"))
        self.assertEqual(duration, 2 * arcade.PATROL_PERIOD)

    def test_future_leap_year_and_dense_calendars_fit_without_slowing_down(self):
        for first, length in ((date(2028, 1, 1), 366), (date(2035, 6, 3), 378)):
            days = calendar(first, length)
            for day in days:
                day["level"] = 4
            svg = arcade.render(arcade.validate_days(days), "daz-no", "dark")
            grid = svg.find(f"{{{arcade.SVG}}}g[@id='contribution-grid']")
            self.assertEqual(len(grid), length)
            for cell in grid:
                self.assertLessEqual(float(cell.get("x")) + arcade.CELL, float(svg.get("width")))
                self.assertLessEqual(float(cell.get("y")) + arcade.CELL, float(svg.get("height")))
            self.assertEqual(svg.find(f"{{{arcade.SVG}}}style").text.count("@keyframes ship-patrol"), 1)

    def test_render_preserves_all_cells_and_disables_motion_when_requested(self):
        days = arcade.validate_days(calendar())
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                svg = arcade.render(days, "daz-no", theme)
                grid = svg.find(f"{{{arcade.SVG}}}g[@id='contribution-grid']")
                self.assertEqual(len(grid), len(days))
                shots, _, duration = arcade.attack_plan(arcade.cells_for(days))
                self.assertEqual(len(svg.findall(".//*[@class='loop laser']")), len(shots))
                css = svg.find(f"{{{arcade.SVG}}}style").text
                self.assertIn("prefers-reduced-motion:reduce", css)
                self.assertIn("animation:none!important", css)
                self.assertIn(".refill-tile{display:none}", css)
                self.assertFalse(svg.findall(f".//{{{arcade.SVG}}}text"))
                self.assertFalse(svg.findall(f"./{{{arcade.SVG}}}rect"))
                self.assertFalse(svg.findall(f".//{{{arcade.SVG}}}svg"))
                self.assertFalse(svg.findall(f".//{{{arcade.SVG}}}radialGradient"))
                self.assertNotIn("background", css)  # Only the grid, ship, and shots paint pixels.
                self.assertFalse(svg.findall(f".//{{{arcade.SVG}}}script"))
                self.assertFalse(svg.findall(f".//{{{arcade.SVG}}}image"))

    def test_falling_tiles_handoff_to_original_cells_at_landing_in_both_themes(self):
        days = calendar()
        cells = arcade.cells_for(days)
        shots, _, duration = arcade.attack_plan(cells)
        refill = arcade.refill_plan(cells, shots)
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                svg = arcade.render(days, "daz-no", theme)
                self.assertEqual(float(svg.get("data-refill-end")), duration)
                grid = svg.find(f"{{{arcade.SVG}}}g[@id='contribution-grid']")
                falling = svg.find(f"{{{arcade.SVG}}}g[@id='refill-tiles']")
                self.assertEqual(falling.get("clip-path"), "url(#refill-clip)")
                self.assertEqual(len(falling), sum(day["level"] > 0 for day in days))
                ids = [element.get("id") for element in svg.iter() if element.get("id")]
                self.assertEqual(len(ids), len(set(ids)))
                css = svg.find(f"{{{arcade.SVG}}}style").text
                self.assertNotIn("99.99999%{fill:", css)
                for drop in refill["drops"]:
                    date = drop["cell"]["date"]
                    fixed = grid.find(f"{{{arcade.SVG}}}rect[@id='day-{date}']")
                    tile = falling.find(f"{{{arcade.SVG}}}rect[@id='refill-{date}']")
                    color = arcade.PALETTES[theme][drop["cell"]["level"]]
                    self.assertEqual(tile.get("fill"), color)
                    self.assertEqual(tile.get("visibility"), "hidden")
                    self.assertEqual(tile.get("x"), fixed.get("x"))
                    self.assertEqual(tile.get("y"), fixed.get("y"))
                    fixed_css = css.split(f"@keyframes day-{date}{{", 1)[1].split("@keyframes", 1)[0]
                    landing = f"{100 * drop['end'] / duration:.5f}%"
                    self.assertIn(f"{landing}{{fill:{color};animation-timing-function:linear}}", fixed_css)
                    self.assertIn("animation-timing-function:steps(1,end)", fixed_css)
                    drop_css = css.split(f"@keyframes refill-{date}{{", 1)[1].split("@keyframes", 1)[0]
                    self.assertIn(f"{landing}{{visibility:hidden;transform:translateY(0)}}", drop_css)
                    self.assertIn("animation-timing-function:cubic-bezier(.45,0,1,1)", drop_css)


if __name__ == "__main__":
    unittest.main()
