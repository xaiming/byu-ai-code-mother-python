"""Minimal executable example for invoke and stream."""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class ExampleState(TypedDict):
    steps: list[str]


def node_a(state: ExampleState):
    return {"steps": [*state["steps"], "A"]}


def node_b(state: ExampleState):
    return {"steps": [*state["steps"], "B"]}


def basic_graph():
    graph = StateGraph(ExampleState)
    graph.add_node("a", node_a)
    graph.add_node("b", node_b)
    graph.add_edge(START, "a")
    graph.add_edge("a", "b")
    graph.add_edge("b", END)
    return graph.compile()


if __name__ == "__main__":
    demo = basic_graph()
    print(demo.invoke({"steps": []}))
    for update in demo.stream({"steps": []}, stream_mode="updates"):
        print(update)
