"""Create tables and indexes, and load or reset the mock data."""

from langgraph.checkpoint.postgres import PostgresSaver

from . import mongo
from . import postgres as pg
from .config import settings


def create_all() -> None:
    pg.create_schema()
    PostgresSaver(pg.pool()).setup()
    mongo.create_indexes()


def reset_all() -> None:
    """Back to the starting scenario: 10 visits, 3 technicians, 4 waiting. Deletes all results."""
    create_all()
    pg.query("TRUNCATE checkpoints, checkpoint_blobs, checkpoint_writes")
    mongo.reset()
    pg.reset_mock_data(settings().day())
