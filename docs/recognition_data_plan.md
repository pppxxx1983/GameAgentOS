# Recognition Data Plan

识别数据资产规则文档。

目的：把"帧 -> 稳定段 -> 代表帧/区域 -> 指纹/样本"这条链路上的数据流向、存储策略、生命周期固定下来，防止后续代码继续长散。

---

## 1. 数据目录语义（不可随意改路径含义）

| 目录 | 语义 | 格式 | 生命周期 | 清理策略 |
|------|------|------|----------|----------|
| `data/cache/frames/` | 临时帧缓存，供 FrameBuffer 磁盘备份 | JPG, quality=85 | 短期 | 自动 LRU，受 `max_disk_frames` 限制 |
| `data/samples/` | 样本库：hard samples、unknown 候选、用户纠正 | JPG, quality=90 | 长期 | 按标签数量上限或手动清理 |
| `game/templates/` | 正式识别模板，高质量、少量、精确匹配 | PNG, 无损 | 永久 | 不自动清理，删除需人工确认 |
| `data/decisions/` | 每次识别决策日志：时间、结果、置信度、来源 | JSONL | 中期 | 按月归档，旧日志压缩存储 |
| `data/scenes/` | Scene profile：沉淀后的场景指纹、区域特征、权重 | JSON | 永久 | 更新时保留历史版本 |

### 目录创建职责
- `ProjectPaths.ensure_all_dirs()` 负责初始化全部目录。
- `ImageManager.__init__()` 只负责确保自己直接使用的子目录存在。

---

## 2. 核心数据对象定义

### FrameEntry（帧元数据）
- `frame_id`: 唯一标识
- `timestamp`: 添加时间
- `width`, `height`: 原始尺寸
- `has_light`, `has_medium`, `has_full`: 各层当前是否可用（受 prune 影响，会实时更新）
- `phash`, `mean_brightness`, `edge_density`: 轻量特征

> 注意：`has_medium` / `has_full` 会在 `_prune()` 时同步置为 False，外部调用者必须检查后再使用对应层。

### Segment（稳定段）
- `segment_id`: 唯一标识
- `start_frame_id`, `end_frame_id`: 段边界
- `representative_frame_id`: 中间帧（避免边界残留）
- `duration_frames`: 帧数
- `avg_diff`: 段内平均 diff
- `phase`: `"stable" | "changing" | "transition"`
- `frame_ids`: 段内全部 frame_id 列表

> 语义约束：`detect()` 只输出**已闭合**的稳定段（段后有不稳定帧），且同一 `end_frame_id` 不会重复输出。

### Sample（样本）
- `sample_id`: 唯一标识
- `label`: 标签（如 `"main_city"`, `"battle"`, `"unknown"`）
- `file`: 相对路径
- `width`, `height`
- `frame_id`: 来源帧
- `screen_name`: 识别出的界面名（可能为 null）
- `confidence`: 识别置信度
- `source`: `"manual" | "auto_detect" | "vlm_teacher" | "user_correct"`
- `created_at`: 时间戳
- 可附加任意 `extra_meta`

### Decision Log（决策日志）
```json
{
  "timestamp": 1716200000.123,
  "segment_id": "seg_xxx",
  "screen": "main_city",
  "confidence": 0.92,
  "elements": {"avatar_icon": 0.95, "menu_btn": 0.88},
  "action": "recognized",
  "source": "auto"
}
```

---

## 3. 数据流转规则（Mermaid 语义）

```
frame_stream
  -> ImageManager.add_frame()
    -> FrameBuffer [light/medium/full 分层]
      -> SegmentDetector.detect()
        -> 未闭合 stable: 不输出，继续等待
        -> 已闭合 stable: Segment 对象
          -> ScreenRecognizer.recognize()
            -> 高置信命中
              -> data/decisions/ 写 decision log
              -> 可选：更新 scenes/ profile（增强指纹）
            -> 低置信但最终确认
              -> data/samples/ 存 hard sample（label=screen, source=auto_detect）
              -> data/decisions/ 写 decision log
            -> unknown 稳定段
              -> data/samples/ 存候选样本（label=unknown, source=auto_detect）
              -> data/decisions/ 写 unknown log
              -> 等待人工/VLM 标注后升为正式 scene/template
            -> 用户纠正
              -> data/samples/ 存纠正样本（label=corrected, source=user_correct, 最高优先级）
              -> game/templates/ 或 data/scenes/ 按纠正内容更新
```

