# 分层诊断工作流

输入一条低分样本、评测判词和首轮判据摘要。模型先用简明错误目录做全局分诊，需要时再展开相关经验卡和补取证据。最终报告保留主归因、下游后果、反证和待补信息。

## 跑通合成示例

使用 `moto` 环境的 Python 3.10 或以上版本。激活环境后运行以下命令，或直接用该环境下的 `python.exe` 执行 `demo.py`。

```powershell
python -B demo.py
```

示例使用本地合成日志和固定模型返回，无需安装依赖或配置模型凭证。两张候选卡申请同一个操作的重试记录。工作流将两个请求合并，按需读取两张卡，最后把已超期的成功结果作为主归因。输出 JSON 中的 `model_calls` 统计模型适配器调用次数，示例里的两次均调用固定返回函数。

## 组件

| 文件 | 用途 |
|---|---|
| [diagnosis.py](diagnosis.py) | 公开入口 `diagnose`、数据契约、按需载入、取证调度、引用和报告校验 |
| [model_prompt.py](model_prompt.py) | 分诊与复判的提示模板，内部模型适配器可调用 `build_messages` |
| [demo.py](demo.py) | 合成样本、模型替身和取证适配器，可作为接线示例 |
| [examples/knowledge/](examples/knowledge/) | 公共原则、简明目录和独立诊断卡的样例 |
| [手册重整与内部接入建议](docs/内部接入与手册重整.md) | 现有九节如何拆分、诊断卡模板和内部适配接口 |

## 运行路径

1. `Knowledge.load` 读取公共原则和简明目录。`diagnose` 将这些内容与 `Sample.facts` 一起提供给首轮模型。
2. 首轮返回一个可直接交付的 `report`，以及两个可为空的列表 `expand_types` 和 `requests`。同一 `check_id` 和 `scope_id` 的请求合并后执行。`max_checks` 默认为 4，超出的请求记录在 `deferred_checks`。
3. 展开了经验卡或执行了补查时，流程将新增材料和首轮报告交给模型复判一次。否则直接交付首轮报告。结果附证据明细以及执行过的补查。

内部接入从替换 `demo.py` 中的 `Sample` 构造方式、`demo_model` 和 `demo_investigator` 开始。案例范围由接入方关联，取证函数可以做直接查询或调用局部调查 Agent。
