# AImemory / 小景 Live2D 记忆伴侣

这是一个本地运行的个性化 AI 伴侣项目：前端使用小景专属的 `xiaojing-puppet` WebGL2 可动模型，后端负责长期记忆、关系状态、人格提示词、会话归档，以及 OpenAI / OpenAI-compatible 大模型调用。这里的可动模型是项目自研格式，不是 Cubism `.moc3` 模型。

当前项目使用虚构角色“小景”演示完整链路。公开仓库不包含任何真实人物的身份、聊天记录或共同经历；部署者可以在本地替换人格和素材。

## 开源与隐私边界

Python、JavaScript、HTML、CSS 和项目文档采用 [MIT License](LICENSE)。`frontend/web/assets/` 与 `frontend/web/models/xiaojing/textures/` 中的角色美术不在 MIT 授权范围内，详见 [ASSET_LICENSE.md](ASSET_LICENSE.md)。如果你不能确认自己有权公开这些素材，请在发布派生版本前替换它们。

真实人格资料、聊天导出、API Key、管理员令牌和运行数据必须放在 `.gitignore` 已覆盖的本地路径中。公开发布前应同时扫描当前文件和完整 Git 历史。

## 当前能力

- 小景可动模型聊天页面：`http://127.0.0.1:8000/`
- 本地模型渲染：模型 JSON、24 张分层贴图和 WebGL2 渲染引擎均由 AImemory 本地提供，不依赖公网 CDN
- 模型控制：支持自动动作、鼠标视线、网格显示、麦克风口型、说话测试和参数复位
- 动作联动：待机时自动眨眼、呼吸和摆动；流式语音生成和播放期间驱动说话口型，回复完成后触发短动作
- FastAPI 后端：聊天、状态、记忆、关系状态、归档、后台管理接口
- 长期记忆：普通记忆与 RME 关系记忆分层存储；聊天时只读取，归档复盘确认后写入
- 人格生成：加载 `src/prompts/xiaojing_persona.md`，让模型按小景口吻回复；示例只用于说明语气，文本表情可省略，并要求避免连续复用开头、句式和害羞反应
- 大模型接入：支持官方 OpenAI endpoint 和第三方 OpenAI-compatible 网关
- 流式聊天：模型文本通过 SSE 增量显示，可由用户停止；同一会话拒绝并发生成，避免回复乱序
- 流式语音：完整句子一出现就交给本地 GPT-SoVITS，原始 PCM 边生成边播放；可独立开关、停止并在故障时降级为纯文本
- 轮次提交：每轮携带唯一 `turn_id`，只有匹配的 `done` 才提交前端 transcript；取消和失败预览不会污染后续上下文
- 长会话上下文：最近最多 24 条消息按 12,000 字符预算注入；更早的当前 session 内容从会话草稿按问题召回
- 本地 fallback：API 未配置或调用失败时使用本地模板回复
- 关系状态：使用 `stage / affinity / trust / stability`，由同模型 AI 复盘建议、用户批准后分别更新
- 会话归档：退出、刷新、关闭页面时保存本轮 transcript，供后台 AI 复盘
- 后台管理页：调用与小景相同的模型分析归档，逐项批准后直接更新记忆、关系状态和动态人格
- 运行保障：后台展示无正文的生成指标，并提供带哈希校验和恢复前安全快照的数据备份/恢复

## 目录结构

```text
src/api/                         FastAPI 入口和请求/响应 schema
src/services/generation/          大模型调用与本地 fallback
src/services/speech/              GPT-SoVITS 本地流式语音代理
src/services/ingestion/           聊天主流程：读取记忆、RME 重排、生成、关系状态、归档
src/services/admin/               后台管理服务
src/services/review/              AI 归档审核、动作应用、迭代登记与状态分类
src/core/memory/                  长期记忆模型、抽取、策略、遗忘评分
src/core/retrieval/               混合检索
src/core/relationship_memory/     RME 对话记忆模型、适配器和关系感知重排
src/core/affinity/                关系状态模型，保留 affinity 命名兼容旧代码
src/storage/                      JSONL/本地文件存储适配
src/prompts/xiaojing_persona.md   小景运行时人格提示词
frontend/web/                     小景聊天页和后台管理页
frontend/web/models/xiaojing/     xiaojing-puppet 模型 JSON 与 24 张分层贴图
frontend/web/puppet/              WebGL2 渲染引擎与 AImemory 宿主适配层
scripts/start_live2d.ps1          一键启动脚本
scripts/dialogue_iteration_status.py  归档迭代状态查看脚本
docs/                             小景人格与特殊记忆文档
data/processed/                   本地运行数据，默认不提交
```

