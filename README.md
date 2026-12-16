# NTL & Urban-RS Morning Paper

每天早上一期的中文学术早报，关注夜光遥感（NTL）、城市与 GIScience、社科与健康交叉遥感。

**阅读**：https://laihiuwan.github.io/ntl-morning-paper/

## 怎么运作

1. `fetch_papers.py` 从 CrossRef、OpenAlex、PubMed、arXiv 找出新上线的论文：38 种核心期刊，加上不限期刊的夜光检索。
2. `paper.py prepare` 去重、排序，整理出约 30 篇候选。漏掉几天时会自动往前多查几天。
3. Claude 读完候选，选出 10 到 16 篇，写中文小标题、导读和白话解读，并标出研究地点，规范见 [CLAUDE.md](CLAUDE.md)。
4. `paper.py publish` 核对稿件（导读里的每个数字都必须出现在原文标题或摘要里），存档并重建网页。

由 Claude 的定时任务每天早上运行。新一期推送到 `main` 后，`.github/workflows/mail.yml` 把它寄到邮箱；在 Actions 页手动运行它并填日期，可以补发任意一期。

## 网页

- **今日**：报头里每盏灯是一篇论文。实心表示依据摘要撰写，空心表示暂时没有摘要、仅据标题，最大的是头版。上方的地图标出今天各篇的研究地点，点一下跳到那篇。
- **往期与检索**：全部论文的搜索、累计研究区地图（点一下查看该地论文），以及“期刊 × 日期”的夜光影像。
- **收藏**：保存在当前浏览器里，可导出 Markdown 或 BibTeX。

## 手动操作

需要 Python 3.10 以上，没有其他依赖。

```bash
python paper.py prepare    # 抓取候选
python paper.py publish    # 校验 work/notes.json 并出刊
python paper.py rebuild    # 改了样式后重排全部往期
python paper.py mail       # 从本机发送今天这期（平时自动寄出，无需运行），需先配置 .env
```

改关注的期刊和关键词：编辑 `fetch_papers.py` 开头的 `NTL_REGEX`、`RS_URBAN_REGEX`、`JOURNAL_TRACK_BY_ISSN`。

## 数据来源

CrossRef REST API、[OpenAlex](https://help.openalex.org/)（CC0）、NCBI PubMed E-utilities、[arXiv API](https://info.arxiv.org/help/api/index.html)、Semantic Scholar（补充摘要）。论文的版权与开放获取许可以原出版商为准。
