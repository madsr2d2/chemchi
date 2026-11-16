"""Labelled graphs, the isomorphism that compares two, and symmetry classes.

A Bond-change set's planned reaction and the reaction two jobs' geometries
show are both condensed graphs of reaction (CGR): the nodes are atoms labelled
by their element, and the edges are bonds labelled kept, formed or broken.
Two graphs are the same when an isomorphism carries one onto the other,
labels and all, so every symmetry-equivalent atom counts as the same atom.
Bond orders, charges and stereochemistry are not in the graph.

What this module holds is the part RDKit does not give with the same
contract (ADR 0058): the colour refinement over element and labelled edges
(`colours`, `joint_colours`), the enumeration of every isomorphism in a fixed
order under a limit (`mappings`, `mapping`), the fixed-node automorphism
test and the exact orbits built on it (`automorphism`, `orbits`), and the
same-order comparison (`identity_isomorphism`). The nodes are plain
labels, so a label is any string and an edge label any string, which a
molecule of atoms and bond types cannot hold. The benchmark's own `cgr.py`,
which must not import the package it measures, keeps its own copy.
"""
from __future__ import annotations

KEPT = "kept"
FORMED = "formed"
BROKEN = "broken"


class Graph:
    """A labelled graph: `labels[i]` is node i's element, `edges[i][j]` the
    label of the bond between i and j. A missing edge is no bond."""

    __slots__ = ("labels", "edges")

    def __init__(self, labels: list, edges: dict):
        self.labels = list(labels)
        self.edges = edges

    def __len__(self) -> int:
        return len(self.labels)

    def state(self, i: int, j: int) -> str | None:
        """The bond's label, or None for no bond: a bond graph's bonds are
        labelled "", so "" cannot also mean no bond."""
        return self.edges.get(i, {}).get(j)


def graph(labels: list, bonds: list | set) -> Graph:
    """`bonds` as `(i, j, label)` triples over `labels`'s node order. A
    repeated pair keeps its last label; a self-pair is ignored."""
    edges: dict[int, dict] = {i: {} for i in range(len(labels))}
    for i, j, label in bonds:
        if i == j:
            continue
        edges[i][j] = label
        edges[j][i] = label
    return Graph(labels, edges)


def cgr(labels: list, before: list | set, after: list | set) -> Graph:
    """The condensed graph of reaction from two bond sets over one atom
    order: kept is `before ∩ after`, formed is `after - before`, broken is
    `before - after`."""
    old = {tuple(sorted(pair)) for pair in before}
    new = {tuple(sorted(pair)) for pair in after}
    return graph(labels,
                 [(i, j, KEPT) for i, j in old & new]
                 + [(i, j, FORMED) for i, j in new - old]
                 + [(i, j, BROKEN) for i, j in old - new])


def product(labels: list, bonds: list | set) -> Graph:
    """The product alone: the same graph with every edge unlabelled, so it
    compares with another product by its atoms and bonds alone."""
    return graph(labels, [(i, j, "") for i, j in
                          {tuple(sorted(pair)) for pair in bonds}])


def _refine(one: Graph, other: Graph) -> tuple[list, list]:
    """Colour the nodes of two graphs so that isomorphic nodes get equal
    colours: a node's colour becomes its element and the multiset of (bond
    label, neighbour colour) around it, until the partition stops splitting.
    Both graphs are refined together, so equal colours mean equal structure
    so far."""
    left: list = [str(label) for label in one.labels]
    right: list = [str(label) for label in other.labels]
    while True:
        signatures = []
        for item in (one, other):
            colours = left if item is one else right
            signatures.append([
                (colours[i], tuple(sorted((label, colours[j])
                                          for j, label in item.edges.get(i, {}).items())))
                for i in range(len(item))])
        classes = {signature: colour
                   for colour, signature in enumerate(sorted(set(signatures[0] + signatures[1])))}
        refined_left = [classes[signature] for signature in signatures[0]]
        refined_right = [classes[signature] for signature in signatures[1]]
        if refined_left == left and refined_right == right:
            return left, right
        left, right = refined_left, refined_right


def identity_isomorphism(one: Graph, other: Graph) -> bool:
    """Whether `other` is `one` with its nodes in the same order: the same
    labels and the same bonds, atom for atom. A graph with a symmetry has
    many isomorphisms; this one is the correspondence that keeps a pose in
    the document's own atom order."""
    return (len(one) == len(other) and list(one.labels) == list(other.labels)
            and all(one.state(i, j) == other.state(i, j)
                    for i in range(len(one)) for j in range(i + 1, len(one))))


