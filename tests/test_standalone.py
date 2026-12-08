import ast
from pathlib import Path

from substancepainter_mcp.standalone import export_plugin_source, write_plugins


def test_distributed_plugins_match_the_current_sources(tmp_path):
    write_plugins(tmp_path)
    distribution = Path(__file__).resolve().parents[1] / "plugins"
    for name in ("sp_mesh_maps.py", "sp_clipboard_texture.py"):
        source = (tmp_path / name).read_text("utf-8")
        assert source == (distribution / name).read_text("utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert node.level == 0
                assert not (node.module or "").startswith(("mcp", "substancepainter_mcp"))
            elif isinstance(node, ast.Import):
                assert all(not alias.name.startswith(("mcp", "substancepainter_mcp"))
                           for alias in node.names)
        assert "sys.path" not in source


def test_export_plugin_contains_its_dcc_and_sp_default_path_implementations():
    source = export_plugin_source()
    assert "def _parse(" in source
    assert "RepoDescriptionParser.exe" in source
    assert "sp_export.get_default_export_path()" in source
    assert "def _is_black(" in source
    assert "def _preserve_diffuse_alpha(" in source
