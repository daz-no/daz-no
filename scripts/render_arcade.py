#!/usr/bin/env python3
"""Render GitHub contributions with a tiny, continuously strafing pixel fighter."""

import argparse
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)
GRID_X, GRID_Y, COLUMN_STEP, ROW_STEP, CELL = 48, 12, 16, 16, 14
SHIP_X, SHIP_SCALE = 18, .5
MUZZLE_X = SHIP_X + 17 * SHIP_SCALE  # The sprite's nose is at x=17 before scaling.
# Manual tuning: longer patrol = slower ship; lower laser speed = slower bullets.
PATROL_PERIOD = 20.0  # Seconds per complete up-and-down patrol.
LASER_SPEED = 450.0  # Pixels per second.
SHOT_INTERVAL = 0.2  # Seconds between shots (five per second).
REFILL_DROP_DURATION = .6
MAX_SHOTS = 20000
SHIP_PATH = Path(__file__).resolve().parents[1] / "assets" / "ship.svg"
# Color only the cells; the canvas stays transparent on either GitHub theme.
PALETTES = {
    "dark": ("#20242D", "#34384F", "#555F8A", "#8798CA", "#BEC4EB"),
    "light": ("#EBEDF2", "#DDDEF0", "#B4B9DE", "#8A95C7", "#596AA7"),
}


class StaleCalendarError(ValueError):
    """A complete calendar was returned, but it does not reach the requested day."""


def utc_today():
    """Use GitHub's UTC calendar boundary, independent of the runner's timezone."""
    return datetime.now(timezone.utc).date()


class CalendarParser(HTMLParser):
    """Read activity levels from GitHub's public contribution calendar fragment."""

    def __init__(self):
        super().__init__()
        self.days = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "td" and attrs.get("data-date") and "data-level" in attrs:
            self.days.append({"date": attrs["data-date"], "level": int(attrs["data-level"])})


def validate_days(days, expected_last_date=None):
    days = sorted(days, key=lambda day: day["date"])
    if not 350 <= len(days) <= 378:
        raise ValueError("Expected a complete year of GitHub contribution cells")
    dates = [date.fromisoformat(day["date"]) for day in days]
    if any(type(day["level"]) is not int or not 0 <= day["level"] <= 4 for day in days):
        raise ValueError("Contribution levels must be integers from 0 to 4")
    if any(right - left != timedelta(days=1) for left, right in zip(dates, dates[1:])):
        raise ValueError("Contribution dates must be unique and consecutive")
    if expected_last_date is not None and dates[-1] != expected_last_date:
        raise StaleCalendarError(
            f"GitHub calendar ends on {dates[-1]}; expected {expected_last_date} (UTC)")
    return days


def fetch_days(username):
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", username):
        raise ValueError("Invalid GitHub username")
    request = Request(
        f"https://github.com/users/{username}/contributions",
        headers={"User-Agent": "github-profile-contribution-arcade", "Accept": "text/html",
                 "Cache-Control": "no-cache"},
    )
    for attempt in range(3):
        try:
            with urlopen(request, timeout=30) as response:
                parser = CalendarParser()
                parser.feed(response.read().decode("utf-8"))
            # Invalid markup fails before publishing; never invent activity or erase the last SVG.
            return validate_days(parser.days, expected_last_date=utc_today())
        except (URLError, TimeoutError, ConnectionError, StaleCalendarError) as error:
            if isinstance(error, HTTPError):
                error.close()
                if error.code not in (429, 500, 502, 503, 504):
                    raise
            if attempt == 2:
                raise
            sleep(2 ** attempt)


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


def ship_y(seconds):
    """Independent cosine patrol: no stopping, tracking, or snapping to targets."""
    top = GRID_Y + CELL / 2
    travel = 6 * ROW_STEP
    return top + travel * (1 - math.cos(2 * math.pi * seconds / PATROL_PERIOD)) / 2


