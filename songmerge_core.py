"""SongMerge's own alignment and merge, built on clonepack.

Rocksmith parts are only touched where the recording shows their beat map has
wandered off it, and Clone Hero notes where theirs has (steady_parts).

Clone Hero timing is kept exactly as charted. The only thing SongMerge does to
Clone Hero content is move it with ONE straight line (steady offset plus slow
drift) onto the Rocksmith recording. No beat-grid warp, no grid snap. When no
straight line fits but the recordings match all through the song at a slowly
changing speed (an old tape), one gentle whole-song curve is used instead. Two
different recordings of the same arrangement are lined up beat by beat
(measured_path), and only when the notes and the sound clearly agree on it.

Two results:
  * Rocksmith base (default): the Rocksmith FeedPak plus Clone Hero drums, pro
    keys, vocal sheet music, separate audio tracks and extras (star power / solo /
    fill markers, harmony vocals, song.ini details), all moved by the line.
  * Clone Hero base (the Clone Hero song has pro guitar or bass): the clonepack
    FeedPak (its audio, separate tracks, drums, pro parts, markers) plus every
    Rocksmith part, moved into Clone Hero time. Where both have the same part, the
    Rocksmith one is added as a second version, e.g. "Lead (Rocksmith)".
Five-button (non-pro) guitar, bass and keys are never added.
"""
import difflib
import json
import os
import re
import subprocess
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from clonepack_stage import (  # shared file helpers
    _dump_manifest, _extras, _manifest, _match_share, _move, _onsets,
    _read_zip, _write_zip, prepare_clonepack,
)

_NOT_ADDED = {"drums", "drums_score", "vocals"}
OTHER_PART_P90_MS = 30.0


# ------------------------------------------------------------------ alignment
def _words(lyrics):
    out = []
    for item in lyrics or []:
        word = re.sub(r"[^a-z0-9]", "", str(item.get("w", "")).lower())
        if word:
            out.append((word, float(item["t"])))
    return out


def lyric_offset(ch_lyrics, rs_lyrics):
    """Median Rocksmith-minus-Clone-Hero time over matching lyric words."""
    ch, rs = _words(ch_lyrics), _words(rs_lyrics)
    if len(ch) < 20 or len(rs) < 20:
        return None
    sm = difflib.SequenceMatcher(None, [w for w, _ in ch], [w for w, _ in rs],
                                 autojunk=False)
    diffs = []
    for block in sm.get_matching_blocks():
        for k in range(block.size):
            diffs.append(rs[block.b + k][1] - ch[block.a + k][1])
    if len(diffs) < 20:
        return None
    diffs = np.asarray(diffs)
    median = float(np.median(diffs))
    inliers = diffs[np.abs(diffs - median) <= 0.5]
    if len(inliers) < 20 or len(inliers) / len(ch) < 0.05:
        return None
    return float(np.median(inliers))


def _env(times, start, frames, rate):
    env = np.zeros(frames)
    for t in times:
        f = int(round((t - start) * rate))
        env[max(0, f - 3):min(frames, f + 4)] = 1.0
    return env


def _norm(x):
    x = x - x.mean()
    n = np.linalg.norm(x)
    return x / n if n > 0 else x


def _xcorr(a, b, max_lag):
    """Best k with b[i + k] ~ a[i], k in [-max_lag, max_lag]. Returns (k, score)."""
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    c = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)
    best_k, best = 0, -1e9
    for k in range(-max_lag, max_lag + 1):
        v = c[k % n]
        if v > best:
            best, best_k = v, k
    return best_k, float(best)


def global_offset(ch_times, rs_times, search_s=60.0, rate=20):
    """Whole-song note-onset fallback when lyrics cannot give an offset."""
    if len(ch_times) < 50 or len(rs_times) < 50:
        return None
    end = max(max(ch_times), max(rs_times)) + search_s
    frames = int(end * rate) + 1
    a = _norm(_env(ch_times, 0.0, frames, rate))
    b = _norm(_env(rs_times, 0.0, frames, rate))
    k, score = _xcorr(a, b, int(search_s * rate))
    return (k / rate, score) if score >= 0.15 else None


def _local_offset(ch_times, rs_times, center, guess, span=10.0, search=3.0, rate=50):
    frames = int(2 * span * rate)
    ch_start, rs_start = center - span, center + guess - span
    ch = [t for t in ch_times if ch_start <= t < center + span]
    rs = [t for t in rs_times if rs_start <= t < rs_start + 2 * span]
    if len(ch) < 20 or len(rs) < 20:
        return None, 0.0
    a = _norm(_env(ch, ch_start, frames, rate))
    b = _norm(_env(rs, rs_start, frames, rate))
    k, score = _xcorr(a, b, int(search * rate))
    return guess + k / rate, max(0.0, score)


def guide_fit(ch_parts, rs_parts, guess, chart_end):
    """Fit rs_time = t + a + b*t from matching Lead/Bass note patterns.

    ch_parts / rs_parts: {"lead": [times], "bass": [times]}. Returns a dict or
    None when the parts do not support one continuous trajectory."""
    anchors = []
    center = 12.0
    while center < chart_end - 8.0:
        matches = []
        for part in ("lead", "bass"):
            off, score = _local_offset(ch_parts.get(part, []), rs_parts.get(part, []),
                                       center, guess)
            if off is not None and score >= 0.50:
                matches.append((off, score))
        if len(matches) >= 2:
            if abs(matches[0][0] - matches[1][0]) <= 0.20:
                w = sum(s for _, s in matches)
                anchors.append((center, sum(o * s for o, s in matches) / w,
                                min(s for _, s in matches)))
        elif matches and matches[0][1] >= 0.70:
            anchors.append((center, matches[0][0], matches[0][1]))
        center += 4.0
    if len(anchors) < 12:
        return None
    x = np.array([p[0] for p in anchors])
    y = np.array([p[1] for p in anchors])
    w = np.array([p[2] for p in anchors])
    best = None
    for slope in np.arange(-0.005, 0.0050001, 0.000025):
        icpt = float(np.median(y - slope * x))
        inl = np.abs(y - (icpt + slope * x)) <= 0.08
        weight = float(w[inl].sum())
        if best is None or weight > best[0]:
            best = (weight, slope, inl)
    inl = best[2]
    if inl.sum() < 12:
        return None
    for _ in range(3):
        slope, icpt = np.polyfit(x[inl], y[inl], 1, w=w[inl])
        new = np.abs(y - (icpt + slope * x)) <= 0.08
        if new.sum() < 12 or np.array_equal(new, inl):
            break
        inl = new
    slope, icpt = np.polyfit(x[inl], y[inl], 1, w=w[inl])
    res = np.abs(y[inl] - (icpt + slope * x[inl]))
    span = float(x[inl].max() - x[inl].min())
    p90 = float(np.percentile(res, 90))
    if (abs(slope) > 0.005 or span < max(30.0, chart_end * 0.35)
            or float(np.median(w[inl])) < 0.55 or p90 > 0.06):
        return None
    return {"a": float(icpt), "b": float(slope), "anchors": int(inl.sum()),
            "rejected": len(anchors) - int(inl.sum()), "p90_ms": p90 * 1000.0}


def _trusted(fit):
    return bool(fit) and fit["rejected"] * 4 <= fit["anchors"]


def other_part_fit(ch_parts, rs_guitars, rs_bass, coarse, chart_end):
    """Second try when the usual parts give no trusted line: compare the Clone
    Hero guitar with each Rocksmith guitar part in turn (Combo, Lead 2, ...).

    Several tries mean more chances of a lucky match, so the fit must also be
    tighter than guide_fit asks. Returns (part id, fit) or None."""
    best = None
    for part, times in rs_guitars.items():
        fit = guide_fit(ch_parts, {"lead": times, "bass": rs_bass}, coarse, chart_end)
        if not _trusted(fit) or fit["p90_ms"] > OTHER_PART_P90_MS:
            continue
        if best is None or fit["anchors"] > best[1]["anchors"]:
            best = (part, fit)
    return best


def _guitar_ids(files):
    return [a["id"] for a in _manifest(files).get("arrangements", [])
            if a.get("type") == "guitar" and a.get("id") not in _NOT_ADDED]


def _part_times(files, wanted):
    out = {}
    for part in wanted:
        name = f"arrangements/{part}.json"
        if name in files:
            out[part] = _onsets(json.loads(files[name].decode("utf-8")))
    return out


def _lyrics(files):
    if "lyrics.json" in files:
        return json.loads(files["lyrics.json"].decode("utf-8"))
    return []



def same_recording_offset(cp_files, rs_files, ffmpeg_path, log):
    """If both FeedPaks hold the SAME recording, the two waves line up
    exactly. Returns (offset_s, score) or None. Rate 2 kHz, so about 0.5 ms."""
    if not ffmpeg_path or "stems/full.ogg" not in cp_files or "stems/full.ogg" not in rs_files:
        return None
    waves = []
    for files in (cp_files, rs_files):
        with tempfile.TemporaryDirectory(prefix="songmerge-au-") as tmp:
            path = os.path.join(tmp, "full.ogg")
            with open(path, "wb") as fh:
                fh.write(files["stems/full.ogg"])
            run = subprocess.run(
                [ffmpeg_path, "-v", "quiet", "-i", path, "-ac", "1", "-ar", "2000",
                 "-f", "f32le", "-"], capture_output=True)
        waves.append(np.frombuffer(run.stdout, dtype=np.float32).astype(np.float64))
    x, y = waves
    if len(x) < 2000 * 20 or len(y) < 2000 * 20:
        return None
    n = 1 << int(np.ceil(np.log2(len(x) + len(y))))
    c = np.fft.irfft(np.fft.rfft(y, n) * np.conj(np.fft.rfft(x, n)), n)
    k = int(np.argmax(c))
    k = k - n if k > n // 2 else k
    score = float(c.max() / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9))
    return k / 2000.0, score


# ------------------------------------------------- comparing the recordings
_HOP_S = 0.002          # one attack-curve step


