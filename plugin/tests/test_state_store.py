"""SQLite WAL 关系型持久化状态、业务配置与公共节点目录存储测试。"""

import sqlite3
from pathlib import Path

import pytest

from plugin.core.config import BridgeSettings, TunnelFlags
from plugin.storage import AuthorizedDeviceRecord, BridgeStateStore, PublicNodeRow


@pytest.mark.asyncio
async def test_relational_tables_persist_and_support_device_management(tmp_path: Path) -> None:
    db_path = tmp_path / "maipanel_bridge.sqlite3"
    store = BridgeStateStore(db_path)

    identity = await store.load_or_create_identity(now=1000.0)
    assert len(identity.net_id_hex) == 32
    assert len(identity.net_secret_hex) == 64

    await store.save_identity_cert_binding(
        cert_overlay_host="10.168.126.1",
        cert_sni_host="bridge.maipanel.internal",
        now=1005.0,
    )

    dev1 = AuthorizedDeviceRecord(
        device_id="mp-001122334455",
        device_name="Pixel 9",
        public_key_spki_b64="AAAA",
        created_at=1010.0,
        last_seen_at=1010.0,
        revoked=False,
    )
    dev2 = AuthorizedDeviceRecord(
        device_id="mp-66778899aabb",
        device_name="V2329A",
        public_key_spki_b64="BBBB",
        created_at=1020.0,
        last_seen_at=1020.0,
        revoked=False,
    )
    await store.upsert_device(dev1)
    await store.upsert_device(dev2)
    await store.touch_device_last_seen(dev1.device_id, 1080.0)

    await store.save_peer_selection(
        selected_peers=["HTTPS://edge-a.example.invalid/", "tcp://relay-1.example.invalid:11010"],
        custom_peers=["wss://custom.example.invalid/"],
        now=1090.0,
    )

    custom_settings = BridgeSettings(
        service_enabled=True,
        proxy_port=19443,
        nodes_poll_interval_minutes=20,
        tunnel_flags=TunnelFlags(
            enable_kcp_proxy=True,
            enable_udp_fec=True,
            enable_udp_fec_kcp=True,
            data_compress_algo="Zstd",
            encryption_algorithm="chacha20",
            mtu=1320,
        ),
    )
    await store.save_settings(custom_settings, now=1095.0)
    assert (
        await store.seed_public_nodes_if_empty(
            nodes=[
                PublicNodeRow(
                    address="tcp://relay-1.example.invalid:11010",
                    node_id=1001,
                    name="tcp://relay-1.example.invalid:11010",
                    version="",
                    description="上海电信 / 可中转",
                    allow_relay=True,
                    is_online=True,
                    load_available=False,
                    current_connections=0,
                    max_connections=0,
                    uptime_24h=None,
                    uptime_30d=None,
                    tags="",
                    secure_mode=False,
                    original_index=0,
                )
            ],
            now=1095.5,
        )
        is True
    )
    # 表非空时不覆盖
    assert await store.seed_public_nodes_if_empty(nodes=[], now=1095.6) is False

    await store.replace_public_nodes(
        nodes=[
            PublicNodeRow(
                address="https://edge-a.example.invalid",
                node_id=3,
                name="https://edge-a.example.invalid",
                version="2.7.1",
                description="云南联通",
                allow_relay=True,
                is_online=True,
                load_available=True,
                current_connections=12,
                max_connections=200,
                uptime_24h=99.8,
                uptime_30d=99.2,
                tags="国内 官方",
                secure_mode=False,
                original_index=0,
                response_time_ms=49,
            )
        ],
        server_info="测试节点源",
        fetched_at=1096.0,
        now=1096.0,
    )
    await store.close()

    with pytest.raises(RuntimeError, match="已关闭"):
        await store.list_devices()

    # 校验所有数据表均以关系型行与独立列存储，不含整坨 JSON 列
    raw_conn = sqlite3.connect(db_path)
    try:
        peer_rows = raw_conn.execute(
            "SELECT address, source, sort_order FROM configured_peers ORDER BY source, sort_order"
        ).fetchall()
        assert peer_rows == [
            ("wss://custom.example.invalid", "custom", 0),
            ("https://edge-a.example.invalid", "public", 0),
            ("tcp://relay-1.example.invalid:11010", "public", 1),
        ]
        node_rows = raw_conn.execute(
            "SELECT address, uptime_24h, uptime_30d, tags, response_time_ms FROM public_nodes"
        ).fetchall()
        assert node_rows == [("https://edge-a.example.invalid", 99.8, 99.2, "国内 官方", 49)]
        setting_row = raw_conn.execute(
            "SELECT service_enabled, proxy_port, flag_mtu, flag_enable_kcp_proxy FROM bridge_settings"
        ).fetchone()
        assert setting_row == (1, 19443, 1320, 1)
    finally:
        raw_conn.close()

    reopened = BridgeStateStore(db_path)
    try:
        reloaded_identity = await reopened.load_or_create_identity()
        assert reloaded_identity.net_id_hex == identity.net_id_hex
        assert reloaded_identity.net_secret_hex == identity.net_secret_hex
        assert reloaded_identity.cert_overlay_host == "10.168.126.1"
        assert reloaded_identity.cert_sni_host == "bridge.maipanel.internal"

        devices = await reopened.list_devices()
        assert [d.device_id for d in devices] == [dev2.device_id, dev1.device_id]
        assert devices[1].last_seen_at == 1080.0

        # 重命名与双向授权开关
        assert await reopened.rename_device(dev1.device_id, "主力手机") is True
        assert await reopened.set_device_authorized(dev1.device_id, False) is True
        after_disable = {d.device_id: d for d in await reopened.list_devices()}
        assert after_disable[dev1.device_id].device_name == "主力手机"
        assert after_disable[dev1.device_id].revoked is True

        assert await reopened.set_device_authorized(dev1.device_id, True) is True
        after_enable = {d.device_id: d for d in await reopened.list_devices()}
        assert after_enable[dev1.device_id].revoked is False

        # 批量删除
        assert await reopened.remove_devices([dev1.device_id, dev2.device_id]) == 2
        assert await reopened.list_devices() == []

        peers = await reopened.load_peer_selection()
        assert peers is not None
        assert peers.selected_peers == ["https://edge-a.example.invalid", "tcp://relay-1.example.invalid:11010"]
        assert peers.custom_peers == ["wss://custom.example.invalid"]

        empty = await reopened.save_peer_selection([], [])
        assert empty.selected_peers == [] and empty.custom_peers == []
        assert await reopened.load_peer_selection() is None

        loaded_settings = await reopened.load_settings()
        assert loaded_settings.service_enabled is True
        assert loaded_settings.proxy_port == 19443
        assert loaded_settings.nodes_poll_interval_minutes == 20
        assert loaded_settings.tunnel_flags.enable_kcp_proxy is True
        assert loaded_settings.tunnel_flags.enable_udp_fec is True
        assert loaded_settings.tunnel_flags.data_compress_algo == "Zstd"
        assert loaded_settings.tunnel_flags.encryption_algorithm == "chacha20"
        assert loaded_settings.tunnel_flags.mtu == 1320

        snapshot = await reopened.load_public_nodes()
        assert snapshot is not None
        assert snapshot.source == "live"
        assert snapshot.server_info == "测试节点源"
        assert snapshot.fetched_at == 1096.0
        assert len(snapshot.nodes) == 1
        assert snapshot.nodes[0].uptime_24h == 99.8
        assert snapshot.nodes[0].uptime_30d == 99.2
    finally:
        await reopened.close()
