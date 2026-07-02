"""Generic VRMA (VRM Animation) serializer — pure Python.

Takes a retargeted humanoid skeleton (translation-only rest nodes, identity
rest rotations) plus per-frame local rotations and hips translation, and
emits a .vrma file: a glTF 2.0 binary (GLB) carrying the
``VRMC_vrm_animation`` extension. Same output structure as VRoid Studio.
"""

from __future__ import annotations

import json
import struct

import numpy as np
from scipy.spatial.transform import Rotation as R

from .retarget import RetargetResult

GENERATOR = "fbxgeneral2vrma"

_GLB_MAGIC = 0x46546C67  # "glTF"
_CHUNK_JSON = 0x4E4F534A  # "JSON"
_CHUNK_BIN = 0x004E4942  # "BIN\0"
_FLOAT = 5126


def _quat_continuous(quats: np.ndarray) -> np.ndarray:
    out = quats.copy()
    for t in range(1, len(out)):
        if np.dot(out[t], out[t - 1]) < 0.0:
            out[t] = -out[t]
    return out


def write_vrma(result: RetargetResult) -> bytes:
    bones = result.bones
    T = len(result.times)

    blob = bytearray()
    buffer_views: list[dict] = []
    accessors: list[dict] = []

    def add_accessor(arr: np.ndarray, acc_type: str, with_min_max: bool) -> int:
        raw = np.ascontiguousarray(arr, dtype="<f4").tobytes()
        buffer_views.append(
            {"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw)}
        )
        blob.extend(raw)
        acc = {
            "bufferView": len(buffer_views) - 1,
            "componentType": _FLOAT,
            "count": int(arr.shape[0]),
            "type": acc_type,
        }
        if with_min_max:
            a2 = arr.reshape(arr.shape[0], -1)
            acc["min"] = [float(v) for v in a2.min(axis=0)]
            acc["max"] = [float(v) for v in a2.max(axis=0)]
        accessors.append(acc)
        return len(accessors) - 1

    time_acc = add_accessor(
        result.times.reshape(T, 1), "SCALAR", with_min_max=True
    )

    samplers: list[dict] = []
    channels: list[dict] = []
    for b in range(len(bones)):
        quats = R.from_matrix(result.local_rotations[:, b]).as_quat()  # xyzw
        quats = _quat_continuous(quats)
        out_acc = add_accessor(quats, "VEC4", with_min_max=False)
        samplers.append(
            {"input": time_acc, "interpolation": "LINEAR", "output": out_acc}
        )
        channels.append(
            {"sampler": len(samplers) - 1, "target": {"node": b, "path": "rotation"}}
        )

    hips_node = next(i for i, b in enumerate(bones) if b.vrm_name == "hips")
    trans_acc = add_accessor(result.hips_positions, "VEC3", with_min_max=False)
    samplers.append(
        {"input": time_acc, "interpolation": "LINEAR", "output": trans_acc}
    )
    channels.append(
        {
            "sampler": len(samplers) - 1,
            "target": {"node": hips_node, "path": "translation"},
        }
    )

    nodes = []
    for i, bone in enumerate(bones):
        node = {
            "name": bone.vrm_name,
            "translation": [float(v) for v in bone.rest_translation],
        }
        children = [c for c, other in enumerate(bones) if other.parent == i]
        if children:
            node["children"] = children
        nodes.append(node)

    gltf = {
        "asset": {"version": "2.0", "generator": GENERATOR},
        "scene": 0,
        "scenes": [{"nodes": [hips_node]}],
        "nodes": nodes,
        "animations": [
            {"name": "fbx_motion", "samplers": samplers, "channels": channels}
        ],
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(blob)}],
        "extensionsUsed": ["VRMC_vrm_animation"],
        "extensions": {
            "VRMC_vrm_animation": {
                "specVersion": "1.0",
                "humanoid": {
                    "humanBones": {
                        b.vrm_name: {"node": i} for i, b in enumerate(bones)
                    }
                },
            }
        },
        "extras": {
            "duration": float(result.times[-1]),
            "frameCount": T,
            "framerate": result.fps,
            "sourceRig": result.rig_label,
        },
    }

    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_chunk = json_bytes + b"\x20" * ((-len(json_bytes)) % 4)
    bin_chunk = bytes(blob) + b"\x00" * ((-len(blob)) % 4)

    total = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    out = bytearray()
    out += struct.pack("<III", _GLB_MAGIC, 2, total)
    out += struct.pack("<II", len(json_chunk), _CHUNK_JSON)
    out += json_chunk
    out += struct.pack("<II", len(bin_chunk), _CHUNK_BIN)
    out += bin_chunk
    return bytes(out)
