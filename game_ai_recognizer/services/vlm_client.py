"""
多源 VLM 统一客户端
- OFOX (gpt-5.5 / gpt-4o fallback)
- DashScope (qwen-vl-max)

环境变量:
    OFOX_API_KEY        -> ofox.ai (gpt-5.5)
    DASHSCOPE_API_KEY   -> 阿里云 dashscope (qwen-vl-max)

优先级：OFOX > DashScope；单个源失败自动 fallback 到下一个可用源。
"""

import os
import base64
import json
import re
import logging
from pathlib import Path
from typing import Dict, List, Optional

from openai import OpenAI, APIError

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

def _prepare_image(image_path: str) -> str:
    """压缩图片并返回 base64 JPEG（边长不超过 1024）"""
    from PIL import Image
    import io

    with Image.open(image_path) as img:
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        max_edge = 1024
        if max(img.width, img.height) > max_edge:
            ratio = max_edge / max(img.width, img.height)
            img = img.resize(
                (int(img.width * ratio), int(img.height * ratio)),
                Image.Resampling.LANCZOS,
            )
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        return base64.b64encode(buf.getvalue()).decode("ascii")


def _extract_json(text: str) -> List[Dict]:
    """从模型返回文本中提取 JSON 数组"""
    # 1. 尝试 ```json 代码块
    m = re.search(r"```json\s*(.*?)\s*```", text, re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(1))
            return data if isinstance(data, list) else [data]
        except json.JSONDecodeError:
            pass

    # 2. 尝试直接找中括号包裹的数组
    m2 = re.search(r"(\[.*?\])", text, re.DOTALL)
    if m2:
        try:
            data = json.loads(m2.group(1))
            return data if isinstance(data, list) else [data]
        except json.JSONDecodeError:
            pass

    # 3. 尝试直接解析整段文本为 JSON
    try:
        data = json.loads(text.strip())
        return data if isinstance(data, list) else [data]
    except json.JSONDecodeError:
        pass

    logger.warning("VLM response JSON parse failed, raw: %s", text[:500])
    return []


# ---------------------------------------------------------------------------
# OFOX Client (gpt-5.5 / gpt-4o)
# ---------------------------------------------------------------------------

class OfoxVLClient:
    """ofox.ai 视觉模型客户端，默认 gpt-5.5，失败自动 fallback 到 gpt-4o"""

    DEFAULT_URL = "https://api.ofox.ai/v1"
    FALLBACK_MODELS = ["openai/gpt-5.5", "openai/gpt-4o"]

    def __init__(self, api_key: Optional[str] = None, model: str = "openai/gpt-5.5"):
        self.api_key = api_key or os.environ.get("OFOX_API_KEY", "")
        self.model = model
        self.base_url = self.DEFAULT_URL
        self._client: Optional[OpenAI] = None

    def is_ready(self) -> bool:
        return bool(self.api_key)

    def _get_client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(base_url=self.base_url, api_key=self.api_key)
        return self._client

    def call(self, image_path: str, prompt: str, max_tokens: int = 4096, timeout: int = 120) -> str:
        """返回模型原始文本；所有模型都失败则抛出最后一个异常"""
        if not self.is_ready():
            raise RuntimeError("OFOX_API_KEY not set")

        image_b64 = _prepare_image(image_path)
        models = [self.model] + [m for m in self.FALLBACK_MODELS if m != self.model]
        last_err = ""

        for model in models:
            logger.info("[OfoxVL] TRY model=%s | file=%s", model, image_path)
            try:
                resp = self._get_client().chat.completions.create(
                    model=model,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "image_url",
                                    "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"},
                                },
                                {"type": "text", "text": prompt},
                            ],
                        }
                    ],
                    stream=False,
                    temperature=0,
                    max_tokens=max_tokens,
                    timeout=timeout,
                )
                content = (resp.choices[0].message.content or "").strip()
                logger.info("[OfoxVL] OK model=%s | len=%d", model, len(content))
                return content
            except (APIError, TimeoutError, ConnectionError) as e:
                last_err = str(e)
                logger.warning("[OfoxVL] FAIL model=%s | %s", model, e)
            except Exception as e:
                last_err = f"Unexpected: {e}"
                logger.warning("[OfoxVL] UNEXPECTED FAIL model=%s | %s", model, e)

        raise RuntimeError(f"OfoxVL all models failed: {last_err}")


# ---------------------------------------------------------------------------
# DashScope Client (qwen-vl-max)
# ---------------------------------------------------------------------------

