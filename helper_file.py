import os
import shutil
import stat
import sys
import tomllib
from pathlib import Path


class FileHelper:

    @staticmethod
    def _get_app_base_dir() -> Path:
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            return Path(sys._MEIPASS)
        return Path(__file__).resolve().parent

    @staticmethod
    def get_version_from_pyproject() -> str:
        pyproject_path = FileHelper._get_app_base_dir() / "pyproject.toml"
        try:
            data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
            return data.get("project", {}).get("version", "unknown")
        except (OSError, tomllib.TOMLDecodeError):
            return "unknown"

    @staticmethod
    def get_resource_path(relative_path: str) -> Path:
        return FileHelper._get_app_base_dir() / relative_path

    @staticmethod
    def validate_cli_tools(tools) -> dict:
        return {tool: shutil.which(tool) is not None for tool in tools}

    # ---- Runtime paths (socket / control fifo) ----
    # Keep in sync with kgcli.sh

    @staticmethod
    def get_runtime_dir(create: bool = False) -> Path:
        base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/kitty-guake-{os.getuid()}"
        path = Path(base) / "kitty-guake"
        if create:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            st = path.stat()
            if st.st_uid != os.getuid():
                raise RuntimeError(f"Runtime dir {path} is not owned by current user")
            os.chmod(path, 0o700)
        return path

    @staticmethod
    def get_socket_path() -> Path:
        return FileHelper.get_runtime_dir() / "kitty.sock"

    @staticmethod
    def get_ctl_path() -> Path:
        return FileHelper.get_runtime_dir() / "ctl"

    @staticmethod
    def remove_stale(path: Path, kind: int) -> None:
        """Remove path only if it is of the expected kind (stat.S_IFSOCK / S_IFIFO) and owned by us."""
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return
        if stat.S_IFMT(st.st_mode) != kind or st.st_uid != os.getuid():
            raise RuntimeError(f"Refusing to remove unexpected file: {path}")
        os.remove(path)
