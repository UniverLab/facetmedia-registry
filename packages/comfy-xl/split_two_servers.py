"""The comfy-xl 14B clips in two servers: high-noise half, then low-noise half.

Three runs of the whole 14B graph on the RX 7900 XTX filled the RAM and were
cut. Split in two servers it works: the first server runs the high-noise half
(``unet_high``, ``sampler_high``) and saves the latent with ``SaveLatent``,
then closes; the second loads ``unet_low``, reads the latent with
``LoadLatent``, finishes ``sampler_low`` and decodes. How much RAM would
suffice without splitting was not measured, so there is a single path: the
14B flows always split.

The runner starts its own ComfyUI process for each stage, on a free loopback
port, with the package's pinned server checkout, the manifest's launch
arguments, the extra arguments facet adds for the machine and the server
environment the facet-started server has. It waits for the health URL,
submits the stage with the shared comfyclient lib pointed at that port, waits
for it, then stops the process group (SIGTERM, then SIGKILL after 10 s)
before the next stage starts, and also when the stage fails or the run is
interrupted. The facet-started server stays idle and is never given a job for
these flows; the runner never has two ComfyUI processes running at once.
"""

from __future__ import annotations

import contextlib
import copy
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from facet_lib import comfyclient

#: The clip flows that always run in two servers: the Wan 2.2 I2V 14B flow
#: and its fast draft variant. A flow a person gives through ``flow`` is
#: never split, and neither is any other comfy-xl clip flow.
SPLIT_FLOWS = ("wan22-i2v-14b", "wan22-i2v-14b-fast")
#: The stderr line and failure prefix of the high-noise stage.
STAGE1 = "stage 1 of 2 (high noise)"
#: The stderr line and failure prefix of the low-noise stage.
STAGE2 = "stage 2 of 2 (low noise)"
#: The sampler the first stage ends at and the second stage continues from.
SAMPLER_HIGH = "sampler_high"
SAMPLER_LOW = "sampler_low"
#: The nodes the split adds: the first stage saves the latent, the second loads it.
SAVE_NODE = "save_latent"
LOAD_NODE = "load_latent"
#: The nodes after the high-noise sampler: the low sampler, the decode, the video and its save.
AFTER_HIGH = ("sampler_low", "decode", "video", "save")
#: Facet sets this in the runner's environment only when it found an AMD card through WSL2.
AMD_MARKER_ENV = "HSA_ENABLE_DXG_DETECTION"
#: How long one stage server gets to answer its health URL.
HEALTH_WAIT_S = 120.0
HEALTH_POLL_S = 0.5
#: How long a stage server gets to exit on SIGTERM before SIGKILL.
STOP_TIMEOUT_S = 10.0


def is_split_run(capability: str, custom_flow: bool, workflow: str) -> bool:
    """Whether this clip runs in two servers: a 14B package flow, never a person's own flow."""
    return capability == "comfy-xl.clip" and not custom_flow and workflow in SPLIT_FLOWS


def build_stage1(graph: dict[str, Any], uid: str) -> dict[str, Any]:
    """The high-noise stage: the flow up to ``sampler_high``, saving the latent under ``uid``."""
    if SAMPLER_HIGH not in graph:
        raise ValueError(f"the flow has no {SAMPLER_HIGH} node to split at")
    stage = {key: copy.deepcopy(body) for key, body in graph.items() if key not in AFTER_HIGH}
    stage[SAVE_NODE] = {
        "class_type": "SaveLatent",
        "inputs": {"samples": [SAMPLER_HIGH, 0], "filename_prefix": uid},
    }
    return stage


