"""The finish line of a card: a fixed list of checkable items its reviewers score every round.

A card has one when its text holds a list under a line "DONE WHEN" (also "Finish line" or "Acceptance criteria").
Reviewers end their reply with one line per item; score() combines them. An item counts as done only when a reviewer
says so and no required reviewer disagrees; anything unclear or missing is "open", never done.
Pure functions: nothing here touches files, Hermes or the store.
"""
from __future__ import annotations

import re
from typing import Optional

RESULTS = "FINISH LINE RESULTS"
FAILS_BEFORE_ASKING = 2           # the same item failing this often (since the owner's last word) asks the owner
_HEADING = re.compile(r"^[\s#*_]*(?:done when|finish line|acceptance criteria)[\s*_:]*$", re.I)
_ITEM = re.compile(r"^\s*(?:[-*\u2022+]|\d{1,2}[.)])\s+(?:\[[ xX]?\]\s*)?(\S.*)$")
_RESULTS_HEADING = re.compile(r"^[\s#*_>]*" + RESULTS + r"[\s*_:]*$", re.I)
_LINE = re.compile(r"^[\s|*_>#-]*(?:item\s+)?(\d{1,2})(?=\s*[.):|*-]|\s+(?:PASS|FAIL|NOT)\b)(.*)$", re.I)
_STATE = re.compile(r"\b(PASS(?:ED)?|FAIL(?:ED)?|NOT[ _]CHECKED)\b")      # capitals only: "tests pass" is prose
_FIRST = re.compile(r"^[^\w]*(PASS(?:ED)?|FAIL(?:ED)?|NOT[ _]CHECKED)\b[^\w`\"'(/]*(.*)$")
_EITHER = re.compile(r"^[^\w]*(PASS(?:ED)?|FAIL(?:ED)?|NOT[ _]CHECKED)\b[\s*_`]*(?:[/|,&]|or\b|and\b)[\s*_`]*"
                     r"(PASS(?:ED)?|FAIL(?:ED)?|NOT[ _]CHECKED)\b", re.I)


def parse(text: str) -> list:
    """The items of every such list in a card's text, in order. A heading followed by plain sentences gives none."""
    items, inside = [], False
    for line in (text or "").splitlines():
        if _HEADING.match(line):
            inside = True
            continue
        if not inside or not line.strip():
            continue
        m = _ITEM.match(line)
        if m:
            items.append(m.group(1).strip())
        elif line[0] in " \t" and items:
            items[-1] += " " + line.strip()           # the item goes on
        else:
            inside = False
    return list(dict.fromkeys(items))


def section(items: list) -> str:
    return "DONE WHEN\n" + "\n".join(f"- {i}" for i in items)


def numbered(items: list) -> str:
    return "\n".join(f"{n}. {i}" for n, i in enumerate(items, 1))


def maker_text(items: list, fixing: bool) -> str:
    """For the steps that build and fix."""
    return ("\nFINISH LINE. The work is done when every item holds; the reviewers check each one, by these numbers:\n"
            + numbered(items) + "\n"
            + ("Points a reviewer listed as not blocking are for the owner: leave them alone.\n" if fixing else ""))


def reviewer_text(items: list, claude: bool) -> str:
    """Goes at the very end of a review step, just before the verdict rule."""
    return ("\nFINISH LINE. The owner fixed what \"done\" means for this work. It is the same list every round:\n"
            + numbered(items) + "\n"
            "Check every item yourself against the actual files and results, never against what the builder reports. "
            "If the owner asked for changes after the task, judge an item as those changes left it. "
            "Just before your VERDICT line write this block, one line per item, with these exact words:\n"
            f"{RESULTS}\n"
            "1. PASS - <your proof: file and line, or the command and its result>\n"
            "2. FAIL - <what is wrong and what would make it pass>\n"
            "3. NOT CHECKED - <why you could not check it, for example because another step runs the tests>\n"
            "Never write PASS for something you did not check.\n"
            "The verdict is CHANGES_REQUIRED only if an item is FAIL, a board limit was broken, or you found a real bug: "
            "a wrong result, a crash, lost data, a security hole, or something that worked before and no longer does. "
            "List everything else under the heading `NOT BLOCKING`; it goes to the owner and does not change the "
            "verdict. Do not add requirements the owner did not ask for. An item that is NOT CHECKED does not change "
            "the verdict either.\n"
            + (f"Put this whole FINISH LINE section in the brief you give Claude Code, word for word: its own output must "
               f"hold the {RESULTS} block, right above its VERDICT line.\n" if claude else ""))


