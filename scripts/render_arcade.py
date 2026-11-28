#!/usr/bin/env python3
"""Render real GitHub contributions as a neon-blue alien arcade terminal."""

import argparse
from collections import defaultdict
from datetime import date, timedelta
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)
FONT = "Consolas, 'DejaVu Sans Mono', 'Liberation Mono', monospace"
GRID_X, GRID_Y, COLUMN_STEP, ROW_STEP, CELL = 140, 158, 14, 20, 11
ACCENT, TEXT, MUTED = "#38D5FF", "#8BE9FF", "#54ADDF"
LEVELS = ("#10223D", "#124B7A", "#147DB4", "#1CAFE6", "#65E4FF")
SHIP = (
    "..#.....#..", "...#...#...", "..#######..", ".##.###.##.",
    "###########", "#.#######.#", "#.#.....#.#", "...##.##...",
)


class CalendarParser(HTMLParser):
    """Read activity levels from GitHub's public contribution calendar fragment."""

    def __init__(self):
        super().__init__()
        self.days = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "td" and attrs.get("data-date") and "data-level" in attrs:
            self.days.append({"date": attrs["data-date"], "level": int(attrs["data-level"])})


def validate_days(days):
    days = sorted(days, key=lambda day: day["date"])
    if not 350 <= len(days) <= 378:
        raise ValueError("Expected a complete year of GitHub contribution cells")
    dates = [date.fromisoformat(day["date"]) for day in days]
    if any(type(day["level"]) is not int or not 0 <= day["level"] <= 4 for day in days):
        raise ValueError("Contribution levels must be integers from 0 to 4")
    if any(right - left != timedelta(days=1) for left, right in zip(dates, dates[1:])):
        raise ValueError("Contribution dates must be unique and consecutive")
    return days


def fetch_days(username):
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", username):
        raise ValueError("Invalid GitHub username")
    request = Request(
        f"https://github.com/users/{username}/contributions",
        headers={"User-Agent": "github-profile-contribution-arcade", "Accept": "text/html"},
    )
    with urlopen(request, timeout=30) as response:
        parser = CalendarParser()
        parser.feed(response.read().decode("utf-8"))
    # Fail before publishing if GitHub changes its calendar markup.
    return validate_days(parser.days)


def add(parent, tag, text=None, **attrs):
    node = ET.SubElement(parent, f"{{{SVG}}}{tag}", {
        key.replace("_", "-"): str(value) for key, value in attrs.items()
    })
    node.text = text
    return node


