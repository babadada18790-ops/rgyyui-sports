# rgyyui.com — NBA + PVL 数据站（构建与更新说明）

纯静态站。构建时抓数据生成 HTML，运行时不需要任何服务器、数据库或 API。
全站英文，时间一律菲律宾时间 PHT（UTC+8）。

---

## 1. 目录结构

```
fetch/
  fetch_nba.py          按日期抓 ESPN NBA scoreboard，按 event id 合并进赛季档案（含缓存，可断点续跑；抓到空不写文件）
  fetch_nba_summary.py  抓已完成比赛的 boxscore（球员数据来源）
  parse_pvl.py          解析 PVL 各赛会比赛卡片（赛程/比分/每局比分）
  parse_pvl_players.py  解析 PVL 球员列表
  fetch_pvl_players.py  抓 PVL 球员资料页
build/
  build_data.py         数据整合：UTC→PHT、战绩汇总、球员均值、赛会排名
  site.py               静态站生成器（输出 dist/）
  verify.py             全站检查：中文/死链/sitemap/标题/H1
  verify_data.py        数据一致性 + 时区抽查
  guard.py              数量守卫：任何页面族缩水就拒绝部署
  url_check.py          URL 守卫：线上 3,103 条 URL 少一条就拒绝部署
  mobile_audit.py       手机 390px 实测（playwright）
data/
  site_data.json        整合后的站点数据（生成器唯一输入）
  verify.json           最近一次 verify.py 结果
  verify_data.json      最近一次数据核对结果
  mobile_audit.json     最近一次手机审计结果
  page_baseline.json    页数基线（线上 3,104 / 390 / 317）
  url_baseline.txt      线上 sitemap 的 3,103 条 URL，URL 守卫的比对基准
snapshots/              原始数据快照（按日期，便于追溯与重放）
dist/                   构建产物（部署这个目录）
```

---

## 2. 首次构建

```bash
python3 fetch/fetch_nba.py              # 抓全季 scoreboard（约 273 次请求）
python3 fetch/fetch_nba_summary.py      # 抓已完成比赛 boxscore
curl -s -X POST https://pvl.ph/filter-by-conference -d conferenceId=21 -o snapshots/pvl/conf_21.html
python3 fetch/parse_pvl.py              # 解析 PVL 比赛
python3 fetch/parse_pvl_players.py      # 解析球员列表
python3 fetch/fetch_pvl_players.py      # 抓球员资料
python3 build/build_data.py             # 数据整合
python3 build/site.py                   # 生成 dist/
```

依赖：Python 3.10+，无第三方包（标准库即可）。手机审计需要 playwright。

---

## 3. 日常更新（每天 1–3 次）

```bash
bash update.sh
```

`update.sh` 做五件事：

1. **只抓变化的数据**：当天与前一天的 NBA scoreboard、当天结束比赛的 boxscore、PVL 赛程页。已抓过的日期直接读缓存，不重复请求。
2. **PVL 快照落到 `conf_<id>.html`**：`parse_pvl.py` 读的就是这个名字；抓失败保留旧文件，不会写空。
3. **重建**：`build_data.py` + `site.py`（全量重建在本机约 2 秒，3,100 页）。数据层带合并不覆盖（见第 6 节）。
4. **自检 + 两道守卫**：`verify.py` 查死链/中文/sitemap；`guard.py` 查页面数有没有缩水；`url_check.py` 查线上 3,103 条 URL 有没有被改名或删掉。任一不过就 `exit 1`，不部署。
5. **部署**：把 `dist/` 打包上传到 Netlify（没有 token 就只构建不部署）。

关于「增量」：Netlify 按文件内容 digest 去重，未变化的页面不会重复上传，实际传输量与变化页面成正比。所以不需要为了省流量去做页面级增量构建，抓取层面增量 + 部署层面去重已经足够。

### 建议 cron（服务器本地时间，示例为 PHT）

```cron
# 每天 08:05 抓昨晚比赛结果
5 8 * * * cd /path/to/site && bash update.sh >> logs/update.log 2>&1
# 每天 12:05 / 19:05 抓当天进行中的比赛
5 12,19 * * * cd /path/to/site && bash update.sh >> logs/update.log 2>&1
```

### 失败处理

