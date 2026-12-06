CREATE TABLE saved_statistics (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
    definition TEXT NOT NULL CHECK(length(definition) <= 4096)
);
CREATE INDEX statistics_account ON saved_statistics(account_id);
