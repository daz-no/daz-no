#!/usr/bin/env python3
"""Frame generated contribution snakes as self-contained terminal SVGs."""

import argparse
from pathlib import Path
import xml.etree.ElementTree as ET

SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)

PALETTES = {
    "dark": {
        "background": "#111A20", "bar": "#16262B", "border": "#29423F",
        "text": "#F2F5F3", "muted": "#A8B7BD", "accent": "#A8E6CF",
    },
    "light": {
        "background": "#F4F9F6", "bar": "#E5F0EA", "border": "#CDDED4",
        "text": "#213B31", "muted": "#597267", "accent": "#2E8065",
    },
}


def element(parent, tag, **attributes):
    return ET.SubElement(parent, f"{{{SVG}}}{tag}", {
        name.replace("_", "-"): str(value) for name, value in attributes.items()
    })


def frame(source, destination, username, theme):
    snake = ET.parse(source).getroot()
    if snake.tag != f"{{{SVG}}}svg":
        raise ValueError(f"Not an SVG: {source}")
    view_box = [float(value) for value in snake.attrib["viewBox"].split()]
    grid_width, grid_height = view_box[2:]
    if grid_width <= 0 or grid_height <= 0:
        raise ValueError(f"Invalid SVG dimensions: {source}")
    width, height = grid_width + 48, grid_height + 168
    colors = PALETTES[theme]
    root = ET.Element(f"{{{SVG}}}svg", {
        "viewBox": f"0 0 {width:g} {height:g}",
        "width": f"{width:g}", "height": f"{height:g}",
        "role": "img", "aria-labelledby": "terminal-title terminal-description",
    })
    element(root, "title", id="terminal-title").text = f"{username}'s contribution terminal"
    element(root, "desc", id="terminal-description").text = (
        "An animated snake eats the GitHub contribution grid inside a Linux-style "
        "terminal. The contribution history refreshes daily."
    )
    element(root, "style").text = (
        "#terminal-cursor{animation:terminal-blink 1.4s step-end infinite}"
        "@keyframes terminal-blink{50%{opacity:0}}"
        "@media(prefers-reduced-motion:reduce){*{animation:none!important}}"
    )
    element(root, "rect", x="0.5", y="0.5", width=width - 1, height=height - 1,
            rx=14, fill=colors["background"], stroke=colors["border"])
    element(root, "path", d=f"M14 1H{width - 14:g}Q{width - 1:g} 1 {width - 1:g} 14V44H1V14Q1 1 14 1Z",
            fill=colors["bar"])
    element(root, "path", d=f"M1 44H{width - 1:g}", stroke=colors["border"])
    font = element(root, "g", font_family="Consolas, 'DejaVu Sans Mono', 'Liberation Mono', monospace")

    # Terminal icon and Linux-style window controls.
    element(font, "path", d="M24 17L29 22L24 27M33 27H40", stroke=colors["accent"],
            stroke_width="1.5", fill="none", stroke_linecap="round", stroke_linejoin="round")
    element(font, "text", x=width / 2, y=27, text_anchor="middle", font_size=12,
            fill=colors["muted"]).text = f"{username}@github: ~"
    controls = element(font, "g", stroke=colors["muted"], stroke_width="1.2", fill="none")
    element(controls, "path", d=f"M{width - 94:g} 25h9")
    element(controls, "rect", x=width - 65, y=18, width=8, height=8, rx=1)
    element(controls, "path", d=f"M{width - 36:g} 18l8 8m0-8l-8 8")

    prompt = element(font, "text", x=24, y=83, font_size=15)
    element(prompt, "tspan", fill=colors["accent"]).text = f"{username}@github:~$ "
    element(prompt, "tspan", fill=colors["text"]).text = "./contributions --snake"
    element(font, "text", x=24, y=106, font_size=11, fill=colors["muted"]).text = (
        "# GitHub contribution history / refreshed daily"
    )

    # Embed the SVG itself so its CSS keyframes stay animated in GitHub images.
    snake.set("x", "24")
    snake.set("y", "116")
    snake.set("width", f"{grid_width:g}")
    snake.set("height", f"{grid_height:g}")
    root.append(snake)

    element(root, "path", d=f"M24 {height - 42:g}H{width - 24:g}", stroke=colors["border"])
    footer = element(root, "g", font_family="Consolas, 'DejaVu Sans Mono', 'Liberation Mono', monospace")
    element(footer, "text", x=24, y=height - 19, font_size=13, fill=colors["accent"]).text = "$"
    element(footer, "rect", id="terminal-cursor", x=40, y=height - 30, width=7, height=14,
            fill=colors["accent"])
    element(footer, "text", x=width - 24, y=height - 20, text_anchor="end", font_size=10,
            letter_spacing="1.5", fill=colors["muted"]).text = "BUILD. LEARN. REFINE."
    destination.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(destination, encoding="utf-8", xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--username", required=True)
    args = parser.parse_args()
    for theme, filename in (
        ("light", "github-contribution-grid-snake.svg"),
        ("dark", "github-contribution-grid-snake-dark.svg"),
    ):
        frame(args.source_dir / filename, args.output_dir / filename, args.username, theme)
        print(f"Created {args.output_dir / filename}")


if __name__ == "__main__":
    main()
