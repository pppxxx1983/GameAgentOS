# Android Screen Recorder & Controller — 架构文档

## 1. 项目概览

基于 **scrcpy-client** + **PySide6** 的 Android 屏幕镜像、控制与录制工具。

| 能力 | 说明 |
|------|------|
| 屏幕镜像 | 通过 scrcpy-server 低延迟拉取视频流 |
| PC 反向控制 | 鼠标点击/拖拽映射为手机 touch 事件 |
| 触摸事件监测 | 通过 `adb getevent` 实时监听手机屏幕触摸 |
| 录制回放 | 同步录制视频 + 事件 JSON，支持回放与事件标注 |
| 自动设备发现 | 每 2 秒扫描 `adb devices`，自动刷新下拉列表 |

---

## 2. 目录结构

```
scrcpy_tool/
├── main.py                 # 入口：初始化 QApplication + MainWindow
├── requirements.txt        # 依赖
├── ARCHITECTURE.md         # 本文档
│
├── core/                   # 核心业务逻辑（纯后端，无 UI）
│   ├── adb_manager.py      # ADB 设备扫描、分辨率获取、getevent 信息
│   ├── scrcpy_stream.py    # scrcpy-client 视频流封装
│   ├── touch_monitor.py    # adb getevent 触摸事件监听线程
│   ├── input_controller.py # adb shell input 反向控制
│   ├── event_logger.py     # 触摸/PC 事件记录为 JSON
│   ├── recorder.py         # OpenCV VideoWriter 视频录制
│   └── settings.py         # 应用配置管理（settings.json）
│
├── ui/                     # 前端界面（PySide6 Widgets）
│   ├── main_window.py      # 主窗口：设备选择、连接控制、录制、快速按键
│   ├── video_widget.py     # 视频渲染区 + 鼠标事件转发 + 触摸标记叠加
│   ├── replay_widget.py    # 回放窗口：播放、进度条、事件列表、交互标注
│   └── settings_dialog.py  # 设置对话框：ADB 路径、scrcpy 参数、录制配置
│
├── utils/                  # 工具模块
│   └── touch_parser.py     # getevent 输出解析 + 坐标映射
│
└── recordings/             # 默认录制输出目录（视频+JSON）
```

---

## 3. 界面结构（MainWindow）

```
┌─────────────────────────────────────────────────────────────┐
│  [Device: ▼ emulator-5554]  [Connect▼] [Refresh]  [Settings] │  ← 顶部控制栏
│                                                             │
├────────────────────────────────────────┬────────────────────┤
│                                        │  Quick Actions     │
│                                        │  [Home]            │
│          VideoWidget                   │  [Back]            │
│     (视频渲染 + 触摸标记叠加)            │  [Recent Apps]     │
│                                        │  [Power]           │
│                                        ├────────────────────┤
│                                        │  Recording Info    │
│                                        │  Video: xxx.mp4    │
│                                        │  Events: xxx.json  │
└────────────────────────────────────────┴────────────────────┘
│  Ready - Connected to emulator-5554                         │  ← 状态栏
└─────────────────────────────────────────────────────────────┘
```

### 3.1 各 UI 组件职责

| 组件 | 文件 | 职责 |
|------|------|------|
| `MainWindow` | `main_window.py` | 总控：设备管理、连接/断开、录制启停、打开回放窗口、资源清理 |
| `VideoWidget` | `video_widget.py` | 视频帧显示（aspect-fit）、鼠标按压/移动/释放 → 转发为 tap/swipe、触摸标记淡入淡出 |
| `ReplayWidget` | `replay_widget.py` | 独立回放窗口：打开视频+JSON、播放/暂停/seek、事件叠加显示、鼠标交互录制新事件 |
| `SettingsDialog` | `settings_dialog.py` | 配置编辑：ADB 路径、scrcpy 码率/帧率/分辨率、录制目录/帧率 |

---

## 4. 核心功能模块

### 4.1 设备连接流程

