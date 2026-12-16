"""Message source (task 691): where a send came from, as the app
declared it. Null on older rows and on a send claiming nothing,
which instant admission reads as not admitted.
"""

SQL = """
    ALTER TABLE messages ADD COLUMN source TEXT CHECK (
        source IS NULL
        OR source IN ('composer', 'dictation', 'voice', 'intent', 'share')
    );
    """
