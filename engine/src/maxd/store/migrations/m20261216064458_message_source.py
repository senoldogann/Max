"""Message source (task 691): where a send came from, as the app
declared it. Null on older rows and on a send claiming nothing,
which instant admission reads as not admitted.

Its id sorts after ``m20261215191022_reply_item_source``, which rebuilds the
``messages`` table without this column (task 698).
"""

SQL = """
    ALTER TABLE messages ADD COLUMN source TEXT CHECK (
        source IS NULL
        OR source IN ('composer', 'dictation', 'voice', 'intent', 'share')
    );
    """
