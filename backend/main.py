"""FastAPI server: FBX upload -> VRMA download, plus the static web UI.

Run from the project root:

    uvicorn backend.main:app --port 8070
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles

from .fbx_reader import FbxSdkMissing, load_rig
from .retarget import retarget
from .validate import validate
from .vrma_core import write_vrma

MAX_UPLOAD_BYTES = 200 * 1024 * 1024  # FBX with meshes can be chunky

app = FastAPI(title="FBX to VRMA")


def _safe_stem(filename: str | None) -> str:
    stem = Path(filename or "motion").stem
    return re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or "motion"


@app.get("/api/health")
def health() -> dict:
    try:
        import fbx  # noqa: F401

        return {"status": "ok", "fbx_sdk": True}
    except ImportError:
        return {"status": "degraded", "fbx_sdk": False}


@app.post("/api/convert")
async def convert(
    file: UploadFile = File(...),
    in_place: bool = Form(False),
    rest_from_first_frame: bool = Form(False),
    ground: bool = Form(True),
) -> Response:
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File too large")

    # the FBX SDK reads from disk only
    with tempfile.NamedTemporaryFile(suffix=".fbx", delete=False) as tmp:
        tmp.write(raw)
        tmp_path = tmp.name
    try:
        rig = load_rig(tmp_path, rest_from_first_frame=rest_from_first_frame)
        result = retarget(rig, in_place=in_place, ground=ground)
        data = write_vrma(result)
    except FbxSdkMissing as exc:
        raise HTTPException(501, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        Path(tmp_path).unlink(missing_ok=True)

    name = f"{_safe_stem(file.filename)}.vrma"
    info = {
        "rig": result.rig_label,
        "bones": len(result.bones),
        "frames": len(result.times),
        "fps": result.fps,
        "warnings": result.warnings + validate(data),
    }
    return Response(
        content=data,
        media_type="model/gltf-binary",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Conversion-Info": json.dumps(info),
        },
    )


_frontend = Path(__file__).parent.parent / "frontend"
app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
