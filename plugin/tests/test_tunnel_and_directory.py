"""国内节点目录解析轮询、EasyTier TOML 生成、CLI 遥测与脱敏日志测试。"""

import asyncio
from pathlib import Path

import pytest

from plugin.core.config import BridgeSettings, TunnelFlags
from plugin.core.logging import RedactedLogRing
from plugin.storage import BridgeStateStore
from plugin.tunnel import (
    EasyTierNodeDirectory,
    build_host_easytier_toml,
    parse_cli_telemetry,
    parse_domestic_easytier_nodes,
    sort_nodes,
)


def test_domestic_node_filtering_and_relay_priority_sorting() -> None:
    payload = {
        "data": {
            "groups": [
                {"name": "国内", "node_ids": [1, 2, 3, 5]},
                {"name": "海外", "node_ids": [4]},
            ],
            "nodes": {
                "items": [
                    {
                        "id": 5,
                        "name": "cn-no-relay-first",
                        "address": "tcp://cn5.example.invalid:11010",
                        "monitor_type": "easytier",
                        "version": "2.7.1",
                        "is_online": True,
                        "load_available": True,
                        "current_connections": 1,
                        "max_connections": 100,
                        "allow_relay": False,
                    },
                    {
                        "id": 1,
                        "name": "https://edge-a.example.invalid/",
                        "address": "https://edge-a.example.invalid/",
                        "monitor_type": "easytier",
                        "version": None,
                        "description": None,
                        "tags": None,
                        "is_online": True,
                        "load_available": False,
                        "allow_relay": True,
                    },
                    {
                        "id": 2,
                        "name": "cn-relay-second",
                        "address": "tcp://cn2.example.invalid:11010",
                        "monitor_type": "easytier",
                        "version": "2.7.1",
                        "is_online": True,
                        "load_available": True,
                        "current_connections": 10,
                        "max_connections": 100,
                        "last_response_time": 19,
                        "uptime_percentage_24h": 99.5,
                        "uptime_percentage_30d": 98.7,
                        "tags": "国内 电信",
                        "allow_relay": True,
                    },
                    {
                        "id": 3,
                        "name": "cn-http-console",
                        "address": "https://console.example.invalid",
                        "monitor_type": "http",
                        "version": None,
                        "is_online": True,
                    },
                    {
                        "id": 4,
                        "name": "overseas",
                        "address": "tcp://overseas.example.invalid:11010",
                        "monitor_type": "easytier",
                        "is_online": True,
                    },
                ]
            },
        }
    }
    nodes = parse_domestic_easytier_nodes(payload)
    assert [n.id for n in nodes] == [1, 2, 5]
    assert nodes[0].address == "https://edge-a.example.invalid"
    d0 = nodes[0].to_dict()
    assert d0["protocol"] == "https"
    assert d0["host_display"] == "edge-a.example.invalid"
    assert d0["response_time_ms"] is None
    assert d0["uptime_24h"] is None
    assert d0["uptime_30d"] is None
    d1 = nodes[1].to_dict()
    assert d1["response_time_ms"] == 19
    assert d1["uptime_24h"] == 99.5
    assert d1["uptime_30d"] == 98.7
    assert d1["tags"] == ["国内", "电信"]
    assert [n.id for n in sort_nodes(nodes)] == [1, 2, 5]


