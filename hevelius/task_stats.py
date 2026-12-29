"""Observation counts shared by the task stats command and REST endpoint."""

from hevelius import db


def task_statistics(conn):
    """Count observation tasks once overall and once per linked project.

    Tasks have one required telescope. Use grouping sets for both telescope
    and overall counts, before joining the many-to-many project membership.
    The two branches share a single PostgreSQL snapshot.
    """
    rows = db.run_query(conn, """
        SELECT CASE WHEN GROUPING(s.scope_id) = 1 THEN 'overall' ELSE 'telescope' END AS kind,
               s.scope_id AS id, s.name, COUNT(t.task_id) AS total,
               COUNT(*) FILTER (WHERE t.state = 1) AS new,
               COUNT(*) FILTER (WHERE t.state = 6) AS completed
        FROM telescopes s
        LEFT JOIN tasks t ON t.scope_id = s.scope_id AND t.state >= 1
        GROUP BY GROUPING SETS ((), (s.scope_id, s.name))
        UNION ALL
        SELECT 'project', p.project_id, p.name, COUNT(t.task_id),
               COUNT(*) FILTER (WHERE t.state = 1),
               COUNT(*) FILTER (WHERE t.state = 6)
        FROM projects p
        LEFT JOIN task_projects tp ON tp.project_id = p.project_id
        LEFT JOIN tasks t ON t.task_id = tp.task_id AND t.state >= 1
        GROUP BY p.project_id, p.name
        ORDER BY kind, id
    """)
    result = {"telescopes": [], "projects": []}
    for kind, row_id, name, total, new, completed in rows:
        counts = {"total": total, "new": new, "in_progress": total - new - completed, "completed": completed}
        if kind == "overall":
            result["overall"] = counts
        elif kind == "telescope":
            result["telescopes"].append({"scope_id": row_id, "name": name, "counts": counts})
        else:
            result["projects"].append({"project_id": row_id, "name": name, "counts": counts})
    return result
