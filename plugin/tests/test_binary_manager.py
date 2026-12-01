"""EasyTier 核心程序、CLI 工具与 Windows 运行库官方压缩包校验及完整性复核测试。"""

import os
import zipfile
from pathlib import Path

import pytest

from plugin.storage import BridgeStateStore
from plugin.tunnel.binary_manager import EasyTierBinaryManager, sha256_file


def _build_mock_official_zip(archive_path: Path, binary_name: str, cli_name: str) -> str:
    with zipfile.ZipFile(archive_path, "w") as zf:
        zf.writestr(f"easytier-pkg/{binary_name}", b"CORE_BIN_OFFICIAL")
        zf.writestr(f"easytier-pkg/{cli_name}", b"CLI_BIN_OFFICIAL")
        zf.writestr("easytier-pkg/Packet.dll", b"PACKET_DLL_OFFICIAL")
        zf.writestr("easytier-pkg/wintun.dll", b"WINTUN_DLL_OFFICIAL")
        zf.writestr("easytier-pkg/WinDivert64.sys", b"WINDIVERT_SYS_OFFICIAL")
        zf.writestr("../escape.dll", b"EVIL_ESCAPE")
    return sha256_file(archive_path)


@pytest.mark.asyncio
async def test_import_only_accepts_verified_official_zip_and_records_manifest(tmp_path: Path) -> None:
    store = BridgeStateStore(tmp_path / "state.sqlite3")
    runtime_dir = tmp_path / "runtime"
    probe_mgr = EasyTierBinaryManager(runtime_dir, state_store=store)
    binary_name = probe_mgr.binary_path.name
    cli_name = probe_mgr.cli_path.name

    archive = tmp_path / probe_mgr.asset_name
    valid_sha = _build_mock_official_zip(archive, binary_name, cli_name)
    mgr = EasyTierBinaryManager(
        runtime_dir,
        state_store=store,
        official_sha256sums={probe_mgr.asset_name: valid_sha},
    )

    try:
        # 拒绝目录导入
        local_dir = tmp_path / "unpacked"
        local_dir.mkdir()
        (local_dir / binary_name).write_bytes(b"RAW_CORE")
        with pytest.raises(ValueError, match=r"\.zip"):
            await mgr.import_local_path(str(local_dir))

        # 拒绝裸可执行文件导入
        with pytest.raises(ValueError, match=r"\.zip"):
            await mgr.import_local_path(str(local_dir / binary_name))

        # 拒绝哈希不匹配的压缩包
        bad_zip = tmp_path / "tampered.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr(f"pkg/{binary_name}", b"FAKE")
        with pytest.raises(ValueError, match="官方校验清单"):
            await mgr.import_local_path(str(bad_zip))

        # 合法官方压缩包导入成功并持久化完整性清单
        snapshot = await mgr.import_local_path(str(archive))
        assert snapshot["installed"] is True
        assert snapshot["cli_installed"] is True
        assert snapshot["missing_runtime_files"] == []
        assert not (mgr.bin_dir.parent / "escape.dll").exists()
        assert mgr.binary_path.read_bytes() == b"CORE_BIN_OFFICIAL"
        assert mgr.cli_path.read_bytes() == b"CLI_BIN_OFFICIAL"

        await mgr.verify_installed_integrity()
        assert await mgr.verify_cli_integrity() is True

        # 篡改磁盘上核心程序后，执行前校验拒绝启动
        mgr.binary_path.write_bytes(b"TAMPERED_CORE")
        with pytest.raises(RuntimeError, match="摘要不匹配"):
            await mgr.verify_installed_integrity()

        # 恢复核心程序并篡改 CLI 后，CLI 遥测校验返回 False，整包完整性校验失败
        mgr.binary_path.write_bytes(b"CORE_BIN_OFFICIAL")
        mgr.cli_path.write_bytes(b"TAMPERED_CLI")
        assert await mgr.verify_cli_integrity() is False
        with pytest.raises(RuntimeError, match="摘要不匹配"):
            await mgr.verify_installed_integrity()

        # Windows 下篡改运行库 Packet.dll 同样被拒绝
        if os.name == "nt":
            mgr.cli_path.write_bytes(b"CLI_BIN_OFFICIAL")
            await mgr.verify_installed_integrity()
            (mgr.bin_dir / "Packet.dll").write_bytes(b"TAMPERED_PACKET")
            with pytest.raises(RuntimeError, match="摘要不匹配"):
                await mgr.verify_installed_integrity()
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_verify_installed_integrity_rejects_unmanifested_files(tmp_path: Path) -> None:
    store = BridgeStateStore(tmp_path / "state.sqlite3")
    runtime_dir = tmp_path / "runtime"
    mgr = EasyTierBinaryManager(runtime_dir, state_store=store)
    try:
        mgr.binary_path.write_bytes(b"UNTRACKED_CORE")
        mgr.cli_path.write_bytes(b"UNTRACKED_CLI")
        if os.name == "nt":
            (mgr.bin_dir / "Packet.dll").write_bytes(b"UNTRACKED_PACKET")
        with pytest.raises(RuntimeError, match="完整性清单"):
            await mgr.verify_installed_integrity()
        assert await mgr.verify_cli_integrity() is False
    finally:
        await store.close()
