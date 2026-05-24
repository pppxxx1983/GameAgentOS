# Game Templates

存放游戏 UI 元素的模板图片。

## 命名规范

模板文件名应与 `game/profile.py` 中 `ELEMENTS` 的 `template` 字段一致。

例如：
```python
"avatar_icon": {
    "template": "avatar_icon.png",
    ...
}
```

对应模板文件：`avatar_icon.png`

## 模板提取方法

### 方法 1：从录制视频截取

```python
import cv2

cap = cv2.VideoCapture("recordings/xxx.mp4")
cap.set(cv2.CAP_PROP_POS_MSEC, 60_000)  # 跳到 60 秒
ret, frame = cap.read()

# 裁剪区域（根据 profile 中的 rect 比例）
h, w = frame.shape[:2]
region = frame[int(0.84*h):int(1.00*h), int(0.00*w):int(0.18*w)]
cv2.imwrite("game/templates/avatar_icon.png", region)
```

### 方法 2：使用工具脚本

```bash
python tools/extract_template.py \
    --video recordings/xxx.mp4 \
    --time 00:01:00 \
    --element avatar_icon
```

## 模板质量要求

- **分辨率**：建议与游戏设计分辨率一致（默认 1080x2400）
- **背景干净**：尽量避免角色、特效遮挡
- **多帧验证**：同一元素在不同录制中提取 2-3 个模板，验证匹配稳定性
- **格式**：PNG（无损，避免压缩伪影）
