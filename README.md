# 西农校园政策助手

> **非官方学生作品，与西北农林科技大学任何部门无关。政策信息一律以学校官网最新通知为准。**

一个面向西北农林科技大学学生的校园政策问答助手：可以多轮提问，回答会给出**学校官网原文来源、发布日期和链接**；查不到或问题超出公开资料范围时，会明确说“无法确认”，不编造。

- 在线 Demo：[nwafu-campus-assistant-psxc3zf76sbkv2ugr6p9vp.streamlit.app](https://nwafu-campus-assistant-psxc3zf76sbkv2ugr6p9vp.streamlit.app)
- 代码：[github.com/ZYX-9299/nwafu-campus-assistant](https://github.com/ZYX-9299/nwafu-campus-assistant)
- 技术栈：Streamlit · LlamaIndex（BM25 检索）· DeepSeek · Python
- 当前知识库：**214 份官方文档、2075 个检索片段**（含 2025 级本科培养方案按 81 个专业方向拆分；最后更新：2026-12-15）

## 它解决什么问题

西农的校园政策分散在教务处、学工在线、研究生院、就业指导中心和各学院官网里：转专业办法在一份 PDF 里，奖助学金评定在另一份通知里，研究生培养流程又在另一套页面里。学生遇到问题时通常只能反复搜索、翻文件，或者直接去问学长学姐。

通用大模型则会给出“看起来很像”但未必属于本校的答案，而且不会告诉你依据来自哪份文件、是不是过期版本。

这个项目做三件事：

1. 把公开的官方文档收集、清洗成一个可检索的知识库；
2. 让模型**只根据这些资料回答**，并强制标注来源；
3. 当资料不足时**拒答**，而不是猜。

## 核心功能

- **多轮对话**：能理解“那研究生呢？”这类追问，会把追问改写成独立的检索问题；
- **带来源的回答**：每条回答下方列出官方文档标题、来源部门、发布日期和官网链接；
- **不确定就拒答**：问题不在知识库内、或涉及个人成绩/学籍查询时，明确告知无法确认并给出官方办理入口；
- **校园场景主题覆盖**：本科教务与学籍、奖助与资助、研究生培养与学位、就业政策；
- **本科生培养方案**：收录 2025 级 81 个专业方向的培养方案，按“专业 + 培养方案 + 课程/学分”提问时会把对应专业的完整方案作为首要来源；
- **参考答案快捷问题**：第一次打开即使不知道问什么，也能从示例问题开始；
- **内测反馈**：用户可对有用性、可信度、推荐意愿打分并写反馈；
- **匿名使用日志**：只记录问题/回答和性能指标，自动隐藏手机号、邮箱、证件号、长数字；可关闭记录；不保存原始上传文件；
- **管理后台**：管理员密码可查看问答次数、平均响应耗时、拒答次数、反馈评分，并下载 JSONL 日志。

### 评测摘要

- 内部评测：21 个范围内问题 + 6 个超范围/个人数据问题
- 检索 Top-6 命中：21/21；检索 Top-1 命中：20/21；Top-8 命中：21/21
- 超范围/个人数据问题正确拒答：6/6；范围内问题误拒答：0/21
- 平均端到端耗时约 4.7 秒
- 详细方法与逐题结果：[docs/EVALUATION.md](docs/EVALUATION.md)

> 这是小样本、自动判定的内部评测，用于验证链路和发现退化，不等于人工确认所有回答都正确；线上仍需要人工抽检和真实用户反馈。

## 数据来源（全部为公开页面）

| 来源 | 文档数 | 覆盖内容 |
|---|---:|---|
| 教务处（制度、通知与选课） | 64 | 学籍管理、转专业、辅修、学分认定、学士学位、推免、考试、选课 FAQ、毕业论文、创新创业、培养方案修订指导意见等 |
| 教务处（2025级本科培养方案） | 82 | 2025 级 81 个专业方向的培养方案，以及总则、专业设置与课程要求 |
| 研究生院 | 54 | 学籍注册、选课、课程考核、开题、学位论文答辩、学位授予、研究生证/退宿/请假等 |
| 学生资助（学院/学校官网） | 7 | 国家奖学金、国家助学金、困难认定、奖助学金评定、校园地助学贷款、学生资助管理办法 |
| 就业指导中心 | 7 | 西部计划、三支一扶、特岗教师、应征入伍、就业创业政策汇编、三方协议线上签约手册 |

官方入口：

- [西北农林科技大学官网](https://www.nwafu.edu.cn/)
- [教务处](https://jiaowu.nwsuaf.edu.cn/)
- [学工在线](https://xuegong.nwafu.edu.cn/)
- [研究生院](https://yjshy.nwsuaf.edu.cn/)
- [就业指导中心](https://job.nwsuaf.edu.cn/)
- [2025级本科培养方案（845 页 PDF，按专业拆分入库）](https://zhxy.nwsuaf.edu.cn/docs/2026-03/5286dd74f5834698b534865e4a68e9b1.pdf)

### 数据处理边界

- 只抓取公开可访问页面，不登录、不绕过验证码、不触碰教务/学工等个人信息业务系统；
- **不收录**：含学生名单、转专业/录取结果等个人信息的页面；含“不得转载/仅供校内”等明确限制的页面；扫描版无法提取文字的页面（例如部分三方协议流程图 PDF）；
- 数据里有学院官网转载的校级资助政策文件（学校学工在线的部分政策列表页对自动访问有限制），每条记录保留实际来源 URL；
- 抓取日期与页面发布日期都保存在元数据中；回答时提示以官网最新通知为准。

## 技术方案

```text
学校官网（HTML / PDF）
        │  requests + BeautifulSoup + pdfplumber（含 iframe 内嵌 PDF）
        ▼
清洗、过滤、去重 ──► data/corpus.jsonl（214 篇）──► 段落感知切块（约 700 字/块）
        │
        ▼
LlamaIndex BM25Retriever（中文字符 + 英文/数字词）
        │
        ├─ DeepSeek 改写追问并补充检索关键词
        ├─ 对原始问题 + 改写问题分别检索，按标题匹配重排取 Top 8
        ├─ 问具体专业培养方案时，直接使用该专业培养方案作为首要来源
        ├─ 问选课/通识/考试作弊等主题时，补充 FAQ 或对应制度作为首要来源
        └─ DeepSeek 生成带 [编号] 的回答
        │
        ▼
Streamlit 对话界面（来源卡片 / 反馈 / 管理后台 / 匿名日志）
```

### 几个关键决策

- **为什么先做单校，而不是泛化到“所有高校”？**
  单校知识库能把权威来源、更新时间和责任边界说清楚。泛化到多校需要维护多套易变政策，两天内做不出可信版本。
- **为什么用 BM25，而不是向量检索？**
  当前语料两百多篇（其中培养方案按专业拆分）、检索量小，校园政策里的关键词（如“国家励志奖学金”“学籍异动”“四六级”）高度明确；BM25 零额外模型、部署成本低、可解释性强。后续计划加入向量检索 + 混合重排，并已在代码中保留重排位置。这是一个基于当前约束的 MVP 决策，不是最终方案。
- **为什么把“拒答”当核心功能？**
  政策问答和普通闲聊不同：答错会让同学错过申请或办错手续。系统提示词强制“只依据资料、引用编号、资料不足就明确说无法确认”。
- **为什么不让用户上传简历或登录？**
  本产品只解决公开政策问答，不碰个人成绩/学籍数据，降低隐私风险和实现复杂度。

## 本地运行

环境：Python 3.11+（推荐 3.12）。

```bash
git clone https://github.com/ZYX-9299/nwafu-campus-assistant.git
cd nwafu-campus-assistant
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY
streamlit run app.py
```

打开 `http://localhost:8501`。

`.env` 的关键项：

```dotenv
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
ADMIN_CODE=换成你自己的后台密码
```

## 部署到 Streamlit Community Cloud

1. 在 Streamlit Cloud 用 GitHub 登录，选择本仓库；
2. Main branch 填 `main`，Main file path 填 `app.py`；
3. 在 **Settings → Secrets** 中填入：

```toml
DEEPSEEK_API_KEY = "sk-..."
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-chat"
ADMIN_CODE = "换成只告诉自己的后台密码"
```

4. 部署完成后打开公网链接，先用示例问题自测一遍。

> 注意：Streamlit Cloud 免费实例的本地文件系统在重启后会清空。内测日志和反馈请及时在管理后台下载；如需长期保存，后续可接入外部数据库或对象存储。

## 复现数据抓取

仓库已包含处理后的 `data/corpus.jsonl`；如需重新抓取：

```bash
pip install -r requirements-crawl.txt
python scripts/crawl.py --list-only       # 先生成候选清单
python scripts/crawl.py                   # 抓取全部候选（较慢）
python scripts/fetch_curated.py --groups jwc,yjs,job,aid   # 优先抓核心制度
python scripts/fetch_undergrad_cultivation.py   # 补 2025 级本科培养方案、指导意见、选课 FAQ
python scripts/build_corpus.py            # 过滤并生成 data/corpus.jsonl
```

抓取器会：检查 robots.txt（若站点有）、每次请求间隔约 1 秒、限制请求频率、跳过外部域名、跳过登录/个人数据页面。

## 目录结构

```text
.
├─ app.py                    # Streamlit 对话界面
├─ campus/
│  ├─ corpus.py              # 文档加载、切块、LlamaIndex BM25 检索与重排
│  ├─ llm.py                 # DeepSeek 查询改写、带来源回答
│  ├─ telemetry.py           # 匿名日志、PII 脱敏、反馈读取
│  └─ config.py
├─ scripts/
│  ├─ crawl.py               # 官网公开资料抓取
│  ├─ fetch_curated.py       # 核心制度文件的优先抓取
│  ├─ fetch_undergrad_cultivation.py  # 2025 级本科培养方案按专业拆分
│  ├─ evaluate.py            # 自动化评测脚本
│  └─ build_corpus.py        # 过滤、去重、生成 app 语料
├─ eval/                     # 评测问题与逐题结果
├─ data/corpus.jsonl         # 214 篇公开官方文档（已过滤敏感/名单类页面）
├─ requirements.txt          # 部署所需
├─ requirements-crawl.txt    # 抓取所需
└─ docs/
   ├─ PRD.md                 # 产品需求与决策记录
   ├─ EVALUATION.md          # 评测方法与结果
   ├─ RESUME_AND_INTERVIEW.md# 简历写法与面试讲解
   └─ TESTER_GUIDE.md        # 内测邀请文案与测试说明
```

## 已知限制

- 只覆盖西农的校级政策与部分学院官网转载的资助政策，不是学校官方全量知识库；
- 知识库是 2026-12-15 的公开页面快照，新通知发布后需要重新抓取；
- 培养方案覆盖 2025 级，其他年级/年份的培养方案未完整收录；专业培养方案原文可能存在版本更新；
- 部分官方流程页只以图片或扫描版 PDF 呈现（如个别学籍异动流程图、三方协议学生端流程图），当前文本提取无法覆盖；
- 检索以 BM25 为主，回答质量依赖关键词命中；向量混合检索是下一步；
- Streamlit Cloud 免费实例的日志是临时的，重启会丢失；
- 本工具不查询个人成绩、学籍、录取结果，也不办理正式业务。

## 隐私与免责声明

- 本工具是非官方学生作品，不隶属于学校任何部门；
- 问题与检索到的资料会发送给 DeepSeek API 用于生成本次回答；
- 不要把姓名、学号、身份证号、手机号等个人信息输入问题；
- 回答仅供参考，正式办理请以学校官网、学院通知或辅导员意见为准。

## License

代码采用 MIT License；官网公开文档的版权归原作者/学校所有，仅用于非商业的学习与信息检索演示，并保留来源链接。
