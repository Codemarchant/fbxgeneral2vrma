#!/usr/bin/env python
"""CLI converter: FBX animation -> VRMA (no server needed).

    python scripts/convert_cli.py "input.fbx" -o out.vrma [--in-place] [--rest-first-frame]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.fbx_reader import load_rig  # noqa: E402
from backend.retarget import retarget  # noqa: E402
from backend.validate import validate  # noqa: E402
from backend.vrma_core import write_vrma  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", help="animated .fbx (Mixamo or Unreal/MetaHuman rig)")
    ap.add_argument("-o", "--output", help="output .vrma path (default: alongside input)")
    ap.add_argument("--in-place", action="store_true",
                    help="remove horizontal root drift")
    ap.add_argument("--rest-first-frame", action="store_true",
                    help="use animation frame 0 as the rest pose instead of "
                         "the rig's default/bind pose")
    ap.add_argument("--no-ground", action="store_true",
                    help="keep the clip's authored world offset instead of "
                         "grounding/centring it")
    args = ap.parse_args()

    rig = load_rig(args.input, rest_from_first_frame=args.rest_first_frame)
    print(f"Rig: {rig.rig_label} | {len(rig.bone_names)} bones, "
          f"{len(rig.vrm_map)} mapped to VRM | {rig.duration:.2f}s @ {rig.fps:g} fps")

    result = retarget(rig, in_place=args.in_place, ground=not args.no_ground)
    for w in result.warnings:
        print(f"  note: {w}")

    out = args.output or str(Path(args.input).with_suffix(".vrma"))
    data = write_vrma(result)
    Path(out).write_bytes(data)
    extra = f", {len(result.expressions)} expressions" if result.expressions else ""
    print(f"VRMA written: {out} ({len(data):,} bytes, "
          f"{len(result.bones)} humanoid bones{extra})")
    # Cheap structural / plausibility pass on what was just written. These
    # catch the failures that are invisible in the file and obvious on the
    # character — see backend/validate.py.
    for v in validate(data):
        print(f"  CHECK: {v}")


if __name__ == "__main__":
    main()
