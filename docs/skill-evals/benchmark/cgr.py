"""Condensed graphs of reaction, and the isomorphism that decides a hit.

The graph's nodes are atoms labelled by their element; its edges are the
bonds, labelled kept, formed or broken. Two graphs are the same when an
isomorphism carries one onto the other, labels and all: every symmetry-
equivalent atom is therefore the same, and a TS that moves the other of two
equivalent hydrogens is not a miss. Bond orders, charges and stereochemistry
are not in the graph.

Standard library only, so the scorer's comparison runs anywhere the runner
does.
"""
from __future__ import annotations

KEPT = "kept"
FORMED = "formed"
BROKEN = "broken"


class Graph:
    """A labelled graph: `labels[i]` is node i's element, `edges[i][j]` the
    label of the bond between i and j. A missing edge is no bond."""

    __slots__ = ("labels", "edges")

    def __init__(self, labels, edges):
        self.labels = list(labels)
        self.edges = edges

    def __len__(self):
        return len(self.labels)

    def state(self, i, j) -> str | None:
        """The bond's label, or None for no bond: a product graph's bonds are
        labelled "", so "" cannot also mean no bond."""
        return self.edges.get(i, {}).get(j)


def _graph(labels, bonds) -> Graph:
    """`bonds` as (i, j, label) triples over `labels`' node order."""
    edges = {i: {} for i in range(len(labels))}
    for i, j, label in bonds:
        if i == j:
            continue
        edges[i][j] = label
        edges[j][i] = label
    return Graph(labels, edges)


def cgr(labels, rc_bonds, pc_bonds) -> Graph:
    """The condensed graph of reaction from a reactant complex's bonds and a
    product complex's bonds over the same atoms: kept is RC ∩ PC, formed is
    PC − RC, broken is RC − PC."""
    rc = {tuple(sorted(pair)) for pair in rc_bonds}
    pc = {tuple(sorted(pair)) for pair in pc_bonds}
    bonds = ([(i, j, KEPT) for i, j in rc & pc]
             + [(i, j, FORMED) for i, j in pc - rc]
             + [(i, j, BROKEN) for i, j in rc - pc])
    return _graph(labels, bonds)


def product(labels, bonds) -> Graph:
    """The product alone: the same graph with every edge unlabelled."""
    return _graph(labels, [(i, j, "") for i, j in {tuple(sorted(pair)) for pair in bonds}])


def reference(entry) -> Graph:
    """The entry's reference reaction as a graph over the set's map numbers."""
    order = [atom["map"] for atom in sorted(entry["atoms"], key=lambda atom: atom["map"])]
    index = {number: position for position, number in enumerate(order)}
    labels = [atom["element"] for atom in sorted(entry["atoms"],
                                                 key=lambda atom: atom["map"])]
    bonds = [(index[bond["atoms"][0]], index[bond["atoms"][1]], bond["state"])
             for bond in entry["bonds"]]
    return _graph(labels, bonds)


def reference_product(entry) -> Graph:
    """The entry's reference product graph alone, every bond unlabelled."""
    order = [atom["map"] for atom in sorted(entry["atoms"], key=lambda atom: atom["map"])]
    index = {number: position for position, number in enumerate(order)}
    labels = [atom["element"] for atom in sorted(entry["atoms"],
                                                 key=lambda atom: atom["map"])]
    bonds = [(index[bond["atoms"][0]], index[bond["atoms"][1]])
             for bond in entry["bonds"] if bond["state"] != BROKEN]
    return _graph(labels, [(i, j, "") for i, j in bonds])


def _refine(graph: Graph) -> list:
    """Colour refinement: a node's colour becomes its element and the
    multiset of (bond label, neighbour colour) around it, until the partition
    stops splitting. Two isomorphic graphs get the same colours."""
    colours = [str(label) for label in graph.labels]
    while True:
        signatures = []
        for i in range(len(graph)):
            around = tuple(sorted((label, colours[j])
                                  for j, label in graph.edges.get(i, {}).items()))
            signatures.append((colours[i], around))
        classes = {signature: colour
                   for colour, signature in enumerate(sorted(set(signatures)))}
        refined = [classes[signature] for signature in signatures]
        if refined == colours:
            return refined
        colours = refined


