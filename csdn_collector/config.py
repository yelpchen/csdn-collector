"""GUI 与命令行共用的采集选项。浏览器凭证只由 session_importer 管理。"""
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from .session_importer import BASE_DIR
from .monitor import WatchItem

CONFIG_PATH = BASE_DIR / "config.yaml"


@dataclass(frozen=True)
class Settings:
    download_images: bool = True
    strip_watermark: bool = True
    overwrite: bool = False
    min_delay: float = 1.5
    max_delay: float = 3.0
    output_dir: str = "output"
    simhash_enabled: bool = True
    simhash_threshold: int = 3
    monitor_enabled: bool = False
    watch_items: tuple = ()

    def __post_init__(self):
        if not all(type(v) is bool for v in (self.download_images, self.strip_watermark, self.overwrite,
                                             self.simhash_enabled, self.monitor_enabled)):
            raise ValueError("开关必须为 true 或 false")
        if type(self.simhash_threshold) is not int or not 0 <= self.simhash_threshold <= 64:
            raise ValueError("SimHash 阈值必须为 0 到 64 的整数")
        if len({(w.kind, w.value.casefold()) for w in self.watch_items}) != len(self.watch_items):
            raise ValueError("列表中已存在该监控项")
        for value in (self.min_delay, self.max_delay):
            if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
                raise ValueError("文章间隔必须为有限的非负数")
        if self.min_delay > self.max_delay:
            raise ValueError("最小间隔不能大于最大间隔")
        if not isinstance(self.output_dir, str) or not self.output_dir.strip() or "\x00" in self.output_dir:
            raise ValueError("请设置有效的默认输出目录")

    @property
    def output_path(self) -> Path:
        return (BASE_DIR / Path(self.output_dir.strip()).expanduser()).resolve()


def load_settings(path: Path = CONFIG_PATH) -> Settings:
    if not path.exists():
        return Settings()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        if raw is None:
            return Settings()
        if not isinstance(raw, dict):
            raise ValueError("配置应为 YAML 键值对")
        raw["watch_items"] = tuple(WatchItem(**v) for v in raw.get("watch_items", []))
        return Settings(**{k: v for k, v in raw.items() if k in Settings.__dataclass_fields__})
    except (yaml.YAMLError, TypeError, OverflowError) as exc:
        raise ValueError("配置格式错误，请检查 config.yaml") from exc


def save_settings(settings: Settings, path: Path = CONFIG_PATH) -> None:
    temp = NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False)
    pending = Path(temp.name)
    try:
        with temp:
            yaml.safe_dump(asdict(settings), temp, allow_unicode=True, sort_keys=False)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
