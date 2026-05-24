"""
Example: 工程管理 + 界面识别

演示如何：
1. 创建/打开工程
2. 加载游戏配置
3. 对录制视频逐帧识别
4. 输出识别结果到工程目录
"""

import sys
from pathlib import Path

from config.project import ProjectPaths, ProjectManager
from game.profile import GAME_PROFILE, get_templates_dir
from vision import ElementDetector, ScreenRecognizer, TransitionDetector


def create_or_open_project(project_path: str):
    """创建或打开工程。"""
    if ProjectPaths.is_valid_project(project_path):
        print("打开已有工程")
        return ProjectManager.open_project(project_path)
    else:
        print("创建新工程")
        return ProjectManager.create_project(project_path, game_name="MyGame")


def main():
    # ===== 1. 创建/打开工程 =====
    # 可以通过命令行参数指定工程路径
    if len(sys.argv) > 1:
        project_path = sys.argv[1]
    else:
        # 默认在当前目录下创建示例工程
        project_path = "./MyGameProject"

    project_info = create_or_open_project(project_path)
    print(f"工程名称: {project_info.get('name')}")
    print(f"游戏名称: {project_info.get('game_name')}")
    print(f"工程路径: {ProjectPaths.root()}")
    print()

    # ===== 2. 检查录制视频 =====
    recordings_dir = ProjectPaths.recordings_dir()
    video_files = list(recordings_dir.glob("*.mp4"))
    if not video_files:
        print(f"没有找到录制视频，请把 .mp4 文件放入: {recordings_dir}")
        print("也可以用 UI 录制一段后再运行本示例。")
        return

    video_path = str(video_files[0])
    print(f"使用录制视频: {video_path}")

    # ===== 3. 检查模板 =====
    templates_dir = get_templates_dir()
    template_count = len(list(templates_dir.glob("*.png"))) if templates_dir.exists() else 0
    print(f"模板数量: {template_count} (目录: {templates_dir})")
    if template_count == 0:
        print("\n警告: 没有模板图片，识别结果将全部为 unknown")
        print("请先提取模板: 参考 game/templates/README.md")
        print()

    # ===== 4. 初始化识别器 =====
    profile = GAME_PROFILE

    detector = ElementDetector(
        elements_config=profile["elements"],
        templates_dir=templates_dir,
        default_method="template_match",
    )

    transition_detector = TransitionDetector(
        diff_threshold=0.15,
        transition_cooldown=5,
    )

    recognizer = ScreenRecognizer(
        screens_config=profile["screens"],
        transitions_config=profile["transitions"],
        detector=detector,
        transition_detector=transition_detector,
        global_threshold=0.5,
    )

    # ===== 5. 逐帧识别 =====
    import cv2
    import json
    from datetime import datetime
    from collections import Counter

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        print(f"无法打开视频: {video_path}")
        return

    fps = cap.get(cv2.CAP_PROP_FPS)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    frame_interval = int(fps)  # 每秒识别 1 帧

    print(f"视频信息: {total_frames} 帧, {fps:.1f} FPS")
    print("-" * 70)

    frame_count = 0
    results = []

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame_count += 1
        if frame_count % frame_interval != 0:
            continue

        timestamp = frame_count / fps
        result = recognizer.recognize(frame)

        status = "TRANSITION" if result["is_transition"] else result["screen"]
        elements_str = ", ".join(result["elements"].keys()) if result["elements"] else "none"
        print(f"[{timestamp:06.1f}s] {status:18s} conf={result['confidence']:.2f}  [{elements_str}]")

        results.append({
            "timestamp": round(timestamp, 1),
            **result,
        })

    cap.release()

    # ===== 6. 统计与保存 =====
    print("-" * 70)
    print("识别统计:")
    screen_counts = Counter(r["screen"] for r in results)
    for screen, count in screen_counts.most_common():
        print(f"  {screen:18s}: {count:4d}s")

    # 保存到工程的 data/recognition/ 目录
    result_file = ProjectPaths.recognition_dir() / f"recognition_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(result_file, "w", encoding="utf-8") as f:
        json.dump({
            "video": video_path,
            "project": str(ProjectPaths.root()),
            "total_samples": len(results),
            "results": results,
        }, f, ensure_ascii=False, indent=2)

    print(f"\n识别结果已保存: {result_file}")


if __name__ == "__main__":
    main()
