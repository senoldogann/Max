"""Instant runs (task 691): a run admitted to skip the model is marked
when it is claimed, so a cut-off instant run is never resumable
(``can_resume=false``) and its step is never replayed by a resume.
"""

SQL = """
    ALTER TABLE runs ADD COLUMN instant INTEGER NOT NULL DEFAULT 0
        CHECK (instant IN (0, 1));
    """
