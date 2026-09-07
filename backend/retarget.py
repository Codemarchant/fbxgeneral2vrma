"""Retarget a SourceRig onto a canonical VRM humanoid skeleton.

The output skeleton is written into the VRMA with **identity rest rotations**
(translation-only nodes, as VRoid Studio emits). For a source whose bind pose
is already a T-pose (Mixamo) this is a plain rest-relative transfer. For
A-pose rigs (Unreal/MetaHuman) a per-bone calibration rotation straightens
the rest pose into a T-pose first.

Math (world space, column-vector convention):

    Source FK:  p_child(t) - p_j(t) = W_j(t) . R_j^-1 . (p_child - p_j)
       where R_j / p_j are bind world rotation / position, W_j(t) animated.

    Calibration: G_j = minimal rotation taking the bind direction of bone j's
       primary chain segment to its canonical T-pose direction (+Y spine,
       +X left arm, -X right arm); bones without a target inherit G_parent.

    Target rest offsets:   o_c = G_j . (p_c - p_j)
    Target world rotation: What_j(t) = W_j(t) . R_j^-1 . G_j^-1
    -> target bone vectors equal source bone vectors at every frame, and the
       written rest pose is a T-pose (What = I exactly when the source pose
       equals its calibrated bind pose raised to T).

    glTF local channels: q_j(t) = What_parent(t)^T . What_j(t)   (hips: What).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .fbx_reader import SourceRig

# canonical T-pose direction of the segment leaving each bone, keyed by the
# bone's VRM name -> (primary child VRM name, direction). Bones not listed
# inherit their parent's calibration (fingers, toes, head, eyes...).
_CANONICAL = {
    "hips": ("spine", (0, 1, 0)),
    "spine": ("chest", (0, 1, 0)),
    "chest": ("upperChest", (0, 1, 0)),
    "upperChest": ("neck", (0, 1, 0)),
    "neck": ("head", (0, 1, 0)),
    "leftShoulder": ("leftUpperArm", (1, 0, 0)),
    "leftUpperArm": ("leftLowerArm", (1, 0, 0)),
    "leftLowerArm": ("leftHand", (1, 0, 0)),
    "leftHand": ("leftMiddleProximal", (1, 0, 0)),
    "rightShoulder": ("rightUpperArm", (-1, 0, 0)),
    "rightUpperArm": ("rightLowerArm", (-1, 0, 0)),
    "rightLowerArm": ("rightHand", (-1, 0, 0)),
    "rightHand": ("rightMiddleProximal", (-1, 0, 0)),
    "leftUpperLeg": ("leftLowerLeg", (0, -1, 0)),
    "leftLowerLeg": ("leftFoot", (0, -1, 0)),
    "rightUpperLeg": ("rightLowerLeg", (0, -1, 0)),
    "rightLowerLeg": ("rightFoot", (0, -1, 0)),
}


@dataclass
class RetargetedBone:
    vrm_name: str
    parent: int  # index into RetargetResult.bones, -1 for hips
    rest_translation: np.ndarray  # (3,) meters


@dataclass
class RetargetResult:
    bones: list[RetargetedBone]
    local_rotations: np.ndarray  # (T, B, 3, 3)
    hips_positions: np.ndarray  # (T, 3) meters
    times: np.ndarray  # (T,) seconds
    fps: float
    rig_label: str
    warnings: list[str]
    # Optional facial animation: {VRM expression preset name: (T,) weights
    # 0..1}. Empty for a bones-only conversion. See backend/expressions.py
    # for building this from a source rig's blendshape curves.
    expressions: dict[str, np.ndarray] = field(default_factory=dict)


def _minimal_arc(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Rotation matrix taking unit vector a to unit vector b (minimal arc)."""
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    s = float(np.linalg.norm(v))
    if s < 1e-8:
        if c > 0:
            return np.eye(3)
        # 180 degrees: pick any perpendicular axis
        axis = np.cross(a, [1.0, 0.0, 0.0])
        if np.linalg.norm(axis) < 1e-6:
            axis = np.cross(a, [0.0, 0.0, 1.0])
        axis /= np.linalg.norm(axis)
        return _axis_angle(axis, np.pi)
    axis = v / s
    return _axis_angle(axis, np.arctan2(s, c))


def _axis_angle(axis: np.ndarray, angle: float) -> np.ndarray:
    x, y, z = axis
    K = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + np.sin(angle) * K + (1 - np.cos(angle)) * (K @ K)