## 环境要求

- Windows / PowerShell
- Python `>=3.10,<3.11`
- 项目本地虚拟环境：`.venv`
- 支持 WebGL2 的现代浏览器；项目浏览器门禁默认使用本机 Chrome
- 麦克风权限仅在使用“麦克风口型”开关时需要

依赖见 [pyproject.toml](pyproject.toml)：

- `fastapi`
- `uvicorn`
- `openai`
- `httpx`
- `pydantic`
- `fastembed`（可选中文语义召回；一键启动脚本会自动安装）
- `pytest`，仅开发/测试需要

## 快速启动

最常用方式：

```powershell
cd D:\AImemory-open
.\启动小景Live2D.bat
```

也可以直接运行启动脚本：

```powershell
cd D:\AImemory-open
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_live2d.ps1
```

启动后会自动打开：

```text
http://127.0.0.1:8000/
```

首次启动会自动生成本地管理员令牌：

```text
admin_token.txt
```

聊天页和后台页会先要求输入该令牌。验证成功后，后端只通过带过期签名的 `HttpOnly`、`SameSite=Strict` Cookie 维持本地会话，前端不会保存令牌。启动脚本只允许绑定 `127.0.0.1`、`localhost` 或 `::1`；远程地址会被拒绝。Windows 下自动生成的令牌文件与页面保存的 API Key 会收紧为仅当前系统用户可访问。

常用启动参数：

```powershell
# 只启动后端，不自动打开浏览器
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_live2d.ps1 -NoBrowser

# 依赖已安装时跳过依赖检测
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_live2d.ps1 -SkipInstall

# 不启用 uvicorn reload，适合测试或减少进程干扰
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_live2d.ps1 -NoReload

# 换端口启动
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_live2d.ps1 -Port 8001
```

手动启动后端：

```powershell
cd D:\AImemory-open
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .[dev,embeddings]
python -m uvicorn src.api.main:app --reload --host 127.0.0.1 --port 8000
```

首次启用中文 embedding 时会下载 `BAAI/bge-small-zh-v1.5`，模型缓存在 `data/models/fastembed/`。下载或推理失败时，聊天仍会自动回退到原有词法检索，不会阻断服务启动。

## 页面入口

- 聊天页：`http://127.0.0.1:8000/`
- 后台管理页：`http://127.0.0.1:8000/admin`
- Swagger API 文档：`http://127.0.0.1:8000/docs`
- 健康检查：`http://127.0.0.1:8000/health`
- 运行状态：`http://127.0.0.1:8000/v1/status`

## 小景可动模型

主页面已经接入 `xiaojing-puppet` v1 示例模型。模型、贴图和运行时全部通过
AImemory 的 `8000` 端口提供，不需要额外启动独立预览服务，也不会请求第三方 Live2D CDN。

页面上的模型控制：

| 控制 | 作用 | 默认状态 |
| --- | --- | --- |
| 自动动作 | 控制眨眼、呼吸、身体、头发、手臂和裙摆的待机运动 | 开 |
| 鼠标视线 | 根据舞台内的指针位置驱动头部和眼球 | 开 |
| 网格 | 显示或隐藏模型分层网格，主要用于调试 | 关 |
| 麦克风口型 | 在浏览器本地读取麦克风音量并驱动嘴部开合 | 关 |
| 说话测试 | 不依赖语音服务，使用程序生成的节奏测试口型 | 关 |
| 复位 | 将模型参数恢复到默认目标值 | — |

模型初始化与管理员验证相互独立，因此令牌输入页显示期间人物也会正常加载；聊天和其他
业务接口仍然需要管理员验证。模型加载失败时，页面保留静态小景立绘，聊天功能不受影响。

“麦克风口型”首次开启时会请求浏览器麦克风权限。该功能只在页面内计算音量，不把麦克风
音频上传到 AImemory 后端。GPT-SoVITS 流式语音则通过前端语音生成和播放状态驱动程序化说话口型，
不是音素级唇形同步。

