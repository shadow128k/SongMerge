"""Shared file helpers for SongMerge's clonepack-based merge (see songmerge_core.py)."""
import io
import json
import os
import sys
import tempfile
import zipfile

import yaml

_TIME_KEYS = ("t", "time", "start_time", "end_time")
_NOT_ADDED = {"drums", "drums_score", "vocals"}


def prepare_clonepack(resource_dirs):
    for base in resource_dirs:
        root = os.path.join(base, "clonepack-main")
        if os.path.isdir(os.path.join(root, "clonepack")):
            if root not in sys.path:
                sys.path.insert(0, root)
            return
    raise ModuleNotFoundError("Could not locate the bundled clonepack package.")


def _read_zip(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def _write_zip(path, files):
    part = path + ".part"
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    os.replace(part, path)


def _manifest(files):
    return yaml.safe_load(files["manifest.yaml"].decode("utf-8"))


def _dump_manifest(manifest):
    return yaml.safe_dump(manifest, sort_keys=False,
                          allow_unicode=True).encode("utf-8")


def _drum_hits(files):
    data = json.loads(files["drum_tab_drums.json"].decode("utf-8"))
    return data["hits"] if isinstance(data, dict) else data


def _move(obj, fn, scale):
    """Move every time field in a nested arrangement; sustains follow the slope."""
    if isinstance(obj, dict):
        for key, value in list(obj.items()):
            if key == "bnv":        # bend points count from their own note
                continue
            if key in _TIME_KEYS and isinstance(value, (int, float)):
                obj[key] = round(fn(value), 3)
            elif key == "sus" and isinstance(value, (int, float)):
                obj[key] = round(value * scale, 3)
            else:
                _move(value, fn, scale)
    elif isinstance(obj, list):
        for value in obj:
            _move(value, fn, scale)


def _onsets(arrangement):
    times = {round(float(n["t"]), 3) for n in arrangement.get("notes") or []}
    times |= {round(float(c["t"]), 3) for c in arrangement.get("chords") or []}
    return sorted(times)


def _match_share(cp_times, rs_times_in_cp, tolerance=0.04):
    import numpy as np

    if not cp_times or not len(rs_times_in_cp):
        return 0.0
    rs = np.asarray(sorted(rs_times_in_cp))
    hit = 0
    for t in cp_times:
        i = int(np.searchsorted(rs, t))
        near = min(abs(rs[j] - t) for j in (i - 1, i) if 0 <= j < len(rs))
        hit += near <= tolerance
    return hit / len(cp_times)


def _extras(cp_files, files, manifest, fn):
    """Copy Clone Hero extras into a file set, moved by fn."""
    cp_manifest = _manifest(cp_files)
    added = []
    for key, name in (("x_clonehero_markers", "clonehero_markers.json"),
                      ("x_clonehero_harmony", "clonehero_harmony.json")):
        if name not in cp_files:
            continue
        data = json.loads(cp_files[name].decode("utf-8"))
        if key == "x_clonehero_markers":
            for kinds in data.get("instruments", {}).values():
                for spans in kinds.values():
                    for span in spans:
                        span["start"] = round(fn(span["start"]), 3)
                        span["end"] = round(fn(span["end"]), 3)
        else:
            for notes in data.get("parts", {}).values():
                for note in notes:
                    note["t"] = round(fn(note["t"]), 3)
        files[name] = json.dumps(data, separators=(",", ":")).encode("utf-8")
        manifest[key] = name
        added.append(name)
    if cp_manifest.get("x_clonehero_ini"):
        manifest["x_clonehero_ini"] = cp_manifest["x_clonehero_ini"]
        added.append("song.ini details")
    return added
