# 日语视频转中文字幕

Windows 10 x64 + Chrome 116 以上。扩展只采集你点击的标签页，在本机识别日语并显示简体中文。适合 GTX 1060 6GB 的起步配置，实际速度取决于 CPU、显存和对白密度。

1. 安装 [Git for Windows](https://git-scm.com/download/win)、[Ollama](https://ollama.com/download/windows) 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。建议 Windows 10 22H2，更新 NVIDIA 驱动，预留 6 GB 磁盘。装好后重新打开终端。
2. 在 PowerShell 中执行

```powershell
git clone https://github.com/zch29/live-video-subtitles.git
cd live-video-subtitles
.\start.cmd
```

3. 首次启动联网下载 Qwen2.5 3B、Python 3.12、推理依赖及多语言 Whisper small。看到“已就绪”后保持服务窗口开启。
4. Chrome 打开 chrome://extensions，开启开发者模式，选择“加载已解压的扩展程序”，选仓库里的 extension 文件夹。刷新视频页，在有声的日语视频标签页点击图标，等就绪后播放。再次点击停止。以后直接双击 start.cmd。

## 模型和性能

- [Whisper small 多语言版](https://huggingface.co/Systran/faster-whisper-small) 默认在 CPU 上用 INT8 识别，固定日语。首次运行自动从 Hugging Face 下载并缓存到 models。若 CPU 跟不上，可尝试 `$env:ASR_MODEL="base"`。GTX 1060 留给翻译模型，避免 Windows 旧版 CUDA / cuDNN 依赖阻塞安装。
- [Qwen2.5 3B](https://ollama.com/library/qwen2.5:3b) 由 Ollama 本地运行，参考上一句日语。可提前运行 `ollama pull qwen2.5:3b`。运行时用 `ollama ps` 查看 PROCESSOR 栏实际 GPU 占比。显卡或驱动不支持时可能回退 CPU。
- 约 0.38 秒停顿或连续 4.6 秒触发分段翻译。识别与翻译并行，终端显示两阶段耗时和等待队列。队列持续增大时暂停视频等待，或改用 `$env:ASR_MODEL="base"` 后重启服务。背景音乐、多人说话可能产生误识别，跨域播放器的跳转事件和原生视频全屏可能受限。
- 本机接口使用 127.0.0.1:18765 和 Ollama 默认端口 11434。音频仅在本机处理。扩展仅向本机回环地址发送已捕获音频。模型请按各自许可证使用。

## 排障

模型下载失败可检查网络后再次启动。Ollama 连接失败时先打开 Ollama；端口被占用时关闭重复启动的字幕服务。更新代码后重启服务、重新加载扩展并刷新视频页面。
