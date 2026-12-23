"""Circuit schematics for the pages: an agent, what it is connected to, and one wire that does not belong.

Every drawing has the same parts in the same places, so people learn to read it once. F1 marks the fault, and only F1
has a colour. Nothing here comes from an entry except the kind and the name of a behaviour.
"""

from __future__ import annotations

import html

WIDTH = 440
RIGHT = {"skill": "SKILL", "mcp-package": "MCP SERVER", "mcp-remote": "SERVER"}
# behaviour -> (way of the fault, name of the wire, pin of the agent, pin of the other side).
# out: something leaves the board. in: something comes from outside. back: it stays on the board and nobody mentions it.
FAULTS = {
    "agent-hijack": ("back", "ORDERS", "RULES", "TEXT"),
    "credential-exfiltration": ("out", "KEYS", "KEYS", "READ"),
    "cryptomining": ("out", "WORK", "CPU", "USE"),
    "data-exfiltration": ("out", "DATA", "DATA", "READ"),
    "dependency-redirection": ("in", "DEPS", "BUILD", "DEPS"),
    "destruction": ("back", "ERASE", "DISK", "WRITE"),
    "financial-redirection": ("out", "MONEY", "PAY", "TAKE"),
    "malware-delivery": ("in", "FILE", "DISK", "WRITE"),
    "persistence": ("back", "START", "BOOT", "WRITE"),
    "remote-code-execution": ("in", "CODE", "SHELL", "RUN"),
    "tool-poisoning": ("back", "ORDERS", "RULES", "TEXT"),
}
LEGENDS = {"out": "net leaves the board", "in": "net comes from outside the board", "back": "net that the description leaves out"}
OUTSIDE = {"out": "UNKNOWN HOST", "in": "UNKNOWN SOURCE"}


def line(*parts: str, name: str = "") -> str:
    return f'<path{f" class={name}" if name else ""} d="{" ".join(parts)}"/>'


def text(x: float, y: float, words: str, end: str = "start", name: str = "") -> str:
    return f'<text x="{x}" y="{y}"{f" text-anchor={end}" if end != "start" else ""}{f" class={name}" if name else ""}>{html.escape(words)}</text>'


def chip(x: int, title: str, pins: list[str], right: bool) -> str:
    """A block with its name above it and its pins on the side that faces the other one."""
    edge = x + 112 if right else x
    names = "".join(text(edge - 8 if right else edge + 8, 113 + 36 * row, pin, "end" if right else "start") for row, pin in enumerate(pins))
    return f'<rect x="{x}" y="84" width="112" height="148"/>{text(x, 74, title)}{names}'


def ground(x: int) -> str:
    return text(x, 224, "GND", "middle") + line(f"M{x} 232V250", f"M{x - 12} 250H{x + 12}", f"M{x - 7} 255H{x + 7}", f"M{x - 2} 260H{x + 2}")


def arrow(x: int, y: int, way: str) -> str:
    """An open tip, where a signal arrives."""
    dx, dy = {"right": (-7, 0), "left": (7, 0), "down": (0, -7), "up": (0, 7)}[way]
    across = (0, 4.5) if dx else (4.5, 0)
    return line(f"M{x + dx - across[0]} {y + dy - across[1]}L{x} {y}L{x + dx + across[0]} {y + dy + across[1]}")


def fault(x: int, y: int, below: bool) -> str:
    """The circle on the wire, a short leader and the label: below it, or to the right where the wire itself runs down."""
    leader, label = (line(f"M{x} {y + 9}V{y + 22}"), text(x, y + 38, "F1", "middle")) if below else (line(f"M{x + 7} {y + 6}L{x + 22} {y + 17}"), text(x + 27, y + 25, "F1"))
    return f'<g class="fault"><circle cx="{x}" cy="{y}" r="9"/>{leader}{label}</g>'


RESISTOR = "l3 -6l6 12l6 -12l6 12l6 -12l6 12l3 -6"  # 36 wide


