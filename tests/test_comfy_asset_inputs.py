"""The comfy runner names the starting image in each asset's inputs, and the core records it.

The runner's asset goes through the core's run-asset parsing and record build,
so provenance.inputs is what a reader of the facet.json would see.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import facetmedia
import PIL.Image
import test_comfy_cycle as cycle
from facetmedia import record as facet_record
from facetmedia import runner_result

EDIT_CAPABILITY = "comfy.edit"
CLIP_CAPABILITY = "comfy.clip"


def _run(
    tmp_path: Path,
    capability: str,
    inputs: dict[str, object],
) -> tuple[dict[str, Any], Path]:
    """One stub run of the runner; returns its result and the output folder."""
    home = tmp_path / "home"
    models = cycle._model_files(home)
    graph_file = tmp_path / "graph.json"
    upload_file = tmp_path / "upload.bin"
    stub_dir = cycle._stub_sdk(tmp_path)
    checkout = cycle._clone(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    port = cycle._free_port()
    url = f"http://127.0.0.1:{port}"
    process = cycle._launch(checkout, graph_file, upload_file, port)
    try:
        assert cycle._wait_healthy(f"{url}/system_stats"), "the stub ComfyUI never became healthy"
        env = cycle._environment(stub_dir, home, url)
        request = cycle._request("run", out, tmp_path, models, inputs=inputs, capability=capability)
        result, _ = cycle._call(stub_dir, "run", request, tmp_path, env)
    finally:
        process.terminate()
        process.wait(timeout=10)
    return result, out


def _provenance_inputs(result: dict[str, Any], out: Path, tmp_path: Path, capability: str) -> list:
    """The first asset's provenance.inputs, built the way the core builds a record."""
    asset = result["assets"][0]
    run_asset = runner_result._run_asset(asset, out)
    spec = facet_record.RecordSpec(
        facet=facetmedia.__version__,
        registry={"source": "facetmedia-registry@test", "commit": None},
        capability=capability,
        package={"name": cycle.MANIFEST["name"], "version": cycle.MANIFEST["version"]},
        tool=result["tool"],
        name=str(asset["name"]),
        kind=str(asset["kind"]),
        mime=str(asset["mime"]),
        properties=asset["properties"],
        params=asset["params"],
        seed=asset["seed"],
        models=(),
        inputs=run_asset.inputs,
        verification={"status": "passed", "metrics": {}, "thresholds": {}, "verifier": "test"},
        license={"tools": [], "models": [dict(asset["license"])], "accepted": []},
    )
    record = facet_record.build_record(out / asset["file"], spec)
    return list(record["provenance"]["inputs"])


def _reference(path: Path) -> Path:
    PIL.Image.new("RGB", (cycle.WIDTH, cycle.HEIGHT), (10, 20, 30)).save(path)
    return path


def test_an_edit_names_its_source_image_in_the_asset_and_the_record(tmp_path: Path) -> None:
    reference = _reference(tmp_path / "referencia.png")
    result, out = _run(
        tmp_path,
        EDIT_CAPABILITY,
        {"source": str(reference), "workflow": "flux3-klein-edit"},
    )
    asset = result["assets"][0]
    assert asset["inputs"] == [str(reference)]
    inputs = _provenance_inputs(result, out, tmp_path, EDIT_CAPABILITY)
    assert len(inputs) == 1
    assert (out / inputs[0]["path"]).resolve() == reference.resolve()


def test_a_clip_with_a_relative_frame_names_it_in_the_asset_and_the_record(
    tmp_path: Path,
) -> None:
    _reference(tmp_path / "primer-cuadro.png")
    entry = cycle._clip_entry(Path("primer-cuadro.png"))
    result, out = _run(tmp_path, CLIP_CAPABILITY, {"image": [entry]})
    asset = result["assets"][0]
    assert asset["inputs"] == [str(tmp_path / "primer-cuadro.png")]
    inputs = _provenance_inputs(result, out, tmp_path, CLIP_CAPABILITY)
    assert len(inputs) == 1
    assert (out / inputs[0]["path"]).resolve() == (tmp_path / "primer-cuadro.png").resolve()


def test_a_still_has_no_starting_image_in_the_asset_or_the_record(tmp_path: Path) -> None:
    result, out = _run(tmp_path, "comfy.still", {"workflow": "flux2-klein-4b"})
    assert result["assets"][0]["inputs"] == []
    assert _provenance_inputs(result, out, tmp_path, "comfy.still") == []
