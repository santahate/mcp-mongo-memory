"""Pagination and bounded graph context against a real MongoDB instance."""

import base64
from collections import deque
from copy import deepcopy
import json
import random

from bson import ObjectId
from pymongo.collection import Collection
import pytest


def seed(connector, names, edges):
    assert connector.create_entities([{'name': name, 'data': {'fact': name}} for name in names])['success']
    for source, target, kind in edges:
        assert connector.create_relationship(source, target, kind)['success']


def edge_keys(edges):
    return {(edge['from_entity'], edge['to_entity'], edge['type']) for edge in edges}


@pytest.mark.parametrize(('direction', 'expected'), [
    ('outgoing', {('root', 'a', 'uses'), ('root', 'root', 'uses')}),
    ('incoming', {('b', 'root', 'uses'), ('root', 'root', 'uses')}),
    ('both', {('root', 'a', 'uses'), ('b', 'root', 'uses'), ('root', 'root', 'uses')}),
])
def test_filtered_pagination(mongo_connector, direction, expected):
    seed(mongo_connector, ['root', 'a', 'b'], [
        ('root', 'a', 'uses'), ('b', 'root', 'uses'), ('root', 'root', 'uses'),
        ('root', 'b', 'other'), ('a', 'b', 'uses'),
    ])
    args = {'entity': 'root', 'direction': direction, 'relationship_type': 'uses'}
    result, cursor, rows = None, None, []
    while True:
        result = mongo_connector.get_relationships(limit=1, cursor=cursor, **args)
        assert result['success']
        assert result['total_count'] == len(expected)
        rows.extend(result['relationships'])
        cursor = result['page_info']['next_cursor']
        if not result['page_info']['has_next']:
            assert cursor is None
            break
        assert cursor
    assert edge_keys(rows) == expected
    assert len(rows) == len(expected)
    assert [r['_id'] for r in rows] == sorted(r['_id'] for r in rows)
    assert mongo_connector.get_relationships(entity='absent')['total_count'] == 0


def test_cursor_binding_deleted_anchor_and_page_size(mongo_connector):
    seed(mongo_connector, ['a', 'b'], [('a', 'b', str(i)) for i in range(5)])
    original = mongo_connector.get_relationships(limit=100)['relationships']
    first = mongo_connector.get_relationships(limit=2)
    cursor = first['page_info']['next_cursor']
    collection = mongo_connector.client[mongo_connector.AGENT_MEMORY_DB]['relationships']
    collection.delete_one({'_id': ObjectId(first['relationships'][-1]['_id'])})
    rest = mongo_connector.get_relationships(limit=100, cursor=cursor)
    assert rest['relationships'] == original[2:]
    assert rest['total_count'] == 4
    for changed in ({'entity': 'a'}, {'relationship_type': '0'}, {'query': {'from_entity': 'a'}}):
        assert mongo_connector.get_relationships(cursor=cursor, **changed)['success'] is False
    query = {'from_entity': 'a', 'type': {'$in': ['2', '3', '4']}}
    before = deepcopy(query)
    page = mongo_connector.get_relationships(query, 1)
    reordered = dict(reversed(list(query.items())))
    assert mongo_connector.get_relationships(reordered, 10, cursor=page['page_info']['next_cursor'])['success']
    assert query == before


@pytest.mark.parametrize('args', [
    {'entity': ''}, {'entity': 1}, {'direction': 'sideways'}, {'direction': 'outgoing'},
    {'relationship_type': ''}, {'relationship_type': []}, {'cursor': ''}, {'cursor': 'bad'},
    {'cursor': 1}, {'cursor': 'x' * 2049}, {'cursor': base64.b64encode(b'[]').decode()},
])
def test_relationship_filter_validation(mongo_connector, args):
    result = mongo_connector.get_relationships(**args)
    assert result['success'] is False
    assert result['relationships'] == []
    assert result['page_info']['has_next'] is False


def test_cursor_payload_validation(mongo_connector):
    seed(mongo_connector, ['a'], [('a', 'a', 'one'), ('a', 'a', 'two')])
    cursor = mongo_connector.get_relationships(limit=1)['page_info']['next_cursor']
    token = json.loads(base64.urlsafe_b64decode(cursor))
    for changes in ({'version': True}, {'version': 2}, {'after': {}}, {'after': 'bad'}, {'filter': 'wrong'}):
        invalid = base64.urlsafe_b64encode(json.dumps({**token, **changes}).encode()).decode()
        assert mongo_connector.get_relationships(cursor=invalid)['success'] is False


@pytest.mark.parametrize('direction', ['outgoing', 'incoming', 'both'])
@pytest.mark.parametrize('depth', [0, 1, 2, 5])
def test_subgraph_matches_reference_bfs(mongo_connector, direction, depth):
    rng = random.Random(42)  # noqa: S311 -- deterministic graph fixture, not cryptography
    names = [f'n{i}' for i in range(8)]
    edges = [(a, b, rng.choice(['uses', 'constrains'])) for a in names for b in names if rng.random() < 0.23]
    seed(mongo_connector, names, edges)
    for types in (None, ['uses'], []):
        allowed = [edge for edge in edges if types is None or edge[2] in types]
        distances, queue = {'n0': 0}, deque(['n0'])
        while queue:
            current = queue.popleft()
            if distances[current] == depth:
                continue
            for source, target, _ in allowed:
                next_names = []
                if direction != 'incoming' and source == current:
                    next_names.append(target)
                if direction != 'outgoing' and target == current:
                    next_names.append(source)
                for name in next_names:
                    if name not in distances:
                        distances[name] = distances[current] + 1
                        queue.append(name)
        result = mongo_connector.get_subgraph('n0', depth=depth, direction=direction, relationship_types=types)
        assert result['success']
        assert not result['truncated']
        assert {node['name'] for node in result['nodes']} == set(distances)
        assert result['depth_reached'] == max(distances.values())
        expected = {edge for edge in allowed if edge[0] in distances and edge[1] in distances} if depth else set()
        assert edge_keys(result['edges']) == expected
        assert result['missing_entities'] == []


