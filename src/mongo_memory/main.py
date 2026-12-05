"""MCP tools for MongoDB memory operations using the official Python SDK v2."""

from typing import Any

from mcp.server import MCPServer

from mongo_memory.constants import instructions, user_guide

from . import __version__
from .mongo_connector import MongoConnector
from .response_utils import to_json_safe

mcp = MCPServer(
    name='mongo-memory',
    version=__version__,
    instructions=instructions,
)
db = MongoConnector()

@mcp.tool()
def create_entities(entities: list[dict]) -> dict[str, Any]:
    """Create entities in memory.

    💡 HINT: If this is your first memory operation in this session,
    consider calling get_usage_guide() first for best practices.

    Args:
        entities (list[dict]): List of entities to create. Each entity must have
            a unique name field.

    Returns:
        Mapping: Operation result containing either success details or error information.
    """
    return db.create_entities(entities)

@mcp.tool()
def get_entity(name: str) -> dict[str, Any]:
    """Get a single entity by its name.

    💡 HINT: If this is your first memory operation in this session,
    consider calling get_usage_guide() first for best practices.

    Args:
        name (str): Unique name of the entity to retrieve.

    Returns:
        dict: Entity dictionary if found, or error information if not found or configuration issue.
    """
    return to_json_safe(db.get_entity(name))

@mcp.tool()
def get_memory_structure() -> dict[str, Any]:
    """Read optional memory-structure conventions, not a graph inventory.

    An absent structure document returns {} even when entities or relationships exist.

    💡 HINT: If this is your first memory operation in this session,
    consider calling get_usage_guide() first for best practices.

    Returns:
        dict: Dictionary containing the current memory structure.
    """
    return to_json_safe(db.get_memory_structure())

@mcp.tool()
def update_entity(name: str, update: dict, upsert: bool = False) -> dict[str, Any]:
    """Update a single entity by its name.

    💡 HINT: If this is your first memory operation in this session,
    consider calling get_usage_guide() first for best practices.

    Args:
        name (str): Unique name of the entity to update.
        update (dict): MongoDB update dictionary.
        upsert (bool): If True, create entity if it doesn't exist.

    Returns:
        Mapping: Operation result containing either success details or error information.
    """
    return db.update_entity(name, update, upsert)

@mcp.tool()
def delete_entity(name: str) -> dict[str, Any]:
    """Delete a single entity by its name, without deleting its relationships.

    Remove incident relationships first while both endpoints still exist.
    Otherwise dangling edges remain and delete_relationship rejects the missing endpoint.

    💡 HINT: If this is your first memory operation in this session,
    consider calling get_usage_guide() first for best practices.

    Args:
        name (str): Unique name of the entity to delete.

    Returns:
        Mapping: Operation result containing either success details or error information.
    """
    return db.delete_entity(name)

@mcp.tool()
def find_entities(query: dict, limit: int = 10) -> dict[str, Any]:
    """Find entities matching the query criteria.

    💡 HINT: If this is your first memory operation in this session,
    consider calling get_usage_guide() first for best practices.

    Args:
        query (dict): MongoDB query dictionary. Must be a non-empty dictionary.
        limit (int, optional): Positive maximum number of entities to return. Defaults to 10.

    Returns:
        dict: Dictionary with entities list or error information.
    """
    return to_json_safe(db.find_entities(query, limit))

@mcp.tool()
def get_usage_guide() -> str:
    """🚨 RECOMMENDED FIRST STEP: Get a quick start guide with examples for using this MCP service.

    This guide MUST be retrieved by the agent in the following cases:
    1. When memory-related operations are requested but no memory context exists
    2. When starting a new conversation about memory management
    3. When uncertain about memory organization principles
    4. Before making decisions about data categorization
    5. When memory usage patterns need to be verified

    The agent should NOT retrieve this guide if:
    1. Memory context is already provided and clear
    2. The current operation follows an established pattern
    3. The guide was already retrieved in the current conversation

    Returns:
        str: Markdown formatted usage guide with examples
    """
    return user_guide

