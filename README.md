# 日语视频转中文字幕

Windows 10 x64 + Chrome 116 以上。YouTube 点播模式读取公开日语音轨并提前生成带时间戳的中文字幕，在视频 currentTime 到达后上屏。其他网页保留当前播放音频的实时采集模式。适合 GTX 1060 6GB 的起步配置，实际速度取决于 CPU、显存和对白密度。

1. 安装 [Git for Windows](https://git-scm.com/download/win)、[Ollama](https://ollama.com/download/windows) 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。建议 Windows 10 22H2，更新 NVIDIA 驱动，预留 6 GB 磁盘。装好后重新打开终端。
2. 在 PowerShell 中执行

```powershell
git clone https://github.com/zch29/live-video-subtitles.git
cd live-video-subtitles
.\start.cmd
```

3. 首次启动联网下载 Qwen2.5 3B、Python 3.12、推理依赖和约 438 MiB 的日语流式识别模型。看到“日语流式字幕已就绪”后保持服务窗口开启。
4. YouTube 预读模式还需安装 [FFmpeg](https://www.gyan.dev/ffmpeg/builds/) 与 [yt-dlp](https://github.com/yt-dlp/yt-dlp#installation)，让 ffmpeg.exe 与 yt-dlp.exe 位于 PATH。在 Windows Terminal 执行 `winget install Gyan.FFmpeg.Shared` 与 `winget install yt-dlp.yt-dlp`，重新打开终端。Chrome 打开 chrome://extensions，开启开发者模式，选择“加载已解压的扩展程序”，选仓库里的 extension 文件夹。打开公开的 YouTube 点播视频并选择日语音轨，点击扩展图标启动预读。也可在其他网页使用原有实时采集模式。

## 流式模型

- [DeNA 日语对话流式识别模型](https://huggingface.co/youshinh/nemotron-3.5-asr-streaming-0.6b-ja-dialogue-onnx) 使用 sherpa-onnx INT8 ONNX，每 560 毫秒音频块更新识别结果。语音未结束时也会送出中间文本。当前识别在 CPU 上运行。
- [Qwen2.5 3B](https://ollama.com/library/qwen2.5:3b) 由 Ollama 本地运行。翻译通过 Ollama 流式 API 增量输出。识别文本变化时开始翻译，翻译过程中合并更新并保留最新文本。GTX 1060 6GB 可用于 Ollama 推理，具体 GPU 占用可用 `ollama ps` 查看。
- YouTube 点播支持独立读取网页公开提供的日语配音音轨。预读模式先用日语语音识别和本地翻译生成带时间戳的字幕，再按视频的 currentTime 上屏。自动预读最多领先约 25 秒。缓冲不足时会暂停原片，缓冲追上后继续播放。跳转时从新位置重新预读。页面不支持公开音轨或视频仍在播放广告时会提示原因。默认英语音轨的视频也需在 YouTube 音轨菜单切换成日语。
- YouTube 预读字幕按模型时间戳出现，处理速度低于视频时会暂停视频以避免字幕迟到。跳转后可能需要再次等预读。广告、直播、DRM 或非 YouTube 播放器不走这个独立音轨路径。
- 终端里的识别 RTF 小于 1 表示识别处理快于音频输入。Ollama 会输出每次翻译的首字和完成耗时。可用 `ollama ps` 查看翻译模型是否在 GPU。GTX 1060 6GB 上尚未实测完整速度，不能据模型大小推断一定实时。
- 本机接口使用 127.0.0.1:18765 和 Ollama 默认端口 11434。音频只在本机处理。扩展只向本机回环地址发送已捕获音频。
- 识别模型采用 [OpenMDW License 1.1](https://huggingface.co/youshinh/nemotron-3.5-asr-streaming-0.6b-ja-dialogue-onnx)。使用前请阅读许可条款。

## 排障

模型下载失败可检查网络后再次启动。YouTube 预读失败时检查 yt-dlp、FFmpeg、代理和 YouTube 日语音轨。Ollama 连接失败时先打开 Ollama；端口被占用时关闭重复启动的字幕服务。更新代码后重启服务、重新加载扩展并刷新视频页面。
