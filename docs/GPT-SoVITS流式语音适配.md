# GPT-SoVITS 流式语音适配

## 目标与边界

小景继续以文本回复和会话数据为权威状态。GPT-SoVITS 是独立的本地语音进程，
只接收待朗读短句并返回音频，不读取记忆、人格、API Key 或会话归档。

```text
大模型文本 SSE delta
  -> 浏览器按中文句末符切句
  -> POST /v1/speech/stream
  -> AImemory 本地代理
  -> GPT-SoVITS POST /tts（raw + streaming_mode）
  -> 单声道 s16le PCM
  -> Web Audio 边接收边排队播放
```

这条链路有以下约束：

- 不等待完整回复；遇到 `。！？；`、换行或对应英文标点就提交已经完成的句子。
- 同一时刻只允许一个 GPT-SoVITS 推理请求，浏览器按句顺序排队，后端额外用锁拒绝意外并发。
- 用户停止文字生成时，同时中止语音 HTTP 流、清空未合成句子并停止已排程音频。
- 语音失败只在页面显示降级状态，不改变聊天 `done`、`turn_id`、草稿或归档语义。
- 音频只在内存中流转，不写入 `data/processed/`。

## 启动顺序

### 1. 启动 GPT-SoVITS

```powershell
cd C:\path\to\GPT-SoVITS
.\runtime\python.exe api_v2.py `
  -a 127.0.0.1 `
  -p 9880 `
  -c GPT_SoVITS/configs/tts_infer.yaml
```

不要把 GPT-SoVITS API 绑定到局域网地址。它没有小景项目的管理员认证层。

### 2. 配置小景

```powershell
cd D:\AImemory-open
Copy-Item .\voice_config.example.json .\voice_config.json
```

配置字段：

| 字段 | 含义 |
| --- | --- |
| `enabled` | 是否向页面开放语音能力 |
| `base_url` | GPT-SoVITS 本地 API 根地址，只允许回环主机 |
| `ref_audio_path` | GPT-SoVITS 进程可读的绝对参考音频路径 |
| `prompt_text` | 参考音频的精确转写；零样本文本为空时可留空 |
| `text_lang` | 小景回复语言，当前使用 `zh` |
| `prompt_lang` | 参考音频文本语言 |
| `sample_rate` | 返回 PCM 采样率，必须与当前模型一致 |
| `timeout_seconds` | 单句推理和读取超时 |
| `fragment_interval` | GPT-SoVITS 分段间隔，越小首段越快但分段更密 |

配置只在 AImemory 启动时加载。修改后重启 AImemory 后端。

### 3. 启动小景

```powershell
cd D:\AImemory-open
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_live2d.ps1
```

`GET /v1/status` 的 `speech` 字段会报告 `enabled`、`configured`、`busy`、
采样率及最近一次成功或错误。页面右下角“语音：开/关”控制本地播放偏好。

## 更换小景专属模型

语音模型尚未训练时，可以用现有 KO 权重验证链路，但不能把它视作小景正式声音。
小景模型就绪后按以下顺序替换：

1. 在 GPT-SoVITS 的 `tts_infer.yaml` 更新 `t2s_weights_path` 与 `vits_weights_path`。
2. 选择干净、无混响、约 3 到 10 秒的小景参考音频，并准备逐字一致的 `prompt_text`。
3. 在 `voice_config.json` 更新参考音频、提示语言和实际输出采样率。
4. 重启 GPT-SoVITS，再重启 AImemory。
5. 先请求短句验证非静音 PCM，再在页面验证首句提前播放、停止和下一轮恢复。

上述替换不应修改 `ChatService`、记忆仓库、人格提示词或会话协议。

## 验收清单

- GPT-SoVITS 未启动：页面仍能完整文字聊天，并显示语音降级。
- 第一完整句出现后、整段回复完成前，浏览器已经发起语音请求。
- 多句按原顺序播放，不并发占用模型。
- 点击“停止”后当前网络流、待合成队列和正在播放的声音全部停止。
- 刷新、退出或进入后台时停止语音，不把音频或半截文字写入归档。
- `/v1/status` 不泄露参考音频路径或提示文本。
- 替换权重与参考音频无需改动小景业务代码。
