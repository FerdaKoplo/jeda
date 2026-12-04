"""Flask extension instances."""

from typing import TYPE_CHECKING

from flask_cors import CORS
from flask_jwt_extended import JWTManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
migrate = Migrate()
jwt = JWTManager()
cors = CORS()

if TYPE_CHECKING:
    from typing import ClassVar

    from flask_sqlalchemy.query import Query
    from sqlalchemy.orm import DeclarativeBase

    class BaseModel(DeclarativeBase):
        """Typed model base for static type checkers."""

        query: ClassVar[Query]
else:
    BaseModel = db.Model
