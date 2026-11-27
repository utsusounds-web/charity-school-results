"""Short shared codes for teacher sign-up and form-teacher claims.

Codes are shown once and stored only as a salted hash.
"""
import secrets

from django.contrib.auth.hashers import make_password

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_code(length=8):
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def hash_code(code):
    return make_password(code)