def attack_curve(wave, rate=8000, size=256):
    """How sharply the sound jumps at each 2 ms step (peaks on every hit).
    It ignores volume and tone, so two different masters of a song compare well."""
    hop = int(rate * _HOP_S)
    if len(wave) < size * 4:
        return np.zeros(0)
    frames = np.lib.stride_tricks.sliding_window_view(wave, size)[::hop]
    window = np.hanning(size).astype(np.float32)
    out, last = [], None
    for i in range(0, len(frames), 8192):
        mag = np.log1p(100.0 * np.abs(np.fft.rfft(frames[i:i + 8192] * window, axis=1)) / size)
        if last is not None:
            mag = np.vstack([last, mag])
        # Compare 8 ms apart so slow attacks count too.
        out.append(np.maximum(0.0, mag[4:] - mag[:-4]).sum(axis=1))
        last = mag[-4:]
    return np.concatenate(out)


def _full_mix_curve(files, ffmpeg_path):
    with tempfile.TemporaryDirectory(prefix="songmerge-cv-") as tmp:
        path = os.path.join(tmp, "full.ogg")
        with open(path, "wb") as fh:
            fh.write(files["stems/full.ogg"])
        raw = _run_ffmpeg(ffmpeg_path, ["-i", path, "-ac", "1", "-ar", "8000",
                                        "-f", "f32le", "-"])
    return attack_curve(np.frombuffer(raw, dtype=np.float32))


