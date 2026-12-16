"""Task 246: per-site Web rules, one row per exact scheme and host."""

SQL = """
CREATE TABLE permission_site_rules (
    category TEXT NOT NULL CHECK (category = 'web_browsing'),
    scheme TEXT NOT NULL CHECK (scheme IN ('http', 'https')),
    host TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (category, scheme, host)
);
"""