模型资源是作者工具链导出的版本快照，不会与外部制作工程自动同步。重新构建模型后，需要同步以下内容并重新运行完整质量门禁：

```text
<模型制作工程>\runtime\src\engine.js
<模型制作工程>\public\models\xiaojing\xiaojing.model.json
<模型制作工程>\public\models\xiaojing\textures\
```

对应的 AImemory 目标目录：

```text
frontend/web/puppet/engine.js
frontend/web/models/xiaojing/xiaojing.model.json
frontend/web/models/xiaojing/textures/
```

## 大模型配置

默认情况下，如果没有可用 API Key，系统会使用本地模板回复，不会请求外部模型。

配置有两种方式。

### 方式一：在页面保存

打开聊天页后，如果未检测到 Key，会显示配置表单。填入：

```text
API Key: sk-...
模型: gpt-5.5
Base URL: https://api.sailapi.top/v1
```

保存后会写入项目根目录：

```text
apikey.txt
model.txt
base_url.txt
```

这些文件包含本地私密配置，已被 `.gitignore` 忽略，不要提交。

### 方式二：用环境变量启动

```powershell
cd D:\AImemory-open
.\.venv\Scripts\Activate.ps1

$env:RAG_COMPANION_LLM_ENABLED="true"
$env:OPENAI_API_KEY="你的API Key"
$env:OPENAI_BASE_URL="https://api.sailapi.top/v1"
$env:OPENAI_MODEL="gpt-5.5"
$env:OPENAI_TIMEOUT_SECONDS="30"
$env:AIMEMORY_ADMIN_TOKEN="至少32位的随机本地管理员令牌"
$env:AIMEMORY_EMBEDDING_ENABLED="true"
$env:AIMEMORY_EMBEDDING_MODEL="BAAI/bge-small-zh-v1.5"
$env:AIMEMORY_EMBEDDING_CACHE_DIR="data/models/fastembed"

python -m uvicorn src.api.main:app --reload --host 127.0.0.1 --port 8000
```

手动启动时必须设置 `AIMEMORY_ADMIN_TOKEN`，或在项目根目录准备 `admin_token.txt`。没有管理员令牌时，健康检查仍可用，但所有 `/v1` 业务接口会返回 `503`。

环境变量优先级高于本地文件。

## GPT-SoVITS 流式语音

语音是可选能力。小景后端不会加载 GPU 模型，而是连接仅绑定回环地址的独立
GPT-SoVITS API。前端在文本 SSE 中发现完整句子后立即请求 `/v1/speech/stream`，
收到 `s16le` 单声道 PCM 就排入 Web Audio 播放，因此无需等待整段文字生成完成。

先启动优化后的 GPT-SoVITS：

```powershell
cd C:\path\to\GPT-SoVITS
.\runtime\python.exe api_v2.py -a 127.0.0.1 -p 9880 -c GPT_SoVITS/configs/tts_infer.yaml
```

再创建本地语音配置：

```powershell
cd D:\AImemory-open
Copy-Item .\voice_config.example.json .\voice_config.json
```

编辑 `voice_config.json`，至少设置：

- `enabled: true`
- `ref_audio_path`：GPT-SoVITS 进程能读取的绝对参考音频路径
- `prompt_text`：与参考音频逐字一致的文本
- `sample_rate`：必须与当前 SoVITS 模型输出采样率一致，v2Pro 通常为 `32000`

`voice_config.json` 已被 Git 忽略。也可使用 `AIMEMORY_TTS_ENABLED`、
`AIMEMORY_TTS_BASE_URL`、`AIMEMORY_TTS_REF_AUDIO_PATH`、
`AIMEMORY_TTS_PROMPT_TEXT`、`AIMEMORY_TTS_TEXT_LANG`、
`AIMEMORY_TTS_PROMPT_LANG` 和 `AIMEMORY_TTS_SAMPLE_RATE` 环境变量覆盖对应字段。
出于本地安全边界，TTS Base URL 只接受 `127.0.0.1`、`localhost` 或 `::1`。

当前 KO 权重只能用于链路验证，不代表小景专属声音。以后训练好小景模型后，只需在
GPT-SoVITS 的 `tts_infer.yaml` 中替换 GPT/SoVITS 权重，并更新参考音频和提示文本；
小景聊天、记忆和前端代码都无需改动。完整说明见
[GPT-SoVITS 流式语音适配](docs/GPT-SoVITS流式语音适配.md)。

