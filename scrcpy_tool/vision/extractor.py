"""
Feature Extractor

从图像区域提取轻量特征，用于指纹比较。
"""

import cv2
import numpy as np
from typing import Dict, Any


class FeatureExtractor:
    """特征提取器，提取多种轻量特征。"""

    def extract(self, image: np.ndarray) -> Dict[str, Any]:
        """
        提取图像的多种特征。
        
        Returns:
            {
                "phash": int,
                "dhash": int,
                "color_hist": list[float],
                "edge_density": float,
                "mean_brightness": float,
            }
        """
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image

        return {
            "phash": self._phash(gray),
            "dhash": self._dhash(gray),
            "color_hist": self._color_hist(image),
            "edge_density": self._edge_density(gray),
            "mean_brightness": float(np.mean(gray)) / 255.0,
        }

    def _phash(self, gray: np.ndarray, hash_size: int = 8) -> int:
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

    def _dhash(self, gray: np.ndarray, hash_size: int = 8) -> int:
        resized = cv2.resize(gray, (hash_size + 1, hash_size))
        diff = resized[:, 1:] > resized[:, :-1]
        return sum(int(diff[i, j]) << (i * hash_size + j)
                   for i in range(hash_size) for j in range(hash_size))

    def _color_hist(self, image: np.ndarray, bins: int = 8) -> list:
        """提取归一化的颜色直方图。"""
        if len(image.shape) == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        hist = cv2.calcHist([image], [0, 1, 2], None, [bins, bins, bins],
                            [0, 256, 0, 256, 0, 256])
        hist = cv2.normalize(hist, hist).flatten()
        return hist.tolist()

    def _edge_density(self, gray: np.ndarray) -> float:
        """计算边缘密度（Canny 边缘像素占比）。"""
        edges = cv2.Canny(gray, 50, 150)
        return float(np.count_nonzero(edges)) / (gray.shape[0] * gray.shape[1])