@mcp.tool()
def create_relationship(
    from_entity: str,
    to_entity: str,
    relationship_type: str,  # Format: "type:key1=value1,key2=value2" e.g. "works_at:position=developer,department=RnD"
) -> dict[str, Any]:
    """Create a relationship between two entities.

    💡 HINT: If this is your first memory operation in this session,
    consider calling get_usage_guide() first for best practices.

    Args:
        from_entity (str): Name of the source entity
        to_entity (str): Name of the target entity
        relationship_type (str): Type and properties of relationship in format "type:key1=value1,key2=value2".
            Example: "works_at:position=developer,department=RnD"
            Simple type without properties: "knows" or "knows:"

    Returns:
        Mapping: Operation result containing either success details or error information.
            If relationship_type format is invalid, returns error dictionary with details.
    """
    return db.create_relationship(from_entity, to_entity, relationship_type)

@mcp.tool()
def get_relationships(
    limit: int = 10,
    entity: str | None = None,
    direction: str = 'both',
    relationship_type: str | None = None,
    cursor: str | None = None,
) -> dict[str, Any]:
    """Find direct relationships, optionally around one entity, with real pagination.

    entity: exact endpoint name; None lists the whole graph. direction is outgoing,
    incoming or both (default); a non-default direction requires entity.
    relationship_type filters the stored type, without :key=value properties.
    limit is 1..100, default 10. Results are ordered by immutable _id ascending.
    Pass page_info.next_cursor with the SAME filters to get the next page, not by
    reducing limit. Page size may change. total_count counts all matching edges,
    not only those after the cursor. has_next=false exhausts this filtered listing.
    Concurrent writes are not a snapshot. Missing entities may still have dangling
    relationships, so this read does not require the endpoint to exist.
    """
    return to_json_safe(db.get_relationships(limit=limit, entity=entity, direction=direction,
                                            relationship_type=relationship_type, cursor=cursor))

@mcp.tool()
def get_subgraph(  # noqa: PLR0913 -- public MCP contract
    name: str,
    depth: int = 2,
    direction: str = 'both',
    relationship_types: list[str] | None = None,
    max_nodes: int = 50,
    max_edges: int = 100,
) -> dict[str, Any]:
    """Get bounded related context: real nodes and edges around one exact entity name.

    BFS follows direction (outgoing/incoming/both) at EACH hop; returned edges keep
    their stored direction. Reserves discovery paths, then includes matching
    cross/back edges between selected nodes while budget allows, not just a BFS tree.
    Only explicit relationship documents are traversed, not references in data.
    relationship_types filters stored types; None means
    all, [] means none. depth is 0..5 (default 2); zero returns only the root.
    max_nodes is 1..200 including root (default 50); max_edges is 1..1000 (default 100).
    Each level reads at most max_edges+1 candidate edges and stops on overflow;
    budgets are not a promise to select the most relevant neighbors.
    Returns nodes, edges, depth_reached (farthest included hop), requested_depth,
    truncated, truncation_reasons and missing_entities. Missing root is an error.
    Dangling edges do not fabricate nodes: missing endpoints are reported and make
    the result incomplete. truncated=false means complete WITHIN the requested
    depth/types/direction, NOT the whole graph. Concurrent writes are not a snapshot.
    For all direct edges or explicit page continuation, use get_relationships.
    """
    return to_json_safe(db.get_subgraph(name, depth, direction, relationship_types, max_nodes, max_edges))

@mcp.tool()
def delete_relationship(from_entity: str, to_entity: str, relationship_type: str) -> dict[str, Any]:
    """Delete a relationship between two entities.

    💡 HINT: If this is your first memory operation in this session,
    consider calling get_usage_guide() first for best practices.

    Args:
        from_entity (str): Name of the source entity
        to_entity (str): Name of the target entity
        relationship_type (str): Type of relationship to delete

    Returns:
        Mapping[str, object]: Operation result containing either success details or error information
    """
    return db.delete_relationship(from_entity, to_entity, relationship_type)

def main():
    """Run the MCP server."""
    try:
        mcp.run()
    finally:
        if db.client is not None:
            db.client.close()

if __name__ == '__main__':
    main()