## OpenAI-compatible 网关说明

生成器在 [src/services/generation/generator.py](src/services/generation/generator.py)。

调用策略：

- 官方 OpenAI endpoint：优先使用 Responses API，失败后尝试 Chat Completions
- 第三方 OpenAI-compatible 网关：优先使用 Chat Completions，失败后尝试 Responses API
- 两种 API 路径都会携带同一份长期记忆、当前 session 较早片段、相关历史归档、当前时间和受预算控制的页面 transcript；Chat Completions 会把检索上下文作为独立 system message，再按真实角色传递当前 transcript
- 两种方式都失败：记录 `last_error`，并返回本地 fallback 回复

Base URL 规则：

- 官方 OpenAI：`https://api.openai.com/v1`
- SAIL API 示例：`https://api.sailapi.top/v1`
- 如果只填 `https://api.sailapi.top`，系统会自动规范化为 `https://api.sailapi.top/v1`

最近验证过的 SAIL API 组合：

```text
Base URL: https://api.sailapi.top/v1
Model: gpt-5.5
```

如果状态页显示 API 调用失败，可以先看：

```text
http://127.0.0.1:8000/v1/status
```

常见错误：

- `401 Unauthorized`：Key 无效、过期，或 Key 与 Base URL 所属平台不匹配
- `400 model is not supported`：当前账户或通道不能调用该模型，换可用模型
- `429 Too Many Requests`：额度不足、频率限制或并发限制
- `502 Upstream request failed`：第三方网关上游失败，通常可稍后重试或换模型/通道
- 返回 HTML 网页：Base URL 大概率缺少 `/v1`

## API 速查

除 `/health`、`/v1/auth/status` 和 `/v1/auth/session` 外，所有业务 API 都需要管理员认证。浏览器使用登录后获得的 HttpOnly Cookie；脚本调用可以发送：

```text
X-AImemory-Admin-Token: <admin_token.txt 中的令牌>
```

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/health` | 健康检查 |
| `GET` | `/v1/status` | 查看 Key、模型、Base URL、最近一次模型调用状态 |
| `POST` | `/v1/config/api-key` | 保存 API Key、模型和 Base URL |
| `POST` | `/v1/chat` | 聊天主接口 |
| `POST` | `/v1/chat/stream` | SSE 流式聊天主接口；前端默认使用 |
| `POST` | `/v1/speech/stream` | 把短句代理到 GPT-SoVITS，并流式返回单声道 `s16le` PCM |
| `POST` | `/v1/session/end` | 结束并归档当前会话 |
| `GET` | `/v1/memories/{user_id}` | 查看用户长期记忆 |
| `DELETE` | `/v1/memories/{user_id}/{memory_id}` | 删除单条记忆 |
| `DELETE` | `/v1/memories/{user_id}` | 清空用户记忆 |
| `GET` | `/v1/relationship-state/{user_id}` | 查看当前关系状态 |
| `GET` | `/v1/affinity/{user_id}` | 旧兼容接口，返回同一份关系状态 |
| `GET` | `/v1/admin/dialogue-iteration-status` | 查看归档迭代状态 |
| `GET` | `/v1/admin/archive-review-case` | 查看归档的结构化 AI 复盘案例 |
| `POST` | `/v1/admin/archive-review/analyze` | 使用小景当前模型分析归档 |
| `POST` | `/v1/admin/archive-review/apply` | 应用用户批准的复盘动作 |
| `GET` | `/v1/admin/persona-docs` | 查看人格与特殊记忆文档 |

聊天请求示例：

```powershell
$body = @{
  user_id = "u1"
  session_id = "s1"
  message = "我喜欢徒步和咖啡"
} | ConvertTo-Json -Compress

Invoke-RestMethod `
  -Uri "http://127.0.0.1:8000/v1/chat" `
  -Method Post `
  -Headers @{ "X-AImemory-Admin-Token" = (Get-Content .\admin_token.txt -Raw).Trim() } `
  -ContentType "application/json; charset=utf-8" `
  -Body $body
```

`/v1/chat/stream` 使用相同请求体，前端会额外传入唯一 `turn_id`，返回 `text/event-stream`：

- `delta`：`{"text":"..."}`，本次新增文本
- `done`：完整 `ChatResponse`，回显 `turn_id`，表示回复已完整生成并保存到会话草稿
- `error`：`{"message":"..."}`，生成中断；半截回复不会写入后端会话草稿