class DashScopeVLClient:
    """阿里云 DashScope qwen-vl-max 视觉模型客户端（OpenAI 兼容格式）"""

    DEFAULT_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    DEFAULT_MODEL = "qwen-vl-max"

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.environ.get("DASHSCOPE_API_KEY", "")
        self.model = self.DEFAULT_MODEL
        self.base_url = self.DEFAULT_URL
        self._client: Optional[OpenAI] = None

    def is_ready(self) -> bool:
        return bool(self.api_key)

    def _get_client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(base_url=self.base_url, api_key=self.api_key)
        return self._client

    def call(self, image_path: str, prompt: str, max_tokens: int = 4096, timeout: int = 120) -> str:
        """返回模型原始文本"""
        if not self.is_ready():
            raise RuntimeError("DASHSCOPE_API_KEY not set")

        image_b64 = _prepare_image(image_path)
        logger.info("[DashScopeVL] TRY model=%s | file=%s", self.model, image_path)

        try:
            resp = self._get_client().chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"},
                            },
                            {"type": "text", "text": prompt},
                        ],
                    }
                ],
                stream=False,
                temperature=0,
                max_tokens=max_tokens,
                timeout=timeout,
            )
            content = (resp.choices[0].message.content or "").strip()
            logger.info("[DashScopeVL] OK model=%s | len=%d", self.model, len(content))
            return content
        except (APIError, TimeoutError, ConnectionError) as e:
            logger.error("[DashScopeVL] FAIL | %s", e)
            raise RuntimeError(f"DashScope API failed: {e}") from e
        except Exception as e:
            logger.error("[DashScopeVL] UNEXPECTED FAIL | %s", e)
            raise


# ---------------------------------------------------------------------------
# Unified Client —— detector 直接用这个
# ---------------------------------------------------------------------------

class UnifiedVLClient:
    """
    统一 VLM 客户端。
    默认调用顺序: OFOX (gpt-5.5) -> DashScope (qwen-vl-max)
    只要有一个可用，就自动 fallback。
    """

    def __init__(
        self,
        ofox_key: Optional[str] = None,
        dashscope_key: Optional[str] = None,
    ):
        self.ofox = OfoxVLClient(api_key=ofox_key)
        self.dashscope = DashScopeVLClient(api_key=dashscope_key)

    def is_ready(self) -> bool:
        return self.ofox.is_ready() or self.dashscope.is_ready()

    def load_prompt(self) -> str:
        """加载 config/prompt_clickable.txt"""
        prompt_path = Path(__file__).parent.parent / "config" / "prompt_clickable.txt"
        if prompt_path.exists():
            return prompt_path.read_text(encoding="utf-8")
        return (
            "分析这张游戏截图，找出所有可点击的 UI 元素。\n"
            "包括但不限于：按钮、输入框、图标、关闭按钮(X)、返回箭头、菜单按钮、复选框等。\n"
            "对每一个元素输出 name, type, bbox, text, reason。只输出 JSON 数组。"
        )

    def detect(self, image_path: str) -> List[Dict]:
        """
        输入图片路径，返回解析后的可点击区域列表。
        未配置任何 API Key 时返回空列表，不阻断流程。
        """
        if not self.is_ready():
            logger.info("No VLM API key configured (OFOX_API_KEY / DASHSCOPE_API_KEY), skip VLM detection.")
            return []

        prompt = self.load_prompt()
        raw_text = ""

        # 1. 优先 OFOX
        if self.ofox.is_ready():
            try:
                raw_text = self.ofox.call(image_path, prompt)
            except Exception as e:
                logger.warning("OfoxVL failed, try fallback: %s", e)

        # 2. OFOX 失败或未配置 -> DashScope
        if not raw_text and self.dashscope.is_ready():
            try:
                raw_text = self.dashscope.call(image_path, prompt)
            except Exception as e:
                logger.error("DashScopeVL also failed: %s", e)

        if not raw_text:
            return []

        # 3. 解析 JSON
        regions = _extract_json(raw_text)
        results = []
        for i, r in enumerate(regions):
            bbox = r.get("bbox", [0, 0, 10, 10])
            bbox = [int(v) for v in bbox]
            results.append({
                "id": f"vlm_{i + 1:03d}",
                "name": r.get("name", "未知元素"),
                "type": r.get("type", "button"),
                "bbox": bbox,
                "text": r.get("text", ""),
                "confidence": 0.85,
                "source": ["vlm"],
                "reason": r.get("reason", "VLM视觉识别"),
            })
        return results
