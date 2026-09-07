"""Source blendshapes → VRM expression tracks.

READ THIS BEFORE ADDING A MAPPING. The two vocabularies are not the same
KIND of thing, and treating the translation as a rename produces a result
that looks plausible in the numbers and badly wrong on the face.

  * ARKit (and most face-capture rigs) name **muscles**. `mouthSmileLeft` is
    one corner of the mouth. `eyeSquintLeft` is one lower eyelid.
  * VRM presets name **whole-face poses**. `happy` on a VRoid model squints
    the eyes into a smile curve AND changes the mouth AND moves the brows,
    all at once. `surprised` opens the eyes and the mouth together.

So `mouthSmileLeft -> happy` is a category error. A resting face has one
mouth corner faintly raised a good fraction of the time, which is entirely
unremarkable; routed into `happy` that becomes the whole expression held at
~0.14 for 44% of the clip, and the character sits there with its eyes
squeezed shut and its mouth locked in a shape nothing else can move. This
was measured on a real 42-second authored idle, not imagined.

The rule that follows: **map a source shape only when the VRM target means
the same thing.** Blinks and mouth openness qualify. Emotions do not — leave
those to whatever drives the character at runtime, which knows what the
character actually means. Brows have no VRM channel at all and are dropped.

`sanity_check` below flags the failure mode automatically, so a future
mapping that reintroduces it is caught at conversion time rather than by
someone noticing the avatar looks asleep.
"""

from __future__ import annotations

import numpy as np

# Source shape (lowercased, any namespace/prefix stripped) → VRM preset.
ARKIT_TO_VRM = {
    # Exact semantic matches only.
    "eyeblinkleft": "blink",
    "eyeblinkright": "blink",
    "jawopen": "aa",
    "mouthfunnel": "ou",
    "mouthpucker": "ou",
    "mouthstretchleft": "ih",
    "mouthstretchright": "ih",
}

# Deliberately absent, with the reason, so nobody "fixes" the omission:
#   mouthSmile*   -> happy      whole-face preset, see the module docstring
#   mouthFrown*   -> sad        ditto
#   browDown*     -> angry      ditto, and VRM has no brow channel
#   eyeWide*      -> surprised  ditto
#   eyeSquint*    -> relaxed    ditto
#   eyeLook*      -> lookUp/... gaze is owned by the runtime look-at; a baked
#                               gaze fights it and the eyes end up between
#                               the two

# Capture rigs run hot next to VRM's authored shapes, and the visemes below
# each receive two source curves folded together.
GAIN = {"blink": 1.0, "aa": 0.9, "ou": 0.7, "ih": 0.7}

# Both eyelids fold onto the single `blink` preset. blinkLeft/blinkRight are
# OPTIONAL in VRM and plenty of models — VRoid exports included — expose only
# `blink`; a track bound to a preset the model lacks animates nothing at all,
# silently, which is one way an imported blink goes missing. Split them back
# out only for a rig that genuinely winks (see `blink_is_symmetric`).
BLINK_SPLIT_THRESHOLD = 0.15

# Event-vs-tone thresholds (see build()).
EVENT_LEVEL = 0.05          # "this channel is doing something" level
EVENT_MIN_PEAK = 0.06       # below this it can never be seen at all
EVENT_SUSTAINED_FRAC = 0.30 # on for more than this fraction of the clip...
EVENT_TONE_PEAK = 0.35      # ...and never stronger than this = tone, not event


def normalise(name: str) -> str:
    """'Char_FaCe_Blendshapes.eyeBlinkLeft' -> 'eyeblinkleft'."""
    return name.rsplit(".", 1)[-1].strip().lower()


def blink_is_symmetric(curves: dict[str, np.ndarray]) -> bool:
    """True when the two eyelids track each other closely enough to merge."""
    left = right = None
    for raw, v in curves.items():
        n = normalise(raw)
        if n == "eyeblinkleft":
            left = np.asarray(v, dtype=np.float64)
        elif n == "eyeblinkright":
            right = np.asarray(v, dtype=np.float64)
    if left is None or right is None or len(left) != len(right):
        return True
    scale = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-9)
    return float(np.max(np.abs(left - right))) / scale < BLINK_SPLIT_THRESHOLD


