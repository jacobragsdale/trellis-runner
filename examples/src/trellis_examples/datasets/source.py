"""How every dataset is read: from a warehouse view named after it, whose columns are its row's."""

from trellis import Dataset, Row

WAREHOUSE = "warehouse"
# PORT: `warehouse` is the source that the environments file maps to the desk's database, and `contoso` its schema. Where
# a view has other names, give that dataset its own query, with an alias per column.
SCHEMA = "contoso"


def warehouse(name: str, row: type[Row], *, key: tuple[str, ...], per_portfolio: bool = False) -> Dataset:
    """The dataset `name`: one read whole, or, `per_portfolio`, one read for the portfolios of a run."""
    columns = ",\n       ".join(row.model_fields)
    query = f"SELECT {columns}\nFROM   {SCHEMA}.{name}\nWHERE  as_of_date = %(as_of_date)s"
    if per_portfolio:
        query += "\n  AND  portfolio_id IN (SELECT id FROM OPENJSON(%(portfolios)s) WITH (id VARCHAR(64) '$'))"
    return Dataset(name, row, source=WAREHOUSE, query=query, key=key, per="portfolio_id" if per_portfolio else None)
