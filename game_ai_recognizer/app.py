import os
import sys
import json
import argparse
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

from core.analyzer import analyze_image


def main():
    parser = argparse.ArgumentParser(description="Game AI Recognizer - 第一版")
    parser.add_argument("image", help="游戏截图路径")
    parser.add_argument("--output", "-o", help="输出 JSON 路径（默认自动生成）")
    parser.add_argument("--view", "-v", action="store_true", help="分析完成后启动调试 UI")
    args = parser.parse_args()

    if not os.path.exists(args.image):
        print(f"错误：图片不存在: {args.image}")
        sys.exit(1)

    print(f"\n[分析] {args.image}")
    result = analyze_image(args.image)

    # 保存 JSON
    base_name = os.path.splitext(os.path.basename(args.image))[0]
    result_dir = os.path.join("storage", "results")
    os.makedirs(result_dir, exist_ok=True)
    output_path = args.output or os.path.join(result_dir, f"{base_name}.json")

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    # 打印结果
    print(f"\n[结果] 保存至: {output_path}")
    print(f"[调试] 图片: {result.get('debug_image', 'N/A')}")
    print(f"[场景] {result['scene']} / {result['state']}")
    print(f"[可点击] {len(result['clickables'])} 个区域")

    for c in result["clickables"]:
        print(f"   - {c['id']}: {c['name']} ({c['type']}) bbox={c['bbox']} conf={c['confidence']:.2f}")

    if args.view:
        print("\n[启动] 调试界面...")
        from ui.debug_viewer import launch_viewer
        launch_viewer(args.image, result)


if __name__ == "__main__":
    main()