### 关键约束
1. **Segment 未闭合不入库**：`detect()` 返回 None 时，任何模块不得保存样本或写决策日志。
2. **去重保证**：同一 `end_frame_id` 的 Segment 不会被识别两次。
3. **分层使用原则**：
   - 稳定性判断、diff 计算：只用 `light` 层
   - 区域预览、粗筛：优先 `medium` 层
   - 精确模板匹配、样本保存：必须用 `full` 层（检查 `has_full=True`）

---

## 4. 样本入库策略（什么时候写 disk）

| 场景 | 是否存图 | 目录 | label 规则 | source | 备注 |
|------|----------|------|------------|--------|------|
| 高置信命中 | 否 | decisions/ | screen 名 | auto_detect | 只写日志，不存图 |
| 低置信最终确认 | 是 | samples/ | screen 名 | auto_detect | 标记为 hard sample |
| unknown 稳定段 | 是 | samples/ | `unknown` | auto_detect | 存代表帧 + 区域特征，等标注 |
| 用户纠正 | 是 | samples/ | 纠正后的 screen | user_correct | 最高优先级，用于后续学习 |
| VLM 自动标注 | 是 | samples/ | VLM 给出的 label | vlm_teacher | 置信度需人工抽检 |
| 手动录制样本 | 是 | samples/ | 人工指定 | manual | 批量导入时校验尺寸 |

### 不存图的场景（只写日志）
- 连续稳定段内的高置信识别：没必要每一秒都存一张图。
- 转场期间：画面不稳定，不产生任何数据。

---

## 5. 生命周期与清理策略

### data/cache/frames/
- **保留策略**：LRU，受 `FrameBuffer.max_disk_frames` 控制。
- **清理时机**：`FrameBuffer.add()` 时自动触发 `_prune()`。
- **安全级别**：可随时删除，不影响业务。

### data/samples/
- **保留策略**：按标签设数量上限（如每个 label 最多 500 张）。
- **清理时机**：手动触发或定时任务。
- **安全级别**：删除前需确认无未标注的 unknown 样本。

### data/decisions/
- **保留策略**：保留最近 90 天原始 JSONL，旧数据按月归档为 `.gz`。
- **清理时机**：每日凌晨归档任务。
- **安全级别**：归档后 30 天可删除原始文件。

### data/scenes/
- **保留策略**：永久保留，更新时写新版本（`scene_name_v{ver}.json`）。
- **清理时机**：不自动清理，手动版本淘汰。
- **安全级别**：高，scene profile 是核心识别资产。

### game/templates/
- **保留策略**：永久保留，PNG 无损。
- **清理时机**：不自动清理。
- **安全级别**：最高，模板直接影响识别准确率。

---

## 6. 接口约定（调用前必须满足的条件）

### ImageManager.add_frame(frame, **kwargs)
- **输入**：BGR numpy 数组，任意尺寸。
- **输出**：`frame_id`（字符串）
- **副作用**：FrameBuffer 可能触发 prune，导致最老帧的 medium/full 被释放。
- **调用方注意**：如果需要保存 sample/template，应在 add_frame 后**立即**调用 `get_full_frame()` 或 `extract_region(use_layer="full")`。

### 帧读取接口（按用途显式调用，禁止混用）

| 接口 | 返回内容 | 用途 | 禁止用途 |
|------|----------|------|----------|
| `get_full_frame(frame_id)` | 完整分辨率 BGR | 模板匹配、样本保存、精确裁剪 | 无 |
| `get_medium_frame(frame_id)` | 1/4 尺寸 BGR | 预览、粗筛、候选区域分析 | 精确识别、样本保存 |
| `get_light_frame(frame_id)` | 64x64 灰度 | diff / 稳定性判断 / 轻量特征 | 识别、裁剪、展示 |
| `get_preview_frame(frame_id)` | full -> medium -> light fallback | UI 预览、调试可视化 | **任何识别链路** |
| `get_frame(frame_id)` | 兼容旧接口，等价于 `get_full_frame()` | 过渡兼容 | 新代码应显式分层 |

> 核心原则：**不要让一个 get() 同时承担"识别原图"和"预览兜底"两种语义。** 调用方必须知道自己拿到的是什么分辨率、什么色彩空间。

