# Eval report (backend: uc-real, mock-LLM routing)

- 题数 50；有本体准确率 **100%**；无本体基线 **4%**；阈值泄露 0

| 类别 | 题数 | 有本体 | 基线 |
|---|---|---|---|
| concept | 14 | 14 | 0 |
| metric_value | 16 | 16 | 1 |
| rule | 8 | 8 | 0 |
| domain | 5 | 5 | 1 |
| permission | 5 | 5 | 0 |
| gap | 2 | 2 | 0 |

## 检索 vs 引用（按域）
| 域 | 检索命中 | 被引用 | 引用率 |
|---|---|---|---|
| domains/telecom-fraud | 80 | 29 | 0.362 |
| (无域) | 35 | 0 | 0.0 |
| domains/common | 16 | 2 | 0.125 |
| domains/marketing | 5 | 4 | 0.8 |

## 缺口队列（无定义的问题）
- 洗钱分层交易是什么？
- 虚拟货币场外交易的定义是什么？

## 未通过（有本体）
