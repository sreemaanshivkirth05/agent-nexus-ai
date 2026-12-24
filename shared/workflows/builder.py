"""Bounded workflow graph and data contracts. Runtime transitions live in Temporal."""

from collections import defaultdict
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from shared.agent.contracts import Numbers, Objective

Capability = Literal["numeric_summary", "workspace_context", "analytics", "research", "operations"]
Kind = Literal[
    "trigger",
    "agent",
    "custom",
    "mcp",
    "condition",
    "parallel",
    "loop",
    "delay",
    "approval",
    "transform",
    "output",
]
Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,47}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Tool = Literal[
    "analytics/calculate_numeric_summary",
    "database/get_equipment_utilization",
    "document/extract_document_text",
    "document/search_knowledge",
    "document/recall_memory",
]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Node(Model):
    id: Key
    kind: Kind
    label: Title
    x: float = Field(ge=-10000, le=10000, default=0)
    y: float = Field(ge=-10000, le=10000, default=0)
    capability: Capability | None = None
    agent_id: UUID | None = None
    analytics_node: Key | None = None
    research_node: Key | None = None
    research_type: Literal["document_analysis", "invoice_discrepancy", "business_research"] = (
        "document_analysis"
    )
    analytics_mode: Literal["performance", "forecast"] = "performance"
    tool: Tool | None = None
    condition: Literal["has_document", "has_numbers", "has_dataset"] | None = None
    seconds: int | None = Field(default=None, ge=1, le=120, strict=True)
    iterations: int | None = Field(default=None, ge=1, le=5, strict=True)
    operation: Literal["count", "sum"] | None = None


class Edge(Model):
    source: Key
    target: Key
    branch: Literal["always", "yes", "no"] = "always"


class Graph(Model):
    name: Title
    description: str = Field(default="", max_length=500)
    nodes: list[Node] = Field(max_length=20)
    edges: list[Edge] = Field(max_length=48)
    minutes: int = Field(default=12, ge=1, le=20, strict=True)


class Inputs(Model):
    objective: Objective
    numbers: Numbers = Field(default_factory=list)
    dataset_id: UUID | None = None
    document_id: UUID | None = None
    knowledge_collection: UUID | None = None
    memory_enabled: bool = True


def tool_arguments(tool: Tool, inputs: Inputs) -> dict | None:
    if tool == "analytics/calculate_numeric_summary":
        return {"numbers": inputs.numbers} if inputs.numbers else None
    if tool == "database/get_equipment_utilization":
        return {"dataset_id": str(inputs.dataset_id)} if inputs.dataset_id else None
    if tool == "document/search_knowledge":
        return (
            {"collection_id": str(inputs.knowledge_collection), "query": inputs.objective[:300]}
            if inputs.knowledge_collection
            else None
        )
    if tool == "document/recall_memory":
        return {"query": inputs.objective[:240]} if inputs.memory_enabled else None
    return {"document_id": str(inputs.document_id)} if inputs.document_id else None


def dependencies(graph):
    result = defaultdict(list)
    for edge in graph.edges:
        result[edge.target].append(edge)
    return result