- 抓取失败：`fetch_nba.py` 内置 4 次重试；单日失败不会破坏已有快照，下次运行自动补。
- 数据异常：`build_data.py` 对缺字段容错（缺场馆/转播显示 `—`），缺比分/时间则跳过该场，不生成空页。
- 解析器报警：PVL 页面结构变化时，`parse_pvl.py` 输出的比赛数会明显下降。建议在 cron 里加一条断言：比赛数 < 800 时发告警邮件。
- 部署失败：`update.sh` 保留上一次成功的 `dist.bak/`，可直接回滚。

---

## 4. 数据口径（写进页脚，别改）

- **时区**：ESPN 返回 UTC，构建时统一转 UTC+8；日期分组按 PHT 日历日期。
- **NBA 排名**：由已结束比赛汇总计算（胜率 → 净胜分），不是官方 feed。
- **PVL 排名**：3-0/3-1 胜 = 3 分，3-2 胜 = 2 分，2-3 负 = 1 分；同分比胜场，再比局差。
- **球员筛选**：NBA 球员页只收出场 ≥6 场且场均 ≥10 分钟的球员；PVL 球员页为官网在册球员。
- **不编数据**：拿不到的字段显示 `—`，未开赛的比赛不生成比分。

---

## 5. 不要做的事（写死在流程里）

- 不挂任何博彩/投注链接。
- 不建 PBA、拳击、足球、电竞、新闻/前瞻/赔率页。
- 不为凑页数建空页：没有比赛的日期不建页，没有队名的 TBD 比赛不建页。
- 站内不出现中文。

---

## 6. 自动更新与页面防线（2026-11-29）

### 7.1 为什么之前一跑 update.sh 就删球员页

`build/build_data.py` 的球员均值只有一个来源：

```
snapshots/nba_summary/*.json      ← fetch_nba_summary.py 写，不在源码包里
```

这个目录不在仓库里。一旦它不存在（全新 checkout、CI runner、缓存过期），glob 返回空，
`players` 变空，`site.py` 的 `build_nba_players()` 就遍历空列表——**构建照样成功，390 张
`/nba-players/` 页没了**。`verify.py` 也不会报，因为 sitemap 和文件数是同步减少的。

同一个模式还有第二处：`fetch/parse_pvl.py` 从 `snapshots/pvl/conf_<id>.html` 读各赛会快照，
而旧 `update.sh` 抓下来存的是 `conf_latest.html`——**文件名对不上，从来没被读过**。
快照目录一旦缺失，`pvl_games.json` 会被写成空数组，819 场 PVL 档案一起没。

第三处在比赛数据：`update.sh` 只抓昨天/今天/明天三天，而 `fetch_nba.py` 是把这三天
的 events **整份覆盖写**进 `data/nba_events.json`。真实跑一次：NBA 比赛 1,266 场 → 26 场，
整站 3,104 页 → 1,699 页。页面数量守卫能拦下来（floor 2500），但流水线因此每次都失败、
永远部署不了；ESPN 全挂那天还会写出空文件，`build_data.py` 会在 `min()` 上直接崩。
现在 `fetch_nba.py` 按 event id 合并进赛季档案，抓到空结果就**不写文件**；
`build_data.py` 读不到 / 读到空数组时直接 `SystemExit`，不会拿空数据重建赛程。

### 7.2 现在的五层防线

| 层 | 位置 | 作用 |
|---|---|---|
| 1. 数据合并不覆盖 | `build_data.py` | 没有 boxscore 快照时，保留 `site_data.json` 里已发布的球员；有快照时，本批没出现的球员也保留（每日只抓一两天，不会误判成减员） |
| 2. 数据合并不覆盖 | `fetch_nba.py` | 三天的 scoreboard 按 event id 合并进 `data/nba_events.json`，同一场用新数据覆盖（未开赛 → 进行中 → 完场），其余整季保留；抓取结果为空时不写文件 |
| 3. 数据合并不覆盖 | `parse_pvl.py` | 解析结果按 `(conference, date, home, away)` 合并进现有 `pvl_games.json`，新数据覆盖旧的同一场，其余保留；解析结果为空时不写文件 |
| 4. 数量守卫 | `build/guard.py` | 拿 `data/page_baseline.json`（线上 3,104 页 / sitemap 3,103 / 390 / 317 / NBA 1,266 场 / PVL 819 场）比对，**任何一项变少就 `exit 1`**，`update.sh` 随即停止，**不部署** |
| 5. URL 守卫 | `build/url_check.py` | 拿 `data/url_baseline.txt`（线上 sitemap 3,103 条）逐条比对，**任何一条旧 URL 消失就 `exit 1`**；新增 URL 放行 |

