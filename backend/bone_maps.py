"""Bone-name maps: source rig conventions -> VRM 1.0 humanoid bone names.

Three rig families are auto-detected:

- **Mixamo** (`mixamorig:*`, also `mixamorig1:` etc.) — Adobe Mixamo rigs and
  anything exported through Mixamo-compatible tools. Bind pose is a T-pose.
- **Unreal Engine / MetaHuman** (`pelvis`, `spine_01..05`, `upperarm_l`, ...)
  — the UE4/UE5 standard skeleton and MetaHuman body rigs (whose many
  twist/corrective helper bones are simply ignored). Bind pose is an A-pose,
  which the retargeter corrects to T-pose.
- **VRM / Unity humanoid** (`Hips`, `Chest`, `LeftUpperArm`, ...) — VRoid,
  Blender VRM add-on and VRChat avatar-base exports that name bones with the
  VRM humanoid names directly. Blender helper chains (`*_end`, `.001`, hair /
  skirt / ribbon physics bones) are unmapped and folded by the retargeter.

Detection is name-based and case-insensitive. Unmapped bones are folded into
their nearest mapped ancestor by the retargeter, so extra helper joints never
break the conversion.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Mixamo -> VRM (prefix-stripped, lowercase). The `mixamorig` prefix (with any
# digit suffix and `:` or `_` separator) is removed before lookup.
# ---------------------------------------------------------------------------
MIXAMO_TO_VRM = {
    "hips": "hips",
    "spine": "spine",
    "spine1": "chest",
    "spine2": "upperChest",
    "neck": "neck",
    "head": "head",
    "leftshoulder": "leftShoulder",
    "leftarm": "leftUpperArm",
    "leftforearm": "leftLowerArm",
    "lefthand": "leftHand",
    "lefthandthumb1": "leftThumbMetacarpal",
    "lefthandthumb2": "leftThumbProximal",
    "lefthandthumb3": "leftThumbDistal",
    "lefthandindex1": "leftIndexProximal",
    "lefthandindex2": "leftIndexIntermediate",
    "lefthandindex3": "leftIndexDistal",
    "lefthandmiddle1": "leftMiddleProximal",
    "lefthandmiddle2": "leftMiddleIntermediate",
    "lefthandmiddle3": "leftMiddleDistal",
    "lefthandring1": "leftRingProximal",
    "lefthandring2": "leftRingIntermediate",
    "lefthandring3": "leftRingDistal",
    "lefthandpinky1": "leftLittleProximal",
    "lefthandpinky2": "leftLittleIntermediate",
    "lefthandpinky3": "leftLittleDistal",
    "rightshoulder": "rightShoulder",
    "rightarm": "rightUpperArm",
    "rightforearm": "rightLowerArm",
    "righthand": "rightHand",
    "righthandthumb1": "rightThumbMetacarpal",
    "righthandthumb2": "rightThumbProximal",
    "righthandthumb3": "rightThumbDistal",
    "righthandindex1": "rightIndexProximal",
    "righthandindex2": "rightIndexIntermediate",
    "righthandindex3": "rightIndexDistal",
    "righthandmiddle1": "rightMiddleProximal",
    "righthandmiddle2": "rightMiddleIntermediate",
    "righthandmiddle3": "rightMiddleDistal",
    "righthandring1": "rightRingProximal",
    "righthandring2": "rightRingIntermediate",
    "righthandring3": "rightRingDistal",
    "righthandpinky1": "rightLittleProximal",
    "righthandpinky2": "rightLittleIntermediate",
    "righthandpinky3": "rightLittleDistal",
    "leftupleg": "leftUpperLeg",
    "leftleg": "leftLowerLeg",
    "leftfoot": "leftFoot",
    "lefttoebase": "leftToes",
    "rightupleg": "rightUpperLeg",
    "rightleg": "rightLowerLeg",
    "rightfoot": "rightFoot",
    "righttoebase": "rightToes",
}

# ---------------------------------------------------------------------------
# Unreal Engine / MetaHuman -> VRM (lowercase). UE5 spines: spine_01..05 —
# 02 and 04 are intentionally unmapped (folded); UE4 rigs only have 01..03,
# for which we remap chest/upperChest dynamically in detect_rig().
# Twist / corrective / ik bones are absent from the map -> ignored.
# ---------------------------------------------------------------------------
UE_TO_VRM = {
    "pelvis": "hips",
    "spine_01": "spine",
    "spine_03": "chest",
    "spine_05": "upperChest",
    "neck_01": "neck",
    "head": "head",
    "clavicle_l": "leftShoulder",
    "upperarm_l": "leftUpperArm",
    "lowerarm_l": "leftLowerArm",
    "hand_l": "leftHand",
    "thumb_01_l": "leftThumbMetacarpal",
    "thumb_02_l": "leftThumbProximal",
    "thumb_03_l": "leftThumbDistal",
    "index_01_l": "leftIndexProximal",
    "index_02_l": "leftIndexIntermediate",
    "index_03_l": "leftIndexDistal",
    "middle_01_l": "leftMiddleProximal",
    "middle_02_l": "leftMiddleIntermediate",
    "middle_03_l": "leftMiddleDistal",
    "ring_01_l": "leftRingProximal",
    "ring_02_l": "leftRingIntermediate",
    "ring_03_l": "leftRingDistal",
    "pinky_01_l": "leftLittleProximal",
    "pinky_02_l": "leftLittleIntermediate",
    "pinky_03_l": "leftLittleDistal",
    "clavicle_r": "rightShoulder",
    "upperarm_r": "rightUpperArm",
    "lowerarm_r": "rightLowerArm",
    "hand_r": "rightHand",
    "thumb_01_r": "rightThumbMetacarpal",
    "thumb_02_r": "rightThumbProximal",
    "thumb_03_r": "rightThumbDistal",
    "index_01_r": "rightIndexProximal",
    "index_02_r": "rightIndexIntermediate",
    "index_03_r": "rightIndexDistal",
    "middle_01_r": "rightMiddleProximal",
    "middle_02_r": "rightMiddleIntermediate",
    "middle_03_r": "rightMiddleDistal",
    "ring_01_r": "rightRingProximal",
    "ring_02_r": "rightRingIntermediate",
    "ring_03_r": "rightRingDistal",
    "pinky_01_r": "rightLittleProximal",
    "pinky_02_r": "rightLittleIntermediate",
    "pinky_03_r": "rightLittleDistal",
    "thigh_l": "leftUpperLeg",
    "calf_l": "leftLowerLeg",
    "foot_l": "leftFoot",
    "ball_l": "leftToes",
    "thigh_r": "rightUpperLeg",
    "calf_r": "rightLowerLeg",
    "foot_r": "rightFoot",
    "ball_r": "rightToes",
}

# ---------------------------------------------------------------------------
# VRM / Unity humanoid -> VRM. VRoid, Blender VRM add-on and VRChat
# avatar-base exports name their bones with the VRM humanoid names, either
# side-prefixed (LeftUpperArm, LeftIndexProximal) or side-suffixed with
# assorted separators (UpperArm_L, Upper_arm.L, Thumb Proximal.L, Toe.R).
# Keys here are the _norm_vrm() form: lowercase, trailing L/R moved to a
# left/right prefix, spaces/dots/underscores dropped — which collapses both
# styles onto one map. Thumbs are intentionally absent: VRM 0.x rigs name
# them Proximal/Intermediate/Distal where VRM 1.0 uses
# Metacarpal/Proximal/Distal — detect_rig() resolves which convention the
# file uses and adds the right entries.
# ---------------------------------------------------------------------------
VRM_HUMANOID_TO_VRM = {
    "hips": "hips",
    "spine": "spine",
    "chest": "chest",
    "upperchest": "upperChest",
    "neck": "neck",
    "head": "head",
    # leftEye/rightEye are intentionally absent: the VRMA spec forbids
    # animation data on the eye humanoid bones (gaze uses the lookAt
    # extension instead), so they are left unmapped and folded into head.
    "jaw": "jaw",
    "leftshoulder": "leftShoulder",
    "leftupperarm": "leftUpperArm",
    "leftlowerarm": "leftLowerArm",
    "lefthand": "leftHand",
    "leftindexproximal": "leftIndexProximal",
    "leftindexintermediate": "leftIndexIntermediate",
    "leftindexdistal": "leftIndexDistal",
    "leftmiddleproximal": "leftMiddleProximal",
    "leftmiddleintermediate": "leftMiddleIntermediate",
    "leftmiddledistal": "leftMiddleDistal",
    "leftringproximal": "leftRingProximal",
    "leftringintermediate": "leftRingIntermediate",
    "leftringdistal": "leftRingDistal",
    "leftlittleproximal": "leftLittleProximal",
    "leftlittleintermediate": "leftLittleIntermediate",
    "leftlittledistal": "leftLittleDistal",
    "rightshoulder": "rightShoulder",
    "rightupperarm": "rightUpperArm",
    "rightlowerarm": "rightLowerArm",
    "righthand": "rightHand",
    "rightindexproximal": "rightIndexProximal",
    "rightindexintermediate": "rightIndexIntermediate",
    "rightindexdistal": "rightIndexDistal",
    "rightmiddleproximal": "rightMiddleProximal",
    "rightmiddleintermediate": "rightMiddleIntermediate",
    "rightmiddledistal": "rightMiddleDistal",
    "rightringproximal": "rightRingProximal",
    "rightringintermediate": "rightRingIntermediate",
    "rightringdistal": "rightRingDistal",
    "rightlittleproximal": "rightLittleProximal",
    "rightlittleintermediate": "rightLittleIntermediate",
    "rightlittledistal": "rightLittleDistal",
    "leftupperleg": "leftUpperLeg",
    "leftlowerleg": "leftLowerLeg",
    "leftfoot": "leftFoot",
    "lefttoebase": "leftToes",
    "lefttoes": "leftToes",
    "lefttoe": "leftToes",
    "rightupperleg": "rightUpperLeg",
    "rightlowerleg": "rightLowerLeg",
    "rightfoot": "rightFoot",
    "righttoebase": "rightToes",
    "righttoes": "rightToes",
    "righttoe": "rightToes",
}

# VRM humanoid bones that MUST be present for a valid VRMA
VRM_REQUIRED = [
    "hips", "spine", "head",
    "leftUpperArm", "leftLowerArm", "leftHand",
    "rightUpperArm", "rightLowerArm", "rightHand",
    "leftUpperLeg", "leftLowerLeg", "leftFoot",
    "rightUpperLeg", "rightLowerLeg", "rightFoot",
]

import re

_MIXAMO_PREFIX = re.compile(r"^mixamorig\d*[:_]", re.IGNORECASE)

_VRM_SIDE_SUFFIX = re.compile(r"[\s._-](l|r|left|right)$")


def _norm_mixamo(name: str) -> str:
    return _MIXAMO_PREFIX.sub("", name).lower()


def _norm_vrm(name: str) -> str:
    """Normalise a VRM-humanoid-style bone name to its lookup key.

    'LeftUpperArm' -> 'leftupperarm', 'Upper_arm.L' -> 'leftupperarm',
    'Thumb Proximal.R' -> 'rightthumbproximal', 'Hips' -> 'hips',
    'character1:Hips' -> 'hips' (FBX namespace prefixes are dropped).
    """
    n = re.sub(r"^[^:]*:", "", name.lower())
    side = ""
    m = _VRM_SIDE_SUFFIX.search(n)
    if m:
        side = "left" if m.group(1) in ("l", "left") else "right"
        n = n[: m.start()]
    return side + re.sub(r"[\s._-]", "", n)


def detect_rig(bone_names: list[str]) -> tuple[str, dict[str, str]]:
    """Detect the rig family and return (rig_label, {node_name: vrm_name}).

    Raises ValueError with a helpful message when no convention matches or
    required bones are missing.
    """
    lower = {n.lower(): n for n in bone_names}

    # --- Mixamo ---
    if any(_MIXAMO_PREFIX.match(n) for n in bone_names):
        mapping = {}
        for n in bone_names:
            vrm = MIXAMO_TO_VRM.get(_norm_mixamo(n))
            if vrm and vrm not in mapping.values():
                mapping[n] = vrm
        _check_required(mapping, "Mixamo")
        return "mixamo", mapping

    # --- Unreal / MetaHuman ---
    if "pelvis" in lower and ("spine_01" in lower or "spine_02" in lower):
        ue_map = dict(UE_TO_VRM)
        if "spine_05" not in lower:  # UE4-style 3-spine rig
            ue_map.pop("spine_03", None)
            ue_map.pop("spine_05", None)
            ue_map["spine_02"] = "chest"
            ue_map["spine_03"] = "upperChest"
        mapping = {}
        for n in bone_names:
            vrm = ue_map.get(n.lower())
            if vrm and vrm not in mapping.values():
                mapping[n] = vrm
        _check_required(mapping, "Unreal/MetaHuman")
        return "unreal", mapping

    # --- VRM / Unity humanoid names (VRoid, Blender VRM add-on, ...) ---
    keys = {_norm_vrm(n) for n in bone_names}
    if "hips" in keys and "leftupperarm" in keys and "leftupperleg" in keys:
        vrm_names = dict(VRM_HUMANOID_TO_VRM)
        if "leftthumbmetacarpal" in keys:  # VRM 1.0 thumb naming
            for side in ("left", "right"):
                vrm_names[f"{side}thumbmetacarpal"] = f"{side}ThumbMetacarpal"
                vrm_names[f"{side}thumbproximal"] = f"{side}ThumbProximal"
                vrm_names[f"{side}thumbdistal"] = f"{side}ThumbDistal"
        else:  # VRM 0.x thumb naming, shifted one segment towards the wrist
            for side in ("left", "right"):
                vrm_names[f"{side}thumbproximal"] = f"{side}ThumbMetacarpal"
                vrm_names[f"{side}thumbintermediate"] = f"{side}ThumbProximal"
                vrm_names[f"{side}thumbdistal"] = f"{side}ThumbDistal"
        mapping = {}
        for n in bone_names:
            vrm = vrm_names.get(_norm_vrm(n))
            if vrm and vrm not in mapping.values():
                mapping[n] = vrm
        _check_required(mapping, "VRM/Unity humanoid")
        return "vrm", mapping

    # --- plain Mixamo-style names without prefix (e.g. Kimodo-style exports) ---
    unprefixed = {}
    for n in bone_names:
        vrm = MIXAMO_TO_VRM.get(n.lower())
        if vrm and vrm not in unprefixed.values():
            unprefixed[n] = vrm
    if len(unprefixed) >= len(VRM_REQUIRED):
        _check_required(unprefixed, "generic (Mixamo-style names)")
        return "generic", unprefixed

    raise ValueError(
        "Could not recognise this rig's bone naming. Supported: Mixamo "
        "(mixamorig:*), Unreal/MetaHuman (pelvis, spine_01, upperarm_l, ...), "
        "VRM/Unity humanoid (Hips, Chest, LeftUpperArm, ...), "
        "or plain Mixamo-style names. First bones found: "
        + ", ".join(bone_names[:15])
    )


def _check_required(mapping: dict[str, str], label: str) -> None:
    missing = [b for b in VRM_REQUIRED if b not in mapping.values()]
    if missing:
        raise ValueError(
            f"Rig detected as {label} but required humanoid bones are "
            f"missing: {', '.join(missing)}"
        )
