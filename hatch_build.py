"""Include the compiled explorer in a standard wheel."""

import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class ExplorerBuildHook(BuildHookInterface):
    _workspace: TemporaryDirectory | None = None

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        if version == "editable":
            return

        prebuilt = os.environ.get("LOREGRAPH_BUILD_EXPLORER_DIST")
        if prebuilt:
            dist = Path(prebuilt).resolve()
        else:
            npm = shutil.which("npm")
            if npm is None:
                raise RuntimeError(
                    "Building the explorer from source requires Node.js and npm."
                )
            self._workspace = TemporaryDirectory(prefix="loregraph-wheel-")
            frontend = Path(self._workspace.name) / "explorer"
            shutil.copytree(
                Path(self.root) / "web/explorer",
                frontend,
                ignore=shutil.ignore_patterns("node_modules", "dist", ".env*"),
            )
            subprocess.run([npm, "ci"], cwd=frontend, check=True)
            subprocess.run([npm, "run", "build:assets"], cwd=frontend, check=True)
            dist = frontend / "dist"

        if not (dist / "index.html").is_file() or not (dist / "assets").is_dir():
            raise ValueError(f"Missing compiled explorer at {dist}.")
        if not (dist / "assets" / "third-party-licenses.md").is_file():
            raise ValueError(f"Missing explorer third-party license notices at {dist}.")
        build_data["force_include"][str(dist)] = "loregraph/_assets/explorer"

    def finalize(
        self, version: str, build_data: dict[str, Any], artifact_path: str
    ) -> None:
        if self._workspace is not None:
            self._workspace.cleanup()
