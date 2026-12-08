"""Build portable Painter plugins from the same sources used by the package."""

import ast
from pathlib import Path


def export_plugin_source():
    package = Path(__file__).parent
    parts = ['"""Standalone ATOM texture exporter for Substance 3D Painter."""\n']
    for name in ("archive.py", "mesh_export.py", "mesh_maps_plugin.py"):
        source = (package / name).read_text("utf-8")
        tree = ast.parse(source)
        excluded = set()
        for index, node in enumerate(tree.body):
            if ((isinstance(node, ast.ImportFrom) and node.level)
                    or (index == 0 and isinstance(node, ast.Expr)
                        and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str))):
                excluded.update(range(node.lineno, node.end_lineno + 1))
        parts.append("\n".join(line for number, line in enumerate(source.splitlines(), 1)
                               if number not in excluded).strip())
    return "\n\n".join(parts) + "\n"


def write_plugins(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "sp_mesh_maps.py").write_text(export_plugin_source(), "utf-8", newline="\n")
    clipboard = Path(__file__).with_name("clipboard_texture.py").read_text("utf-8")
    (directory / "sp_clipboard_texture.py").write_text(clipboard, "utf-8", newline="\n")


if __name__ == "__main__":
    import sys

    write_plugins(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[2] / "plugins")