`guard.py` 还检查「数据里的球员数 = 生成的球员页数」和「比赛场数不低于基线」，所以哪怕有人
手动改坏了合并逻辑、页面总数又刚好没跌破 floor，也会被这两项拦下来。实测（假 dist）：

```
完整构建        -> html=3104 sitemap=3103 nba_players=390/390 pvl_players=317/317 nba_games=1266 pvl_games=819  GUARD_OK   exit 0
删掉球员页      -> GUARD_FAIL: 0 player pages for 390 players / dropped 390 -> 0                                exit 1
复现比赛覆盖写  -> GUARD_FAIL: NBA games dropped 1266 -> 26                                                      exit 1
```

第 4 层补的是数量守卫看不见的那类事故——**总数不变但 URL 变了**（slug 规则改了、日期格式
改了、版块重新分组）。实测（假 dist，3103 条全在 + 2 条新页）：

```
正常          -> urls: baseline=3103 built=3105 kept=3103 added=2 missing=0   URL_OK   exit 0
改名一个球员页 -> urls: ... missing=1  ->  - /nba-players/<被改名的那条>      URL_FAIL exit 1
```


### 7.3 抓取修复

`update.sh` 现在：

- `mkdir -p snapshots/nba_summary snapshots/pvl`，目录不会缺
- PVL 抓到 `snapshots/pvl/conf_${PVL_CONF}.html`（**和 `parse_pvl.py` 读的文件名一致**），
  先写临时文件、校验 >1KB 再 `mv`，抓失败就保留旧文件
- `date -d` 在 macOS 上不可用，已加 `date -v-1d` 回退（Linux/Actions 走 `-d`）
- 构建前后各统计一次页数，打进 `logs/build-report.jsonl`：

```json
{"html":{"before":3104,"after":3105,"delta":1},
 "nba_player_pages":{"before":390,"after":390,"delta":0},
 "pvl_player_pages":{"before":317,"after":317,"delta":0}}
```

### 7.4 GitHub Actions（已写进 `.github/workflows/update.yml`）

| 项 | 值 |
|---|---|
| 定时 | `5 0,4,11 * * *`（UTC）= 08:05 / 12:05 / 19:05 PHT |
| 手动 | Actions → Update and deploy → Run workflow |
| 快照 | `actions/cache` 缓存 `snapshots/`，`restore-keys: snapshots-` 让 boxscore 逐次累积 |
| 部署 | `update.sh` 内调 `deploy.sh`，token 走 `secrets.NETLIFY_AUTH_TOKEN` |
| 失败 | 守卫或自检失败 → 该次不部署，日志和 `build-report.jsonl` 作为 artifact 上传 |
| 数据 | 成功后把 `data/` 提交回仓库（`site_data.json` 是球员数据的落地副本） |

需要配的 secret 只有一个：

```
NETLIFY_AUTH_TOKEN   = 你新生成的 Netlify personal token
NETLIFY_SITE_ID      = 0887b35c-b730-4de2-b09e-50cdef6d2bd4（已写死，可不配）
```

**首次跑之前先手动跑一次**：Actions → Run workflow。看日志里这三行都成立再让它定时：

```
[players] ... keeping 390 players ...        （或 kept N players ...）
pages: html 3104 -> 310X | nba-players 390 -> 390 | pvl-players 317 -> 317
GUARD_OK
```

### 7.5 本地验证（在你自己的机器上）

```bash
cp -a dist dist.before                 # 先留一份旧构建
bash update.sh
ls dist/nba-players | wc -l            # 必须是 390
ls dist/pvl-players | wc -l            # 必须是 317
```

要对比页面清单（而不只是数量）：

```bash
find dist.before -name index.html | sed 's|dist.before||' | sort > /tmp/before.txt
find dist      -name index.html | sed 's|dist||'        | sort > /tmp/after.txt
comm -23 /tmp/before.txt /tmp/after.txt | head          # 应该为空：没有页面消失
```

---

## 7. 部署


```bash
export NETLIFY_AUTH_TOKEN=xxxxx
bash deploy.sh
```

`deploy.sh` 会把 `dist/` 打成 zip，调用 Netlify 部署 API 上传到站点 `0887b35c-b730-4de2-b09e-50cdef6d2bd4`，然后轮询部署状态直到 ready。

部署后需要检查：

1. `https://rgyyui.com/` 返回 200
2. `https://rgyyui.com/sitemap.xml` 条数 = 3,099
3. 随便抽 10 个页面 200
4. 抽 10 个旧巴西 URL 返回 404（不是 301，不是 200）
