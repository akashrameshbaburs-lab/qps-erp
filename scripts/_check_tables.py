import sqlite3
import sys

connection = sqlite3.connect(sys.argv[1])
rows = connection.execute("select name from sqlite_master where type='table' order by name")
print([row[0] for row in rows])
