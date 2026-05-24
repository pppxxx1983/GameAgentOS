"""
Image Lifecycle Policy

定义图片资源从产生到销毁的完整生命周期：
- 实时帧：内存缓存 -> (可选)磁盘缓存 -> 淘汰
- 模板：创建 -> 永久保存 -> 加载使用
- 样本：自动/手动采集 -> 保存 -> (定期)清理/归档
- 临时文件：产生 -> 使用 -> (定时/定量)清理
"""

import json
import time
import shutil
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .image_codec import ImageCodec, SaveOptions, ImageFormat


@dataclass
class FramePolicy:
    """实时帧的生命周期策略。"""
    # 内存中保留多少帧
    max_memory_frames: int = 30
    # 内存中保留实际图像数据的帧数（更少，省内存）
    max_frame_data_in_memory: int = 5
    # 是否启用磁盘缓存
    disk_enabled: bool = False
    # 磁盘缓存最大帧数
    max_disk_frames: int = 300
    # 磁盘缓存保存格式
    disk_format: SaveOptions = None

    def __post_init__(self):
        if self.disk_format is None:
            self.disk_format = SaveOptions(
                format=ImageFormat.JPG, quality=85
            )


@dataclass
class TemplatePolicy:
    """模板的生命周期策略。"""
    # 保存格式（模板必须用无损格式）
    save_format: SaveOptions = None
    # 内存中缓存多少模板
    max_cache_count: int = 50

    def __post_init__(self):
        if self.save_format is None:
            self.save_format = SaveOptions(
                format=ImageFormat.PNG, png_compression=3
            )


@dataclass
class SamplePolicy:
    """样本的生命周期策略。"""
    # 保存格式
    save_format: SaveOptions = None
    # 自动保存条件
    auto_save_unknown: bool = True      # 未知界面自动保存
    auto_save_low_confidence: bool = True  # 低置信度自动保存
    low_confidence_threshold: float = 0.6
    # 清理策略
    max_samples_per_label: int = 500    # 每标签最多保留多少样本
    max_total_samples: int = 5000       # 总共最多保留多少样本
    max_age_days: int = 30              # 超过多少天的样本自动清理
    # 归档（不删除，移到归档目录）
    archive_enabled: bool = False
    archive_after_days: int = 14

    def __post_init__(self):
        if self.save_format is None:
            self.save_format = SaveOptions(
                format=ImageFormat.JPG, quality=90
            )


@dataclass
class CachePolicy:
    """临时缓存的生命周期策略。"""
    # 缓存目录最大容量（MB）
    max_size_mb: int = 500
    # 文件最大存活时间（小时）
    max_age_hours: int = 24
    # 清理间隔（秒）
    cleanup_interval_sec: int = 3600
    # 退出时是否清理
    cleanup_on_exit: bool = True