def problems(graph: Graph) -> list[str]:
    by_id = {node.id: node for node in graph.nodes}
    if len(by_id) != len(graph.nodes):
        return ["Node identifiers must be unique."]
    triggers = [node for node in graph.nodes if node.kind == "trigger"]
    outputs = {node.id for node in graph.nodes if node.kind == "output"}
    if len(triggers) != 1 or not outputs:
        return ["Add exactly one trigger and at least one output."]
    if any(e.source not in by_id or e.target not in by_id for e in graph.edges):
        return ["Every connection must link two existing nodes."]
    if len({(e.source, e.target, e.branch) for e in graph.edges}) != len(graph.edges):
        return ["Remove duplicate connections."]

    incoming = dependencies(graph)
    outgoing = defaultdict(list)
    for edge in graph.edges:
        outgoing[edge.source].append(edge)
    if incoming[triggers[0].id]:
        return ["The trigger cannot have an incoming connection."]

    ordered = {triggers[0].id}
    ancestry = defaultdict(set)
    for _ in graph.nodes:
        for node in graph.nodes:
            links = incoming[node.id]
            if node.id not in ordered and links and all(e.source in ordered for e in links):
                ordered.add(node.id)
                for edge in links:
                    ancestry[node.id].update({edge.source, *ancestry[edge.source]})
    if len(ordered) != len(graph.nodes):
        return ["Connect every node to the trigger and remove circular dependencies."]

    errors = []
    if sum(node.kind == "mcp" for node in graph.nodes) > 4:
        errors.append("Use at most four direct MCP nodes per run.")
    agents = [n for n in graph.nodes if n.kind in ("agent", "custom")]
    operations = [n for n in agents if n.capability == "operations"]
    if len(agents) > 8 or len(operations) > 1:
        errors.append("Use at most eight agent nodes and one synthetic operations node.")
    for node in graph.nodes:
        links = outgoing[node.id]
        branches = {edge.branch for edge in links}
        if node.kind == "output" and links or node.kind != "output" and not links:
            errors.append(f"{node.label}: each path must end at an output.")
        if node.kind == "condition":
            if not node.condition or branches != {"yes", "no"}:
                errors.append(f"{node.label}: select a condition and connect both results.")
        elif branches - {"always"}:
            errors.append(f"{node.label}: only condition nodes have yes/no connections.")
        if node.kind == "parallel" and len({edge.target for edge in links}) < 2:
            errors.append(f"{node.label}: connect at least two parallel branches.")
        required = {
            "delay": "seconds",
            "mcp": "tool",
            "loop": "iterations",
            "transform": "operation",
        }
        if node.kind in required and getattr(node, required[node.kind]) is None:
            errors.append(f"{node.label}: complete the node configuration.")
        if node.kind in ("agent", "custom") and (
            not node.capability or (node.kind == "custom" and not node.agent_id)
        ):
            errors.append(f"{node.label}: select an agent and its capability.")
    for node in operations:
        for name in ("analytics", "research"):
            upstream = getattr(node, f"{name}_node")
            if (
                upstream not in ancestry[node.id]
                or by_id[upstream].capability != name
                or (by_id[upstream].kind not in ("agent", "custom"))
            ):
                errors.append(f"{node.label}: select an upstream {name} agent as evidence.")
    return errors


def reachable(edges, results):
    """A join waits for all predecessors and runs when at least one route reached it."""
    return not edges or any(
        results[e["source"]]["state"] == "completed"
        and (e["branch"] == "always" or results[e["source"]].get("branch") == e["branch"])
        for e in edges
    )


def templates() -> dict[str, Graph]:
    def shape(key, name, specification, connections):
        nodes = [
            Node(id=id_, kind=kind, label=label, x=x, y=y, **config)
            for id_, kind, label, x, y, config in specification
        ]
        return key, Graph(
            name=name,
            nodes=nodes,
            edges=[Edge(source=source, target=target) for source, target in connections],
        )

    def single(key, name, capability, **config):
        return shape(
            key,
            name,
            [
                ("start", "trigger", "Start", 0, 40, {}),
                ("work", "agent", name, 225, 40, {"capability": capability, **config}),
                ("result", "output", "Result", 450, 40, {}),
            ],
            [("start", "work"), ("work", "result")],
        )

    return dict(
        [
            single(
                "invoice", "Invoice verification", "research", research_type="invoice_discrepancy"
            ),
            single("documents", "Document research", "research"),
            single("revenue", "Revenue analysis", "analytics"),
            single("forecast", "Forecasting", "analytics", analytics_mode="forecast"),
            single(
                "suppliers", "Supplier assessment", "research", research_type="business_research"
            ),
            shape(
                "operations",
                "Operational improvement",
                [
                    ("start", "trigger", "Start", 0, 130, {}),
                    ("split", "parallel", "Review evidence in parallel", 200, 130, {}),
                    (
                        "analytics",
                        "agent",
                        "Analyze invoices",
                        425,
                        20,
                        {"capability": "analytics"},
                    ),
                    ("research", "agent", "Review documents", 425, 240, {"capability": "research"}),
                    (
                        "operation",
                        "agent",
                        "Plan and approve maintenance",
                        655,
                        130,
                        {
                            "capability": "operations",
                            "analytics_node": "analytics",
                            "research_node": "research",
                        },
                    ),
                    ("result", "output", "Reviewed result", 900, 130, {}),
                ],
                [
                    ("start", "split"),
                    ("split", "analytics"),
                    ("split", "research"),
                    ("analytics", "operation"),
                    ("research", "operation"),
                    ("operation", "result"),
                ],
            ),
        ]
    )
