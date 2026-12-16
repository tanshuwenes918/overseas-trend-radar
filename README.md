# 海外舆情飞书雷达

每天从固定的海外新闻订阅源抓取内容，筛选、翻译并生成中文日报，通过飞书群机器人发送。面向音乐与内容运营，使用 GitHub Actions 定时执行，无第三方 Python 包依赖。日报只收录新闻，不写背景知识条目。

日报按有内容的栏目展示：**头部发行、AI·产业动向、社媒热点、文化·艺术界、国际政坛**。节庆预警只在真有节日提醒时出现。每个栏目是卡片里的一块 Markdown：加粗栏名，然后每条三行（加粗的「主体｜短标题」、一两句标题里没有的事实、来源名本身的链接），同一栏内用单个换行连起来，栏与栏之间用分隔线。没有页脚，没有「原文」或「查看详情」，也没有运营建议。五个新闻栏尽量各有 3 到 6 条。飞书消息是自定义机器人接受的经典互动卡片，没有 schema 2.0。同一事件不会在当天的不同栏目里重复，近 14 天已经发送过的事件也不会再出现。生成失败时不往群里发提醒。

## 日常使用

默认使用 GitHub Actions，无需保持个人电脑开机。

打开 [Actions → Overseas Trend Radar](https://github.com/tanshuwenes918/overseas-trend-radar/actions/workflows/daily-report.yml)，点击 **Run workflow**，分支选择 `main`：

| 你要做什么 | `dry_run` | `skip_if_already_sent` |
| --- | --- | --- |
| 只预览，不发群消息 | `true` | 保持默认 |
| 正式发送，当天发过就跳过 | `false` | `true`（默认） |
| 确认需要重新发送，即使当天已发过 | `false` | `false` |

`report_date` 留空表示今天；指定日期时填写 `YYYY-MM-DD`。指定过去的日期只会从当前可取得的信源内容中筛选，不保证能恢复历史日报。

预览也会访问真实信源、翻译和已配置的模型接口，但不会发送任何飞书消息，包括失败通知。它不更新正式发送日期，工作流也不保存预览的状态缓存。

运行结束后，先看页面的 **Summary**；需要看完整预览时，在 **Artifacts → report-output** 下载 `last_report.md`。产物保留 **14 天**。

## 运行结果怎么看

| 情况 | 日报与群消息 | Actions 结果 |
| --- | --- | --- |
| 模型加工、内容检查、飞书回执均正常 | 发送完整日报 | 成功 |
| 模型新闻加工有漏项或无效项 | 仅补请求问题项一次；仍未完成则剔除该项，保留已完成 AI 加工的新闻并继续后续步骤 | 成功，Summary 记录剔除原因 |
| 新闻已完成 AI 加工，但精选失败 | 保留 AI 新闻，按规则筛选，注明未完成环节 | 成功，模式为 `ai_partial` |
| 模型未配置、调用失败或没有可用加工结果；入选新闻的基础翻译可用 | 发送标注“直接翻译版”的日报 | 成功，Summary 说明降级原因 |
| 模型不可用，且有入选新闻的基础翻译未成功 | 停止正式日报，不向群里发任何消息 | 失败，原因只在 Actions 日志 |
| 飞书拒绝消息，或发送结果无法确认 | 不记录为已发送 | 失败 |
| 内容质量检查或程序运行失败 | 停止正式日报 | 失败 |
| 这一天的发送记录或归档已在，且开启了跳过重复发送 | 跳过本次抓取与发送 | 成功，状态为 `already_sent` |

飞书必须返回明确成功的业务状态码，程序才记录发送日期。**发送超时或回执不明时，先核对群内消息再补跑**：消息可能已送达，只是回执未收到。程序不会自动重试消息发送。

详细状态、错误码和补跑说明见 [运行与排错](docs/OPERATIONS.md)。

## 首次部署

1. 将本项目放入自己的 GitHub 仓库。
2. 在 **Settings → Secrets and variables → Actions → Repository secrets** 配置下表中的密钥。当前工作流直接读取仓库级 Secrets。
3. 在 Actions 中启用 **Overseas Trend Radar**，先预览，再正式发送一次。

| Secret | 是否需要 | 用途 |
| --- | --- | --- |
| `FEISHU_WEBHOOK_URL` | 正式发送必需 | 飞书群机器人的 webhook 地址 |
| `OPENAI_API_KEY` | 完整日报需要 | 模型接口密钥 |
| `OPENAI_BASE_URL` | 完整日报需要 | OpenAI 兼容的 Responses 或 Chat Completions 接口地址 |
| `OPENAI_MODEL` | 完整日报需要 | 服务商实际支持的模型名 |
| `DEEPL_API_KEY` | 可选 | 基础翻译优先使用 DeepL。未配置时先用 Google 非官方接口，失败再用 MyMemory。不需要为这次修复重新填写 |

模型接口返回 HTTP 503 表示服务暂时不可用，不是密钥缺失。密钥仍配置在仓库 Secrets 里时不必重填。只有 Summary 里出现 HTTP 401 或 403 时，才需要在 **Settings → Secrets and variables → Actions** 更新对应的 `OPENAI_API_KEY`。飞书继续使用现有的 `FEISHU_WEBHOOK_URL`，不要另加 webhook。

模型配置三项需要同时填写。`OPENAI_BASE_URL` 支持以下格式：

| 地址示例 | 优先使用的接口 |
| --- | --- |
| `https://gateway.example/v1/responses` | Responses |
| `https://gateway.example/v1/chat/completions` | Chat Completions |
| `https://gateway.example` 或 `https://gateway.example/v1` | Responses（默认优先） |

完整端点会原样保留，不会重复拼接路径；自定义路径前缀也会保留。默认优先 Responses，明确填写完整 Chat 端点时尊重该选择。手动运行的 `llm_api` 默认为 `auto`；需要单独验证某种协议时，可选 `responses` 或 `chat`，指定后不自动切换。仅在端点返回 HTTP 404（非明确模型不存在）或 405 时尝试另一接口；认证、限流或服务异常不会通过切换接口掩盖。模型服务需支持相应接口的 JSON 输出格式。

模型未配置时仍可尝试生成直接翻译版，发送条件见上表。不要将密钥写入代码或提交到仓库。

## 日报如何生成

1. **抓取信源。** 从代码配置的新闻 RSS 获取标题、导语、时间和链接，再抓取网页并抽出正文前几段。导语只用于对照，不直接当摘要。另行获取公共假期和订阅价格快照。
2. **规则筛选。** 按时间窗口、栏目关键词、排除词、相关性和新鲜度评分，清理重复标题，各新闻栏目最多保留 6 条候选。
3. **基础翻译。** 没有模型时，把正文里不同于导语的事实译成一句中文要点。译不出、过短、过长或几乎是导语复述的条目会丢掉。
4. **模型加工。** 把正文交给模型，要求一句 20–80 字的要点，并检查它不是导语的近义复述。某一条模型没写出来时，改用这条的正文翻译，不整栏丢掉。某个新闻栏仍不足 3 条时，再用 72 小时、然后 96 小时内还没发过的报道补上。
5. **总量与质量检查。** 新闻、节庆、价格信息合计最多 36 条；先为节庆和价格预留位置，再按原有新闻评分保留其余条目。同一信源在一个栏目里优先不超过 2 条；国际政坛在有其他地区新闻时，美国媒体最多占 2 条。检查总量、信源及部分栏目的相关性等条件。
6. **发送与保存。** 生成飞书卡片，确认成功回执后记录报告日期和已覆盖事件；把当天日报写入 `archive/YYYY/MM/YYYY-MM-DD.md`。定时任务会把这个文件提交回 `main`，仓库因此保持有活动，避免 GitHub 在公开仓库连续约 60 天没有提交后自动停用定时工作流。保存翻译、模型和价格缓存及审计文件。缓存条目过多时只保留较新的 800 条。

### 时间口径

- 定时表达式为 `20 1 * * *`（北京时间 09:20）和 `20 8 * * *`（北京时间 16:20）。第二次是补跑：当天已经成功发过就跳过。GitHub 调度可能延迟；如果拖过零点、但在次日 09:20 之前才启动，报告日期仍算前一天早上，不会占掉新一天的名额。
- 定时运行如果在北京时间 09:20 之前才启动，视为前一天槽位延误跨过了零点，报告日期记为**前一天**。09:20 及之后启动的定时运行，报告日期就是当天。手动运行仍按当天或 `report_date` 处理。
- 报告收录截止时刻前 **48 小时**内的合格新闻。截止时刻固定为报告日北京时间 09:20，不随任务实际启动时间后移。
- 节庆展示当天、未来 7 天内，以及提前 25–35 天的提醒，并按代码中的节庆条件筛选。
- 价格观察覆盖 Spotify、Apple Music、Amazon Music 的美国官方页面。首次建立快照；之后识别到价格结构变化时加入日报。

### 信源范围

| 类别 | 代表信源 |
| --- | --- |
| 头部发行 | Sony Music、Warner Music Group、Billboard、Pitchfork、NME、The Guardian Music、Remezcla、Billboard Latin、DJ Mag、Le Monde Musiques、Soompi、Rolling Stone en Español |
| AI／产业 | Music Business Worldwide、Music Ally、Complete Music Update、Spotify Newsroom；TechCrunch AI 与 The Verge AI 只保留和音乐、影视或创作者产业有关的条目 |
| 社媒热点 | Daily Dot、Mashable、BuzzFeed、Know Your Meme、TMZ、Variety Digital、Social Media Today |
| 文化艺术 | Variety、Deadline、The Hollywood Reporter、The Guardian、Hyperallergic、El País Cultura |
| 国际政坛 | BBC、The Guardian、Al Jazeera、DW、France 24、BBC Latin America、The Hill、NPR |
| 节庆 | Nager.Date 公共假期 API |

已停用的信源：Universal Music 官方 RSS、BrooklynVegan 旧分类地址、Hyperallergic 旧地址、Reuters World、AP Politics、Reddit r/popular。前三个已换成仍可访问的地址或同等音乐信源；路透和美联社的旧域名已失效，国际政坛改由 BBC、卫报、半岛、德国之声和 France 24 等补上，避免整栏都是美国政治。Reddit 热门榜返回 404，已从社媒栏目移除。

完整列表以 [main.py](main.py) 中的 `FEED_SOURCES`、`HOLIDAY_COUNTRIES` 和 `PRICE_TRACKERS` 为准。信源可用性和 RSS 保留范围会影响当日覆盖；社媒栏目主要依赖报道和订阅源，并非各平台实时热榜的完整监控。

## 本地运行

建议使用 **Python 3.12**，与 Actions 保持一致。无需 `pip install`；部分网络请求失败后的备用路径会调用系统 `curl`。

在仓库目录中预览：

```bash
python3 main.py --dry-run --debug
```

如需模型加工，先在本地环境中配置 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`。GitHub Secrets 不会自动同步到本机，程序也不会自动读取 `.env` 文件。

正式发送前设置 `FEISHU_WEBHOOK_URL`，然后运行：

```bash
python3 main.py --send --skip-if-already-sent
```

指定报告日期可加 `--date YYYY-MM-DD`；不传 `--send` 或 `--dry-run` 时默认预览。本地预览会更新本地缓存和诊断文件，但不更新正式发送日期。

运行不调用外部服务的测试：

```bash
python3 -m unittest discover -s tests -v
```

## 维护入口

| 文件 | 用途 |
| --- | --- |
| [main.py](main.py) | 信源、筛选规则、翻译、模型加工和飞书发送 |
| [daily-report.yml](.github/workflows/daily-report.yml) | 定时／手动运行、状态缓存和产物归档 |
| [tests/](tests/) | 发送确认、模型降级、翻译及质量检查测试 |
| [运行与排错](docs/OPERATIONS.md) | 状态字段、诊断文件、失败处理和补跑 |
| [外部定时触发](EXTERNAL_CRON_SETUP.md) | 可选方案；默认运行无需配置 |

`data/state.json` 保存价格、翻译、模型缓存和最近一次成功发送记录。Actions 通过缓存恢复它。防重复同时看这份状态和已提交的 `archive/YYYY/MM/YYYY-MM-DD.md`：工作流外发过并提交了归档的日期也会跳过；没有归档、状态里也没有的日期仍会发送。更多限制见排错文档。
