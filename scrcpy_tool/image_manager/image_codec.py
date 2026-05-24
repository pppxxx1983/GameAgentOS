"""
Image Codec - 图片格式、尺寸、质量的统一控制

所有图片的保存、加载、缩放、压缩都通过这里，
避免散落在各个模块中导致格式/质量不一致。
"""

import io
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional, Tuple, Union

import cv2
import numpy as np


class ImageFormat(Enum):
    """支持的图片格式。"""
    PNG = "png"      # 无损，适合模板、精确匹配
    JPG = "jpg"      # 有损压缩，适合样本库、大容量存储
    WEBP = "webp"    # 高压缩率，适合网络传输/长期归档
    BMP = "bmp"      # 无压缩原始格式，适合临时处理


@dataclass
class SaveOptions:
    """图片保存选项。"""
    format: ImageFormat = ImageFormat.PNG
    # JPG/WEBP 质量 0-100，越高质量越好文件越大
    quality: int = 95
    # 是否缩放，None 表示保持原始尺寸
    max_size: Optional[Tuple[int, int]] = None
    # PNG 压缩级别 0-9，越高文件越小但编码越慢
    png_compression: int = 3


class ImageCodec:
    """
    图片编解码器。
    
    统一管理：
    - 格式选择（PNG/JPG/WEBP）
    - 尺寸控制（原始/缩放/固定大小）
    - 质量/压缩级别
    - 内存中的编码/解码（避免频繁写磁盘）
    """

    # 默认策略：不同场景用不同格式
    DEFAULT_TEMPLATE = SaveOptions(
        format=ImageFormat.PNG,
        quality=100,
        png_compression=3,
    )

    DEFAULT_SAMPLE = SaveOptions(
        format=ImageFormat.JPG,
        quality=90,
    )

    DEFAULT_CACHE = SaveOptions(
        format=ImageFormat.JPG,
        quality=85,
    )

    DEFAULT_PREVIEW = SaveOptions(
        format=ImageFormat.JPG,
        quality=70,
        max_size=(320, 320),
    )

    @classmethod
    def encode(
        cls,
        image: np.ndarray,
        options: Optional[SaveOptions] = None,
    ) -> bytes:
        """
        将 numpy 数组编码为字节（内存中，不写磁盘）。
        
        Returns:
            编码后的图片字节数据
        """
        if options is None:
            options = SaveOptions()

        # 先处理尺寸
        image = cls._resize_if_needed(image, options.max_size)

        fmt = options.format
        ext = f".{fmt.value}"

        if fmt == ImageFormat.PNG:
            # PNG 用压缩级别
            params = [cv2.IMWRITE_PNG_COMPRESSION, options.png_compression]
            ok, buf = cv2.imencode(ext, image, params)

        elif fmt == ImageFormat.JPG:
            quality = max(0, min(100, options.quality))
            params = [cv2.IMWRITE_JPEG_QUALITY, quality]
            ok, buf = cv2.imencode(ext, image, params)

        elif fmt == ImageFormat.WEBP:
            quality = max(0, min(100, options.quality))
            params = [cv2.IMWRITE_WEBP_QUALITY, quality]
            ok, buf = cv2.imencode(ext, image, params)

        elif fmt == ImageFormat.BMP:
            ok, buf = cv2.imencode(ext, image)

        else:
            raise ValueError(f"Unsupported format: {fmt}")

        if not ok:
            raise RuntimeError("Image encoding failed")

        return buf.tobytes()

    @classmethod
    def decode(cls, data: bytes) -> np.ndarray:
        """将字节解码为 numpy 数组（BGR 格式）。"""
        buf = np.frombuffer(data, dtype=np.uint8)
        image = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError("Image decoding failed")
        return image

    @classmethod
    def save(
        cls,
        path: Union[str, Path],
        image: np.ndarray,
        options: Optional[SaveOptions] = None,
    ) -> int:
        """
        保存图片到磁盘，返回文件大小（字节）。
        
        自动根据 options.format 确定文件扩展名。
        """
        path = Path(path)
        data = cls.encode(image, options)

        # 确保扩展名正确
        if options:
            correct_ext = f".{options.format.value}"
            if path.suffix.lower() != correct_ext:
                path = path.with_suffix(correct_ext)

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return len(data)

    @classmethod
    def load(cls, path: Union[str, Path]) -> np.ndarray:
        """从磁盘加载图片（BGR 格式）。"""
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"Image not found: {path}")

        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError(f"Failed to load image: {path}")
        return image

    @classmethod
    def get_file_size(cls, path: Union[str, Path]) -> int:
        """获取图片文件大小（字节）。"""
        return Path(path).stat().st_size

    @classmethod
    def get_image_size(cls, path: Union[str, Path]) -> Tuple[int, int]:
        """获取图片尺寸 (width, height)，不加载完整图像。"""
        # OpenCV 的 imread 会加载完整图像，对于大文件比较慢
        # 这里用更轻量的方式：只读文件头
        from PIL import Image as PILImage
        with PILImage.open(path) as img:
            return img.size

    # ------------------------------------------------------------------ #
    #  尺寸控制工具
    # ------------------------------------------------------------------ #

    @classmethod
    def resize_to_fit(
        cls,
        image: np.ndarray,
        max_width: int,
        max_height: int,
        keep_aspect: bool = True,
    ) -> np.ndarray:
        """
        缩放图像以适应最大尺寸。
        
        Args:
            image: 输入图像
            max_width: 最大宽度
            max_height: 最大高度
            keep_aspect: 是否保持宽高比
        """
        h, w = image.shape[:2]

        if w <= max_width and h <= max_height:
            return image

        if keep_aspect:
            scale = min(max_width / w, max_height / h)
            new_w = int(w * scale)
            new_h = int(h * scale)
        else:
            new_w = max_width
            new_h = max_height

        return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)

    @classmethod
    def resize_exact(
        cls,
        image: np.ndarray,
        width: int,
        height: int,
    ) -> np.ndarray:
        """缩放到精确尺寸（可能改变宽高比）。"""
        return cv2.resize(image, (width, height), interpolation=cv2.INTER_LINEAR)

    @classmethod
    def resize_for_template(
        cls,
        image: np.ndarray,
        design_size: Tuple[int, int],
        current_size: Tuple[int, int],
    ) -> np.ndarray:
        """
        将图像缩放到设计分辨率（用于模板统一）。
        
        例如：手机实际分辨率 1080x2400，设计分辨率 1080x2400，
        则不需要缩放。如果实际分辨率不同，则缩放到设计分辨率。
        """
        if current_size == design_size:
            return image
        return cv2.resize(image, design_size, interpolation=cv2.INTER_LINEAR)

    @classmethod
    def create_thumbnail(
        cls,
        image: np.ndarray,
        size: Tuple[int, int] = (160, 160),
    ) -> np.ndarray:
        """创建缩略图（保持比例，居中裁剪为正方形）。"""
        h, w = image.shape[:2]

        # 先缩放到短边匹配
        scale = max(size[0] / w, size[1] / h)
        new_w = int(w * scale)
        new_h = int(h * scale)
        resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)

        # 居中裁剪
        rh, rw = resized.shape[:2]
        y1 = (rh - size[1]) // 2
        x1 = (rw - size[0]) // 2
        return resized[y1:y1 + size[1], x1:x1 + size[0]].copy()

    # ------------------------------------------------------------------ #
    #  质量/大小预估
    # ------------------------------------------------------------------ #

    @classmethod
    def estimate_size(
        cls,
        width: int,
        height: int,
        channels: int = 3,
        options: SaveOptions = None,
    ) -> int:
        """
        预估编码后的文件大小（粗略估计）。
        
        Returns:
            预估字节数
        """
        if options is None:
            options = SaveOptions()

        raw_size = width * height * channels

        if options.format == ImageFormat.PNG:
            # PNG 压缩率因内容而异，粗略估计 30%-70%
            return int(raw_size * 0.5)
        elif options.format == ImageFormat.JPG:
            # JPG 质量 90 约 10:1 ~ 20:1 压缩
            ratio = {50: 30, 70: 20, 85: 15, 90: 12, 95: 8, 100: 5}
            q = max(50, min(100, options.quality))
            # 找到最接近的质量档位
            closest_q = min(ratio.keys(), key=lambda k: abs(k - q))
            return int(raw_size / ratio[closest_q])
        elif options.format == ImageFormat.WEBP:
            return int(raw_size * 0.15)
        else:
            return raw_size

    # ------------------------------------------------------------------ #
    #  Private
    # ------------------------------------------------------------------ #

    @staticmethod
    def _resize_if_needed(
        image: np.ndarray,
        max_size: Optional[Tuple[int, int]],
    ) -> np.ndarray:
        """如果需要，按 max_size 缩放图像。"""
        if max_size is None:
            return image
        return ImageCodec.resize_to_fit(image, max_size[0], max_size[1])


# 便捷函数（模块级直接调用）
def save_png(path, image, compression=3):
    """快速保存 PNG。"""
    opts = SaveOptions(format=ImageFormat.PNG, png_compression=compression)
    return ImageCodec.save(path, image, opts)


def save_jpg(path, image, quality=90):
    """快速保存 JPG。"""
    opts = SaveOptions(format=ImageFormat.JPG, quality=quality)
    return ImageCodec.save(path, image, opts)
