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
    monkeypatch.setattr(module, "resolve_archives", lambda *args, **kwargs: None)
    return SimpleNamespace(module=module, api=export, calls=calls, textures=textures,
                           fallback=project_path.parent.parent / "SP_Texture", root=tmp_path)


def routes(exporter, monkeypatch, directories):
    monkeypatch.setattr(exporter.module, "resolve_archives", lambda project, materials, **kwargs: {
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


@pytest.fixture
def project_exporter(exporter, monkeypatch):
    exporter.default = exporter.root / "SP_Default"
    exporter.api.get_default_export_path = lambda: str(exporter.default)
    texture_module = exporter.module.sp_textureset
    channel_names = ["BaseColor", "Opacity", "Metallic", "Roughness", "Emissive", "Normal", "Height"] + ["User" + str(i) for i in range(1, 9)]
    texture_module.ChannelType = SimpleNamespace(**{name: name for name in channel_names})
    exporter.available = set(channel_names)
    for texture_set in exporter.textures:
        texture_set.all_stacks = lambda: [SimpleNamespace(
            has_channel=lambda channel: channel in exporter.available)]
    monkeypatch.setattr(exporter.module, "_is_black", lambda *args, **kwargs: False)
    monkeypatch.setattr(exporter.module, "_preserve_diffuse_alpha", lambda *args: None)
    return exporter


def test_project_export_writes_all_six_maps_to_each_material_archive(project_exporter, monkeypatch):
    exporter = project_exporter
    directories = [exporter.root / name / "Link_Texture" for name in ("A", "B")]
    routes(exporter, monkeypatch, directories)
    result = exporter.module.export_project_textures_data()
    assert len(result["files"]) == 12 and len(exporter.calls) == 2
    for name, directory in zip(("Asset_01a", "Other_01a"), directories):
        assert {path.name for path in directory.iterdir()} == {
            name + suffix + ".tga" for suffix in ("_d", "_m", "_nor", "_e", "_01_mask", "_02_mask")}
    channels = exporter.calls[0]["exportPresets"][0]["maps"][-1]["channels"]
    assert [c["srcMapName"] for c in channels] == ["user5", "user6", "user7", "user8"]
    assert [c["destChannel"] for c in channels] == list("RGBA")


def test_export_does_not_query_external_presets(project_exporter):
    exporter = project_exporter
    def reject():
        raise AssertionError("External presets must not be queried")
    exporter.api.list_resource_export_presets = reject
    result = exporter.module.export_project_textures_data()
    assert len(result["files"]) == 12


def test_embedded_atom_channel_packing(project_exporter):
    maps = {item["fileName"]: item["channels"] for item in project_exporter.module._project_maps()}
    def packed(suffix):
        return [(c["destChannel"], c["srcMapType"], c["srcMapName"], c["srcChannel"])
                for c in maps["$textureSet_" + suffix]]
    assert packed("d") == [(dest, "documentMap", "baseColor", dest) for dest in "RGB"] + [
        ("A", "documentMap", "opacity", "L")]
    assert packed("m") == [("R", "documentMap", "metallic", "L"),
                            ("G", "defaultMap", "black", "R"), ("B", "defaultMap", "black", "R")]
    assert packed("nor") == [("R", "virtualMap", "Normal_OpenGL", "R"),
                              ("G", "virtualMap", "Normal_OpenGL", "G"),
                              ("B", "meshMap", "ambient_occlusion", "L"),
                              ("A", "documentMap", "roughness", "L")]
    assert packed("e") == [(dest, "documentMap", "emissive", dest) for dest in "RGB"]
    for suffix, first in (("01_mask", 1), ("02_mask", 5)):
        assert packed(suffix) == [(dest, "documentMap", "user" + str(first + i), src)
                                  for i, (dest, src) in enumerate(zip("RGBA", "RGBL"))]


def test_project_export_conflicts_stop_before_any_archive_is_written(project_exporter, monkeypatch):
    exporter = project_exporter
    directories = [exporter.root / name / "Link_Texture" for name in ("A", "B")]
    directories[1].mkdir(parents=True)
    existing = directories[1] / "Other_01a_02_mask.tga"
    existing.write_bytes(b"existing mask")
    routes(exporter, monkeypatch, directories)
    with pytest.raises(FileExistsError):
        exporter.module.export_project_textures_data()
    assert len(exporter.calls) == 2 and not directories[0].exists()
    assert existing.read_bytes() == b"existing mask"


def test_project_export_uses_sp_default_without_dcc_match(project_exporter):
    result = project_exporter.module.export_project_textures_data()
    assert result["path_source"] == "sp_default"
    assert result["output_directory"] == str(project_exporter.default)
    assert len(result["files"]) == 12
    assert not project_exporter.fallback.exists()


def test_project_export_can_mix_dcc_and_sp_default(project_exporter, monkeypatch):
    exporter = project_exporter
    directory = exporter.root / "Archive/Link_Texture"
    monkeypatch.setattr(exporter.module, "resolve_archives", lambda *args, **kwargs: {
        "Asset_01a": {"output_directory": str(directory)}})
    result = exporter.module.export_project_textures_data()
    assert result["path_source"] == "mixed"
    assert {Path(path).parent for path in result["files"]} == {directory, exporter.default}


def test_no_source_channels_skips_all_outputs(project_exporter):
    exporter = project_exporter
    exporter.available.clear()
    for texture_set in exporter.textures:
        texture_set.get_mesh_map_resource = lambda usage: None
    result = exporter.module.export_project_textures_data()
    assert not result["files"] and len(result["skipped"]) == 12
    assert not exporter.calls and not exporter.default.exists()


def test_black_outputs_do_not_replace_existing_files(project_exporter, monkeypatch):
    exporter = project_exporter
    exporter.default.mkdir()
    existing = exporter.default / "Asset_01a_e.tga"
    existing.write_bytes(b"previous emission")
    monkeypatch.setattr(exporter.module, "_is_black", lambda path, *args, **kwargs: path.stem.endswith("_e"))
    result = exporter.module.export_project_textures_data(overwrite=True)
    assert len(result["files"]) == 10 and len(result["skipped"]) == 2
    assert existing.read_bytes() == b"previous emission"
    assert not (exporter.default / "Other_01a_e.tga").exists()


def test_diffuse_alpha_is_removed_only_when_opacity_is_missing(project_exporter):
    exporter = project_exporter
    config, _ = exporter.module.build_export_config("project")
    assert config["exportPresets"][0]["maps"][0]["channels"][-1]["srcMapName"] == "opacity"
    exporter.available.remove("Opacity")
    diffuse = exporter.module._project_maps()[0]
    config, _ = exporter.module.build_export_config("project")
    assert config["exportPresets"][0]["maps"][0]["channels"] == diffuse["channels"][:3]