### SegmentDetector.detect(frame_buffer)
- **输入**：FrameBuffer 实例（至少含 `min_stable_frames + 1` 帧）
- **输出**：`Segment | None`
- **语义**：返回 None 表示"无新闭合稳定段"，不等于"没有稳定段"。
- **调用方注意**：**每帧只调一次**，不可在循环内反复调用同一 buffer 期望不同结果。

### ImageManager.save_sample(image, label, ...)
- **输入**：BGR numpy 数组（**必须**用 full 层）。
- **输出**：`sample_id`
- **约束**：`label` 不能为空字符串；`source` 必须从枚举值中选。

### ImageManager.save_template(name, image, ...)
- **输入**：BGR numpy 数组（**必须**用 full 层裁剪后的区域）。
- **输出**：`Path`
- **约束**：模板名唯一；默认覆盖已存在模板。

---

## 7. Scene Profile JSON Schema（v0.1）

`data/scenes/` 下每个 scene 保存为一个 JSON 文件，文件名：`{scene_id}.json`。

结构与设计文档 `screen_state_recognition_design.md` 第 10 节一致：

```json
{
  "scene_id": "lobby_map_001",
  "family": "lobby_or_map",
  "display_name": "主城地图",
  "created_at": "2026-05-17T00:00:00Z",
  "updated_at": "2026-05-17T00:00:00Z",
  "version": 1,
  "samples": [
    {
      "sample_id": "main_city_abc123_1716200000",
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
        "phash": 12345678901234567890,
        "dhash": 12345678901234567890,
        "color_hist": [0.1, 0.2, 0.05],
        "edge_density": 0.32
      }
    }
  ],
  "rules": [
    "has_top_right_avatar_status",
    "has_bottom_left_chat",
    "no_center_popup"
  ],
  "vlm_summary": "主城/地图自由移动界面，四角 UI 稳定，中间地图和角色变化大。",
  "transition_from": ["login", "battle"],
  "transition_to": ["battle", "menu_or_page"]
}
```

### 字段说明

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `scene_id` | string | 是 | 全局唯一标识，建议 `{family}_{序号}` |
| `family` | string | 是 | 大方向分类：`login`, `lobby_or_map`, `battle`, `menu_or_page`, `popup_or_dialog`, `loading`, `unknown` |
| `display_name` | string | 是 | 人类可读名称 |
| `version` | int | 是 | 更新时递增 |
| `samples` | array | 否 | 支撑该 scene 的样本列表 |
| `regions` | array | 是 | 指纹区域，每个区域含 rect + weight + features |
| `rules` | array | 否 | 文本规则标签，用于快速过滤 |
| `vlm_summary` | string | 否 | VLM 对 scene 的描述 |
| `transition_from/to` | array | 否 | 合法的转场来源/目标 family |

### 版本管理
- 更新 scene profile 时，`version` +1，`updated_at` 刷新。
- 旧版本可选择性保留为 `{scene_id}_v{ver}.json`，或写入版本历史数组。

---

## 8. 相关文档

- `screen_state_recognition_design.md`：系统架构设计、VLM 职责、区域评分算法、学习策略
- `recognition_data_plan.md`（本文）：数据资产规则、目录语义、生命周期、接口约定

---

## 9. 当前已知限制 & 后续迭代点

1. **未闭合稳定段不会输出**：如果用户长时间不操作，画面一直 stable，SegmentDetector 永远不会返回 Segment（直到出现变化）。这是设计如此，后续可通过"超时强制闭合"策略缓解。
2. **区域加权 diff 只覆盖默认游戏 UI 布局**：非手机游戏或横屏游戏需要自定义 `weight_mask`。
3. **VLM 标注尚未接入**：unknown 样本目前只能等待人工标注。
4. **FingerprintMatcher 尚未实现**：scene profile 的匹配逻辑（phash + color_hist + layout 综合分数）待开发。
5. **DecisionLogger 尚未实现**：`data/decisions/` 目录已预留，但写入逻辑待开发。

---

## 10. 变更记录

| 日期 | 版本 | 变更 |
|------|------|------|
| 2026-05-17 | v0.1 | 初稿：固定目录语义、流转规则、生命周期、接口约定、Scene Profile Schema |
