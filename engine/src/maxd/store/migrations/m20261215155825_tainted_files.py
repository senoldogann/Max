"""Files a tainted conversation wrote (task 322).

Workspace files a tainted conversation wrote, by device and inode (the
path is kept for the owner to read). A conversation that reads such a
file is tainted in turn. A whole-file write by an untainted conversation
gives the file a new inode with no row, which clears it. Lookups go by
inode alone: a volume's device number can change across restarts, and a
false match only taints more.

``file_read`` is untrusted in ``TOOL_TRUST`` (task 322), so a conversation
whose stored tool calls already name it starts tainted, like the sources
the task 319 backfill covered; that migration has shipped and cannot gain
the name, so this one carries it.
"""

SQL = """
    CREATE TABLE tainted_files (
        device INTEGER NOT NULL,
        inode INTEGER NOT NULL,
        path TEXT NOT NULL,
        marked_at TEXT NOT NULL,
        PRIMARY KEY (device, inode)
    ) WITHOUT ROWID;
    CREATE INDEX tainted_files_inode ON tainted_files(inode);
    UPDATE conversations SET tainted = 1 WHERE id IN (
        SELECT r.conversation_id FROM runs r JOIN run_events e ON e.run_id = r.id
        WHERE e.type = 'tool_call'
            AND CASE WHEN json_valid(e.data) THEN json_extract(e.data, '$.name') END
                = 'file_read'
    );
    """
