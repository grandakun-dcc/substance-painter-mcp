import json
import subprocess
from types import SimpleNamespace

import pytest

from substancepainter_mcp import archive


@pytest.fixture
def repository(tmp_path, monkeypatch):
    root = tmp_path / "ArtRaw"
    parser = tmp_path / "DCC parser"
    root.mkdir()
    parser.mkdir()
    (parser / "RepoDescriptionParser.exe").write_bytes(b"parser")
    settings = tmp_path / "jn_settings.json"
    settings.write_text(json.dumps({"ArtRawProjectPath": str(root),
                                    "UnityProjectPath": str(parser)}), "utf-8")
    monkeypatch.setenv("PAINTER_DCC_SETTINGS", str(settings))
    return root, parser


def entry(path, delayed=None):
    return {"DirectoryPath": str(path), "DelayedCapture": delayed or {}}


def resolve(repository, monkeypatch, results):
    root, _ = repository
    monkeypatch.setattr(archive, "_parse", lambda *args: results)
    return archive.resolve_archives(root / "project.spp", {"Asset_01a": ["Asset_01a_Normal.tga"]})


def test_unconfigured_dcc_returns_fallback_signal(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "_settings_paths", lambda: [])
    assert archive.resolve_archives(tmp_path / "project.spp", {"Asset": []}) is None


def test_xiaota_model_rule_resolves_texture_and_material_archive(repository, monkeypatch):
    root, _ = repository
    result = resolve(repository, monkeypatch, {
        "Asset_01a.fbx": entry(root / "Asset/Link_FBX")})
    assert result["Asset_01a"]["output_directory"] == str(root / "Asset/Link_Texture")
    assert result["Asset_01a"]["material_directory"] == str(root / "Asset/Link_Material")


def test_direct_material_and_texture_rules_must_agree(repository, monkeypatch):
    root, _ = repository
    result = resolve(repository, monkeypatch, {
        "Asset_01a.material": entry(root / "Shared/Link_Material"),
        "Asset_01a_Normal.tga": entry(root / "Shared/Link_Texture")})
    assert result["Asset_01a"]["output_directory"] == str(root / "Shared/Link_Texture")
    with pytest.raises(RuntimeError, match="不同资产目录"):
        resolve(repository, monkeypatch, {
            "Asset_01a.fbx": entry(root / "Asset/Link_FBX"),
            "Asset_01a.material": entry(root / "Other/Link_Material")})


def test_invalid_material_cannot_silently_fall_back(repository, monkeypatch):
    with pytest.raises(RuntimeError, match="材质名称"):
        resolve(repository, monkeypatch, {})


def test_project_export_can_leave_unmatched_materials_for_sp_default(repository, monkeypatch):
    root, _ = repository
    monkeypatch.setattr(archive, "_parse", lambda *args: {
        "Known.fbx": entry(root / "Known/Link_FBX")})
    result = archive.resolve_archives(root / "project.spp", {"Known": [], "Unknown": []},
                                      allow_missing=True)
    assert set(result) == {"Known"}
    assert archive.resolve_archives(root / "project.spp", {"Unknown": []}, allow_missing=True) is None


@pytest.mark.parametrize("relative", ["../outside/Link_FBX", "Asset/WrongFolder"])
def test_invalid_archive_path_is_rejected(repository, monkeypatch, relative):
    root, _ = repository
    with pytest.raises(RuntimeError, match="归档校验失败"):
        resolve(repository, monkeypatch, {"Asset_01a.fbx": entry(root / relative)})


def test_ambiguous_rule_is_rejected_without_opening_dialog(repository, monkeypatch):
    root, _ = repository
    with pytest.raises(RuntimeError, match="多个归档候选"):
        resolve(repository, monkeypatch, {
            "Asset_01a.fbx": entry(root / "${Asset}/Link_FBX", {"Asset": ["A", "B"]})})
    result = resolve(repository, monkeypatch, {
        "Asset_01a.fbx": entry(root / "${Asset}/Link_FBX", {"Asset": ["A"]})})
    assert result["Asset_01a"]["output_directory"] == str(root / "A/Link_Texture")


def test_explicit_missing_settings_cannot_silently_fall_back(tmp_path, monkeypatch):
    monkeypatch.setenv("PAINTER_DCC_SETTINGS", str(tmp_path / "missing.json"))
    with pytest.raises(RuntimeError, match="不存在"):
        archive.resolve_archives(tmp_path / "project.spp", {})


def test_parser_protocol_is_isolated_and_queries_are_batched(repository, monkeypatch):
    root, parser = repository
    (parser / "ParseInputs").write_text("existing Maya input", "utf-8")
    (parser / "ParseResults").write_text("existing Maya result", "utf-8")
    (parser / "Newtonsoft.Json.dll").write_bytes(b"dependency")
    calls = []

    def execute(command, *, cwd, **kwargs):
        calls.append(cwd)
        assert cwd != parser
        assert (cwd / "Newtonsoft.Json.dll").read_bytes() == b"dependency"
        inputs = json.loads((cwd / "ParseInputs").read_text("utf-8"))
        assert inputs["fileName"] == ["Asset_01a.fbx", "Asset_01a.material", "Asset_01a_Normal.tga"]
        assert inputs["platform"] == "Maya"
        assert inputs["unityProjectPath"] == parser.as_posix()
        (cwd / "ParseResults").write_text(json.dumps({
            "Results": {"Asset_01a.fbx": entry(root / "Asset/Link_FBX")}, "Errors": []}), "utf-8")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(archive.subprocess, "run", execute)
    assert archive.resolve_archives(root / "project.spp", {
        "Asset_01a": ["Asset_01a_Normal.tga"]})["Asset_01a"]["path_source"] == "dcc"
    assert len(calls) == 1 and not calls[0].exists()
    assert (parser / "ParseInputs").read_text("utf-8") == "existing Maya input"
    assert (parser / "ParseResults").read_text("utf-8") == "existing Maya result"


@pytest.mark.parametrize("failure", ["timeout", "errors", "invalid_json", "exit_code"])
def test_parser_failures_are_errors_and_clean_the_sandbox(repository, monkeypatch, failure):
    root, parser = repository
    directories = []

    def execute(command, *, cwd, **kwargs):
        directories.append(cwd)
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, 30)
        data = "invalid" if failure == "invalid_json" else json.dumps({
            "Results": {}, "Errors": ["bad rule"] if failure == "errors" else []})
        (cwd / "ParseResults").write_text(data, "utf-8")
        return SimpleNamespace(returncode=1 if failure == "exit_code" else 0)

    monkeypatch.setattr(archive.subprocess, "run", execute)
    with pytest.raises(RuntimeError, match="DCC 归档规则查询失败"):
        archive._parse(["Asset_01a.fbx"], root, parser)
    assert directories and not directories[0].exists()