@pytest.mark.asyncio
async def test_node_directory_seeds_db_and_replaces_on_live_sync(tmp_path: Path) -> None:
    store = BridgeStateStore(tmp_path / "nodes.sqlite3")
    attempts = 0

    async def always_fail(_url: str) -> object:
        nonlocal attempts
        attempts += 1
        raise RuntimeError("upstream down")

    directory = EasyTierNodeDirectory(fetcher=always_fail, retry_delay_seconds=0.01)
    try:
        await directory.initialize(store)
        initial = directory.get_cached_nodes()
        assert initial["source"] == "seed"
        assert initial["total"] >= 5
        assert all(node["uptime_24h"] is None and node["uptime_30d"] is None for node in initial["nodes"])

        ok = await directory.run_poll_cycle()
        assert ok is False
        assert attempts == 3
        after_fail = directory.get_cached_nodes()
        assert after_fail["source"] == "seed"
        assert after_fail["total"] >= 5
        assert after_fail["poll"]["retry_count"] == 2
        assert after_fail["poll"]["retry_delay_seconds"] == 30

        async def live_ok(_url: str) -> object:
            return {
                "data": {
                    "server_info": "测试目录",
                    "groups": [{"name": "国内", "node_ids": [10]}],
                    "nodes": {
                        "items": [
                            {
                                "id": 10,
                                "name": "wss://live.example.invalid/",
                                "address": "wss://live.example.invalid/",
                                "monitor_type": "easytier",
                                "allow_relay": True,
                                "is_online": True,
                                "last_response_time": 42,
                                "uptime_percentage_24h": 100.0,
                                "uptime_percentage_30d": 99.4,
                                "tags": "国内 自建",
                            }
                        ]
                    },
                }
            }

        live_dir = EasyTierNodeDirectory(fetcher=live_ok, retry_delay_seconds=0.01)
        await live_dir.initialize(store)
        assert await live_dir.run_poll_cycle() is True
        live_snap = live_dir.get_cached_nodes()
        assert live_snap["source"] == "live"
        assert len(live_snap["nodes"]) == 1
        assert live_snap["nodes"][0]["address"] == "wss://live.example.invalid"
        assert live_snap["nodes"][0]["response_time_ms"] == 42
        assert live_snap["nodes"][0]["uptime_24h"] == 100.0
        assert live_snap["nodes"][0]["uptime_30d"] == 99.4
        assert live_snap["nodes"][0]["tags"] == ["国内", "自建"]

        reopened_dir = EasyTierNodeDirectory(fetcher=always_fail, retry_delay_seconds=0.01)
        await reopened_dir.initialize(store)
        restored = reopened_dir.get_cached_nodes()
        assert restored["source"] == "cache"
        assert len(restored["nodes"]) == 1
        assert restored["nodes"][0]["address"] == "wss://live.example.invalid"
        assert restored["nodes"][0]["response_time_ms"] == 42
        assert restored["nodes"][0]["uptime_30d"] == 99.4
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_node_directory_disables_auto_polling_by_default(tmp_path: Path) -> None:
    assert BridgeSettings().nodes_poll_enabled is False

    store = BridgeStateStore(tmp_path / "default_poll.sqlite3")
    fetch_calls = 0

    async def counting_fetch(_url: str) -> object:
        nonlocal fetch_calls
        fetch_calls += 1
        return {
            "data": {
                "server_info": "测试目录",
                "groups": [{"name": "国内", "node_ids": [10]}],
                "nodes": {
                    "items": [
                        {
                            "id": 10,
                            "name": "wss://opt-in.example.invalid/",
                            "address": "wss://opt-in.example.invalid/",
                            "monitor_type": "easytier",
                            "allow_relay": True,
                            "is_online": True,
                        }
                    ]
                },
            }
        }

    directory = EasyTierNodeDirectory(fetcher=counting_fetch, retry_delay_seconds=0.01)
    try:
        await directory.initialize(store)
        assert directory.poll_status_dict()["enabled"] is False
        directory.start_polling()
        await asyncio.sleep(0.05)
        assert fetch_calls == 0

        directory.update_poll_config(poll_enabled=True, poll_interval_minutes=15, api_url="")
        for _ in range(20):
            if fetch_calls >= 1:
                break
            await asyncio.sleep(0.02)
        assert fetch_calls >= 1
        assert directory.get_cached_nodes()["source"] == "live"
    finally:
        await directory.stop_polling()
        await store.close()


