import json
from pathlib import Path

import pytest

from substancepainter_mcp.install import install, uninstall


@pytest.fixture(autouse=True)
def painter_user_python(tmp_path, monkeypatch):
    path = tmp_path / "Documents/Adobe/Adobe Substance 3D Painter/python"
    monkeypatch.setattr("substancepainter_mcp.install.default_mesh_maps_python", lambda: path)
    return path


def test_install_includes_nested_workflows_and_preserves_user_edits(tmp_path, monkeypatch):
    monkeypatch.setenv("PAINTER_MCP_HOME", str(tmp_path / "state"))
    result = install()
    assert result["installed"]
    state = tmp_path / "state"
    schema = state / "modules/substancepainter_mcp/legacy/catalog.json"
    assert len(json.loads(schema.read_text("utf-8"))) == 79
    assert (state / "modules/substancepainter_mcp/licenses/SubstancePainterMCP-MIT.txt").is_file()
    startup = state / "python/startup/substancepainter_startup.py"
    assert "substancepainter_mcp.plugin" in startup.read_text("utf-8")
    window = state / "python/startup/substancepainter_window.py"
    assert "substancepainter_mcp.worker_window" in window.read_text("utf-8")
    startup.write_text("# custom startup\n", "utf-8")
    assert install()["installed"] is False
    assert startup.read_text("utf-8") == "# custom startup\n"
    result = install(replace_edited=True)
    assert result["installed"] and len(result["backups"]) == 1
    startup.write_text("# preserve\n", "utf-8")
    result = uninstall()
    assert str(startup) in result["preserved"]
    assert not schema.exists()
    assert not window.exists()


def test_toolbar_uses_shared_exporter_and_uninstalls_with_worker(tmp_path, monkeypatch,
                                                               painter_user_python):
    monkeypatch.setenv("PAINTER_MCP_HOME", str(tmp_path / "state"))
    result = install()
    toolbar = painter_user_python / "plugins/sp_mesh_maps.py"
    source = toolbar.read_text("utf-8")
    assert result["mesh_maps_python"] == str(painter_user_python.resolve())
    assert "substancepainter_mcp" not in source
    assert "sys.path" not in source
    assert "def build_export_config" in source
    assert "def resolve_archives" in source
    assert "def start_plugin" in source
    modules = tmp_path / "state/modules/substancepainter_mcp"
    assert "from .mesh_export import export_project_textures_data" in (
        modules / "mesh_maps_plugin.py").read_text("utf-8")
    assert (modules / "mesh_export.py").is_file()
    assert install()["installed"]
    assert toolbar.read_text("utf-8") == source
    assert str(toolbar) in uninstall()["removed"]
    assert not toolbar.exists()


def test_clipboard_plugin_is_standalone_managed_and_preserves_edits(tmp_path, monkeypatch,
                                                                   painter_user_python):
    monkeypatch.setenv("PAINTER_MCP_HOME", str(tmp_path / "state"))
    assert install()["installed"]
    plugin = painter_user_python / "plugins/sp_clipboard_texture.py"
    source = plugin.read_text("utf-8")
    assert '"Ctrl+Alt+V"' in source
    assert "resource.Usage.TEXTURE" in source
    assert "statusBar" not in source
    assert "substancepainter_mcp" not in source
    assert install()["installed"]
    plugin.write_text("# preserve user clipboard plugin\n", "utf-8")
    assert not install()["installed"]
    assert str(plugin) in uninstall()["preserved"]
    assert plugin.read_text("utf-8") == "# preserve user clipboard plugin\n"


def test_existing_toolbar_requires_backup_and_custom_path_survives_repair(tmp_path, monkeypatch):
    monkeypatch.setenv("PAINTER_MCP_HOME", str(tmp_path / "state"))
    user_python = tmp_path / "redirected Documents/Painter/python"
    toolbar = user_python / "plugins/sp_mesh_maps.py"
    toolbar.parent.mkdir(parents=True)
    toolbar.write_text("# existing user plugin\n", "utf-8")
    result = install(mesh_maps_python=user_python)
    assert not result["installed"]
    assert str(toolbar) in result["edited_files"]
    assert not (tmp_path / "state/installation.json").exists()
    result = install(mesh_maps_python=user_python, replace_edited=True)
    assert result["installed"]
    assert len(result["backups"]) == 1
    assert Path(result["backups"][0]).read_text("utf-8") == "# existing user plugin\n"
    assert install()["mesh_maps_python"] == str(user_python.resolve())
    toolbar.write_text("# locally edited toolbar\n", "utf-8")
    assert not install()["installed"]
    assert str(toolbar) in uninstall()["preserved"]
    assert toolbar.read_text("utf-8") == "# locally edited toolbar\n"
