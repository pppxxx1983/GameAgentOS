# Android Screen Recorder & Controller

基于 PySide6 + OpenCV + PyAV + ADB 的 Android 屏幕录制与控制工具。

## 功能特性

- **屏幕镜像**：通过 ADB `screenrecord` 实时获取手机屏幕画面
- **双向识别**：
  - PC 端点击、滑动可直接控制手机
  - 手机端触摸操作实时检测并在 PC 界面显示红色标识
- **录制与回放**：
  - 录制视频（MP4）+ 同步事件日志（JSON）
  - 回放时视频上叠加显示触摸事件轨迹
- **设备管理**：
  - 每 2 秒自动检测连接的手机
  - 下拉列表选择投屏设备
- **快捷控制**：Home / Back / Recent / Power 按键

## 环境要求

- Python 3.9+
- ADB (Android Debug Bridge) 已安装并添加到 PATH
- 手机开启 USB 调试模式

## 安装依赖

```bash
pip install -r requirements.txt
```

## 运行

```bash
python main.py
```

## 使用说明

1. **连接手机**：通过 USB 连接手机，确保已授权调试
2. **选择设备**：从下拉列表选择设备，点击 **Connect**
3. **控制手机**：
   - 在视频区域 **单击** = 手机点击
   - 在视频区域 **拖拽** = 手机滑动
4. **录制**：点击 **Start Recording** 开始录制，再次点击停止
   - 视频文件保存在 `recordings/` 目录
   - 事件 JSON 文件与视频同名
5. **回放**：点击 **Replay**，选择录制的视频和对应 JSON 文件

## 项目结构

```
scrcpy_tool/
├── main.py                  # 入口
├── core/
│   ├── adb_manager.py       # ADB 设备检测（每2秒扫描）
│   ├── video_stream.py      # H.264 视频流捕获与解码
│   ├── touch_monitor.py     # 手机触摸事件监控
│   ├── input_controller.py  # PC→手机输入转发
│   ├── event_logger.py      # 事件记录 JSON
│   └── recorder.py          # 视频录制
├── ui/
│   ├── main_window.py       # 主窗口
│   ├── video_widget.py      # 视频显示 + 触摸绘制 + PC控制
│   └── replay_widget.py     # 回放窗口
└── utils/
    └── touch_parser.py      # getevent 触摸事件解析
```

## 注意事项

- `screenrecord` 单次最长录制 180 秒，程序会自动无缝重启以维持长时间录制
- 触摸事件监控依赖手机的 input 设备权限，部分机型可能需要额外配置
- 视频分辨率可通过修改 `VideoStream` 的 `size` 参数调整（如 `"720x1280"`）
