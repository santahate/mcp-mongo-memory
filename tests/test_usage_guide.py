"""Execute documented helpers, rather than only checking that the guide exists."""

import ast
from copy import deepcopy
import re
from textwrap import dedent
from unittest.mock import MagicMock, call

import pytest

from mongo_memory.constants.usage_guide import user_guide


@pytest.fixture
def examples():
    functions = []
    for block in re.findall(r'```python\n(.*?)```', user_guide, re.DOTALL):
        tree = ast.parse(dedent(block))
        functions.extend(node for node in tree.body if isinstance(node, ast.FunctionDef))
    namespace = {'memory': MagicMock(), 'ask_user_for_categorization': MagicMock(return_value='task_42')}
    exec(compile(ast.Module(body=functions, type_ignores=[]), '<usage_guide>', 'exec'), namespace)  # noqa: S102
    return namespace


@pytest.mark.parametrize('helper', ['remember_interaction', 'remember_fact'])
@pytest.mark.parametrize('context', [None, {}, {'category_marker': 'task_7'}, {'task_id': 'task_7'}])
def test_remember_examples_handle_optional_context(examples, helper, context):
    original = deepcopy(context)
    if helper == 'remember_interaction':
        examples[helper]('user', {'finding': 'use outbox'}, context)
        call = examples['memory'].update_entity.call_args
        stored = call.args[1]['$set']['data']
        assert call.kwargs['upsert'] is True
    else:
        examples[helper]('delivery', 'use outbox', 'review', context)
        stored = examples['memory'].create_entities.call_args.args[0][0]['data']
    assert context == original
    if context:
        assert stored['category'] == 'task_7'
        examples['ask_user_for_categorization'].assert_not_called()
    else:
        assert stored['category'] == 'task_42'
        examples['ask_user_for_categorization'].assert_called_once_with()


def test_relationship_example_uses_relationship_tools():
    section = user_guide.split('### Relationships\n', 1)[1].split('### Delete Entity', 1)[0]
    block = re.search(r'```python\n(.*?)```', section, re.DOTALL).group(1)
    memory = MagicMock()
    rows = [{'from_entity': 'user1', 'to_entity': 'company1'}, {'from_entity': 'company2', 'to_entity': 'user1'}]
    memory.get_relationships.side_effect = [
        {'success': True, 'relationships': rows[:1], 'page_info': {'next_cursor': 'next'}},
        {'success': True, 'relationships': rows[1:], 'page_info': {'next_cursor': None}},
    ]
    namespace = {'memory': memory}
    exec(compile(dedent(block), '<usage_guide_relationships>', 'exec'), namespace)  # noqa: S102
    memory.create_relationship.assert_called_once_with('user1', 'company1', 'works_at:position=developer')
    memory.delete_relationship.assert_called_once_with('user1', 'company1', 'works_at:position=developer')
    assert memory.get_relationships.call_args_list == [
        call(entity='user1', direction='both', limit=50),
        call(entity='user1', direction='both', limit=50, cursor='next'),
    ]
    memory.find_entities.assert_not_called()
    assert namespace['user1_relations'] == rows


def test_bounded_context_preserves_subgraph_metadata(examples):
    memory = examples['memory']
    memory.get_subgraph.return_value = {'nodes': [{'name': 'a'}], 'edges': [], 'depth_reached': 0,
                                      'truncated': True, 'truncation_reasons': ['max_nodes']}
    result = examples['get_bounded_context']('a')
    memory.get_subgraph.assert_called_once_with(name='a', depth=2, direction='both', max_nodes=50, max_edges=100)
    memory.find_entities.assert_not_called()
    memory.get_entity.assert_not_called()
    assert result is memory.get_subgraph.return_value