同一 `user_id + session_id` 同时只能存在一个 `/v1/chat` 或 `/v1/chat/stream`
请求；冲突请求返回 `409`。不同 session 可以并行。

命令行查看状态：

```powershell
$headers = @{ "X-AImemory-Admin-Token" = (Get-Content .\admin_token.txt -Raw).Trim() }
Invoke-RestMethod "http://127.0.0.1:8000/v1/status" -Headers $headers
```

## 长期记忆

聊天主流程在 [src/services/ingestion/service.py](src/services/ingestion/service.py)：

1. 所有非空消息都执行记忆检索；查询意图只用于选择动态配额和归档策略，不再跳过问候等普通聊天
2. 读取普通记忆、RME 关系记忆和当前关系状态
3. 过滤非 active、过期、被替代和关系阶段越界的记忆
4. 通过词项 BM25、中文字符 bigram BM25、TF-IDF、元数据和中文 embedding 五条路线召回候选，并使用 RRF 融合去重；embedding 不可用时自动使用前四条路线
5. 对相关候选执行 RME 关系感知重排和一跳关系链扩展，再按意图与类型配额动态选择 0～5 条
6. 页面最近上下文最多保留 24 条、总计不超过 12,000 字符；超过预算的当前 session 内容从后端草稿按中文 2/3-gram 和英文词项召回，连续性请求保留最近越界片段兜底；当前 session 与历史归档片段共享 8,000 字符注入预算
7. 使用同一路线从最近历史归档中筛选相关片段，抑制通用问候与单字误命中，最多两个归档、每个四个 turn
8. 将选中记忆、当前 session 片段、历史归档、当前 transcript、人格和关系状态交给生成器
9. 将检索评分与过滤原因写入独立审计日志；完整生成结束后再把成功交换原子追加到当前 session 草稿

普通聊天不会实时抽取或写入长期记忆。普通记忆、RME、关系状态和动态人格都由后台调用小景当前模型复盘，经过用户逐项批准后由后端直接写入。

Live2D 页面使用的记忆文件：

```text
data/processed/web_memories.jsonl
data/processed/relationship_memories.jsonl
```

其他运行时数据：

```text
data/processed/affinity/{user_id}.json
data/processed/affinity/{user_id}.events.jsonl
data/processed/session_archives/{user_id}/{session_id}.json
data/processed/dialogue_iterations.jsonl
data/processed/memory_access_events.jsonl
data/processed/generation_events.jsonl
```

`data/processed/` 是本地运行数据，默认不提交。

聊天运行时不会用本地规则自动修改关系状态，也不会实时写入普通记忆或 RME。归档审核的语义判断全部由 AI 完成；代码只在用户批准后安全执行结构化动作。RME 只读取关系状态参与检索排序。

`memory_access_events.jsonl` 是独立的只追加检索审计日志，只记录记忆 ID、分项评分、过滤原因和选中结果，不修改长期记忆正文。`/v1/chat` 响应中的 `retrieval_trace` 提供同一份可解释轨迹；`generator_only=true` 会同时跳过检索、归档和审计日志。

`generation_events.jsonl` 只记录生成路径、结果、首字/总耗时、字符数和上下文规模，不保存用户输入、模型回复或密钥。后台摘要可查看 Responses、Chat、模板回退、取消和错误分布。

记忆分层原则：

- 普通用户记忆：用户明确表达的事实、偏好、状态和习惯。这类内容在归档复盘确认后进入本地长期记忆。
- 角色特别经历：用户与角色共同确认的关系节点。公开仓库只提供结构模板，真实内容必须保存在被 Git 忽略的本地运行数据中。

这两类记忆不要混在一起。普通偏好不应写入小景特别经历；小景共同经历也不应退化成普通偏好。

## 会话归档与 AI 复盘

前端会在以下场景调用 `/v1/session/end`：

- 点击“退出并保存”
- 页面刷新
- 页面关闭

聊天生成期间发送框会锁定，并显示“停止”按钮。停止操作会中断浏览器流式请求；
后端不会把未完整生成的回复登记为成功 exchange，前端也只把它作为当前页面临时预览，
不会写入 `sessionStorage` 或下一轮模型上下文。网络断线后使用同一 `turn_id` 重试不会重复写入草稿。
开启语音后，“停止”会同时取消当前语音请求和已排队音频；文字生成完成后仍可使用
“停语音”立即停止播放。语音故障不会改变文字回复的成功状态，也不会写入会话归档。

