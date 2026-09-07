"""Post-hoc checks on a produced .vrma.

Every check here exists because the corresponding mistake actually shipped
and was found by looking at a character rather than at the file. They are
cheap, they need nothing but the output bytes, and they turn a class of
silent wrongness into a line of text at conversion time.

Usage:  warnings = validate(open("clip.vrma", "rb").read())
"""

from __future__ import annotations

import json
import struct

import numpy as np

# VRM 1.0 humanoid. The first three are required by the spec; the rest are
# optional but their ABSENCE from a full-body clip usually means a bone-map
# miss rather than a deliberate omission.
REQUIRED_BONES = ("hips", "spine", "head")
# VRM 0.x thumb naming. A 1.0 loader drops these silently, so a clip written
# with them loses its thumbs with no error anywhere.
LEGACY_THUMB = ("leftThumbIntermediate", "rightThumbIntermediate")


def _accessor(gltf, blob, index):
    """Read one float accessor, or None if the file cannot back it.

    Returns None rather than raising: a validator that throws on a malformed
    file is worse than no validator, because the caller is usually a server
    endpoint or a batch job that then fails instead of reporting.
    """
    try:
        a = gltf["accessors"][index]
        bv = gltf["bufferViews"][a["bufferView"]]
        n = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[a["type"]]
        off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
        if off + a["count"] * n * 4 > len(blob):
            return None
        return np.frombuffer(blob, "<f4", a["count"] * n, off).reshape(a["count"], n)
    except (KeyError, IndexError, ValueError, TypeError):
        return None


def validate(data: bytes) -> list[str]:
    w: list[str] = []

    # ── container ────────────────────────────────────────────────────
    if data[:4] != b"glTF":
        return ["not a GLB: missing glTF magic"]
    total = struct.unpack_from("<I", data, 8)[0]
    if total != len(data):
        w.append(f"GLB header length {total} != actual {len(data)}")
    jlen = struct.unpack_from("<I", data, 12)[0]
    gltf = json.loads(data[20:20 + jlen])
    blen = struct.unpack_from("<I", data, 20 + jlen)[0]
    blob = data[20 + jlen + 8:20 + jlen + 8 + blen]
    declared = gltf.get("buffers", [{}])[0].get("byteLength")
    if declared is not None and declared > len(blob):
        w.append(f"buffer declares {declared} bytes, BIN chunk holds {len(blob)}")

    ext = gltf.get("extensions", {}).get("VRMC_vrm_animation")
    if ext is None:
        return w + ["missing VRMC_vrm_animation extension"]
    if "VRMC_vrm_animation" not in gltf.get("extensionsUsed", []):
        w.append("VRMC_vrm_animation not listed in extensionsUsed")

    # ── humanoid ─────────────────────────────────────────────────────
    bones = ext.get("humanoid", {}).get("humanBones", {})
    missing = [b for b in REQUIRED_BONES if b not in bones]
    if missing:
        w.append(f"required humanoid bones missing: {missing}")
    legacy = [b for b in LEGACY_THUMB if b in bones]
    if legacy:
        w.append(
            f"VRM 0.x thumb names {legacy} — VRMA is a 1.0 format and a 1.0 "
            "loader drops these silently; use ThumbMetacarpal/Proximal/Distal"
        )

    # ── animation data ───────────────────────────────────────────────
    anims = gltf.get("animations") or []
    if not anims:
        return w + ["no animation in the file"]
    anim = anims[0]
    n_nonfinite = 0
    unreadable = 0
    for s in anim["samplers"]:
        arr = _accessor(gltf, blob, s["output"])
        if arr is None:
            unreadable += 1
            continue
        n_nonfinite += int((~np.isfinite(arr)).sum())
    if unreadable:
        w.append(f"{unreadable} sampler(s) point past the end of the buffer "
                 "— the file is truncated or the buffer views are wrong")
    if n_nonfinite:
        w.append(f"{n_nonfinite} non-finite values in animation samplers")

    t_arr = _accessor(gltf, blob, anim["samplers"][0]["input"])
    if t_arr is None:
        return w + ["time accessor unreadable; skipping the remaining checks"]
    times = t_arr[:, 0]
    if len(times) > 1 and not np.all(np.diff(times) > 0):
        w.append("time accessor is not strictly increasing")

    # Rotations must be unit quaternions — a retarget that loses
    # normalisation shows up as a subtly shrinking or skewed character.
    for c in anim["channels"]:
        if c["target"]["path"] != "rotation":
            continue
        q = _accessor(gltf, blob, anim["samplers"][c["sampler"]]["output"])
        if q is None:
            continue
        norm = np.linalg.norm(q, axis=1)
        if np.abs(norm - 1.0).max() > 1e-3:
            w.append(
                f"node {c['target']['node']} rotation is not unit-length "
                f"(max |q| error {np.abs(norm - 1.0).max():.4f})"
            )
            break

    # ── expressions ──────────────────────────────────────────────────
    presets = ext.get("expressions", {}).get("preset", {})
    if presets:
        by_node = {c["target"]["node"]: anim["samplers"][c["sampler"]]
                   for c in anim["channels"] if c["target"]["path"] == "translation"}
        from .expressions import sanity_check
        tracks = {}
        for name, e in presets.items():
            s = by_node.get(e["node"])
            if s is None:
                w.append(f"expression '{name}' has no translation channel")
                continue
            arr = _accessor(gltf, blob, s["output"])
            if arr is not None:
                tracks[name] = arr[:, 0]
        for name, v in tracks.items():
            if v.max() > 1.0 + 1e-4 or v.min() < -1e-4:
                w.append(f"expression '{name}' outside 0..1 "
                         f"({v.min():.2f}..{v.max():.2f})")
        w.extend(sanity_check(tracks))
        if "blink" in tracks:
            w.extend(_check_blink(tracks["blink"], times))
    return w


def _check_blink(blink: np.ndarray, times: np.ndarray) -> list[str]:
    """Blink closures should be brief. Long flat ones mean the source curve
    was step-held rather than interpolated (a sparse curve read as a
    staircase), or two blink sources were combined."""
    out = []
    dt = float(np.median(np.diff(times))) if len(times) > 1 else 1 / 30
    shut = blink > 0.5
    runs, n = [], 0
    for v in shut:
        if v:
            n += 1
        elif n:
            runs.append(n * dt)
            n = 0
    if n:
        runs.append(n * dt)
    if not runs:
        return ["blink track never closes past 0.5 — is it scaled correctly?"]
    dur = float(np.median(runs))
    rate = len(runs) / max(times[-1] - times[0], 1e-6) * 60
    if dur > 0.6:
        out.append(f"median blink closure {dur:.2f}s is long for a blink "
                   "(0.1-0.4s typical) — check the source curve is being "
                   "interpolated and not step-held")
    if rate > 40:
        out.append(f"blink rate {rate:.0f}/min is implausibly high "
                   "(humans ~15-20) — two blink sources combined?")
    return out