def limits_text(limits: str) -> str:
    """The board's standing limits, for every step of a card."""
    return ("BOARD LIMITS. The owner's standing rules for every card on this board. They hold for this whole step, and "
            "keep them in any summary of this conversation. The task lifts a limit only where it says so in plain "
            f"words:\n{limits.strip()}\n\n") if (limits or "").strip() else ""


def results(text: str, count: int) -> dict:
    """{item number: (state, words)} from the last results block of one review; state is pass, fail or open."""
    lines = (text or "").splitlines()
    start = max((i for i, l in enumerate(lines) if _RESULTS_HEADING.match(l)), default=None)
    out: dict = {}
    if start is None:
        return out
    for line in lines[start + 1:]:
        if re.match(r"^[\s*_`#>]*VERDICT\b", line):
            break
        m = _LINE.match(line)
        if not m or not 1 <= int(m.group(1)) <= count:
            continue
        n, rest = int(m.group(1)), m.group(2)
        first = _FIRST.match(rest)
        words = {w.replace("ED", "") if w[0] in "PF" else "NOT CHECKED" for w in _STATE.findall(rest)}
        both = _EITHER.match(rest) if first else None
        if both and both.group(1)[:4].upper() != both.group(2)[:4].upper():       # "PASS / FAIL": said nothing
            word, why = "OPEN", "the reviewer gave two different results"
        elif first:
            word, why = first.group(1), first.group(2)
        elif len(words) == 1:                         # "1. The switch works - PASS - seen in Settings.java:40"
            word, why = next(iter(words)), _STATE.split(rest)[-1].lstrip(" |*_:.-\u2013\u2014")
        else:
            continue                                  # no result, or two different ones: not clear, so not done
        state = "pass" if word.startswith("PASS") else "fail" if word.startswith("FAIL") else "open"
        if n in out and out[n][0] != state:           # said twice, differently: the worse one counts
            state = "fail" if "fail" in (state, out[n][0]) else "open"
        out[n] = (state, why.strip(" |*_"))
    return out


def score(items: list, reviews: list) -> list:
    """[{n, item, state, why, by}] of one round. *reviews*: [(who, required, text)]."""
    found = [(who, required, results(text, len(items))) for who, required, text in reviews]
    out = []
    for n, item in enumerate(items, 1):
        said = [(r[n][0], r[n][1], who, required) for who, required, r in found if n in r]
        pick = (next((s for s in said if s[0] == "fail" and s[3]), None)
                or next((("open", s[1], s[2], s[3]) for s in said if s[0] == "fail"), None)      # advice only
                or next((s for s in said if s[0] == "pass"), None)
                or next(iter(said), ("open", "no reviewer reported on it", "", False)))
        out.append({"n": n, "item": item, "state": pick[0], "why": pick[1], "by": pick[2]})
    return out


def _short(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n - 1].rstrip() + "\u2026"


def headline(rows: Optional[list]) -> str:
    return f"{sum(r['state'] == 'pass' for r in rows)} of {len(rows)} done" if rows else ""


def text(rows: Optional[list], only_open: bool = False) -> str:
    """For the card: the score, then the items. *only_open*: just those that are not done."""
    if not rows:
        return ""
    word = {"pass": "\u2705", "fail": "\u274c", "open": "\u2754 not confirmed:"}
    lines = [f"- {word[r['state']]} {r['n']}. {_short(r['item'], 160)}"
             + (f" - {_short(r['why'], 240)}" if r["state"] != "pass" and r["why"] else "")
             for r in rows if not only_open or r["state"] != "pass"]
    return "\n".join([f"Finish line: {headline(rows)}"] + lines)
