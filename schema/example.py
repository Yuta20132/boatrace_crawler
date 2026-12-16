from sqlalchemy import BigInteger, Column, MetaData, String, Table

metadata = MetaData()

Table(
    "sample_table",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("name", String(255), nullable=False),
    mysql_engine="InnoDB",
    mysql_charset="utf8mb4",
)
