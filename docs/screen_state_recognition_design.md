# 基于时间轴的屏幕状态识别与学习系统设计

## 1. 目标

当前系统不应该继续只做“单张截图识别”。游戏画面识别的核心目标应该改成：

```text
连续截图流 -> 稳定段 -> 屏幕状态 -> 指纹入库 -> 下次快速识别
```

也就是说，系统识别的不是一张图片，而是屏幕时间轴里的一个稳定状态。

最终希望得到：

```json
{
  "scene": "lobby_map",
  "state": "stable",
  "confidence": 0.91,
  "segment_id": "seg_0007",
  "source": "fingerprint",
  "evidence": [
    "top_right_status_matched",
    "bottom_left_chat_matched",
    "bottom_right_action_cluster_matched"
  ]
}
```

## 2. 为什么单张截图不可靠

单张截图只有当前瞬间，没有上下文。游戏画面里经常有这些干扰：

- 角色、NPC、怪物、技能特效持续变化
- 聊天内容滚动变化
- 活动入口、公告、红点、任务文本随机变化
- OCR 对游戏字体、描边、渐变背景不稳定
- UI detector 只能发现“像按钮的区域”，不能理解场景
- VLM 单帧判断成本高，而且结果不适合每帧实时调用

所以系统应该把判断粒度从“每帧”提升到“稳定段”。

## 3. 核心架构

系统拆成 5 个核心模块：

```text
FrameBuffer
  保存最近 N 帧的轻量特征和原图路径

SegmentDetector
  判断当前屏幕是 stable / changing / transition
  形成稳定段 segment

FingerprintMatcher
  用稳定段代表帧和已有模板库快速匹配

VLMTeacher
  在低置信度、未知场景、规则冲突时调用 VLM
  让 VLM 判断场景、建议锚点区域、指出应避开的动态区域

SceneMemory
  保存 scene profile、样本、区域指纹、VLM 结论、转场关系
```

整体流程：

```text
新截图进入
  ↓
FrameBuffer 保存
  ↓
SegmentDetector 判断是否形成稳定段
  ↓
如果还在变化：不做场景识别
  ↓
如果稳定：提取代表帧和区域指纹
  ↓
FingerprintMatcher 查库
  ↓
高置信度命中：返回场景
  ↓
低置信度/未知：调用 VLMTeacher
  ↓
VLM 输出场景、锚点、避开区域
  ↓
SceneMemory 入库
  ↓
后续相似画面快速识别
```

## 4. 稳定判断

稳定判断不看语义，只看帧间差异。

第一版不要直接比较整张图，因为中心区域经常有角色、特效和地图动画。应该比较边缘 UI 区域。

推荐区域：

```json
[
  {"name": "top_left", "rect": [0.00, 0.00, 0.18, 0.25], "weight": 0.18},
  {"name": "top_right", "rect": [0.82, 0.00, 1.00, 0.20], "weight": 0.18},
  {"name": "bottom_left", "rect": [0.00, 0.70, 0.35, 1.00], "weight": 0.22},
  {"name": "bottom_right", "rect": [0.78, 0.65, 1.00, 1.00], "weight": 0.22},
  {"name": "top_center", "rect": [0.25, 0.00, 0.75, 0.18], "weight": 0.10},
  {"name": "left_mid", "rect": [0.00, 0.25, 0.22, 0.70], "weight": 0.05},
  {"name": "right_mid", "rect": [0.78, 0.20, 1.00, 0.65], "weight": 0.05},
  {"name": "center", "rect": [0.25, 0.20, 0.75, 0.75], "weight": 0.00}
]
```

第一版算法：

```python
def frame_diff(curr, prev):
    # 1. 缩小区域到低分辨率灰度图
    # 2. 计算 mean(abs(curr - prev)) / 255
    # 3. 按区域 weight 加权
    return weighted_diff

if prev_diff < 0.05 and base_diff < 0.12:
    stable_count += 1
else:
    stable_count = 0

if stable_count >= 6:
    phase = "stable"
else:
    phase = "changing"
```

这里需要两个差异：

```text
prev_diff = 当前帧 vs 上一帧
base_diff = 当前帧 vs 当前段基准帧
```

原因是有些画面每一帧变化很小，但累积几十帧后已经明显变化。只看上一帧会误判。

建议阈值：

```text
diff < 0.03      非常稳定
0.03 - 0.07      基本稳定，需要连续帧确认
0.07 - 0.15      局部变化或轻微转场
> 0.15           大变化、转场、切页
```

第一版参数：

