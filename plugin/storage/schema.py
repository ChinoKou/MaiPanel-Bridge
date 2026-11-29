"""SQLite WAL 连接初始化、建表 DDL 脚本与表结构平滑迁移。"""

import os
import sqlite3
from pathlib import Path

SCHEMA_DDL_SCRIPT = """
CREATE TABLE IF NOT EXISTS bridge_identity (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    net_id_hex TEXT NOT NULL,
    net_secret_hex TEXT NOT NULL,
    cert_overlay_host TEXT NOT NULL DEFAULT '',
    cert_sni_host TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS bridge_settings (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    service_enabled INTEGER NOT NULL DEFAULT 0,
    overlay_ipv4 TEXT NOT NULL DEFAULT '10.168.126.1',
    proxy_port INTEGER NOT NULL DEFAULT 18443,
    sni_host TEXT NOT NULL DEFAULT 'bridge.maipanel.internal',
    upstream_url TEXT NOT NULL DEFAULT '',
    custom_mirror_url TEXT NOT NULL DEFAULT '',
    log_level TEXT NOT NULL DEFAULT 'INFO',
    nodes_poll_enabled INTEGER NOT NULL DEFAULT 1,
    nodes_poll_interval_minutes INTEGER NOT NULL DEFAULT 15,
    nodes_api_url TEXT NOT NULL DEFAULT 'https://ruixuan.online/uptime/easytierv2/api/nodes?page=1&per_page=100',
    flag_default_protocol TEXT NOT NULL DEFAULT 'tcp',
    flag_mtu INTEGER NOT NULL DEFAULT 1380,
    flag_latency_first INTEGER NOT NULL DEFAULT 0,
    flag_enable_ipv6 INTEGER NOT NULL DEFAULT 1,
    flag_multi_thread INTEGER NOT NULL DEFAULT 1,
    flag_enable_kcp_proxy INTEGER NOT NULL DEFAULT 0,
    flag_enable_quic_proxy INTEGER NOT NULL DEFAULT 0,
    flag_enable_udp_fec INTEGER NOT NULL DEFAULT 0,
    flag_enable_udp_fec_kcp INTEGER NOT NULL DEFAULT 0,
    flag_enable_udp_fec_quic INTEGER NOT NULL DEFAULT 0,
    flag_data_compress_algo TEXT NOT NULL DEFAULT 'None',
    flag_encryption_algorithm TEXT NOT NULL DEFAULT 'aes-gcm',
    flag_disable_p2p INTEGER NOT NULL DEFAULT 0,
    flag_disable_udp_hole_punching INTEGER NOT NULL DEFAULT 0,
    flag_disable_tcp_hole_punching INTEGER NOT NULL DEFAULT 0,
    flag_disable_sym_hole_punching INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS authorized_devices (
    device_id TEXT PRIMARY KEY,
    device_name TEXT NOT NULL,
    public_key_spki_b64 TEXT NOT NULL,
    created_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS authorized_devices_created_idx
    ON authorized_devices (created_at DESC);
CREATE TABLE IF NOT EXISTS configured_peers (
    address TEXT PRIMARY KEY,
    source TEXT NOT NULL CHECK (source IN ('public', 'custom')),
    sort_order INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS configured_peers_source_order_idx
    ON configured_peers (source, sort_order ASC);
CREATE TABLE IF NOT EXISTS public_nodes (
    address TEXT PRIMARY KEY,
    node_id INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    allow_relay INTEGER NOT NULL DEFAULT 0,
    is_online INTEGER NOT NULL DEFAULT 1,
    load_available INTEGER NOT NULL DEFAULT 0,
    current_connections INTEGER NOT NULL DEFAULT 0,
    max_connections INTEGER NOT NULL DEFAULT 0,
    uptime_24h REAL,
    uptime_30d REAL,
    tags TEXT NOT NULL DEFAULT '',
    secure_mode INTEGER NOT NULL DEFAULT 0,
    original_index INTEGER NOT NULL DEFAULT 0,
    response_time_ms INTEGER
);
CREATE INDEX IF NOT EXISTS public_nodes_order_idx
    ON public_nodes (original_index ASC);
CREATE TABLE IF NOT EXISTS public_node_sync_meta (
    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
    source TEXT NOT NULL DEFAULT 'seed' CHECK (source IN ('seed', 'live')),
    server_info TEXT NOT NULL DEFAULT '',
    fetched_at REAL NOT NULL DEFAULT 0.0,
    updated_at REAL NOT NULL
);
"""


def initialize_database_connection(database_path: Path) -> sqlite3.Connection:
    """打开 SQLite 数据库连接，启用 WAL 模式并初始化/迁移全部表结构。"""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path, timeout=30.0, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("PRAGMA busy_timeout=5000")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(SCHEMA_DDL_SCRIPT)

    cols = {str(row["name"]) for row in connection.execute("PRAGMA table_info(public_nodes)").fetchall()}
    if "response_time_ms" not in cols:
        connection.execute("ALTER TABLE public_nodes ADD COLUMN response_time_ms INTEGER")
    connection.commit()
    try:
        os.chmod(database_path, 0o600)
    except OSError:
        pass
    return connection
