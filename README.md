# Universal Messy Data Engine

把本地行业数据变成可重放的故障样本，用于训练、测试导入程序或核对数据清洗结果。引擎离线运行，使用 Python 3.10+ 标准库。在仓库根目录执行以下命令。

## 从一张订单表开始

[示例订单](examples/orders.csv) 有 10 行虚构数据。以下命令把 5 行内容改乱，保留另外 5 行作对照。输出路径必须是新文件。

```bash
python -m messy_data --csv examples/orders.csv --seed 42 --fault-percent 50 --output orders.jsonl --json
```

终端只显示统计，文件中每行是一条 JSON 记录。以第 3 条原始订单为例，故障类型为 `swapped`。

| 字段 | 原始值 `data.clean` | 交给程序的值 `data.dirty` |
|---|---|---|
| 订单号 | 00103 | 00103 |
| 品名 | 阀门 | 阀门 |
| 数量 | 8 | 2026-06-12 |
| 交付日期 | 2026-06-12 | 8 |

**只把 `data.dirty` 传给待测程序。** 用 `data.clean` 核对修复结果，用 `stage` 分析哪种错误最难处理。`data.row` 是不含表头、从 1 起算的源记录号。一个字段内的换行不增加记录号。

下面的示例评估一个只会清理首尾空白的订单处理函数。

```python
import json
from collections import Counter

def repair(order):
    return {key: value.strip() for key, value in order.items()}

correct = total = 0
unresolved = Counter()
with open("orders.jsonl", encoding="utf-8") as samples:
    for line in samples:
        sample = json.loads(line)
        pair = sample["data"]
        result = repair(pair["dirty"])
        total += 1
        if result == pair["clean"]:
            correct += 1
        else:
            unresolved[sample["stage"]] += 1
print(correct, total, dict(unresolved))
```

在这个例子中，处理后有 7 行完全正确。剩余 2 行缺值、1 行错列。对于无法可靠复原的缺失值，行业程序也可以选择标记待核对，单独评估检出率和误报率。

如果下游程序只读 CSV，可以从同一份结果写出仅含业务字段的文件。行序与 JSONL 一致，评分时可按行配对。

```python
import csv
import json

with open("orders.jsonl", encoding="utf-8") as samples, open(
    "orders-dirty.csv", "x", encoding="utf-8", newline=""
) as target:
    for i, line in enumerate(samples):
        row = json.loads(line)["data"]["dirty"]
        if i == 0:
            writer = csv.DictWriter(target, fieldnames=list(row))
            writer.writeheader()
        writer.writerow(row)
```

## 输入和扰动规则

| 参数 | 输入条件 | 结果 |
|---|---|---|
| `--csv FILE` | 逗号分隔的 UTF-8 表格，可带 BOM。第一条记录为表头，列名去除首尾空白后非空且唯一，至少一行数据，各行等宽 | 每行一对原始值和扰动值，字段均为字符串，保留前导零和小数位 |
| `--epss FILE` | 含 `cve,epss` 的 CSV、CSV.GZ 或已关闭的 SQLite 快照，表为 `epss(id, probability)` | 每页依次输出 `mixed` 和 `retry`。后者是规范化后的干净 ID 和分数，其他列不导出 |
| `--sbom FILE` | 已知可信的 JSON 对象，UTF-8 或带 BOM 的 UTF-16。拒绝重复键和非法数值常量 | 随机顺序输出截断、编码损坏、重复键 3 个版本，随后 `retry` 逐字节返回原文件。用 `base64` 保存二进制 |

普通 CSV 按 100 条记录一批处理。每批随机选择不同的行，对每行实施一次确实改变内容的操作。存在受影响行时还会打乱批内顺序。`--fault-percent` 是 0 至 100 的整数，默认 5。受影响行数按总数乘比例四舍五入，小表可能为零。0% 保持原顺序和原值，100% 保证每行都变动。

- `clean` 保留输入行。
- `missing` 将一个非空字段置为空字符串。
- `whitespace` 在一个值前后添加空格和制表符。
- `swapped` 对调同一行内两个不同的值。

CSV 的 `clean` 指用户提供的原值。引擎检查表格结构，不判断业务内容是否正确。先处理文件开头的说明行、变长行和其他分隔符。字段长度受 Python `csv.field_size_limit()` 限制。

EPSS 沿用原有规则。扰动比例只控制冲突值、字段缺失等实质错误涉及的 ID 数量。即使为 0%，`mixed` 仍会改变大小写、空白和顺序。分数必须在 [0, 1] 内，且转为浮点再写为十进制时不丢失数值精度。可用 `--reference-epss OTHER` 与同批次的独立可信快照校对。开启该选项时，先在内存中完整比对 ID 和分数，匹配后才产生样本。SBOM 故障数不受比例控制。

## 运行与重放

```bash
python -m messy_data --list
python -m messy_data --case recovery/kev --seed 42 --emit
python -m messy_data --case inputs/epss --rounds 2 --json
python -m unittest discover -v
```

- 不提供本地文件时有 53 个内置用例。`--emit` 只向终端输出合成样本，`--json` 输出统计。传入 `--csv` 时才会启用 `inputs/csv`。
- `--output FILE` 显式保存单个本地输入的 JSONL，并自动选择对应的用例。文件含原始数据，**扰动不会脱敏**。敏感数据请先脱敏，结果放在私有目录，避免提交到仓库。
- 只有全部轮次成功才会发布输出文件。目标目录需要可写并支持硬链接。已有文件不会被覆盖。退出码 0 表示成功，1 表示生成或保存失败，2 表示选项或路径不合法。
- `--rounds N` 从 `--seed` 起连续取 N 个种子。固定输入文件、命令参数、代码和 Python 版本来重放。按原始文件或业务实体划分训练集与验证集，再分别扰动，避免同一条记录的变体跨集合泄漏。
- 合成场景里的 `control` 是对照样本，可能已含边界情况。`retry` 可能是更新后的响应。二者都不能在所有用例中直接当作训练真值。标准相关示例不执行完整的官方 Schema 验证。

Python 调用方可以直接迭代，无需导出文件。

```python
from pathlib import Path
from messy_data import cases, run_case

name = "inputs/csv"
operation = cases(csv_path=Path("examples/orders.csv"), fault_percent=50)[name]
for stage, pair in run_case(name, operation, seed=42):
    print(pair["row"], stage)
```

CSV 迭代时，后续批次可能因输入格式不合法而报错。需要整份数据成功后才交付给下游时，请用 `--output`。

## 架构评审

[查看升级前后对比及设计取舍](docs/architecture.md)。当前版本保持离线，图中的独立下载命令尚未实施。
