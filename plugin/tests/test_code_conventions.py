"""插件工程结构、Python 3.12 语法、分层边界与静态资产守卫测试。"""

import ast
import importlib.util
import json
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = PLUGIN_ROOT.parent

PRODUCTION_SUBPACKAGES: tuple[str, ...] = ("core", "codec", "storage", "security", "tunnel", "gateway")


def _iter_production_python_files() -> list[Path]:
    files: list[Path] = [PLUGIN_ROOT / "__init__.py", PLUGIN_ROOT / "main.py"]
    for pkg in PRODUCTION_SUBPACKAGES:
        files.extend(sorted((PLUGIN_ROOT / pkg).rglob("*.py")))
    return files


def test_no_future_annotations_or_top_level_package_imports_in_production() -> None:
    production_files = _iter_production_python_files()
    test_files = sorted((PLUGIN_ROOT / "tests").rglob("*.py"))
    all_python_files = [REPO_ROOT / "plugin.py", *production_files, *test_files]

    for path in all_python_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "__future__":
                names = {alias.name for alias in node.names}
                assert "annotations" not in names, f"禁止使用 future annotations：{path}"

    forbidden_prefixes = ("src", "plugin", *PRODUCTION_SUBPACKAGES)
    for path in production_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                mod = node.module or ""
                for prefix in forbidden_prefixes:
                    if mod == prefix or mod.startswith(f"{prefix}."):
                        raise AssertionError(f"生产代码禁止顶层绝对包导入 ({mod})，请使用相对导入：{path}")
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for prefix in forbidden_prefixes:
                        if alias.name == prefix or alias.name.startswith(f"{prefix}."):
                            raise AssertionError(f"生产代码禁止顶层绝对包导入 ({alias.name})，请使用相对导入：{path}")


def test_root_plugin_entrypoint_forwards_to_plugin_main() -> None:
    root_entry = (REPO_ROOT / "plugin.py").read_text(encoding="utf-8")
    assert "from .plugin.main import create_plugin" in root_entry
    assert (PLUGIN_ROOT / "pyproject.toml").is_file()
    assert (PLUGIN_ROOT / "uv.lock").is_file()
    assert (PLUGIN_ROOT / ".python-version").is_file()
    assert (PLUGIN_ROOT / ".gitignore").is_file()
    assert not (REPO_ROOT / "pyproject.toml").exists()
    assert not (REPO_ROOT / "src").exists()

    module_name = "_maibot_plugin_chinokou_maipanel_bridge_test"
    spec = importlib.util.spec_from_file_location(
        module_name,
        str(REPO_ROOT / "plugin.py"),
        submodule_search_locations=[str(REPO_ROOT)],
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
        factory = getattr(module, "create_plugin", None)
        assert callable(factory)
        instance = factory()
        assert instance.__class__.__name__ == "MaiPanelBridgePlugin"
    finally:
        for loaded_name in list(sys.modules):
            if loaded_name == module_name or loaded_name.startswith(f"{module_name}."):
                sys.modules.pop(loaded_name, None)


def test_manifest_icon_and_no_changelog() -> None:
    assert not (REPO_ROOT / "CHANGELOG.md").exists()
    manifest = json.loads((REPO_ROOT / "_manifest.json").read_text(encoding="utf-8"))
    assert "changelog" not in manifest
    assert manifest["i18n"]["default_locale"] == "zh-CN"

    icon_svg = (REPO_ROOT / "assets" / "icon.svg").read_text(encoding="utf-8")
    assert 'viewBox="18 18 72 72"' in icon_svg
    assert "#F68E2C" in icon_svg and "#83C83E" in icon_svg


def test_built_webui_fragment_matches_maibot_csp() -> None:
    assert (REPO_ROOT / "frontend" / "package.json").is_file()
    assert (REPO_ROOT / "frontend" / "bun.lock").is_file()
    html_path = REPO_ROOT / "assets" / "webui.html"
    assert html_path.is_file()
    webui_manifest = (REPO_ROOT / "webui.json").read_text(encoding="utf-8")
    assert '"entry": "assets/webui.html"' in webui_manifest
    raw = html_path.read_text(encoding="utf-8")
    assert len(raw.encode("utf-8")) < 2 * 1024 * 1024
    assert '<div id="root"></div>' in raw
    assert "<style" in raw
    assert '<script type="module"' in raw
    lowered = raw.lower()
    assert "<!doctype" not in lowered
    assert "<html" not in lowered
    assert "<head" not in lowered
    assert "<body" not in lowered
    assert "<link " not in lowered
    assert "<script src=" not in lowered


def test_root_third_party_notices_covers_bundled_assets_and_easytier() -> None:
    from plugin.tunnel.binary_manager import EASYTIER_VERSION

    notices_path = REPO_ROOT / "THIRD_PARTY_NOTICES.md"
    assert notices_path.is_file()
    notices = notices_path.read_text(encoding="utf-8")

    assert "麦麦形象" in notices
    assert "https://github.com/Mai-with-u/MaiBot" in notices
    assert "EasyTier" in notices
    assert EASYTIER_VERSION in notices
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in notices

    package_json = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    for dep_name in package_json["dependencies"]:
        assert dep_name in notices, f"THIRD_PARTY_NOTICES.md 缺少打包前端依赖：{dep_name}"
    assert "tailwindcss" in notices

    node_modules = REPO_ROOT / "frontend" / "node_modules"
    if node_modules.is_dir():
        bundled_packages = (
            "react",
            "react-dom",
            "scheduler",
            "motion",
            "framer-motion",
            "motion-dom",
            "motion-utils",
            "tslib",
            "lucide-react",
            "tailwindcss",
        )
        normalized_notices = notices.replace("\r\n", "\n")
        for pkg in bundled_packages:
            pkg_dir = node_modules / pkg
            license_files = sorted(p for p in pkg_dir.iterdir() if p.is_file() and "license" in p.name.lower())
            assert license_files, f"未找到 {pkg} 的上游许可文件"
            upstream_text = license_files[0].read_text(encoding="utf-8").replace("\r\n", "\n").strip()
            assert upstream_text in normalized_notices, f"THIRD_PARTY_NOTICES.md 中 {pkg} 许可正文与上游原文不一致"
