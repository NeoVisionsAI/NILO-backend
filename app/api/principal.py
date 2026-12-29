"""Authenticated caller: clinical user and/or physical node."""

from dataclasses import dataclass

from app.models.enums import UserRole
from app.models.node import Node
from app.models.user import User


@dataclass
class Principal:
    user: User | None = None
    node: Node | None = None

    @property
    def is_staff(self) -> bool:
        if self.user is None:
            return False
        return self.user.type_user in {UserRole.ROOT, UserRole.CLINICIAN}