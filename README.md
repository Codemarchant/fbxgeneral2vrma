# fbxgeneral2vrma

Convert **animated FBX files** — beyond just Mixamo — into **VRMA**
(VRM Animation) files, with a web UI and a live preview on a VRM model.

Existing fbx2vrma tools only accept Mixamo-named, T-pose rigs. This app also
handles **Unreal Engine / MetaHuman** skeletons (`pelvis`, `spine_01..05`,
`upperarm_l`, ...), including their two classic obstacles:

## Supported rigs

| Rig | Detection | Rest pose |
|---|---|---|
| Mixamo | `mixamorig:*` (any `mixamorig\d*[:_]` prefix) | T-pose (used as-is) |
| Unreal / MetaHuman | `pelvis` + `spine_01`... (UE4 3-spine and UE5 5-spine both handled) | A-pose (auto-calibrated) |
| VRM / Unity humanoid | `Hips` + `LeftUpperArm` + `LeftUpperLeg` (VRoid / Blender VRM add-on / VRChat avatar-base exports; VRM 0.x and 1.0 thumb naming both handled) | whatever it is (calibrated if needed) |
| Generic Mixamo-style | plain `Hips`/`Spine`/`LeftArm`... names | whatever it is (calibrated if needed) |

## Setup

Python **3.10** (the FBX SDK wheels stop at 3.10):

```bash
conda create -n fbx2vrma python=3.10
conda activate fbx2vrma
pip install -r requirements.txt
pip install --extra-index-url https://gitlab.inria.fr/api/v4/projects/18692/packages/pypi/simple fbxsdkpy
```

Optional: place any `.vrm` at `frontend/vrm/default.vrm` for an automatic
preview model (or use **Load VRM…** in the UI). Preview libraries load from
the jsDelivr CDN.

## Run

```bash
uvicorn backend.main:app --port 8070
```

Open http://127.0.0.1:8070 — drop `.fbx` files, Convert, Preview/Download.

Each uploaded file has a **View original** button that plays the source FBX
untouched (three.js FBXLoader, skeleton view — includes the rig's IK helper
bones as stray lines). Use it to compare the conversion against the source.

The clip's authored facing is always kept as-is. (Internally the rest pose is
still yaw-aligned to the animation's frame — required for a clean retarget —
but the animation itself is never rotated.)

Options:
- **Snap to ground** *(default on)* — UE interaction/prop clips are often
  authored offset from the world origin (e.g. hips 0.4 m below the floor);
  this shifts the clip so its lowest body point over the whole take rests on
  the floor and centres it horizontally.
- **In-place** — removes horizontal root drift, keeps vertical motion.
- **Rest from frame 0** — uses the animation's first frame as the rest pose
  instead of the rig's default/bind pose. Try this if a converted clip looks
  twisted (some FBX files ship without meaningful default transforms).

Note on frames: rest pose and animation are normalised into the *same*
canonical frame (Y-up + facing-yaw). This is a correctness requirement, not
cosmetics — UE files store the reference pose Z-up while animation curves
are baked Y-up, and any yaw disagreement between the two frames would twist
every rest-relative rotation in the retarget.

CLI:

```bash
python scripts/convert_cli.py "animation.FBX" -o animation.vrma
```

## Facial animation

`RetargetResult.expressions` — `{VRM preset name: (T,) weights 0..1}` — is
written into the VRMA as `VRMC_vrm_animation.expressions`. Leave it empty for
a bones-only clip. `backend/expressions.py` builds it from a source rig's
blendshape curves.

**Mapping blendshapes to VRM presets is not a rename.** Capture rigs (ARKit
and friends) name *muscles* — `mouthSmileLeft` is one corner of the mouth.
VRM presets name *whole-face poses* — `happy` on a VRoid model squints the
eyes into a smile curve, changes the mouth and moves the brows together. Wire
a muscle to a preset and every faint twitch drags the entire face into an
expression: on a real 42 s idle, `mouthSmileLeft -> happy` came out as the
whole happy pose held at 0.14 for 44% of the clip, with the eyes shut and the
mouth immovable.

So `ARKIT_TO_VRM` maps only shapes whose VRM target means the same thing —
blinks and mouth openness. Emotions are left to whatever drives the character
at runtime, and brows are dropped because VRM has no brow channel. The
omissions are listed with their reasons in `backend/expressions.py`; read
that before adding to the map.

## Output checks

Every conversion runs `backend/validate.py` over the bytes it just wrote and
prints anything suspicious (the web UI returns the same list alongside the
retarget notes). It catches, among others:

- VRM 0.x thumb names, which a 1.0 loader drops **silently**
- non-unit rotations, non-finite samples, non-monotonic time
- a truncated or inconsistent GLB container
- expression channels held on for much of the clip — the whole-face mapping
  error above
- blink closures that are too long or too frequent, which is what a sparse
  curve read as a staircase looks like, or two blink sources combined

It never raises on a malformed file; it reports.
