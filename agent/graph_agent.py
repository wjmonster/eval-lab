"""W2 D3 第 1 步：最小的一张图（模型 → 结束），不带任何工具。"""
# ↑ 文件说明：程序不执行它，只是给人看的标题

import json

import operator   # 借 Python 自带的 operator，只为了 operator.add
from typing import Annotated,Literal, TypedDict   # 借两个工具：Annotated 给类型加备注，TypedDict 用来画表格

from langgraph.errors import GraphRecursionError   # 步数到顶时框架抛的这个异常，我们要接住它
from langgraph.graph import StateGraph, START, END   # 借建图的三个零件：画板 / 入口 / 出口

from eval_lab.llm import call_chat   # 借自己写的函数：能带工具调模型的那个（llm.py 里）
from agent.raw_react import TOOLS, run_tool, MAX_OBS_CHARS


SYSTEM = (   # 系统的“入职说明”，每次请求都会带上
    "你是一个订单助手。需要数据时必须调用工具，不要凭空编造金额。"   # 第一条规矩：要数据必须查
    "算钱必须用 calc，不要心算。拿到足够信息后直接给结论，不要再调工具。"   # 第二条规矩：算钱必须走工具
)   # 括号收尾，两段字符串会自动拼成一整句

MAX_STEPS = 6   # 最多让模型思考几轮；到顶必须说人话，不能崩


class AgentState(TypedDict):   # 定义“流转单”长什么样，名字叫 AgentState
    # 下面这行是全篇重点：列表相加 = 把新消息接到老消息后面
    messages: Annotated[list, operator.add]   # 单上只有一栏 messages（装列表）；operator.add 就是“往后接”这条规则（reducer）


def _assistant_dict(msg,calls) ->dict:
    """把SDK返回的消息转成字典，tool_calls要原样留着"""
    d={"role":"assistant","content":msg.content or ""}
    if calls:
        d["tool_calls"]=[
            {"id":c.id,"type":"function","function":{"name":c.function.name,"arguments":c.function.arguments}}
            for c in calls
        ]
    return d



def call_model(state: AgentState):   # 定义第一个工位；state 就是那张写满消息的流转单
    print(f"  [node] call_model 进来了，手里有 {len(state['messages'])} 条消息")   # 温度计 1：进来时手里有几条消息
    rec, msg = call_chat("zhipu", state["messages"],tools=TOOLS,   # 把整份对话交给智谱；一次接两个返回值：rec=账本，msg=模型的回话
                         case_id="graph-step1", prompt_version="w2d3")   # 这两个只是写进日志的标签，方便以后按名字筛
    print(f"  [llm] 用了 {rec.latency_ms}ms")   # 温度计 2：这次调用花了多少毫秒
    calls = getattr(msg, "tool_calls", None) or []
    return {"messages": [_assistant_dict(msg, calls)]}



def call_tools(state: AgentState):
    """工位 2：执行上一步要求的工具，把结果作为 tool 消息交回去。"""
    last = state["messages"][-1]
    out = []
    for c in last.get("tool_calls", []):
        name = c["function"]["name"]
        try:
            args = json.loads(c["function"]["arguments"] or "{}")
        except json.JSONDecodeError:
            result = {"ok": False, "error": "参数不是合法 JSON"}
        else:
            result = run_tool(name, args)

        obs = json.dumps(result, ensure_ascii=False)
        if len(obs) > MAX_OBS_CHARS:
            obs = obs[:MAX_OBS_CHARS] + f"...（已截断，原长度 {len(obs)} 字）"
        print(f"  [tool] {name} -> {obs[:60]}")
        out.append({"role": "tool", "tool_call_id": c["id"], "content": obs})
    return {"messages": out}


def should_continue(state: AgentState) -> Literal["call_tools", "__end__"]:
    """岔路口：最后一条有 tool_calls 就去调工具，没有就收工。"""
    last = state["messages"][-1]
    if last.get("tool_calls"):
        return "call_tools"
    return END


builder = StateGraph(AgentState)   # 开始建图，并告诉它用 AgentState 这张表（这时还只是图纸）
builder.add_node("call_model", call_model)   # 登记工位：名字叫 "call_model"（字符串，给岔路指路用），要跑的函数是 call_model
builder.add_node("call_tools", call_tools)
builder.add_edge(START, "call_model")   # 连线：从入口直接走进 call_model
builder.add_conditional_edges("call_model", should_continue)
builder.add_edge("call_tools", "call_model")
graph = builder.compile()   # 把图纸编译成真正能跑的图


def run_graph(question: str, max_steps: int = MAX_STEPS) -> str:
    """跑一整张图，返回最终答案。步数到顶时返回一句人话，不崩。"""
    init = [   # 开局的两条消息
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": question},
    ]
    try:
        # recursion_limit 数的是"节点执行次数"，不是"模型调用次数"，所以要比 max_steps 宽
        out = graph.invoke({"messages": init}, {"recursion_limit": max_steps * 2 + 2})
    except GraphRecursionError:
        # 框架的护栏是"炸"，我们接住，改成手写版那种说人话的失败
        print("\n[guard] 触发 recursion_limit，图被强制中断")
        return f"达到步数上限 {max_steps}，任务未完成（已停止，不猜测结果）"

    print(f"\n消息总条数：{len(out['messages'])}")
    return out["messages"][-1].get("content") or "(空回答)"


if __name__ == "__main__":   # 只有直接运行本文件时，下面才执行
    import sys
    question = sys.argv[1] if len(sys.argv) > 1 else "帮我查订单 A1001，按 8 折算总价"
    print(f"问题：{question}\n")
    print("最终答案：" + run_graph(question))
