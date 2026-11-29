"""EasyTier v2.7.1 核心程序与 CLI 工具版本管理、多镜像下载校验与运行库提取。"""

import asyncio
import hashlib
import os
import platform
import shutil
import stat
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import aiohttp

from ..core.schemas import BinaryStatusDict

EASYTIER_VERSION = "v2.7.1"

OFFICIAL_SHA256SUMS: dict[str, str] = {
    "easytier-freebsd-13.2-x86_64-v2.7.1.zip": "675fbc1df0e6c7637cecb9563201278a30612b04a668051229f1c3cd7f7c19fd",
    "easytier-linux-aarch64-v2.7.1.zip": "7f4d78aefe7437d7f213089ac7184988665e9c4d1ff163b8ad08637c1c88bb0a",
    "easytier-linux-arm-v2.7.1.zip": "f5745122d178b14a37370df9fe661d1d9effa3d2cd1d3d26d7abb4afe18eeb02",
    "easytier-linux-armhf-v2.7.1.zip": "436228c9dda19703cea81a952e6aec1c8ae036b2490fb83ed6c4ba05dec70e9b",
    "easytier-linux-armv7-v2.7.1.zip": "84db12266f6256eecbf5274a298f8012cda07415226f65189292db82d6d7176b",
    "easytier-linux-armv7hf-v2.7.1.zip": "175e5c3cdc58fc5901aad2920f62217c32fe65341ff3201a6eced6474e9d2d59",
    "easytier-linux-loongarch64-v2.7.1.zip": "cce1ca324cbf87710d9dd2dcc49bb7e6513e2fff8655eb0438d5b0e824f8669c",
    "easytier-linux-mips-v2.7.1.zip": "e7af563d0db5651e0b6e4dde4217e53b79d377ac7dbd95a11f3baab838766f43",
    "easytier-linux-mipsel-v2.7.1.zip": "48e3ca05fd2076595eb05b2cc2e68b77cc2825cd03c651c9551cc030602ec556",
    "easytier-linux-ppc64le-v2.7.1.zip": "6d97c67ca35bdbcfe39efb3badfe64b9e1c76906417edbbcbb5bbdbc48e82dc6",
    "easytier-linux-riscv64-v2.7.1.zip": "65ae7eccfd19e368aaa1919c6e670763769981fb2a4a9e58f38ea2474eb6a392",
    "easytier-linux-x86_64-v2.7.1.zip": "8dc4f8576c7a4978c1f000630014b75ec88d172f6cb10935e72092ddd5ec7a9a",
    "easytier-macos-aarch64-v2.7.1.zip": "3a1f660237de475cba4a9644b95e04469c4f78c617c9a68e9cd7f41d9706f94d",
    "easytier-macos-x86_64-v2.7.1.zip": "26693f4aa684b4420c04dccfe282120df670dcb1100ead4ad82fe09c1a93ce15",
    "easytier-windows-arm64-v2.7.1.zip": "5f6f72024df93c17fa98719569b769298cb72cf528e74378f343ac4d136a4003",
    "easytier-windows-i686-v2.7.1.zip": "b393602e6ca268cf91b8f533c836a7c0eeec7b4a86e6968ddb3fb29f65de5157",
    "easytier-windows-x86_64-v2.7.1.zip": "6279ce18906f345345780b2f0c507125fcae861a54c45cc62efe58d5312de46b",
}

DEFAULT_MIRROR_PREFIXES: tuple[str, ...] = (
    "https://ghfast.top/https://github.com/EasyTier/EasyTier/releases/download/{version}/{asset}",
    "https://gh-proxy.com/https://github.com/EasyTier/EasyTier/releases/download/{version}/{asset}",
    "https://github.com/EasyTier/EasyTier/releases/download/{version}/{asset}",
)

_WINDOWS_SIDEKICK_SUFFIXES: frozenset[str] = frozenset({".dll", ".sys"})
_REQUIRED_WINDOWS_SIDEKICKS: tuple[str, ...] = ("Packet.dll",)


