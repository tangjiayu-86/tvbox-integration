# 部署流程

照此流程可实现「软件内置多仓源 + 实时同步更新」。域名/服务器以示例占位，替换为自有即可。

## 0. 前置

- Linux 服务器（2C4G 起步，检测与镜像需磁盘余量）、域名、HTTPS 证书（自动续期）；
- nginx（或等价静态服务）、Python 3.10+、可选 drpy-node（js 规则执行）、pyhost（py 源执行）；
- 管理后台（可选但推荐）：维护多仓线表与试用/VIP 模板，向客户端下发。

## 1. 静态发布目录

```
/www/wwwroot/<domain>/app/
├── duocang.json          # 多仓入口（客户端内置此 URL）
├── lines/line_*.json     # 各线配置
└── lines/mirror/         # 镜像的 jar/js/json/直播清单
```

nginx 要求：JSON 正确 Content-Type、gzip 开启；**禁止给 .m3u/.m3u8 加 proxy_cache**
（会冻结旧分片清单）；后台路径强制 HTTPS，App 更新/源路径保持客户端可达。

## 2. 配置上游

```bash
cp config/upstreams.example.json config/upstreams.json
# 编辑：登记上游配置地址、自有源、置顶顺序；凭据写服务器 .env（chmod 600），不进 git
```

## 3. 同步流水线

```bash
python3 scripts/pipeline.py --config config/upstreams.json --out-dir build/app  # 拉取→判定→镜像改写→过滤→发布
python3 scripts/healthcheck.py --config config/upstreams.json --out report.json
python3 scripts/validate_config.py lines/*.json
python3 scripts/build_duocang.py --lines lines/ --out app/duocang.json
```

顺序：拉取上游 → 逐站检测 → 镜像改写 → 过滤发布 → 后台同步 → 公网验证
（入口 200、线数、抽站播放流）。手动全流程跑通后再挂定时：

```cron
50 11 * * *  cd /opt/tvbox-integration && python3 scripts/healthcheck.py --config config/upstreams.json
45 12 * * *  cd /opt/tvbox-integration && ./scripts/rebuild.sh
55 12 * * *  cd /opt/tvbox-integration && ./scripts/filter.sh
5  13 * * *  cd /opt/tvbox-integration && ./scripts/sync_backend.sh
```

（rebuild/filter/sync 脚本按自有后台实现；本仓库提供校验与生成骨架。）

## 4. 后台对接

- 线表按 `(appid, name)` 复合键存储，全部软件同步同一线表（同名同序同址）；
- 同步脚本覆盖**全部**软件（新增软件自动纳入），勿写死单个 appid；
- 同步后解密 ini/接口抽验各软件线数一致；
- 试用模板与 VIP 模板分别维护，授权在后台完成。

## 5. 客户端内置

- APK 写死多仓入口 URL 与后台地址，版本号 tag/包内/代码常量三处统一；
- 出包前模拟新设备（试用模板）与已授权设备（完整模板）各拉一次，测不过不推送；
- 默认播放内核与解码策略按源自适应，不强制单内核。

## 6. 回滚与运维

- 每次发布备份：`duocang.json`、`lines/`、后台线表、过滤规则；
- 异常先回滚上一版再排查；死站清单与镜像映射持久化，防每日重建回退；
- 域名/证书到期前 30 天提醒，提醒前先实查是否已续费/自动续期。

## 7. 生产切入（已落地示例，2027-01-01）

在既有每日链（健康检查→重建→过滤→后台同步）中，过滤与后台同步之间
插入管线发布步（Asia/Shanghai 13:00）：

```cron
0 13 * * *  cd /opt/tvbox-integration && flock -xn /tmp/tvbox_integration_publish.lock python3 scripts/publish_production.py >> /opt/tvbox-integration/publish.log 2>&1
```

`publish_production.py` 从现行 `duocang.json` 生成上游配置，管线输出到
暂存目录，校验线数/名称/地址/顺序、逐线站数、空 lives、镜像文件齐全
后才原子发布（镜像→单线→duocang）；任一校验失败退出且不碰生产，
每日链保留过滤步输出。切入前备份 duocang/lines/crontab/后台线表，
回滚脚本恢复四者并重跑后台同步。

## 8. 三仓自动同步上游（已落地，2027-01-01）

`scripts/upstream_sync.py` 每日 13:02（Asia/Shanghai，服务器 UTC 05:02）
在管线发布（13:00）之后、后台同步（13:05）之前运行：

```cron
2 5 * * *  cd /opt/tvbox-integration && flock -xn /tmp/tvbox_upstream_sync.lock timeout 900 python3 scripts/upstream_sync.py --apply >> /opt/tvbox-integration/upstream_sync.log 2>&1
```

- youhunwl/TVAPP：解析 README 接口源索引为候选池（Apache-2.0，注明来源）；
- qist/tvbox：README 配置表仅作 URL 引用（无许可证，不复制/不镜像其
  jar/js/py/配置本体），只探测其中事实性 CMS 站点端点；
- litan1016/spider-craft：同步质量门禁文档哈希/版本（MIT，注明来源），
  不贡献源站；
- 三仓以 `git ls-remote` 检测 commit 变化，候选配置逐个拉取判定：
  404/410 确认死剔除，403/超时/解析失败保留不确定下轮复测；
- CMS 站逐站实拉（列表→播放地址→清单→首分片）证明可播才入本站
  `line_upstream_sync.json`（上游同步精选），与生产已有站去重；
  js/csp/py 标不确定保留登记，不冒充可播、不整类入仓；
- 入仓线无 raw 引用（无需镜像第三方本体）；报告发布为
  `lines/upstream_report.json`。证明站 <5 或大面积失败时不发布、
  保留上一版。每次发布备份 duocang 与旧线到
  `/opt/tvbox-integration/backups/upstream_<时间>/`；回滚为恢复备份
  duocang、删 cron 该行、重跑后台同步。