```
┌─────────────┐     ┌──────────────┐     ┌─────────────────┐
│ ADBManager  │────▶│ ScrcpyStream │────▶│ VideoWidget     │
│ (定时扫描)   │     │ (视频流解码)  │     │ (渲染 + 标记叠加) │
└─────────────┘     └──────────────┘     └─────────────────┘
        │
        ▼
┌──────────────┐     ┌─────────────────┐
│ TouchMonitor │────▶│ InputController │
│ (getevent)   │     │ (shell input)   │
└──────────────┘     └─────────────────┘
        │                      ▲
        ▼                      │
┌──────────────┐     ┌────────┴────────┐
│ EventLogger  │◄────│  PC Mouse Event │
│ (JSON 记录)   │     │  (VideoWidget)  │
└──────────────┘     └─────────────────┘
        │
        ▼
┌──────────────┐
│ VideoRecorder│
│ (MP4 录制)    │
└──────────────┘
```

### 4.2 数据流

1. **ADBManager** 每 2s 执行 `adb devices -l`，维护设备列表
2. **ScrcpyStream** 启动 `scrcpy.Client`，在回调中缓存帧，由 QTimer 以 ~60Hz 刷新到 UI
3. **TouchMonitor** 启动子进程 `adb shell getevent -lt <dev>`，逐行解析为 `TouchEvent`
4. **VideoWidget** 收到帧后 `_draw_overlay()`：叠加 PC 标记（绿色）+ 手机触摸标记（红色）
5. **鼠标事件** 经坐标转换后通过 `InputController` 发 `adb shell input tap/swipe`
6. **录制时** `EventLogger` 记录事件时间轴，`VideoRecorder` 以固定 FPS 写入 MP4

### 4.3 坐标转换链

这是最容易出 bug 的环节，已封装在 `VideoWidget` 中：

```
Widget 坐标 ──▶ Video 坐标 ──▶ Phone 坐标
   (mouse)        (pixmap)       (1080x2400)
     ▲                                      │
     └──────────────────────────────────────┘
            InputController.tap(x, y)
```

---

## 5. 设置与配置（Settings）

配置持久化到 `settings.json`，通过 `core/settings.py` 管理。

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `adb_path` | ADB 可执行文件路径 | `"adb"` |
| `scrcpy_bitrate` | 视频码率 (bps) | `8000000` |
| `scrcpy_max_fps` | 最大帧率 | `60` |
| `scrcpy_max_width` | 限制最大宽度（0=不限制） | `0` |
| `output_dir` | 录制文件保存目录 | `"recordings"` |
| `record_fps` | 录制视频帧率 | `30.0` |
| `auto_connect` | 检测到设备时自动连接 | `false` |
| `touch_display_duration` | 触摸标记显示时长(秒) | `0.5` |

---

## 6. 关键类接口速查

### ADBManager
```python
adb = ADBManager(interval=2.0, adb_path="adb")
adb.add_listener(callback)   # 设备变化时回调 List[Device]
adb.get_devices()            # 当前设备列表
adb.get_display_size(serial) # (w, h) or None
adb.get_touch_devices(serial)# getevent -lp 原始文本
adb.start() / adb.stop()
```

### ScrcpyStream (PySide6 QObject)
```python
stream = ScrcpyStream(serial, size=None, bitrate=8_000_000, max_fps=60)
stream.frame_ready.connect(...)
stream.error_occurred.connect(...)
stream.start() / stream.stop()
```

### TouchMonitor (QObject + threading.Thread)
```python
monitor = TouchMonitor(serial, touch_devices, display_width, display_height)
monitor.touch_event.connect(...)
monitor.start() / monitor.stop()
```

### InputController
```python
ctrl = InputController(serial)
ctrl.tap(x, y)
ctrl.swipe(x1, y1, x2, y2, duration_ms=300)
ctrl.home() / back() / recent() / power()
```

---

## 7. 常见问题排查

| 问题 | 排查方向 |
|------|----------|
| 设备列表为空 | `adb devices -l` 是否为空 → USB 调试/驱动/授权问题 |
| ADB 命令找不到 | 设置对话框里指定完整 ADB 路径 |
| 视频流断开 | 检查码率/分辨率是否过高导致设备端崩溃 |
| 触摸坐标偏移 | 检查 `TouchParser` 中的坐标 swap 逻辑 |
| 程序退出挂死 | scrcpy-client 内部非守护线程未清理 → `_on_about_to_quit` 中 `os._exit(0)` |