def detect_platform_asset() -> tuple[str, str, str]:
    """探测宿主机平台，返回 (platform_label, asset_name, binary_name)。"""
    sys_name = platform.system().lower()
    machine = platform.machine().lower()

    arch_map = {
        "amd64": "x86_64",
        "x86_64": "x86_64",
        "x64": "x86_64",
        "arm64": "aarch64",
        "aarch64": "aarch64",
        "x86": "i686",
        "i386": "i686",
        "i686": "i686",
        "armv7l": "armv7hf",
        "riscv64": "riscv64",
        "loongarch64": "loongarch64",
    }
    arch = arch_map.get(machine, machine)

    if sys_name == "windows":
        win_arch = "arm64" if arch == "aarch64" else ("i686" if arch == "i686" else "x86_64")
        asset = f"easytier-windows-{win_arch}-{EASYTIER_VERSION}.zip"
        return f"windows/{win_arch}", asset, "easytier-core.exe"
    if sys_name == "darwin":
        mac_arch = "aarch64" if arch == "aarch64" else "x86_64"
        asset = f"easytier-macos-{mac_arch}-{EASYTIER_VERSION}.zip"
        return f"macos/{mac_arch}", asset, "easytier-core"
    if sys_name == "freebsd":
        asset = f"easytier-freebsd-13.2-x86_64-{EASYTIER_VERSION}.zip"
        return "freebsd/x86_64", asset, "easytier-core"

    asset = f"easytier-linux-{arch}-{EASYTIER_VERSION}.zip"
    return f"linux/{arch}", asset, "easytier-core"


def sha256_file(path: Path) -> str:
    """计算指定文件的 SHA-256 十六进制摘要。"""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(slots=True)
class DownloadTaskState:
    """后台核心程序下载任务状态。"""

    running: bool = False
    phase: str = "idle"
    progress: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int = 0
    mirror: str = ""
    error: str = ""