```json
{
  "stable_threshold": 0.05,
  "base_threshold": 0.12,
  "stable_min_frames": 6,
  "transition_threshold": 0.15,
  "transition_min_frames": 3
}
```

## 5. 稳定段

稳定段是连续多帧 UI 区域变化很小的片段。

示例：

```text
frame 001-018  changing
frame 019-064  stable segment: seg_0001
frame 065-071  transition
frame 072-130  stable segment: seg_0002
```

稳定段数据结构：

```json
{
  "segment_id": "seg_0001",
  "start_frame": 19,
  "end_frame": 64,
  "duration_frames": 46,
  "representative_frame": "frame_000041.png",
  "avg_diff": 0.026,
  "phase": "stable"
}
```

代表帧可以先用稳定段中间帧。后续可以改成“最接近段内平均指纹的帧”。

## 6. 指纹区域如何产生

不要一开始要求 VLM 直接给最终区域。更稳的方式是：

```text
数据先筛候选区域
VLM 再解释候选区域
系统根据统计分数决定是否入库
```

候选区域来源：

1. 固定区域模板  
   先使用四角、边缘、中心弹窗区。

2. 网格统计  
   把画面切成 16x9 或 32x18 小块，统计每块的稳定性和区分度。

3. VLM 建议  
   VLM 给候选区域命名，并说明哪些是稳定 UI 锚点。

区域评分：

```text
region_score =
  stability * 0.35
+ uniqueness * 0.35
+ ui_density * 0.15
+ vlm_anchor_score * 0.15
- occlusion_risk
```

含义：

```text
stability          同一稳定段内变化小
uniqueness         和其他场景差异大
ui_density         该区域是否有 UI 控件、边框、图标
vlm_anchor_score   VLM 是否认为这是稳定 UI 锚点
occlusion_risk     是否容易被弹窗、特效、角色遮挡
```

## 7. 指纹内容

每个区域不要只存一种特征。建议存多种轻量特征：

```json
{
  "region": "bottom_right_action_cluster",
  "rect": [0.78, 0.65, 1.00, 1.00],
  "features": {
    "phash": "...",
    "dhash": "...",
    "color_hist": [0.1, 0.2, 0.05],
    "edge_density": 0.32,
    "ui_box_count": 4,
    "ocr_keywords": ["包裹"]
  }
}
```

匹配时不要只看 hash。推荐综合分数：

```text
match_score =
  phash_score * 0.35
+ color_hist_score * 0.25
+ layout_score * 0.25
+ ocr_score * 0.15
```

OCR 只做辅助，不做主判断。

## 8. 大方向判断

在精确 scene 之前，先判断 family。

建议 family：

```text
login
lobby_or_map
battle
menu_or_page
popup_or_dialog
loading
unknown
```

大方向判断来源：

```text
已有模板快速匹配
区域 UI 布局
颜色/亮度/边缘密度
稳定段转场路径
少量 OCR 关键词
```

示例：

```json
{
  "family": "lobby_or_map",
  "confidence": 0.74,
  "evidence": [
    "bottom_left_chat_present",
    "top_right_avatar_status_present",
    "bottom_right_action_cluster_present"
  ]
}
```

## 9. VLM 的职责

VLM 不作为实时识别主力。它是“老师”和“总结器”。

调用时机：

```text
fast_match_confidence < 0.65
第一名和第二名分数差 < 0.10
没有模板命中
检测到新稳定段，但无法归类
用户手动纠正了识别结果
定期总结多个 unknown 样本
```

VLM 输入不要只给一张图，最好给：

```text
稳定段代表帧
稳定段前一张/后一张关键帧
系统统计出的候选区域
每个区域的变化分数
当前已有 topK 匹配结果
```

VLM 输出必须结构化：

```json
{
  "family": "lobby_or_map",
  "scene_name": "主城地图",
  "state": "free_roam",
  "confidence": 0.86,
  "anchors": [
    {
      "name": "top_right_player_status",
      "rect": [0.84, 0.00, 1.00, 0.18],
      "type": "stable_ui",
      "reason": "头像和状态栏固定存在"
    },
    {
      "name": "bottom_left_chat_panel",
      "rect": [0.00, 0.70, 0.35, 1.00],
      "type": "stable_ui",
      "reason": "聊天区和快捷按钮固定存在"
    }
  ],
  "avoid_regions": [
    {
      "rect": [0.25, 0.20, 0.75, 0.75],
      "reason": "角色、NPC、地图动画变化大"
    }
  ],
  "rules": [
    "has_top_right_avatar_status",
    "has_bottom_left_chat",
    "no_center_popup"
  ]
}
```

## 10. 入库结构

不要只存模板图片。要存 scene profile。

