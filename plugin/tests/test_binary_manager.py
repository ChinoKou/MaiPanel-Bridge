"""EasyTier 核心程序、CLI 工具与 Windows 同级运行库完整提取测试。"""

import os
import zipfile
from pathlib import Path

import pytest

from plugin.tunnel.binary_manager import EasyTierBinaryManager


def test_extract_zip_preserves_cli_and_windows_sidekick_dlls(tmp_path: Path) -> None:
    runtime_dir = tmp_path / "runtime"
    mgr = EasyTierBinaryManager(runtime_dir)
    binary_name = mgr.binary_path.name
    cli_name = mgr.cli_path.name

    archive = tmp_path / "mock_easytier.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(f"easytier-windows-x86_64/{binary_name}", b"CORE_BIN")
        zf.writestr(f"easytier-windows-x86_64/{cli_name}", b"CLI_BIN")
        zf.writestr("easytier-windows-x86_64/Packet.dll", b"PACKET_DLL")
        zf.writestr("easytier-windows-x86_64/wintun.dll", b"WINTUN_DLL")
        zf.writestr("easytier-windows-x86_64/WinDivert64.sys", b"WINDIVERT_SYS")
        zf.writestr("../escape.dll", b"EVIL")

    extracted = mgr.extract_zip_to_bin(archive)
    assert binary_name in extracted
    assert cli_name in extracted
    assert "Packet.dll" in extracted
    assert "wintun.dll" in extracted
    assert "WinDivert64.sys" in extracted
    assert not (mgr.bin_dir.parent / "escape.dll").exists()
    assert mgr.is_installed() is True
    assert mgr.is_cli_installed() is True
    assert mgr.cli_path.read_bytes() == b"CLI_BIN"
    assert (mgr.bin_dir / "Packet.dll").read_bytes() == b"PACKET_DLL"


def test_import_rejects_unverified_zip_and_accepts_directory_with_cli_and_dlls(tmp_path: Path) -> None:
    runtime_dir = tmp_path / "runtime"
    mgr = EasyTierBinaryManager(runtime_dir)
    binary_name = mgr.binary_path.name
    cli_name = mgr.cli_path.name

    fake_zip = tmp_path / "fake.zip"
    with zipfile.ZipFile(fake_zip, "w") as zf:
        zf.writestr(f"pkg/{binary_name}", b"FAKE")
    with pytest.raises(ValueError, match="官方校验清单"):
        mgr.import_local_path(str(fake_zip))

    local_dir = tmp_path / "unpacked"
    local_dir.mkdir()
    (local_dir / binary_name).write_bytes(b"LOCAL_CORE")
    (local_dir / cli_name).write_bytes(b"LOCAL_CLI")
    if os.name == "nt":
        with pytest.raises(ValueError, match="Packet.dll"):
            mgr.import_local_path(str(local_dir / binary_name))
        (local_dir / "Packet.dll").write_bytes(b"LOCAL_PACKET")
        (local_dir / "wintun.dll").write_bytes(b"LOCAL_WINTUN")

    snapshot = mgr.import_local_path(str(local_dir))
    assert snapshot["installed"] is True
    assert snapshot["cli_installed"] is True
    assert snapshot["missing_runtime_files"] == []
    assert mgr.binary_path.read_bytes() == b"LOCAL_CORE"
    assert mgr.cli_path.read_bytes() == b"LOCAL_CLI"
    if os.name == "nt":
        assert (mgr.bin_dir / "Packet.dll").read_bytes() == b"LOCAL_PACKET"
        (mgr.bin_dir / "Packet.dll").unlink()
        assert mgr.is_installed() is False
        assert "Packet.dll" in mgr.missing_runtime_files()
