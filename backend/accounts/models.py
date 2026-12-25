from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.db import models


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, role="customer"):
        user = self.model(email=email.strip().lower(), role=role)
        user.set_password(password)
        user.save()
        return user

    def get_by_natural_key(self, email):
        return self.get(email=email.strip().lower())


class User(AbstractBaseUser):
    class Role(models.TextChoices):
        CUSTOMER = "customer"
        ORGANIZER = "organizer"

    email = models.EmailField(unique=True)
    role = models.CharField(max_length=10, choices=Role)
    is_active = models.BooleanField(default=True)

    objects = UserManager()
    USERNAME_FIELD = "email"

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(role__in=["customer", "organizer"]), name="user_role_valid"
            )
        ]

    @property
    def is_organizer(self) -> bool:
        return self.role == self.Role.ORGANIZER
