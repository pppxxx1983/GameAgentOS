from core.pipeline import AnalyzePipeline


def analyze_image(image_path: str) -> dict:
    """
    输入一张游戏截图，输出当前画面可点击区域。
    """
    pipeline = AnalyzePipeline()
    return pipeline.run(image_path)
