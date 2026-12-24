import pytest

from shared.workflows.builder import Edge, Graph, Node, problems, reachable, templates


def test_reviewed_templates_validate():
    assert len(templates()) == 6
    assert all(not problems(graph) for graph in templates().values())


@pytest.mark.parametrize("problem", ["duplicates", "cycle", "branch", "missing", "operations"])
def test_unsafe_or_incomplete_graphs_cannot_execute(problem):
    graph = templates()["operations"]
    if problem == "duplicates":
        graph.nodes.append(graph.nodes[0])
    elif problem == "cycle":
        graph.edges.append(Edge(source="result", target="split"))
    elif problem == "branch":
        graph.edges[0].branch = "yes"
    elif problem == "missing":
        graph.nodes[1] = Node(id="split", kind="delay", label="Missing delay")
    else:
        graph.nodes[-2].research_node = "analytics"
    assert problems(graph)


def test_conditional_join_skips_unselected_branch():
    yes = Edge(source="check", target="a", branch="yes").model_dump()
    no = Edge(source="check", target="b", branch="no").model_dump()
    results = {"check": {"state": "completed", "branch": "yes"}}
    assert reachable([yes], results)
    assert not reachable([no], results)
    assert Graph(name="Work", nodes=[], edges=[])