def cells_for(days):
    first = date.fromisoformat(days[0]["date"])
    sunday = first - timedelta(days=(first.weekday() + 1) % 7)
    cells = []
    for day in days:
        offset = (date.fromisoformat(day["date"]) - sunday).days
        cells.append({**day, "column": offset // 7, "row": offset % 7})
    return cells


def attack_plan(cells):
    """Sweep vertically, shooting the nearest remaining active cell in each row."""
    targets = defaultdict(list)
    for cell in sorted(cells, key=lambda item: item["column"]):
        if cell["level"]:
            targets[cell["row"]].append(cell)
    shots, movement = [], [(0.0, 0)]
    elapsed = 0.6
    while any(targets.values()):
        for row in (0, 1, 2, 3, 4, 5, 6, 5, 4, 3, 2, 1):
            movement.append((elapsed, movement[-1][1]))
            movement.append((elapsed + 0.28, row))
            if targets[row]:
                target = targets[row].pop(0)
                fire = elapsed + 0.38
                hit = fire + 0.3 + target["column"] * 0.009
                shots.append({"cell": target, "fire": fire, "hit": hit})
                elapsed = hit + 0.2
            else:
                elapsed += 0.4
            movement.append((elapsed, row))
    # An empty calendar still gets a gentle patrol, without invented targets.
    if not shots:
        movement.extend(((1.5, 0), (5.5, 6), (9.5, 0)))
        elapsed = 9.5
    movement.extend(((elapsed + 0.5, movement[-1][1]), (elapsed + 1.4, 0)))
    return shots, movement, elapsed + 3.0


def render(days, username, theme):
    cells = cells_for(days)
    shots, movement, duration = attack_plan(cells)
    background = "#050D1C" if theme == "dark" else "#08182E"
    root = ET.Element(f"{{{SVG}}}svg", {
        "width": "960", "height": "410", "viewBox": "0 0 960 410",
        "role": "img", "aria-labelledby": "arcade-title arcade-description",
    })
    add(root, "title", f"{username}'s contribution invaders", id="arcade-title")
    add(root, "desc", "A pixel alien ship patrols the left edge, shooting active days in the real "
        "GitHub contribution grid. Each hit clears a cell. The grid resets after each loop; "
        "the underlying history refreshes daily.", id="arcade-description")
    defs = add(root, "defs")
    glow = add(defs, "filter", id="arcade-glow", x="-100%", y="-100%", width="300%", height="300%")
    add(glow, "feGaussianBlur", stdDeviation="1.8", result="blur")
    merge = add(glow, "feMerge")
    add(merge, "feMergeNode").set("in", "blur")
    add(merge, "feMergeNode").set("in", "SourceGraphic")
    css = [
        f".loop{{animation-duration:{duration:.4f}s;animation-timing-function:linear;animation-iteration-count:infinite}}",
        "#arcade-cursor{animation:cursor-blink 1.4s step-end infinite}",
        "@keyframes cursor-blink{50%{opacity:0}}",
        "#engine{animation:engine-pulse .7s ease-in-out infinite alternate}",
        "@keyframes engine-pulse{to{opacity:.25}}",
    ]
    percent = lambda seconds: f"{100 * seconds / duration:.5f}%"
    css.append("@keyframes ship-patrol{" + "".join(
        f"{percent(time)}{{transform:translateY({row * ROW_STEP}px)}}" for time, row in movement
    ) + "100%{transform:translateY(0)}}")
    css.append("#alien-flight{animation-name:ship-patrol}")

    add(root, "rect", x=".5", y=".5", width=959, height=409, rx=14,
        fill=background, stroke="#164D78")
    add(root, "path", d="M14 1H946Q959 1 959 14V44H1V14Q1 1 14 1Z", fill="#0B213C")
    add(root, "path", d="M1 44H959", stroke="#164D78")
    chrome = add(root, "g", font_family=FONT, fill=TEXT)
    add(chrome, "path", d="M24 17L29 22L24 27M33 27H40", stroke=ACCENT,
        stroke_width="1.5", fill="none")
    add(chrome, "text", f"{username}@github: ~/arcade", x=480, y=27,
        text_anchor="middle", font_size=12)
    add(chrome, "path", d="M866 25h9M895 18h8v8h-8zM924 18l8 8m0-8l-8 8",
        stroke=MUTED, stroke_width="1.2", fill="none")
    add(chrome, "text", f"{username}@github:~$ ./contributions --arcade", x=24, y=83,
        font_size=16, fill=ACCENT)
    add(chrome, "text", "CONTRIBUTION INVADERS", x=24, y=109, font_size=11,
        letter_spacing=2, fill=TEXT)
    add(chrome, "text", "REAL GITHUB ACTIVITY / DAILY REFRESH", x=936, y=109,
        text_anchor="end", font_size=10, fill=MUTED)

    # A restrained star field behind the actual contribution cells.
    for i in range(24):
        add(root, "rect", x=28 + (i * 137) % 902, y=132 + (i * 47) % 171,
            width=1, height=1, fill=ACCENT, opacity=".22")
    grid = add(root, "g", id="contribution-grid", shape_rendering="crispEdges")
    for cell in cells:
        x, y = GRID_X + cell["column"] * COLUMN_STEP, GRID_Y + cell["row"] * ROW_STEP
        node = add(grid, "rect", id=f"day-{cell['date']}", x=x, y=y,
                   width=CELL, height=CELL, rx=1, fill=LEVELS[cell["level"]])
        add(node, "title", f"{cell['date']}: GitHub activity level {cell['level']} of 4")
    labels = add(root, "g", font_family=FONT, font_size=10, fill=MUTED)
    months = set()
    for cell in cells:
        day = date.fromisoformat(cell["date"])
        key = (day.year, day.month)
        if key not in months and day.day <= 7:
            add(labels, "text", day.strftime("%b"), x=GRID_X + cell["column"] * COLUMN_STEP, y=144)
            months.add(key)
    for row, label in ((1, "M"), (3, "W"), (5, "F")):
        add(labels, "text", label, x=119, y=GRID_Y + row * ROW_STEP + 9)

    # Outer placement stays fixed; only the inner group moves up and down.
    ship = add(root, "g", transform=f"translate(62 {GRID_Y + CELL / 2})")
    flight = add(ship, "g", id="alien-flight", **{"class": "loop"})
    engine = add(flight, "g", id="engine", fill=ACCENT, filter="url(#arcade-glow)")
    for x, y, width in ((-30, -2, 10), (-25, -7, 5), (-25, 5, 5)):
        add(engine, "rect", x=x, y=y, width=width, height=2)
    sprite = add(flight, "g", fill=ACCENT, shape_rendering="crispEdges", filter="url(#arcade-glow)")
    for row, pixels in enumerate(SHIP):
        for column, pixel in enumerate(pixels):
            if pixel == "#":
                add(sprite, "rect", x=column * 2.5 - 14, y=row * 2.5 - 10, width=2.5, height=2.5)
    add(sprite, "rect", x=13, y=-2, width=12, height=4, fill=TEXT)

    for index, shot in enumerate(shots):
        cell, fire, hit = shot["cell"], shot["fire"], shot["hit"]
        x = GRID_X + cell["column"] * COLUMN_STEP
        y = GRID_Y + cell["row"] * ROW_STEP + CELL / 2
        target = grid.find(f"{{{SVG}}}rect[@id='day-{cell['date']}']")
        target.set("class", "loop target")
        target.set("style", f"animation-name:target-{index}")
        css.append(f"@keyframes target-{index}{{0%,{percent(hit - .01)}{{fill:{LEVELS[cell['level']]}}}"
                   f"{percent(hit)},98%{{fill:{LEVELS[0]}}}100%{{fill:{LEVELS[cell['level']]}}}}}")
        beam = add(root, "g", transform=f"translate(88 {y})")
        add(beam, "rect", x=0, y="-1.5", width=12, height=3, fill=TEXT, opacity=0,
            filter="url(#arcade-glow)", style=f"animation-name:laser-{index}", **{"class": "loop laser"})
        distance = x - 88
        css.append(f"@keyframes laser-{index}{{0%,{percent(fire - .01)}{{opacity:0;transform:translateX(0)}}"
                   f"{percent(fire)}{{opacity:1;transform:translateX(0)}}"
                   f"{percent(hit)}{{opacity:1;transform:translateX({distance}px)}}"
                   f"{percent(hit + .01)},100%{{opacity:0;transform:translateX({distance}px)}}}}")
        burst = add(root, "g", transform=f"translate({x + CELL / 2} {y})")
        sparks = add(burst, "g", opacity=0, fill=TEXT, style=f"animation-name:impact-{index}",
                     **{"class": "loop impact"})
        for px, py in ((-8, 0), (6, 0), (0, -8), (0, 6), (-5, -5), (5, 5)):
            add(sparks, "rect", x=px, y=py, width=2, height=2)
        css.append(f"@keyframes impact-{index}{{0%,{percent(hit - .01)}{{opacity:0;transform:scale(.5)}}"
                   f"{percent(hit)}{{opacity:1;transform:scale(1)}}"
                   f"{percent(hit + .25)},100%{{opacity:0;transform:scale(1.8)}}}}")

    footer = add(root, "g", font_family=FONT, font_size=10, fill=MUTED)
    add(footer, "text", f"{sum(cell['level'] > 0 for cell in cells)} ACTIVE DAYS", x=24, y=331,
        fill=TEXT, letter_spacing="1.5")
    add(footer, "text", f"{days[0]['date']} / {days[-1]['date']}", x=480, y=331, text_anchor="middle")
    add(footer, "text", "LESS", x=784, y=331)
    for level, color in enumerate(LEVELS):
        add(footer, "rect", x=817 + level * 15, y=322, width=10, height=10, rx=1, fill=color)
    add(footer, "text", "MORE", x=906, y=331)
    add(root, "path", d="M24 356H936", stroke="#164D78")
    add(footer, "text", "$", x=24, y=384, font_size=14, fill=ACCENT)
    add(footer, "rect", id="arcade-cursor", x=40, y=372, width=7, height=14, fill=ACCENT)
    add(footer, "text", "BUILD. LEARN. REFINE.", x=936, y=384,
        text_anchor="end", letter_spacing="1.5", fill=TEXT)
    css.append("@media(prefers-reduced-motion:reduce){*{animation:none!important}.laser,.impact{display:none}}")
    add(root, "style", "\n".join(css))
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--calendar-json", type=Path, help="Use a saved real GitHub calendar for local previews")
    args = parser.parse_args()
    days = validate_days(json.loads(args.calendar_json.read_text())) if args.calendar_json else fetch_days(args.username)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    # Preserve the existing published URLs so the profile never points at missing files.
    for theme, suffix in (("light", ""), ("dark", "-dark")):
        path = args.output_dir / f"github-contribution-grid-snake{suffix}.svg"
        ET.ElementTree(render(days, args.username, theme)).write(path, encoding="utf-8", xml_declaration=True)
        print(f"Created {path}")


if __name__ == "__main__":
    main()
