"""SongMerge's own alignment and merge, built on clonepack.

Clone Hero timing is kept exactly as charted. The only thing SongMerge does to
Clone Hero content is move it with ONE straight line (steady offset plus slow
drift) onto the Rocksmith recording. No beat-grid warp, no grid snap.

Two results:
  * Rocksmith base (default): the Rocksmith FeedPak plus Clone Hero drums and
    extras (star power / solo / fill markers, harmony vocals, song.ini details),
    all moved by the line.
  * Clone Hero base (the Clone Hero song has pro guitar or bass): the clonepack
    FeedPak (its audio, separate tracks, drums, pro parts, markers) plus any
    Rocksmith part it lacks, moved into Clone Hero time.
"""
import difflib
import json
import os
import re
import tempfile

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
    import subprocess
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


def find_line(cp_files, rs_files, manual_offset_ms, log, ffmpeg_path=None):
    """Returns (a, b, confident, how)."""
    if manual_offset_ms is not None:
        log(f"align    : manual offset {manual_offset_ms:+.1f} ms")
        return manual_offset_ms / 1000.0, 0.0, True, "manual"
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


# ---------------------------------------------------------------------- build
def _convert(ch_dir, ffmpeg_path, five_fret):
    from clonepack import ch2fp
    lines = []
    with tempfile.TemporaryDirectory(prefix="songmerge-cp-") as tmp:
        path = os.path.join(tmp, "cp.feedpak")
        ch2fp.convert(ch_dir, path, ffmpeg=ffmpeg_path, log=lines.append,
                      include_five_fret=five_fret)
        files = _read_zip(path)
    return files, lines


def merge(ch_dir, rs_feedpak_path, output_path, ffmpeg_path, log,
          manual_offset_ms=None, nudge_ms=0.0):
    """Build the final FeedPak. Returns the path actually written."""
    from clonepack import ch2fp

    try:
        cp1, lines = _convert(ch_dir, ffmpeg_path, True)
    except ch2fp.NothingToPlay as exc:
        raise RuntimeError(f"Nothing to import from the Clone Hero song: {exc}")
    has_pro = any("pro_guitar" in s or "pro_bass" in s for s in lines)
    rs_files = _read_zip(rs_feedpak_path)

    a, b, confident, how = find_line(cp1, rs_files, manual_offset_ms, log, ffmpeg_path)
    a += (nudge_ms or 0.0) / 1000.0
    if nudge_ms:
        log(f"nudge    : {nudge_ms:+.1f} ms applied to Clone Hero content")
    to_rs = lambda t: t + a + b * t
    to_cp = lambda t: (t - a) / (1.0 + b)

    if not confident:
        base, ext = os.path.splitext(output_path)
        output_path = base + " - Check timing" + ext

    if has_pro:
        files = _clone_hero_base(ch_dir, ffmpeg_path, cp1, rs_files, a, b, to_cp, log)
        log("result   : Clone Hero base (pro parts found); Rocksmith parts added where missing")
    else:
        files = _rocksmith_base(cp1, rs_files, a, b, to_rs, log)
        log("result   : Rocksmith base with Clone Hero drums and extras")
    _write_zip(output_path, files)
    return output_path


def _order_arrangements(manifest):
    """FeedBack's library re-sorts arrangements by name (Lead, Combo, Rhythm,
    Bass, then the rest) but plays them by manifest position. Keep the manifest
    in that same order, or an instrument button starts the wrong part."""
    prio = {"Lead": 0, "Combo": 1, "Rhythm": 2, "Bass": 3}
    manifest["arrangements"] = sorted(
        manifest.get("arrangements", []), key=lambda a: prio.get(a.get("name"), 99))


def _rocksmith_base(cp, rs, a, b, to_rs, log):
    files = dict(rs)
    manifest = _manifest(rs)
    cp_manifest = _manifest(cp)
    timeline = json.loads(rs["song_timeline.json"].decode("utf-8")) \
        if "song_timeline.json" in rs else {}
    grow = 1.0 + b
    arrangements = [x for x in manifest.get("arrangements", [])
                    if x.get("id") not in ("drums", "drums_score")]
    added = []
    for entry in cp_manifest.get("arrangements", []):
        if entry.get("id") not in ("drums", "drums_score"):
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
    extras = _extras(cp, files, manifest, to_rs)
    _order_arrangements(manifest)
    manifest["x_clonehero_base"] = False
    manifest["x_clonehero_to_rocksmith_shift"] = {
        "offset_s": round(a, 4), "drift_ms_per_s": round(b * 1000.0, 4)}
    files["manifest.yaml"] = _dump_manifest(manifest)
    log("drums    : " + ", ".join(added) + (" + drum tab" if "drum_tab_drums.json" in cp else "")
        + (f"; extras: {', '.join(extras)}" if extras else ""))
    return files


def _clone_hero_base(ch_dir, ffmpeg_path, cp_with_five, rs, a, b, to_cp, log):
    base, _ = _convert(ch_dir, ffmpeg_path, False)
    base = dict(base)
    manifest = _manifest(base)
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
            # The Clone Hero part has no tones; keep the Rocksmith ones on it.
            if data.get("tones") and not cp_arr.get("tones"):
                _move(data["tones"].get("changes"), to_cp, grow)
                cp_arr["tones"] = data["tones"]
                base[f"arrangements/{arr_id}.json"] = json.dumps(
                    cp_arr, separators=(",", ":")).encode("utf-8")
                log(f"tones    : {arr_id}: Rocksmith tones kept on the Clone Hero part")
            continue
        _move(data, to_cp, grow)
        name = f"arrangements/{arr_id}.json"
        base[name] = json.dumps(data, separators=(",", ":")).encode("utf-8")
        entry = dict(arr)
        entry["file"] = name
        manifest["arrangements"].append(entry)
        added.append(arr_id)
    _order_arrangements(manifest)
    manifest["x_clonehero_base"] = True
    manifest["x_rocksmith_parts_added"] = added
    manifest["x_rocksmith_to_clonehero_shift"] = {
        "offset_s": round(a, 4), "drift_ms_per_s": round(b * 1000.0, 4)}
    base["manifest.yaml"] = _dump_manifest(manifest)
    log("added    : Rocksmith parts " + (", ".join(added) if added else "none"))
    return base
