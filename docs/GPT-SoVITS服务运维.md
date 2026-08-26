# GPT-SoVITS 服务运维

在 `voice_config.json` 中同时设置 `enabled: true`、`auto_start: true` 和
`project_path` 后，`scripts/start_live2d.ps1` 会先检查 GPT-SoVITS 的
`/ready`：已有健康服务会直接复用；没有服务时才使用项目内的
`runtime/python.exe` 启动 `api_v2.py`。启动器只保存并回收自己创建的 PID，
不会按端口结束外部进程。启动或预热失败会自动切换为文字模式，聊天仍可使用。

`prewarm` 控制启动后是否执行一次短句预热。`min_chunk_chars`、
`soft_chunk_chars`、`hard_chunk_chars` 控制无句号长回复的逗号软切分和硬切分，
必须满足 `4 <= min <= soft <= hard <= 500`。浏览器只在尚未收到任何音频时，
针对忙碌或临时服务错误安全重试一次，避免重复播放半截语音。

不含文本正文的运行指标写入 `data/processed/speech_events.jsonl`，可在后台首页
查看平均、P50、P95 首音频延迟，也可通过 `GET /v1/admin/speech-metrics` 读取。

GPT-SoVITS 本身提供以下服务契约：

- `GET /health`：进程存活。
- `GET /ready`：模型就绪、推理占用状态与实际采样率。
- 同一时刻只接受一个 `/tts` 推理；冲突返回 HTTP 409 和 `Retry-After: 1`。
- 客户端断开会协作式停止语义 token 循环和后续生成阶段。
- 原始 PCM 响应头携带实际采样率、声道、格式和上游请求 ID。
- 权重切换等管理接口默认关闭；配置管理令牌后才开放。
