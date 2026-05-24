from typing import List, Dict
from services.ocr_client import OCRClient
from rules.clickable_rules import enrich_ocr_with_rules


class OCRDetector:
    def __init__(self):
        self.client = OCRClient()

    def detect(self, image_path: str) -> List[Dict]:
        raw_results = self.client.detect(image_path)
        return enrich_ocr_with_rules(raw_results)
