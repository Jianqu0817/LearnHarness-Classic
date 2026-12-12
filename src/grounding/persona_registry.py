"""Load validated character packages live from the built-in and local persona directories."""

from __future__ import annotations

import json
import math
import re
import shutil
import sys
import tempfile
from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath
from stat import S_IFDIR, S_IFMT, S_IFREG
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import uuid4
from zipfile import BadZipFile, ZipFile
from zlib import crc32, error as ZipCompressionError

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat

from ..harness.personas import Persona, PersonaCatalog
from .image_gen import EXPRESSION_LABELS

MAX_UPLOAD_BYTES = 32 * 1024 * 1024
_MAX_EXTRACTED_BYTES = 96 * 1024 * 1024
_MAX_ASSET_BYTES = 24 * 1024 * 1024
_MAX_JSON_BYTES = 512 * 1024
_MAX_ENTRIES = 256
_MAX_INP_JSON_BYTES = 8 * 1024 * 1024
_MAX_INP_TEXTURE_PIXELS = 32 * 1024 * 1024
_INP_MAGIC = b"TRNSRTS\0"
_ID = r"^[a-z][a-z0-9_-]{0,63}$"
_WINDOWS_DEVICE = re.compile(r"(?i)(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)")
_ASSET_TYPES = {
    ".json": "application/json",
    ".moc3": "application/octet-stream",
    ".inp": "application/octet-stream",
    ".png": "image/png",
    ".webp": "image/webp",
}
_RASTER = {".png", ".webp"}
_Key = Literal["neutral", "explaining", "point_board", "curious", "encouraging", "empathetic"]
_VoiceId = Annotated[str, Field(max_length=150, pattern=r"^[a-zA-Z0-9_.:-]*$")]


class PersonaError(ValueError):
    """Invalid character package or upload."""


class PersonaConflict(PersonaError):
    """The requested identifier is already in use or belongs to a built-in character."""


class VoiceProfile(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    style_prompt: str = Field(default="", max_length=2500)
    catchphrase: str = Field(default="", max_length=250)
    forbidden_words: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        default_factory=list, max_length=32,
    )
    minimax_voice_id: _VoiceId = ""


class PersonaDraft(VoiceProfile):
    id: str | None = Field(default=None, pattern=_ID)
    name: str | None = Field(default=None, min_length=1, max_length=60)
    description: str = Field(default="", max_length=300)


class _Live2DSettings(BaseModel):
    model: str
    expression_map: dict[_Key, str] = Field(default_factory=dict)
    motion_map: dict[_Key, str] = Field(default_factory=dict)


_ParameterName = Annotated[str, Field(min_length=1, max_length=160)]
_InochiDrive = Literal["mouth", "blink", "blinkLeft", "blinkRight", "look", "lookX", "lookY", "head", "breath", "point"]


class _InochiCamera(BaseModel):
    x: FiniteFloat | None = None
    y: FiniteFloat | None = None
    scale: Annotated[FiniteFloat, Field(gt=0)] | None = None


class _InochiSettings(BaseModel):
    model: str
    parameters: dict[_InochiDrive, _ParameterName] = Field(default_factory=dict)
    camera: _InochiCamera | None = None
    expressions: dict[_Key, dict[_ParameterName, FiniteFloat | tuple[FiniteFloat, FiniteFloat]]] = Field(default_factory=dict)


class _LangCoreSettings(BaseModel):
    rig: str
    pack: str


_HexColor = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]


class _PointerTheme(BaseModel):
    color: _HexColor
    tip_glow: _HexColor
    sprite_holds_stick: bool = False


class _Character(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str = Field(pattern=_ID)
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=300)
    tagline: str = Field(default="", max_length=300)
    role: str = Field(default="", max_length=300)
    rig_type: Literal["sprite", "layered_2d", "live2d", "inochi2d", "langcore"]
    sprites: dict[str, str]
    poses: dict[str, str] = Field(default_factory=dict)
    portrait: str
    pointer_theme: _PointerTheme | None = None
    voice: VoiceProfile | str | None = None
    live2d: _Live2DSettings | None = None
    inochi2d: _InochiSettings | None = None
    langcore: _LangCoreSettings | None = None


