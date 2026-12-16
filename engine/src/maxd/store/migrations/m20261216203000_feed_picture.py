"""Feed picture (task 909): the stored media id of a feed item's picture."""

SQL = """
ALTER TABLE runs ADD COLUMN feed_picture_id TEXT;
"""