class EasyTierBinaryManager:
    """管理宿主机 EasyTier 核心程序与 easytier-cli 的安装、校验、异步下载与本地导入。"""

    def __init__(self, runtime_dir: Path, log_cb: Callable[[str, str], None] | None = None) -> None:
        self._bin_dir = Path(runtime_dir) / "easytier" / EASYTIER_VERSION
        self._bin_dir.mkdir(parents=True, exist_ok=True)
        self._log_cb = log_cb
        self._platform_label, self._asset_name, self._binary_name = detect_platform_asset()
        self._cli_name = "easytier-cli.exe" if self._binary_name.endswith(".exe") else "easytier-cli"
        self._download_state = DownloadTaskState()
        self._download_task: asyncio.Task[None] | None = None

    @property
    def bin_dir(self) -> Path:
        return self._bin_dir

    @property
    def binary_path(self) -> Path:
        return self._bin_dir / self._binary_name

    @property
    def cli_path(self) -> Path:
        return self._bin_dir / self._cli_name

    @property
    def asset_name(self) -> str:
        return self._asset_name

    @property
    def expected_sha256(self) -> str | None:
        return OFFICIAL_SHA256SUMS.get(self._asset_name)

    def missing_runtime_files(self) -> list[str]:
        """检查核心可执行文件与平台必需的同级运行库缺失项。"""
        missing: list[str] = []
        if not (self.binary_path.is_file() and self.binary_path.stat().st_size > 0):
            missing.append(self._binary_name)
        if os.name == "nt":
            for sidekick in _REQUIRED_WINDOWS_SIDEKICKS:
                candidate = self._find_case_insensitive_file(self._bin_dir, sidekick)
                if candidate is None or candidate.stat().st_size <= 0:
                    missing.append(sidekick)
        return missing

    def is_installed(self) -> bool:
        return len(self.missing_runtime_files()) == 0

    def is_cli_installed(self) -> bool:
        return self.cli_path.is_file() and self.cli_path.stat().st_size > 0

    def status_snapshot(self) -> BinaryStatusDict:
        missing = self.missing_runtime_files()
        installed = len(missing) == 0
        binary_ready = self.binary_path.is_file() and self.binary_path.stat().st_size > 0
        cli_ready = self.is_cli_installed()
        return {
            "version": EASYTIER_VERSION,
            "platform": self._platform_label,
            "asset_name": self._asset_name,
            "expected_sha256": self.expected_sha256 or "",
            "installed": installed,
            "cli_installed": cli_ready,
            "missing_runtime_files": missing,
            "binary_path": str(self.binary_path) if binary_ready else "",
            "cli_path": str(self.cli_path) if cli_ready else "",
            "binary_sha256": sha256_file(self.binary_path) if binary_ready else "",
            "download": {
                "running": self._download_state.running,
                "phase": self._download_state.phase,
                "progress": round(self._download_state.progress, 3),
                "downloaded_bytes": self._download_state.downloaded_bytes,
                "total_bytes": self._download_state.total_bytes,
                "mirror": self._download_state.mirror,
                "error": self._download_state.error,
            },
        }

    def start_download_task(self, custom_mirror_url: str = "") -> BinaryStatusDict:
        """启动后台下载校验任务；已在运行中则直接返回当前进度。"""
        if self._download_task is not None and not self._download_task.done():
            return self.status_snapshot()
        self._download_state = DownloadTaskState(running=True, phase="preparing", progress=0.0)
        self._download_task = asyncio.create_task(self._run_download(custom_mirror_url.strip()))
        return self.status_snapshot()

    async def _run_download(self, custom_mirror_url: str) -> None:
        expected = self.expected_sha256
        if not expected:
            self._download_state = DownloadTaskState(
                running=False,
                phase="failed",
                error=f"当前平台架构 {self._platform_label} 暂无官方预编译包，请使用本地路径导入",
            )
            return

        urls: list[str] = []
        if custom_mirror_url:
            if custom_mirror_url.endswith(".zip"):
                urls.append(custom_mirror_url)
            else:
                base = custom_mirror_url.rstrip("/")
                urls.append(f"{base}/{self._asset_name}")
        for tpl in DEFAULT_MIRROR_PREFIXES:
            urls.append(tpl.format(version=EASYTIER_VERSION, asset=self._asset_name))

        tmp_zip = self._bin_dir / f"{self._asset_name}.download"
        last_error = "未能从任何镜像完成下载"
        timeout = aiohttp.ClientTimeout(total=300, connect=15, sock_read=30)

        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                for url in urls:
                    self._download_state.mirror = url
                    self._download_state.phase = "downloading"
                    self._download_state.downloaded_bytes = 0
                    self._download_state.total_bytes = 0
                    self._download_state.progress = 0.0
                    self._log("INFO", f"开始下载 EasyTier {EASYTIER_VERSION}：{url}")
                    try:
                        async with session.get(url) as resp:
                            if resp.status != 200:
                                last_error = f"镜像返回状态码 {resp.status}"
                                continue
                            total = int(resp.headers.get("Content-Length") or 0)
                            self._download_state.total_bytes = total
                            received = 0
                            with tmp_zip.open("wb") as out:
                                async for chunk in resp.content.iter_chunked(65536):
                                    out.write(chunk)
                                    received += len(chunk)
                                    self._download_state.downloaded_bytes = received
                                    if total > 0:
                                        self._download_state.progress = min(0.95, received / total)
                        self._download_state.phase = "verifying"
                        actual_sha = await asyncio.to_thread(sha256_file, tmp_zip)
                        if actual_sha.lower() != expected.lower():
                            last_error = f"压缩包校验不通过（实际 {actual_sha[:12]}）"
                            self._log("WARN", last_error)
                            tmp_zip.unlink(missing_ok=True)
                            continue
                        self._download_state.phase = "extracting"
                        extracted = await asyncio.to_thread(self.extract_zip_to_bin, tmp_zip)
                        tmp_zip.unlink(missing_ok=True)
                        self._download_state = DownloadTaskState(
                            running=False,
                            phase="done",
                            progress=1.0,
                            downloaded_bytes=self._download_state.downloaded_bytes,
                            total_bytes=self._download_state.total_bytes,
                            mirror=url,
                        )
                        self._log(
                            "INFO", f"EasyTier {EASYTIER_VERSION} 下载并校验安装完成（提取 {len(extracted)} 个文件）"
                        )
                        return
                    except Exception as exc:
                        last_error = f"下载失败：{exc}"
                        self._log("WARN", f"镜像下载失败（{url}）：{exc}")
                        tmp_zip.unlink(missing_ok=True)
        finally:
            tmp_zip.unlink(missing_ok=True)

        self._download_state = DownloadTaskState(running=False, phase="failed", error=last_error)

    def import_local_path(self, raw_path: str) -> BinaryStatusDict:
        """从宿主机本地压缩包、解压目录或可执行文件路径导入 EasyTier 核心、CLI 与运行库。"""
        source = Path(raw_path.strip()).expanduser()
        if not source.exists():
            raise ValueError(f"指定路径不存在：{source}")

        if source.is_dir():
            binary_candidate = self._find_case_insensitive_file(source, self._binary_name)
            if binary_candidate is None:
                raise ValueError(f"目录中未找到 {self._binary_name}：{source}")
            copied = self._copy_binary_and_sidekicks(binary_candidate)
            self._log("INFO", f"已从本地目录导入核心与运行库（共 {len(copied)} 个文件）：{source}")
            return self.status_snapshot()

        if source.suffix.lower() == ".zip":
            actual_sha = sha256_file(source).lower()
            matched_asset = next((name for name, h in OFFICIAL_SHA256SUMS.items() if h.lower() == actual_sha), None)
            if matched_asset is None:
                raise ValueError(
                    f"本地压缩包未匹配 EasyTier {EASYTIER_VERSION} 官方校验清单（SHA-256: {actual_sha[:16]}...）"
                )
            extracted = self.extract_zip_to_bin(source)
            self._log("INFO", f"已从本地官方压缩包导入核心与运行库（{matched_asset}，共 {len(extracted)} 个文件）")
            return self.status_snapshot()

        if source.name.lower() not in {"easytier-core", "easytier-core.exe"}:
            raise ValueError("本地导入仅支持官方 .zip 压缩包、解压目录或 easytier-core 可执行文件")
        copied = self._copy_binary_and_sidekicks(source)
        self._log("INFO", f"已从本地路径导入核心与同级运行库（共 {len(copied)} 个文件）：{source}")
        return self.status_snapshot()

    def extract_zip_to_bin(self, zip_path: Path) -> list[str]:
        """从官方压缩包提取主程序、CLI 工具以及同级目录全部动态运行库。"""
        extracted_names: list[str] = []
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = [info for info in zf.infolist() if not info.is_dir()]
            core_member = next(
                (info for info in members if PurePosixPath(info.filename).name.lower() == self._binary_name.lower()),
                None,
            )
            if core_member is None:
                raise ValueError(f"压缩包中未找到 {self._binary_name}")

            core_parent = PurePosixPath(core_member.filename).parent
            selected: list[zipfile.ZipInfo] = [core_member]
            for info in members:
                if info is core_member:
                    continue
                member_path = PurePosixPath(info.filename)
                if member_path.parent != core_parent:
                    continue
                low_name = member_path.name.lower()
                if low_name == self._cli_name.lower() or member_path.suffix.lower() in _WINDOWS_SIDEKICK_SUFFIXES:
                    selected.append(info)

            for info in selected:
                safe_name = PurePosixPath(info.filename).name
                if not safe_name or safe_name in {".", ".."} or "/" in safe_name or "\\" in safe_name:
                    continue
                low_name = safe_name.lower()
                if low_name == self._binary_name.lower():
                    target_name = self._binary_name
                elif low_name == self._cli_name.lower():
                    target_name = self._cli_name
                else:
                    target_name = safe_name
                target = self._bin_dir / target_name
                tmp_target = self._bin_dir / f".{target_name}.tmp"
                with zf.open(info, "r") as src, tmp_target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.replace(tmp_target, target)
                if target_name in {self._binary_name, self._cli_name}:
                    self._ensure_executable(target)
                extracted_names.append(target_name)

        missing = self.missing_runtime_files()
        if missing:
            raise ValueError(f"压缩包缺少必需运行文件：{', '.join(missing)}")
        return extracted_names

    def _copy_binary_and_sidekicks(self, binary_file: Path) -> list[str]:
        source_dir = binary_file.parent
        if os.name == "nt":
            missing_src = [
                name
                for name in _REQUIRED_WINDOWS_SIDEKICKS
                if self._find_case_insensitive_file(source_dir, name) is None
            ]
            if missing_src:
                raise ValueError(
                    f"同级目录缺少运行库 {', '.join(missing_src)}，请直接导入官方 .zip 压缩包或补齐同级 DLL 文件"
                )

        copied: list[str] = []
        target = self.binary_path
        tmp_target = self._bin_dir / f".{self._binary_name}.tmp"
        shutil.copy2(binary_file, tmp_target)
        os.replace(tmp_target, target)
        self._ensure_executable(target)
        copied.append(self._binary_name)

        cli_candidate = self._find_case_insensitive_file(source_dir, self._cli_name)
        if cli_candidate is not None and cli_candidate.is_file():
            cli_tmp = self._bin_dir / f".{self._cli_name}.tmp"
            shutil.copy2(cli_candidate, cli_tmp)
            os.replace(cli_tmp, self.cli_path)
            self._ensure_executable(self.cli_path)
            copied.append(self._cli_name)

        if os.name == "nt":
            for entry in source_dir.iterdir():
                if not entry.is_file():
                    continue
                if entry.suffix.lower() not in _WINDOWS_SIDEKICK_SUFFIXES:
                    continue
                dst = self._bin_dir / entry.name
                tmp_dst = self._bin_dir / f".{entry.name}.tmp"
                shutil.copy2(entry, tmp_dst)
                os.replace(tmp_dst, dst)
                copied.append(entry.name)
        return copied

    @staticmethod
    def _find_case_insensitive_file(directory: Path, filename: str) -> Path | None:
        if not directory.is_dir():
            return None
        direct = directory / filename
        if direct.is_file():
            return direct
        wanted = filename.lower()
        for entry in directory.iterdir():
            if entry.is_file() and entry.name.lower() == wanted:
                return entry
        return None

    @staticmethod
    def _ensure_executable(path: Path) -> None:
        if os.name != "nt":
            mode = path.stat().st_mode
            path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def _log(self, level: str, message: str) -> None:
        if self._log_cb is not None:
            self._log_cb(level, message)