class _ModelExpression(BaseModel):
    name: str = Field(alias="Name")
    file: str = Field(alias="File")


class _ModelMotion(BaseModel):
    file: str = Field(alias="File")
    sound: str | None = Field(default=None, alias="Sound")


class _ModelReferences(BaseModel):
    moc: str = Field(alias="Moc")
    textures: list[str] = Field(alias="Textures", min_length=1)
    physics: str | None = Field(default=None, alias="Physics")
    pose: str | None = Field(default=None, alias="Pose")
    display_info: str | None = Field(default=None, alias="DisplayInfo")
    user_data: str | None = Field(default=None, alias="UserData")
    expressions: list[_ModelExpression] = Field(default_factory=list, alias="Expressions")
    motions: dict[str, list[_ModelMotion]] = Field(default_factory=dict, alias="Motions")


def _relative_parts(value: str) -> tuple[str, ...]:
    parts = tuple(value.split("/"))
    if any(
        not part or part.startswith(".") or part.endswith((" ", "."))
        or _WINDOWS_DEVICE.fullmatch(part.split(".", 1)[0].rstrip(" "))
        or any(ord(char) < 32 or char in '\\:*?"<>|%#' for char in part)
        for part in parts
    ):
        raise PersonaError(f"资源路径不安全：{value}")
    return parts


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _regular_file(root: Path, relative: str, suffixes: set[str]) -> Path:
    parts = _relative_parts(relative)
    path = root
    for part in parts:
        path = path / part
        if _is_link(path):
            raise PersonaError(f"角色包不接受符号链接：{relative}")
    if path.suffix.lower() not in suffixes or not path.is_file():
        raise PersonaError(f"找不到角色资源或格式不支持：{relative}")
    if path.stat().st_size > _MAX_ASSET_BYTES:
        raise PersonaError(f"单个角色资源不得超过 24 MiB：{relative}")
    return path


def _read_json(path: Path) -> bytes:
    with path.open("rb") as file:
        data = file.read(_MAX_JSON_BYTES + 1)
    if len(data) > _MAX_JSON_BYTES:
        raise PersonaError(f"JSON 文件不得超过 512 KiB：{path.name}")
    return data


def _image_header(header: bytes, suffix: str) -> bool:
    return (header.startswith(b"\x89PNG\r\n\x1a\n") if suffix == ".png"
            else header[:4] == b"RIFF" and header[8:12] == b"WEBP")


def _verified_image(root: Path, relative: str) -> None:
    path = _regular_file(root, relative, _RASTER)
    with path.open("rb") as file:
        if not _image_header(file.read(12), path.suffix.lower()):
            raise PersonaError(f"文件内容不是有效的 PNG 或 WebP：{relative}")


@dataclass(frozen=True)
class _InochiInfo:
    name: str
    thumbnail_png: bytes | None
    parameter_names: frozenset[str]