def build_stage2(graph: dict[str, Any], latent_name: str) -> dict[str, Any]:
    """The low-noise stage: the flow without ``sampler_high``, loading ``latent_name``."""
    if SAMPLER_HIGH not in graph:
        raise ValueError(f"the flow has no {SAMPLER_HIGH} node to split at")
    if SAMPLER_LOW not in graph:
        raise ValueError(f"the flow has no {SAMPLER_LOW} node to continue from")
    stage = {key: copy.deepcopy(body) for key, body in graph.items() if key != SAMPLER_HIGH}
    stage[LOAD_NODE] = {"class_type": "LoadLatent", "inputs": {"latent": latent_name}}
    low_inputs = stage[SAMPLER_LOW].get("inputs")
    if not isinstance(low_inputs, dict):
        raise ValueError(f"the flow's {SAMPLER_LOW} node carries no inputs")
    low_inputs["latent_image"] = [LOAD_NODE, 0]
    return stage


def _is_wsl2() -> bool:
    """True under WSL2: the kernel release says so, or WSL sets its variables."""
    if "microsoft" in platform.release().lower():
        return True
    return bool(os.environ.get("WSL_DISTRO_NAME") or os.environ.get("WSL_INTEROP"))


def _is_amd() -> bool:
    """True when facet found an AMD card through WSL2, by the marker it sets."""
    return os.environ.get(AMD_MARKER_ENV) == "1"


def launch_argv(manifest: dict[str, Any], port: int) -> list[str]:
    """The stage server argv: the manifest launch with the port, plus facet's machine extras."""
    server = manifest["engine"]["server"]
    argv = [str(token).replace("{{port}}", str(port)) for token in server["launch"]]
    if _is_wsl2():
        argv += [str(token) for token in server.get("wsl_launch_extra", [])]
        if _is_amd() and "--disable-smart-memory" not in argv:
            argv.append("--disable-smart-memory")
    return argv


def health_url(manifest: dict[str, Any], port: int) -> str:
    """The stage server health URL with the free port substituted."""
    template = str(manifest["engine"]["server"]["health_url"])
    return template.replace("{{port}}", str(port))


class Launcher(Protocol):
    """A stage server process: the seam the tests fake."""

    def free_port(self) -> int: ...
    def start(self, argv: list[str], env: dict[str, str], cwd: Path) -> Any: ...
    def wait_healthy(self, url: str) -> None: ...
    def stop(self, proc: Any) -> None: ...


def _kill_group(proc: subprocess.Popen[str], sig: int) -> None:
    """Signal the stage server's process group, falling back to the leader."""
    try:
        if sys.platform != "win32":
            os.killpg(proc.pid, sig)
        else:
            proc.send_signal(sig)
    except OSError:
        with contextlib.suppress(OSError):
            proc.send_signal(sig)