def mappings(one: Graph, other: Graph, limit: int = 50000):
    """Every label-preserving bijection from `one`'s nodes onto `other`'s,
    each a list `{one_index: other_index}`, and at most `limit` of them.

    Symmetry-equivalent matches are all yielded, so a caller that must choose
    among them sees every choice. A graph pair with more than `limit`
    isomorphisms stops there; the caller's choice is then one of the first
    `limit`, which is every choice a molecule of a few dozen atoms has."""
    if len(one) != len(other) or sorted(one.labels) != sorted(other.labels):
        return
    left, right = _refine(one, other)
    if sorted(left) != sorted(right):
        return
    n = len(one)
    candidates: dict = {}
    for j, colour in enumerate(right):
        candidates.setdefault(colour, []).append(j)
    found = [-1] * n
    taken = [False] * n
    order = sorted(range(n), key=lambda i: (len(candidates.get(left[i], [])),
                                            -len(one.edges.get(i, {})), i))
    yielded = 0

    def place(position: int):
        nonlocal yielded
        if yielded >= limit:
            return
        if position == n:
            yielded += 1
            yield list(found)
            return
        i = order[position]
        for j in candidates.get(left[i], []):
            if taken[j]:
                continue
            if any(found[k] >= 0 and one.state(i, k) != other.state(j, found[k])
                   for k in range(n)):
                continue
            found[i] = j
            taken[j] = True
            yield from place(position + 1)
            taken[j] = False
            found[i] = -1

    yield from place(0)


def mapping(one: Graph, other: Graph) -> list | None:
    """A label-preserving bijection from `one`'s nodes onto `other`'s, or
    None when no isomorphism exists. Every symmetry-equivalent match is
    accepted, so the answer is one of them, not the only one."""
    return next(mappings(one, other, limit=1), None)


def automorphism(one: Graph, first: int, second: int, fixed: tuple = ()) -> bool:  # noqa: C901
    """Whether an automorphism of `one` carries `first` onto `second` and
    fixes every node in `fixed`.

    Two nodes an automorphism swaps are interchangeable: a search that has
    already tried one of them need not try the other. A caller whose placed
    nodes must stay put passes them as `fixed`."""
    if one.labels[first] != one.labels[second]:
        return False
    if first == second:
        return True
    if first in fixed or second in fixed:
        return False
    n = len(one)
    left, right = _refine(one, one)
    if left[first] != right[second]:
        return False
    found = [-1] * n
    taken = [False] * n
    found[first] = second
    taken[second] = True
    for node in fixed:
        if node in (first, second) or taken[node]:
            continue
        found[node] = node
        taken[node] = True
    if any(one.state(first, node) != one.state(second, node) for node in fixed):
        return False

    def place(nodes: list, position: int) -> bool:
        if position == len(nodes):
            return True
        i = nodes[position]
        for j in range(n):
            if taken[j] or left[i] != right[j]:
                continue
            if any(found[k] >= 0 and one.state(i, k) != one.state(j, found[k])
                   for k in range(n)):
                continue
            found[i] = j
            taken[j] = True
            if place(nodes, position + 1):
                return True
            taken[j] = False
            found[i] = -1
        return False

    nodes = [i for i in range(n) if i != first and i not in fixed]
    nodes.sort(key=lambda i: (-len(one.edges.get(i, {})), i))
    return place(nodes, 0)


def _same_orbit(one: Graph, first: int, second: int) -> bool:
    """Whether an automorphism of `one` carries `first` onto `second`."""
    return automorphism(one, first, second)


def colours(labels: list, bonds: list | set) -> list:
    """Each node's colour from the graph's own refinement: its element, then
    the multiset of its neighbours' colours, until the partition stops
    splitting. Two nodes with equal colours are structurally alike as far as
    the refinement sees; the colours of two isomorphic graphs are the same,
    so a caller may compare them."""
    one = graph(labels, bonds)
    refined: list = [str(label) for label in one.labels]
    while True:
        signatures = [
            (refined[i], tuple(sorted((label, refined[j])
                                      for j, label in one.edges.get(i, {}).items())))
            for i in range(len(one))]
        classes = {signature: colour
                   for colour, signature in enumerate(sorted(set(signatures)))}
        next_refined = [classes[signature] for signature in signatures]
        if next_refined == refined:
            return refined
        refined = next_refined


def joint_colours(one: Graph, other: Graph) -> tuple:
    """The two graphs' colours from one refinement: `(one's, other's)`, so a
    colour in the first list equals a colour in the second exactly when the
    two nodes are alike as far as the refinement of both graphs sees."""
    return _refine(one, other)


def orbits(one: Graph) -> list:
    """Each node's symmetry class within `one`: the automorphism orbit it
    belongs to, named by its smallest node. Two nodes share a class exactly
    when an automorphism swaps them."""
    parent = list(range(len(one)))

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for i in range(len(one)):
        for j in range(i + 1, len(one)):
            if parent[i] != parent[j] and _same_orbit(one, i, j):
                root, other = find(i), find(j)
                parent[max(root, other)] = min(root, other)
    return [find(i) for i in range(len(one))]