class LifecycleManager:
    """
    生命周期管理器。

    负责：
    1. 根据策略自动保存/清理资源
    2. 定时清理过期缓存
    3. 监控存储使用情况
    4. 手动触发归档/清理
    """

    def __init__(
        self,
        project_root: Path,
        frame_policy: Optional[FramePolicy] = None,
        template_policy: Optional[TemplatePolicy] = None,
        sample_policy: Optional[SamplePolicy] = None,
        cache_policy: Optional[CachePolicy] = None,
    ):
        self.project_root = Path(project_root)

        self.frame_policy = frame_policy or FramePolicy()
        self.template_policy = template_policy or TemplatePolicy()
        self.sample_policy = sample_policy or SamplePolicy()
        self.cache_policy = cache_policy or CachePolicy()

        # 目录
        self.cache_dir = self.project_root / "data" / "cache"
        self.archive_dir = self.project_root / "data" / "archive"
        self.samples_dir = self.project_root / "data" / "samples"

        self._last_cleanup_time: float = 0

    # ==================================================================
    #  策略查询
    # ==================================================================

    def should_auto_save_sample(
        self,
        screen: str,
        confidence: float,
        source: str = "auto",
    ) -> bool:
        """判断是否应该自动保存样本。"""
        if source == "user_correct":
            return True  # 用户纠正的样本永远保存

        if self.sample_policy.auto_save_unknown and screen == "unknown":
            return True

        if self.sample_policy.auto_save_low_confidence:
            if confidence < self.sample_policy.low_confidence_threshold:
                return True

        return False

    def should_cleanup_cache(self) -> bool:
        """判断是否应该执行缓存清理。"""
        now = time.time()
        if now - self._last_cleanup_time < self.cache_policy.cleanup_interval_sec:
            return False
        return True

    # ==================================================================
    #  定时清理
    # ==================================================================

    def cleanup_cache(self, force: bool = False):
        """清理临时缓存目录。"""
        if not force and not self.should_cleanup_cache():
            return

        self._last_cleanup_time = time.time()
        removed = 0
        freed_bytes = 0

        if not self.cache_dir.exists():
            return

        now = time.time()
        max_age_sec = self.cache_policy.max_age_hours * 3600

        for path in self.cache_dir.rglob("*"):
            if not path.is_file():
                continue

            age = now - path.stat().st_mtime
            if age > max_age_sec:
                freed_bytes += path.stat().st_size
                path.unlink()
                removed += 1

        # 如果还是超容量，按时间从旧到新删除
        total_size = self._get_dir_size(self.cache_dir)
        max_bytes = self.cache_policy.max_size_mb * 1024 * 1024

        if total_size > max_bytes:
            files = sorted(
                [p for p in self.cache_dir.rglob("*") if p.is_file()],
                key=lambda p: p.stat().st_mtime,
            )
            for path in files:
                if total_size <= max_bytes:
                    break
                total_size -= path.stat().st_size
                freed_bytes += path.stat().st_size
                path.unlink()
                removed += 1

        if removed > 0:
            print(f"[Lifecycle] Cache cleanup: removed {removed} files, freed {freed_bytes/1024/1024:.1f} MB")

    def cleanup_samples(self, dry_run: bool = False) -> Dict[str, int]:
        """
        清理过期样本。

        Returns:
            {label: removed_count}
        """
        if not self.samples_dir.exists():
            return {}

        now = time.time()
        max_age_sec = self.sample_policy.max_age_days * 86400
        removed_by_label: Dict[str, int] = {}

        # 遍历各标签目录
        for label_dir in self.samples_dir.iterdir():
            if not label_dir.is_dir():
                continue
            label = label_dir.name
            removed = 0

            # 获取该目录下所有样本文件
            samples = []
            for path in label_dir.glob("*.jpg"):
                samples.append((path, path.stat().st_mtime))
            for path in label_dir.glob("*.png"):
                samples.append((path, path.stat().st_mtime))

            # 按时间排序（旧的在前面）
            samples.sort(key=lambda x: x[1])

            # 1. 按年龄清理
            for path, mtime in samples:
                age = now - mtime
                if age > max_age_sec:
                    if not dry_run:
                        self._archive_or_delete(path, label)
                    removed += 1

            # 2. 按数量限制清理（保留最新的）
            remaining = [p for p, _ in samples]
            max_count = self.sample_policy.max_samples_per_label
            while len(remaining) > max_count:
                oldest = remaining.pop(0)
                if not dry_run:
                    self._archive_or_delete(oldest, label)
                removed += 1

            if removed > 0:
                removed_by_label[label] = removed

        # 3. 全局总数限制
        total = sum(len(list(d.glob("*.jpg"))) + len(list(d.glob("*.png")))
                    for d in self.samples_dir.iterdir() if d.is_dir())
        if total > self.sample_policy.max_total_samples:
            print(f"[Lifecycle] Warning: total samples {total} exceeds limit {self.sample_policy.max_total_samples}")

        if removed_by_label:
            action = "Would remove" if dry_run else "Removed"
            total_removed = sum(removed_by_label.values())
            print(f"[Lifecycle] {action} {total_removed} old samples")

        return removed_by_label

    # ==================================================================
    #  归档
    # ==================================================================

    def archive_samples(self, label: Optional[str] = None):
        """将旧样本归档（不删除，移到 archive/ 目录）。"""
        if not self.sample_policy.archive_enabled:
            return

        now = time.time()
        archive_after_sec = self.sample_policy.archive_after_days * 86400

        source_dir = self.samples_dir / label if label else self.samples_dir
        if not source_dir.exists():
            return

        for path in source_dir.rglob("*.jpg"):
            age = now - path.stat().st_mtime
            if age > archive_after_sec:
                rel = path.relative_to(self.samples_dir)
                dest = self.archive_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(dest))
                print(f"[Lifecycle] Archived: {path} -> {dest}")

    # ==================================================================
    #  存储监控
    # ==================================================================

    def get_storage_report(self) -> Dict:
        """获取各目录的存储使用报告。"""
        report = {
            "project_root": str(self.project_root),
            "total_mb": 0,
            "breakdown": {},
        }

        dirs = {
            "recordings": self.project_root / "recordings",
            "templates": self.project_root / "game" / "templates",
            "samples": self.samples_dir,
            "cache": self.cache_dir,
            "archive": self.archive_dir,
        }

        for name, dir_path in dirs.items():
            if dir_path.exists():
                size = self._get_dir_size(dir_path)
                report["breakdown"][name] = {
                    "path": str(dir_path),
                    "size_mb": round(size / 1024 / 1024, 2),
                    "file_count": len(list(dir_path.rglob("*"))) if dir_path.exists() else 0,
                }
                report["total_mb"] += report["breakdown"][name]["size_mb"]

        return report

    def print_storage_report(self):
        """打印存储报告。"""
        report = self.get_storage_report()
        print("=" * 50)
        print(f"Storage Report - Total: {report['total_mb']:.1f} MB")
        print("-" * 50)
        for name, info in report["breakdown"].items():
            print(f"  {name:12s}: {info['size_mb']:8.1f} MB  ({info['file_count']} files)")
        print("=" * 50)

    # ==================================================================
    #  策略持久化
    # ==================================================================

    def save_policy(self, path: Optional[Path] = None):
        """保存策略配置到 JSON。"""
        if path is None:
            path = self.project_root / "config" / "image_lifecycle.json"
        path.parent.mkdir(parents=True, exist_ok=True)

        data = {
            "frame": asdict(self.frame_policy),
            "template": asdict(self.template_policy),
            "sample": asdict(self.sample_policy),
            "cache": asdict(self.cache_policy),
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)

    def load_policy(self, path: Optional[Path] = None):
        """从 JSON 加载策略配置。"""
        if path is None:
            path = self.project_root / "config" / "image_lifecycle.json"
        if not path.exists():
            return

        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        # 简化处理：只加载数值字段
        if "frame" in data:
            for k, v in data["frame"].items():
                if hasattr(self.frame_policy, k) and not k.endswith("_format"):
                    setattr(self.frame_policy, k, v)
        if "sample" in data:
            for k, v in data["sample"].items():
                if hasattr(self.sample_policy, k) and not k.endswith("_format"):
                    setattr(self.sample_policy, k, v)
        if "cache" in data:
            for k, v in data["cache"].items():
                if hasattr(self.cache_policy, k):
                    setattr(self.cache_policy, k, v)

    # ==================================================================
    #  Private
    # ==================================================================

    def _archive_or_delete(self, path: Path, label: str):
        """根据策略决定归档还是删除。"""
        if self.sample_policy.archive_enabled:
            rel = path.relative_to(self.samples_dir)
            dest = self.archive_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(dest))
        else:
            path.unlink()

    @staticmethod
    def _get_dir_size(path: Path) -> int:
        """计算目录总大小（字节）。"""
        total = 0
        if not path.exists():
            return 0
        for p in path.rglob("*"):
            if p.is_file():
                total += p.stat().st_size
        return total