def refill_plan(cells, shots):
    """Stack real contribution tiles during a readable upward part of the patrol."""
    active = sorted((cell for cell in cells if cell["level"]),
                    key=lambda cell: (cell["column"], -cell["row"]))
    if not active:
        return None
    drained = max(shot["end"] for shot in shots) + .2
    phase = drained % PATROL_PERIOD
    cycle_start = math.floor(drained / PATROL_PERIOD) * PATROL_PERIOD
    minimum = max(2.0, REFILL_DROP_DURATION + (len(active) - 1) / 60)
    if phase >= PATROL_PERIOD / 2 and PATROL_PERIOD - phase >= minimum:
        start, end = drained, cycle_start + PATROL_PERIOD
    else:
        start = cycle_start + PATROL_PERIOD / 2
        if start < drained:
            start += PATROL_PERIOD
        end = start + PATROL_PERIOD / 2

    if len(active) == 1:
        drops = [{"cell": active[0], "start": start, "end": end}]
    else:
        step = (end - start - REFILL_DROP_DURATION) / (len(active) - 1)
        drops = [{"cell": cell, "start": start + index * step,
                  "end": start + index * step + REFILL_DROP_DURATION}
                 for index, cell in enumerate(active)]
        # Make the last landing exactly coincide with the top turn and loop boundary.
        drops[-1]["start"] = end - REFILL_DROP_DURATION
        drops[-1]["end"] = end
    return {"start": start, "end": end, "drops": drops}


def attack_plan(cells):
    """Fire five slow shots per second until every active cell takes its full damage."""
    width = GRID_X + (max(cell["column"] for cell in cells) + 1) * COLUMN_STEP + 12
    active = sorted((cell for cell in cells if cell["level"]), key=lambda cell: cell["column"])
    shots, hits = [], {}
    health = {cell["date"]: cell["level"] for cell in active}
    empty_round = 2 * PATROL_PERIOD
    for index in range(MAX_SHOTS):
        fire = 0.12 + index * SHOT_INTERVAL
        if not active and fire + (width - MUZZLE_X) / LASER_SPEED + .2 >= empty_round:
            return shots, hits, empty_round
        y = ship_y(fire)
        # Free-fire spread stays independent of target locations.
        slope = math.sin(index * 2.399963) * 0.028
        end_x = width - 8
        target = None
        for cell in active:
            if not health[cell["date"]]:
                continue
            x = GRID_X + cell["column"] * COLUMN_STEP + CELL / 2
            arrival = fire + (x - MUZZLE_X) / LASER_SPEED
            ray_y = y + slope * (x - MUZZLE_X)
            cell_y = GRID_Y + cell["row"] * ROW_STEP
            if cell_y - 1 <= ray_y <= cell_y + CELL + 1:
                target, end_x = cell, x
                health[cell["date"]] -= 1
                hits.setdefault(cell["date"], []).append((arrival, health[cell["date"]]))
                break
        travel = end_x - MUZZLE_X
        shots.append({"fire": fire, "end": fire + travel / LASER_SPEED,
                      "y": y, "dx": travel, "dy": slope * travel, "cell": target})
        if active and not any(health.values()):
            # Stop firing, drain all effects, and finish rebuilding at the normal top turn.
            return shots, hits, refill_plan(cells, shots)["end"]
    raise ValueError("Unable to clear every active day; refusing to publish an incomplete round")


