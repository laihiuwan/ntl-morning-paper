# 🗞️ NTL & Urban-RS Morning Paper (`ntl-morning-paper`)

一套**零服务器成本、关机自动运行**的每日学术早报生成器，专为关注 **夜光遥感（Nighttime Light, NTL）**、**城市信息学 / GIScience**、**社会科学与公共健康交叉遥感** 及 **可持续发展** 的学者设计。

每天清晨自动从 **CrossRef、OpenAlex、PubMed、arXiv** 检索最新上线论文，由 Gemini 生成流畅的 **中文核心导读** 与 **「💡 非硬核白话拆解」**（严禁捏造，标题、期刊与 DOI 100% 绑定原始 API 记录），一键直达 **GitHub Pages 交互式筛选网页** 并同步推送到邮箱。

---

## ✨ 核心特性

- **四路文献雷达（38 本旗舰刊 + 全库夜光无死角）**：
  1. 🌙 **夜光遥感全领域 (`ntl`)**：不限期刊，覆盖公共健康/睡眠流行病学、经济学/金融会计、城镇化、防灾减灾与生态学（`VIIRS DNB`、`Black Marble`、`SDGSAT-1`、`Luojia-1/3`、`DMSP-OLS`、`ALAN` 等）；
  2. 🌿 **Nature / Science / Cell 系列精选 (`nature`)**：*Nature*、*Nature Cities*、*Nature Sustainability*、*Nature Communications*、*npj Urban Sustainability*、*Nature Climate Change*、*Nature Energy*、*Nature Human Behaviour*、*Communications Earth & Environment*、*Scientific Data*、*One Earth*、*Science Advances*、*PNAS*；
  3. 🏙️ **城市 · GIScience · 社科交叉 (`urban_social`)**：按发文量分三档配额防挤压，涵盖 *CEUS*、*IJGIS*、*EPB*、*Applied Geography*、*Cities*、*Landscape and Urban Planning*、*Land Use Policy*、*Habitat International*、*Global Environmental Change*、*Urban Climate*、*UFUG*、*SCS*、*Building and Environment*、*RCR*、*Environment International*；
  4. 🛰️ **遥感顶刊与新技术白话栏 (`top_rs`)**：*RSE*、*ISPRS JPRS*、*JAG*、*Science of Remote Sensing*、*GIScience & Remote Sensing*、*IJDE*、*GSIS*、*IEEE GRSM*、*IEEE TGRS*、*IEEE JSTARS* 与 *arXiv*。
- **一键交互式网页（GitHub Pages）**：邮件顶部内置直达按钮，手机或电脑点开即可**按板块筛选、实时关键词搜索、收藏待读清单并一键复制 Markdown**。
- **防漏发双班次云端定时**：错峰主班次（北京时间 `07:23`）+ 幂等兜底班次（`08:13`，若主班次已发则 2 秒自动跳过，绝不重复发信）。
- **零硬编码设计**：Fork 后无需改任何代码即可直接部署，也支持逗号分隔同时发给课题组多位成员。

---

## 🚀 3 分钟 Fork 部署指南（分享给同学 / 自己用）

1. **Fork 本仓库**：点击右上角 **Fork** 到你的 GitHub 账号下。
2. **填写 3 个密钥（Secrets）**：进入你仓库的 `Settings` → `Secrets and variables` → `Actions` → `New repository secret`：
   - `GEMINI_API_KEY`：你的 [Google AI Studio API Key](https://aistudio.google.com/)
   - `GMAIL_USER`：发信 Gmail 邮箱地址（例如 `you@gmail.com`）
   - `GMAIL_APP_PASSWORD`：16 位 [Google 应用专用密码](https://myaccount.google.com/apppasswords)
   - *(可选 Secret)* `GMAIL_TO`：收信人邮箱（默认发给 `GMAIL_USER`；多人订阅可用英文逗号分隔 `a@x.com,b@y.com`）
   - *(可选 Secret)* `OPENALEX_API_KEY`：免费 OpenAlex API Key（提升检索配额）
3. **开启在线交互网页（GitHub Pages）**：
   - 进入 `Settings` → `Pages` → **Build and deployment** 下选择 `Deploy from a branch`；
   - Branch 选择 `main`，目录选择 **`/docs`**，点击 **Save**（工作流会自动根据你的用户名生成 `https://<你的用户名>.github.io/<仓库名>/` 按钮写进邮件！）。
4. **启用定时工作流并试跑**：
   - 进入仓库顶部的 `Actions` 标签页，点击绿色按钮启用 Workflows，选择左侧 **NTL & Urban-RS Morning Paper** → 右侧 **Run workflow** 即可立即收到第一期早报！

---

## 🛠️ 如何自定义成你自己的学科方向？

- **修改关注期刊与检索词**：编辑 `fetch_papers.py` 顶部的 `NTL_REGEX`、`RS_URBAN_REGEX` 和 `JOURNAL_TRACK_BY_ISSN` 字典。
- **修改各板块篇数配额或主编提示词**：编辑 `cloud_morning_paper.py` 中的 `select_candidates()` 与 `call_gemini()`；也可在仓库 `Settings → Variables → Actions` 设置 `PAPER_TITLE` 自定义早报标题。
- **本地命令行调试**：
  ```bash
  pip install requests python-dotenv "google-genai>=3.5.0"
  cp .env.example .env   # 填入本地测试密钥
  python fetch_papers.py --days 4
  python cloud_morning_paper.py --dry-run   # 仅在本地生成 dry_run_preview.html，不发信
  ```

---

## 📄 数据源致谢

检索元数据遵循各学术开放接口条款：CrossRef REST API、[OpenAlex](https://help.openalex.org/) (CC0)、NCBI PubMed E-utilities 与 [arXiv API](https://info.arxiv.org/help/api/index.html)。阅读与复用具体论文前请核阅原出版商版权与开放获取许可。
