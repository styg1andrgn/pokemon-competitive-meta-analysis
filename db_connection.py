import pyodbc
from sqlalchemy import create_engine

server = 'localhost'
database = 'PokemonMeta'

conn_str = (
    f"mssql+pyodbc://@{server}/{database}"
    "?driver=ODBC+Driver+18+for+SQL+Server"
    "&trusted_connection=yes"
    "&TrustServerCertificate=yes"
)

def get_engine():
    return create_engine(conn_str)