def test_toml_flags_cli_telemetry_and_log_redaction() -> None:
    flags = TunnelFlags(
        enable_kcp_proxy=True,
        enable_quic_proxy=True,
        enable_udp_fec=True,
        enable_udp_fec_kcp=True,
        enable_udp_fec_quic=True,
        data_compress_algo="Zstd",
        encryption_algorithm="chacha20",
        mtu=1320,
    )
    toml_text = build_host_easytier_toml(
        network_name="maipanel-0123456789abcdef0123456789abcdef",
        network_secret="secret_abc",
        peers=["https://edge-a.example.invalid/"],
        overlay_ipv4="10.168.126.1",
        proxy_port=18443,
        tunnel_flags=flags,
    )
    assert 'uri = "https://edge-a.example.invalid"' in toml_text
    assert '"tcp://0.0.0.0:0"' in toml_text
    assert '"udp://0.0.0.0:0"' in toml_text
    assert '"quic://0.0.0.0:0"' in toml_text
    assert '"ws://0.0.0.0:0"' in toml_text
    assert "no_tun = true" in toml_text
    assert "enable_encryption = true" in toml_text
    assert "private_mode = true" in toml_text
    assert "enable_kcp_proxy = true" in toml_text
    assert "enable_quic_proxy = true" in toml_text
    assert "enable_udp_fec = true" in toml_text
    assert 'data_compress_algo = "Zstd"' in toml_text
    assert 'encryption_algorithm = "chacha20"' in toml_text
    assert "mtu = 1320" in toml_text
    assert "default_action = 2" in toml_text
    assert 'ports = ["18443"]' in toml_text

    telemetry = parse_cli_telemetry(
        node_payload={
            "ipv4_addr": "10.168.126.1/24",
            "hostname": "maibot-host",
            "version": "2.7.1",
            "stun_info": {"udp_nat_type": 3, "tcp_nat_type": 5},
        },
        peer_payload=[
            {"ipv4": "10.168.126.1", "hostname": "maibot-host", "cost": "Local", "nat_type": "FullCone"},
            {
                "ipv4": "",
                "hostname": "PublicServer_Relay1",
                "cost": "p2p",
                "lat_ms": "18.40",
                "tunnel_proto": "tcp",
            },
            {
                "ipv4": "10.168.126.2",
                "hostname": "Pixel9",
                "cost": "p2p",
                "lat_ms": "24.10",
                "loss_rate": "0.0%",
                "rx_bytes": "1.2 MB",
                "tx_bytes": "3.4 MB",
                "tunnel_proto": "udp",
                "nat_type": "PortRestricted",
                "version": "2.7.1",
            },
        ],
        connector_payload=[
            {"url": {"url": "tcp://relay-1.example.invalid:11010"}},
            {"url": {"url": "wss://edge-c.example.invalid"}, "status": 2},
        ],
        uptime_seconds=120.5,
        rpc_port=15888,
        cli_available=True,
    )
    assert telemetry["available"] is True
    assert telemetry["udp_nat_type"] == "FullCone"
    assert telemetry["connectors"][0]["status"] == "connected"
    assert telemetry["connectors"][1]["status"] == "connecting"
    assert telemetry["summary"]["connected_connectors"] == 1
    assert telemetry["summary"]["total_connectors"] == 2
    assert telemetry["summary"]["connected_clients"] == 1
    assert telemetry["summary"]["p2p_clients"] == 1

    ring = RedactedLogRing(maxlen=3)
    ring.add("INFO", 'network_secret = "topsecret" maibot_session=abc123 X-MaiPanel-Signature: sigxyz')
    ring.add("ERROR", "fatal-error-1")
    for idx in range(5):
        ring.add("WARN", f"warn-flood-{idx}")
    info_entries = ring.query("INFO")
    error_entries = ring.query("ERROR")
    warn_entries = ring.query("WARN")
    all_entries = ring.query("ALL")
    msg = info_entries[0]["message"]
    assert "topsecret" not in msg and "abc123" not in msg and "sigxyz" not in msg
    assert len(info_entries) == 1
    assert len(error_entries) == 1 and error_entries[0]["message"] == "fatal-error-1"
    assert [entry["message"] for entry in warn_entries] == ["warn-flood-2", "warn-flood-3", "warn-flood-4"]
    assert [entry["level"] for entry in all_entries] == ["INFO", "ERROR", "WARN", "WARN", "WARN"]
