"""EasyTier 核心程序、CLI 工具与 Windows 运行库官方压缩包校验及完整性复核测试。"""

import os
import zipfile
from pathlib import Path

import pytest
from aiohttp import web

from plugin.storage import BridgeStateStore
from plugin.tunnel.binary_manager import EasyTierBinaryManager, sha256_file
from plugin.tunnel.process_guard import allocate_loopback_port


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
    data_dir = tmp_path / "data"
    runtime_dir = tmp_path / "runtime"
    probe_mgr = EasyTierBinaryManager(data_dir, runtime_dir, state_store=store)
    binary_name = probe_mgr.binary_path.name
    cli_name = probe_mgr.cli_path.name

    archive = tmp_path / probe_mgr.asset_name
    valid_sha = _build_mock_official_zip(archive, binary_name, cli_name)
    mgr = EasyTierBinaryManager(
        data_dir,
        runtime_dir,
        state_store=store,
        official_sha256sums={probe_mgr.asset_name: valid_sha},
    )

    try:
        assert mgr.bin_dir.is_relative_to(data_dir)
        assert mgr.cache_dir.is_relative_to(runtime_dir)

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
        assert not mgr.binary_path.exists()
        assert not mgr.cache_dir.exists()

        # 在 runtime_dir 放置历史残留项与运行期配置，导入前清理历史残留并保留 easytier_host.toml
        stale_dir = runtime_dir / "stale_cache"
        stale_dir.mkdir(parents=True, exist_ok=True)
        (stale_dir / "old.bin").write_bytes(b"STALE")
        active_toml = runtime_dir / "easytier_host.toml"
        active_toml.write_text("hostname = 'maibot-host'\n", encoding="utf-8")

        # 合法官方压缩包导入成功并持久化到 data_dir，同时清理 runtime_dir 历史残留与暂存目录
        snapshot = await mgr.import_local_path(str(archive))
        assert snapshot["installed"] is True
        assert snapshot["cli_installed"] is True
        assert snapshot["missing_runtime_files"] == []
        assert not (mgr.bin_dir.parent / "escape.dll").exists()
        assert mgr.binary_path.is_relative_to(data_dir)
        assert mgr.binary_path.read_bytes() == b"CORE_BIN_OFFICIAL"
        assert mgr.cli_path.read_bytes() == b"CLI_BIN_OFFICIAL"
        assert not stale_dir.exists()
        assert not mgr.cache_dir.exists()
        assert active_toml.is_file()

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
async def test_download_uses_runtime_cache_and_installs_into_data_dir(tmp_path: Path) -> None:
    store = BridgeStateStore(tmp_path / "state.sqlite3")
    data_dir = tmp_path / "data"
    runtime_dir = tmp_path / "runtime"
    probe_mgr = EasyTierBinaryManager(data_dir, runtime_dir, state_store=store)
    archive = tmp_path / probe_mgr.asset_name
    valid_sha = _build_mock_official_zip(archive, probe_mgr.binary_path.name, probe_mgr.cli_path.name)
    archive_bytes = archive.read_bytes()

    async def handle_zip(_request: web.Request) -> web.Response:
        return web.Response(body=archive_bytes, content_type="application/zip")

    app = web.Application()
    app.router.add_get(f"/{probe_mgr.asset_name}", handle_zip)
    runner = web.AppRunner(app)
    await runner.setup()
    port = allocate_loopback_port()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()

    mgr = EasyTierBinaryManager(
        data_dir,
        runtime_dir,
        state_store=store,
        official_sha256sums={probe_mgr.asset_name: valid_sha},
    )
    stale_dir = runtime_dir / "old_runtime_payload"
    stale_dir.mkdir(parents=True, exist_ok=True)
    (stale_dir / "leftover.tmp").write_bytes(b"LEFTOVER")
    active_toml = runtime_dir / "easytier_host.toml"
    active_toml.write_text("hostname = 'maibot-host'\n", encoding="utf-8")
    try:
        mgr.start_download_task(f"http://127.0.0.1:{port}/{probe_mgr.asset_name}")
        assert mgr._download_task is not None
        await mgr._download_task

        snapshot = mgr.status_snapshot()
        assert snapshot["installed"] is True
        assert snapshot["cli_installed"] is True
        assert snapshot["download"]["phase"] == "done"
        assert Path(snapshot["binary_path"]).is_relative_to(data_dir)
        assert not stale_dir.exists()
        assert not mgr.cache_dir.exists()
        assert active_toml.is_file()
        await mgr.verify_installed_integrity()
        assert await mgr.verify_cli_integrity() is True
    finally:
        await runner.cleanup()
        await store.close()


@pytest.mark.asyncio
async def test_incomplete_zip_does_not_pollute_data_dir_or_cache(tmp_path: Path) -> None:
    store = BridgeStateStore(tmp_path / "state.sqlite3")
    data_dir = tmp_path / "data"
    runtime_dir = tmp_path / "runtime"
    probe_mgr = EasyTierBinaryManager(data_dir, runtime_dir, state_store=store)
    incomplete_zip = tmp_path / "incomplete.zip"
    with zipfile.ZipFile(incomplete_zip, "w") as zf:
        zf.writestr("easytier-pkg/README.txt", b"NO_BINARY")
    incomplete_sha = sha256_file(incomplete_zip)

    mgr = EasyTierBinaryManager(
        data_dir,
        runtime_dir,
        state_store=store,
        official_sha256sums={probe_mgr.asset_name: incomplete_sha},
    )
    try:
        with pytest.raises(ValueError, match="未找到"):
            await mgr.import_local_path(str(incomplete_zip))
        assert list(mgr.bin_dir.iterdir()) == []
        assert not mgr.cache_dir.exists()
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_verify_installed_integrity_rejects_unmanifested_files(tmp_path: Path) -> None:
    store = BridgeStateStore(tmp_path / "state.sqlite3")
    data_dir = tmp_path / "data"
    runtime_dir = tmp_path / "runtime"
    mgr = EasyTierBinaryManager(data_dir, runtime_dir, state_store=store)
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