def _inp_texture_pixels(texture: memoryview, codec: int) -> int:
    if codec == 0:
        if (len(texture) < 45 or texture[:16] != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"
                or texture[-12:] != b"\0\0\0\0IEND\xaeB\x60\x82"):
            raise PersonaError("Inochi2D 的 PNG 纹理不完整。")
        width = int.from_bytes(texture[16:20], "big")
        height = int.from_bytes(texture[20:24], "big")
        offset = 8
        has_image = False
        while offset + 12 <= len(texture):
            size = int.from_bytes(texture[offset:offset + 4], "big")
            content_end = offset + 8 + size
            chunk_end = content_end + 4
            if chunk_end > len(texture) or crc32(texture[offset + 4:content_end]) != int.from_bytes(
                texture[content_end:chunk_end], "big",
            ):
                raise PersonaError("Inochi2D 的 PNG 纹理不完整。")
            if texture[offset + 4:offset + 8] == b"IDAT" and size:
                has_image = True
            offset = chunk_end
        if not has_image or offset != len(texture):
            raise PersonaError("Inochi2D 的 PNG 纹理不完整。")
    elif codec == 1:
        # Inochi Creator 0.8 exports true-color TGA textures, sometimes RLE-compressed.
        if len(texture) < 18 or texture[1] != 0 or texture[2] not in (2, 10) or texture[16] not in (24, 32):
            raise PersonaError("Inochi2D 的 TGA 纹理格式不支持或文件不完整。")
        width = int.from_bytes(texture[12:14], "little")
        height = int.from_bytes(texture[14:16], "little")
        pixel_start = 18 + texture[0]
        bytes_per_pixel = texture[16] // 8
        if texture[2] == 2:
            min_pixel_bytes = width * height * bytes_per_pixel
        else:
            # A single RLE packet can represent at most 128 pixels.
            min_pixel_bytes = ((width * height + 127) // 128) * (1 + bytes_per_pixel)
        if pixel_start + min_pixel_bytes > len(texture):
            raise PersonaError("Inochi2D 的 TGA 纹理不完整。")
    else:
        raise PersonaError("当前只支持内含 PNG 或 TGA 纹理的 Inochi2D 模型。")
    if not (0 < width <= 8192 and 0 < height <= 8192):
        raise PersonaError("Inochi2D 单张纹理的宽和高必须介于 1–8192 像素。")
    return width * height


def _inspect_inp(data: bytes) -> _InochiInfo:
    # https://docs.inochi2d.com/en/latest/spec/inp/index.html (INP1 container)
    if len(data) > _MAX_ASSET_BYTES:
        raise PersonaError("Inochi2D 模型不得超过 24 MiB。")
    if data.startswith(b"TRNSRTS2"):
        raise PersonaError("暂不支持 Inochi2D 0.9 的 INP2。请使用 Inochi Creator 0.8 导出的 .inp（INP1）。")
    if not data.startswith(_INP_MAGIC):
        raise PersonaError("请选择有效的 Inochi2D .inp 模型。")

    offset = len(_INP_MAGIC)
    view = memoryview(data)

    def take(count: int) -> memoryview:
        nonlocal offset
        end = offset + count
        if end > len(view):
            raise PersonaError("Inochi2D 模型分段不完整，请重新导出 .inp。")
        part = view[offset:end]
        offset = end
        return part

    def number() -> int:
        return int.from_bytes(take(4), "big")

    def finite_number(value: str) -> float:
        result = float(value)
        if not math.isfinite(result):
            raise ValueError(value)
        return result

    json_length = number()
    if not 0 < json_length <= _MAX_INP_JSON_BYTES:
        raise PersonaError("Inochi2D 模型的 JSON 段为空或超过 8 MiB。")
    json_data = take(json_length)
    try:
        model = json.loads(bytes(json_data).decode("utf-8"),
                           parse_float=finite_number, parse_constant=finite_number)
    except (ValueError, RecursionError) as error:
        raise PersonaError("Inochi2D 模型内的 JSON 无法读取。") from error
    if not isinstance(model, dict) or not isinstance(model.get("meta"), dict):
        raise PersonaError("Inochi2D 模型缺少 meta 或 nodes 数据。")
    root = model.get("nodes")
    if not isinstance(root, dict) or type(root.get("uuid")) is not int or not isinstance(root.get("type"), str):
        raise PersonaError("Inochi2D 模型缺少有效的根节点。")
    parameters = model.get("param", [])
    if not isinstance(parameters, list) or any(
        not isinstance(parameter, dict) or not isinstance(parameter.get("name"), str) for parameter in parameters
    ):
        raise PersonaError("Inochi2D 模型参数格式不正确。")

    meta = model["meta"]
    name = meta.get("name")
    name = name.strip()[:60] if isinstance(name, str) else ""
    thumbnail_id = meta.get("thumbnailId", meta.get("thumbnail_id"))
    thumbnail = None
    if take(8) != b"TEX_SECT":
        raise PersonaError("Inochi2D 模型缺少 TEX_SECT 纹理段。")
    texture_count = number()
    if not 0 < texture_count <= _MAX_ENTRIES:
        raise PersonaError("Inochi2D 模型须包含 1–256 个纹理槽位。")
    total_pixels = 0
    for index in range(texture_count):
        length = number()
        codec = take(1)[0]
        if length == 0:  # INP1 supports empty texture slots.
            continue
        texture = take(length)
        total_pixels += _inp_texture_pixels(texture, codec)
        if total_pixels > _MAX_INP_TEXTURE_PIXELS:
            raise PersonaError("Inochi2D 全部纹理的总面积不得超过 32 Mi 像素。")
        if type(thumbnail_id) is int and index == thumbnail_id and codec == 0 and length <= 2 * 1024 * 1024:
            thumbnail = bytes(texture)
    if total_pixels == 0:
        raise PersonaError("Inochi2D 模型没有可用纹理。")
    if offset < len(view):
        if take(8) != b"EXT_SECT" or (extension_count := number()) > _MAX_ENTRIES:
            raise PersonaError("Inochi2D 模型扩展段格式不正确。")
        for _ in range(extension_count):
            take(number())  # Vendor name and payload stay opaque; the workshop never loads them.
            take(number())
        if offset != len(view):
            raise PersonaError("Inochi2D 模型扩展段长度不正确。")
    return _InochiInfo(name, thumbnail, frozenset(parameter["name"] for parameter in parameters))


@dataclass(frozen=True)
class PersonaRecord:
    character: _Character
    directory: Path
    source: Literal["builtin", "user"]
    files: frozenset[str]

    @property
    def voice(self) -> VoiceProfile:
        value = self.character.voice
        return value if isinstance(value, VoiceProfile) else VoiceProfile(style_prompt=value or "")

    @property
    def description(self) -> str:
        return self.character.description or self.character.tagline or self.character.role

    def teacher(self) -> Persona:
        voice = self.voice
        style = [voice.style_prompt] if voice.style_prompt else []
        if voice.catchphrase:
            style.append(f"可偶尔使用的口头禅：{voice.catchphrase}")
        if voice.forbidden_words:
            style.append("避免使用以下措辞：" + "、".join(voice.forbidden_words))
        return Persona(
            id=self.character.id, name=self.character.name, description=self.description,
            voice="\n".join(style) or "自然、准确地讲解；根据学生的实际作答推进。",
        )

    def render_manifest(self) -> dict:
        return self.character.model_dump(exclude={"voice"}, exclude_none=True)

    def workshop_entry(self, *, deletable: bool) -> dict:
        prefix = ("/api/personas/assets/" if self.source == "user" else "/assets/personas/") + self.character.id + "/"
        return {
            "id": self.character.id,
            "name": self.character.name,
            "description": self.description,
            "rig_type": self.character.rig_type,
            "source": self.source,
            "deletable": deletable,
            "portrait_url": prefix + quote(self.character.portrait),
            "sprites": {key: prefix + quote(asset) for key, asset in self.character.sprites.items()},
            "voice": self.voice.model_dump(),
        }


def _live2d_files(directory: Path, live2d: _Live2DSettings) -> set[str]:
    if not live2d.model.endswith(".model3.json"):
        raise PersonaError("Live2D 模型必须指向 .model3.json。")
    model_file = _regular_file(directory, live2d.model, {".json"})
    with_model_parent = "/".join(_relative_parts(live2d.model)[:-1])
    model_data = json.loads(_read_json(model_file))
    if not isinstance(model_data, dict) or model_data.get("Version") != 3:
        raise PersonaError("请导入 Cubism 3+ 的 .model3.json。")
    references = _ModelReferences.model_validate(model_data.get("FileReferences"))
    assets = {live2d.model}

    def add(file: str, suffix: str | set[str]) -> None:
        if isinstance(suffix, str) and not file.endswith(suffix):
            raise PersonaError(f"Live2D 引用应为 {suffix} 文件：{file}")
        _relative_parts(file)
        relative = f"{with_model_parent}/{file}" if with_model_parent else file
        if suffix == _RASTER:
            _verified_image(directory, relative)
        else:
            allowed = {".moc3"} if suffix == ".moc3" else {".json"}
            path = _regular_file(directory, relative, allowed)
            if suffix == ".moc3":
                with path.open("rb") as binary:
                    if binary.read(4) != b"MOC3":
                        raise PersonaError(f"模型不是有效的 .moc3：{relative}")
            else:
                json.loads(_read_json(path))
        assets.add(relative)

    add(references.moc, ".moc3")
    for texture in references.textures:
        add(texture, _RASTER)
    for field, suffix in {"physics": ".physics3.json", "pose": ".pose3.json",
                          "display_info": ".cdi3.json", "user_data": ".userdata3.json"}.items():
        if file := getattr(references, field):
            add(file, suffix)
    expression_names = {expression.name for expression in references.expressions}
    if len(expression_names) != len(references.expressions):
        raise PersonaError("Live2D 表情名称不能重复。")
    if set(live2d.expression_map.values()) - expression_names:
        raise PersonaError("expression_map 必须使用模型中 FileReferences.Expressions 的 Name。")
    for expression in references.expressions:
        add(expression.file, ".exp3.json")
    if any(not references.motions.get(group) for group in live2d.motion_map.values()):
        raise PersonaError("motion_map 必须引用模型中含动作的分组。")
    for motions in references.motions.values():
        for motion in motions:
            if motion.sound:
                raise PersonaError("Live2D 动作包不支持单独音效；请移除 Sound 引用。")
            add(motion.file, ".motion3.json")
    return assets


def _langcore_files(directory: Path, settings: _LangCoreSettings) -> set[str]:
    rig = json.loads(_read_json(_regular_file(directory, settings.rig, {".json"})))
    _regular_file(directory, settings.pack, {".json"})
    parts = rig.get("parts") if isinstance(rig, dict) else None
    if not isinstance(parts, list) or not 1 <= len(parts) <= 128:
        raise PersonaError("LangCore 模型需要 1 至 128 个图层。")
    files = {settings.rig, settings.pack}
    parent = PurePosixPath(settings.rig).parent
    for part in parts:
        src = part.get("src") if isinstance(part, dict) else None
        if not isinstance(src, str):
            raise PersonaError("LangCore 图层缺少贴图路径。")
        relative = src.removeprefix("./")
        _relative_parts(relative)
        if PurePosixPath(relative).suffix.lower() not in _RASTER:
            raise PersonaError("LangCore 图层必须使用 PNG 或 WebP 贴图。")
        files.add((parent / relative).as_posix())
    return files


def _read_package(directory: Path, source: Literal["builtin", "user"], *,
                  inp_info: _InochiInfo | None = None) -> PersonaRecord:
    if _is_link(directory):
        raise PersonaError("角色目录不能是符号链接。")
    path = _regular_file(directory, "character.json", {".json"})
    character = _Character.model_validate_json(_read_json(path))
    if "neutral" not in character.sprites:
        raise PersonaError("角色包需要 sprites.neutral 待机图。")
    images = {character.portrait, *character.sprites.values(), *character.poses.values()}
    for image in images:
        _verified_image(directory, image)
    files = {"character.json", *images}
    if character.rig_type == "live2d":
        if character.live2d is None:
            raise PersonaError("Live2D 角色缺少 live2d 配置。")
        files.update(_live2d_files(directory, character.live2d))
    elif character.live2d is not None:
        raise PersonaError("仅 live2d 角色可以配置 Live2D 模型。")
    if character.rig_type == "inochi2d":
        settings = character.inochi2d
        if settings is None:
            raise PersonaError("Inochi2D 角色缺少 inochi2d 配置。")
        model = _regular_file(directory, settings.model, {".inp"})
        info = inp_info if inp_info is not None else _inspect_inp(model.read_bytes())
        mapped_parameters = set(settings.parameters.values())
        for expression in settings.expressions.values():
            mapped_parameters.update(expression)
        if missing := mapped_parameters - info.parameter_names:
            raise PersonaError(f"Inochi2D 映射引用了模型中没有的参数：{', '.join(sorted(missing))}")
        files.add(settings.model)
    elif character.inochi2d is not None:
        raise PersonaError("仅 inochi2d 角色可以配置 Inochi2D 模型。")
    if character.rig_type == "langcore":
        if character.langcore is None:
            raise PersonaError("LangCore 角色缺少模型配置。")
        files.update(_langcore_files(directory, character.langcore))
    elif character.langcore is not None:
        raise PersonaError("仅 langcore 角色可以配置 LangCore 模型。")
    return PersonaRecord(character=character, directory=directory, source=source, files=frozenset(files))


def _write_manifest(directory: Path, manifest: dict) -> None:
    (directory / "character.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )


def _unpack(directory: Path, data: bytes) -> Path:
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if not entries or len(entries) > _MAX_ENTRIES or sum(e.file_size for e in entries) > _MAX_EXTRACTED_BYTES:
                raise PersonaError("ZIP 最多包含 256 项，解压后不得超过 96 MiB。")
            seen: set[str] = set()
            for entry in entries:
                original = entry.orig_filename
                relative = original.removesuffix("/") if entry.is_dir() else original
                parts = _relative_parts(relative)
                target = directory.joinpath(*parts)
                normalized = relative.casefold()
                mode = S_IFMT(entry.external_attr >> 16)
                if normalized in seen or mode not in (0, S_IFDIR if entry.is_dir() else S_IFREG):
                    raise PersonaError(f"ZIP 含重复路径或非普通文件：{relative}")
                seen.add(normalized)
                if entry.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if target.suffix.lower() not in _ASSET_TYPES or entry.file_size > _MAX_ASSET_BYTES:
                    raise PersonaError(f"ZIP 文件类型或大小不支持：{relative}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open("xb") as destination:
                    shutil.copyfileobj(source, destination)
    except (BadZipFile, OSError, RuntimeError, NotImplementedError, ZipCompressionError) as error:
        raise PersonaError("无法解压此 ZIP，请检查压缩包是否完整、有密码或包含路径冲突。") from error

    if (directory / "character.json").is_file():
        return directory
    entries = list(directory.iterdir())
    if len(entries) == 1 and (entries[0] / "character.json").is_file():
        return entries[0]
    raise PersonaError("ZIP 根目录或唯一的外层文件夹中需要 character.json。")


class PersonaRegistry:
    def __init__(self, data_dir: Path, builtin_dir: Path | None = None) -> None:
        web_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2])) / "web"
        self.builtin_dir = builtin_dir if builtin_dir is not None else web_root / "public" / "assets" / "personas"
        self.user_dir = data_dir / "personas"
        self.placeholder_portrait = web_root / "public" / "assets" / "persona-placeholder.png"

    def _builtin(self, persona_id: str) -> bool:
        return (self.builtin_dir / persona_id).is_dir()

    def get(self, persona_id: str) -> PersonaRecord | None:
        if not re.fullmatch(_ID, persona_id):
            return None
        for source, root in (("user", self.user_dir), ("builtin", self.builtin_dir)):
            if not root.is_dir() or _is_link(root):
                continue
            try:
                record = _read_package(root / persona_id, source)
            except (OSError, ValueError):
                continue
            if record.character.id == persona_id:
                return record
        return None

    def records(self) -> list[PersonaRecord]:
        ids = set()
        for root in (self.builtin_dir, self.user_dir):
            if root.is_dir() and not _is_link(root):
                ids.update(path.name for path in root.iterdir() if path.is_dir())
        return [record for persona_id in sorted(ids) if (record := self.get(persona_id)) is not None]

    def classroom_catalog(self, base: PersonaCatalog) -> PersonaCatalog:
        personas = {persona.id: persona for persona in base.personas}
        for record in self.records():
            persona_id = record.character.id
            previous = personas.get(persona_id)
            if previous is None:
                personas[persona_id] = record.teacher()
            elif record.source == "user":
                teacher = record.teacher()
                personas[persona_id] = teacher.model_copy(update={
                    "description": teacher.description or previous.description,
                    "voice": teacher.voice if record.character.voice else previous.voice,
                })
        return PersonaCatalog(personas=list(personas.values()), scenes=base.scenes)

    def workshop(self) -> list[dict]:
        return [self.workshop_entry(record) for record in self.records()]

    def workshop_entry(self, record: PersonaRecord) -> dict:
        return record.workshop_entry(deletable=record.source == "user" and not self._builtin(record.character.id))

    def asset(self, record: PersonaRecord, relative: str) -> tuple[Path, str]:
        if relative not in record.files:
            raise FileNotFoundError(relative)
        path = _regular_file(record.directory, relative, set(_ASSET_TYPES))
        return path, _ASSET_TYPES[path.suffix.lower()]

    def _validated_package(self, package: Path, *, inp_info: _InochiInfo | None = None) -> PersonaRecord:
        try:
            record = _read_package(package, "user", inp_info=inp_info)
        except PersonaError:
            raise
        except (ValueError, OSError) as error:
            raise PersonaError("角色配置或模型 JSON 格式不正确。") from error
        return record

    @contextmanager
    def _prepare_package(
        self, draft: PersonaDraft, *, zip_data: bytes | None = None,
        images: dict[str, tuple[str, bytes]] | None = None,
        model: tuple[str, bytes] | None = None, portrait: tuple[str, bytes] | None = None,
    ) -> Iterator[PersonaRecord]:
        if _is_link(self.user_dir):
            raise PersonaError("本机角色目录不能是符号链接。")
        self.user_dir.mkdir(parents=True, exist_ok=True)
        if sum(upload is not None for upload in (zip_data, images, model)) != 1 or (portrait is not None and model is None):
            raise PersonaError("请选择六张差分图、一份 .inp 模型或一份角色 ZIP；只有 .inp 可另传静态图。")
        fields = draft.model_dump(exclude_unset=True, exclude_none=True)
        inp_info = None
        with tempfile.TemporaryDirectory(prefix=".persona-import-", dir=self.user_dir) as temporary:
            staging = Path(temporary)
            if zip_data is not None:
                package = _unpack(staging, zip_data)
                try:
                    original = _Character.model_validate_json(_read_json(package / "character.json"))
                except ValueError as error:
                    raise PersonaError("ZIP 中的 character.json 不符合角色包规范。") from error
                if original.rig_type not in {"live2d", "inochi2d"}:
                    raise PersonaError("角色 ZIP 必须包含 Inochi2D 或 Live2D 模型。")
                manifest = original.model_dump(exclude_none=True)
                voice = original.voice if isinstance(original.voice, VoiceProfile) else VoiceProfile(
                    style_prompt=original.voice or "",
                )
            elif model is not None:
                package = staging
                filename, model_data = model
                inp_info = _inspect_inp(model_data)
                (package / "model.inp").write_bytes(model_data)
                image = "portrait.png"
                if portrait is not None:
                    portrait_name, portrait_data = portrait
                    suffix = Path(portrait_name).suffix.lower()
                    if suffix not in _RASTER or not _image_header(portrait_data[:12], suffix):
                        raise PersonaError("静态图必须是 PNG 或 WebP。")
                    if len(portrait_data) > _MAX_ASSET_BYTES:
                        raise PersonaError("静态图不得超过 24 MiB。")
                    image = "portrait" + suffix
                    (package / image).write_bytes(portrait_data)
                elif inp_info.thumbnail_png is not None:
                    (package / image).write_bytes(inp_info.thumbnail_png)
                else:
                    shutil.copyfile(self.placeholder_portrait, package / image)
                manifest = {
                    "id": "custom_" + uuid4().hex[:12], "name": inp_info.name or Path(filename).stem.strip()[:60] or "我的教师",
                    "rig_type": "inochi2d", "inochi2d": {"model": "model.inp"},
                    "portrait": image, "sprites": {"neutral": image},
                }
                voice = VoiceProfile()
            else:
                assert images is not None
                if set(images) != set(EXPRESSION_LABELS) or not draft.name:
                    raise PersonaError("请填写角色名称，并提供全部六张差分图。")
                package = staging
                (package / "sprites").mkdir()
                sprites: dict[str, str] = {}
                for expression, (filename, data) in images.items():
                    suffix = Path(filename).suffix.lower()
                    if suffix not in _RASTER or not _image_header(data[:12], suffix):
                        raise PersonaError(f"{expression} 需要 PNG 或 WebP 图像。")
                    if len(data) > _MAX_ASSET_BYTES:
                        raise PersonaError("单张差分图不得超过 24 MiB。")
                    relative = f"sprites/{expression}{suffix}"
                    (package / relative).write_bytes(data)
                    sprites[expression] = relative
                manifest = {
                    "id": "custom_" + uuid4().hex[:12], "name": draft.name, "rig_type": "sprite",
                    "portrait": sprites["neutral"], "sprites": sprites,
                }
                voice = VoiceProfile()
            manifest.update({key: fields[key] for key in ("id", "name", "description") if key in fields})
            manifest["voice"] = voice.model_copy(update={
                key: fields[key] for key in VoiceProfile.model_fields if key in fields
            }).model_dump()
            _write_manifest(package, manifest)
            yield self._validated_package(package, inp_info=inp_info)

    def import_package(
        self, draft: PersonaDraft, *, zip_data: bytes | None = None,
        images: dict[str, tuple[str, bytes]] | None = None,
        model: tuple[str, bytes] | None = None, portrait: tuple[str, bytes] | None = None,
    ) -> PersonaRecord:
        with self._prepare_package(draft, zip_data=zip_data, images=images, model=model, portrait=portrait) as record:
            persona_id = record.character.id
            destination = self.user_dir / persona_id
            if self._builtin(persona_id) or destination.exists() or _is_link(destination):
                raise PersonaConflict(f"角色 ID「{persona_id}」已存在；请使用不同的 ID。")
            try:
                record.directory.rename(destination)
            except OSError as error:
                if destination.exists():
                    raise PersonaConflict(f"角色 ID「{persona_id}」已存在；请使用不同的 ID。") from error
                raise
            return PersonaRecord(record.character, destination, record.source, record.files)

    def preview_package(
        self, draft: PersonaDraft, *, zip_data: bytes | None = None,
        model: tuple[str, bytes] | None = None, portrait: tuple[str, bytes] | None = None,
    ) -> dict:
        with self._prepare_package(draft, zip_data=zip_data, model=model, portrait=portrait) as record:
            portrait_file, media_type = self.asset(record, record.character.portrait)
            thumbnail = None
            if portrait_file.stat().st_size <= 2 * 1024 * 1024:
                thumbnail = f"data:{media_type};base64,{b64encode(portrait_file.read_bytes()).decode('ascii')}"
            return {"id": record.character.id, "name": record.character.name,
                    "description": record.description, "portrait": thumbnail,
                    "rig_type": record.character.rig_type,
                    "voice": record.voice.model_dump()}

    def delete(self, persona_id: str) -> None:
        if not re.fullmatch(_ID, persona_id) or _is_link(self.user_dir):
            raise FileNotFoundError(persona_id)
        if self._builtin(persona_id):
            raise PersonaConflict("内置角色不能删除。")
        record = self.get(persona_id)
        if record is None or record.source != "user":
            raise FileNotFoundError(persona_id)
        # Hide the package before removal, so the live catalog cannot observe a partial delete.
        with tempfile.TemporaryDirectory(prefix=".persona-delete-", dir=self.user_dir) as temporary:
            record.directory.rename(Path(temporary) / persona_id)
