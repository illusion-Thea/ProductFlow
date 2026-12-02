"""Use the existing isolated PG/Redis harness for image-set analysis, always mock-only."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import verify_m101 as verification


def image_set_environment(data: dict) -> dict:
    return {**verification.child_environment(data), "IMAGE_SET_EXECUTION_ENABLED": "true",
            "IMAGE_SET_REAL_REQUEST_LIMIT": "0"}


def stop_process(data: dict, name: str) -> None:
    from productflow_backend.infrastructure.verification_process import stop_owned

    if record := data["processes"].get(name):
        stop_owned(record["pid"], record["creation_time"])
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                if verification.process_identity(record["pid"]) != record["creation_time"]:
                    return
            except ProcessLookupError:
                return
            time.sleep(0.05)
        raise verification.IsolationError("owned_image_set_process_did_not_stop")


def start_worker(data: dict) -> None:
    verification.start_process(data, "image_set_worker",
        [sys.executable, "-m", "productflow_backend.image_set_worker", "worker"], image_set_environment(data))


class ImageSetDeliveryGate(verification.BrowserDeliveryGate):
    def pause(self) -> None:
        stop_process(self.data, "image_set_worker")

    def resume(self) -> None:
        start_worker(self.data)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "migrate", "start", "start-web", "stop", "test",
                                          "restart", "ui", "ui-planning", "ui-generation", "pause-worker", "resume-worker"])
    parser.add_argument("--run-id", default="image-set-phase1")
    parser.add_argument("--tests", nargs="+", default=["backend/integration_tests/test_image_set_postgres.py",
                                                     "backend/integration_tests/test_image_set_migration.py"])
    args, extra = parser.parse_known_args()
    data = verification.load_or_plan(args.run_id)
    root = Path(data["run_root"])
    if not (root / "manifest.json").exists():
        data["ports"] = {"postgres": 27432, "redis": 28379, "api": 29392, "web": 29393, "stub": 29394}
        data["databases"].append(data["database_role"] + "_image_sets")
    if args.action == "prepare":
        verification.prepare(data)
        return 0
    verification.preflight(data)
    if args.action == "stop":
        verification.stop(data)
        return 0
    if args.action == "migrate":
        return verification.run_command(data, ["python", "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"])
    if args.action == "test":
        return verification.run_command(data, ["python", "-m", "pytest", "-q", *args.tests, *extra])
    if args.action in {"ui", "ui-planning", "ui-generation"}:
        script = {"ui": "image_set_ui_regression.mjs", "ui-planning": "image_set_plan_ui_regression.mjs",
                  "ui-generation": "image_set_generation_ui_regression.mjs"}[args.action]
        if args.action == "ui":
            from PIL import Image

            # Actual pixels above the legacy 16 MP ceiling, with no file-size padding.
            with Image.new("RGB", (6000, 4000), (120, 60, 150)) as image:
                image.save(root / "tmp/high-resolution.png", format="PNG")
        command = [str(verification.binary_root() / "node-v22.23.5-win-x64/node.exe"),
                   str(verification.WORKSPACE / "scripts" / script)]
        result = verification.run_supervised_browser(data, command, verification.WORKSPACE,
            image_set_environment(data), gate=ImageSetDeliveryGate(data))
        output = result.stdout.decode("utf-8", errors="replace")
        for secret in verification.secret_values(data).values():
            output = output.replace(secret, "[redacted]")
        print(output[-12000:])
        return result.returncode
    if args.action == "pause-worker":
        stop_process(data, "image_set_worker")
        return 0
    env = image_set_environment(data)
    if args.action == "restart":
        for name in ("api", "image_set_worker", "image_set_publisher", "image_set_scanner"):
            stop_process(data, name)
    if args.action == "resume-worker":
        start_worker(data)
    elif args.action == "start-web":
        verification.start_process(data, "web", [str(verification.binary_root() / "node-v22.23.5-win-x64/node.exe"),
            str(verification.WORKSPACE / "web/node_modules/vite/bin/vite.js")],
            verification.web_environment(data), verification.WORKSPACE / "web")
    else:
        verification.start_process(data, "api", [sys.executable, "-m", "uvicorn", "productflow_backend.main:app",
            "--host", "127.0.0.1", "--port", str(data["ports"]["api"])], env)
        for role in ("worker", "publisher", "scanner"):
            verification.start_process(data, "image_set_" + role,
                [sys.executable, "-m", "productflow_backend.image_set_worker", role], env)
    print("Started only processes owned by the isolated image-set run; real requests remain disabled.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
