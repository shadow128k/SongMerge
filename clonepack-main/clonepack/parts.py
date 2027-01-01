"""Shared helpers that turn raw note lists into playable events."""

import re

DIFFS = {"Easy": 0, "Medium": 1, "Hard": 2, "Expert": 3}
OPEN = 5  # lane id used for the open note


def guitar_events(notes, forced_hopo, forced_strum, taps, res, tm):
    """notes: [(tick, lane, length_ticks)] with lane 0-4 or OPEN.
    forced_*/taps: callables tick -> bool."""
    by_tick = {}
    for tick, lane, ln in notes:
        e = by_tick.setdefault(tick, {"lanes": set(), "len": 0})
        e["lanes"].add(lane)
        e["len"] = max(e["len"], ln)
    thr = (65 * res) // 192
    out, prev = [], None
    for tick in sorted(by_tick):
        lanes = sorted(by_tick[tick]["lanes"])
        auto = (prev is not None and tick - prev["tick"] <= thr and len(lanes) == 1
                and lanes != prev["lanes"])
        tap = taps(tick)
        strum = forced_strum(tick)
        hopo = tap or forced_hopo(tick) or (auto and not strum)
        t = tm.seconds(tick)
        sus = tm.seconds(tick + by_tick[tick]["len"]) - t if by_tick[tick]["len"] else 0.0
        ev = {"tick": tick, "time": t, "lanes": lanes, "sus": sus, "hopo": bool(hopo),
              "tap": bool(tap)}
        out.append(ev)
        prev = ev
    return out


def key_events(notes, tm):
    return [{"tick": t, "time": tm.seconds(t), "pitch": p,
             "sus": tm.seconds(t + ln) - tm.seconds(t) if ln else 0.0}
            for t, p, ln in sorted(notes)]


_MIX = re.compile(r"\[?\s*mix[ _]+([0-3])[ _]+drums\d(\w*)\s*\]?$", re.IGNORECASE)


def undo_disco_flip(hits, diff, texts, snares=()):
    """Fast hi-hat sections are charted with snare and hi-hat swapped, to spare
    the strumming hand on toy drums. A "[mix 3 drums0d]" text starts such a
    section and the next mix text ends it; the real hits are the other way round.
    ("dnoflip" only describes the audio.) texts: [(tick, text)];
    snares: ticks where the animated drummer hits the snare, which settles it."""
    changes = []
    for tick, text in sorted(texts):
        m = _MIX.match(text.strip().strip('"'))
        if m and int(m[1]) == diff:
            changes.append((tick, m[2].lower() == "d"))
    # A snare charted together with a hi-hat swaps with it as usual.
    alone = set(snares) - {h["tick"] for h in hits if h["lane"] == "yellow" and h["cymbal"]}
    for hit in hits:
        on = [flip for tick, flip in changes if tick <= hit["tick"]]
        if not on or not on[-1]:
            continue
        if hit["lane"] == "red" and hit["tick"] not in alone:
            hit["lane"], hit["cymbal"] = "yellow", True
        elif hit["lane"] == "yellow" and hit["cymbal"]:
            hit["lane"], hit["cymbal"] = "red", False
