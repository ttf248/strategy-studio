# CSV 合约池导入

`symbol_pool_csv_import` 任务用于将外部券商或行情软件导出的报价 CSV 列表自动归一化为项目统一的 Yahoo Finance 代码，并写入按业务日版本化的数据库合约池。仓库内置样例位于 [config/cli-symbol-pool-csv-import.example.yaml](../config/cli-symbol-pool-csv-import.example.yaml)，读取 [样例代码列表](../samples/symbol-pool-quotes.csv)。解析核心实现见 [strategy_studio/domains/symbols/csv_import.py](../strategy_studio/domains/symbols/csv_import.py)。

## 快速使用

```powershell
# 校验模板与 CSV 文件可读性
python strategy_studio_cli.py --config config/cli-symbol-pool-csv-import.example.yaml --action validate

# 执行导入
python strategy_studio_cli.py --config config/cli-symbol-pool-csv-import.example.yaml
```

### 任务 YAML 字段

```yaml
version: 1
tasks:
  - kind: symbol_pool_csv_import
    name: 导入自选池
    csv_path: ../samples/symbol-pool-quotes.csv   # 相对当前任务 YAML 所在目录解析，文件必须存在
    pool_key: yahoo_quote_sample        # 必填，正则 ^[a-z0-9][a-z0-9_-]{1,63}$
    pool_name: Yahoo 行情导入样例池
    description: 自选报价导入
    version_date: "2026-11-28"         # 可选，快照版本日期
    strict: false                      # 可选，默认 false；true 时遇不支持代码立即报错
```

## CSV 格式与代码归一化规则

CSV 文件按 `utf-8-sig` 编码读取，表头不区分大小写，支持以下中英文列别名：

- **代码列（必填）**：`代码` / `symbol` / `ticker`
- **名称列（可选）**：`名称` / `name`
- **市场列（可选）**：`市场` / `market`

### 归一化映射表

| 输入示例 | 归一化结果 | 归属市场 | 交易所 | 规则说明 |
| --- | --- | --- | --- | --- |
| `600999.SH` | `600999.SS` | `CN` | `SH` | `.SH` 转为 Yahoo 上交所后缀 `.SS` |
| `510300.SS` | `510300.SS` | `CN` | `SH` | 保持 `.SS` |
| `000333.SZ` | `000333.SZ` | `CN` | `SZ` | 保持 `.SZ` |
| `899050.BJ` | `899050.BJ` | `CN` | `BJ` | 保持 `.BJ` |
| `00700.HK` / `03888.HK` | `0700.HK` / `3888.HK` | `HK` | `HKEX` | 纯数字且 `1..99999`，按 4 位补零（5 位代码保留 5 位） |
| `AAPL.US` | `AAPL` | `US` | `""` | 去除 `.US` 后缀 |
| `NVDA`（市场列为 `美股`/`US`/`USA`/`United States`） | `NVDA` | `US` | `""` | 无后缀但市场列明确为美股时按美股保留 |
| `7203.JP` | `7203.T` | `JP` | `TSE` | `.JP` 转为 Yahoo 东证后缀 `.T` |

### 过滤、去重与严格模式

- **显式指数跳过**：以 `.` 开头的代码（如 `.IXIC`）计入 `skipped_indexes`，自动跳过且**不触发** `strict` 报错。
- **重复代码去重**：归一化后重复出现的 `symbol` 计入 `skipped_duplicates`，保留首次出现的记录并按出现顺序分配 `rank`（`1..N`）。
- **不支持格式与空代码**：无法匹配上述规则的行计入 `skipped_unsupported`；`strict: false` 时跳过并记录样例，`strict: true` 时抛出 `ValueError` 中止导入。若最终有效成员数为 `0`，无论是否开启严格模式都会报错。

## 快照版本化与系统池保护

- **版本日期优先级**：`version_date` > `source_date` > 当天日期；CSV 文件名自动记录在 `symbol_pools.source_name` 中用于追溯。
- **幂等与历史保留**：
  - 若新导入的规范成员列表与该 `pool_key` 最新快照完全一致，系统标记 `unchanged=True`，不新增冗余版本。
  - 同 `pool_key`、同 `version_date` 重跑会原子替换该日快照；不同 `version_date` 则并存保留历史版本（默认读取最新日期快照）。
- **保护边界**：禁止导入覆盖 5 个系统固定研究池（`a_share_bull_2014_2015_hot`、`a_share_bull_2020_2021_hot`、`a_share_ai_chain_2026_hot`、`cn_hk_ev_chain_2026_focus`、`global_indices`）以及默认池 `nasdaq_100`。导入操作不会删除已有历史行情或历史报告。

## 仓库样例核对结果

人工编写的样例 CSV 含 7 条记录。使用样例模板导入至 `yahoo_quote_sample` 时，得到 5 个有效成员（CN 2 个、HK 1 个、US 2 个），自动跳过 1 个显式指数和 1 个不支持的代码。
