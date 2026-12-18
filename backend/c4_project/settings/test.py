"""Dev settings with a fast password hasher: the suite creates a user per test, and PBKDF2 costs ~1s a hash."""
from .dev import *

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
