import importlib.util
import sys
from enum import Enum
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import substancepainter_mcp


class Status(Enum):
    Success = 1
    Cancelled = 2


@pytest.fixture
def exporter(tmp_path, monkeypatch):
    project_path = tmp_path / "Source/_SPFile/project.spp"
    textures = [SimpleNamespace(
        name=name, has_uv_tiles=lambda: False, is_layered_material=lambda: False,
        get_mesh_map_resource=lambda usage: object()) for name in ("Asset_01a", "Other_01a")]
    project = ModuleType("substance_painter.project")
    project.is_open = lambda: True
    project.is_busy = lambda: False
    project.file_path = lambda: str(project_path)
    texture_module = ModuleType("substance_painter.textureset")
    texture_module.MeshMapUsage = SimpleNamespace(Normal="Normal", AO="AO", Curvature="Curvature")
    texture_module.all_texture_sets = lambda: textures
    export = ModuleType("substance_painter.export")
    export.ExportStatus = Status
    calls = []

    def listed(config):
        presets = {preset["name"]: preset for preset in config["exportPresets"]}
        return {item["rootPath"]: [str(Path(config["exportPath"]) / (
            entry["fileName"].replace("$udim", "1011") + ".tga"))
                                  for entry in presets[item["exportPreset"]]["maps"]]
                for item in config["exportList"]}

    def write(config):
        calls.append(config)
        paths = listed(config)
        for group in paths.values():
            for filename in group:
                Path(filename).write_bytes(b"TGA data")
        return SimpleNamespace(textures=paths, status=Status.Success, message="")

    export.list_project_textures = listed
    export.export_project_textures = write
    package = ModuleType("substance_painter")
    package.export, package.project, package.textureset = export, project, texture_module
    for name, module in (("substance_painter", package), ("substance_painter.export", export),
                         ("substance_painter.project", project), ("substance_painter.textureset", texture_module)):
        monkeypatch.setitem(sys.modules, name, module)
    path = Path(substancepainter_mcp.__file__).parent / "mesh_export.py"
    spec = importlib.util.spec_from_file_location("substancepainter_mcp.mesh_export", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "resolve_archives", lambda *args: None)
    return SimpleNamespace(module=module, api=export, calls=calls, textures=textures,
                           fallback=project_path.parent.parent / "SP_Texture", root=tmp_path)


def routes(exporter, monkeypatch, directories):
    monkeypatch.setattr(exporter.module, "resolve_archives", lambda project, materials: {
        name: {"texture_set": name, "output_directory": str(directory), "path_source": "dcc"}
        for name, directory in zip(materials, directories)})


def test_unconfigured_export_retains_spp_directory(exporter):
    result = exporter.module.export_mesh_maps_data()
    assert result["path_source"] == "spp"
    assert result["output_directory"] == str(exporter.fallback)
    assert len(result["files"]) == 6 and len(exporter.calls) == 1


def test_dcc_path_has_priority_and_same_directory_uses_one_export(exporter, monkeypatch):
    destination = exporter.root / "Archive/Link_Texture"
    routes(exporter, monkeypatch, [destination, destination])
    result = exporter.module.export_mesh_maps_data()
    assert result["path_source"] == "dcc"
    assert result["output_directory"] == str(destination)
    assert len(result["files"]) == 6 and len(exporter.calls) == 1
    assert not exporter.fallback.exists()


def test_multiple_material_archives_export_to_their_own_directories(exporter, monkeypatch):
    directories = [exporter.root / name / "Link_Texture" for name in ("A", "B")]
    routes(exporter, monkeypatch, directories)
    result = exporter.module.export_mesh_maps_data()
    assert result["output_directory"] is None
    assert result["output_directories"] == [str(path) for path in directories]
    assert len(exporter.calls) == 2
    assert {Path(path).parent for path in result["files"]} == set(directories)


def test_archive_errors_stop_before_any_file_is_written(exporter, monkeypatch):
    def reject(*args):
        raise RuntimeError("材质归档校验失败")

    monkeypatch.setattr(exporter.module, "resolve_archives", reject)
    with pytest.raises(RuntimeError, match="归档校验失败"):
        exporter.module.export_mesh_maps_data(overwrite=True)
    assert not exporter.calls and not exporter.fallback.exists()


def test_filename_sanitization_cannot_hide_bad_material_names(exporter):
    exporter.textures[1].name = "Bad/Material"
    with pytest.raises(RuntimeError, match="非法字符"):
        exporter.module.export_mesh_maps_data()
    assert not exporter.calls


def test_conflict_in_later_archive_prevents_all_exports(exporter, monkeypatch):
    directories = [exporter.root / name / "Link_Texture" for name in ("A", "B")]
    directories[1].mkdir(parents=True)
    existing = directories[1] / "Other_01a_Normal.tga"
    existing.write_bytes(b"existing")
    routes(exporter, monkeypatch, directories)
    with pytest.raises(FileExistsError):
        exporter.module.export_mesh_maps_data()
    assert not exporter.calls and not directories[0].exists()
    assert existing.read_bytes() == b"existing"


def test_cancelled_second_export_reports_prior_files(exporter, monkeypatch):
    directories = [exporter.root / name / "Link_Texture" for name in ("A", "B")]
    routes(exporter, monkeypatch, directories)
    original = exporter.api.export_project_textures

    def cancel_second(config):
        if exporter.calls:
            return SimpleNamespace(textures={}, status=Status.Cancelled, message="cancelled")
        return original(config)

    monkeypatch.setattr(exporter.api, "export_project_textures", cancel_second)
    result = exporter.module.export_mesh_maps_data()
    assert result["status"] == "Cancelled" and len(result["files"]) == 3


def test_painter_paths_cannot_escape_validated_archive(exporter, monkeypatch):
    monkeypatch.setattr(exporter.api, "list_project_textures", lambda config: {
        "unexpected": [str(exporter.root / "escaped.tga")]})
    with pytest.raises(RuntimeError, match="超出"):
        exporter.module.export_mesh_maps_data()
    assert not exporter.calls


def test_archive_query_uses_painters_actual_udim_filenames(exporter, monkeypatch):
    exporter.textures[0].has_uv_tiles = lambda: True
    queried = {}

    def capture(project, materials):
        queried.update(materials)
        return None

    monkeypatch.setattr(exporter.module, "resolve_archives", capture)
    exporter.module.plan_mesh_maps()
    assert all(name.endswith("_1011.tga") for name in queried["Asset_01a"])
