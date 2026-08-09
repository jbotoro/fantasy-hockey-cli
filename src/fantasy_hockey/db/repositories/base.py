"""Base repository class for database operations."""

from typing import Generic, List, Optional, Type, TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from fantasy_hockey.db.models import Base
from fantasy_hockey.utils.logger import get_logger

logger = get_logger(__name__)

ModelType = TypeVar("ModelType", bound=Base)


class BaseRepository(Generic[ModelType]):
    """Base repository providing common CRUD operations."""

    def __init__(self, model: Type[ModelType], session: Session):
        """
        Initialize repository.

        Args:
            model: SQLAlchemy model class
            session: Database session
        """
        self.model = model
        self.session = session

    def get_by_id(self, id: int) -> Optional[ModelType]:
        """
        Get a record by ID.

        Args:
            id: Record ID

        Returns:
            Model instance or None if not found
        """
        return self.session.get(self.model, id)

    def get_all(self, limit: Optional[int] = None) -> List[ModelType]:
        """
        Get all records.

        Args:
            limit: Optional limit on number of records

        Returns:
            List of model instances
        """
        query = select(self.model)
        if limit:
            query = query.limit(limit)
        result = self.session.execute(query)
        return list(result.scalars().all())

    def create(self, **kwargs) -> ModelType:
        """
        Create a new record.

        Args:
            **kwargs: Model attributes

        Returns:
            Created model instance
        """
        instance = self.model(**kwargs)
        self.session.add(instance)
        self.session.flush()  # Get ID without committing
        logger.debug(f"Created {self.model.__name__} with ID {instance.id}")
        return instance

    def update(self, instance: ModelType, **kwargs) -> ModelType:
        """
        Update a record.

        Args:
            instance: Model instance to update
            **kwargs: Attributes to update

        Returns:
            Updated model instance
        """
        for key, value in kwargs.items():
            if hasattr(instance, key):
                setattr(instance, key, value)
        self.session.flush()
        logger.debug(f"Updated {self.model.__name__} with ID {instance.id}")
        return instance

    def delete(self, instance: ModelType) -> None:
        """
        Delete a record.

        Args:
            instance: Model instance to delete
        """
        instance_id = instance.id
        self.session.delete(instance)
        self.session.flush()
        logger.debug(f"Deleted {self.model.__name__} with ID {instance_id}")

    def delete_by_id(self, id: int) -> bool:
        """
        Delete a record by ID.

        Args:
            id: Record ID

        Returns:
            True if deleted, False if not found
        """
        instance = self.get_by_id(id)
        if instance:
            self.delete(instance)
            return True
        return False

    def count(self) -> int:
        """
        Count total records.

        Returns:
            Number of records
        """
        query = select(self.model)
        result = self.session.execute(query)
        return len(list(result.scalars().all()))

    def commit(self) -> None:
        """Commit the current transaction."""
        self.session.commit()

    def rollback(self) -> None:
        """Rollback the current transaction."""
        self.session.rollback()
