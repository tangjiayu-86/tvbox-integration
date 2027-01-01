# 接口规范

## 多仓入口 duocang.json

客户端内置此地址。数组元素双字段兼容不同壳（有的读 name/url，有的读 sourceName/sourceUrl）：

```json
[
  {
    "name": "示例线（51站）",
    "url": "https://example.com/app/lines/line_example.json",
    "sourceName": "示例线（51站）",
    "sourceUrl": "https://example.com/app/lines/line_example.json"
  }
]
```

规则：名称带站数便于核对；顺序即客户端显示顺序（精选线置顶并在过滤规则中钉住）；
禁止广告线与 warningText；地址一律本站 HTTPS（镜像后），不直连 raw 上游。

## 单线配置 line_<id>.json

标准 TVBox 配置子集：

```json
{
  "spider": "https://example.com/app/lines/mirror/spider.jar;md5;<md5>",
  "sites": [
    {"key": "cms_example", "name": "示例CMS", "type": 1,
     "api": "https://example.com/api.php/provide/vod/", "searchable": 1, "quickSearch": 1, "filterable": 1},
    {"key": "js_example", "name": "示例JS", "type": 3,
     "api": "https://example.com/app/lines/mirror/js_example.js"}
  ],
  "lives": [
    {"name": "直播示例", "type": 0, "url": "https://example.com/live.m3u", "playerType": 1}
  ],
  "parses": []
}
```

规则：
- `lives` 为空时**删除该字段**，禁止 `"lives": []`（部分壳取 lives[0] 越界）；
- spider/jar/js/ext/live 引用全部本站镜像地址，相对路径在重建时改写为绝对地址；
- 站点 key 全线唯一；同名站去重以实测可播者优先；
- 配置中不出现任何账号 token/cookie（订阅凭据只存服务端，经代理接口暴露脱敏配置）。
