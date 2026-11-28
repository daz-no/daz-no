"""Checks for activity integrity and synchronized arcade attacks."""

from datetime import date, timedelta
import unittest

from scripts import render_arcade as arcade


def calendar():
    first = date(2025, 1, 1)
    return [{"date": (first + timedelta(days=i)).isoformat(), "level": i % 5 if i % 13 == 0 else 0}
            for i in range(365)]


class ArcadeTests(unittest.TestCase):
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

    def test_each_active_day_is_hit_once_from_its_row(self):
        cells = arcade.cells_for(arcade.validate_days(calendar()))
        shots, movement, duration = arcade.attack_plan(cells)
        expected = {cell["date"] for cell in cells if cell["level"]}
        self.assertEqual({shot["cell"]["date"] for shot in shots}, expected)
        self.assertEqual(len(shots), len(expected))
        for shot in shots:
            ship_row = [row for time, row in movement if time <= shot["fire"]][-1]
            self.assertEqual(ship_row, shot["cell"]["row"])
            self.assertLess(shot["fire"], shot["hit"])
            self.assertLess(shot["hit"] + .25, duration)
        self.assertEqual(movement[-1][1], 0)

    def test_sunday_alignment_keeps_dates_in_the_correct_row(self):
        days = arcade.validate_days(calendar())
        cells = arcade.cells_for(days)
        self.assertEqual(cells[0]["row"], 3)  # January 1, 2025 was Wednesday.
        self.assertEqual(cells[4]["row"], 0)
        self.assertEqual(cells[4]["column"], 1)

    def test_empty_calendar_patrols_without_inventing_contributions(self):
        days = calendar()
        for day in days:
            day["level"] = 0
        shots, movement, _ = arcade.attack_plan(arcade.cells_for(days))
        self.assertFalse(shots)
        self.assertIn(6, [row for _, row in movement])
        svg = arcade.render(days, "daz-no", "dark")
        self.assertIn("0 ACTIVE DAYS", "".join(svg.itertext()))
        self.assertFalse(svg.findall(f".//*[@class='loop laser']"))

    def test_render_preserves_all_cells_and_disables_motion_when_requested(self):
        days = arcade.validate_days(calendar())
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                svg = arcade.render(days, "daz-no", theme)
                grid = svg.find(f"{{{arcade.SVG}}}g[@id='contribution-grid']")
                self.assertEqual(len(grid), len(days))
                self.assertEqual(len(svg.findall(".//*[@class='loop laser']")),
                                 sum(day["level"] > 0 for day in days))
                css = svg.find(f"{{{arcade.SVG}}}style").text
                self.assertIn("prefers-reduced-motion:reduce", css)
                self.assertIn("animation:none!important", css)
                self.assertIn("98%{fill:", css)  # Cleared cells restore before the next loop.
                self.assertFalse(svg.findall(f".//{{{arcade.SVG}}}script"))
                self.assertFalse(svg.findall(f".//{{{arcade.SVG}}}image"))


if __name__ == "__main__":
    unittest.main()
