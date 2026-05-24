"""
Template Matcher

提供多种模板匹配算法：
- TM_CCOEFF_NORMED: 归一化相关系数 (默认)
- pHash: 感知哈希
- dHash: 差异哈希
- MSE: 均方误差
"""

import cv2
import numpy as np
from typing import Tuple


class TemplateMatcher:
    """模板匹配器，支持多种匹配算法。"""

    METHOD_TM = "template_match"
    METHOD_PHASH = "phash"
    METHOD_DHASH = "dhash"
    METHOD_MSE = "mse"

    def __init__(self, method: str = METHOD_TM):
        self.method = method

    def match(self, image: np.ndarray, template: np.ndarray) -> float:
        """
        返回匹配分数 [0.0, 1.0]，越高越相似。
        """
        if self.method == self.METHOD_TM:
            return self._template_match(image, template)
        elif self.method == self.METHOD_PHASH:
            return self._phash_match(image, template)
        elif self.method == self.METHOD_DHASH:
            return self._dhash_match(image, template)
        elif self.method == self.METHOD_MSE:
            return self._mse_match(image, template)
        else:
            raise ValueError(f"Unknown match method: {self.method}")

    def _template_match(self, image: np.ndarray, template: np.ndarray) -> float:
        """OpenCV 模板匹配，返回最佳匹配分数。"""
        if image.shape[0] < template.shape[0] or image.shape[1] < template.shape[1]:
            # 如果图像比模板小，交换一下
            image, template = template, image

        result = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, _ = cv2.minMaxLoc(result)
        return float(max_val)

    def _phash_match(self, image: np.ndarray, template: np.ndarray) -> float:
        """感知哈希匹配，对缩放/亮度变化鲁棒。"""
        h1 = self._phash(image)
        h2 = self._phash(template)
        return 1.0 - (self._hamming_distance(h1, h2) / 64.0)

    def _dhash_match(self, image: np.ndarray, template: np.ndarray) -> float:
        """差异哈希匹配，对渐变背景效果好。"""
        h1 = self._dhash(image)
        h2 = self._dhash(template)
        return 1.0 - (self._hamming_distance(h1, h2) / 64.0)

    def _mse_match(self, image: np.ndarray, template: np.ndarray) -> float:
        """均方误差匹配，要求尺寸完全一致。"""
        if image.shape != template.shape:
            template = cv2.resize(template, (image.shape[1], image.shape[0]))
        mse = np.mean((image.astype(float) - template.astype(float)) ** 2)
        # 归一化到 [0, 1]
        return max(0.0, 1.0 - mse / (255.0 * 255.0))

    @staticmethod
    def _phash(image: np.ndarray, hash_size: int = 8) -> int:
        """计算感知哈希。"""
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
        resized = cv2.resize(gray, (32, 32))
        dct = cv2.dct(np.float32(resized))
        dct_low = dct[:hash_size, :hash_size]
        avg = (dct_low.sum() - dct_low[0, 0]) / (hash_size * hash_size - 1)
        bits = []
        for i in range(hash_size):
            for j in range(hash_size):
                if (i, j) == (0, 0):
                    continue
                bits.append(1 if dct_low[i, j] > avg else 0)
        return sum(b << i for i, b in enumerate(bits))

    @staticmethod
    def _dhash(image: np.ndarray, hash_size: int = 8) -> int:
        """计算差异哈希。"""
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
        resized = cv2.resize(gray, (hash_size + 1, hash_size))
        diff = resized[:, 1:] > resized[:, :-1]
        return sum(int(diff[i, j]) << (i * hash_size + j)
                   for i in range(hash_size) for j in range(hash_size))

    @staticmethod
    def _hamming_distance(a: int, b: int) -> int:
        """计算两个哈希的汉明距离。"""
        x = a ^ b
        count = 0
        while x:
            count += 1
            x &= x - 1
        return count
