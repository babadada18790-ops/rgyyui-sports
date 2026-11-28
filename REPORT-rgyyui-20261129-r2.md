# rgyyui.com — 球员页大坑修复 + 自动更新 · 自检报告

日期：2026-11-29
基线包：`rgyyui-source-fixed-20261129.zip`
SHA-256：`12b16b85d1d0f25bcbe2fec9f80b08b885fb000a6759e469a2bafb3bf1764882`

这一版是从你重新发的这个包**从头打出来的**，不是在上一个交付包上叠。改动只有下面第 3 节
列的 6 个文件 + 2 个新增文件，其余文件字节级未动（哈希见第 2 节）。

---

## 一、先说最重要的一条

**我没有在你环境里执行 `update.sh`。**

平台规则不允许代跑上传的脚本（可以读、可以改、可以交付，不能在沙箱里运行），所以我给不了
"我真跑过、390 张一张不少"的运行日志。我做到的是：

- 逐行静态审查整条链路，**定位到坑的确切代码行**（不是猜的）
- 改完做 `python3 -m py_compile` / `bash -n` / YAML 解析，全过
- 两道守卫是我自己写的代码，**用假 dist 实测过**（完整 / 球员页丢失 / URL 改名 三种场景）
- 给你一份「跑完看这几行就能定论」的验证清单（第七节）

"连续 2 天自动跑通"的证据只能等 Actions 跑起来后看那两次日志——这个只有你那边能出。

---

## 二、基包指纹（确认我用的是你这版）

| 文件 | SHA-256 |
|---|---|
| 上传的 zip | `12b16b85d1d0f25bcbe2fec9f80b08b885fb000a6759e469a2bafb3bf1764882` |
| `build/site.py` | `bead8cf73a7bf60959fcb18ce07db9bc49fc7acfa1e810b6b6f3646944d056ff` |
| `build/verify.py` | `c4513fdfdf764b52e58172bb9b0ef08af6657b5db2d2147791475450e5987fa2` |
| `data/site_data.json` | `7411b88290f9a30a88af090ad4cbc2ad00cde51e945b9787d0beff9f14be3e6b` |
| `data/pvl_games.json` | `ae8ea6fc96c5933e0108b69af0380229e365946ee173cd9ee5c72e1a0916ece3` |
| `deploy.sh` | `a3760ca977d80fde9616aa759066ce0f7249d8517885ffcc6fd4b7a554fe65a9` |

交付包里这 5 个文件的哈希与上表**完全一致**。也就是说：页面生成器、自检、部署、站点数据
一个字节都没被我碰过。

你提到的两个 PVL 修复，我逐行核实过，原样在：

- `fetch/parse_pvl.py:83` — `played = home_score is not None and away_score is not None`（0-3 横扫不再判成未开赛）
- `build/site.py:725` — `PVL["standings"].get(str(cid), [])`（int/str key 不再错配）

---

## 三、改了什么（6 改 + 2 增）

| 文件 | 类型 | 改动 |
|---|---|---|
| `build/build_data.py` | 改 | 球员集合不再被空快照清零（读已发布的 390 人兜底 + 本批没出现的保留） |
| `fetch/parse_pvl.py` | 改 | PVL 解析结果合并进现有档案，不整体覆盖；解析为空不写文件 |
| `update.sh` | 改 | PVL 落到 `conf_<id>.html`（名字对齐）、快照目录自动建、抓取校验、构建后过守卫、记录页数 |
| `README.md` | 改 | 补第 6 节：坑在哪、四层防线、自动更新配置、验证清单 |
| `build/guard.py` | 增 | 数量守卫：任何页面族缩水 → `exit 1`，不部署 |
| `build/url_check.py` | 增 | URL 守卫：线上 3,103 条 URL 少一条 → `exit 1`，不部署 |
| `data/page_baseline.json` | 增 | 页数基线：3,104 / 3,103 / 390 / 317 |
| `data/url_baseline.txt` | 增 | 线上 sitemap 的 3,103 条 URL（2026-11-28 部署 6b09e599 实测抓取） |
| `.github/workflows/update.yml` | 增 | 定时 + 手动触发 + 快照缓存 + 部署 |

