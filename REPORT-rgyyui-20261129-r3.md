# rgyyui.com — 核验后修改（2026-11-29，第三版）

改两项，外加一处顺手补的守卫。`site.py`、`verify.py`、`verify_data.py`、`deploy.sh`、
`data/site_data.json`、两个 PVL 修复（`parse_pvl.py:83` / `site.py:725/748/795`）一个字没动。

## 修改 1：NBA 比赛改成合并写，抓空不写文件

**你指出的那条**：`fetch_nba.py` 只抓 3 天，却整份覆盖写 `data/nba_events.json`。
`update.sh` 传的是「昨天 / 今天 / 明天」，所以每次运行都把整季 1,266 场覆盖成 26 场。

改了三处：

1. `fetch/fetch_nba.py`：写盘前先把现有 `nba_events.json` 读成 `{event_id: event}`，再用本批
   抓到的数据 `update()` 进去，整季保留；同一场用新数据覆盖（未开赛 → 进行中 → 完场）。
   日志改成 `DONE ... fetched=26 kept=1273 merged=1273`，一眼能看出合并了多少。
2. `fetch/fetch_nba.py`：本批一条都没抓到（ESPN 全挂 / 被封 / 返回空）时**直接 return，不写文件**，
   打印 `EMPTY ... keeping 1273 events already in ...`。这就是你说的次生口子——原来会写出空数组。
3. `build/build_data.py`：`build_nba()` 开头读不到 / 读到空数组时 `SystemExit` 并说明原因，
   不再在 `min()` 上崩，也不会拿空数据重建赛程。

另外给 `build/guard.py` 补了一项你没要求但同一类的事故拦得住的检查：**比赛场数不低于基线**。
`data/page_baseline.json` 加了 `nba_games: 1266`、`pvl_games: 819`。原来只有页面总数 floor 2500，
足够拦 1,699 页那次，但如果哪天只掉到 2,600 页、球员页没动，数量守卫是看不出来的。

## 修改 2：URL 守卫补回

`build/url_check.py`、`data/url_baseline.txt`（3,103 条，与线上 sitemap 逐条一致）已经在这个包里，
`update.sh` 的守卫链是：

```bash
python3 build/verify.py | tail -6
python3 build/guard.py
python3 build/url_check.py
```

顺序：部署之前，任一 `exit 1` 就停。README 的防线表从四层改成五层（多出 `fetch_nba.py` 那条），
`guard.py` 的实测输出也换成了这次的。

上一版 FINAL 包里这两件丢了，这次重新核过：`url_check.py` 2,385 字节、`url_baseline.txt` 3,103 行，
都在包里，`update.sh` 也调了。

## 自检结果

这个平台不代跑你上传的源码，所以 `update.sh` 的端到端日志我给不了，也不编。
能跑的都跑了，都是拿**真实数据**跑的：

### NBA 合并（读真实 `data/nba_events.json`，1,273 场）

```
3-day fetch window (2026-11-28 .. 2026-11-30) : 26 events
old behaviour (replace)                      : 26 events -> 26  NBA games   ← 就是你测到的那次
new behaviour (merge)                        : 1273 events -> 1266 NBA games
site_data.json games (published)             : 1266
empty-fetch path                             : keeps 1273 events -> 1266 NBA games (file untouched)
```

### guard.py（假 dist，3,104 个 html + 390 / 317 球员页，读真实 site_data）

```
完整构建        -> html=3104 sitemap=3103 nba_players=390/390 pvl_players=317/317 nba_games=1266 pvl_games=819
                   GUARD_OK    exit 0
删掉球员页      -> GUARD_FAIL: 0 player pages for 390 players / dropped 390 -> 0        exit 1
复现比赛覆盖写  -> GUARD_FAIL: NBA games dropped 1266 -> 26                              exit 1
```

### url_check.py（真基线 3,103 条）

```
全在 + 2 条新页 -> urls: baseline=3103 built=3105 kept=3103 added=2 missing=0   URL_OK   exit 0
改名一个球员页   -> urls: ... missing=1  ->  - /nba-players/aaron-gordon/        URL_FAIL exit 1
```

### 静态检查

`python3 -m py_compile`（fetch_nba.py / build_data.py / guard.py）、`bash -n update.sh` 全过。

## 你那边跑一次看这几行

```
[players] kept N players from the published site_data.json ...
NBA games 1266 final ... teams 30 players 390
pages: html 3104 -> 310X | nba-players 390 -> 390 | pvl-players 317 -> 317
html=3108 sitemap=310X nba_players=390/390 pvl_players=317/317 nba_games=1266 pvl_games=819
GUARD_OK
urls: baseline=3103 built=310X kept=3103 added=N missing=0
URL_OK
```

`GUARD_OK` + `URL_OK` 出现才会部署。出现 `GUARD_FAIL` / `URL_FAIL`，站点停在旧版，把日志发我。

## 这个包里有什么

- 改的：`fetch/fetch_nba.py`、`build/build_data.py`、`build/guard.py`、`data/page_baseline.json`、
  `README.md`（五层防线 + 事故说明）
- 没改但核过：`update.sh`（守卫链里 `guard` 后面就是 `url_check`，部署在最后）、
  `build/url_check.py`、`data/url_baseline.txt`
- 没动：`build/site.py`、`build/verify.py`、`build/verify_data.py`、`build/mobile_audit.py`、
  `deploy.sh`、`fetch/parse_pvl.py`、`fetch/parse_pvl_players.py`、`fetch/fetch_nba_summary.py`、
  `fetch/fetch_pvl_players.py`、`data/site_data.json`、`data/pvl_games.json`、
  `data/pvl_players_full.json`、`data/nba_events.json`、`.github/workflows/update.yml`
- 无 `__pycache__`