```json
{
  "scene_id": "lobby_map_001",
  "family": "lobby_or_map",
  "display_name": "主城地图",
  "created_at": "2026-05-17T00:00:00Z",
  "samples": [
    {
      "image": "storage/samples/frame_000041.png",
      "segment_id": "seg_0001",
      "source": "vlm_teacher"
    }
  ],
  "regions": [
    {
      "name": "top_right_player_status",
      "rect": [0.84, 0.00, 1.00, 0.18],
      "weight": 0.28,
      "stability": 0.91,
      "uniqueness": 0.76,
      "features": {
        "phash": "...",
        "dhash": "...",
        "color_hist": []
      }
    }
  ],
  "rules": [
    "has_top_right_avatar_status",
    "has_bottom_left_chat",
    "no_center_popup"
  ],
  "vlm_summary": "主城/地图自由移动界面，四角 UI 稳定，中间地图和角色变化大。"
}
```

## 11. 学习策略

每次识别都记录 decision log：

```json
{
  "frame": "frame_000041.png",
  "segment_id": "seg_0001",
  "fast_match": "lobby_map_001",
  "fast_confidence": 0.74,
  "vlm_called": false,
  "final_scene": "lobby_map_001",
  "decision": "accepted"
}
```

入库决策：

```text
高置信度命中已有 scene
  -> 可以作为补充样本，但不一定立刻更新模板

低置信度但 VLM 判断为已有 scene
  -> 加入该 scene 的 hard sample
  -> 用于增强模板

VLM 判断为新 scene
  -> 创建新 scene profile

VLM 判断不确定
  -> 只保存日志，不入正式库

用户纠正
  -> 最高优先级，作为标注样本入库
```

定期总结：

```text
合并高度相似的 scene
拆分经常混淆的 state
降低不稳定区域权重
删除长期误导匹配的模板
从 hard sample 中重新提炼区域
```

## 12. 最小实现计划

第一阶段：时间轴稳定段

```text
新增 fingerprint/frame_buffer.py
新增 fingerprint/segment_detector.py
实现：
  - 读取连续帧
  - 计算区域 diff
  - 输出 stable/changing/transition
  - 生成 segment_id
```

第二阶段：基础指纹库

```text
新增 fingerprint/extractor.py
新增 fingerprint/registry.py
实现：
  - 固定区域裁剪
  - pHash/dHash/color_hist
  - scene profile JSON 保存和加载
```

第三阶段：快速匹配

```text
新增 fingerprint/matcher.py
实现：
  - 当前稳定段 vs 已有 scene profiles
  - 返回 topK
  - 判断是否高置信度命中
```

第四阶段：VLM 教师

```text
新增 services/vlm_scene_teacher.py
实现：
  - 输入代表帧、候选区域、topK 匹配
  - 输出 family/scene/state/anchors/avoid_regions/rules
  - 结果写入 SceneMemory
```

第五阶段：学习闭环

```text
新增 fingerprint/learning_engine.py
实现：
  - 决定是否调用 VLM
  - 决定是否入库
  - 记录 decision log
  - 合并/更新 scene profile
```

## 13. 第一版不要做的事

为了避免系统再次变复杂，第一版不要做这些：

```text
不要每帧调用 VLM
不要试图让 OCR 承担主识别
不要一开始做复杂机器学习模型
不要让 VLM 直接改库，必须先结构化输出，再由系统决策入库
不要把中心动态区域作为高权重指纹
不要追求一次性自动发现所有场景
```

## 14. 当前项目里的落地点

当前项目已有：

```text
core/pipeline.py
detectors/ocr_detector.py
detectors/ui_detector.py
detectors/vlm_detector.py
rules/scene_rules.py
services/ocr_client.py
services/vlm_client.py
```

建议新增：

```text
fingerprint/
  __init__.py
  frame_buffer.py
  segment_detector.py
  regions.py
  extractor.py
  matcher.py
  registry.py
  learning_engine.py

services/
  vlm_scene_teacher.py

storage/
  fingerprints/
    scenes/
    samples/
    decisions/
```

第一版可以让旧 pipeline 保持不动，新增一个时间轴识别入口：

```text
core/screen_state_tracker.py
```

后续再把 `AnalyzePipeline` 的单帧结果作为辅助信息接入。

## 15. 核心原则

最重要的原则：

```text
不要识别每张截图，识别稳定段。
不要让 VLM 做实时判断，让 VLM 做老师。
不要从规则开始，从时间轴数据里长出规则。
不要只存图片模板，存 scene profile。
不要相信单个信号，用时间一致性 + 指纹 + VLM + 用户纠正形成闭环。
```