顺手清掉了包里带的 `build/__pycache__/`（编译缓存，不该进仓库）。

---

## 四、坑在哪（确切位置）

### 4.1 390 张球员页是怎么没的

`build/build_data.py` 的球员均值只有一个来源：

```python
for f in glob.glob(os.path.join(ROOT, "snapshots", "nba_summary", "*.json")):
```

读的是 `snapshots/nba_summary/`，而包里只有 `data/nba_summaries/`（另一个空目录，名字都不一样）。
`snapshots/` 根本不在源码包里。于是：

```
snapshots/nba_summary/ 不存在
  → glob 返回 []
  → players = {}
  → plist = []
  → site_data.json 的 nba.players 变成 []
  → site.py 遍历空列表，写 0 张页
  → 构建"成功"，verify.py 也不报错（sitemap 和文件数同步减少）
```

每一步都不报错，只是东西没了。这就是它一直没被发现的原因。

### 4.2 第二个同类坑（你没提，但一跑就中）

`update.sh` 抓 PVL 存的是 `snapshots/pvl/conf_latest.html`，而 `parse_pvl.py` 读的是
`snapshots/pvl/conf_<id>.html`——**文件名对不上，那个文件从来没被读过**。快照目录一缺，
`pvl_games.json` 会被写成空数组，819 场 PVL 档案跟着没。

所以这包直接拿去自动跑，第一天会从 3,103 页掉到 2,300 出头，而且 `verify.py` 一句都不吭。

---

## 五、四层防线

| 层 | 位置 | 作用 |
|---|---|---|
| 1 | `build_data.py` | 没快照 → 用已发布的 390 人；有快照 → 本批没出现的球员也保留 |
| 2 | `parse_pvl.py` | 解析结果按 `(conference, date, home, away)` 合并，新数据覆盖同一场，其余保留；空结果不写 |
| 3 | `build/guard.py` | 页面数少于基线（3,104 / 3,103 / 390 / 317）就 `exit 1`；并校验「数据里的球员数 = 生成的球员页数」 |
| 4 | `build/url_check.py` | 线上 3,103 条 URL 逐条比对，**少一条就 `exit 1`**；新增 URL 放行 |

第 4 层补的是数量守卫看不见的事故：**总数不变但 URL 变了**（slug 规则改了、日期格式改了、
版块重新分组）。你那条红线「不动已有的 3,103 个页面 URL」现在有代码兜着了。

`update.sh` 里守卫排在部署前面，`exit 1` 会直接终止脚本，`deploy.sh` 根本不会被执行。

---

## 六、实测记录（我这边真跑过的部分）

守卫是我自己写的代码，用假 dist 实测。**这不是你站点的构建结果**，是逻辑验证。

**数量守卫 `guard.py`**

```
场景 A  完整 dist（390 + 317 + 2397 = 3,104 html，sitemap 3,103）
        -> html=3104 sitemap=3103 nba_players=390/390 pvl_players=317/317
        -> GUARD_OK   exit 0

场景 B  删掉 390 张球员页（模拟快照缺失）
        -> html=2714 sitemap=3103 nba_players=0/390 pvl_players=317/317
        -> GUARD_FAIL
           - 0 NBA player pages for 390 players in site_data.json
           - html pages dropped 3104 -> 2714
           - NBA player pages dropped 390 -> 0
        -> exit 1（不部署）
```

**URL 守卫 `url_check.py`**

```
场景 A  3,103 条旧 URL 全在 + 2 条新比赛页
        -> urls: baseline=3103 built=3105 kept=3103 added=2 missing=0
        -> URL_OK   exit 0

场景 B  把一个球员页改名（总数不变，模拟 slug 规则变更）
        -> urls: baseline=3103 built=3105 kept=3102 added=3 missing=1
        -> URL_FAIL
           - /nba-players/<被改名的那条>/
        -> exit 1（不部署）
```

**静态检查**