def test_subgraph_boundary_edges_and_exact_limits(mongo_connector):
    edges = [('a', 'b', 'uses'), ('b', 'a', 'uses'), ('root', 'root', 'uses'),
             ('root', 'a', 'uses'), ('root', 'b', 'uses')]
    seed(mongo_connector, ['root', 'a', 'b'], edges)
    result = mongo_connector.get_subgraph('root', depth=1, max_nodes=3, max_edges=5)
    assert not result['truncated']
    assert edge_keys(result['edges']) == set(edges)
    assert result['depth_reached'] == 1
    # Even if older cross edges sort first, keep paths to every selected node.
    result = mongo_connector.get_subgraph('root', depth=1, max_nodes=3, max_edges=2)
    assert result['truncated']
    assert result['truncation_reasons'] == ['max_edges']
    assert edge_keys(result['edges']) == {('root', 'a', 'uses'), ('root', 'b', 'uses')}


def test_node_budget_preserves_induced_root_self_loop(mongo_connector):
    seed(mongo_connector, ['root', 'a', 'b'], [
        ('a', 'root', 'feeds'), ('root', 'a', 'uses'), ('root', 'b', 'uses'), ('root', 'root', 'self'),
    ])
    result = mongo_connector.get_subgraph('root', max_nodes=2)
    assert {node['name'] for node in result['nodes']} == {'root', 'a'}
    assert result['truncation_reasons'] == ['max_nodes']
    assert edge_keys(result['edges']) == {('a', 'root', 'feeds'), ('root', 'a', 'uses'), ('root', 'root', 'self')}


@pytest.mark.parametrize(('max_nodes', 'max_edges', 'expected_nodes', 'reasons'), [
    (3, 2, 3, []), (2, 2, 2, ['max_nodes']), (3, 1, 2, ['max_edges']), (1, 2, 1, ['max_nodes']),
])
def test_subgraph_bounds(mongo_connector, max_nodes, max_edges, expected_nodes, reasons):
    seed(mongo_connector, ['root', 'a', 'b'], [('root', 'a', 'uses'), ('a', 'b', 'uses')])
    result = mongo_connector.get_subgraph('root', depth=2, max_nodes=max_nodes, max_edges=max_edges)
    assert len(result['nodes']) == expected_nodes
    assert len(result['edges']) <= max_edges
    assert result['truncated'] == bool(reasons)
    assert result['truncation_reasons'] == reasons


def test_subgraph_dangling_and_missing_root(mongo_connector):
    seed(mongo_connector, ['root', 'ghost', 'a'], [('root', 'ghost', 'uses'), ('root', 'a', 'uses')])
    assert mongo_connector.delete_entity('ghost')['success']
    result = mongo_connector.get_subgraph('root')
    assert result['truncated']
    assert result['missing_entities'] == ['ghost']
    assert result['truncation_reasons'] == ['missing_entities']
    assert {n['name'] for n in result['nodes']} == {'root', 'a'}
    assert edge_keys(result['edges']) == {('root', 'a', 'uses')}
    assert mongo_connector.get_relationships(entity='ghost')['total_count'] == 1
    assert mongo_connector.get_subgraph('ghost')['error'] == 'Entity not found'


@pytest.mark.parametrize('args', [
    {'depth': -1}, {'depth': 6}, {'depth': True}, {'max_nodes': 0}, {'max_nodes': 201},
    {'max_nodes': '5'}, {'max_edges': 0}, {'max_edges': 1001}, {'max_edges': True},
    {'direction': 'up'}, {'relationship_types': 'uses'}, {'relationship_types': [1]},
    {'relationship_types': ['']}, {'name': ''}, {'name': None},
])
def test_subgraph_validation(mongo_connector, args):
    result = mongo_connector.get_subgraph(**{'name': 'root', **args})
    assert result['success'] is False
    assert result['nodes'] == result['edges'] == []


def test_subgraph_reads_are_batched_and_bounded(mongo_connector, monkeypatch):
    names = ['root', *(f'n{i}' for i in range(80))]
    seed(mongo_connector, names, [('root', name, 'uses') for name in names[1:]])
    original, calls = Collection.find, []

    def find(self, *args, **kwargs):
        cursor = original(self, *args, **kwargs)
        calls.append((self.name, cursor))
        return cursor

    monkeypatch.setattr(Collection, 'find', find)
    result = mongo_connector.get_subgraph('root', depth=5, max_nodes=4)
    assert len(result['nodes']) == 4
    assert result['truncation_reasons'] == ['max_nodes']
    assert len(calls) <= 5  # root, edge batch, name-only batch, selected payloads, induced edges
    assert all(cursor._limit != 0 for _, cursor in calls)  # noqa: SLF001 -- inspect real driver limits
    payload_reads = [cursor for name, cursor in calls if name == 'entities' and not cursor._projection]  # noqa: SLF001
    assert len(payload_reads) == 2
    assert sorted(abs(cursor._limit) for cursor in payload_reads) == [1, 3]  # noqa: SLF001