def build(curves: dict[str, np.ndarray], src_times, dst_times,
          value_scale: float = 100.0) -> tuple[dict[str, np.ndarray], list[str]]:
    """Map source blendshape curves onto VRM expression tracks.

    `curves` is {source shape name: (S,) weights}, `value_scale` the source's
    full-on value (100 for ARKit/Unity, 1.0 for a 0..1 rig). Returns the
    tracks resampled onto `dst_times`, plus any warnings.
    """
    src_times = np.asarray(src_times, dtype=np.float64)
    dst_times = np.asarray(dst_times, dtype=np.float64)
    out: dict[str, np.ndarray] = {}
    unmapped: set[str] = set()
    for raw, values in curves.items():
        vrm = ARKIT_TO_VRM.get(normalise(raw))
        if vrm is None:
            unmapped.add(normalise(raw))
            continue
        w = np.interp(dst_times, src_times, np.asarray(values, dtype=np.float64))
        w = np.clip(w / value_scale, 0.0, 1.0) * GAIN.get(vrm, 1.0)
        out[vrm] = np.maximum(out[vrm], w) if vrm in out else w

    # An expression track should be an EVENT. Capture rigs carry constant
    # low-level muscle tone on most shapes — a face at rest has its mouth
    # corners and jaw a couple of percent active essentially all the time —
    # and importing that lays a permanent floor under the channel: invisible
    # in itself, but it pins the mouth in a fixed blended shape and stops
    # anything downstream moving it.
    #
    # Measured on three authored idles: eyeBlink peaks at 92/100 and is
    # active 9-11% of the time (an event), while jawOpen, mouthFunnel,
    # mouthPucker and mouthStretch peak at 1-22% and are active 27-99% of
    # the time (tone). The rule below separates the two by SHAPE rather than
    # by naming shapes to distrust, so a talking clip — where jawOpen really
    # does peak near full — keeps its visemes.
    kept, dropped = {}, []
    for k, v in out.items():
        peak = float(v.max())
        frac = float((v > EVENT_LEVEL).mean())
        if peak < EVENT_MIN_PEAK:
            dropped.append(f"{k} (never exceeds {peak:.2f})")
        elif frac > EVENT_SUSTAINED_FRAC and peak < EVENT_TONE_PEAK:
            dropped.append(f"{k} (weak but on {frac * 100:.0f}% of the time "
                           "— resting muscle tone, not an expression)")
        else:
            kept[k] = v
    out = kept

    warnings = []
    if dropped:
        warnings.append("dropped non-event tracks: " + ", ".join(dropped))
    if unmapped:
        warnings.append(
            f"{len(unmapped)} source blendshapes had no VRM equivalent and "
            "were dropped (brows and per-muscle emotion shapes have no "
            "faithful preset — see backend/expressions.py)"
        )
    warnings.extend(sanity_check(out))
    return out, warnings


def sanity_check(expressions: dict[str, np.ndarray],
                 sustained_frac: float = 0.30,
                 level: float = 0.05) -> list[str]:
    """Flag expression tracks that are held on for much of the clip.

    A viseme or a blink is an EVENT — a few percent of the running time. A
    channel sitting above `level` for a third of the clip is the signature of
    a per-muscle curve wired to a whole-face preset, which pins the face into
    a permanent expression. Catching it here beats discovering it by noticing
    the character looks asleep.
    """
    out = []
    for name, w in expressions.items():
        w = np.asarray(w)
        if not len(w):
            continue
        frac = float((w > level).mean())
        if frac > sustained_frac:
            out.append(
                f"expression '{name}' sits above {level} for {frac * 100:.0f}% "
                "of the clip — expressions should be events, not held poses; "
                "check it is not a per-muscle curve mapped to a whole-face preset"
            )
    return out