归档优先保存前端完整 transcript，因此会包含用户消息、AI 回复、启动提示、配置提示和发送失败提示。

归档时不会自动修改任何长期状态。打开后台选择归档，点击“开始分析”后，系统使用与小景聊天相同的 API、Base URL 和模型生成结构化建议；只有点击“批准并应用”才会真实写入。

```text
docs/归档复盘工作流.md
data/processed/review_cases/
data/processed/runtime_persona_rules.jsonl
data/processed/session_archives/
```

查看当前归档迭代状态：

```powershell
.\.venv\Scripts\python.exe scripts\dialogue_iteration_status.py --user-id live2d_user
```

输出 JSON：

```powershell
.\.venv\Scripts\python.exe scripts\dialogue_iteration_status.py --user-id live2d_user --format json
```

## 后台管理页

后台地址：

```text
http://127.0.0.1:8000/admin
```

当前提供：

- 对话归档列表
- 未迭代归档数量
- 当前关系状态标签
- 长期记忆查看
- 小景人格文档查看
- 使用小景当前模型进行归档分析
- 逐项批准并立即应用普通记忆、RME、关系状态和动态人格
- 生成首字延迟、结果与实际 API 路径摘要（不记录聊天正文）
- 创建、下载、校验和恢复完整运行数据备份；恢复前自动保存安全快照

后台批准的运行状态修改会立即生效。只有修改代码或 Git 管理的基础人格时才需要 Codex。

## 测试

提交前运行统一质量门禁：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check.ps1
```

提交前的完整浏览器门禁会在上述 Python 检查后运行 Playwright：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\check.ps1 -Tier all
```

首次运行浏览器门禁需要执行 `npm.cmd install`；测试默认调用本机 Chrome，依赖版本由
`package-lock.json` 锁定。

Playwright 使用专用测试端口 `127.0.0.1:18000`，不复用日常运行端口 `8000`。
运行完整门禁前应确保该测试端口未被其他程序占用。

浏览器 E2E 会验证本地模型在无 CDN、登录前和登录后都能加载，并操作自动动作、鼠标视线、
网格、说话测试、模拟麦克风口型和复位控制；同时继续覆盖聊天提交、取消、并发冲突和流式语音。

该脚本依次执行 Ruff、完整测试、分支覆盖率检查（最低 82%）、Python 编译和依赖一致性检查。

需要严格复现开发与 embedding 依赖时，使用由 `pip-compile` 生成的锁文件：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
```

只运行全部测试：

```powershell
.\.venv\Scripts\python.exe -m pytest
```

常用重点测试：

```powershell
.\.venv\Scripts\python.exe -m pytest tests\unit\test_reply_generator.py
.\.venv\Scripts\python.exe -m pytest tests\integration\test_live2d_web.py
.\.venv\Scripts\python.exe -m pytest tests\integration\test_api_smoke.py
```

## 常见问题

### PowerShell 提示禁止加载 profile.ps1

如果普通 PowerShell 输出类似：

```text
无法加载文件 ...\profile.ps1，因为在此系统上禁止运行脚本
```

这通常只是 shell 启动时加载用户 profile 失败。启动项目时使用：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_live2d.ps1
```

即可绕开。

### 端口 8000 被占用

启动脚本会尝试识别并关闭已有的本项目 uvicorn 进程。如果端口被其他程序占用，会提示换端口：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start_live2d.ps1 -Port 8001
```

### 聊天一直像模板回复

先打开：

```text
http://127.0.0.1:8000/v1/status
```

检查：

- `key_detected` 是否为 `true`
- `base_url` 是否是正确平台，并带 `/v1`
- `model` 是否是当前账户可调用模型
- `last_success` 是否为 `true`
- `last_error` 是否有具体错误

### PowerShell 请求中文变乱码

建议用浏览器页面测试，或确保请求体是 UTF-8。也可以用 Python / httpx 发送 JSON，避免 PowerShell 控制台编码影响中文。

## 本地私密文件

这些文件可能包含 Key 或运行时数据，不要提交：

```text
apikey.txt
model.txt
base_url.txt
admin_token.txt
data/processed/
data/models/
logs/
```