class _ProcessLauncher:
    """The real stage server: its own process group on a free loopback port."""

    def free_port(self) -> int:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def start(self, argv: list[str], env: dict[str, str], cwd: Path) -> subprocess.Popen[str]:
        venv_bin = cwd / "venv" / "bin"
        if venv_bin.is_dir():
            path = env.get("PATH", "")
            env = {**env, "PATH": str(venv_bin) + (os.pathsep + path if path else "")}
        return subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )

    def wait_healthy(self, url: str) -> None:
        deadline = time.monotonic() + HEALTH_WAIT_S
        while time.monotonic() < deadline:
            if comfyclient.healthy(url):
                return
            time.sleep(HEALTH_POLL_S)
        raise RuntimeError(f"{url}: the stage server never became healthy")

    def stop(self, proc: subprocess.Popen[str]) -> None:
        if proc.poll() is not None:
            return
        _kill_group(proc, signal.SIGTERM)
        try:
            proc.wait(timeout=STOP_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            _kill_group(proc, signal.SIGKILL)
            proc.wait()


_DEFAULT_LAUNCHER = _ProcessLauncher()


@dataclass
class Context:
    """What a split run needs: the manifest, the pinned checkout, and the launcher to fake."""

    manifest: dict[str, Any]
    checkout: Path
    launcher: Launcher | None = None
    timeout_s: float = field(default_factory=lambda: comfyclient.HISTORY_TIMEOUT_S)


@contextlib.contextmanager
def _server_url(port: int) -> Iterator[str]:
    """Point the shared comfyclient lib at the stage server, restoring the facet server after."""
    key = "FACET_SERVER_URL"
    old = os.environ.get(key)
    os.environ[key] = f"http://127.0.0.1:{port}"
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        if old is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = old


def _stage_error(stage: str, exc: BaseException) -> RuntimeError:
    """The server's own error with the stage named, never double-wrapped."""
    if isinstance(exc, RuntimeError) and str(exc).startswith(stage):
        return exc
    return RuntimeError(f"{stage}: {exc}")


def _run_stage(graph: dict[str, Any], stage: str, ctx: Context, deadline: float) -> dict[str, Any]:
    """One stage on its own server: start, submit, wait, and stop the process group.

    The server stops before the next stage starts, and also when the stage
    fails or the run is interrupted: the second stage starts only after the
    first process is reaped.
    """
    launcher = ctx.launcher if ctx.launcher is not None else _DEFAULT_LAUNCHER
    port = launcher.free_port()
    proc = launcher.start(launch_argv(ctx.manifest, port), dict(os.environ), ctx.checkout)
    try:
        try:
            launcher.wait_healthy(health_url(ctx.manifest, port))
        except Exception as exc:
            raise _stage_error(stage, exc) from exc
        with _server_url(port):
            try:
                prompt_id = comfyclient.submit(graph)
            except Exception as exc:
                raise _stage_error(stage, exc) from exc
            try:
                return dict(
                    comfyclient.history(prompt_id, timeout_s=max(deadline - time.monotonic(), 0.0))
                )
            except Exception as exc:
                raise _stage_error(stage, exc) from exc
    finally:
        launcher.stop(proc)


def _carry_latent(checkout: Path, uid: str) -> str:
    """Move the stage-1 latent into the input folder ``LoadLatent`` reads from; return its name."""
    folder = checkout / "output" / "latents"
    found = sorted(folder.glob(f"{uid}*.latent")) if folder.is_dir() else []
    if not found:
        raise RuntimeError(f"{STAGE1}: ComfyUI saved no latent file for {uid!r} under {folder}")
    source = found[-1]
    target_dir = checkout / "input"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / source.name
    try:
        shutil.move(str(source), str(target))
    except OSError as exc:
        raise RuntimeError(f"{STAGE1}: cannot move {source} to {target}: {exc}") from exc
    return target.name


def _remove_latents(checkout: Path, uid: str, moved: str | None) -> None:
    """Delete the run's latent file in both places; nothing of the run remains."""
    folder = checkout / "output" / "latents"
    if folder.is_dir():
        for path in folder.glob(f"{uid}*.latent"):
            with contextlib.suppress(OSError):
                path.unlink()
    if moved is not None:
        with contextlib.suppress(OSError):
            (checkout / "input" / moved).unlink()


def run_split_clip(
    entry_values: dict[str, Any], flow: dict[str, Any], ctx: Context
) -> list[dict[str, Any]]:
    """A 14B clip in two servers: the high-noise half saves the latent, the low-noise half finishes.

    Progress, the stall watch, the timeout and the AMD size handling of the
    existing code apply to each stage through the shared comfyclient calls;
    the job's total timeout covers both stages. A failure in either stage
    fails the run with the stage named and the server's own error.
    """
    uid = f"split-{uuid.uuid4().hex[:12]}"
    deadline = time.monotonic() + ctx.timeout_s
    moved: str | None = None
    try:
        print(STAGE1, file=sys.stderr, flush=True)
        first = comfyclient.fill(build_stage1(flow["graph"], uid), entry_values)
        _run_stage(first, STAGE1, ctx, deadline)
        moved = _carry_latent(ctx.checkout, uid)
        print(STAGE2, file=sys.stderr, flush=True)
        second = comfyclient.fill(build_stage2(flow["graph"], moved), entry_values)
        finished = _run_stage(second, STAGE2, ctx, deadline)
        try:
            return list(comfyclient.images(finished))
        except Exception as exc:
            raise _stage_error(STAGE2, exc) from exc
    finally:
        _remove_latents(ctx.checkout, uid, moved)