def curve_offset(ch, rs, search_s=60.0):
    """Rough whole-song offset from the attack curves alone. (offset, contrast)."""
    step = 10
    x, y = (c[:len(c) // step * step].reshape(-1, step).mean(axis=1) for c in (ch, rs))
    if len(x) < 1000 or len(y) < 1000:
        return None
    x, y = _norm(x), _norm(y)
    n = 1 << int(np.ceil(np.log2(len(x) + len(y))))
    c = np.fft.irfft(np.fft.rfft(y, n) * np.conj(np.fft.rfft(x, n)), n)
    lag = int(search_s / (_HOP_S * step))
    c = np.concatenate([c[-lag:], c[:lag + 1]])
    k = int(np.argmax(c))
    return (k - lag) * _HOP_S * step, float((c[k] - c.mean()) / (c.std() + 1e-12))


def _window_offsets(ch, rs, a, b, search_s=0.4, half_s=8.0, step_s=5.0):
    """(time, offset) of every window of the song, searched near a + b*t."""
    half, lag = int(half_s / _HOP_S), int(search_s / _HOP_S)
    points = []
    center = half_s
    while center * 1.0 / _HOP_S + half < len(ch):
        c = int(round(center / _HOP_S))
        r = int(round((center + a + b * center) / _HOP_S))
        if r - half - lag >= 0 and r + half + lag < len(rs):
            x = ch[c - half:c + half]
            y = rs[r - half - lag:r + half + lag]
            if x.std() > 1e-6 and y.std() > 1e-6:
                x = x - x.mean()
                n = 1 << int(np.ceil(np.log2(len(x) + len(y))))
                cc = np.fft.irfft(np.fft.rfft(y - y.mean(), n) * np.conj(np.fft.rfft(x, n)), n)
                k = int(np.argmax(cc[:2 * lag + 1])) - lag
                points.append((center, (r - c + k) * _HOP_S))
        center += step_s
    return points


def audio_line(ch, rs, a, b, search_s=0.4, tolerance=0.012):
    """Fit rs = t + a + b*t by comparing the two recordings all through the song.

    Every window votes with its own offset near the starting guess. Only a single
    straight line that most windows agree on is accepted; nothing is bent locally."""
    points = _window_offsets(ch, rs, a, b, search_s)
    if len(points) < 12:
        return None
    x, y = np.array(points).T
    best = None
    for slope in np.arange(-0.006, 0.0060001, 0.00002):
        rest = np.sort(y - slope * x)
        ends = np.searchsorted(rest, rest + 2 * tolerance, side="right")
        i = int(np.argmax(ends - np.arange(len(rest))))
        count = int(ends[i] - i)
        if best is None or count > best[0]:
            best = (count, slope, rest[i] + tolerance)
    near = np.abs(y - (best[2] + best[1] * x)) <= tolerance
    if near.sum() < 12:
        return None
    slope, icpt = np.polyfit(x[near], y[near], 1)
    near = np.abs(y - (icpt + slope * x)) <= tolerance
    if near.sum() < 12:
        return None
    return {"a": float(icpt), "b": float(slope), "agree": int(near.sum()), "windows": len(x),
            "share": float(near.mean()), "span": float((x[near].max() - x[near].min()) / (x.max() - x.min())),
            "spread_ms": float(np.percentile(np.abs(y[near] - icpt - slope * x[near]), 90) * 1000)}


def matched_line(ch, rs, a, b, search_s=0.4):
    """audio_line, then once more with the found speed difference taken out.

    A large speed difference smears each 16 s window and hides good matches."""
    line = audio_line(ch, rs, a, b, search_s)
    if not line or (line["share"] >= 0.9 and abs(line["b"]) < 0.001):
        return line
    speed = 1.0 + line["b"]
    even = np.interp(np.arange(int(len(ch) * speed)) / speed, np.arange(len(ch)), ch)
    again = audio_line(even, rs, line["a"], 0.0)
    if not again or again["share"] < line["share"]:
        return line
    # rs = u + a2 + b2*u with u = t * speed
    again["b"] = speed * (1.0 + again["b"]) - 1.0
    return again


def audio_bend(ch, rs, a, b, search_s=0.4, tolerance=0.012):
    """Fit rs = t + a + b*t + c*t*t: one gentle curve over the whole song.

    For recordings whose speed difference changes slowly. Almost every window
    must agree, so different recordings are never bent into place."""
    points = _window_offsets(ch, rs, a, b, search_s)
    if len(points) < 20:
        return None
    x, y = np.array(points).T
    best = None
    for c in np.arange(-1e-5, 1.0001e-5, 2.5e-7):
        flat = y - c * x * x
        for slope in np.arange(-0.006, 0.0060001, 0.00004):
            rest = np.sort(flat - slope * x)
            ends = np.searchsorted(rest, rest + 2 * tolerance, side="right")
            count = ends - np.arange(len(rest))
            i = int(np.argmax(count))
            if best is None or count[i] > best[0]:
                best = (int(count[i]), c, slope, rest[i] + tolerance)
    fit = best[1:]
    for _ in range(3):
        near = np.abs(y - np.polyval(fit, x)) <= tolerance
        if near.sum() < 20:
            return None
        fit = np.polyfit(x[near], y[near], 2)
    off = np.abs(y - np.polyval(fit, x))
    near = off <= tolerance
    share, span = float(near.mean()), float((x[near].max() - x[near].min()) / (x.max() - x.min()))
    if share < 0.9 or span < 0.9:
        return None
    return {"a": float(fit[2]), "b": float(fit[1]), "c": float(fit[0]), "agree": int(near.sum()),
            "windows": len(x), "share": share, "span": span,
            "spread_ms": float(np.percentile(off[near], 90) * 1000)}


def _line_offsets(ch, rs, line):
    """(times, how far each window is from the line). The speed difference is
    taken out first; it smears each window (see matched_line)."""
    speed = 1.0 + line["b"]
    even = np.interp(np.arange(int(len(ch) * speed)) / speed, np.arange(len(ch)), ch)
    points = _window_offsets(even, rs, line["a"], 0.0, 0.2)
    if len(points) < 20:
        return None
    x, y = np.array(points).T
    return x / speed, y - line["a"]


def different_part(ch, rs, line):
    """(from, to) of a long part where the recordings do not match at all, such as
    a section one version leaves out, or None."""
    got = _line_offsets(ch, rs, line)
    if not got:
        return None
    x, off = got
    start = None
    for k, bad in enumerate([*(np.abs(off) > 0.06), False]):
        if bad and start is None:
            start = k
        elif not bad and start is not None:
            if k - start >= 5:
                return float(x[start]), float(x[k - 1])
            start = None
    return None


def slipped_path(ch, rs, line):
    """Some recordings leave the straight line for part of the song (Holiday: from
    3:00 to the end). Returns (times, extra offsets) to follow them, or None.

    Only for a slip that is plain, lasting and gradual; every window must be
    near its neighbours, so a doubtful match is never followed."""
    got = _line_offsets(ch, rs, line)
    if not got:
        return None
    x, off = got
    pad = np.pad(off, 2, mode="edge")
    smooth = np.median(np.stack([pad[k:k + len(off)] for k in range(5)]), axis=0)
    far = np.abs(smooth) > 0.025
    lasting = max((len(run) for run in "".join("x" if f else " " for f in far).split()), default=0)
    if lasting < 4 or np.mean(np.abs(off - smooth) <= 0.012) < 0.85 \
            or np.abs(np.diff(smooth) / np.diff(x)).max() > 0.004:
        return None
    return tuple(float(v) for v in x), tuple(float(v) for v in smooth)


def _accepted(line):
    return bool(line) and line["share"] >= 0.75 and line["span"] >= 0.75


def find_line(cp_files, rs_files, manual_offset_ms, log, ffmpeg_path=None):
    """Returns (a, b, c, confident, how) for rs = t + a + b*t + c*t*t. c is 0
    except when only a gentle curve fits (audio_bend), or (times, extra offsets)
    when part of the recording leaves the line (slipped_path).

    The two recordings are compared first. Lyrics and notes are only used when
    the recordings cannot be matched (a live version or a different edit)."""
    if manual_offset_ms is not None:
        log(f"align    : manual offset {manual_offset_ms:+.1f} ms")
        return manual_offset_ms / 1000.0, 0.0, 0.0, True, "manual"

    curves = None
    if ffmpeg_path and "stems/full.ogg" in cp_files and "stems/full.ogg" in rs_files:
        curves = (_full_mix_curve(cp_files, ffmpeg_path), _full_mix_curve(rs_files, ffmpeg_path))
    line = None
    rough = curve_offset(*curves) if curves else None
    if rough:
        line = matched_line(*curves, rough[0], 0.0, search_s=0.8)
    notes = None
    if not (_accepted(line) and line["share"] >= 0.9):
        # Looped music can match one loop out, so also start from the other evidence.
        notes = _line_from_notes(cp_files, rs_files, log, ffmpeg_path)
        if curves and notes[3] != "none":
            second = matched_line(*curves, notes[0], notes[1])
            if second and (line is None or second["share"] > line["share"]):
                line = second
    if _accepted(line):
        log(f"align    : recordings compared; {line['agree']} of {line['windows']} spots agree; "
            f"offset {line['a']:+.3f} s, drift {line['b'] * 1000:+.3f} ms/s, "
            f"spread {line['spread_ms']:.0f} ms")
        path = slipped_path(*curves, line) if line["share"] < 0.95 else None
        if path:
            log("align    : part of the recording leaves that line by up to "
                f"{max(abs(v) for v in path[1]) * 1000:.0f} ms; followed")
        differs = None if path or line["share"] >= 0.9 else different_part(*curves, line)
        if differs:
            log("align    : the recordings are different from about "
                f"{int(differs[0]) // 60}:{int(differs[0]) % 60:02d}. TIMING CHECK RECOMMENDED")
        return line["a"], line["b"], path or 0.0, not differs, "recordings"
    if curves:
        starts = [(rough[0], 0.0)] if rough else []
        if notes[3] != "none":
            starts.append((notes[0], notes[1]))
        bends = [x for x in (audio_bend(*curves, *start) for start in starts) if x]
        if bends:
            bend = max(bends, key=lambda x: x["share"])
            log(f"align    : recordings compared; {bend['agree']} of {bend['windows']} spots agree on "
                f"a slowly changing speed; offset {bend['a']:+.3f} s, drift {bend['b'] * 1000:+.3f} ms/s, "
                f"change {bend['c'] * 1e6:+.2f} us/s2, spread {bend['spread_ms']:.0f} ms")
            return bend["a"], bend["b"], bend["c"], True, "recordings, gradual"
    a, b, confident, how = notes
    if confident and line and line["share"] >= 0.4:
        end = len(curves[0]) * _HOP_S
        apart = max(abs(line["a"] - a + (line["b"] - b) * t) for t in (0.0, end))
        if apart > 0.06:
            log(f"align    : part of the recording disagrees by up to {apart * 1000:.0f} ms. "
                "TIMING CHECK RECOMMENDED")
            confident = False
    if not confident and curves:
        found = measured_path(cp_files, rs_files, curves[1])
        if found:
            a, b, path, share = found
            log("align    : the recordings are different, but the songs are laid out the same; "
                f"lined up measure by measure ({share * 100:.0f}% of guitar and bass notes agree)")
            return a, b, path, True, "measures"
    return a, b, 0.0, confident, how


def measured_path(cp_files, rs_files, curve, reach=40, sections=6):
    """Another recording of the same arrangement: put Clone Hero beat n + k on
    Rocksmith beat n. Returns (a, b, (times, extra offsets), agreement) or None.

    The guitar and bass notes choose k, the sound at the drum hits must choose
    the same one, and every part of the song must agree with it: a version that
    leaves out a section fits somewhere else after the gap."""
    if any("song_timeline.json" not in f for f in (cp_files, rs_files)) \
            or "drum_tab_drums.json" not in cp_files:
        return None
    ch, rs = (np.unique([float(x["time"]) for x in
                         json.loads(f["song_timeline.json"].decode("utf-8")).get("beats") or []])
              for f in (cp_files, rs_files))
    join = lambda parts: np.unique(np.concatenate([np.array(v, dtype=float) for v in parts] + [[]]))
    notes = np.sort(np.concatenate([np.array(v, dtype=float) for v in _part_times(
        cp_files, ("lead", "rhythm", "bass")).values()] + [[]]))
    theirs = join(_part_times(rs_files, _guitar_ids(rs_files)).values())
    hits = np.unique([float(x["t"]) for x in
                      json.loads(cp_files["drum_tab_drums.json"].decode("utf-8"))["hits"]])
    if min(len(ch), len(rs), len(notes), len(theirs), len(hits)) < 50:
        return None
    count = np.arange(len(rs))
    note_beat, hit_beat = (np.interp(x, ch, np.arange(len(ch))) for x in (notes, hits))
    part = np.arange(len(notes)) * sections // len(notes)
    shifts, by_part, sound = list(range(-reach, reach + 1)), [], []
    for k in shifts:
        at = note_beat - k
        t = np.interp(at, count, rs)
        i = np.clip(np.searchsorted(theirs, t), 1, len(theirs) - 1)
        agree = ((np.minimum(np.abs(theirs[i] - t), np.abs(t - theirs[i - 1])) <= 0.04)
                 & (at >= 0) & (at <= len(rs) - 1))
        by_part.append([agree[part == n].mean() for n in range(sections)] + [agree.mean()])
        at = hit_beat - k
        inside = (at >= 0) & (at <= len(rs) - 1)
        if inside.mean() < 0.8:
            sound.append(-np.inf)
            continue
        # attack_curve reads 24 ms early.
        i = np.round((np.interp(at[inside], count, rs) - 0.024) / _HOP_S).astype(int)
        i = np.clip(i, 8, len(curve) - 9)
        sound.append(np.mean([curve[i + j].mean() for j in range(-8, 9, 2)]))
    by_part = np.array(by_part)
    share = by_part[:, -1]
    best = int(share.argmax())
    pieces = by_part[best, :-1]
    if (share[best] < 0.85 or share[best] - np.delete(share, best).max() < 0.08
            or int(np.argmax(sound)) != best or pieces.min() < 0.7
            or np.any(pieces < by_part[:, :-1].max(axis=0) - 0.05)):
        return None
    k = shifts[best]
    at = hit_beat - k
    drums = np.interp(at[(at >= 0) & (at <= len(rs) - 1)], count, rs)
    lags = [_note_lag(curve, drums[(drums >= t) & (drums < t + 20.0)])
            for t in np.arange(0.0, drums[-1], 20.0)]
    lags = [x for x in lags if x]
    if len(lags) < 5 or np.mean([x[1] >= 2.0 and abs(x[0]) <= 35 for x in lags]) < 0.9:
        return None
    first, last = max(0, k), min(len(ch), len(rs) + k)
    times, there = ch[first:last], rs[first - k:last - k]
    # The first and last beats can be marked differently; run on steadily there.
    speed = np.diff(there) / np.diff(times)
    odd = np.flatnonzero(np.abs(speed / np.median(speed) - 1.0) > 0.1)
    edge = len(times) // 10
    if np.any((odd >= edge) & (odd < len(speed) - edge)):
        return None
    start = int(odd[odd < edge].max()) + 1 if np.any(odd < edge) else 0
    stop = int(odd[odd >= edge].min()) + 1 if np.any(odd >= edge) else len(times)
    times, there = times[start:stop], there[start:stop]
    slope, a = np.polyfit(times, there, 1)
    b = slope - 1.0
    return (float(a), float(b), (times.tolist(), (there - times - a - b * times).tolist()),
            float(share[best]))


def _line_from_notes(cp_files, rs_files, log, ffmpeg_path):
    """The older evidence: identical audio, then lyrics and note patterns."""
    same = same_recording_offset(cp_files, rs_files, ffmpeg_path, log)
    if same and same[1] >= 0.30:
        log(f"align    : the two recordings are identical (match {same[1]:.2f}); "
            f"steady offset {same[0]:+.3f} s")
        return same[0], 0.0, True, "same recording"
    ch_parts = _part_times(cp_files, ("lead", "rhythm", "bass"))
    rs_parts = _part_times(rs_files, ("lead", "rhythm", "bass"))
    # Rhythm counts as a second Lead when there is no Lead on that side.
    if "lead" not in ch_parts and "rhythm" in ch_parts:
        ch_parts["lead"] = ch_parts["rhythm"]
    if "lead" not in rs_parts and "rhythm" in rs_parts:
        rs_parts["lead"] = rs_parts["rhythm"]
    all_ch = sorted({t for v in ch_parts.values() for t in v})
    all_rs = sorted({t for v in rs_parts.values() for t in v})
    coarse = lyric_offset(_lyrics(cp_files), _lyrics(rs_files))
    how = "lyrics"
    if coarse is None:
        got = global_offset(all_ch, all_rs)
        coarse, how = (got[0], "note patterns") if got else (None, "")
    if coarse is None:
        log("align    : no lyric or note-pattern match; no offset found")
        return 0.0, 0.0, False, "none"
    log(f"align    : coarse offset {coarse:+.3f} s from {how}")
    chart_end = max(all_ch) if all_ch else 0.0
    fit = guide_fit(ch_parts, rs_parts, coarse, chart_end)
    if not _trusted(fit):
        other = other_part_fit(ch_parts, _part_times(rs_files, _guitar_ids(rs_files)),
                               rs_parts.get("bass", []), coarse, chart_end)
        if other:
            log(f"guide fit: usual parts were unclear; used the Rocksmith {other[0]} part")
            fit = other[1]
    if _trusted(fit):
        log(f"guide fit: {fit['anchors']} anchors; {fit['rejected']} outliers; "
            f"offset {fit['a']:+.3f}s, drift {fit['b'] * 1000:+.3f} ms/s; "
            f"p90 error {fit['p90_ms']:.1f} ms")
        return fit["a"], fit["b"], True, "guide fit"
    log("align    : guide notes did not support one steady line; using the "
        f"coarse offset {coarse:+.3f}s. TIMING CHECK RECOMMENDED")
    return coarse, 0.0, False, how


# ------------------------------------------------------- Rocksmith's own timing
def align_beats(rs_beats, ch_beats):
    """Slide the Rocksmith measure lines onto the Clone Hero beats, which the
    drums were charted on and which follow the recording.

    rs_beats: [{"time", "measure"}]; ch_beats: times already in Rocksmith time.
    Measures and beat count stay Rocksmith's (Clone Hero often lacks the time
    signature changes). Returns None when the two beat maps do not agree."""
    old = np.array([float(x["time"]) for x in rs_beats])
    grid = np.unique(np.asarray(ch_beats, dtype=float))
    if len(old) < 20 or len(grid) < 20 or np.any(np.diff(old) <= 0):
        return None
    grid = np.sort(np.concatenate([grid, (grid[1:] + grid[:-1]) / 2]))     # and half beats
    step = np.diff(old)
    step = np.minimum(np.append(step, step[-1]), np.insert(step, 0, step[0]))
    i = np.clip(np.searchsorted(grid, old), 1, len(grid) - 1)
    near = np.where(old - grid[i - 1] < grid[i] - old, grid[i - 1], grid[i])
    move = near - old
    inside = (old >= grid[0] - 0.05) & (old <= grid[-1] + 0.05)
    good = inside & (np.abs(move) <= np.minimum(0.12, 0.22 * step))
    if inside.sum() < 20 or good.sum() < 0.9 * inside.sum():
        return None
    # A beat with no clear partner follows its neighbours.
    new = old + np.interp(old, old[good], move[good])
    if np.any(np.diff(new) < 0.5 * np.diff(old)):
        return None
    return [dict(x, time=round(float(t), 3)) for x, t in zip(rs_beats, new)]


def _note_lag(curve, times, reach_s=0.1):
    """(ms the notes sit after the sound, clearness). None with too few notes."""
    w = int(reach_s / _HOP_S)
    i = np.round(np.asarray(times) / _HOP_S).astype(int)
    i = i[(i > w) & (i < len(curve) - w)]
    if len(i) < 12:
        return None
    v = np.array([curve[i + k].mean() for k in range(-w, w + 1)])
    # attack_curve itself reads 24 ms early.
    return -((int(v.argmax()) - w) * _HOP_S * 1000 + 24.0), float((v.max() - v.mean()) / (v.std() + 1e-12))


def _loose_all_through(curve, notes, shift, end):
    """Is the Rocksmith timing loose over the whole song, and the Clone Hero one
    steadier? Judged in 6 s pieces, short enough to see quick swings."""
    before, after = [], []
    for start in np.arange(0.0, end, 6.0):
        here = (notes >= start) & (notes < start + 6.0)
        x, y = _note_lag(curve, notes[here]), _note_lag(curve, (notes + shift)[here])
        # Over 80 ms is a neighbouring note, not a timing error.
        if x and y and min(x[1], y[1]) >= 2.0 and max(abs(x[0]), abs(y[0])) <= 80:
            before.append(x[0])
            after.append(y[0])
    if len(before) < 15:
        return False
    x, y = np.array(before), np.array(after)
    error = lambda v: float(np.mean(np.abs(v)))
    return (error(x) - error(y) >= 4
            and error(x - np.median(x)) - error(y - np.median(y)) >= 4
            and np.mean(np.abs(x) > np.abs(y) + 8) >= 0.2
            and np.mean(np.abs(y) > np.abs(x) + 8) <= 0.1)


def _proven_stretches(notes, shift, curve, end, window_s=20.0):
    """Where does moving these notes by shift clearly bring them closer to the
    recording? Returns (stretch starts, use) or None. The recording decides."""
    if len(notes) < 50:
        return None
    starts = np.arange(0.0, end, window_s)
    gain = np.zeros(len(starts))
    worse = np.zeros(len(starts), dtype=bool)
    for k, start in enumerate(starts):
        here = (notes >= start) & (notes < start + window_s)
        if here.sum() < 12:
            continue
        typical = float(np.median(shift[here])) * 1000
        before, after = _note_lag(curve, notes[here]), _note_lag(curve, (notes + shift)[here])
        if not before or not after:
            continue
        worse[k] = abs(after[0]) > abs(before[0]) + 10
        if min(before[1], after[1]) < 2.0:
            continue
        # The same sound must be found both times, or the reading means nothing,
        # unless uneven moves made the notes match the sound far more clearly.
        if abs((after[0] - before[0]) - typical) > 15 and \
                not (after[1] >= before[1] + 1.0 and after[1] >= 3.0 and abs(before[0]) <= 70):
            continue
        gain[k] = abs(before[0]) - abs(after[0])
    whole = _loose_all_through(curve, notes, shift, end)
    # Best run of stretches: 8 ms against touching one, 10 ms for every change.
    keep, take = 0.0, -10.0
    back = []
    for g in gain:
        k_from, t_from = take - 10 > keep, keep - 10 > take
        back.append((k_from, t_from))
        keep, take = max(keep, take - 10), max(take, keep - 10) + g - 8
    use = np.zeros(len(gain), dtype=bool)
    state = take > keep
    for k in range(len(gain) - 1, -1, -1):
        use[k] = state
        state = (not state) if back[k][int(state)] else state
    if whole:
        use = ~worse        # often an intro without drums, loosely charted
    # Small differences are normal; each run needs one plainly wrong stretch.
    k = 0
    while k < len(use):
        stop = k
        while stop < len(use) and use[stop]:
            stop += 1
        if stop > k and not whole and gain[k:stop].max() < 25:
            use[k:stop] = False
        k = stop + 1
    return (starts, use) if use.any() else None


def _runs(starts, use, end, window_s=20.0):
    """[(from, to)] in seconds of the used stretches."""
    out = []
    for start, on in zip(starts, use):
        if on and out and out[-1][1] == start:
            out[-1][1] = start + window_s
        elif on:
            out.append([start, start + window_s])
    return [(float(a), float(min(b, end))) for a, b in out]


def wandering_beats(rs_beats, ch_beats, notes, curve, clone_hero=False):
    """Find stretches where one beat map, and the notes placed on it, wander off
    the recording while the other one follows it.

    Tests the Rocksmith beats with the Rocksmith notes, or with clone_hero the
    Clone Hero beats with the drum hits. Returns (old times, moves, stretches)
    or None. A stretch only moves when its notes land clearly closer to the sound."""
    moved = align_beats(rs_beats, ch_beats)
    if not moved:
        return None
    old = np.array([float(x["time"]) for x in rs_beats])
    new = np.array([x["time"] for x in moved])
    if clone_hero:
        old, new = new, old
    notes = np.array(sorted(set(notes)), dtype=float)
    end = float(old[-1])
    found = _proven_stretches(notes, np.interp(notes, old, new - old), curve, end)
    if not found:
        return None
    starts, use = found
    weight = np.interp(old, starts + 10.0, use.astype(float))
    return old, (new - old) * weight, _runs(starts, use, end)


def _drums_agree(cp_files, where, shift, curve, note_to_cp, note_to_curve, ffmpeg_path):
    """Last check on a drum correction: kick and snare against the song's own
    drum tracks, where no guitar hides them, or the full mix without tracks."""
    hits = np.array([x["t"] for x in json.loads(cp_files["drum_tab_drums.json"].decode("utf-8"))["hits"]
                     if x["p"] in ("kick", "snare")], dtype=float)
    tracks = [n for n in cp_files if n.startswith("stems/drums") and n.endswith(".ogg")]
    curves = [_full_mix_curve({"stems/full.ogg": cp_files[n]}, ffmpeg_path) for n in tracks]
    if curves:
        size = min(len(x) for x in curves)
        curve = sum(x[:size] / (np.percentile(x, 99) + 1e-9) for x in curves)
    before = np.array([note_to_curve(t) for t in hits])
    moved = before + np.interp(before, where, shift, left=0.0, right=0.0)
    after = moved
    if curves:
        before, after = hits, np.array([note_to_cp(t) for t in moved])
    early, late = [], []
    for start in np.arange(0.0, float(hits.max(initial=0.0)) + 1, 20.0):
        here = (hits >= start) & (hits < start + 20.0)
        if here.any() and np.abs(after - before)[here].max() > 0.003:
            x, y = _note_lag(curve, before[here]), _note_lag(curve, after[here])
            if x and y:
                early.append((abs(x[0]), x[1]))
                late.append((abs(y[0]), y[1]))
    if not early:
        return True
    (lag0, clear0), (lag1, clear1) = np.mean(early, axis=0), np.mean(late, axis=0)
    return clear1 >= clear0 and (not curves or lag1 <= lag0 + 10)


def steady_parts(rs_files, cp_files, to_rs, ffmpeg_path, log, to_cp=None, from_rs=None):
    """Put wandering stretches of the Rocksmith parts back on the recording:
    measure lines, guitar and bass notes and tone changes move together. Then the
    same for the Clone Hero notes, where the Rocksmith beat map is the better one.

    With to_cp the song will play the Clone Hero audio, so its notes are judged
    against that instead. from_rs turns Rocksmith time into Clone Hero time.

    Returns (Rocksmith files, Clone Hero note time to Rocksmith time). The audio
    tracks never use the second one: they already line up as recordings."""
    if not ffmpeg_path or any(n not in rs_files for n in ("song_timeline.json", "stems/full.ogg")) \
            or "song_timeline.json" not in cp_files:
        return rs_files, to_rs
    timeline = json.loads(rs_files["song_timeline.json"].decode("utf-8"))
    ch_beats = [to_rs(x["time"]) for x in
                json.loads(cp_files["song_timeline.json"].decode("utf-8")).get("beats") or []]
    parts = {}
    for entry in _manifest(rs_files).get("arrangements", []):
        if entry.get("file") in rs_files:
            parts[entry["file"]] = json.loads(rs_files[entry["file"]].decode("utf-8"))
    notes = [t for part in parts.values() for t in _onsets(part)]
    curve = _full_mix_curve(rs_files, ffmpeg_path)
    say = lambda runs, move: (", ".join(
        f"{int(a) // 60}:{int(a) % 60:02d}-{int(b) // 60}:{int(b) % 60:02d}" for a, b in runs)
        + f"; moved by up to {np.abs(move).max() * 1000:.0f} ms")
    files = rs_files
    found = wandering_beats(timeline.get("beats") or [], ch_beats, notes, curve)
    if found:
        old, move, runs = found
        fix = lambda t: float(t + np.interp(t, old, move, left=0.0, right=0.0))
        files = dict(rs_files)
        for name, data in [*parts.items(), ("song_timeline.json", timeline)]:
            _move(data, fix, 1.0)
            files[name] = json.dumps(data, separators=(",", ":")).encode("utf-8")
        log("steadied : Rocksmith notes and measure lines were off the recording at " + say(runs, move))
    if "drum_tab_drums.json" not in cp_files:
        return files, to_rs
    drums = [x["t"] for x in json.loads(cp_files["drum_tab_drums.json"].decode("utf-8"))["hits"]]
    rs_beats = timeline.get("beats") or []
    if to_cp and "stems/full.ogg" in cp_files:
        found = wandering_beats([dict(x, time=float(to_cp(x["time"]))) for x in rs_beats],
                                [float(to_cp(t)) for t in ch_beats], drums,
                                _full_mix_curve(cp_files, ffmpeg_path), clone_hero=True)
    else:
        to_cp = None
        found = wandering_beats(rs_beats, ch_beats, [to_rs(t) for t in drums], curve, clone_hero=True)
    if not found:
        return files, to_rs
    where, shift, runs = found
    same = lambda t: float(t)
    if not _drums_agree(cp_files, where, shift, curve if not to_cp else _full_mix_curve(cp_files, ffmpeg_path),
                        same if to_cp else from_rs, same if to_cp else to_rs, ffmpeg_path):
        return files, to_rs
    log("steadied : Clone Hero drums and other notes were off the recording at " + say(runs, shift))

    def note_to_rs(t):
        if to_cp:
            return float(to_rs(t + np.interp(t, where, shift, left=0.0, right=0.0)))
        u = to_rs(t)
        return float(u + np.interp(u, where, shift, left=0.0, right=0.0))
    return files, note_to_rs


# ---------------------------------------------------------------------- build
def _convert(ch_dir, ffmpeg_path, five_fret, drums=None):
    from clonepack import ch2fp
    lines = []
    with tempfile.TemporaryDirectory(prefix="songmerge-cp-") as tmp:
        path = os.path.join(tmp, "cp.feedpak")
        ch2fp.convert(ch_dir, path, ffmpeg=ffmpeg_path, log=lines.append,
                      include_five_fret=five_fret, **(drums or {}))
        files = _read_zip(path)
    return files, lines


def _curve_note(c):
    if isinstance(c, tuple):
        return {"slip_up_to_ms": round(max(abs(v) for v in c[1]) * 1000, 1)}
    return {"curve_us_per_s2": round(c * 1e6, 4)} if c else {}


def time_maps(a, b, c=0.0):
    """(Clone Hero to Rocksmith, Rocksmith to Clone Hero) for find_line's a, b, c."""
    if not c:
        return (lambda t: t + a + b * t), (lambda t: (t - a) / (1.0 + b))

    if isinstance(c, tuple):
        times, extra = np.array(c[0]), np.array(c[1])
        there = lambda t: t + a + b * t + np.interp(t, times, extra)
        grid = np.arange(-120.0, times[-1] + 1200.0, 0.25)
        grid = np.sort(np.concatenate([grid, times]))
        moved = there(grid)
        return there, (lambda t: np.interp(t, moved, grid))

    def to_cp(t):
        u = (t - a) / (1.0 + b)
        for _ in range(4):
            u = u - (u + a + b * u + c * u * u - t) / (1.0 + b + 2.0 * c * u)
        return u
    return (lambda t: t + a + b * t + c * t * t), to_cp


def _drum_error(curve, hits):
    """Typical distance in ms between the drum hits and the sound."""
    errors = []
    for start in np.arange(0.0, hits[-1], 20.0):
        got = _note_lag(curve, hits[(hits >= start) & (hits < start + 20.0)])
        if got:     # an unclear or far reading counts as badly placed
            errors.append(abs(got[0]) if got[1] >= 2.0 and abs(got[0]) <= 80 else 40.0)
    return float(np.mean(errors)) if errors else 40.0


def _judge_version(converted, rs_files, ffmpeg_path):
    """How well one Clone Hero version fits: (sort key, plain description)."""
    cp, lines = converted
    a, b, c, confident, how = find_line(cp, rs_files, None, lambda _line: None, ffmpeg_path)
    to_rs, to_cp = time_maps(a, b, c)
    pro = any("pro_guitar" in s or "pro_bass" in s for s in lines)
    if confident and how != "measures":
        _, to_rs = steady_parts(rs_files, cp, to_rs, ffmpeg_path, lambda _line: None,
                                to_cp if pro else None, from_rs=to_cp)
    hits = np.array([])
    if "drum_tab_drums.json" in cp:
        hits = np.array(sorted({float(to_rs(x["t"])) for x in
                                json.loads(cp["drum_tab_drums.json"].decode("utf-8"))["hits"]}))
    match = (2 if how.startswith("recordings") else 1) if confident else 0
    if len(hits) and "stems/full.ogg" in rs_files:
        error = _drum_error(_full_mix_curve(rs_files, ffmpeg_path), hits)
    else:
        error = 40.0
    tracks = len({hash(data) for name, data in cp.items()
                  if name.startswith("stems/") and name != "stems/full.ogg"})
    real = sum(any(word in s for s in lines) for word in ("pro_guitar", "pro_bass"))
    real += any(x.get("id") == "keys" for x in _manifest(cp).get("arrangements", []))
    # The recording comes first, then drums that are plainly off the sound. Real
    # playable parts outweigh a timing difference too small to notice.
    key = (len(hits) >= 50, match, -max(0, int((error - 7) // 8)), real,
           -int(error // 8), tracks > 1, len(hits))
    text = ("the recordings match" if match == 2 else "timing found from the notes" if match
            else "the recordings do not match")
    text += f"; {len(hits)} drum hits, typically {error:.0f} ms from the sound" if len(hits) else "; no drums"
    text += f"; real guitar, bass or keys parts: {real}" if real else ""
    return key, text


def best_version(ch_dirs, rs_feedpak_path, ffmpeg_path, log, progress=None, drums=None):
    """Try every Clone Hero version of a song against the Rocksmith recording.
    Returns (folder, its converted files) of the best one, for merge()."""
    rs_files = _read_zip(rs_feedpak_path)
    best = None
    log(f"versions : {len(ch_dirs)} Clone Hero versions found; comparing them")
    for number, ch_dir in enumerate(ch_dirs, 1):
        if progress:
            progress(number, len(ch_dirs))
        try:
            converted = _convert(ch_dir, ffmpeg_path, True, drums)
            key, text = _judge_version(converted, rs_files, ffmpeg_path)
        except Exception as exc:
            log(f"version {number}: {ch_dir}: skipped, could not be read ({exc})")
            continue
        log(f"version {number}: {ch_dir}: {text}")
        if best is None or key > best[0]:
            best = (key, ch_dir, converted)
    if best is None:
        raise RuntimeError("None of the Clone Hero versions of this song could be read.")
    log(f"versions : using {best[1]}")
    return best[1], best[2]


def merge(ch_dir, rs_feedpak_path, output_path, ffmpeg_path, log,
          manual_offset_ms=None, nudge_ms=0.0, include_vocals=True, converted=None, drums=None,
          even=True, title_note="", source="Rocksmith"):
    """Build the final FeedPak. Returns the path actually written."""
    from clonepack import ch2fp

    try:
        cp1, lines = converted or _convert(ch_dir, ffmpeg_path, True, drums)
    except ch2fp.NothingToPlay as exc:
        raise RuntimeError(f"Nothing to import from the Clone Hero song: {exc}")
    has_pro = any("pro_guitar" in s or "pro_bass" in s for s in lines)
    rs_files = _read_zip(rs_feedpak_path)

    a, b, c, confident, how = find_line(cp1, rs_files, manual_offset_ms, log, ffmpeg_path)
    # Wandering notes are judged before the user's nudge, which must survive.
    to_rs, to_cp = time_maps(a, b, c)
    steady_to_rs, steady_cp = to_rs, None
    if confident and how not in ("manual", "measures"):
        rs_files, steady_to_rs = steady_parts(rs_files, cp1, to_rs, ffmpeg_path, log,
                                              to_cp if has_pro else None, from_rs=to_cp)
        if steady_to_rs is not to_rs:
            back = to_cp
            steady_cp = lambda t: float(back(steady_to_rs(t)))
    nudge = (nudge_ms or 0.0) / 1000.0
    if nudge:
        a += nudge
        to_rs, to_cp = time_maps(a, b, c)
        log(f"nudge    : {nudge_ms:+.1f} ms applied to Clone Hero content")
    notes_to_rs = lambda t: steady_to_rs(t) + nudge

    if not confident:
        base, ext = os.path.splitext(output_path)
        output_path = base + " - Check timing" + ext

    if has_pro:
        files = _clone_hero_base(ch_dir, ffmpeg_path, cp1, rs_files, a, b, to_cp, log, c, steady_cp,
                                 drums, source)
        if not include_vocals:
            manifest = _manifest(files)
            _drop_vocals(files, manifest)
            files["manifest.yaml"] = _dump_manifest(manifest)
        if even:        # the Rocksmith recording was already evened on conversion
            _log_loudness(_even_loudness(files, ffmpeg_path), log)
        log("result   : Clone Hero base (pro parts found); Rocksmith parts added where missing")
    else:
        files = _rocksmith_base(cp1, rs_files, a, b, notes_to_rs, log, include_vocals, c)
        if how == "measures":
            log("tracks   : left out; they are from the other recording")
        elif how != "none":     # with no offset at all the tracks could not line up
            _add_separate_tracks(cp1, files, a, b, ffmpeg_path, log, c)
        log("result   : Rocksmith base with Clone Hero parts, tracks and extras")
    used = {s["file"] for s in _manifest(files).get("stems", [])}
    for name in [n for n in files if n.startswith("stems/") and n not in used]:
        del files[name]
    _note_in_title(files, title_note)
    _write_zip(output_path, files)
    return output_path


def _drop_vocals(files, manifest):
    """Leave out the vocal sheet music; the lyrics stay."""
    manifest["arrangements"] = [x for x in manifest["arrangements"] if x.get("id") != "vocals"]
    files.pop("notation_vocals.json", None)


def _note_in_title(files, note):
    """Tell a second copy apart in the player's library, e.g. "Breed (2)"."""
    if note:
        manifest = _manifest(files)
        manifest["title"] = f"{manifest.get('title', '')}{note}"
        files["manifest.yaml"] = _dump_manifest(manifest)


def _log_loudness(gain, log):
    log("loudness : " + ("could not be measured" if gain is None else f"{gain:+.1f} dB"))


_GENRE_WORDS = {"poprock": "Pop Rock", "numetal": "Nu Metal", "rnb": "R&B",
                "hiphop": "Hip-Hop", "hiphoprap": "Hip-Hop/Rap"}


def tidy_genre(raw):
    """One spelling per genre, so FeedBack's genre list has no near-duplicates."""
    text = " ".join(str(raw or "").split())
    if text.lower() in ("", "none", "unknown", "unknown genre", "other", "n/a"):
        return None
    known = _GENRE_WORDS.get(re.sub(r"[^a-z0-9]", "", text.lower().replace("&", "n")))
    return known or (text.title() if text == text.lower() else text)


def _add_details(manifest, ini, rs_manifest):
    """Genre and chart credits, in the fields FeedBack's library reads."""
    genre = tidy_genre(ini.get("genre"))
    if genre:
        manifest["genres"] = [genre]
    authors = [a for a in rs_manifest.get("authors") or [] if isinstance(a, dict)]
    charter = " ".join(str(ini.get("charter") or ini.get("frets") or "").split())
    if charter.lower() not in ("", "none", "unknown", "unknown charter") and \
            charter.lower() not in {str(a.get("name")).lower() for a in authors}:
        authors.append({"name": re.sub(r"\s*,\s*", ", ", charter), "role": "charter"})
    if authors:
        manifest["authors"] = authors


def _order_arrangements(manifest):
    """FeedBack's library re-sorts arrangements by name (Lead, Combo, Rhythm,
    Bass, then the rest) but plays them by manifest position. Keep the manifest
    in that same order, or an instrument button starts the wrong part."""
    # FeedBack lists a plain "drums" entry but never loads it (the drum chart is
    # the song's own drum_tab), which shifts every later part by one. The score
    # entry has the same notes and does load, so it alone is listed, as "Drums".
    parts = manifest.get("arrangements", [])
    if any(a.get("id") == "drums_score" for a in parts):
        parts = [a for a in parts if a.get("id") != "drums"]
        for part in parts:
            if part.get("id") == "drums_score":
                part["name"] = "Drums"
        manifest["arrangements"] = parts
    prio = {"Lead": 0, "Combo": 1, "Rhythm": 2, "Bass": 3}
    manifest["arrangements"] = sorted(
        manifest.get("arrangements", []), key=lambda a: prio.get(a.get("name"), 99))


def _run_ffmpeg(ffmpeg_path, args):
    run = subprocess.run([ffmpeg_path, "-y", "-v", "error", *args], capture_output=True)
    if run.returncode:
        raise RuntimeError("audio track failed: "
                           + run.stderr.decode("utf-8", "replace").strip()[-300:])
    return run.stdout


def _loudness(ffmpeg_path, path):
    """(level, length in seconds) of a sound file."""
    raw = _run_ffmpeg(ffmpeg_path, ["-i", path, "-ac", "1", "-ar", "8000", "-f", "f32le", "-"])
    wave = np.frombuffer(raw, dtype=np.float32).astype(np.float64)
    return (float(np.sqrt(np.mean(wave ** 2))) if len(wave) else 0.0), len(wave) / 8000.0


def track_filter(a, b, gain):
    """FFmpeg filter that moves a Clone Hero track by rs = t + a + b*t.

    Drift is a plain speed change (at most 0.5%), the same for every track, so
    the tracks stay locked to each other."""
    steps = []
    if abs(b) > 2e-6:
        steps += ["aresample=192000", f"asetrate={round(192000 / (1.0 + b))}"]
    steps.append("aresample=44100")
    if a > 0:
        steps.append(f"adelay=delays={round(a * 44100)}S:all=1")
    elif a < 0:
        steps += [f"atrim=start_sample={round(-a * 44100)}", "asetpts=PTS-STARTPTS"]
    steps.append(f"volume={gain:.4f}")
    return ",".join(steps)


def _bend_track(ffmpeg_path, src, dst, to_cp, gain, duration):
    """Move a track by the gentle curve: every output moment is read from its
    own place in the source (four-point interpolation at twice the rate)."""
    rate, fine = 44100, 88200
    raw = _run_ffmpeg(ffmpeg_path, ["-i", src, "-vn", "-ac", "2", "-ar", str(fine), "-f", "s16le", "-"])
    wave = np.frombuffer(raw, dtype=np.int16).reshape(-1, 2)
    total = int(round(duration * rate))
    out = np.zeros((total, 2), dtype=np.int16)
    for start in range(0, total, 1 << 20):
        t = np.arange(start, min(total, start + (1 << 20)))
        at = to_cp(t / rate) * fine
        i = np.floor(at).astype(np.int64)
        ok = (i >= 1) & (i + 2 < len(wave))
        i, f = i[ok], (at[ok] - i[ok])[:, None]
        p0, p1, p2, p3 = (wave[i + k].astype(np.float64) for k in (-1, 0, 1, 2))
        y = p1 + 0.5 * f * (p2 - p0 + f * (2 * p0 - 5 * p1 + 4 * p2 - p3 + f * (3 * (p1 - p2) + p3 - p0)))
        out[t[ok]] = np.clip(np.round(y * gain), -32768, 32767)
    run = subprocess.run([ffmpeg_path, "-y", "-v", "error", "-f", "s16le", "-ar", str(rate), "-ac", "2",
                          "-i", "-", "-c:a", "libvorbis", "-q:a", "5", dst],
                         input=out.tobytes(), capture_output=True)
    if run.returncode:
        raise RuntimeError("audio track failed: " + run.stderr.decode("utf-8", "replace").strip()[-300:])


def _add_separate_tracks(cp, files, a, b, ffmpeg_path, log, c=0.0):
    """Add the Clone Hero instrument tracks beside the Rocksmith full mix.

    FeedBack plays "full" alone while every track is on, and switches to the
    tracks once one is turned down. That needs every track marked on (all off is
    silence) and within 50 ms of the full mix's length."""
    manifest = _manifest(files)
    tracks = [s for s in _manifest(cp).get("stems", []) if s.get("id") != "full"]
    if (not tracks or not ffmpeg_path or "stems/full.ogg" not in files
            or "stems/full.ogg" not in cp):
        return
    with tempfile.TemporaryDirectory(prefix="songmerge-tr-") as tmp:
        def put(name, data):
            path = os.path.join(tmp, name)
            with open(path, "wb") as fh:
                fh.write(data)
            return path

        rs_level, duration = _loudness(ffmpeg_path, put("rs.ogg", files["stems/full.ogg"]))
        cp_level, _ = _loudness(ffmpeg_path, put("cp.ogg", cp["stems/full.ogg"]))
        # Match the Rocksmith loudness, but never by more than a factor of two.
        gain = min(2.0, max(0.5, rs_level / cp_level)) if rs_level and cp_level else 1.0

        def move(track):
            src = put("in-" + os.path.basename(track["file"]), cp[track["file"]])
            dst = os.path.join(tmp, "out-" + os.path.basename(track["file"]))
            if c:
                _bend_track(ffmpeg_path, src, dst, time_maps(a, b, c)[1], gain, duration)
            else:
                _run_ffmpeg(ffmpeg_path, ["-i", src, "-vn", "-af", track_filter(a, b, gain) + ",apad",
                                          "-t", f"{duration:.4f}",
                                          "-c:a", "libvorbis", "-q:a", "5", dst])
            with open(dst, "rb") as fh:
                return fh.read()

        with ThreadPoolExecutor(2 if c else 4) as pool:
            for track, data in zip(tracks, pool.map(move, tracks)):
                files[track["file"]] = data
    manifest["stems"] = [s for s in manifest["stems"] if s.get("id") == "full"] + [
        dict(s, default="on") for s in tracks]
    files["manifest.yaml"] = _dump_manifest(manifest)
    log("tracks   : " + ", ".join(s["id"] for s in tracks))


def _add_vocals(cp, files, manifest, to_rs, grow):
    """Clone Hero vocal sheet music, plus sung pitches when Rocksmith has none."""
    entry = next((x for x in _manifest(cp).get("arrangements", [])
                  if x.get("id") == "vocals" and x.get("notation") in cp), None)
    if not entry:
        return False
    notation = json.loads(cp[entry["notation"]].decode("utf-8"))
    _move(notation, to_rs, grow)
    files[entry["notation"]] = json.dumps(notation, separators=(",", ":")).encode("utf-8")
    manifest["arrangements"].append(dict(entry))
    if "lyrics.json" not in files and "lyrics.json" in cp:
        lyrics = json.loads(cp["lyrics.json"].decode("utf-8"))
        _move(lyrics, to_rs, grow)
        files["lyrics.json"] = json.dumps(lyrics, ensure_ascii=False,
                                          separators=(",", ":")).encode("utf-8")
        manifest["lyrics"] = "lyrics.json"
    if "vocal_pitch.json" not in files and "vocal_pitch.json" in cp:
        from clonepack.ch2fp import pair_pitches
        pitch = json.loads(cp["vocal_pitch.json"].decode("utf-8"))
        _move(pitch, to_rs, grow)
        # Hang the pitches on the lyrics the song shows, when they match.
        paired = pair_pitches(_lyrics(files),
                              [(n["t"], n["d"], n["midi"]) for n in pitch["notes"]])
        if len(paired) * 2 >= len(pitch["notes"]):
            pitch["notes"] = paired
        files["vocal_pitch.json"] = json.dumps(pitch, separators=(",", ":")).encode("utf-8")
        manifest["vocal_pitch"] = "vocal_pitch.json"
    return True


def _rocksmith_base(cp, rs, a, b, to_rs, log, include_vocals=True, c=0.0):
    files = dict(rs)
    manifest = _manifest(rs)
    cp_manifest = _manifest(cp)
    timeline = json.loads(rs["song_timeline.json"].decode("utf-8")) \
        if "song_timeline.json" in rs else {}
    grow = 1.0 + b
    # Only a song that came as a FeedPak has any of these already.
    theirs = {x.get("id") for x in cp_manifest.get("arrangements", [])} - (
        set() if include_vocals else {"vocals"})
    arrangements = [x for x in manifest.get("arrangements", [])
                    if x.get("id") not in theirs & {"drums", "drums_score", "keys", "vocals"}]
    added = []
    for entry in cp_manifest.get("arrangements", []):
        # "keys" is always the pro part; five-button keys have their own id.
        if entry.get("id") not in ("drums", "drums_score", "keys"):
            continue
        data = json.loads(cp[entry["file"]].decode("utf-8"))
        _move(data, to_rs, grow)
        if timeline.get("beats") is not None and "beats" in data:
            data["beats"] = timeline["beats"]
        files[entry["file"]] = json.dumps(data, separators=(",", ":")).encode("utf-8")
        arrangements.append(dict(entry))
        added.append(entry["id"])
    if "drum_tab_drums.json" in cp:
        tab = json.loads(cp["drum_tab_drums.json"].decode("utf-8"))
        for hit in tab["hits"]:
            hit["t"] = round(to_rs(hit["t"]), 3)
        files["drum_tab_drums.json"] = json.dumps(tab, separators=(",", ":")).encode("utf-8")
        manifest["drum_tab"] = "drum_tab_drums.json"
    manifest["arrangements"] = arrangements
    if include_vocals and _add_vocals(cp, files, manifest, to_rs, grow):
        added.append("vocals")
    extras = _extras(cp, files, manifest, to_rs)
    _order_arrangements(manifest)
    _add_details(manifest, cp_manifest.get("x_clonehero_ini") or {}, _manifest(rs))
    manifest["x_clonehero_base"] = False
    manifest["x_clonehero_to_rocksmith_shift"] = {
        "offset_s": round(a, 4), "drift_ms_per_s": round(b * 1000.0, 4),
        **_curve_note(c)}
    files["manifest.yaml"] = _dump_manifest(manifest)
    log("added    : Clone Hero " + ", ".join(added) + (" + drum tab" if "drum_tab_drums.json" in cp else "")
        + (f"; extras: {', '.join(extras)}" if extras else ""))
    return files


def _places(arr):
    """[(time, string, fret)] of every note, chords included."""
    notes = list(arr.get("notes", []))
    for chord in arr.get("chords", []):
        notes += [dict(n, t=n.get("t", chord["t"])) for n in chord.get("notes", [])]
    return sorted((n["t"], n["s"], n["f"]) for n in notes)


def _same_places(cp_arr, rs_arr, to_cp):
    """(notes on the same string and fret, notes the two parts play together)."""
    rs = np.array([(to_cp(t), s, f) for t, s, f in _places(rs_arr)])
    same = both = 0
    for t, s, f in _places(cp_arr) if len(rs) else []:
        near = rs[np.searchsorted(rs[:, 0], t - 0.04):np.searchsorted(rs[:, 0], t + 0.04)]
        both += len(near) > 0
        same += bool(((near[:, 1] == s) & (near[:, 2] == f)).any())
    return same, both


def _even_loudness(files, ffmpeg_path):
    """Bring every track up or down together, so the mix is at -16 LUFS with
    its peaks no higher than -1 dB (the Rocksmith audio gets the same level)."""
    with tempfile.TemporaryDirectory(prefix="songmerge-lv-") as tmp:
        names = [n for n in files if n.endswith(".ogg")]
        for number, name in enumerate(names):
            with open(os.path.join(tmp, f"{number}.ogg"), "wb") as fh:
                fh.write(files[name])
        mix = os.path.join(tmp, f"{names.index('stems/full.ogg')}.ogg")
        told = subprocess.run([ffmpeg_path, "-hide_banner", "-i", mix, "-vn", "-af",
                               "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
                              capture_output=True).stderr.decode("utf-8", "replace")
        level = re.findall(r"I:\s+(-?[\d.]+) LUFS", told)
        peak = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", told)
        if not level or not peak:
            return None
        gain = min(-16.0 - float(level[-1]), -1.0 - float(peak[-1]))
        if abs(gain) < 0.3:
            return 0.0

        def change(number):
            out = os.path.join(tmp, f"{number}-out.ogg")
            _run_ffmpeg(ffmpeg_path, ["-i", os.path.join(tmp, f"{number}.ogg"), "-vn", "-af",
                                      f"volume={gain:.2f}dB", "-c:a", "libvorbis", "-q:a", "5", out])
            with open(out, "rb") as fh:
                return fh.read()

        with ThreadPoolExecutor(4) as pool:
            files.update(zip(names, pool.map(change, range(len(names)))))
    return gain


def standalone(ch_dir, output_path, ffmpeg_path, log, drums=None, even=True, include_vocals=True,
               title_note=""):
    """A FeedPak from a Clone Hero song alone, with the parts it has.
    Returns a remark for the user, or ""."""
    from clonepack import ch2fp
    try:
        files, lines = _convert(ch_dir, ffmpeg_path, False, drums)
    except ch2fp.NothingToPlay:
        raise RuntimeError("It has no drums, Pro Keys, Pro Guitar or Pro Bass, so there is "
                           "nothing to play without its Rocksmith version.") from None
    for line in lines:
        log(line)
    files = dict(files)
    if even and "stems/full.ogg" in files:
        _log_loudness(_even_loudness(files, ffmpeg_path), log)
    manifest = _manifest(files)
    if not include_vocals:
        _drop_vocals(files, manifest)
    _order_arrangements(manifest)
    _add_details(manifest, manifest.get("x_clonehero_ini") or {}, {})
    for stem in manifest.get("stems", []):
        stem["default"] = "on"      # see _add_separate_tracks: all off would be silent
    manifest["x_no_rocksmith"] = True
    files["manifest.yaml"] = _dump_manifest(manifest)
    _note_in_title(files, title_note)
    _write_zip(output_path, files)
    how = set((manifest.get("x_pro_tuning") or {}).values())
    log("result   : made from the Clone Hero song only")
    return ("Tuning not given by the chart: standard tuning used" if "assumed" in how else
            "Tuning not given by the chart: Drop D worked out from the chords"
            if "worked out" in how else "")


def rocksmith_only(source, output_path, log, title_note=""):
    """The converted Rocksmith song as it is, marked as having no other parts."""
    files = _read_zip(source)
    manifest = _manifest(files)
    _order_arrangements(manifest)
    manifest["x_rocksmith_only"] = True
    files["manifest.yaml"] = _dump_manifest(manifest)
    _note_in_title(files, title_note)
    _write_zip(output_path, files)
    log("result   : made from the Rocksmith song only")


def tidy_feedpak(source, output_path, ffmpeg_path):
    """A song already made for feedBack, with its files where merge() expects them."""
    files = _read_zip(source)
    manifest = _manifest(files)
    for entry in manifest.get("arrangements") or []:
        old, new = entry.get("file"), f"arrangements/{entry.get('id')}.json"
        if old and old != new and old in files and entry.get("id"):
            files[new] = files.pop(old)
            entry["file"] = new
    for key in ("song_timeline", "lyrics", "vocal_pitch"):
        old = manifest.get(key)
        if isinstance(old, str) and old in files and old != f"{key}.json":
            files[f"{key}.json"] = files.pop(old)
            manifest[key] = f"{key}.json"
    stems = [s for s in manifest.get("stems") or [] if s.get("file") in files]
    if not stems:
        raise RuntimeError("This feedBack song has no recording in it.")
    full = next((s for s in stems if s.get("id") == "full"), stems[0] if len(stems) == 1 else None)
    if not full or full["file"] != "stems/full.ogg":
        with tempfile.TemporaryDirectory(prefix="songmerge-fp-") as tmp:
            put, parts = [], [full] if full else stems
            for number, stem in enumerate(parts):
                path = os.path.join(tmp, f"{number}{os.path.splitext(stem['file'])[1]}")
                with open(path, "wb") as fh:
                    fh.write(files[stem["file"]])
                put += ["-i", path]
            out = os.path.join(tmp, "full.ogg")
            mix = ["-filter_complex", f"amix=inputs={len(parts)}:normalize=0:duration=longest"]
            _run_ffmpeg(ffmpeg_path, put + (mix if len(parts) > 1 else []) + [
                "-vn", "-c:a", "libvorbis", "-q:a", "5", out])
            with open(out, "rb") as fh:
                files["stems/full.ogg"] = fh.read()
        manifest["stems"] = [{"id": "full", "file": "stems/full.ogg", "default": "on"}] + [
            s for s in stems if s is not full]
    manifest.pop("x_rocksmith_only", None)
    manifest.pop("x_no_rocksmith", None)
    files["manifest.yaml"] = _dump_manifest(manifest)
    _write_zip(output_path, files)
    return output_path


def made_from(path):
    """Which single side a finished song was made from, or "both"."""
    try:
        with zipfile.ZipFile(path) as zf:
            manifest = zf.read("manifest.yaml")
    except (OSError, KeyError, zipfile.BadZipFile):
        return "both"
    return ("clone_hero" if b"x_no_rocksmith: true" in manifest else
            "rocksmith" if b"x_rocksmith_only: true" in manifest else "both")


def _clone_hero_base(ch_dir, ffmpeg_path, cp_with_five, rs, a, b, to_cp, log, c=0.0, steady_cp=None,
                     drums=None, source="Rocksmith"):
    base, _ = _convert(ch_dir, ffmpeg_path, False, drums)
    base = dict(base)
    manifest = _manifest(base)
    if steady_cp:       # its own beats and notes, but never its audio
        for name in list(base):
            if name.startswith("arrangements/") or name in (
                    "song_timeline.json", "drum_tab_drums.json", "lyrics.json",
                    "vocal_pitch.json", "notation_vocals.json"):
                data = json.loads(base[name].decode("utf-8"))
                _move(data, steady_cp, 1.0)
                base[name] = json.dumps(data, ensure_ascii=False,
                                        separators=(",", ":")).encode("utf-8")
        _extras(dict(base), base, manifest, steady_cp)
    cp_ids = {x["id"] for x in manifest.get("arrangements", [])}
    rs_manifest = _manifest(rs)
    grow = 1.0 / (1.0 + b)
    added = []
    for arr in rs_manifest.get("arrangements", []):
        arr_id = arr.get("id")
        if arr_id in _NOT_ADDED or "file" not in arr:
            continue
        data = json.loads(rs[arr["file"]].decode("utf-8"))
        if arr_id in cp_ids:
            cp_arr = json.loads(base[f"arrangements/{arr_id}.json"].decode("utf-8"))
            share = _match_share(_onsets(cp_arr), [to_cp(t) for t in _onsets(data)])
            log(f"part check: {arr_id}: {share * 100:.0f}% of Clone Hero notes have a "
                "Rocksmith note within 40 ms")
            # The chart seldom states its tuning. Played on the same strings and
            # frets as the Rocksmith part, it must be in the Rocksmith tuning.
            same, both = _same_places(cp_arr, data, to_cp)
            tuning = data.get("tuning")
            if tuning and both >= 20 and same >= 0.5 * both and tuning != cp_arr.get("tuning"):
                cp_arr["tuning"] = tuning
                for entry in manifest["arrangements"]:
                    if entry["id"] == arr_id:
                        entry["tuning"] = tuning
                base[f"arrangements/{arr_id}.json"] = json.dumps(
                    cp_arr, separators=(",", ":")).encode("utf-8")
                manifest.setdefault("x_pro_tuning", {})[arr_id] = "Rocksmith"
                log(f"tuning   : {arr_id}: {tuning} taken from Rocksmith "
                    f"({same} of {both} notes on the same string and fret)")
            # The Clone Hero part has no tones; keep the Rocksmith ones on it.
            if data.get("tones") and not cp_arr.get("tones"):
                _move(data["tones"].get("changes"), to_cp, grow)
                cp_arr["tones"] = data["tones"]
                base[f"arrangements/{arr_id}.json"] = json.dumps(
                    cp_arr, separators=(",", ":")).encode("utf-8")
                log(f"tones    : {arr_id}: Rocksmith tones kept on the Clone Hero part")
            data = json.loads(rs[arr["file"]].decode("utf-8"))
            arr = dict(arr, id=f"{arr_id}_rocksmith", name=f"{arr['name']} ({source})")
            data["name"] = arr["name"]
            arr_id = arr["id"]
        _move(data, to_cp, grow)
        name = f"arrangements/{arr_id}.json"
        base[name] = json.dumps(data, separators=(",", ":")).encode("utf-8")
        entry = dict(arr)
        entry["file"] = name
        manifest["arrangements"].append(entry)
        added.append(arr_id)
    _order_arrangements(manifest)
    _add_details(manifest, manifest.get("x_clonehero_ini") or {}, rs_manifest)
    for stem in manifest.get("stems", []):
        stem["default"] = "on"      # see _add_separate_tracks: all off would be silent
    manifest["x_clonehero_base"] = True
    manifest["x_rocksmith_parts_added"] = added
    manifest["x_rocksmith_to_clonehero_shift"] = {
        "offset_s": round(a, 4), "drift_ms_per_s": round(b * 1000.0, 4),
        **_curve_note(c)}
    base["manifest.yaml"] = _dump_manifest(manifest)
    log("added    : Rocksmith parts " + (", ".join(added) if added else "none"))
    return base


# ------------------------------------------------- Guitar Pro, MIDI, sheet music
SCORE_AGREES = 0.72         # right songs measured 0.74 to 0.99, wrong ones 0.29 to 0.68


def chart_places(ch_dir):
    """(onsets of every chart part in quarter notes, quarter notes to seconds)."""
    from clonepack import chart as chart_reader, ini as ini_reader, mid as mid_reader
    find = {name.lower(): os.path.join(ch_dir, name) for name in os.listdir(ch_dir)}
    ini = ini_reader.parse(find["song.ini"]) if "song.ini" in find else {}
    yes = lambda key: str(ini.get(key, "")).lower() in ("true", "1", "yes", "on")
    data = None
    if "notes.mid" in find:
        try:
            data = mid_reader.parse(find["notes.mid"],
                                    five_lane=yes("five_lane_drums") and not yes("pro_drums"))
        except Exception:
            if "notes.chart" not in find:
                raise
    if data is None:
        data = chart_reader.parse(find["notes.chart"])
    try:
        delay = float(ini.get("delay", 0) or 0) / 1000.0
    except ValueError:
        delay = 0.0
    beat_map, unit = data["timemap"], data["resolution"]
    last = max([e["time"] for group in (*data["parts"].values(), *data.get("pro", {}).values(),
                                        data["drums_by_diff"], data["keys"])
                for events in group.values() for e in events] + data["beats"] + [0.0])
    steps = [0.0]
    while steps[-1] < last + 60:
        steps.append(beat_map.seconds(len(steps) * unit / 4))
    steps, count = np.array(steps), np.arange(len(steps)) / 4.0
    hardest = lambda group: [np.interp(sorted({e["time"] for e in group[max(group)]}), steps, count)] \
        if group else []
    parts, pro = data["parts"], data.get("pro", {})
    chart = {"guitar": hardest(parts.get("lead")) + hardest(parts.get("rhythm"))
             + hardest(pro.get("pro_guitar")),
             "bass": hardest(parts.get("bass")) + hardest(pro.get("pro_bass")),
             "drums": hardest(data["drums_by_diff"]),
             "keys": hardest(data["keys"]) + hardest(parts.get("keys_five"))}
    slow = (steps[1] - steps[0]) * 4    # before the first beat
    return chart, lambda q: (float(np.interp(q, count, steps)) if q >= 0 else q * slow) + delay


def score_times(score, place, seconds):
    """(when, ends) for scores.arrangements()."""
    speed, shifts, _agreement = place
    begins = [speed * q + shift for (_n, q), shift in zip(score.played, shifts)]
    number, q = score.played[-1]
    edge, ends = speed * (q + score.bars[number].length) + shifts[-1] + 4, []
    for begin, shift in zip(reversed(begins), reversed(shifts)):
        ends.append((edge - shift) / speed)
        edge = min(edge, begin)
    ends.reverse()
    return (lambda q, bar: seconds(speed * q + shifts[bar])), ends


def best_score_version(score, ch_dirs, log):
    """(folder, place, seconds) of the Clone Hero version the score fits best."""
    import scores
    best = None
    for ch_dir in ch_dirs:
        try:
            chart, seconds = chart_places(ch_dir)
            place = scores.place_on_chart(score, chart)
        except Exception as exc:
            log(f"versions : {ch_dir}: skipped, could not be read ({exc})")
            continue
        agreement = place[2] if place else 0.0
        if len(ch_dirs) > 1:
            log(f"versions : {ch_dir}: {agreement * 100:.0f}% agreement")
        # Drums are what is wanted from this side.
        key = bool(chart["drums"]) and agreement >= SCORE_AGREES, round(agreement, 2), len(chart["drums"] or ())
        if best is None or key > best[0]:
            best = key, ch_dir, place, seconds
    if best is None:
        raise RuntimeError("None of the Clone Hero versions of this song could be read.")
    return best[1:]


def merge_score(score, ch_dirs, output_path, ffmpeg_path, log, nudge_ms=0.0, include_vocals=True,
                drums=None, even=True, title_note=""):
    """The Clone Hero song and its recording, with the parts of a Guitar Pro, MIDI
    or MusicXML file added. Returns the path actually written."""
    import scores
    from clonepack import ch2fp
    ch_dir, place, seconds = best_score_version(score, ch_dirs, log)
    sure = bool(place) and place[2] >= SCORE_AGREES
    if not place:
        place = 1.0, [0.0] * len(score.played), 0.0
    moves = sum(a != b for a, b in zip(place[1], place[1][1:]))
    log(f"align    : {score.kind} bars placed on the chart; {place[2] * 100:.0f}% agreement, "
        f"{moves} place{'' if moves == 1 else 's'} where the bars differ"
        + ("" if sure else ". TIMING CHECK RECOMMENDED"))
    if not sure:
        base, ext = os.path.splitext(output_path)
        output_path = base + " - Check timing" + ext
    try:
        files, _lines = _convert(ch_dir, ffmpeg_path, False, drums)
    except ch2fp.NothingToPlay:         # only five-button parts: keep the recording
        files, _lines = _convert(ch_dir, ffmpeg_path, True, drums)
        manifest = _manifest(files)
        for entry in manifest["arrangements"]:
            files.pop(entry.get("file"), None)
        manifest["arrangements"] = []
        files["manifest.yaml"] = _dump_manifest(manifest)
    files = dict(files)
    manifest = _manifest(files)
    when, ends = score_times(score, place, seconds)
    nudge = (nudge_ms or 0.0) / 1000.0          # "higher" makes the Clone Hero notes later
    beats = json.loads(files["song_timeline.json"].decode("utf-8")).get("beats") or []
    have = {x["id"] for x in manifest["arrangements"]}
    added = []
    for entry, arr in scores.arrangements(score, lambda q, bar: when(q, bar) - nudge, ends, beats):
        if entry["id"] in have:
            entry["id"] += "_score"
            entry["name"] = arr["name"] = f"{entry['name']} ({score.kind})"
            entry["file"] = f"arrangements/{entry['id']}.json"
        files[entry["file"]] = json.dumps(arr, separators=(",", ":")).encode("utf-8")
        manifest["arrangements"].append(entry)
        added.append(entry["name"])
    if not added:
        raise RuntimeError(f"No notes in the {score.kind} file could be placed on this song.")
    if not include_vocals:
        _drop_vocals(files, manifest)
    _order_arrangements(manifest)
    _add_details(manifest, manifest.get("x_clonehero_ini") or {}, {})
    for stem in manifest.get("stems", []):
        stem["default"] = "on"          # see _add_separate_tracks
    manifest["x_clonehero_base"] = True
    manifest["x_score_parts_added"] = {"from": score.kind, "parts": added,
                                       "agreement": round(place[2], 3)}
    files["manifest.yaml"] = _dump_manifest(manifest)
    if even:
        _log_loudness(_even_loudness(files, ffmpeg_path), log)
    _note_in_title(files, title_note)
    _write_zip(output_path, files)
    log(f"added    : {score.kind} parts " + ", ".join(added))
    log(f"result   : Clone Hero base with the {score.kind} parts added")
    return output_path
