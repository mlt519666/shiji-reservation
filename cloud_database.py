"""SQLite-compatible rows and transactions for a remote libSQL primary."""

import os
import sqlite3
from pathlib import Path


class Row:
    def __init__(self, description, values):
        self.names = [column[0] for column in description]
        self.values = tuple(values)

    def keys(self):
        return self.names

    def __getitem__(self, key):
        return self.values[self.names.index(key)] if isinstance(key, str) else self.values[key]

    def __iter__(self):
        return iter(self.values)

    def __len__(self):
        return len(self.values)


class Cursor:
    def __init__(self, raw):
        self.raw = raw
        self.description = raw.description
        self.rowcount = raw.rowcount
        self.lastrowid = raw.lastrowid

    def fetchone(self):
        values = self.raw.fetchone()
        return None if values is None else Row(self.description, values)

    def fetchall(self):
        return [Row(self.description, values) for values in self.raw.fetchall() or []]

    def __iter__(self):
        return iter(self.fetchall())


class Connection:
    def __init__(self, raw=None):
        import libsql
        self.raw = raw or libsql.connect(
            database=os.environ['TURSO_DATABASE_URL'],
            auth_token=os.environ['TURSO_AUTH_TOKEN'],
            isolation_level='DEFERRED',
        )
        self.row_factory = sqlite3.Row

    def execute(self, sql, parameters=()):
        for parameter in parameters:
            if isinstance(parameter, int) and not -(2**63) <= parameter < 2**63:
                raise OverflowError('SQLite integer out of range')
        try:
            return Cursor(self.raw.execute(sql, tuple(parameters)))
        except ValueError as error:
            raise sqlite3.OperationalError(str(error)) from error

    def executemany(self, sql, parameters):
        cursor = None
        for values in parameters:
            cursor = self.execute(sql, values)
        return cursor

    def executescript(self, script):
        # Execute separately so a failed statement cannot be silently discarded.
        statement = ''
        for character in script:
            statement += character
            if character == ';' and sqlite3.complete_statement(statement):
                self.execute(statement)
                statement = ''
        if statement.strip():
            self.execute(statement)

    def commit(self):
        try:
            self.raw.commit()
        except ValueError as error:
            raise sqlite3.OperationalError(str(error)) from error

    def rollback(self):
        self.raw.rollback()

    def close(self):
        self.raw.close()

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        if kind is None:
            self.commit()
        else:
            self.rollback()

    def backup(self, target):
        self.commit()
        self.execute('BEGIN')
        try:
            tables = self.execute(
                "SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
            for table in tables:
                target.execute(table['sql'])
                if table['name']=='cloud_files':
                    continue
                name = '"' + table['name'].replace('"', '""') + '"'
                rows = self.execute('SELECT * FROM ' + name).fetchall()
                if rows:
                    values = ','.join('?' for _ in rows[0])
                    target.executemany('INSERT INTO ' + name + ' VALUES(' + values + ')',
                                       [tuple(row) for row in rows])
            for item in self.execute(
                "SELECT sql FROM sqlite_master WHERE type IN ('index','trigger','view') AND sql IS NOT NULL"
            ):
                target.execute(item['sql'])
            target.commit()
        finally:
            self.rollback()


def restore(snapshot, target):
    if not isinstance(target, Connection):
        snapshot.backup(target)
        return
    target.execute('BEGIN IMMEDIATE')
    try:
        for table in target.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall():
            target.execute('DROP TABLE "' + table[0].replace('"', '""') + '"')
        statement = ''
        for line in snapshot.iterdump():
            if line in ('BEGIN TRANSACTION;', 'COMMIT;'):
                continue
            statement += line + '\n'
            if sqlite3.complete_statement(statement):
                target.execute(statement)
                statement = ''
        target.commit()
    except BaseException:
        target.rollback()
        raise


def connect(path, **kwargs):
    if os.environ.get('TURSO_DATABASE_URL'):
        return Connection()
    return sqlite3.connect(path, **kwargs)


def save_file(db, category, path):
    if os.environ.get('TURSO_DATABASE_URL'):
        db.execute('INSERT OR REPLACE INTO cloud_files(category,name,data) VALUES(?,?,?)',
                   (category, path.name, path.read_bytes()))


def hydrate_files(db, directories):
    if not os.environ.get('TURSO_DATABASE_URL'):
        return
    for row in db.execute('SELECT category,name,data FROM cloud_files'):
        directory=directories.get(row['category'])
        if directory is None or row['name'] != Path(row['name']).name:
            continue
        directory.mkdir(parents=True,exist_ok=True)
        (directory/row['name']).write_bytes(row['data'])
