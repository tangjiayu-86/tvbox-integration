# tvbox-集成（tvbox-integration）

把多个上游 TVBox 生态项目**通过接口集成**为一套「软件内置多仓源 + 实时同步更新」服务：
软件出厂只内置一个多仓入口地址，源的新增、剔除、镜像与健康状态全部在服务端完成，
客户端重启/刷新即拿到最新多仓，无需发新版 APK。

> 现行生产入口（示例部署）：`https://tv.xigeer.xyz/app/duocang.json`（61 线，后台两软件同步下发）。
> 本仓库只放**集成规范、同步流水线与部署流程**，不收录第三方 APK、jar、影视内容与任何凭据。

## 思路（一句话）

三个上游各取所长、只做接口级集成，不整仓复制：

| 上游 | 定位 | 本项目取什么 | 不取什么 |
|---|---|---|---|
| [youhunwl/TVAPP](https://github.com/youhunwl/TVAPP)（Apache-2.0） | Android TV 应用与接口源索引 | 接口源/直播源的**发现清单**与单仓/多仓概念分类，作为上游候选池 | 其收录的第三方 APK 本体、破解/解锁类应用 |
| [qist/tvbox](https://github.com/qist/tvbox)（无许可证，见下） | TVBox/OK影视配置文件集（js/py/jar/live/json） | 配置**格式与组织方式**参考（sites/lives/spider、js/py/csp 分类） | 其 jar/js/py 文件本体不直接再分发；仅以接口引用并镜像校验 |
| [litan1016/spider-craft](https://github.com/litan1016/spider-craft)（MIT） | 影视源开发技能包+实验室（探测/门禁/回归） | 源**质量门禁方法**：真直链验证、六接口回归、失败不缓存毒化等检查项 | 其示例源的目标站点凭据（本就没有）；PoW 仅限算法公开的开放挑战 |

许可证与合规细节见 [docs/sources-and-licenses.md](docs/sources-and-licenses.md)。

## 架构

```
上游发现            同步流水线（服务端，定时）                 发布层                 客户端
─────────          ──────────────────────────               ────────              ────────
TVAPP 接口索引  ─┐   1 拉取上游配置/清单（只读）               duocang.json          甲骨文影视
qist 配置格式   ─┼─► 2 逐站检测：首页→分类→详情→播放流实拉 ─►  lines/line_*.json ─►  野火聚合
自有源/自选包   ─┘   3 镜像外部 jar/js/直播引用到本站          mirror/ 静态文件       (内置多仓入口)
spider-craft 门禁    4 过滤：确认死剔除 / 不确定保留标注        后台 app_duocang 同步
                     5 发布：模板持久化 + 后台同步 + 公网验证
```

- **接口层**：多仓入口 `duocang.json`（`name/url/sourceName/sourceUrl` 双字段兼容不同壳），
  每条线一个 `lines/line_<id>.json`（标准 TVBox 配置：`spider/sites/lives/parses`）。
  规范见 [docs/api.md](docs/api.md)。
- **同步更新**：每日链（示例时区 Asia/Shanghai）11:50 健康检查 → 12:45 重建 →
  12:55 过滤 → 13:05 后台同步。任一步失败保留上一版发布物，不发布半成品。
- **软件内置方式**：APK 只写死多仓入口 URL 与后台地址；试用→VIP 授权流程由后台模板控制
  （试用模板/完整模板），客户端不硬编码源列表。详见 [docs/architecture.md](docs/architecture.md)。
- **质量门禁**（源自 spider-craft 方法 + 本项目实测教训）：
  - 可播 = 播放流本身被实际拉取（清单+分片），详情页有播放地址不算；
  - js/drpy 必须用运行时逐站执行到播放流，未执行过的 js 不交付；
  - 外部 `raw.githubusercontent.com` 等引用先镜像到本站并换地址，防国内直连拉不到；
  - 确认死亡才剔除；403/超时/需认证保留并标注不确定；
  - csp 服务端只能验 jar/类/ext，单独标注「播放未证实」，不冒充可播；
  - 空 `"lives": []` 必须删除（部分壳解析越界弹「配置解析失败」）。

## 部署流程（照做可实现）

完整版见 [docs/deployment.md](docs/deployment.md)，概要：

1. **准备**：一台 Linux 服务器 + 域名 + HTTPS 证书；静态目录承载 `duocang.json`、`lines/`、`mirror/`。
2. **配置**：复制 `config/upstreams.example.json` 为 `config/upstreams.json`，
   填上游清单地址与自有源；凭据一律走环境变量/服务器 `.env`（600 权限），不进仓库。
3. **流水线**：部署 `scripts/` 三件套（拉取检测、镜像改写、过滤发布），
   先手动全流程跑一遍并公网验证，再挂定时任务（cron 示例在部署文档）。
4. **后台对接**：把多仓线表同步进管理后台（如 `app_duocang`，按软件 appid 复合键），
   所有软件同名同序同址；软件名称/版本/更新地址保持各自独立。
5. **客户端内置**：APK 内置多仓入口 URL；新装进试用模板、后台授权后下发完整模板。
6. **回滚**：每次发布前备份上一版 `duocang.json`+`lines/`+后台线表；
   出问题切回备份并停定时链排查，不连发试错版。

## 目录结构

```
tvbox-integration/
├── README.md                  # 本文件：思路、架构、部署概要、来源
├── docs/
│   ├── architecture.md        # 接口层/同步机制/内置方式/门禁细则
│   ├── api.md                 # 多仓与单线配置接口规范
│   ├── deployment.md          # 部署流程（服务器/定时/后台/回滚）
│   └── sources-and-licenses.md# 三个上游来源、许可证与合规边界
├── config/
│   └── upstreams.example.json # 上游清单配置示例（无凭据）
├── api/
│   └── duocang.example.json   # 多仓入口示例（双字段格式）
├── examples/
│   └── line.example.json      # 单线 TVBox 配置示例
├── scripts/
│   ├── pipeline.py            # 同步管线：拉取→判定→镜像改写→过滤→发布
│   ├── publish_production.py  # 生产发布步：校验与生产一致才原子发布，失败不碰生产
│   ├── validate_config.py     # 配置静态校验（空 lives/raw 残留/双字段）
│   ├── build_duocang.py       # 由线表生成 duocang.json
│   └── healthcheck.py         # 逐站健康检查骨架（实拉播放流判定）
├── NOTICE                     # 来源与第三方声明
├── LICENSE                    # 本仓库自有代码 MIT
└── .gitignore
```

## 快速验证（本地）

```bash
python3 scripts/pipeline.py --config config/upstreams.local.example.json --out-dir build/app
python3 tests/test_pipeline.py
python3 scripts/validate_config.py api/duocang.example.json examples/line.example.json
python3 scripts/build_duocang.py --help
python3 scripts/healthcheck.py --help
```

## 来源与声明

- 上游项目：[youhunwl/TVAPP](https://github.com/youhunwl/TVAPP)、
  [qist/tvbox](https://github.com/qist/tvbox)、
  [litan1016/spider-craft](https://github.com/litan1016/spider-craft)，详见
  [docs/sources-and-licenses.md](docs/sources-and-licenses.md) 与 [NOTICE](NOTICE)。
- 本仓库不托管影视内容、不收录第三方 APK/jar 本体、不含任何账号凭据；
  源站内容版权归其权利方，仅供个人学习与自有设备使用，禁止商用。
- 使用者须自行确认目标站点服务条款与当地法律；侵权内容请联系删除。