def render(days, username, theme):
    cells = cells_for(days)
    shots, hits, duration = attack_plan(cells)
    refill = refill_plan(cells, shots)
    landings = {drop["cell"]["date"]: drop["end"] for drop in refill["drops"]} if refill else {}
    width = GRID_X + (max(cell["column"] for cell in cells) + 1) * COLUMN_STEP + 12
    height = GRID_Y * 2 + 6 * ROW_STEP + CELL
    levels = PALETTES[theme]
    beam_color = "#A9C6EA" if theme == "dark" else "#596FA8"
    root = ET.Element(f"{{{SVG}}}svg", {
        "width": str(width), "height": str(height), "viewBox": f"0 0 {width} {height}",
        "role": "img", "aria-labelledby": "arcade-title arcade-description",
        "data-renderer": "tetris-refill-v5",
        "data-theme": "transparent-grid-v4",
        "data-sprite": "pixel-fighter-v1",
        "data-sprite-scale": str(SHIP_SCALE),
        "data-round-duration": str(duration),
        "data-calendar-through": days[-1]["date"],
    })
    if refill:
        root.set("data-refill-start", str(refill["start"]))
        root.set("data-refill-end", str(refill["end"]))
    add(root, "title", f"{username}'s contribution invaders", id="arcade-title")
    add(root, "desc", "A gray pixel-art fighter with red wings and yellow engine tips glides "
        "smoothly up and down beside the real GitHub "
        "contribution grid, firing five slow shots per second. Cells take one to four "
        "hits according to activity level, visibly dimming with each hit. After every "
        "active tile is destroyed, shooting pauses and the original colors fall back "
        "into place from left to right while the ship rises. The last tile lands at the "
        "top turn before the next attack. Contribution data refreshes every 15 minutes "
        "from GitHub's UTC calendar.",
        id="arcade-description")
    css = [
        f".loop{{animation-duration:{duration}s;animation-timing-function:linear;animation-iteration-count:infinite}}",
        f"#alien-flight{{animation:ship-patrol {PATROL_PERIOD}s linear infinite}}",
    ]
    percent = lambda seconds: f"{100 * seconds / duration:.5f}%"
    # Dense cosine samples keep the visual muzzle position within .04px of the model.
    patrol = "".join(
        f"{100 * i / 80:g}%{{transform:translateY({ship_y(PATROL_PERIOD * i / 80) - ship_y(0):.4f}px)}}"
        for i in range(81)
    )
    css.append("@keyframes ship-patrol{" + patrol + "}")
    grid = add(root, "g", id="contribution-grid")
    for cell in cells:
        node = add(grid, "rect", id=f"day-{cell['date']}",
                   x=GRID_X + cell["column"] * COLUMN_STEP,
                   y=GRID_Y + cell["row"] * ROW_STEP,
                   width=CELL, height=CELL, rx=2, fill=levels[cell["level"]],
                   data_level=cell["level"])
        add(node, "title", f"{cell['date']}: GitHub activity level {cell['level']} of 4")
        if cell["date"] in hits:
            name = "day-" + cell["date"]
            node.set("class", "loop target")
            node.set("style", f"animation-name:{name}")
            frames = [f"0%{{fill:{levels[cell['level']]}}}"]
            previous = cell["level"]
            for hit, remaining in hits[cell["date"]]:
                frames.append(f"{percent(hit - .005)}{{fill:{levels[previous]}}}")
                timing = ";animation-timing-function:steps(1,end)" if remaining == 0 else ""
                frames.append(f"{percent(hit)}{{fill:{levels[remaining]}{timing}}}")
                previous = remaining
            frames.append(f"{percent(landings[cell['date']])}{{fill:{levels[cell['level']]};"
                          "animation-timing-function:linear}")
            frames.append(f"100%{{fill:{levels[cell['level']]}}}")
            css.append(f"@keyframes {name}{{" + "".join(frames) + "}")

    if refill:
        definitions = add(root, "defs")
        clip = add(definitions, "clipPath", id="refill-clip", clipPathUnits="userSpaceOnUse")
        add(clip, "rect", x=GRID_X, y=GRID_Y,
            width=max(cell["column"] for cell in cells) * COLUMN_STEP + CELL,
            height=6 * ROW_STEP + CELL)
        falling = add(root, "g", id="refill-tiles", clip_path="url(#refill-clip)")
        for drop in refill["drops"]:
            cell, start, end = drop["cell"], drop["start"], drop["end"]
            x = GRID_X + cell["column"] * COLUMN_STEP
            y = GRID_Y + cell["row"] * ROW_STEP
            offset = GRID_Y - CELL - 2 - y  # Begin fully above the grid's clipping edge.
            name = f"refill-{cell['date']}"
            add(falling, "rect", id=name, x=x, y=y, width=CELL, height=CELL, rx=2,
                fill=levels[cell["level"]], visibility="hidden", style=f"animation-name:{name}",
                data_drop_start=str(start), data_drop_end=str(end),
                **{"class": "loop refill-tile"})
            # Discrete visibility gates the drop; the transform itself accelerates smoothly.
            css.append(f"@keyframes {name}{{"
                       f"0%{{visibility:hidden;transform:translateY({offset}px);"
                       "animation-timing-function:steps(1,end)}"
                       f"{percent(start)}{{visibility:visible;transform:translateY({offset}px);"
                       "animation-timing-function:cubic-bezier(.45,0,1,1)}"
                       f"{percent(end)}{{visibility:hidden;transform:translateY(0)}}"
                       "100%{visibility:hidden;transform:translateY(0)}}")

    ship = add(root, "g", transform=f"translate({SHIP_X} {ship_y(0)})")
    flight = add(ship, "g", id="alien-flight")
    # Embed the reference fighter as vector pixels; its nose meets the existing muzzle.
    sprite = add(flight, "g", id="player-ship", transform=f"scale({SHIP_SCALE:g})",
                 shape_rendering="crispEdges")
    sprite.append(deepcopy(ET.parse(SHIP_PATH).getroot().find(f"{{{SVG}}}g")))

    for index, shot in enumerate(shots):
        fire, end = shot["fire"], shot["end"]
        beam = add(root, "g", transform=f"translate({MUZZLE_X} {shot['y']})")
        add(beam, "rect", x=-5, y=-.5, width=5, height=1, rx=.5, fill=beam_color, opacity=0,
            style=f"animation-name:laser-{index}", **{"class": "loop laser"})
        transform = f"translate({shot['dx']:.4f}px,{shot['dy']:.4f}px)"
        css.append(f"@keyframes laser-{index}{{0%,{percent(fire - .005)}{{opacity:0;transform:translate(0,0)}}"
                   f"{percent(fire)}{{opacity:1;transform:translate(0,0)}}"
                   f"{percent(end)}{{opacity:1;transform:{transform}}}"
                   f"{percent(end + .005)},100%{{opacity:0;transform:{transform}}}}}")
        if shot["cell"]:
            impact = add(root, "g", transform=f"translate({MUZZLE_X + shot['dx']} {shot['y'] + shot['dy']})")
            sparks = add(impact, "g", opacity=0, fill=beam_color,
                         style=f"animation-name:impact-{index}", **{"class": "loop impact"})
            for x, y in ((-5, -3), (4, -3), (-4, 3), (3, 4)):
                add(sparks, "rect", x=x, y=y, width=2, height=2)
            css.append(f"@keyframes impact-{index}{{0%,{percent(end - .005)}{{opacity:0}}"
                       f"{percent(end)}{{opacity:.8}}{percent(end + .12)},100%{{opacity:0}}}}")
    css.append("@media(prefers-reduced-motion:reduce){*{animation:none!important}"
               ".laser,.impact,.refill-tile{display:none}}")
    add(root, "style", "\n".join(css))
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--calendar-json", type=Path, help="Use a saved real GitHub calendar for local previews")
    args = parser.parse_args()
    days = validate_days(json.loads(args.calendar_json.read_text())) if args.calendar_json else fetch_days(args.username)
    print(f"GitHub calendar: {days[0]['date']} through {days[-1]['date']}; "
          f"{len(days)} days, {sum(day['level'] > 0 for day in days)} active days")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for theme, suffix in (("light", ""), ("dark", "-dark")):
        path = args.output_dir / f"contribution-invaders{suffix}.svg"
        ET.ElementTree(render(days, args.username, theme)).write(path, encoding="utf-8", xml_declaration=True)
        print(f"Created {path}")


if __name__ == "__main__":
    main()
