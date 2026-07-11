"""FBX loading + sampling via the Autodesk FBX SDK (fbxsdkpy).

Produces a `SourceRig`: the skeleton hierarchy, its rest pose (world
rotations + positions in meters, Y-up), and the animation sampled as
per-frame world transforms for every mapped bone.

Rest-pose extraction: the scene is evaluated with an *empty* animation stack
active, which yields every node's default (reference/bind) TRS — this is the
bind T-pose for Mixamo rigs and the reference A-pose for UE rigs. If a rig
ships without sensible defaults, `rest_from_first_frame=True` falls back to
frame 0 of the animation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

from .bone_maps import detect_rig


class FbxSdkMissing(RuntimeError):
    pass


def _require_fbx():
    try:
        import fbx

        return fbx
    except ImportError as exc:  # pragma: no cover
        raise FbxSdkMissing(
            "This app requires the Autodesk FBX SDK Python bindings. "
            "Install with: pip install --extra-index-url "
            "https://gitlab.inria.fr/api/v4/projects/18692/packages/pypi/simple "
            "fbxsdkpy  (Python 3.10 or older required)"
        ) from exc


@dataclass
class SourceRig:
    rig_label: str  # "mixamo" | "unreal" | "vrm" | "generic"
    bone_names: list[str]  # all skeleton node names, hierarchy order
    parents: list[int]  # parent index per bone, -1 for roots
    vrm_map: dict[str, str]  # node name -> VRM humanoid bone name
    rest_positions: np.ndarray  # (J, 3) meters, world, rest pose
    rest_rotations: np.ndarray  # (J, 3, 3) world rotation matrices, rest pose
    anim_rotations: np.ndarray  # (T, J, 3, 3) world rotations per frame
    anim_positions: np.ndarray  # (T, J, 3) world positions per frame, meters
    fps: float
    duration: float
    warnings: list[str] = field(default_factory=list)


def _quat_to_mat(q) -> np.ndarray:
    """FbxQuaternion (x, y, z, w) -> 3x3 rotation matrix."""
    x, y, z, w = q[0], q[1], q[2], q[3]
    n = x * x + y * y + z * z + w * w
    if n < 1e-12:
        return np.eye(3)
    s = 2.0 / n
    return np.array(
        [
            [1 - s * (y * y + z * z), s * (x * y - w * z), s * (x * z + w * y)],
            [s * (x * y + w * z), 1 - s * (x * x + z * z), s * (y * z - w * x)],
            [s * (x * z - w * y), s * (y * z + w * x), 1 - s * (x * x + y * y)],
        ]
    )


def load_rig(path: str, rest_from_first_frame: bool = False) -> SourceRig:
    fbx = _require_fbx()
    warnings: list[str] = []

    manager = fbx.FbxManager.Create()
    try:
        ios = fbx.FbxIOSettings.Create(manager, fbx.IOSROOT)
        manager.SetIOSettings(ios)
        importer = fbx.FbxImporter.Create(manager, "")
        if not importer.Initialize(path, -1, manager.GetIOSettings()):
            raise ValueError(
                f"Not a readable FBX file: {importer.GetStatus().GetErrorString()}"
            )
        scene = fbx.FbxScene.Create(manager, "scene")
        importer.Import(scene)
        importer.Destroy()

        # Units are handled manually. Axis systems are NOT converted via
        # FbxAxisSystem.ConvertScene: it rotates default transforms but not
        # animation curves, and UE exports bake the Z-up -> Y-up conversion
        # into the (animated) root bone's curves while leaving default TRS in
        # Z-up — so rest and animation can disagree inside one file. Instead
        # we sample raw transforms and normalise rest and animation to Y-up
        # independently, using the spine direction (see _up_normalise below).
        unit_to_m = scene.GetGlobalSettings().GetSystemUnit().GetScaleFactor() / 100.0

        # ---- collect skeleton nodes (hierarchy order: parents first) ----
        names: list[str] = []
        parents: list[int] = []
        nodes: list = []

        def walk(node, parent_idx: int) -> None:
            attr = node.GetNodeAttribute()
            atype = attr.GetAttributeType() if attr else None
            is_bone = atype in (
                fbx.FbxNodeAttribute.EType.eSkeleton,
                fbx.FbxNodeAttribute.EType.eNull,
                None,
            )
            my_idx = parent_idx
            if is_bone and node is not scene.GetRootNode():
                my_idx = len(nodes)
                names.append(node.GetName())
                parents.append(parent_idx)
                nodes.append(node)
            for i in range(node.GetChildCount()):
                walk(node.GetChild(i), my_idx)

        walk(scene.GetRootNode(), -1)
        if not nodes:
            raise ValueError("No skeleton found in this FBX")

        rig_label, vrm_map = detect_rig(names)

        # ---- animation stack selection ----
        # Takes named like a static pose ("T-Pose", "Bind Pose", ...) are set
        # aside: they are a rest-pose donor, never the animation. Of the rest,
        # the longest one wins.
        crit = fbx.FbxCriteria.ObjectType(fbx.FbxAnimStack.ClassId)
        stacks = [
            scene.GetSrcObject(crit, i) for i in range(scene.GetSrcObjectCount(crit))
        ]
        if not stacks:
            raise ValueError("This FBX contains no animation")
        pose_words = ("tpose", "apose", "bindpose", "restpose", "pose")
        pose_stacks = [
            s for s in stacks
            if re.sub(r"[^a-z]", "", s.GetName().lower()) in pose_words
        ]
        pose_ids = {id(s) for s in pose_stacks}
        anim_stacks = [s for s in stacks if id(s) not in pose_ids] or stacks
        anim_stacks.sort(
            key=lambda s: s.GetLocalTimeSpan().GetDuration().GetSecondDouble(),
            reverse=True,
        )
        stack = anim_stacks[0]
        if len(anim_stacks) > 1:
            warnings.append(
                f"Multiple animation takes; using longest: '{stack.GetName()}'"
            )
        span = stack.GetLocalTimeSpan()
        t_start = span.GetStart().GetSecondDouble()
        duration = span.GetDuration().GetSecondDouble()
        if duration <= 0:
            raise ValueError("Animation take has zero duration")

        tmode = scene.GetGlobalSettings().GetTimeMode()
        fps = fbx.FbxTime.GetFrameRate(tmode)
        if not (1.0 <= fps <= 120.0):
            fps = 30.0
            warnings.append("Unusual scene frame rate; sampling at 30 fps")

        J = len(nodes)
        ftime = fbx.FbxTime()

        def sample_world(t_seconds: float):
            ftime.SetSecondDouble(t_seconds)
            rots = np.empty((J, 3, 3))
            poss = np.empty((J, 3))
            for j, node in enumerate(nodes):
                m = node.EvaluateGlobalTransform(ftime)
                rots[j] = _quat_to_mat(m.GetQ())
                t = m.GetT()
                poss[j] = (t[0], t[1], t[2])
            return rots, poss * unit_to_m

        # ---- rest pose ----
        # Preferred source: a dedicated pose take (VRoid / VRChat avatar-base
        # exports ship a short "T-Pose" take while their node defaults are a
        # meaningless crumpled pose). Otherwise evaluate with an empty
        # animation stack active, which yields the node-default (bind) TRS.
        if rest_from_first_frame:
            rest_rots, rest_pos = sample_world(t_start)
        elif pose_stacks:
            scene.SetCurrentAnimationStack(pose_stacks[0])
            pose_t0 = (
                pose_stacks[0].GetLocalTimeSpan().GetStart().GetSecondDouble()
            )
            rest_rots, rest_pos = sample_world(pose_t0)
            warnings.append(
                f"Rest pose taken from take '{pose_stacks[0].GetName()}'"
            )
        else:
            empty = fbx.FbxAnimStack.Create(scene, "__rest_probe__")
            scene.SetCurrentAnimationStack(empty)
            rest_rots, rest_pos = sample_world(0.0)

        # ---- sample the animation ----
        scene.SetCurrentAnimationStack(stack)
        T = max(2, int(round(duration * fps)) + 1)
        anim_rots = np.empty((T, J, 3, 3))
        anim_pos = np.empty((T, J, 3))
        for f in range(T):
            anim_rots[f], anim_pos[f] = sample_world(t_start + f / fps)

        # ---- canonical-frame normalisation (Y-up, character facing +Z) ----
        # Rest and animation are normalised into the SAME canonical frame:
        # up via a dominant-axis swap (posture-preserving) and facing via a
        # yaw-only rotation from the hip lateral axis. Reconciling both into
        # one frame is a correctness requirement — if the rest frame is yawed
        # against the animation frame, every rest-relative rotation delta in
        # the retarget comes out twisted.
        vrm_joint = {v: names.index(n) for n, v in vrm_map.items()}
        hips_j, head_j = vrm_joint["hips"], vrm_joint["head"]
        lleg_j, rleg_j = vrm_joint["leftUpperLeg"], vrm_joint["rightUpperLeg"]

        def up_axis(spine: np.ndarray) -> np.ndarray | None:
            """Correction premultiply matrix if the up axis isn't +Y."""
            spine = spine / (np.linalg.norm(spine) + 1e-12)
            if abs(spine[2]) > abs(spine[1]):  # Z-dominant
                s = 1.0 if spine[2] > 0 else -1.0
                # rotate about X: (+/-Z)-up -> +Y-up
                return np.array([[1, 0, 0], [0, 0, s], [0, -s, 0]], dtype=np.float64)
            return None

        def yaw_of(spine: np.ndarray, lateral: np.ndarray) -> float | None:
            """Yaw angle of the character's forward direction (+Z = 0)."""
            fwd = np.cross(lateral, spine)
            fwd[1] = 0.0  # horizontal projection
            n = np.linalg.norm(fwd)
            if n < 0.2:  # degenerate (e.g. lying flat) - leave facing alone
                return None
            fwd /= n
            return float(np.arctan2(fwd[0], fwd[2]))

        def ry(angle: float) -> np.ndarray:
            c, s = np.cos(angle), np.sin(angle)
            return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)

        m_rest = up_axis(rest_pos[head_j] - rest_pos[hips_j])
        if m_rest is not None:
            rest_rots = np.einsum("mn,jno->jmo", m_rest, rest_rots)
            rest_pos = rest_pos @ m_rest.T
            warnings.append("Rest pose was Z-up; normalised to Y-up")

        m_anim = up_axis(
            np.mean(anim_pos[:, head_j] - anim_pos[:, hips_j], axis=0)
        )
        if m_anim is not None:
            anim_rots = np.einsum("mn,tjno->tjmo", m_anim, anim_rots)
            anim_pos = anim_pos @ m_anim.T
            warnings.append("Animation was Z-up; normalised to Y-up")

        # Reconcile rest into the animation's frame using the lateral yaw.
        # The clip's authored facing is always kept; only the REST pose is
        # rotated to agree with the animation's frame — if the two frames
        # disagreed in yaw, every rest-relative rotation delta in the
        # retarget would come out twisted.
        rest_yaw = yaw_of(
            rest_pos[head_j] - rest_pos[hips_j],
            rest_pos[lleg_j] - rest_pos[rleg_j],
        )
        anim_yaw = yaw_of(
            np.mean(anim_pos[:, head_j] - anim_pos[:, hips_j], axis=0),
            np.mean(anim_pos[:, lleg_j] - anim_pos[:, rleg_j], axis=0),
        )
        if rest_yaw is not None and anim_yaw is not None:
            rot_rest = ry(anim_yaw - rest_yaw)
            rest_rots = np.einsum("mn,jno->jmo", rot_rest, rest_rots)
            rest_pos = rest_pos @ rot_rest.T

        return SourceRig(
            rig_label=rig_label,
            bone_names=names,
            parents=parents,
            vrm_map=vrm_map,
            rest_positions=rest_pos,
            rest_rotations=rest_rots,
            anim_rotations=anim_rots,
            anim_positions=anim_pos,
            fps=float(fps),
            duration=float(duration),
            warnings=warnings,
        )
    finally:
        manager.Destroy()