def retarget(
    rig: SourceRig, in_place: bool = False, ground: bool = True
) -> RetargetResult:
    warnings = list(rig.warnings)

    # ---- reduced humanoid skeleton: nearest mapped ancestor ----
    name_to_idx = {n: i for i, n in enumerate(rig.bone_names)}
    mapped_joints = {name_to_idx[n]: vrm for n, vrm in rig.vrm_map.items()}

    bones: list[RetargetedBone] = []
    joint_of_bone: list[int] = []  # source joint index per reduced bone
    bone_of_joint: dict[int, int] = {}
    for j in range(len(rig.bone_names)):
        vrm = mapped_joints.get(j)
        if vrm is None:
            continue
        p = rig.parents[j]
        while p >= 0 and p not in bone_of_joint:
            p = rig.parents[p]
        parent_bone = bone_of_joint.get(p, -1)
        bone_of_joint[j] = len(bones)
        joint_of_bone.append(j)
        bones.append(RetargetedBone(vrm_name=vrm, parent=parent_bone,
                                    rest_translation=np.zeros(3)))
    vrm_to_bone = {b.vrm_name: i for i, b in enumerate(bones)}

    # ---- calibration rotations G per reduced bone ----
    G = [None] * len(bones)
    max_correction_deg = 0.0
    for b, bone in enumerate(bones):
        inherited = G[bone.parent] if bone.parent >= 0 else np.eye(3)
        target = _CANONICAL.get(bone.vrm_name)
        G[b] = inherited
        if target is None:
            continue
        child_vrm, canon = target
        cb = vrm_to_bone.get(child_vrm)
        if cb is None:
            continue
        d = (
            rig.rest_positions[joint_of_bone[cb]]
            - rig.rest_positions[joint_of_bone[b]]
        )
        if np.linalg.norm(d) < 1e-9:
            continue
        G[b] = _minimal_arc(d, np.asarray(canon, dtype=np.float64))
        ang = np.degrees(
            np.arccos(np.clip((np.trace(G[b]) - 1) / 2, -1.0, 1.0))
        )
        max_correction_deg = max(max_correction_deg, float(ang))

    if max_correction_deg > 15.0:
        warnings.append(
            f"Rest pose was not a T-pose (largest correction "
            f"{max_correction_deg:.0f}\N{DEGREE SIGN}); A-pose calibration applied"
        )

    # ---- rest offsets ----
    for b, bone in enumerate(bones):
        j = joint_of_bone[b]
        if bone.parent < 0:
            bone.rest_translation = rig.rest_positions[j].copy()
        else:
            pj = joint_of_bone[bone.parent]
            bone.rest_translation = G[bone.parent] @ (
                rig.rest_positions[j] - rig.rest_positions[pj]
            )

    # ---- per-frame target world rotations: What = W . R^-1 . G^-1 ----
    T = rig.anim_rotations.shape[0]
    B = len(bones)
    what = np.empty((T, B, 3, 3))
    for b in range(B):
        j = joint_of_bone[b]
        # R^-1 . G^-1 = (G . R)^-1 = (G . R)^T for rotation matrices
        post = (G[b] @ rig.rest_rotations[j]).T
        what[:, b] = np.einsum("tmn,no->tmo", rig.anim_rotations[:, j], post)

    # ---- world -> reduced-hierarchy local ----
    local = np.empty_like(what)
    for b, bone in enumerate(bones):
        if bone.parent < 0:
            local[:, b] = what[:, b]
        else:
            local[:, b] = np.einsum(
                "tnm,tno->tmo", what[:, bone.parent], what[:, b]
            )

    # ---- hips translation ----
    hips_bone = vrm_to_bone["hips"]
    hips_pos = rig.anim_positions[:, joint_of_bone[hips_bone], :].copy()
    if ground:
        # UE interaction/prop clips are often authored offset from the world
        # origin (e.g. hips 0.4 m below the floor). Shift the clip so its
        # lowest body point over the whole take rests on the floor, and
        # centre its average position on the origin horizontally.
        body = rig.anim_positions[:, joint_of_bone, :]
        min_y = float(body[:, :, 1].min())
        offset = np.array(
            [float(hips_pos[:, 0].mean()), min_y, float(hips_pos[:, 2].mean())]
        )
        if np.linalg.norm(offset) > 0.02:
            hips_pos -= offset
            warnings.append(
                f"Clip was offset from the origin (x{offset[0]:+.2f} "
                f"y{offset[1]:+.2f} z{offset[2]:+.2f} m); grounded and centred"
            )
    if in_place:
        hips_pos[:, 0] = hips_pos[0, 0]
        hips_pos[:, 2] = hips_pos[0, 2]

    times = np.arange(T, dtype=np.float64) / rig.fps
    return RetargetResult(
        bones=bones,
        local_rotations=local,
        hips_positions=hips_pos,
        times=times,
        fps=rig.fps,
        rig_label=rig.rig_label,
        warnings=warnings,
    )
