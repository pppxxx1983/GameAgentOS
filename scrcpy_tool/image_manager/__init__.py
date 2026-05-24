"""
Image Resource Manager

统一管理项目中的所有图片资源：
- 帧缓存（最近 N 帧，内存 + 可选磁盘缓存）
- 模板管理（加载、保存、更新游戏 UI 模板）
- 样本管理（保存识别样本用于后续学习）
- 视频帧提取（从录制视频提取关键帧）
- 区域裁剪与缓存

使用方式:
    from image_manager import ImageManager
    
    im = ImageManager(ProjectPaths.root())
    
    # 添加实时帧
    frame_id = im.add_frame(frame)  # 从视频流获取的帧
    
    # 裁剪区域
    region = im.extract_region(frame_id, (0.84, 0.0, 1.0, 0.18))
    
    # 加载模板
    template = im.load_template("avatar_icon")
    
    # 保存样本
    im.save_sample(frame, label="main_city", metadata={...})
    
    # 从视频提取帧
    frames = im.extract_from_video("recordings/xxx.mp4", timestamps=[10.0, 20.0])
"""

from .manager import ImageManager
from .frame_buffer import FrameBuffer, FrameEntry
from .template_store import TemplateStore
from .sample_store import SampleStore
from .review_packet_store import ReviewPacketStore, ReviewPacket
from .image_codec import ImageCodec, SaveOptions, ImageFormat
from .lifecycle import (
    LifecycleManager, FramePolicy, TemplatePolicy,
    SamplePolicy, CachePolicy,
)

__all__ = [
    "ImageManager",
    "FrameBuffer",
    "FrameEntry",
    "TemplateStore",
    "SampleStore",
    "ReviewPacketStore",
    "ReviewPacket",
    "ImageCodec",
    "SaveOptions",
    "ImageFormat",
    "LifecycleManager",
    "FramePolicy",
    "TemplatePolicy",
    "SamplePolicy",
    "CachePolicy",
]