def isomorphic(one: Graph, other: Graph) -> bool:
    """Whether a label-preserving isomorphism carries `one` onto `other`."""
    if len(one) != len(other):
        return False
    if sorted(one.labels) != sorted(other.labels):
        return False
    left, right = _refine(one), _refine(other)
    if sorted(left) != sorted(right):
        return False
    return _match(one, other, left, right) is not None


def mapping(one: Graph, other: Graph):
    """A label-preserving bijection from `one`'s nodes onto `other`'s, or
    None: `{one_index: other_index}`. Every symmetry-equivalent match is
    accepted; the first the search finds is returned."""
    if len(one) != len(other) or sorted(one.labels) != sorted(other.labels):
        return None
    left, right = _refine(one), _refine(other)
    if sorted(left) != sorted(right):
        return None
    return _match(one, other, left, right)


def same_orbit(graph: Graph, first: int, second: int) -> bool:
    """Whether an automorphism of `graph` carries one node onto the other:
    the two are symmetry-equivalent."""
    if graph.labels[first] != graph.labels[second]:
        return False
    if first == second:
        return True
    n = len(graph)
    left, right = _refine(graph), _refine(graph)
    if left[first] != right[second]:
        return False
    mapping = [-1] * n
    taken = [False] * n
    mapping[first] = second
    taken[second] = True

    def place(nodes, position: int) -> bool:
        if position == len(nodes):
            return True
        i = nodes[position]
        for j in range(n):
            if taken[j] or left[i] != right[j]:
                continue
            if any(mapping[k] >= 0 and graph.state(i, k) != graph.state(j, mapping[k])
                   for k in range(n)):
                continue
            mapping[i] = j
            taken[j] = True
            if place(nodes, position + 1):
                return True
            taken[j] = False
            mapping[i] = -1
        return False

    nodes = [i for i in range(n) if i != first]
    nodes.sort(key=lambda i: (-len(graph.edges.get(i, {})), i))
    return place(nodes, 0)


def orbits(graph: Graph) -> list:
    """Each node's symmetry class: the automorphism orbit it belongs to."""
    parent = list(range(len(graph)))

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for i in range(len(graph)):
        for j in range(i + 1, len(graph)):
            if graph.labels[i] == graph.labels[j] and find(i) != find(j):
                if same_orbit(graph, i, j):
                    root, other = find(i), find(j)
                    parent[other] = root
    return [find(i) for i in range(len(graph))]


def _match(one: Graph, other: Graph, left: list, right: list):
    n = len(one)
    candidates = {}
    for j, colour in enumerate(right):
        candidates.setdefault(colour, []).append(j)
    found = [-1] * n
    taken = [False] * n
    # Most constrained first: a colour class with few members, then the
    # node with the most bonds. The order only decides how fast the search
    # finds the answer, never which answers count.
    order = sorted(range(n), key=lambda i: (len(candidates.get(left[i], [])),
                                            -len(one.edges.get(i, {})), i))

    def place(position: int) -> bool:
        if position == n:
            return True
        i = order[position]
        for j in candidates.get(left[i], []):
            if taken[j]:
                continue
            if any(found[k] >= 0 and one.state(i, k) != other.state(j, found[k])
                   for k in range(n)):
                continue
            found[i] = j
            taken[j] = True
            if place(position + 1):
                return True
            taken[j] = False
            found[i] = -1
        return False

    return list(found) if place(0) else None


def changes(labels, rc_bonds, pc_bonds) -> dict:
    """The tree's bond changes as element pairs, for a TS that is not a hit."""
    rc = {tuple(sorted(pair)) for pair in rc_bonds}
    pc = {tuple(sorted(pair)) for pair in pc_bonds}

    def pairs(items):
        return sorted((labels[i], labels[j]) for i, j in items)

    return {"formed": pairs(pc - rc), "broken": pairs(rc - pc)}
