# 手写 ReAct 与 LangGraph 版对照（W2 D3）

同一件事写了两遍：`agent/raw_react.py`（不用框架）和 `agent/graph_agent.py`（LangGraph）。
两版跑同一个问题「帮我查订单 A1001，按 8 折算总价」，答案都是 239.2，消息都是 7 条。

下面是 5 条实质差异，每条都附实测证据。

## 1. 循环：从代码变成图的形状

- 手写版：`for step in range(1, max_steps + 1)`，靠一个 `return` 跳出。
- 框架版：一条 `builder.add_edge("call_tools", "call_model")`。循环不再是代码，是图里的一根回头箭头。

## 2. 状态：从"我改全局列表"变成"我交增量"

- 手写版：`messages.append(...)`，直接改自己手里的列表。
- 框架版：节点只能 `return {"messages": [新消息]}`，合并规则写在
  `messages: Annotated[list, operator.add]` 上（reducer = 列表相加）。

后果：节点拿不到"整份状态的所有权"，只能声明自己改了哪一块。多条路径并行时不会互相覆盖。

## 3. 终止判断：从 if 变成岔路口

- 手写版：`if not calls: return msg.content`。
- 框架版：`should_continue()` 返回 `"call_tools"` 或 `END`，由 `add_conditional_edges` 决定往哪走。

## 4. 步数护栏：语义变了，而且护栏是"炸"不是"劝"

- 手写版：`for step in (1..max_steps)`，到顶返回一句话「达到步数上限 6，任务未完成」。
- 框架版：`recursion_limit`，到顶抛 `GraphRecursionError`，程序直接退出（实测退出码 1）。

必须自己 try/except 才能变成优雅失败。改完后的表现：
`[guard] 触发 recursion_limit，图被强制中断` + 「达到步数上限 1，任务未完成（已停止，不猜测结果）」

实现方式：抽了一个 `run_graph(question, max_steps)`，把 invoke 和异常处理包在一起，
这样既能被命令行调用，也能被测试直接传 `max_steps=1` 验证。（`scratch/_check_guard.py`）

**语义差异（容易埋雷）**：`recursion_limit` 数的是"节点执行次数"。
一个 3 步模型调用的任务，实际跑 5 个节点，所以 `--max-steps 2`（limit=6）不会触发。

## 附：两个踩过的坑

1. **节点返回 None 不会报错，会一路传到下一站才炸。**
   `_assistant_dict` 里 `return d` 缩进进了 `if calls:` 内，模型不调工具时函数返回 None，
   reducer 照样把它收进 messages，直到岔路口 `last.get(...)` 才报
   `AttributeError: 'NoneType' object has no attribute 'get'`。
   教训：报错的位置（岔路口）不是出错的位置（上游节点）。

2. **`import agent.raw_react` 要求从项目根目录启动。**
   必须 `python -m agent.graph_agent`，用 `python agent\graph_agent.py` 会
   `ModuleNotFoundError`——启动方式错了，不是代码错了。


## 5. 可观测性：框架解决编排，不解决观测

- 框架能给：`graph.get_graph().draw_mermaid()` —— 真实拓扑图，手写版没有这个。
- 框架**不给**：每次工具调用的名字、参数、耗时、成败。这两版都复用同一个 `run_tool`，
  日志里仍然只有 LLM 调用记录，没有独立的 tool span。

结论：D4 要补的 trace 不会因为换框架而自动出现。