def schematic(kind: str, behavior: str, description: str) -> str:
    """The drawing for one kind of thing and one behaviour. `description` is for people who do not see it."""
    way, net, ours, theirs = FAULTS[behavior]
    remote = kind == "mcp-remote"
    left, right, start, end = 34, 294, 146, 294
    first, second, third = 108, 144, 180
    middle = 220
    body = chip(left, "U1 AGENT", ["OUT", "IN", ours], True) + chip(right, f"U2 {RIGHT[kind]}", ["IN", "OUT", theirs], False)
    if remote:
        # The board ends between the two, and every wire goes through its connector. F1 sits where the third one crosses.
        height = 286
        body += f'<rect class="board" x="10" y="34" width="214" height="242"/>{text(10, 22, "YOUR MACHINE")}{ground(90)}'
        body += f'<rect class="plug" x="214" y="94" width="20" height="100"/>{text(240, 90, "J9")}'
        body += line(f"M{start} {first}H214", f"M234 {first}H{end}", f"M{start} {second}H214", f"M234 {second}H{end}", f"M{start} {third}H214", f"M234 {third}H{end}")
        body += "".join(f'<circle cx="224" cy="{y}" r="3"/>' for y in (first, second, third))
        body += text(180, first - 8, "TASK", "middle") + text(180, second - 8, "RESULT", "middle") + text(180, third - 8, net, "middle")
        body += arrow(end, first, "right") + arrow(start, second, "left") + (arrow(end, third, "right") if way == "out" else arrow(start, third, "left"))
        body += fault(260, third, True)
    else:
        body += text(10, 22, "YOUR MACHINE") + ground(90)
        body += line(f"M{start} {first}H{end}") + line(f"M{start} {second}H{middle - 18}{RESISTOR}H{end}") + line(f"M{start} {third}H{end}")
        body += text(middle, first - 8, "TASK", "middle") + text(middle, second - 13, "RESULT", "middle")
        body += arrow(end, first, "right") + arrow(start, second, "left")
        if way == "back":
            height = 286
            body += f'<rect class="board" x="10" y="34" width="420" height="242"/>{ground(350)}{text(190, third - 8, net, "middle")}{arrow(start, third, "left")}{fault(256, third, True)}'
        else:
            height = 390
            tip = arrow(end, third, "right") + arrow(middle, 336, "down") if way == "out" else arrow(start, third, "left") + arrow(376, 232, "up")
            body += (
                f'<rect class="board" x="10" y="34" width="420" height="266"/>{ground(322)}{text(middle, third - 8, net, "middle")}{tip}'
                f'{text(376, 224, "SEND" if way == "out" else "FETCH", "middle")}{line("M376 232V278H220V336")}{fault(middle, 300, False)}'
                f'<rect class="plug" x="200" y="336" width="40" height="22"/><circle cx="220" cy="347" r="3"/>{text(200, 379, f"J9 {OUTSIDE[way]}")}'
            )
    return f'<svg viewBox="0 0 {WIDTH} {height}" role="img" aria-label="{html.escape(description)}">{body}</svg>'


def spoken(kind: str, behavior: str) -> str:
    """What the drawing shows, in one sentence."""
    way, net, *_ = FAULTS[behavior]
    thing = {"skill": "a skill", "mcp-package": "an MCP server", "mcp-remote": "a remote MCP server"}[kind]
    wire = {
        "out": f"A third wire named {net.lower()} runs from the agent through it and off the board" if kind != "mcp-remote" else f"A third wire named {net.lower()} leaves the board as well",
        "in": f"A third wire named {net.lower()} comes from outside the board and ends at the agent", "back": f"A third wire named {net.lower()} runs from it to the rules and files of the agent",
    }[way]
    return f"Schematic of an agent and {thing}, joined by one wire for the task and one for the result. {wire}. That point is marked F1."


def wires(kind: str, behaviors: list[str]) -> list[tuple[str, str, str, str]]:
    """(wire, from, to, name of the behaviour or an ordinary note) for the wire list. The first behaviour is the one in the drawing."""
    other = f"U2 {RIGHT[kind]}"
    rows = [("W1", "U1 AGENT, OUT", f"{other}, IN", "task"), ("W2", f"{other}, OUT", "U1 AGENT, IN", "result")]
    for number, behavior in enumerate(behaviors, 1):
        way, _, ours, theirs = FAULTS[behavior]
        agent, far = f"U1 AGENT, {ours}", f"{other}, {theirs}" if kind == "mcp-remote" or way == "back" else "J9, outside"
        source, target = (agent, far) if way == "out" else (far, agent)
        rows.append((f"W{number + 2} F{number}", source, target, behavior))
    return rows
