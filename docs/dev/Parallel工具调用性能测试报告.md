# 并行工具调用性能测试报告

> 测试时间：2026-11-30  
> 测试对象：ToolCallingAgent 串行 vs 并行安全工具  
> 模型：`deepseek-chat`  
> 原始数据：
>
> - `docs/dev/parallel-benchmark-off.json`
> - `docs/dev/parallel-benchmark-on.json`

---

## 一、测试目标

验证：

1. 并行开关是否生效；
2. 不安全工具是否自动回退串行；
3. 串行和并行的 Token、Steps、工具调用次数是否一致；
4. 对 `get_time + calc` 这种快速安全工具，是否真的降低延迟。

---

## 二、测试配置

```text
引擎：ToolCallingAgent
模式：parallel_tools=0 / 1
任务：
  - parallel_safe_pair（get_time + calc）
  - multi_tool（时间 + 计算 + 天气）
重复：3 次
max_tool_workers=4
```

任务说明：

- `parallel_safe_pair`：两个工具都 `parallel_safe=True`，应产生并行 batch；
- `multi_tool`：包含天气工具，天气 `parallel_safe=False`，整批应回退串行。

---

## 三、Benchmark 结果

### 1. parallel_safe_pair

| 模式 | 成功 | Steps | Tools | Tokens 中位数 | 耗时中位数 | 并行 batch |
|---|---:|---:|---:|---:|---:|---:|
| 串行 | 3/3 | 2 | 2 | 4,110 | 2,019ms | 0 |
| 并行 | 3/3 | 2 | 2 | 4,111 | 1,814ms | 1 |

延迟变化：

```text
2,019ms → 1,814ms
约 -10.2%
```

### 2. multi_tool

| 模式 | 成功 | Steps | Tools | Tokens 中位数 | 耗时中位数 | 并行 batch |
|---|---:|---:|---:|---:|---:|---:|
| 串行 | 3/3 | 2 | 3 | 4,190 | 2,464ms | 0 |
| 并行 | 3/3 | 2 | 3 | 4,232 | 2,313ms | 0 |

说明：

- 即使 `parallel_tools=1`，因为天气工具不安全，`parallel_batches=0`；
- 耗时差异属于模型和外部服务波动，不是并行收益。

---

## 四、接口测试结果

### 1. 安全工具并行

```text
engine=toolcalling
parallel_tools=1
get_time + calc
```

结果：

```text
parallel_tool_calls=true
parallel_batches=1
tool_calls=2
tool_errors=0
```

### 2. 关闭并行

```text
parallel_tools=0
```

结果：

```text
parallel_tool_calls=false
parallel_batches=0
tool_calls=2
```

### 3. 不安全工具 batch

```text
天气 + RAG
parallel_tools=1
```

结果：

```text
parallel_tool_calls=true
parallel_batches=0
```

符合“整批中存在不安全工具则串行”的设计。

### 4. CodeAgent

```text
engine=code
parallel_tools=1
```

结果：

```text
parallel_tool_calls=false
parallel_batches=0
```

符合“CodeAgent 暂不并行”的设计。

### 5. 非法参数

```text
parallel_tools=abc
```

结果：HTTP 400，错误码 `PARALLEL_INVALID`。

---

## 五、分析

### 1. 并行链路有效

`parallel_safe_pair` 产生了 `parallel_batches=1`，说明：

- 白名单识别正确；
- ThreadPoolExecutor 被触发；
- 结果按原始顺序写回；
- 工具错误为 0；
- Token 基本不变。

### 2. 当前收益有限

`get_time` 和 `calc` 都是微秒级/毫秒级工具，线程池创建和调度成本占比高。

实测：

```text
约 -10.2% 延迟
```

但这只是 3 次中位数，且模型调用本身占大头，不能证明并行对所有工具都有明显收益。

### 3. 不安全工具确实回退

`multi_tool` 中包含天气工具：

```text
parallel_tool_calls=true
parallel_batches=0
```

说明安全边界生效。

### 4. CodeAgent 不受影响

CodeAgent 仍是：

```text
parallel_tool_calls=false
parallel_batches=0
```

### 5. 没有额外 Token 成本

并行不改变模型调用次数和工具参数，Tokens 基本一致。  
主要收益只可能来自工具执行延迟，而不是模型成本。

---

## 六、结论

当前实现适合作为**安全、可开关的并行工具执行基础设施**，但当前可并行工具太快，性能收益有限。

建议：

1. 默认保持关闭；
2. 对 `get_time + calc` 这种快速工具，不必默认开启；
3. 后续引入更慢且线程安全的工具（例如只读文件检索、独立外部 API）后再评估；
4. 增加受控延迟测试工具，用于验证线程池收益；
5. 如果要提高完成反馈速度，可以改成“完成即 yield，全部完成后按原始顺序写回 Memory”。

---

## 七、测试限制

- 每个任务仅 3 次重复；
- 模型输出和外部服务存在波动；
- 仅测试 ToolCallingAgent；
- 没有测试线程安全问题（因为安全工具是纯函数/只读）；
- 没有测试高并发和线程池饱和；
- 没有测量 CPU 和线程上下文切换成本。
