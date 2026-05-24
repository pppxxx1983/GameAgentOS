from typing import List, Dict
from services.vlm_client import UnifiedVLClient


class VLMDetector:
    def __init__(self):
        self.client = UnifiedVLClient()

    def detect(self, image_path: str) -> List[Dict]:
        return self.client.detect(image_path)