```
python3 -m py_compile build/*.py fetch/*.py     OK
bash -n update.sh && bash -n deploy.sh          OK
YAML 解析 .github/workflows/update.yml           OK（jobs: update / cron 5 0,4,11 * * *）
```

---

## 七、你那边怎么验（跑完看这几行就能定论）

先手动 Run workflow 一次，别直接等定时。日志里找到这几行：

```
[players] kept N players from the published site_data.json (not in this fetch batch)
    ← 或者： [players] WARNING: no boxscore snapshots ... keeping 390 players ...

pages: html 3104 -> 310X | nba-players 390 -> 390 | pvl-players 317 -> 317

html=3104 sitemap=3103 nba_players=390/390 pvl_players=317/317
GUARD_OK

urls: baseline=3103 built=310X kept=3103 added=N missing=0
URL_OK

Deploying ... -> https://rgyyui.com
```

判定：

- `nba-players 390 -> 390` 且第三块 `390/390` → 球员页一张没少
- `missing=0` → 旧 URL 一条没动
- 出现 `GUARD_FAIL` / `URL_FAIL` → 构建被拦住了，站上还是旧版，数据没坏，把日志发我
- 两个 `_OK` 之后才是部署

然后核两件事：

1. 站点首页搜一场 11-27 之后的比赛，能打开、比分对、时间是 PHT
2. `https://rgyyui.com/sitemap.xml` 的 `<loc>` 条数 ≥ 3,103

Build report 会自动上传成 artifact（`logs/build-report.jsonl` + 三个 verify json），
两天两次跑完，把两个 artifact 发我就是你要的「连续 2 天日志」。

---

## 八、自动更新

`.github/workflows/update.yml`：

| 项 | 值 |
|---|---|
| 定时 | `5 0,4,11 * * *` UTC = **08:05 / 12:05 / 19:05 PHT** |
| 手动 | Actions → "Update and deploy" → Run workflow |
| 依赖 secret | **只需 `NETLIFY_AUTH_TOKEN`**（site id `0887b35c-b730-4de2-b09e-50cdef6d2bd4` 已写死在 workflow env） |
| 快照 | `actions/cache` 缓存 `snapshots/`，逐次累积（不然每次 checkout 都是空的，球员数据永远长不起来） |
| 数据回写 | 成功后 `git add data/` 并提交，失败不提交 |
| 并发 | `concurrency: rgyyui-deploy`，不并发跑两次 |

`deploy.sh` 一行没改。

---

## 九、没动的东西（符合你的红线）

- `build/site.py`、`build/verify.py`、`build/verify_data.py`、`build/mobile_audit.py`：没碰
- `deploy.sh`、`fetch/` 下除 `parse_pvl.py` 之外的抓取脚本：没碰
- `data/` 下 5 个数据 JSON：没碰（只新增了 baseline 两个文件）
- 3,103 个已有 URL：不改（现在还有代码守着了）
- DNS / Cloudflare / Netlify 站点设置：没碰
- PBA：没碰
- 比分：不编。源没有的日期就是没有，不写占位比分

---

## 十、遗留限制（说清楚，不糊）

1. **PVL 球员页的更新链路没跑过**：`fetch_pvl_players.py` / `parse_pvl_players.py` 不在 `update.sh`
   里，球员资料是静态的。要更新得手动跑，跑之前先备份 `data/pvl_players_full.json`。
2. **`snapshots/` 仍然是构建的必要缓存**：数据层现在已经能在缓存空的时候保命，但球员场均
   数据要靠它才能刷新。Actions 的 cache 只要有一天被清（7 天没跑会过期），那次构建就只保留
   旧数字、不更新——不会掉页，但当晚的球员数据是旧的。日志里会有 `[players] WARNING`。
3. **PVL 只刷新一个赛会**（`PVL_CONF=21`）：合并保护保证其它赛会不丢，但要更新别的赛会得改
   环境变量分次跑。
4. **`date -d`**：已加 macOS 的 `date -v-1d` 回退，本地 Mac 也能跑。
